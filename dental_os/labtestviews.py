"""In-house lab screens (version 0.84): the worklist of tests waiting for a specimen, a result or a check, and one person's lab page where a test
is ordered (clinical staff, not front desk). The list of tests, with limits and prices, is set up by managers. Corrections are for managers."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import labtests as LT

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
    return render_template("labtests.html", rows=LT.worklist(get_db(), g.clinic), words=LT.STATUS_WORDS, priorities=LT.PRIORITIES, flags=LT.FLAGS)


@bp.get("/labtests/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    orders = LT.for_patient(db, g.clinic["id"], pid)
    changes = {o["id"]: LT.changes(db, g.clinic["id"], o["id"]) for o in orders if o["corrections"]}
    return render_template("labtests_patient.html", p=p, orders=orders, changes=changes, tests=LT.tests(db, g.clinic["id"], active_only=True),
                           words=LT.STATUS_WORDS, priorities=LT.PRIORITIES, flags=LT.FLAGS, specimens=LT.SPECIMENS)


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
    return render_template("labtests_setup.html", tests=LT.tests(get_db(), g.clinic["id"]), specimens=LT.SPECIMENS)


@bp.post("/labtests/setup/save")
@manager_required
def save():
    f = request.form
    tid = _whole(f.get("test_id"))
    return _do(lambda: LT.save_test(get_db(), g.clinic, g.user["id"], tid, f.get("code"), f.get("name"), f.get("specimen"), f.get("unit"),
                                    f.get("low"), f.get("high"), f.get("price"), active=bool(f.get("active")) if tid else True),
               "Saved.", url_for("labtests.setup"))
