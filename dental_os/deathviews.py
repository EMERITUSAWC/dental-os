"""Death register screens (version 0.141): one person's death page (record a death as the WHO medical certificate of cause of death lays it out,
strike a wrong record out), a printable certificate, and the deaths report for any dates. Clinical staff only (not front desk); recording and striking
need a dentist or a manager, which the service checks."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import civilreg as CR, deathreview as DR, deaths as D, maternity as M, patients as P

bp = Blueprint("deaths", __name__)


def _words():
    return {"places": D.PLACES, "manners": D.MANNERS, "external": D.EXTERNAL, "external_places": D.EXTERNAL_PLACES, "yes_no": D.YES_NO,
            "timings": D.TIMINGS, "death_marks": D.MARKS, "strike_reasons": M.STRIKE_REASONS, "icd_mm": DR.ICD_MM, "icd_mm_types": DR.ICD_MM_TYPES,
            "type_words": DR.TYPE_WORDS, "answers": DR.ANSWERS, "delays": DR.DELAYS, "action_states": DR.ACTION_STATES}


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _whole(text):
    text = (text or "").strip()
    if not text:
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except D.DeathError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/deaths")
@clinical_required
def report():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = D.report(get_db(), g.clinic, start, end)
    except D.DeathError as exc:
        flash(str(exc), "error")
    return render_template("deaths_report.html", r=data, start=start, end=end, **_words())


@bp.get("/deaths/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    d = D.for_patient(get_db(), g.clinic, pid)
    review = DR.for_death(get_db(), g.clinic, d["standing"]["id"]) if d["standing"] else None
    from .services.timeutil import now_local
    still = len(D.open_visits(get_db(), g.clinic["id"], pid, now_local(g.clinic["timezone"]))) if d["standing"] else 0
    waiting = get_db().execute("SELECT COUNT(*) FROM outbox WHERE clinic_id = ? AND patient_id = ? AND status = 'queued'", (g.clinic["id"], pid)).fetchone()[0]
    recalls_on = get_db().execute("SELECT COUNT(*) FROM recalls WHERE clinic_id = ? AND patient_id = ? AND status != 'disabled'", (g.clinic["id"], pid)).fetchone()[0]
    return render_template("deaths_patient.html", p=p, d=d, review=review, still=still, waiting=waiting, recalls_on=recalls_on, **_words())


@bp.post("/deaths/patient/<int:pid>/close")
@clinical_required
def close(pid):
    _patient(pid)
    db = get_db()
    try:
        n = D.close_after_death(db, g.clinic, g.user, pid)
        db.commit()
        flash("The visits still to come are cancelled, recalls are switched off and waiting messages are skipped.", "ok")
    except D.DeathError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("deaths.patient", pid=pid))


@bp.post("/deaths/patient/<int:pid>")
@clinical_required
def record(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: D.record(get_db(), g.clinic, g.user, pid, f.get("died_at") or "", f.get("place") or "",
                                [f.get("cause_" + k) or "" for k in D.LINES], f.get("manner") or "", f.get("surgery") or "", f.get("autopsy") or "",
                                intervals=[f.get("interval_" + k) or "" for k in D.LINES], other_conditions=f.get("other_conditions") or "",
                                external={"on": (f.get("external_on") or "").strip() or None, "how": f.get("external_how") or "",
                                          "place": f.get("external_place") or ""},
                                surgery_on=(f.get("surgery_on") or "").strip() or None, surgery_reason=f.get("surgery_reason") or "",
                                autopsy_used=f.get("autopsy_used") or "", was_pregnant=f.get("was_pregnant") or "",
                                pregnancy_timing=f.get("pregnancy_timing") or "", pregnancy_contributed=f.get("pregnancy_contributed") or "",
                                infant={"multiple": f.get("multiple_birth") or "", "weight_g": _whole(f.get("birth_weight_g")),
                                        "weeks": _whole(f.get("birth_weeks")), "mother_age": _whole(f.get("mother_age"))}),
               "The death is recorded.", url_for("deaths.patient", pid=pid))


@bp.post("/deaths/<int:death_id>/strike")
@clinical_required
def strike(death_id):
    row = get_db().execute("SELECT patient_id FROM deaths WHERE id = ? AND clinic_id = ?", (death_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: D.strike(get_db(), g.clinic, g.user, death_id, request.form.get("reason")), "The death record is struck out.",
               url_for("deaths.patient", pid=row["patient_id"]))


@bp.get("/deaths/<int:death_id>/certificate")
@clinical_required
def certificate(death_id):
    db = get_db()
    row = db.execute("SELECT * FROM deaths WHERE id = ? AND clinic_id = ?", (death_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    certifier = db.execute("SELECT * FROM users WHERE id = ?", (row["certified_by"],)).fetchone()
    return render_template("deaths_certificate.html", p=_patient(row["patient_id"]), r=D._show(row), certifier=certifier, **_words())


# ------------------------------------------------------------------------------------------------------------------- 0.143 death review
def _death_patient(death_id):
    row = get_db().execute("SELECT patient_id FROM deaths WHERE id = ? AND clinic_id = ?", (death_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row["patient_id"]


def _review_patient(review_id):
    row = get_db().execute("""SELECT d.patient_id FROM death_reviews r JOIN deaths d ON d.id = r.death_id AND d.clinic_id = r.clinic_id
                              WHERE r.id = ? AND r.clinic_id = ?""", (review_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row["patient_id"]


@bp.get("/deaths/reviews")
@clinical_required
def reviews():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = DR.summary(get_db(), g.clinic, start, end)
    except D.DeathError as exc:
        flash(str(exc), "error")
    return render_template("deaths_reviews.html", w=DR.worklist(get_db(), g.clinic), s=data, start=start, end=end, **_words())


@bp.post("/deaths/<int:death_id>/review")
@clinical_required
def review(death_id):
    pid = _death_patient(death_id)
    f = request.form
    group = (f.get("icd_mm_group") or "").strip()
    return _do(lambda: DR.add_review(get_db(), g.clinic, g.user, death_id, f.get("summary") or "", f.get("avoidable") or "",
                                     {k: f.get(k) or "" for k in DR.DELAYS}, reviewed_on=(f.get("reviewed_on") or "").strip() or None,
                                     icd_mm_group=_whole(group) if group else None, factors=f.get("factors") or ""),
               "The review is recorded.", url_for("deaths.patient", pid=pid))


@bp.post("/deaths/review/<int:review_id>/strike")
@clinical_required
def review_strike(review_id):
    pid = _review_patient(review_id)
    return _do(lambda: DR.strike_review(get_db(), g.clinic, g.user, review_id, request.form.get("reason")), "The review is struck out.",
               url_for("deaths.patient", pid=pid))


@bp.post("/deaths/review/<int:review_id>/action")
@clinical_required
def review_action(review_id):
    pid = _review_patient(review_id)
    f = request.form
    return _do(lambda: DR.add_action(get_db(), g.clinic, g.user, review_id, f.get("action") or "", f.get("owner") or "", (f.get("due_on") or "").strip()),
               "The action is added.", url_for("deaths.patient", pid=pid))


@bp.post("/deaths/action/<int:action_id>/close")
@clinical_required
def action_close(action_id):
    row = get_db().execute("""SELECT d.patient_id FROM death_review_actions a JOIN death_reviews r ON r.id = a.review_id AND r.clinic_id = a.clinic_id
                              JOIN deaths d ON d.id = r.death_id AND d.clinic_id = r.clinic_id WHERE a.id = ? AND a.clinic_id = ?""",
                           (action_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    back = request.form.get("back") == "list"
    return _do(lambda: DR.close_action(get_db(), g.clinic, g.user, action_id, request.form.get("status") or ""), "The action is closed.",
               url_for("deaths.reviews") if back else url_for("deaths.patient", pid=row["patient_id"]))


@bp.get("/registers/civil")
@clinical_required
def civil():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = CR.report(get_db(), g.clinic, start, end)
    except D.DeathError as exc:
        flash(str(exc), "error")
    return render_template("civil_register.html", w=CR.worklist(get_db(), g.clinic), r=data, start=start, end=end, kinds=CR.KINDS,
                           due_days=CR.DUE_DAYS, today=today.isoformat(), strike_reasons=M.STRIKE_REASONS)


@bp.post("/registers/civil/<any(birth, foetal_death, death):kind>/<int:case_id>")
@clinical_required
def civil_record(kind, case_id):
    try:
        CR.for_case(get_db(), g.clinic, kind, case_id)
    except D.DeathError:
        abort(404)
    f = request.form
    return _do(lambda: CR.record(get_db(), g.clinic, g.user, kind, case_id, f.get("office") or "", (f.get("notified_on") or "").strip() or None,
                                 f.get("reference") or ""), "The notice is recorded.", url_for("deaths.civil"))


@bp.post("/registers/civil/notice/<int:notice_id>/strike")
@clinical_required
def civil_strike(notice_id):
    if not get_db().execute("SELECT 1 FROM civil_notices WHERE id = ? AND clinic_id = ?", (notice_id, g.clinic["id"])).fetchone():
        abort(404)
    return _do(lambda: CR.strike(get_db(), g.clinic, g.user, notice_id, request.form.get("reason")), "The notice is struck out.", url_for("deaths.civil"))
