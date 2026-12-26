"""Data rights, in plain terms: a full copy of one person's record, a register of requests with deadlines, removing a person's identity
from the record, a log of data breaches, and a review of records kept longer than the clinic meant to.

Nothing here is legal advice. Which rights exist, how fast a clinic must answer, how long records must be kept, and whom to tell about
a breach all differ by country. The screens say so, and the periods they show (30 days, 72 hours, 10 years) are starting points the
clinic's own lawyer should confirm."""
import io
import json
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from . import audit, billing, files as filesvc, patients as P, serialize, webhooks
from .timeutil import now_local, parse_date

REQUEST_KINDS = {
    "access": "See their data (a copy)", "correction": "Correct something", "erasure": "Erase their data",
    "restriction": "Pause use of their data", "objection": "Object to how it is used", "portability": "Take their data elsewhere",
    "other": "Something else",
}
DEFAULT_REPLY_DAYS = 30
BREACH_CLOCK_HOURS = 72
ANONYMISE_WORD = "ANONYMISE"
MAX_ZIP_FILE_BYTES = 150 * 1024 * 1024


class PrivacyError(Exception):
    pass


def _today(clinic):
    return now_local(clinic["timezone"]).date()


# ============================================================================================ a full copy of one record
# Every table that has a patient_id column belongs here, unless it is listed in NOT_RECORDS. A test checks this against the schema,
# so a table added later cannot be forgotten by mistake.
DIRECT = ["erx_sends", "xray_ai_reads", "aftercare_given", "refunds", "reactivation_holds", "complaints", "safety_incidents", "implant_items", "material_recall_patients", "appointments", "messages", "procedures", "payments", "adjustments", "recalls", "medical_history", "patient_alerts",
          "tooth_conditions", "perio_charts", "clinical_notes", "consents", "patient_files", "treatment_plans", "memberships",
          "payment_plans", "patient_cover", "claims", "invoices", "outbox", "booking_requests", "intake_submissions", "lab_cases",
          "data_requests", "prescriptions", "referrals_out", "vitals", "letters", "contact_log", "image_mounts", "tasks", "pay_links",
          "calls", "steri_packs", "nhs_courses", "imaging_requests", "ortho_cases", "statement_items", "staff_messages", "saved_cards", "card_charges", "form_responses", "external_results", "external_orders", "visits", "dispenses", "lab_orders", "imaging_orders", "ed_episodes", "theatre_cases", "nursing_observations", "nursing_notes", "nursing_care_items", "nursing_fluids", "surgery_waiting", "pregnancies", "anc_contacts", "deliveries", "births", "postnatal_contacts", "newborn_checks", "fp_visits", "cwc_visits", "tb_cases", "malaria_cases", "iptp_doses", "mews_readings", "deaths", "labour_records", "immunisations", "lab_alerts", "clinic_referrals", "patient_problems", "register_reviews", "ward_med_orders", "ward_med_doses", "blood_groupings", "transfusions", "pph_episodes", "wasting_cases", "sickle_tests", "sickle_reviews", "hiv_cases", "cervical_screens", "imaging_alerts", "ambulance_arrivals", "sepsis_screens", "vte_assessments", "vte_doses", "pressure_assessments", "pressure_turns", "pressure_ulcers", "handover_entries", "falls_assessments", "inpatient_falls", "nutrition_screens", "delirium_screens", "food_intake", "food_reviews", "repeat_series", "dispense_owings", "theatre_counts", "theatre_item_uses", "theatre_checklists", "recovery_stays", "discharge_plans", "child_observations", "infection_alerts", "invasive_devices", "ssi_checks", "device_infections", "abx_reviews", "med_reconciliations", "med_rec_items", "ward_transfers", "sepsis_prompt_dismissals", "patient_identifiers", "old_imaging_reports", "neuro_obs", "wounds", "wound_reviews", "bowel_movements", "glucose_readings"]
