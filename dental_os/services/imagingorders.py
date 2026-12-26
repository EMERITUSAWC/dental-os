"""Imaging orders and reports (version 0.85). A manager keeps the clinic's list of imaging exams: a code, a name, the kind of exam (X-ray, panoramic,
cone beam CT, CT, MRI, ultrasound) and a price. A clinician orders an exam for a person and can say why. Doing the exam puts the price on the
person's account as finished work ("Imaging exam") when the price is above zero, and can link a picture already uploaded for that person. Someone
writes the report: findings and an impression. A different person must check the report before it is final. A manager can correct a report, and
every correction keeps the report it replaced. A manager can cancel an exam after it is done, which voids the charge. The money goes through the
ordinary account, so a closed accounting period refuses a charge dated inside it. Audit entries say what happened and never carry words typed by
anyone. Taking and viewing the pictures themselves (the imaging bridge, DICOM, the viewer) is older work; this module is the order and the report."""
from . import audit, money, periodlock, treatment
from .billing import _begin
from .timeutil import now_local

CODE, CODE_NAME, CODE_CATEGORY = "IMGEXAM", "Imaging exam", "Imaging"
MODALITIES = {"xray": "X-ray", "opg": "Panoramic (OPG)", "cbct": "Cone beam CT", "ct": "CT", "mri": "MRI", "ultrasound": "Ultrasound", "other": "Other"}
PRIORITIES = {"routine": "Routine", "urgent": "Urgent"}
STATUS_WORDS = {"ordered": "Waiting for the exam", "performed": "Waiting for the report", "reported": "Waiting to be checked",
                "verified": "Final", "cancelled": "Cancelled"}
OPEN = ("ordered", "performed", "reported")
LINKABLE_KINDS = ("xray", "photo", "document")
MAX_INDICATION, MAX_FINDINGS, MAX_IMPRESSION, MAX_REASON = 200, 2000, 500, 200


class ImagingOrderError(Exception):
    pass


def _today(clinic):
    return now_local(clinic["timezone"]).date()


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _text(value):
    return value.strip() if isinstance(value, str) else ""


# ------------------------------------------------------------------------------------------------------------------------------ the list of exams
def get_exam(db, cid, exam_id):
    if not _is_id(exam_id):
        return None
    return db.execute("SELECT * FROM imaging_exams WHERE id = ? AND clinic_id = ?", (exam_id, cid)).fetchone()


def exams(db, cid, active_only=False):
    return db.execute("SELECT * FROM imaging_exams WHERE clinic_id = ?" + (" AND active = 1" if active_only else "") + " ORDER BY name, id",
                      (cid,)).fetchall()


def save_exam(db, clinic, user_id, exam_id, code, name, modality, price_text, active=True):
    """Add an exam (exam_id None) or change one. Returns its id."""
    cid = clinic["id"]
    code = _text(code).upper()
    if not code or len(code) > 20:
        raise ImagingOrderError("Enter a short code for the exam.")
    name = _text(name)
    if not name or len(name) > 80:
        raise ImagingOrderError("Enter the exam name.")
    if modality not in MODALITIES:
        raise ImagingOrderError("Pick a type of exam.")
    try:
        price = money.parse_money(price_text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise ImagingOrderError(str(exc))
    if exam_id is not None and not get_exam(db, cid, exam_id):
        raise ImagingOrderError("Pick an exam from the clinic's list.")
    same = db.execute("SELECT id FROM imaging_exams WHERE clinic_id = ? AND code = ?", (cid, code)).fetchone()
    if same and same["id"] != exam_id:
        raise ImagingOrderError("That code is already used.")
    if exam_id is None:
        exam_id = db.execute("INSERT INTO imaging_exams(clinic_id, code, name, modality, price_p, active) VALUES (?,?,?,?,?,?)",
                             (cid, code, name, modality, price, 1 if active else 0)).lastrowid
    else:
        db.execute("UPDATE imaging_exams SET code = ?, name = ?, modality = ?, price_p = ?, active = ? WHERE id = ? AND clinic_id = ?",
                   (code, name, modality, price, 1 if active else 0, exam_id, cid))
    audit.log(db, cid, user_id, "radiology.exam.save", "imaging_exam", exam_id)
    return exam_id


# ------------------------------------------------------------------------------------------------------------------------------ orders
def get_order(db, cid, order_id):
    if not _is_id(order_id):
        return None
    return db.execute("SELECT * FROM imaging_orders WHERE id = ? AND clinic_id = ?", (order_id, cid)).fetchone()


def _must_find(db, cid, order_id):
    row = get_order(db, cid, order_id)
    if not row:
        raise ImagingOrderError("That order was not found.")
    return row


def _code(db, cid):
    row = db.execute("SELECT id FROM procedure_codes WHERE clinic_id = ? AND code = ?", (cid, CODE)).fetchone()
    if row:
        return row[0]
    return db.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (?,?,?,?,0,0)",
                      (cid, CODE, CODE_NAME, CODE_CATEGORY)).lastrowid


