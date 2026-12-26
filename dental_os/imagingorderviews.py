"""Imaging order screens (version 0.85): the worklist of exams waiting to be done, reported or checked, and one person's imaging page where an exam is
ordered (clinical staff, not front desk). The list of exams, with prices, is set up by managers. Corrections are for managers."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import imagingalerts as IA, imagingorders as IO

bp = Blueprint("imagingorders", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except IO.ImagingOrderError as exc:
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
    row = IO.get_order(get_db(), g.clinic["id"], oid)
    if not row:
        abort(404)
    return row


def _back(row):
    """Where to go after a change: the person's page when it was started from there, otherwise the worklist."""
    return url_for("imagingorders.patient", pid=row["patient_id"]) if request.form.get("from") == "patient" else url_for("imagingorders.worklist")


@bp.get("/imagingorders")
@clinical_required
def worklist():
    kind = request.args.get("modality")
    kind = kind if kind in IO.MODALITIES else None
    return render_template("imagingorders.html", rows=IO.worklist(get_db(), g.clinic, kind), kind=kind, words=IO.STATUS_WORDS, priorities=IO.PRIORITIES,
                           modalities=IO.MODALITIES, open_alerts=len(IA.alerts(get_db(), g.clinic)))


@bp.get("/imagingorders/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    orders = IO.for_patient(db, g.clinic["id"], pid)
    changes = {o["id"]: IO.changes(db, g.clinic["id"], o["id"]) for o in orders if o["corrections"]}
    return render_template("imagingorders_patient.html", p=p, orders=orders, changes=changes, exams=IO.exams(db, g.clinic["id"], active_only=True),
                           files=IO.files_for(db, g.clinic["id"], pid), words=IO.STATUS_WORDS, priorities=IO.PRIORITIES, modalities=IO.MODALITIES,
                           alerts=IA.for_orders(db, g.clinic["id"], [o["id"] for o in orders]), levels=IA.LEVELS,
                           old=IO.old_reports(db, g.clinic["id"], pid))


@bp.post("/imagingorders/patient/<int:pid>/order")
@clinical_required
def order(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: IO.place(get_db(), g.clinic, g.user, pid, _whole(f.get("exam_id")), f.get("priority") or "routine", f.get("indication")),
               "The exam is ordered.", url_for("imagingorders.patient", pid=pid))


@bp.post("/imagingorders/<int:oid>/perform")
@clinical_required
def perform(oid):
    row = _order(oid)
    file_id = _whole(request.form.get("file_id"))       # a picture id that is not a whole number is ignored, as if none was chosen
    return _do(lambda: IO.perform(get_db(), g.clinic, g.user, oid, file_id), "The exam is recorded as done.", _back(row))


@bp.post("/imagingorders/<int:oid>/report")
@clinical_required
def report(oid):
    row = _order(oid)
    f = request.form
    return _do(lambda: IO.report(get_db(), g.clinic, g.user, oid, f.get("findings"), f.get("impression")),
               "The report is saved. It needs a check by someone else.", _back(row))


@bp.post("/imagingorders/<int:oid>/verify")
@clinical_required
def verify(oid):
    row = _order(oid)
    return _do(lambda: IO.verify(get_db(), g.clinic, g.user, oid), "The report is checked and final.", _back(row))


@bp.post("/imagingorders/<int:oid>/correct")
@manager_required
def correct(oid):
    row = _order(oid)
    f = request.form
    return _do(lambda: IO.correct(get_db(), g.clinic, g.user, oid, f.get("findings"), f.get("impression"), f.get("reason")),
               "The report is corrected. The old report is kept.", _back(row))


@bp.post("/imagingorders/<int:oid>/cancel")
@clinical_required
def cancel(oid):
    row = _order(oid)
    return _do(lambda: IO.cancel(get_db(), g.clinic, g.user, oid, request.form.get("reason")), "The exam is cancelled.", _back(row))


@bp.get("/imagingorders/setup")
@manager_required
def setup():
    return render_template("imagingorders_setup.html", exams=IO.exams(get_db(), g.clinic["id"]), modalities=IO.MODALITIES)


@bp.post("/imagingorders/setup/save")
@manager_required
def save():
    f = request.form
    eid = _whole(f.get("exam_id"))
    return _do(lambda: IO.save_exam(get_db(), g.clinic, g.user["id"], eid, f.get("code"), f.get("name"), f.get("modality"), f.get("price"),
                                    active=bool(f.get("active")) if eid else True),
               "Saved.", url_for("imagingorders.setup"))


# ------------------------------------------------------------------------------------------------------------------------------ report templates (0.113)
@bp.get("/imagingorders/templates")
@manager_required
def templates():
    db = get_db()
    return render_template("imagingorders_templates.html", templates=IO.templates(db, g.clinic["id"]), exams=IO.exams(db, g.clinic["id"]))


@bp.post("/imagingorders/templates/save")
@manager_required
def save_template():
    f = request.form
    tid = _whole(f.get("template_id"))
    return _do(lambda: IO.save_template(get_db(), g.clinic, g.user, tid, _whole(f.get("exam_id")), f.get("name"), f.get("findings"), f.get("impression"),
                                        active=bool(f.get("active")) if tid else True),
               "The template is saved.", url_for("imagingorders.templates"))


@bp.get("/imagingorders/<int:oid>/write")
@clinical_required
def write(oid):
    """Write a report on its own page, starting from one of the exam's templates if one is picked."""
    row = _order(oid)
    back = "patient" if request.args.get("from") == "patient" else "worklist"
    if row["status"] != "performed":
        flash("The exam must be done before a report is written.", "error")
        return redirect(url_for("imagingorders.patient", pid=row["patient_id"]) if back == "patient" else url_for("imagingorders.worklist"))
    db = get_db()
    start = IO.start_from(db, g.clinic["id"], row, _whole(request.args.get("template")))
    p = _patient(row["patient_id"])
    return render_template("imagingorders_write.html", o=row, p=p, start=start, back=back,
                           templates=IO.templates(db, g.clinic["id"], row["exam_id"], active_only=True))


# ------------------------------------------------------------------------------------------------------------------------------ 0.164: alerts
@bp.get("/imagingorders/alerts")
@clinical_required
def alerts():
    from .services.timeutil import now_local
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = IA.report(db, g.clinic, start, end)
    except IA.ImagingAlertError as exc:
        flash(str(exc), "error")
    done = [a for a in IA.alerts(db, g.clinic, open_only=False) if a["acknowledged_at"]][-20:]
    return render_template("imaging_alerts.html", rows=IA.alerts(db, g.clinic), done=done, r=data, start=start, end=end, levels=IA.LEVELS,
                           limit=IA.CRITICAL_HOURS)


@bp.post("/imagingorders/<int:oid>/alert")
@clinical_required
def raise_alert(oid):
    row = _order(oid)
    return _do(lambda: IA.raise_alert(get_db(), g.clinic, g.user, oid, request.form.get("level") or ""), "The alert is raised.",
               url_for("imagingorders.patient", pid=row["patient_id"]))


@bp.post("/imagingorders/alerts/<int:aid>/ack")
@clinical_required
def acknowledge(aid):
    if not get_db().execute("SELECT 1 FROM imaging_alerts WHERE id = ? AND clinic_id = ?", (aid, g.clinic["id"])).fetchone():
        abort(404)
    f = request.form
    return _do(lambda: IA.acknowledge(get_db(), g.clinic, g.user, aid, f.get("told"), f.get("action")), "You have taken responsibility for the alert.",
               url_for("imagingorders.alerts"))