# child table -> (column that points at the parent, parent table). Rows are found through the parent.
CHILD = {"rx_links": ("prescription_id", "prescriptions"), "death_reviews": ("death_id", "deaths"), "death_review_actions": ("review_id", "death_reviews"), "perinatal_reviews": ("death_id", "deaths"), "perinatal_review_actions": ("review_id", "perinatal_reviews"), "civil_notices": ("death_id", "deaths"), "anaesthetic_records": ("case_id", "theatre_cases"), "anaesthetic_readings": ("record_id", "anaesthetic_records"), "anaesthetic_drugs": ("record_id", "anaesthetic_records"), "transfusion_observations": ("transfusion_id", "transfusions"), "pph_losses": ("delivery_id", "deliveries"), "kmc_sessions": ("birth_id", "births"), "wasting_visits": ("case_id", "wasting_cases"), "hiv_viral_loads": ("case_id", "hiv_cases"), "hiv_counselling": ("case_id", "hiv_cases"), "labour_observations": ("labour_id", "labour_records"), "tb_tests": ("case_id", "tb_cases"), "tb_doses": ("case_id", "tb_cases"), "tb_contacts": ("case_id", "tb_cases"), "malaria_case_moves": ("case_id", "malaria_cases"), "iptp_dose_moves": ("dose_id", "iptp_doses"), "fp_visit_moves": ("visit_id", "fp_visits"), "xray_checks": ("file_id", "patient_files"), "xray_ai_findings": ("read_id", "xray_ai_reads"), "kit_uses": ("procedure_id", "procedures"), "complaint_steps": ("complaint_id", "complaints"), "perio_readings": ("chart_id", "perio_charts"), "plan_items": ("plan_id", "treatment_plans"),
         "plan_events": ("plan_id", "treatment_plans"), "membership_charges": ("membership_id", "memberships"),
         "membership_uses": ("membership_id", "memberships"), "instalments": ("payment_plan_id", "payment_plans"),
         "claim_items": ("claim_id", "claims"), "invoice_lines": ("invoice_id", "invoices"), "invoice_tax": ("invoice_id", "invoices"),
         "lab_events": ("case_id", "lab_cases"), "prescription_items": ("prescription_id", "prescriptions"), "repeat_issues": ("series_id", "repeat_series"), "owing_batches": ("owing_id", "dispense_owings"), "theatre_count_resolutions": ("case_id", "theatre_cases"), "theatre_use_batches": ("use_id", "theatre_item_uses"), "theatre_checklist_answers": ("checklist_id", "theatre_checklists"), "theatre_team": ("case_id", "theatre_cases"), "recovery_scores": ("stay_id", "recovery_stays"), "theatre_urgency": ("case_id", "theatre_cases"), "theatre_bumps": ("case_id", "theatre_cases"), "sepsis_screen_readings": ("screen_id", "sepsis_screens"), "discharge_plan_changes": ("plan_id", "discharge_plans"), "device_reviews": ("device_id", "invasive_devices"),
         "image_mount_slots": ("mount_id", "image_mounts"), "cover_benefits": ("cover_id", "patient_cover"),
         "cover_limits": ("cover_id", "patient_cover"), "ortho_visits": ("case_id", "ortho_cases"),
         "ortho_contracts": ("case_id", "ortho_cases"), "ortho_charges": ("contract_id", "ortho_contracts"), "bed_stays": ("visit_id", "visits"), "bed_stay_charges": ("bed_stay_id", "bed_stays"), "visit_charges": ("visit_id", "visits"), "theatre_case_charges": ("case_id", "theatre_cases"),
         "lab_result_changes": ("order_id", "lab_orders"), "imaging_report_changes": ("order_id", "imaging_orders"), "ed_triage_changes": ("visit_id", "visits"), "dispense_batches": ("dispense_id", "dispenses"), "ed_milestones": ("visit_id", "visits")}
NOT_RECORDS = {"ed_targets": "the clinic's own waiting targets by triage level; nothing about any patient",
               "theatres": "the clinic's list of operating theatres; nothing about any patient",
               "lab_test_ranges": "the clinic's reference ranges for its lab tests, by sex and age; nothing about any patient",
               "lab_panels": "the clinic's list of lab panels; nothing about any patient",
               "specialty_clinics": "the clinic's list of specialty clinics and their targets; nothing about any patient",
               "specialty_sessions": "the days and times the specialty clinics sit; nothing about any patient",
               "register_settings": "how often each disease register is reviewed; nothing about any patient",
               "lab_panel_tests": "which of the clinic's lab tests are in each panel; nothing about any patient",
               "tariff_prices": "the day a tariff group's price starts and the price; nothing about any patient",
               "payer_fee_changes": "the day a payer's price for a tariff group starts and the price; nothing about any patient",
               "tariff_groups": "the clinic's list of tariff groups (for example G-DRG) and what each applies to; nothing about any patient",
               "imaging_exams": "the clinic's list of imaging exams with their prices; nothing about any patient",
               "lab_tests": "the clinic's list of in-house tests with their limits and prices; nothing about any patient",
               "drug_stock": "which stock item each medicine is dispensed from and its price for one unit; nothing about any patient",
                "ward_rates": "the clinic's daily price for a bed in each ward; nothing about any patient",
                "ward_rate_changes": "the day a ward's daily bed price starts and the price; nothing about any patient",
                "bed_rate_changes": "the day one bed's own daily price starts and the price; nothing about any patient",
                "drug_price_changes": "the day the clinic's price for one unit of a medicine starts and the price; nothing about any patient",
                "payer_drug_prices": "the day a payer's price for one unit of a medicine starts and the price; nothing about any patient",
               "erx_network": "the clinic's e-prescribing network, its address and its key (encrypted); nothing about any patient",
               "xray_ai_account": "the clinic's X-ray AI company, its address and its key (encrypted); nothing about any patient",
               "aftercare_sheets": "the clinic's own printed advice for each kind of treatment; nothing about any patient",
               "patient_merges": "which duplicate record was merged into which, and how many rows moved; no details about the person",
               "patient_not_duplicates": "two record numbers a manager marked as different people; nothing else",
               "patient_links": "access links; only a hash of the secret is kept, and it says nothing about the person",
               "staff_message_reads": "who has read a staff message, and when; it holds nothing about the patient",
               "custom_forms": "the clinic's own blank forms; the answers are in form_responses",
               "edi_files": "US claim files as sent and received; one file can carry several patients, and the claims in it are in the copy"}
HIDE_COLUMNS = {"patient_files": {"stored_name"}, "saved_cards": {"token"}, "form_responses": {"token_hash"}}                  # the private name a file has on disk


def _clean(row, table):
    hide = HIDE_COLUMNS.get(table, ())
    return {k: row[k] for k in row.keys() if k not in hide}


