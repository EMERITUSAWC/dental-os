"""Made-up laboratory and pharmacy data for the pilot demo (version 0.84).

Run after the ordinary demo data. It gives a clinic what the five-minute demo in docs/PILOT.md needs: lab orders in every stage,
quality control and reagent lots that are in order, a critical result waiting for release, one result shared to a patient's phone,
medicines in stock with one to reorder and one expiring, and prescriptions with one dispensed and one waiting. Nothing here is a real
person, a real result or a real price. It goes through the same service functions the screens use, so every rule still applies."""
from datetime import timedelta

from .services import lis as L, lisqc as QC, lisreagent as LR, cdregister as CD, pharm as PH, pharmrecall as RC, portalres as PR, prescriptions as RX, purchase as PO, stock as ST
from .services import timeutil as T

NOTE = "Demo order"          # marks the orders this file made, so a second run can see them

# code, name, unit, ref low, ref high, critical low, critical high, control mean, control sd, reagent name, reagent lot, days to expiry
TESTS = [
    ("HB", "Haemoglobin", "g/dL", "12", "16", "7", "20", 14.0, 0.4, "Haemoglobin reagent", "DEMO-HB-01", 180),
    ("GLU", "Fasting glucose", "mmol/L", "3.9", "5.6", "2.5", "25", 5.0, 0.2, "Glucose reagent", "DEMO-GLU-01", 21),
    ("CRP", "C-reactive protein", "mg/L", "0", "5", None, "200", 6.0, 0.5, "CRP reagent", "DEMO-CRP-01", 240),
]


def _pick(conn, cid, role):
    row = conn.execute("SELECT * FROM users WHERE clinic_id = ? AND role = ? AND active = 1 ORDER BY id LIMIT 1", (cid, role)).fetchone()
    return dict(row) if row else None


