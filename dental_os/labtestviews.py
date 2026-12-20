"""In-house lab screens (version 0.84): the worklist of tests waiting for a specimen, a result or a check, and one person's lab page where a test
is ordered (clinical staff, not front desk). The list of tests, with limits and prices, is set up by managers. Corrections are for managers."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import labcritical as LC, labpanels as LP, labtests as LT, problems as PR

bp = Blueprint("labtests", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except LT.LabError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    """The number typed, or None when it is not a plain whole number."""
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _patient(pid):
    p = get_db().execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (pid, g.clinic["id"])).fetchone()
    if not p:
        abort(404)
    return p


def _order(oid):
    row = LT.get_order(get_db(), g.clinic["id"], oid)
    if not row:
        abort(404)
    return row


def _back(row):
    """Where to go after a change: the person's page when it was started from there, otherwise the worklist."""
    return url_for("labtests.patient", pid=row["patient_id"]) if request.form.get("from") == "patient" else url_for("labtests.worklist")


@bp.get("/labtests")
@clinical_required
def worklist():
    db = get_db()
    return render_template("labtests.html", rows=LT.worklist(db, g.clinic), words=LT.STATUS_WORDS, priorities=LT.PRIORITIES, flags=LT.FLAGS,
                           alerts=LC.open_list(db, g.clinic))


