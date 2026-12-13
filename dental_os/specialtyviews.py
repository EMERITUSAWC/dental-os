"""Specialty clinic screens (version 0.96): the waiting lists of the clinics, one person's referrals with the form to refer them, the setup
of the clinics and the waiting time report. Referring, booking and recording the outcome are clinical staff (not front desk); accepting and
declining are dentists and managers (checked in the service); setup and the report are managers only."""
from datetime import timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .safeurl import local_path
from .services import patients as P, specialty as S
from .services.timeutil import now_local

bp = Blueprint("specialty", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except S.SpecialtyError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    """The number typed, or None when it is not a plain whole number."""
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _referral(rid):
    row = S.get(get_db(), g.clinic["id"], rid)
    if not row:
        abort(404)
    return row


def _back(row):
    """Back to where the change was started: the person's page or the waiting list."""
    return local_path(request.form.get("back")) or url_for("specialty.patient", pid=row["patient_id"])


def _providers():
    return get_db().execute("SELECT id, name FROM providers WHERE clinic_id = ? AND active = 1 ORDER BY name", (g.clinic["id"],)).fetchall()


def _words():
    return {"specialties": S.SPECIALTIES, "priorities": S.PRIORITIES, "status_words": S.STATUS_WORDS, "decline_reasons": S.DECLINE_REASONS,
            "cancel_reasons": S.CANCEL_REASONS, "outcomes": S.OUTCOMES, "session_reasons": S.SESSION_CANCEL_REASONS, "weekdays": S.WEEKDAYS, "letter_kinds": S.LETTER_KINDS}


def _free(rows):
    """0.97: the free session slots of each clinic that has a referral waiting for a date in these rows."""
    db = get_db()
    return {sc: S.free_slots(db, g.clinic, sc) for sc in {r["specialty_clinic_id"] for r in rows if r["can_book"]}}


@bp.get("/specialty")
@clinical_required
def lists():
    db = get_db()
    sc_id = request.args.get("clinic", type=int)
    rows = S.waiting_list(db, g.clinic, sc_id)
    return render_template("specialty.html", rows=rows, clinics=S.clinics(db, g.clinic["id"]), sc_id=sc_id,
                           providers=_providers(), free=_free(rows), **_words())


@bp.get("/specialty/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    rows = S.for_patient(db, g.clinic, pid)
    return render_template("specialty_patient.html", p=p, rows=rows, clinics=S.clinics(db, g.clinic["id"], active_only=True),
                           providers=_providers(), free=_free(rows), **_words())


@bp.post("/specialty/patient/<int:pid>/refer")
@clinical_required
def refer(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: S.refer(get_db(), g.clinic, g.user, pid, f.get("clinic_id", type=int), f.get("priority"), f.get("reason")),
               "The referral is sent to the clinic.", url_for("specialty.patient", pid=pid))


@bp.post("/specialty/<int:rid>/accept")
@clinical_required
def accept(rid):
    row = _referral(rid)
    return _do(lambda: S.accept(get_db(), g.clinic, g.user, rid, request.form.get("priority") or None), "The referral is accepted.", _back(row))


@bp.post("/specialty/<int:rid>/decline")
@clinical_required
def decline(rid):
    row = _referral(rid)
    return _do(lambda: S.decline(get_db(), g.clinic, g.user, rid, request.form.get("why")), "The referral is declined.", _back(row))


@bp.post("/specialty/<int:rid>/book")
@clinical_required
def book(rid):
    row = _referral(rid)
    f = request.form
    return _do(lambda: S.book(get_db(), g.clinic, g.user, rid, f.get("planned_for"), f.get("provider_id", type=int) or None),
               "The clinic visit is booked.", _back(row))


@bp.post("/specialty/<int:rid>/outcome")
@clinical_required
def outcome(rid):
    row = _referral(rid)
    return _do(lambda: S.record_outcome(get_db(), g.clinic, g.user, rid, request.form.get("outcome")), "The outcome is saved.", _back(row))


@bp.post("/specialty/<int:rid>/cancel")
@clinical_required
def cancel(rid):
    row = _referral(rid)
    return _do(lambda: S.cancel(get_db(), g.clinic, g.user, rid, request.form.get("why")), "The referral is cancelled.", _back(row))


@bp.get("/specialty/setup")
@manager_required
def setup():
    return render_template("specialty_setup.html", clinics=S.clinics(get_db(), g.clinic["id"]), **_words())


@bp.post("/specialty/setup")
@manager_required
def save_clinic():
    f = request.form
    sc_id = (_whole(f.get("sc_id")) or 0) if f.get("sc_id") else None
    return _do(lambda: S.save_clinic(get_db(), g.clinic, g.user["id"], sc_id, f.get("code"), f.get("name"), f.get("specialty"),
                                     f.get("routine_days"), f.get("urgent_days"), f.get("active") == "1"),
               "Clinic saved.", url_for("specialty.setup"))


@bp.get("/specialty/report")
@manager_required
def report():
    today = now_local(g.clinic["timezone"]).date()
    start = request.args.get("start") or (today - timedelta(days=89)).isoformat()
    end = request.args.get("end") or today.isoformat()
    r = None
    try:
        r = S.report(get_db(), g.clinic, start, end)
    except S.SpecialtyError as exc:
        flash(str(exc), "error")
    return render_template("specialty_report.html", r=r, start=start, end=end, **_words())


@bp.post("/specialty/<int:rid>/book-slot")
@clinical_required
def book_slot(rid):
    row = _referral(rid)
    session_id, _, slot = (request.form.get("slot") or "").partition("|")
    return _do(lambda: S.book_slot(get_db(), g.clinic, g.user, rid, _whole(session_id), slot), "The clinic visit is booked.", _back(row))


@bp.get("/specialty/sessions")
@clinical_required
def sessions():
    db = get_db()
    sc_id = request.args.get("clinic", type=int)
    start = request.args.get("start") or None
    try:
        rows = S.sessions(db, g.clinic, sc_id, start)
    except (S.SpecialtyError, ValueError):
        flash("Give the date as 2026-12-31.", "error")
        rows = S.sessions(db, g.clinic, sc_id)
        start = None
    return render_template("specialty_sessions.html", rows=rows, clinics=S.clinics(db, g.clinic["id"]), sc_id=sc_id, start=start or "",
                           providers=_providers(), **_words())


@bp.post("/specialty/sessions")
@manager_required
def add_sessions():
    f = request.form
    sc_id = f.get("clinic_id", type=int)
    return _do(lambda: S.add_sessions(get_db(), g.clinic, g.user["id"], sc_id, f.get("first_day"), f.get("last_day"), f.getlist("weekday"),
                                      f.get("start_time"), f.get("end_time"), f.get("slot_minutes"), f.get("provider_id", type=int) or None),
               "The sessions are added.", url_for("specialty.sessions", clinic=sc_id))


@bp.post("/specialty/sessions/<int:sid>/cancel")
@manager_required
def cancel_session(sid):
    s = S.get_session(get_db(), g.clinic["id"], sid)
    if not s:
        abort(404)
    return _do(lambda: S.cancel_session(get_db(), g.clinic, g.user, sid, request.form.get("why")),
               "The session is cancelled. The people booked in it are marked to book again.", url_for("specialty.sessions", clinic=s["specialty_clinic_id"]))


@bp.route("/specialty/<int:rid>/letter/<kind>", methods=["GET", "POST"])
@clinical_required
def letter(rid, kind):
    """0.98: write the referral letter or the letter back to the referrer, starting from a draft filled from the record."""
    row = _referral(rid)
    db = get_db()
    back = url_for("specialty.patient", pid=row["patient_id"])
    try:
        draft = S.draft_letter(db, g.clinic, rid, kind)
    except S.SpecialtyError as exc:
        flash(str(exc), "error")
        return redirect(back)
    if request.method == "POST":
        try:
            lid = S.save_letter(db, g.clinic, g.user, rid, kind, request.form.get("body"), request.form.get("provider_id", type=int) or None)
            db.commit()
            flash("Letter saved. Print it from here.", "ok")
            return redirect(url_for("care.letter_print", lid=lid))
        except S.SpecialtyError as exc:
            db.rollback()
            flash(str(exc), "error")
            draft["body"] = request.form.get("body") or ""
    return render_template("specialty_letter.html", p=_patient(row["patient_id"]), r=row, kind=kind, draft=draft, providers=_providers(),
                           back=back, **_words())
