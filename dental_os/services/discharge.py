"""Discharge summaries (version 0.109). When a person leaves a bed visit (an inpatient stay, a day case or an emergency), a clinician writes a
discharge summary. The draft is filled from the record of the stay: when the person came and left and how, the wards and beds, the reason, the
diagnoses (open problems and the diagnoses on treatments during the stay), operations finished in theatre, the medicines taken before admission
with what was decided for each (from the medicines reconciliation, 0.202), the medicines given on the ward round with how many doses, and the
latest early warning score. The clinician then writes the clinical summary, the medicines to continue and the follow-up, and a dentist or a
manager saves it. It is kept as one of the person's letters, so it prints like any letter, and a visit has one summary. A list shows the stays
that ended in the last 30 days with no summary yet.

The draft only gathers what the record holds: the clinician checks and completes it. Audit entries say a summary was written, never its words."""
from datetime import timedelta

from . import audit, letters as L, patients as P, permissions, visits as V, wards as W
from .ghclaims import diagnoses as dx_names
from .nursing import LEVELS
from .timeutil import now_local

BED_TYPES = ("inpatient", "day_case", "emergency")
WAITING_DAYS = 30
MIN_BODY = 40
TITLE = "Discharge summary"


class DischargeError(Exception):
    pass


def _visit(db, cid, vid):
    row = db.execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (vid, cid)).fetchone() \
        if isinstance(vid, int) and not isinstance(vid, bool) else None
    if not row:
        raise DischargeError("That visit was not found.")
    if row["visit_type"] not in BED_TYPES:
        raise DischargeError("A discharge summary is for an inpatient stay, a day case or an emergency.")
    if row["status"] not in ("in", "finished"):
        raise DischargeError("The person has not arrived for that visit.")
    if row["disposition"] == "admitted":
        raise DischargeError("This visit carried on as an inpatient stay. Write the summary for that stay.")
    return row


def _lines(items, empty):
    return "\n".join(f"- {x}" for x in items) if items else f"- {empty}"


def _ward_lines(db, cid, vid):
    out = []
    for s in W.history(db, cid, vid):
        out.append(f"{s['ward_name']}, bed {s['bed_label']}, from {s['started_at']}" + (f" to {s['ended_at']}" if s["ended_at"] else ""))
    return out


def _diagnoses(db, cid, visit, end):
    names = dx_names(db, cid)
    titles = {r["code"]: r["title"] for r in db.execute("SELECT code, title FROM patient_problems WHERE clinic_id = ? AND patient_id = ? AND status = 'active'",
                                                        (cid, visit["patient_id"]))}
    codes = set(titles)
    codes |= {r["dx_code"] for r in db.execute(
        """SELECT dx_code FROM procedures WHERE clinic_id = ? AND patient_id = ? AND dx_code IS NOT NULL AND dx_code != ''
           AND status IN ('planned', 'done') AND COALESCE(done_on, planned_on) BETWEEN ? AND ?""",
        (cid, visit["patient_id"], visit["arrived_at"][:10], end[:10]))}
    return [f"{c} {titles.get(c) or names.get(c, '')}".strip() for c in sorted(codes)]


def _operations(db, cid, visit, end):
    return [f"{r['procedure_name']} on {r['patient_out_at'][:10]}" for r in db.execute(
        """SELECT procedure_name, patient_out_at FROM theatre_cases WHERE clinic_id = ? AND patient_id = ? AND status IN ('finished','done')
           AND patient_out_at IS NOT NULL AND patient_out_at >= ? AND patient_out_at <= ? ORDER BY patient_out_at, id""",
        (cid, visit["patient_id"], visit["arrived_at"], end))]


def _medicines(db, cid, vid):
    out = []
    for r in db.execute("""SELECT o.id, o.schedule, o.times, i.name, i.strength, i.form, i.dose,
                                  (SELECT COUNT(*) FROM ward_med_doses d WHERE d.order_id = o.id AND d.outcome = 'given' AND d.void_reason = '') AS given
                           FROM ward_med_orders o JOIN prescription_items i ON i.id = o.prescription_item_id AND i.clinic_id = o.clinic_id
                           WHERE o.clinic_id = ? AND o.visit_id = ? ORDER BY o.starts_at, o.id""", (cid, vid)).fetchall():
        when = "as needed" if r["schedule"] == "prn" else ", ".join(r["times"].split())
        name = " ".join(x for x in (r["name"], r["strength"], r["form"]) if x)
        out.append(f"{name}: {r['dose']} ({when}); {r['given']} dose{'s' if r['given'] != 1 else ''} given")
    return out


def _before_admission(db, cid, vid):
    """0.202: the medicines taken before admission, from the stay's medicines reconciliation, with what was decided for each."""
    from . import medrec as MR
    rec = MR.live(db, cid, vid)
    if not rec:
        return ["No medicines reconciliation was made"]
    if rec["status"] != "done":
        return ["The medicines reconciliation was not finished"]
    if rec["no_medicines"]:
        return ["Took no medicines"]
    out = []
    for i in MR.items(db, cid, rec["id"]):
        name = " ".join(x for x in (i["name"], i["dose"], i["frequency"]) if x)
        found = " (a difference was found)" if i["difference"] else ""
        out.append(f"{name}, {MR.ROUTES[i['route']].lower()}: {MR.ACTIONS[i['action']].lower()}{found}")
    return out