@bp.get("/labtests/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    orders = LT.for_patient(db, g.clinic["id"], pid)
    changes = {o["id"]: LT.changes(db, g.clinic["id"], o["id"]) for o in orders if o["corrections"]}
    return render_template("labtests_patient.html", p=p, orders=orders, changes=changes, tests=LT.tests(db, g.clinic["id"], active_only=True),
                           words=LT.STATUS_WORDS, priorities=LT.PRIORITIES, flags=LT.FLAGS, specimens=LT.SPECIMENS,
                           panels=LP.panels(db, g.clinic["id"], active_only=True), alerts=LP.alerts(db, g.clinic["id"], pid, open_only=False))


@bp.post("/labtests/patient/<int:pid>/order")
@clinical_required
def order(pid):
    _patient(pid)
    return _do(lambda: LT.place(get_db(), g.clinic, g.user, pid, _whole(request.form.get("test_id")), request.form.get("priority") or "routine"),
               "The test is ordered.", url_for("labtests.patient", pid=pid))


@bp.post("/labtests/<int:oid>/collect")
@clinical_required
def collect(oid):
    row = _order(oid)
    return _do(lambda: LT.collect(get_db(), g.clinic, g.user, oid), "The specimen is recorded.", _back(row))


@bp.post("/labtests/<int:oid>/result")
@clinical_required
def result(oid):
    row = _order(oid)
    return _do(lambda: LT.enter(get_db(), g.clinic, g.user, oid, request.form.get("value")), "The result is saved. It needs a check by someone else.", _back(row))


@bp.post("/labtests/<int:oid>/verify")
@clinical_required
def verify(oid):
    row = _order(oid)
    return _do(lambda: LT.verify(get_db(), g.clinic, g.user, oid), "The result is checked and final.", _back(row))


@bp.post("/labtests/<int:oid>/correct")
@manager_required
def correct(oid):
    row = _order(oid)
    return _do(lambda: LT.correct(get_db(), g.clinic, g.user, oid, request.form.get("value"), request.form.get("reason")),
               "The result is corrected. The old value is kept.", _back(row))


@bp.post("/labtests/<int:oid>/cancel")
@clinical_required
def cancel(oid):
    row = _order(oid)
    return _do(lambda: LT.cancel(get_db(), g.clinic, g.user, oid, request.form.get("reason")), "The test is cancelled.", _back(row))


@bp.get("/labtests/setup")
@manager_required
def setup():
    db = get_db()
    cid = g.clinic["id"]
    tests = LT.tests(db, cid)
    return render_template("labtests_setup.html", tests=tests, specimens=LT.SPECIMENS, sexes=LP.SEXES, lab_readings=PR.LAB_READINGS,
                           ranges={t["id"]: LP.ranges(db, cid, t["id"]) for t in tests}, panels=LP.panels(db, cid))


@bp.post("/labtests/setup/save")
@manager_required
def save():
    f = request.form
    tid = _whole(f.get("test_id"))
    return _do(lambda: LT.save_test(get_db(), g.clinic, g.user["id"], tid, f.get("code"), f.get("name"), f.get("specimen"), f.get("unit"),
                                    f.get("low"), f.get("high"), f.get("price"), active=bool(f.get("active")) if tid else True,
                                    crit_low=f.get("crit_low"), crit_high=f.get("crit_high")),
               "Saved.", url_for("labtests.setup"))


# ------------------------------------------------------------------------------------------------------------------------------ 0.93
@bp.post("/labtests/patient/<int:pid>/panel")
@clinical_required
def order_panel(pid):
    _patient(pid)
    return _do(lambda: LP.order_panel(get_db(), g.clinic, g.user, pid, _whole(request.form.get("panel_id")), request.form.get("priority") or "routine"),
               "The panel is ordered.", url_for("labtests.patient", pid=pid))


@bp.post("/labtests/alerts/<int:aid>/told")
@clinical_required
def told(aid):
    row = get_db().execute("SELECT * FROM lab_alerts WHERE id = ? AND clinic_id = ?", (aid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    back = url_for("labtests.patient", pid=row["patient_id"]) if request.form.get("from") == "patient" else url_for("labtests.worklist")
    return _do(lambda: LP.acknowledge(get_db(), g.clinic, g.user, aid, request.form.get("told")), "Saved. The alert is closed.", back)


@bp.post("/labtests/setup/ranges")
@manager_required
def add_range():
    f = request.form
    return _do(lambda: LP.add_range(get_db(), g.clinic, g.user["id"], _whole(f.get("test_id")), f.get("sex"), f.get("age_from"), f.get("age_to"),
                                    f.get("low"), f.get("high")), "Range added.", url_for("labtests.setup"))


@bp.post("/labtests/setup/ranges/<int:rid>/remove")
@manager_required
def remove_range(rid):
    return _do(lambda: LP.remove_range(get_db(), g.clinic, g.user["id"], rid), "Range removed.", url_for("labtests.setup"))


@bp.post("/labtests/setup/panels")
@manager_required
def save_panel():
    f = request.form
    pid = _whole(f.get("panel_id"))
    return _do(lambda: LP.save_panel(get_db(), g.clinic, g.user["id"], pid, f.get("code"), f.get("name"), f.getlist("test_id"),
                                     active=bool(f.get("active")) if pid else True), "Panel saved.", url_for("labtests.setup"))


# ------------------------------------------------------------------------------------------------------------------------------ 0.110
@bp.post("/labtests/setup/register-reading")
@manager_required
def register_reading():
    """Say whether a lab test counts as an HbA1c reading on the disease registers."""
    db = get_db()
    try:
        PR.set_lab_reading(db, g.clinic, g.user, _whole(request.form.get("test_id")), request.form.get("kind") or "")
        db.commit()
        flash("Saved.", "ok")
    except PR.ProblemError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("labtests.setup"))


@bp.get("/labtests/patient/<int:pid>/report")
@clinical_required
def report(pid):
    """0.112: the printed lab report, in the person's language, with the checked results between two dates (the last 30 days by default)."""
    from .services import i18n
    p = _patient(pid)
    start, end = request.args.get("start"), request.args.get("end")
    try:
        data = LT.report(get_db(), g.clinic, pid, start, end)
    except LT.LabError as exc:
        flash(str(exc), "error")
        return redirect(url_for("labtests.patient", pid=pid))
    g.doc_lang = i18n.patient_lang(p, g.clinic)
    from datetime import date
    return render_template("lab_report_print.html", p=p, r=data, flags=LT.FLAGS, specimens=LT.SPECIMENS,
                           age=LT._age(p["dob"], date.fromisoformat(data["printed_on"])))


# 0.201: critical results passed on in time
@bp.get("/labtests/critical")
@clinical_required
def critical():
    from .services.timeutil import now_local
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        rep = LC.report(db, g.clinic, start, end)
    except LC.CriticalError as exc:
        flash(str(exc), "error")
        rep = None
    return render_template("labtests_critical.html", rows=LC.open_list(db, g.clinic), rep=rep, start=start, end=end,
                           limit=LC.minutes(db, g.clinic["id"]))


@bp.post("/labtests/critical/minutes")
@clinical_required
def critical_minutes():
    db = get_db()
    try:
        LC.set_minutes(db, g.clinic, g.user, request.form.get("minutes", ""))
        db.commit()
        flash("The time is saved.", "ok")
    except LC.CriticalError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("labtests.critical"))


# 0.207: turnaround times for lab tests and imaging exams
@bp.get("/labtests/turnaround")
@clinical_required
def turnaround():
    from datetime import datetime, timezone
    from .services import turnaround as TA
    today = datetime.now(timezone.utc).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        rep = TA.report(get_db(), g.clinic, start, end)
    except TA.TurnaroundError as exc:
        flash(str(exc), "error")
        rep = None
    db = get_db()
    return render_template("turnaround.html", rep=rep, start=start, end=end, goals=TA.targets(db, g.clinic["id"]),     # 0.208
                           late=TA.overdue(db, g.clinic), kinds=TA.KINDS, priorities=LT.PRIORITIES)


@bp.post("/labtests/turnaround/target")
@clinical_required
def turnaround_target():
    from .services import turnaround as TA
    db = get_db()
    f = request.form
    try:
        for kind in TA.KINDS:
            for priority in TA.PRIORITIES:
                TA.set_target(db, g.clinic, g.user, kind, priority, f.get(f"{kind}_{priority}", ""))
        db.commit()
        flash("The targets are saved.", "ok")
    except TA.TurnaroundError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("labtests.turnaround"))