def record_data(db, cid, pid):
    """Everything held about one patient, as plain data: {table: [rows]}. Ordered so a reader sees the story in time."""
    p = db.execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (pid, cid)).fetchone()
    if not p:
        raise LookupError("patient")
    out = {"patients": [_clean(p, "patients")]}
    extra = {
        "procedures": """SELECT pr.*, c.code AS code, c.name AS procedure FROM procedures pr JOIN procedure_codes c ON c.id = pr.code_id
                         WHERE pr.clinic_id = ? AND pr.patient_id = ? ORDER BY pr.id""",
        "appointments": """SELECT a.*, pv.name AS dentist FROM appointments a LEFT JOIN providers pv ON pv.id = a.provider_id
                           WHERE a.clinic_id = ? AND a.patient_id = ? ORDER BY a.id""",
        "steri_packs": "SELECT * FROM steri_packs WHERE clinic_id = ? AND used_on = ? ORDER BY id",    # instrument packs used on them
    }
    for table in DIRECT:
        sql = extra.get(table) or f"SELECT * FROM {table} WHERE clinic_id = ? AND patient_id = ? ORDER BY id"
        out[table] = [_clean(r, table) for r in db.execute(sql, (cid, pid)).fetchall()]
    for table, (col, parent) in CHILD.items():
        ids = [r["id"] for r in out.get(parent, [])]
        rows = []
        if ids:
            marks = ",".join("?" * len(ids))
            rows = db.execute(f"SELECT * FROM {table} WHERE clinic_id = ? AND {col} IN ({marks}) ORDER BY id", [cid] + ids).fetchall()
        out[table] = [_clean(r, table) for r in rows]
    return out


# What the printable copy shows, in order: (table, heading, [(column, heading, how to show it)]). "money" is minor units.
SECTIONS = [
    ("appointments", "Appointments", [("start_at", "When", None), ("dentist", "Dentist", None), ("category", "Reason", None), ("status", "Status", None)]),
    ("medical_history", "Medical history", [("conditions", "Conditions", None), ("medications", "Medicines", None), ("allergies", "Allergies", None),
                                             ("notes", "Notes", None), ("reviewed_on", "Reviewed", None)]),
    ("patient_alerts", "Alerts", [("kind", "Kind", None), ("severity", "Level", None), ("text", "Alert", None), ("created_at", "Added", None)]),
    ("procedures", "Treatment", [("done_on", "Done", None), ("procedure", "Treatment", None), ("tooth", "Tooth", None), ("status", "Status", None),
                                 ("fee_p", "Fee", "money")]),
    ("clinical_notes", "Clinical notes", [("created_at", "Written", None), ("title", "Title", None), ("body", "Note", None), ("status", "Status", None)]),
    ("consents", "Consents", [("signed_at", "Signed", None), ("title", "Form", None), ("signer_name", "Signed by", None), ("status", "Status", None)]),
    ("payments", "Payments", [("received_on", "Date", None), ("receipt_no", "Receipt", None), ("method", "Method", None), ("amount_p", "Amount", "money"),
                              ("voided", "Cancelled", "yes")]),
    ("invoices", "Invoices", [("invoice_no", "No.", None), ("issued_on", "Issued", None), ("total_p", "Total", "money"), ("status", "Status", None)]),
    ("messages", "Messages", [("created_at", "When (UTC)", None), ("direction", "Direction", None), ("body", "Message", None)]),
    ("patient_files", "Files held", [("original_name", "File", None), ("kind", "Kind", None), ("taken_on", "Taken", None), ("size_bytes", "Size (bytes)", None)]),
]

README = """A copy of one person's record from {clinic}, made on {day}.
record.json holds everything the system keeps about this person, table by table. Money is in minor units (for example pesewas,
cents or pence). Times are the clinic's local time unless a column says UTC. The folder files/ holds their uploaded documents and
images, if any are available. This copy is confidential personal and health information. Send it only to the person it is about, or to
someone the law allows, and check who is asking before you do.
"""


def record_zip(db, clinic, pid, files_root):
    data = record_data(db, clinic["id"], pid)
    buf = io.BytesIO()
    notes = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", README.format(clinic=clinic["name"], day=_today(clinic).isoformat()))
        z.writestr("record.json", json.dumps(data, indent=2, ensure_ascii=False, default=str))
        total = 0
        for f in data["patient_files"]:
            row = db.execute("SELECT * FROM patient_files WHERE id = ? AND clinic_id = ?", (f["id"], clinic["id"])).fetchone()
            try:
                path = filesvc.path_for(files_root, row)
            except filesvc.FileError:
                path = None
            if not path or not path.exists():
                notes.append(f"File {f['id']} ({f['original_name']}) was not available.")
                continue
            size = path.stat().st_size
            if total + size > MAX_ZIP_FILE_BYTES:
                notes.append(f"File {f['id']} ({f['original_name']}) was left out because the copy would be too large. Send it separately.")
                continue
            total += size
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f["original_name"] or "file")[:80]
            z.write(path, f"files/{f['id']}-{safe}")
        if notes:
            z.writestr("NOT_INCLUDED.txt", "\n".join(notes) + "\n")
    return buf.getvalue(), notes