def place(db, clinic, user, patient_id, exam_id, priority="routine", indication=""):
    """Order one exam for one person. Returns the id of the order."""
    cid = clinic["id"]
    if priority not in PRIORITIES:
        raise ImagingOrderError("Pick routine or urgent.")
    indication = _text(indication)
    if len(indication) > MAX_INDICATION:
        raise ImagingOrderError("The reason for the exam is too long.")
    if not _is_id(patient_id) or not db.execute("SELECT 1 FROM patients WHERE id = ? AND clinic_id = ?", (patient_id, cid)).fetchone():
        raise ImagingOrderError("That person was not found.")
    _begin(db)
    exam = get_exam(db, cid, exam_id)
    if not exam or not exam["active"]:
        raise ImagingOrderError("Pick an exam from the clinic's list.")
    if db.execute("SELECT 1 FROM imaging_orders WHERE clinic_id = ? AND patient_id = ? AND exam_id = ? AND status IN ('ordered','performed')",
                  (cid, patient_id, exam["id"])).fetchone():
        raise ImagingOrderError("That exam is already waiting for this person.")
    oid = db.execute("""INSERT INTO imaging_orders(clinic_id, patient_id, exam_id, exam_name, modality, priority, indication, ordered_by)
                        VALUES (?,?,?,?,?,?,?,?)""",
                     (cid, patient_id, exam["id"], exam["name"], exam["modality"], priority, indication, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "radiology.order", "patient", patient_id)
    return oid


def files_for(db, cid, patient_id):
    """The person's own pictures that can be linked to an exam: not archived, a picture or document, and not already linked to a live exam."""
    marks = ",".join("?" * len(LINKABLE_KINDS))
    return db.execute(
        f"""SELECT f.* FROM patient_files f WHERE f.clinic_id = ? AND f.patient_id = ? AND f.archived = 0 AND f.kind IN ({marks})
            AND NOT EXISTS (SELECT 1 FROM imaging_orders o WHERE o.file_id = f.id AND o.status <> 'cancelled')
            ORDER BY f.id DESC""", (cid, patient_id, *LINKABLE_KINDS)).fetchall()


def perform(db, clinic, user, order_id, file_id=None):
    """The exam is done. The price is copied onto the order and put on the account when it is above zero. A picture may be linked."""
    cid = clinic["id"]
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] != "ordered":
        raise ImagingOrderError("That exam has already been done or is closed.")
    if file_id is not None:
        marks = ",".join("?" * len(LINKABLE_KINDS))
        found = _is_id(file_id) and db.execute(
            f"SELECT 1 FROM patient_files WHERE id = ? AND clinic_id = ? AND patient_id = ? AND archived = 0 AND kind IN ({marks})",
            (file_id, cid, row["patient_id"], *LINKABLE_KINDS)).fetchone()
        if not found:
            raise ImagingOrderError("That picture was not found for this person.")
        if db.execute("SELECT 1 FROM imaging_orders WHERE file_id = ? AND status <> 'cancelled'", (file_id,)).fetchone():
            raise ImagingOrderError("That picture is already linked to another exam.")
    exam = get_exam(db, cid, row["exam_id"])
    price = exam["price_p"]
    today = _today(clinic).isoformat()
    proc_id = None
    if price:
        periodlock.check(db, clinic, today, ImagingOrderError)
        proc_id = db.execute(
            """INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
               VALUES (?,?,?,'done',?,?,?,?)""", (cid, row["patient_id"], _code(db, cid), price, today, today, user["id"])).lastrowid
    db.execute("""UPDATE imaging_orders SET status = 'performed', price_p = ?, procedure_id = ?, file_id = ?, performed_by = ?, performed_at = datetime('now')
                  WHERE id = ? AND clinic_id = ?""", (price, proc_id, file_id, user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "radiology.perform", "patient", row["patient_id"])


def _report_text(findings, impression):
    findings, impression = _text(findings), _text(impression)
    if not findings:
        raise ImagingOrderError("Enter the findings.")
    if len(findings) > MAX_FINDINGS:
        raise ImagingOrderError("The findings are too long.")
    if not impression:
        raise ImagingOrderError("Enter the impression.")
    if len(impression) > MAX_IMPRESSION:
        raise ImagingOrderError("The impression is too long.")
    return findings, impression


def report(db, clinic, user, order_id, findings, impression):
    """Write the report: what was seen (findings) and what it means (impression)."""
    cid = clinic["id"]
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] != "performed":
        raise ImagingOrderError("The exam must be done before a report is written.")
    findings, impression = _report_text(findings, impression)
    db.execute("""UPDATE imaging_orders SET status = 'reported', findings = ?, impression = ?, reported_by = ?, reported_at = datetime('now')
                  WHERE id = ? AND clinic_id = ?""", (findings, impression, user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "radiology.report", "patient", row["patient_id"])


def verify(db, clinic, user, order_id):
    """A different person from the one who wrote the report checks it, and it becomes final."""
    cid = clinic["id"]
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] != "reported":
        raise ImagingOrderError("There is no report waiting to be checked.")
    if row["reported_by"] == user["id"]:
        raise ImagingOrderError("A different person must check the report.")
    db.execute("UPDATE imaging_orders SET status = 'verified', verified_by = ?, verified_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "radiology.verify", "patient", row["patient_id"])


def correct(db, clinic, user, order_id, findings, impression, reason):
    """A manager changes a report that has been written. The report it replaces is kept, with the reason."""
    cid = clinic["id"]
    if user["role"] != "manager":
        raise ImagingOrderError("Only a manager can correct a report.")
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] not in ("reported", "verified"):
        raise ImagingOrderError("Only a report that has been written can be corrected.")
    reason = _text(reason)
    if len(reason) < 3:
        raise ImagingOrderError("Say why it is being corrected.")
    if len(reason) > MAX_REASON:
        raise ImagingOrderError("The reason is too long.")
    findings, impression = _report_text(findings, impression)
    db.execute("""INSERT INTO imaging_report_changes(clinic_id, order_id, old_findings, old_impression, new_findings, new_impression, reason, changed_by)
                  VALUES (?,?,?,?,?,?,?,?)""", (cid, row["id"], row["findings"], row["impression"], findings, impression, reason, user["id"]))
    db.execute("UPDATE imaging_orders SET findings = ?, impression = ? WHERE id = ? AND clinic_id = ?", (findings, impression, row["id"], cid))
    audit.log(db, cid, user["id"], "radiology.correct", "patient", row["patient_id"])