def seed_lab(conn, clinic_id):
    clinic = conn.execute("SELECT * FROM clinics WHERE id = ?", (clinic_id,)).fetchone()
    if not clinic:
        return "No clinic has that id. Run list-clinics, or create-clinic first."
    cid = clinic["id"]
    people = [r["id"] for r in conn.execute("SELECT id FROM patients WHERE clinic_id = ? AND last_name = 'Demo' ORDER BY id", (cid,))]
    if len(people) < 5:
        return "Run seed-demo first. The lab demo needs the demo patients."
    if conn.execute("SELECT 1 FROM lis_orders WHERE clinic_id = ? AND note = ?", (cid, NOTE)).fetchone():
        return "Demo lab data is already there."
    boss = _pick(conn, cid, "manager")
    dentist = _pick(conn, cid, "dentist") or boss
    assistant = _pick(conn, cid, "assistant") or boss
    if not (boss and dentist and assistant):
        return "This clinic has no manager yet, so the lab demo has nobody to act as. Create a user first."
    today = T.now_local(clinic["timezone"]).date()
    clinic = dict(clinic)

    # The test list, with control material and a reagent lot for each, and one calibration.
    ids = {}
    for code, name, unit, lo, hi, cl, ch, mean, sd, rname, lot, days in TESTS:
        have = conn.execute("SELECT id FROM lis_tests WHERE clinic_id = ? AND UPPER(code) = ?", (cid, code)).fetchone()
        tid = have["id"] if have else L.save_test(conn, clinic, boss["id"], code, name, unit, lo, hi, cl, ch)
        ids[code] = tid
        LR.add_reagent(conn, clinic, assistant["id"], tid, rname, lot, (today + timedelta(days=days)).isoformat())
        LR.record_calibration(conn, clinic, assistant["id"], tid, "pass", (today + timedelta(days=30)).isoformat(), "Demo calibration")
        target = QC.save_target(conn, clinic, boss["id"], tid, "normal", "DEMO-QC-1", mean, sd)
        QC.record_run(conn, clinic, assistant["id"], target, mean)
        QC.record_run(conn, clinic, assistant["id"], target, round(mean + sd * 0.5, 2))

    def order(patient, codes, collect=True, results=None, release=False):
        oid = L.place_order(conn, clinic, dentist["id"], patient, [ids[c] for c in codes], NOTE)
        if collect:
            L.collect(conn, clinic, assistant["id"], oid, "Blood, EDTA tube")
        for item in L.items(conn, cid, oid):
            value = (results or {}).get(item["name"])
            if value is not None:
                L.record_result(conn, clinic, assistant["id"], item["id"], value)
        if release:
            L.release(conn, clinic, dentist["id"], oid)
        return oid

    alex, sam, jordan, casey, robin = people[:5]
    shared = order(alex, ["HB", "GLU"], results={"Haemoglobin": "14.2", "Fasting glucose": "5.1"}, release=True)
    PR.share(conn, clinic, dentist["id"], shared)
    order(sam, ["CRP"], results={"C-reactive protein": "48"}, release=True)                 # high, released, not yet shared
    order(jordan, ["GLU"], results={"Fasting glucose": "27"})                              # critical, waiting for release
    order(casey, ["HB"])                                                                    # collected, waiting for a result
    order(robin, ["HB", "CRP"], collect=False)                                              # ordered, waiting for the specimen

    # Medicines and stock.
    supplier = ST.save_supplier(conn, clinic, boss["id"], None, "Demo Dental Supplies", "+233000000000", None, "Made up")
    amox = ST.save_item(conn, clinic, boss["id"], None, "Amoxicillin 500 mg capsules", "DEMO-AMX", "capsules", "Medicines",
                        supplier, 90, 200, 0, "Dispensary shelf 1")
    ibu = ST.save_item(conn, clinic, boss["id"], None, "Ibuprofen 400 mg tablets", "DEMO-IBU", "tablets", "Medicines",
                       supplier, 20, 200, 0, "Dispensary shelf 2")
    RC.receive(conn, clinic, boss["id"], amox, 100, "DEMO-AMX-01", expires_on=(today + timedelta(days=400)).isoformat(), note="Demo delivery")
    RC.receive(conn, clinic, boss["id"], ibu, 60, "DEMO-IBU-01", expires_on=(today + timedelta(days=25)).isoformat(), note="Demo delivery")
    RX.add_starter_drugs(conn, clinic, boss["id"])
    drugs = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM drugs WHERE clinic_id = ?", (cid,))}
    PH.link(conn, clinic, boss["id"], drugs["Amoxicillin"], amox)
    PH.link(conn, clinic, boss["id"], drugs["Ibuprofen"], ibu)
    dzp_drug = RX.save_drug(conn, clinic, boss["id"], None, "Diazepam (demo)", "5 mg", "tablet", "1 tablet at night", 3, "6 tablets", "other", True, None)
    dzp = ST.save_item(conn, clinic, boss["id"], None, "Diazepam 5 mg tablets (demo)", "DEMO-DZP", "tablets", "Medicines", supplier, 10, 100, 0, "Controlled drugs cupboard")
    RC.receive(conn, clinic, boss["id"], dzp, 30, "DEMO-DZP-01", expires_on=(today + timedelta(days=500)).isoformat(), note="Demo delivery")
    PH.link(conn, clinic, boss["id"], dzp_drug, dzp)
    if assistant["id"] != dentist["id"]:
        CD.check(conn, clinic, assistant, dzp, 29, dentist["id"], "Made-up discrepancy for the demo: one tablet cannot be found")
    po = PO.create(conn, clinic, boss, supplier)
    PO.add_line(conn, clinic, boss, po, amox, 100)
    PO.add_line(conn, clinic, boss, po, ibu, 60)
    PO.send(conn, clinic, boss, po)
    PO.receive(conn, clinic, assistant, po, PO.lines(conn, cid, po)[1]["id"], 30, "DEMO-IBU-02", (today + timedelta(days=300)).isoformat())
    pharmacy = ""
    if not (clinic["address"] or "").strip():
        pharmacy = "stock but no prescriptions, because the clinic has no address yet (add it under Settings, it is printed on prescriptions)"
    else:
        provider = conn.execute("SELECT id FROM providers WHERE clinic_id = ? ORDER BY id LIMIT 1", (cid,)).fetchone()["id"]
        first = RX.create(conn, clinic, dentist, alex, provider, [{"drug_id": drugs["Amoxicillin"]}], notes="Demo")
        PH.dispense(conn, clinic, assistant, RX.items(conn, first)[0]["id"], 15, note="Demo")
        RC.open_recall(conn, clinic, boss, amox, "DEMO-AMX-01", "Made-up supplier notice, for the demo only")
        RX.create(conn, clinic, dentist, sam, provider,
                  [{"drug_id": drugs["Ibuprofen"], "dose": "1 tablet three times daily after food", "days": 3, "quantity": "9 tablets"}], notes="Demo")
        pharmacy = "2 medicines in stock (one to reorder, one expiring soon) and 2 prescriptions, one dispensed and one waiting, one made-up recall open so you can see how it is followed up, and one made-up order sent to the supplier with part of it received"
    conn.commit()
    return f"Added lab demo data: 5 lab orders in every stage, quality control, reagent lots, one result shared to a phone, and {pharmacy}."