# =================================================================================================== anonymise a person
def anonymise_check(db, clinic, pid):
    """The reasons this person cannot be anonymised yet, as a list of sentences. Empty means it can go ahead."""
    cid = clinic["id"]
    p = P.get(db, cid, pid)
    if not p:
        raise LookupError("patient")
    why = []
    if p["anonymised_on"]:
        why.append("This person has already been anonymised.")
        return why
    bal = billing.totals(db, cid, pid)["balance"]
    if bal != 0:
        why.append("The account is not settled. Collect, refund or write off the balance first, because the clinic needs to know who owes or is owed.")
    future = db.execute("""SELECT COUNT(*) FROM appointments WHERE clinic_id = ? AND patient_id = ? AND status = 'scheduled'
                           AND start_at >= ?""", (cid, pid, _today(clinic).isoformat())).fetchone()[0]
    if future:
        why.append("There are appointments still booked. Cancel or complete them first.")
    deps = db.execute("SELECT COUNT(*) FROM patients WHERE clinic_id = ? AND guarantor_id = ?", (cid, pid)).fetchone()[0]
    if deps:
        why.append("Other patients list this person as their family head. Change that first.")
    open_claims = db.execute("SELECT COUNT(*) FROM claims WHERE clinic_id = ? AND patient_id = ? AND status IN ('draft','submitted','partly_paid')",
                             (cid, pid)).fetchone()[0]
    if open_claims:
        why.append("An insurance claim is still open. Close it first.")
    open_visits = db.execute("SELECT COUNT(*) FROM visits WHERE clinic_id = ? AND patient_id = ? AND status IN ('planned','in')", (cid, pid)).fetchone()[0]
    if open_visits:
        why.append("A visit is still open (planned, or the person is here now). Finish or cancel it first.")
    open_labs = db.execute("SELECT COUNT(*) FROM lab_orders WHERE clinic_id = ? AND patient_id = ? AND status IN ('ordered','collected','resulted')",
                           (cid, pid)).fetchone()[0]
    if open_labs:
        why.append("A lab test is still open (not yet resulted and checked). Finish or cancel it first.")
    if db.execute("SELECT 1 FROM clinic_referrals WHERE clinic_id = ? AND patient_id = ? AND status IN ('waiting','accepted','booked')", (cid, pid)).fetchone():
        why.append("A specialty clinic referral is still open. Record its outcome or cancel it first.")      # 0.96
    open_imaging = db.execute("SELECT COUNT(*) FROM imaging_orders WHERE clinic_id = ? AND patient_id = ? AND status IN ('ordered','performed','reported')",
                              (cid, pid)).fetchone()[0]
    if open_imaging:
        why.append("An imaging exam is still open (not yet reported and checked). Finish or cancel it first.")
    open_theatre = db.execute("SELECT COUNT(*) FROM theatre_cases WHERE clinic_id = ? AND patient_id = ? AND status IN ('booked','in_theatre','operating','finished')",
                              (cid, pid)).fetchone()[0]
    if open_theatre:
        why.append("A theatre case is still open (not yet done or cancelled). Finish or cancel it first.")
    return why