def _latest_score(db, cid, vid):
    r = db.execute("""SELECT news_score, news_level, taken_at FROM nursing_observations WHERE clinic_id = ? AND visit_id = ? AND void_reason = ''
                      ORDER BY taken_at DESC, id DESC LIMIT 1""", (cid, vid)).fetchone()
    return f"NEWS2 {r['news_score']} ({LEVELS[r['news_level']]}) at {r['taken_at']}" if r else "None recorded"


def draft(db, clinic, vid, now=None):
    """The title, addressee and starting words of the summary for one stay. Refuses a stay that already has one."""
    cid = clinic["id"]
    visit = _visit(db, cid, vid)
    if visit["discharge_letter_id"]:
        raise DischargeError("This stay already has a discharge summary. Print it from the person's letters.")
    p = P.get(db, cid, visit["patient_id"])
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    end = visit["ended_at"] or now.strftime("%Y-%m-%d %H:%M")
    left = (f"{visit['ended_at']} ({V.DISPOSITIONS.get(visit['disposition'], visit['disposition'])})" if visit["status"] == "finished"
            else "still here when this was written")
    born = f", born {p['dob']}" if p["dob"] else ""
    body = "\n".join([
        f"Patient: {p['first_name']} {p['last_name']}{born}",
        f"Type of stay: {V.TYPES[visit['visit_type']]}",
        f"Arrived: {visit['arrived_at']}",
        f"Left: {left}",
        f"Reason: {visit['reason'] or '-'}",
        "", "Wards and beds:", _lines(_ward_lines(db, cid, visit["id"]), "No bed recorded"),
        "", "Diagnoses:", _lines(_diagnoses(db, cid, visit, end), "None coded"),
        "", "Operations:", _lines(_operations(db, cid, visit, end), "None"),
        "", "Medicines before admission:", _lines(_before_admission(db, cid, visit["id"]), "None"),
        "", "Medicines given on the ward:", _lines(_medicines(db, cid, visit["id"]), "None"),
        "", f"Latest early warning score: {_latest_score(db, cid, visit['id'])}",
        "", "Clinical summary: ",
        "", "Medicines to continue: ",
        "", "Follow-up: ",
    ])
    return {"title": TITLE, "addressee": "", "body": body, "visit": dict(visit), "patient": dict(p)}


def save(db, clinic, user, vid, body, addressee=None, provider_id=None, now=None):
    """Save the summary with the words as written, link it to the stay, and return the letter's id."""
    cid = clinic["id"]
    if not permissions.can_sign(user):
        raise DischargeError("Only a dentist or a manager can sign off a discharge summary.")
    d = draft(db, clinic, vid, now)
    body = body.strip() if isinstance(body, str) else ""
    if len(body) < MIN_BODY:
        raise DischargeError("Write the summary before saving it.")
    try:
        lid = L.save_letter(db, clinic, user["id"], d["visit"]["patient_id"], d["title"], body, addressee, provider_id=provider_id)
    except L.LetterError as exc:
        raise DischargeError(str(exc))
    n = db.execute("UPDATE visits SET discharge_letter_id = ? WHERE id = ? AND clinic_id = ? AND discharge_letter_id IS NULL", (lid, vid, cid)).rowcount
    if n != 1:
        raise DischargeError("This stay already has a discharge summary. Print it from the person's letters.")
    audit.log(db, cid, user["id"], "discharge.summary", "patient", d["visit"]["patient_id"], f"visit {vid}")
    return lid


def waiting(db, clinic, now=None):
    """Stays that ended in the last 30 days with no discharge summary, newest first."""
    cid = clinic["id"]
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    since = (now - timedelta(days=WAITING_DAYS)).strftime("%Y-%m-%d %H:%M")
    marks = ",".join("?" for _ in BED_TYPES)
    return [dict(r) for r in db.execute(
        f"""SELECT v.id, v.patient_id, v.visit_type, v.arrived_at, v.ended_at, v.disposition, p.first_name, p.last_name
            FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
            WHERE v.clinic_id = ? AND v.status = 'finished' AND v.visit_type IN ({marks}) AND v.disposition != 'admitted'
              AND v.discharge_letter_id IS NULL AND v.ended_at >= ? AND p.anonymised_on IS NULL
            ORDER BY v.ended_at DESC, v.id DESC""", (cid, *BED_TYPES, since)).fetchall()]


def for_patient(db, cid, pid):
    """The person's bed stays with their summary, if any, newest first."""
    marks = ",".join("?" for _ in BED_TYPES)
    return [dict(r) for r in db.execute(
        f"""SELECT id, visit_type, status, arrived_at, ended_at, disposition, discharge_letter_id FROM visits
            WHERE clinic_id = ? AND patient_id = ? AND visit_type IN ({marks}) AND status IN ('in','finished') AND disposition != 'admitted'
            ORDER BY arrived_at DESC, id DESC""", (cid, pid, *BED_TYPES)).fetchall()]

