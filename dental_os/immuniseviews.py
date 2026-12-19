"""Immunisation screens (version 0.117): the list of people with a dose due, one person's immunisation card where a dose is recorded or struck out,
and the clinic's schedule (managers), which can be typed in or imported from a CSV file. Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .safeurl import local_path
from .services import immunise as I, maternity as M, patients as P

bp = Blueprint("immunise", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except I.ImmuniseError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text, blank=None):
    text = (text or "").strip()
    if not text:
        return blank
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _age(f):
    return I.age_days(_whole(f.get("age"), -1), f.get("unit"))


@bp.get("/immunisations")
@clinical_required
def due():
    years = _whole(request.args.get("years"), 5)
    try:
        data = I.due_list(get_db(), g.clinic, max(years, 0) * 365 or -1)
    except I.ImmuniseError as exc:
        flash(str(exc), "error")
        years, data = 5, I.due_list(get_db(), g.clinic)
    return render_template("immunise_due.html", d=data, years=years, has_schedule=bool(I.doses(get_db(), g.clinic["id"], active_only=True)))


@bp.post("/immunisations/remind")
@clinical_required
def remind():
    db = get_db()
    years = _whole(request.form.get("years"), 5)
    try:
        r = I.queue_reminders(db, g.clinic, g.user, max(years, 0) * 365 or -1)
        db.commit()
        flash("Messages added to the send list." if r["queued"] else
              "Nobody new to message: the rest have not agreed to messages, or already have one waiting.", "ok")
    except I.ImmuniseError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("immunise.due", years=years if years and years > 0 else None))


@bp.get("/immunisations/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return render_template("immunise_patient.html", p=p, c=I.card(get_db(), g.clinic, pid), born=M.birth_of(get_db(), g.clinic["id"], pid), sites=I.SITES, strike_reasons=I.STRIKE_REASONS)


@bp.post("/immunisations/patient/<int:pid>/give")
@clinical_required
def give(pid):
    if not P.get(get_db(), g.clinic["id"], pid):
        abort(404)
    f = request.form
    return _do(lambda: I.record(get_db(), g.clinic, g.user, pid, _whole(f.get("dose_id"), -1), given_on=(f.get("given_on") or "").strip() or None,
                                batch_no=f.get("batch_no"), site=f.get("site") or ""),
               "The dose is recorded.", url_for("immunise.patient", pid=pid))


@bp.post("/immunisations/record/<int:iid>/strike")
@clinical_required
def strike(iid):
    row = get_db().execute("SELECT patient_id FROM immunisations WHERE id = ? AND clinic_id = ?", (iid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: I.strike(get_db(), g.clinic, g.user, iid, request.form.get("reason"), put_back=request.form.get("put_back") == "1"),
               "The record is struck out.",
               local_path(request.form.get("back")) or url_for("immunise.patient", pid=row["patient_id"]))


@bp.get("/immunisations/schedule")
@manager_required
def schedule():
    return render_template("immunise_schedule.html", doses=I.doses(get_db(), g.clinic["id"]), age_text=I.age_text, check=None, items=_items())


@bp.post("/immunisations/schedule/save")
@manager_required
def save():
    f = request.form
    did = _whole(f.get("dose_id"))
    return _do(lambda: I.save_dose(get_db(), g.clinic, g.user, did, f.get("vaccine"), f.get("dose_label"), _age(f),
                                   active=bool(f.get("active")) if did else True),
               "The schedule is saved.", url_for("immunise.schedule"))


def _items():
    return get_db().execute("SELECT id, name, unit FROM stock_items WHERE clinic_id = ? AND active = 1 ORDER BY lower(name), id", (g.clinic["id"],)).fetchall()


@bp.post("/immunisations/schedule/<int:did>/stock")
@manager_required
def stock_link(did):
    return _do(lambda: I.link_stock(get_db(), g.clinic, g.user, did, _whole(request.form.get("item_id"))),
               "The schedule is saved.", url_for("immunise.schedule"))


@bp.post("/immunisations/schedule/import")
@manager_required
def import_schedule():
    db = get_db()
    upload = request.files.get("file")
    text = upload.read(200_000).decode("utf-8-sig", errors="replace") if upload else ""
    try:
        check = I.import_schedule(db, g.clinic, g.user, text, save=request.form.get("for_real") == "1")
        if request.form.get("for_real") == "1":
            db.commit()
            flash("The schedule is imported.", "ok")
            return redirect(url_for("immunise.schedule"))
    except I.ImmuniseError as exc:
        db.rollback()
        flash(str(exc), "error")
        return redirect(url_for("immunise.schedule"))
    return render_template("immunise_schedule.html", doses=I.doses(db, g.clinic["id"]), age_text=I.age_text, check=check, items=_items())