def anonymise(db, clinic, user_id, pid, reason, confirm, request_id=None):
    """Remove the person's identity from the record, keeping the clinical and money history that clinics must usually keep.
    This cannot be undone. Free text written in notes may still mention the person, so it is not a guarantee of anonymity."""
    cid = clinic["id"]
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise PrivacyError("Say why the person is being anonymised.")
    if (confirm or "").strip().upper() != ANONYMISE_WORD:
        raise PrivacyError(f"Type {ANONYMISE_WORD} to confirm. It cannot be undone.")
    why = anonymise_check(db, clinic, pid)
    if why:
        raise PrivacyError(why[0])
    if request_id:                                                       # check this before changing anything
        req = get_request(db, cid, request_id)
        if not req or req["status"] != "open" or (req["patient_id"] and req["patient_id"] != pid):
            raise PrivacyError("That request is not open for this person.")
        if not req["identity_checked"]:
            raise PrivacyError("Check who is asking, and tick that you did, before acting on the request.")
    p = P.get(db, cid, pid)
    year = (p["dob"] or "")[:4]
    dob = f"{year}-01-01" if re.fullmatch(r"\d{4}", year) else None          # only the year of birth is kept
    db.execute("""UPDATE patients SET first_name = 'Anonymised', last_name = ?, dob = ?, gender = '', phone = '', email = NULL, address = NULL,
                  guarantor_id = NULL, notes = NULL, reminders_ok = 0, offers_ok = 0, status = 'archived', anonymised_on = ?,
                  updated_at = datetime('now') WHERE id = ? AND clinic_id = ?""",
               (f"#{pid}", dob, _today(clinic).isoformat(), pid, cid))
    db.execute("UPDATE appointments SET notes = NULL WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE messages SET body = '[removed]' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE staff_messages SET body = '[removed]' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE saved_cards SET status = 'removed', token = '', email = NULL, removed_reason = 'Record anonymised' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE calls SET from_number = CASE WHEN direction = 'in' THEN '' ELSE from_number END, "
               "to_number = CASE WHEN direction = 'out' THEN '' ELSE to_number END WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE consents SET signer_name = 'Anonymised' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE patient_cover SET holder_name = NULL, member_no = NULL WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE treatment_plans SET signer_name = NULL WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE patient_files SET archived = 1 WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("""UPDATE booking_requests SET first_name = 'Anonymised', last_name = '', phone = '', email = NULL, note = NULL, reason = '[removed]'
                  WHERE clinic_id = ? AND patient_id = ?""", (cid, pid))
    db.execute("UPDATE intake_submissions SET answers = '{}' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE patient_links SET revoked = 1 WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE data_requests SET requester = 'Anonymised', details = NULL WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE letters SET body = '[removed]', addressee = NULL WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE contact_log SET summary = '[removed]', outcome = NULL WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE tasks SET title = '[removed]', detail = NULL, close_note = NULL WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE external_results SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE external_orders SET note = '', reason = '', ordered_by = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE visits SET reason = '', location = '', note = '', payer_ref = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE lab_alerts SET told = '(removed)' WHERE clinic_id = ? AND patient_id = ? AND told != ''", (cid, pid))
    db.execute("UPDATE imaging_alerts SET told = '(removed)', action = '(removed)' WHERE clinic_id = ? AND patient_id = ? AND told != ''", (cid, pid))   # 0.164
    db.execute("UPDATE ambulance_arrivals SET summary = '', crew_name = '(removed)' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))   # 0.165
    db.execute("UPDATE pressure_ulcers SET site = '(removed)' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))   # 0.168
    db.execute("DELETE FROM patient_identifiers WHERE clinic_id = ? AND patient_id = ?", (cid, pid))   # 0.231: Ghana Card, NHIS and other numbers
    db.execute("""UPDATE handover_entries SET situation = '(removed)', background = '', assessment = '(removed)', recommendation = '(removed)'
                  WHERE clinic_id = ? AND patient_id = ?""", (cid, pid))   # 0.169
    db.execute("UPDATE falls_assessments SET reason = '(removed)' WHERE clinic_id = ? AND patient_id = ? AND reason != ''", (cid, pid))   # 0.170
    db.execute("UPDATE delirium_screens SET reason = '(removed)' WHERE clinic_id = ? AND patient_id = ? AND reason != ''", (cid, pid))   # 0.172
    db.execute("UPDATE neuro_obs SET reason = '(removed)' WHERE clinic_id = ? AND patient_id = ? AND reason != ''", (cid, pid))   # 0.244
    db.execute("UPDATE wound_reviews SET note = CASE WHEN note != '' THEN '(removed)' ELSE note END, "
               "dressing = CASE WHEN dressing != '' THEN '(removed)' ELSE dressing END WHERE clinic_id = ? AND patient_id = ?", (cid, pid))   # 0.246
    db.execute("UPDATE wounds SET site = '(removed)' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))   # 0.246
    db.execute("UPDATE bowel_movements SET note = '', colour = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))   # 0.247
    db.execute("UPDATE glucose_readings SET action = '(removed)' WHERE clinic_id = ? AND patient_id = ? AND action != ''", (cid, pid))   # 0.248
    db.execute("UPDATE clinic_referrals SET reason = '(removed)' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))      # 0.96
    db.execute("UPDATE patient_problems SET title = '(removed)' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))      # 0.99: the code stays
    db.execute("UPDATE lab_result_changes SET reason = '' WHERE clinic_id = ? AND order_id IN (SELECT id FROM lab_orders WHERE clinic_id = ? AND patient_id = ?)",
               (cid, cid, pid))
    db.execute("UPDATE imaging_orders SET indication = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE nursing_notes SET body = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE nursing_care_items SET instruction = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE surgery_waiting SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE pregnancies SET risk_note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE anc_contacts SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE deliveries SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))
    db.execute("UPDATE postnatal_contacts SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.119
    db.execute("UPDATE newborn_checks SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.120
    db.execute("UPDATE fp_visits SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.123
    db.execute("UPDATE cwc_visits SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.125
    db.execute("UPDATE tb_cases SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.126
    db.execute("UPDATE malaria_cases SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.129
    db.execute("UPDATE deaths SET external_how = '', surgery_reason = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.142
    db.execute("""UPDATE death_reviews SET summary = 'Removed', factors = '' WHERE clinic_id = ?
                  AND death_id IN (SELECT id FROM deaths WHERE clinic_id = ? AND patient_id = ?)""", (cid, cid, pid))     # 0.144
    db.execute("""UPDATE perinatal_reviews SET summary = 'Removed', factors = '' WHERE clinic_id = ? AND (death_id IN (SELECT id FROM deaths WHERE clinic_id = ?
                  AND patient_id = ?) OR birth_id IN (SELECT id FROM births WHERE clinic_id = ? AND patient_id = ?))""", (cid, cid, pid, cid, pid))     # 0.151
    db.execute("""UPDATE civil_notices SET reference = '' WHERE clinic_id = ? AND (death_id IN (SELECT id FROM deaths WHERE clinic_id = ?
                  AND patient_id = ?) OR birth_id IN (SELECT id FROM births WHERE clinic_id = ? AND patient_id = ?))""", (cid, cid, pid, cid, pid))     # 0.152
    db.execute("UPDATE blood_groupings SET sample_ref = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.153
    db.execute("UPDATE sickle_tests SET sample_ref = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.159
    db.execute("UPDATE sickle_reviews SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.159
    db.execute("UPDATE hiv_cases SET regimen = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.160
    db.execute("UPDATE hiv_counselling SET note = '' WHERE clinic_id = ? AND case_id IN (SELECT id FROM hiv_cases WHERE clinic_id = ? AND patient_id = ?)",
               (cid, cid, pid))     # 0.160
    db.execute("""UPDATE anaesthetic_records SET plan_note = '', complications = '' WHERE clinic_id = ?
                  AND case_id IN (SELECT id FROM theatre_cases WHERE clinic_id = ? AND patient_id = ?)""", (cid, cid, pid))     # 0.162
    db.execute("UPDATE transfusions SET note = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.154
    db.execute("UPDATE labour_records SET risk_factors = '' WHERE clinic_id = ? AND patient_id = ?", (cid, pid))     # 0.143
    db.execute("""UPDATE labour_observations SET assessment = '', plan = '' WHERE clinic_id = ?
                  AND labour_id IN (SELECT id FROM labour_records WHERE clinic_id = ? AND patient_id = ?)""", (cid, cid, pid))     # 0.143
    db.execute("""UPDATE tb_contacts SET name = 'Contact', contact_patient_id = NULL WHERE clinic_id = ?
                  AND case_id IN (SELECT id FROM tb_cases WHERE clinic_id = ? AND patient_id = ?)""", (cid, cid, pid))     # 0.128
    db.execute("UPDATE tb_contacts SET name = 'Contact', contact_patient_id = NULL WHERE clinic_id = ? AND contact_patient_id = ?", (cid, pid))
    db.execute("UPDATE imaging_report_changes SET reason = '' WHERE clinic_id = ? AND order_id IN (SELECT id FROM imaging_orders WHERE clinic_id = ? AND patient_id = ?)",
               (cid, cid, pid))
    db.execute("UPDATE dispenses SET safety_reason = '' WHERE clinic_id = ? AND patient_id = ? AND safety_reason IS NOT NULL", (cid, pid))
    db.execute("UPDATE repeat_series SET hold_reason = '[removed]' WHERE clinic_id = ? AND patient_id = ? AND hold_reason != ''", (cid, pid))   # 0.178
    db.execute("UPDATE repeat_series SET end_reason = '[removed]' WHERE clinic_id = ? AND patient_id = ? AND end_reason != ''", (cid, pid))
    db.execute("""UPDATE repeat_issues SET early_reason = '[removed]' WHERE clinic_id = ? AND early_reason != ''
                  AND series_id IN (SELECT id FROM repeat_series WHERE clinic_id = ? AND patient_id = ?)""", (cid, cid, pid))
    db.execute("UPDATE dispense_owings SET safety_reason = '' WHERE clinic_id = ? AND patient_id = ? AND safety_reason IS NOT NULL", (cid, pid))   # 0.179
    db.execute("""UPDATE theatre_count_resolutions SET note = '[removed]' WHERE clinic_id = ?
                  AND case_id IN (SELECT id FROM theatre_cases WHERE clinic_id = ? AND patient_id = ?)""", (cid, cid, pid))   # 0.180
    db.execute("UPDATE theatre_item_uses SET return_reason = '[removed]' WHERE clinic_id = ? AND patient_id = ? AND return_reason != ''", (cid, pid))   # 0.181
    db.execute("UPDATE dispense_owings SET close_reason = '[removed]' WHERE clinic_id = ? AND patient_id = ? AND close_reason != ''", (cid, pid))
    webhooks.redact_patient(db, cid, pid)
    audit.log(db, cid, user_id, "patient.anonymise", "patient", pid, reason[:120])
    if request_id:
        close_request(db, clinic, user_id, request_id, "done", "Person anonymised. " + reason)
    row = db.execute("SELECT * FROM patients WHERE id = ?", (pid,)).fetchone()
    webhooks.emit(db, cid, "patient.updated", serialize.patient(row))


# ====================================================================================================== requests register
def add_request(db, clinic, user_id, patient_id, requester, kind, received_on=None, due_on=None, details=None, identity_checked=False):
    cid = clinic["id"]
    if kind not in REQUEST_KINDS:
        raise PrivacyError("Pick what the person is asking for.")
    requester = (requester or "").strip()[:120]
    if patient_id:
        p = P.get(db, cid, patient_id)
        if not p:
            raise PrivacyError("That patient was not found.")
        requester = requester or f"{p['first_name']} {p['last_name']}"
    if not requester:
        raise PrivacyError("Say who is asking.")
    try:
        got = parse_date(received_on) if received_on else _today(clinic)
        due = parse_date(due_on) if due_on else got + timedelta(days=DEFAULT_REPLY_DAYS)
    except ValueError:
        raise PrivacyError("Enter the dates like 2026-10-24.")
    if due < got:
        raise PrivacyError("The reply date cannot be before the day the request arrived.")
    cur = db.execute("""INSERT INTO data_requests(clinic_id, patient_id, requester, kind, received_on, due_on, identity_checked, details, created_by)
                        VALUES (?,?,?,?,?,?,?,?,?)""",
                     (cid, patient_id or None, requester, kind, got.isoformat(), due.isoformat(), 1 if identity_checked else 0,
                      (details or "").strip()[:1000] or None, user_id))
    audit.log(db, cid, user_id, "request.add", "data_request", cur.lastrowid, kind)
    return cur.lastrowid


def get_request(db, cid, rid):
    return db.execute("""SELECT r.*, p.first_name, p.last_name, u.display_name AS handler FROM data_requests r
                         LEFT JOIN patients p ON p.id = r.patient_id LEFT JOIN users u ON u.id = r.handled_by
                         WHERE r.id = ? AND r.clinic_id = ?""", (rid, cid)).fetchone()


def list_requests(db, clinic, status=None):
    rows = db.execute("""SELECT r.*, p.first_name, p.last_name FROM data_requests r LEFT JOIN patients p ON p.id = r.patient_id
                         WHERE r.clinic_id = ? AND (CAST(? AS TEXT) IS NULL OR r.status = ?)
                         ORDER BY CASE r.status WHEN 'open' THEN 0 ELSE 1 END, r.due_on, r.id DESC""",
                      (clinic["id"], status, status)).fetchall()
    today = _today(clinic).isoformat()
    return [dict(r, overdue=(r["status"] == "open" and r["due_on"] < today),
                 days_left=(parse_date(r["due_on"]) - parse_date(today)).days if r["status"] == "open" else None) for r in rows]


def set_identity_checked(db, clinic, user_id, rid, value=True):
    row = get_request(db, clinic["id"], rid)
    if not row:
        raise LookupError("request")
    db.execute("UPDATE data_requests SET identity_checked = ? WHERE id = ?", (1 if value else 0, rid))
    audit.log(db, clinic["id"], user_id, "request.identity", "data_request", rid)


def close_request(db, clinic, user_id, rid, status, outcome):
    row = get_request(db, clinic["id"], rid)
    if not row:
        raise LookupError("request")
    if status not in ("done", "refused"):
        raise PrivacyError("Choose done or refused.")
    outcome = (outcome or "").strip()
    if len(outcome) < 5:
        raise PrivacyError("Write what was done, or why it was refused.")
    if row["status"] != "open":
        raise PrivacyError("That request is already closed.")
    if status == "done" and row["kind"] in ("access", "erasure", "portability", "correction") and not row["identity_checked"]:
        raise PrivacyError("Check who is asking before you act on or close this kind of request, and tick that you did.")
    db.execute("UPDATE data_requests SET status = ?, outcome = ?, closed_on = ?, handled_by = ? WHERE id = ?",
               (status, outcome[:1000], _today(clinic).isoformat(), user_id, rid))
    audit.log(db, clinic["id"], user_id, "request." + status, "data_request", rid)


def reopen_request(db, clinic, user_id, rid):
    row = get_request(db, clinic["id"], rid)
    if not row:
        raise LookupError("request")
    if row["status"] == "open":
        raise PrivacyError("That request is already open.")
    db.execute("UPDATE data_requests SET status = 'open', closed_on = NULL WHERE id = ?", (rid,))
    audit.log(db, clinic["id"], user_id, "request.reopen", "data_request", rid)


# ================================================================================================================ incidents
def _now_text(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def deadline(found_at):
    """When a 72-hour reporting clock started at `found_at` runs out (clinic local time, as text)."""
    return (datetime.strptime(found_at, "%Y-%m-%d %H:%M") + timedelta(hours=BREACH_CLOCK_HOURS)).strftime("%Y-%m-%d %H:%M")


def add_incident(db, clinic, user_id, title, what_happened, data_involved=None, occurred_on=None, found_at=None, people_affected=None, risk="low"):
    title = (title or "").strip()[:120]
    what = (what_happened or "").strip()
    if not title or len(what) < 10:
        raise PrivacyError("Give it a short title and say what happened.")
    if risk not in ("low", "medium", "high"):
        raise PrivacyError("Pick the risk level.")
    found = _now_text(clinic)
    if found_at:
        try:
            found = datetime.strptime(found_at.replace("T", " "), "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
        except ValueError:
            raise PrivacyError("Enter when you found out like 2026-10-24 14:30.")
    if found > _now_text(clinic):
        raise PrivacyError("You cannot have found out in the future.")
    if occurred_on:
        try:
            parse_date(occurred_on)
        except ValueError:
            raise PrivacyError("Enter the date it happened like 2026-10-24.")
    try:
        people = int(people_affected) if str(people_affected or "").strip() else None
        if people is not None and people < 0:
            raise ValueError
    except ValueError:
        raise PrivacyError("The number of people must be a whole number, or blank if you do not know.")
    cur = db.execute("""INSERT INTO incidents(clinic_id, title, occurred_on, found_at, what_happened, data_involved, people_affected, risk, created_by)
                        VALUES (?,?,?,?,?,?,?,?,?)""",
                     (clinic["id"], title, occurred_on or None, found, what[:2000], (data_involved or "").strip()[:500] or None, people, risk, user_id))
    audit.log(db, clinic["id"], user_id, "incident.add", "incident", cur.lastrowid, risk)
    return cur.lastrowid


def get_incident(db, cid, iid):
    return db.execute("SELECT * FROM incidents WHERE id = ? AND clinic_id = ?", (iid, cid)).fetchone()


def incident_view(clinic, row):
    """The row with its reporting clock worked out."""
    d = dict(row)
    d["clock_ends"] = deadline(row["found_at"])
    now = _now_text(clinic)
    needs_report = row["risk"] != "low" and not row["regulator_told"] and row["status"] == "open"
    d["clock_running"] = needs_report
    d["clock_late"] = needs_report and now > d["clock_ends"]
    hours = (datetime.strptime(d["clock_ends"], "%Y-%m-%d %H:%M") - datetime.strptime(now, "%Y-%m-%d %H:%M")).total_seconds() / 3600
    d["hours_left"] = round(hours)
    return d


def list_incidents(db, clinic):
    rows = db.execute("SELECT * FROM incidents WHERE clinic_id = ? ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, found_at DESC",
                      (clinic["id"],)).fetchall()
    return [incident_view(clinic, r) for r in rows]


def update_incident(db, clinic, user_id, iid, risk, people_affected, regulator_told, regulator_on, patients_told, patients_on, actions):
    row = get_incident(db, clinic["id"], iid)
    if not row:
        raise LookupError("incident")
    if row["status"] == "closed":
        raise PrivacyError("That incident is closed. Reopen it to change it.")
    if risk not in ("low", "medium", "high"):
        raise PrivacyError("Pick the risk level.")
    try:
        people = int(people_affected) if str(people_affected or "").strip() else None
        if people is not None and people < 0:
            raise ValueError
    except ValueError:
        raise PrivacyError("The number of people must be a whole number, or blank if you do not know.")
    today = _today(clinic).isoformat()
    for flag, day in ((regulator_told, regulator_on), (patients_told, patients_on)):
        if day:
            try:
                parse_date(day)
            except ValueError:
                raise PrivacyError("Enter dates like 2026-10-24.")
    db.execute("""UPDATE incidents SET risk = ?, people_affected = ?, regulator_told = ?, regulator_on = ?, patients_told = ?, patients_on = ?, actions = ?
                  WHERE id = ?""",
               (risk, people, 1 if regulator_told else 0, (regulator_on or (today if regulator_told else None)) or None,
                1 if patients_told else 0, (patients_on or (today if patients_told else None)) or None, (actions or "").strip()[:2000] or None, iid))
    audit.log(db, clinic["id"], user_id, "incident.update", "incident", iid, risk)


def close_incident(db, clinic, user_id, iid, closing=True):
    row = get_incident(db, clinic["id"], iid)
    if not row:
        raise LookupError("incident")
    if closing:
        if row["status"] == "closed":
            raise PrivacyError("That incident is already closed.")
        if not (row["actions"] or "").strip():
            raise PrivacyError("Write down what was done about it before closing it.")
        db.execute("UPDATE incidents SET status = 'closed', closed_on = ? WHERE id = ?", (_today(clinic).isoformat(), iid))
        audit.log(db, clinic["id"], user_id, "incident.close", "incident", iid)
    else:
        db.execute("UPDATE incidents SET status = 'open', closed_on = NULL WHERE id = ?", (iid,))
        audit.log(db, clinic["id"], user_id, "incident.reopen", "incident", iid)


# ===================================================================================================== keeping records too long
def set_retention(db, clinic, user_id, years):
    try:
        n = int(years)
    except (TypeError, ValueError):
        raise PrivacyError("Enter the number of years.")
    if not 1 <= n <= 60:
        raise PrivacyError("Enter a number of years from 1 to 60.")
    db.execute("UPDATE clinics SET retention_years = ? WHERE id = ?", (n, clinic["id"]))
    audit.log(db, clinic["id"], user_id, "settings.retention", detail=str(n))


def retention_candidates(db, clinic, limit=300):
    """People whose last activity is older than the clinic's chosen period and whose account is settled. For review, never automatic."""
    years = clinic["retention_years"] or 10
    today = _today(clinic)
    try:
        cutoff = today.replace(year=today.year - years)
    except ValueError:
        cutoff = today.replace(year=today.year - years, day=28)
    cid = clinic["id"]
    # 0.57: one grouped query per kind of activity instead of five lookups per patient (over four minutes at 20,000 patients).
    last = {}
    for sql in ("SELECT patient_id, MAX(substr(start_at, 1, 10)) FROM appointments WHERE clinic_id = ? AND start_at IS NOT NULL GROUP BY patient_id",
                "SELECT patient_id, MAX(done_on) FROM procedures WHERE clinic_id = ? AND status = 'done' GROUP BY patient_id",
                "SELECT patient_id, MAX(received_on) FROM payments WHERE clinic_id = ? GROUP BY patient_id",
                "SELECT patient_id, MAX(substr(created_at, 1, 10)) FROM clinical_notes WHERE clinic_id = ? GROUP BY patient_id",
                "SELECT patient_id, MAX(substr(created_at, 1, 10)) FROM messages WHERE clinic_id = ? GROUP BY patient_id"):
        for pid, day in db.execute(sql, (cid,)):
            if day and day > last.get(pid, ""):
                last[pid] = day
    found = []
    for r in db.execute("""SELECT id, first_name, last_name, status, created_at FROM patients
                           WHERE clinic_id = ? AND anonymised_on IS NULL""", (cid,)):
        last_on = max(last.get(r["id"], "0000"), (r["created_at"] or "0000")[:10])
        if last_on < cutoff.isoformat():
            found.append((last_on, r))
    found.sort(key=lambda t: (t[0], t[1]["id"]))
    balances = billing.all_balances(db, cid)
    out = []
    for last_on, r in found[:limit]:
        bal = balances.get(r["id"], (0, 0))[0]
        out.append(dict(r, last_on=last_on, balance=bal, ready=(bal == 0)))
    return out, cutoff.isoformat()


# =============================================================================================================== who looked
def access_log(db, cid, pid, limit=300):
    return db.execute("""SELECT a.*, u.display_name AS user_name FROM audit_log a LEFT JOIN users u ON u.id = a.user_id
                         WHERE a.clinic_id = ? AND a.object_type = 'patient' AND a.object_id = ? ORDER BY a.id DESC LIMIT ?""",
                      (cid, pid, limit)).fetchall()


def counts(db, clinic):
    """What needs a manager's eye: open requests (and late ones) and open incidents."""
    today = _today(clinic).isoformat()
    cid = clinic["id"]
    open_req = db.execute("SELECT COUNT(*) FROM data_requests WHERE clinic_id = ? AND status = 'open'", (cid,)).fetchone()[0]
    late = db.execute("SELECT COUNT(*) FROM data_requests WHERE clinic_id = ? AND status = 'open' AND due_on < ?", (cid, today)).fetchone()[0]
    inc = [incident_view(clinic, r) for r in db.execute("SELECT * FROM incidents WHERE clinic_id = ? AND status = 'open'", (cid,))]
    return {"requests_open": open_req, "requests_late": late, "incidents_open": len(inc),
            "incidents_late": sum(1 for i in inc if i["clock_late"])}