def cancel(db, clinic, user, order_id, reason=""):
    """Cancel an exam that has no report yet. Before it is done anyone clinical can; after it, a manager with a reason, and the charge is voided."""
    cid = clinic["id"]
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] == "cancelled":
        raise ImagingOrderError("That exam is already cancelled.")
    if row["status"] in ("reported", "verified"):
        raise ImagingOrderError("An exam with a report cannot be cancelled. Correct the report instead.")
    if row["status"] == "performed":
        if user["role"] != "manager":
            raise ImagingOrderError("Only a manager can cancel an exam after it is done.")
        reason = _text(reason)
        if len(reason) < 3:
            raise ImagingOrderError("Say why it is being cancelled.")
        if row["procedure_id"]:
            work = db.execute("SELECT status FROM procedures WHERE id = ? AND clinic_id = ?", (row["procedure_id"], cid)).fetchone()
            if work and work["status"] == "done":
                try:
                    treatment.void(db, cid, user["id"], row["procedure_id"], reason)
                except treatment.TreatmentError as exc:
                    raise ImagingOrderError(str(exc))
    db.execute("UPDATE imaging_orders SET status = 'cancelled', cancelled_by = ?, cancelled_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "radiology.cancel", "patient", row["patient_id"])


# ------------------------------------------------------------------------------------------------------------------------------ lists
def worklist(db, clinic, modality=None):
    """Orders still moving (waiting for the exam, the report or the check): urgent first, then oldest. Optionally one type of exam only."""
    cid = clinic["id"]
    sql = """SELECT o.*, p.first_name, p.last_name FROM imaging_orders o JOIN patients p ON p.id = o.patient_id
             WHERE o.clinic_id = ? AND p.clinic_id = ? AND o.status IN ('ordered','performed','reported')"""
    args = [cid, cid]
    if modality is not None:
        sql += " AND o.modality = ?"
        args.append(modality)
    rows = db.execute(sql + " ORDER BY CASE o.priority WHEN 'urgent' THEN 0 ELSE 1 END, o.id", args).fetchall()
    return [dict(r, patient=f"{r['first_name']} {r['last_name']}") for r in rows]


def old_reports(db, cid, patient_id):
    """0.235: imaging reports brought in from the old system, newest first."""
    return db.execute("""SELECT * FROM old_imaging_reports WHERE clinic_id = ? AND patient_id = ? ORDER BY COALESCE(done_at, '') DESC, id DESC""",
                      (cid, patient_id)).fetchall()


def for_patient(db, cid, patient_id):
    """Every order for one person, newest first, with how many times its report was corrected and the name of the linked picture."""
    return db.execute(
        """SELECT o.*, (SELECT COUNT(*) FROM imaging_report_changes c WHERE c.order_id = o.id AND c.clinic_id = o.clinic_id) AS corrections,
                  f.original_name AS file_name
           FROM imaging_orders o LEFT JOIN patient_files f ON f.id = o.file_id AND f.clinic_id = o.clinic_id
           WHERE o.clinic_id = ? AND o.patient_id = ? ORDER BY o.id DESC""", (cid, patient_id)).fetchall()


def changes(db, cid, order_id):
    """The corrections of one report, oldest first."""
    return db.execute("SELECT * FROM imaging_report_changes WHERE clinic_id = ? AND order_id = ? ORDER BY id", (cid, order_id)).fetchall()


# ------------------------------------------------------------------------------------------------------------------------------ report templates (0.113)
MAX_TEMPLATE_NAME = 80


def get_template(db, cid, template_id):
    if not _is_id(template_id):
        return None
    return db.execute("SELECT * FROM imaging_report_templates WHERE id = ? AND clinic_id = ?", (template_id, cid)).fetchone()


def templates(db, cid, exam_id=None, active_only=False):
    """The clinic's report templates, by exam then name; only one exam's when exam_id is given."""
    sql = """SELECT t.*, e.name AS exam_name, e.code AS exam_code FROM imaging_report_templates t
             JOIN imaging_exams e ON e.id = t.exam_id AND e.clinic_id = t.clinic_id WHERE t.clinic_id = ?"""
    args = [cid]
    if exam_id is not None:
        sql += " AND t.exam_id = ?"
        args.append(exam_id)
    if active_only:
        sql += " AND t.active = 1"
    return db.execute(sql + " ORDER BY lower(e.name), e.id, lower(t.name), t.id", args).fetchall()


def save_template(db, clinic, user, template_id, exam_id, name, findings, impression, active=True):
    """A manager adds a template for an exam (template_id None) or changes one. Returns its id. The exam of a template cannot change."""
    cid = clinic["id"]
    if user["role"] != "manager":
        raise ImagingOrderError("Only a manager can change report templates.")
    if template_id is not None:
        row = get_template(db, cid, template_id)
        if not row:
            raise ImagingOrderError("That template was not found.")
        exam_id = row["exam_id"]
    elif not get_exam(db, cid, exam_id):
        raise ImagingOrderError("Pick an exam from the clinic's list.")
    name = _text(name)
    if not name or len(name) > MAX_TEMPLATE_NAME:
        raise ImagingOrderError("Give the template a name of up to 80 characters.")
    findings, impression = _report_text(findings, impression)
    same = db.execute("SELECT id FROM imaging_report_templates WHERE clinic_id = ? AND exam_id = ? AND lower(name) = lower(?)", (cid, exam_id, name)).fetchone()
    if same and same["id"] != template_id:
        raise ImagingOrderError("That exam already has a template with that name.")
    if template_id is None:
        template_id = db.execute("""INSERT INTO imaging_report_templates(clinic_id, exam_id, name, findings, impression, active) VALUES (?,?,?,?,?,?)""",
                                 (cid, exam_id, name, findings, impression, 1 if active else 0)).lastrowid
        action = "radiology.template.add"
    else:
        db.execute("""UPDATE imaging_report_templates SET name = ?, findings = ?, impression = ?, active = ? WHERE id = ? AND clinic_id = ?""",
                   (name, findings, impression, 1 if active else 0, template_id, cid))
        action = "radiology.template.save"
    audit.log(db, cid, user["id"], action, "imaging_report_template", template_id)
    return template_id


def start_from(db, cid, order, template_id):
    """The wording a report on this order starts from: a template of the order's own exam that is in use, or empty."""
    row = get_template(db, cid, template_id)
    if not row or not row["active"] or row["exam_id"] != order["exam_id"]:
        return {"findings": "", "impression": "", "template": None}
    return {"findings": row["findings"], "impression": row["impression"], "template": dict(row)}
