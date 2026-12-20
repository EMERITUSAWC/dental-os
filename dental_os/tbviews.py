"""TB treatment register screens (version 0.126): the register of open cases, one person's TB page (register a case, record tests, record the
outcome, strike out) and the cohort report. Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import maternity as M, patients as P, tb as TB

bp = Blueprint("tb", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except TB.TBError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _words():
    return {"sites": TB.SITES, "history": TB.HISTORY, "hiv": TB.HIV, "tests": TB.TESTS, "results": TB.RESULTS, "outcomes": TB.OUTCOMES,
            "strike_reasons": M.STRIKE_REASONS, "how": TB.HOW, "screens": TB.SCREENS, "preventive": TB.PREVENTIVE}


def _case_patient(case_id):
    row = get_db().execute("SELECT patient_id FROM tb_cases WHERE id = ? AND clinic_id = ?", (case_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row["patient_id"]


@bp.get("/tb")
@clinical_required
def board():
    return render_template("tb_board.html", b=TB.board(get_db(), g.clinic), **_words())


@bp.get("/tb/report")
@clinical_required
def report():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start = request.args.get("start") or today.replace(month=1, day=1).isoformat()
    end = request.args.get("end") or today.isoformat()
    data = None
    try:
        data = TB.cohort(get_db(), g.clinic, start, end)
    except TB.TBError as exc:
        flash(str(exc), "error")
    return render_template("tb_report.html", r=data, start=start, end=end, **_words())


@bp.get("/tb/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("tb_patient.html", p=p, t=TB.for_patient(get_db(), g.clinic, pid), **_words())


@bp.post("/tb/patient/<int:pid>/register")
@clinical_required
def register(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: TB.register(get_db(), g.clinic, g.user, pid, (f.get("started_on") or "").strip(), f.get("site") or "", f.get("confirmed") == "1",
                                   f.get("history") or "", hiv=f.get("hiv") or "", registered_on=(f.get("registered_on") or "").strip() or None,
                                   note=f.get("note")),
               "The TB case is registered.", url_for("tb.patient", pid=pid))


@bp.post("/tb/case/<int:case_id>/test")
@clinical_required
def test(case_id):
    pid = _case_patient(case_id)
    f = request.form
    return _do(lambda: TB.add_test(get_db(), g.clinic, g.user, case_id, f.get("kind") or "", f.get("result") or "",
                                   tested_on=(f.get("tested_on") or "").strip() or None),
               "The test is recorded.", url_for("tb.patient", pid=pid))


@bp.post("/tb/case/<int:case_id>/outcome")
@clinical_required
def outcome(case_id):
    pid = _case_patient(case_id)
    f = request.form
    return _do(lambda: TB.close(get_db(), g.clinic, g.user, case_id, f.get("outcome") or "", outcome_on=(f.get("outcome_on") or "").strip() or None),
               "The outcome is recorded.", url_for("tb.patient", pid=pid))


@bp.post("/tb/case/<int:case_id>/reopen")
@clinical_required
def reopen(case_id):
    pid = _case_patient(case_id)
    return _do(lambda: TB.reopen(get_db(), g.clinic, g.user, case_id), "The outcome is taken off. The case is open again.", url_for("tb.patient", pid=pid))


@bp.post("/tb/case/<int:case_id>/strike")
@clinical_required
def strike(case_id):
    pid = _case_patient(case_id)
    return _do(lambda: TB.strike_case(get_db(), g.clinic, g.user, case_id, request.form.get("reason")), "The case is struck out.",
               url_for("tb.patient", pid=pid))


@bp.post("/tb/test/<int:test_id>/strike")
@clinical_required
def strike_test(test_id):
    row = get_db().execute("""SELECT c.patient_id FROM tb_tests t JOIN tb_cases c ON c.id = t.case_id AND c.clinic_id = t.clinic_id
                              WHERE t.id = ? AND t.clinic_id = ?""", (test_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: TB.strike_test(get_db(), g.clinic, g.user, test_id, request.form.get("reason")), "The test is struck out.",
               url_for("tb.patient", pid=row["patient_id"]))


# ----------------------------------------------------------------------------------------------------------------------------- the treatment card (0.127)
@bp.post("/tb/case/<int:case_id>/dose")
@clinical_required
def dose(case_id):
    pid = _case_patient(case_id)
    f = request.form
    return _do(lambda: TB.record_dose(get_db(), g.clinic, g.user, case_id, f.get("how") or "", given_on=(f.get("given_on") or "").strip() or None),
               "The dose is recorded.", url_for("tb.patient", pid=pid))


@bp.post("/tb/doses")
@clinical_required
def doses_today():
    ids = [int(x) for x in request.form.getlist("case_id") if x.isascii() and x.isdigit() and len(x) < 10]
    db = get_db()
    try:
        n = TB.record_today(db, g.clinic, g.user, ids, request.form.get("how") or "")
        db.commit()
        flash("Today's dose is recorded." if n else "Everyone ticked already has today's dose.", "ok")
    except TB.TBError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("tb.board"))



@bp.post("/tb/dose/<int:dose_id>/strike")
@clinical_required
def strike_dose(dose_id):
    row = get_db().execute("""SELECT c.patient_id FROM tb_doses d JOIN tb_cases c ON c.id = d.case_id AND c.clinic_id = d.clinic_id
                              WHERE d.id = ? AND d.clinic_id = ?""", (dose_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: TB.strike_dose(get_db(), g.clinic, g.user, dose_id, request.form.get("reason")), "The dose is struck out.",
               url_for("tb.patient", pid=row["patient_id"]))


# ----------------------------------------------------------------------------------------------------------------------------- contact tracing (0.128)
def _contact_patient(contact_id):
    row = get_db().execute("""SELECT c.patient_id FROM tb_contacts x JOIN tb_cases c ON c.id = x.case_id AND c.clinic_id = x.clinic_id
                              WHERE x.id = ? AND x.clinic_id = ?""", (contact_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row["patient_id"]


def _int(text):
    text = (text or "").strip()
    if not text:
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


@bp.post("/tb/case/<int:case_id>/contact")
@clinical_required
def contact(case_id):
    pid = _case_patient(case_id)
    f = request.form
    age = _int(f.get("age"))
    return _do(lambda: TB.add_contact(get_db(), g.clinic, g.user, case_id, f.get("name") or "", -1 if age is None else age,
                                      contact_patient_id=_int(f.get("contact_patient_id"))),
               "The contact is added.", url_for("tb.patient", pid=pid))


@bp.post("/tb/contact/<int:contact_id>/screen")
@clinical_required
def contact_screen(contact_id):
    pid = _contact_patient(contact_id)
    f = request.form
    return _do(lambda: TB.screen_contact(get_db(), g.clinic, g.user, contact_id, f.get("screen") or "", screened_on=(f.get("screened_on") or "").strip() or None),
               "The screening is recorded.", url_for("tb.patient", pid=pid))


@bp.post("/tb/contact/<int:contact_id>/preventive")
@clinical_required
def contact_preventive(contact_id):
    pid = _contact_patient(contact_id)
    f = request.form
    return _do(lambda: TB.set_preventive(get_db(), g.clinic, g.user, contact_id, f.get("preventive") or "", on=(f.get("on") or "").strip() or None),
               "The preventive treatment is recorded.", url_for("tb.patient", pid=pid))


@bp.post("/tb/contact/<int:contact_id>/strike")
@clinical_required
def contact_strike(contact_id):
    pid = _contact_patient(contact_id)
    return _do(lambda: TB.strike_contact(get_db(), g.clinic, g.user, contact_id, request.form.get("reason")), "The contact is struck out.",
               url_for("tb.patient", pid=pid))
