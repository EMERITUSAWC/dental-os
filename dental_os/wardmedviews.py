"""Ward medicine rounds (version 0.106): the round list (every dose due on the wards, with what is due now and what is overdue) and one person's ward
medicines (start a round from a prescribed medicine, record each dose, strike a wrong one out, stop a round). Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .safeurl import local_path
from .services import medrec as MR, medrounds as M, patients as P

bp = Blueprint("wardmed", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except M.RoundError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _id(text):
    """The id typed, None when nothing was typed, or the text itself (so the service refuses it) when it is not a plain number."""
    text = (text or "").strip()
    if not text:
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else text


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _owned(table, row_id):
    """A row of the clinic's own, or a 404 (never another clinic's)."""
    row = get_db().execute(f"SELECT * FROM {table} WHERE id = ? AND clinic_id = ?", (row_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _back(default):
    return local_path(request.form.get("back")) or default


def _words():
    return {"schedules": M.SCHEDULES, "prn_reasons": M.PRN_REASONS, "every_hours": M.EVERY_HOURS, "outcomes": M.OUTCOMES, "not_given_reasons": M.NOT_GIVEN_REASONS, "stop_reasons": M.STOP_REASONS, "all_stops": M.ALL_STOPS,
            "strike_reasons": M.STRIKE_REASONS, "states": M.STATES}


@bp.get("/ward-medicines")
@clinical_required
def round_list():
    db = get_db()
    ward = _id(request.args.get("ward"))
    try:
        data = M.round_list(db, g.clinic, ward)
    except M.RoundError as exc:
        flash(str(exc), "error")
        data = M.round_list(db, g.clinic)
    return render_template("wardmed_round.html", r=data, **_words())


@bp.get("/ward-medicines/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("wardmed_patient.html", p=p, d=M.chart(get_db(), g.clinic, pid), **_words())


@bp.post("/ward-medicines/patient/<int:pid>/start")
@clinical_required
def start(pid):
    _patient(pid)
    f = request.form

    def work():
        schedule = f.get("schedule") or "times"
        times = f.get("times") or ""
        if schedule == "times" and not times.strip() and (f.get("every") or "").strip():
            times = M.times_every((f.get("first") or "").strip(), _id(f.get("every")))     # 0.108: every so many hours from a first time
        if schedule == "prn":
            gap = _id(f.get("gap_hours"))
            M.start(get_db(), g.clinic, g.user, pid, _id(f.get("item")), None, at=(f.get("at") or "").strip() or None, schedule="prn",
                    max_per_day=_id(f.get("max_per_day")), min_gap_minutes=gap * 60 if isinstance(gap, int) else gap)
        else:
            M.start(get_db(), g.clinic, g.user, pid, _id(f.get("item")), times, at=(f.get("at") or "").strip() or None, schedule=schedule)
    return _do(work, "The medicine is on the ward round.", url_for("wardmed.patient", pid=pid))


@bp.post("/ward-medicines/round/<int:oid>/stop")
@clinical_required
def stop(oid):
    row = _owned("ward_med_orders", oid)
    return _do(lambda: M.stop(get_db(), g.clinic, g.user, oid, request.form.get("reason")), "The medicine is off the ward round.",
               _back(url_for("wardmed.patient", pid=row["patient_id"])))


@bp.post("/ward-medicines/round/<int:oid>/dose")
@clinical_required
def dose(oid):
    row = _owned("ward_med_orders", oid)
    f = request.form
    return _do(lambda: M.record(get_db(), g.clinic, g.user, oid, (f.get("due") or "").strip(), f.get("outcome"), reason=f.get("reason") or None,
                                at=(f.get("at") or "").strip() or None, witness_id=_id(f.get("witness"))),
               "The dose is recorded.", _back(url_for("wardmed.patient", pid=row["patient_id"])))


@bp.post("/ward-medicines/round/<int:oid>/give")
@clinical_required
def give(oid):
    """0.108: a dose of a medicine given as needed."""
    row = _owned("ward_med_orders", oid)
    f = request.form
    return _do(lambda: M.give_prn(get_db(), g.clinic, g.user, oid, f.get("prn_reason"), at=(f.get("at") or "").strip() or None,
                                  witness_id=_id(f.get("witness"))),
               "The dose is recorded.", _back(url_for("wardmed.patient", pid=row["patient_id"])))


@bp.post("/ward-medicines/dose/<int:did>/strike")
@clinical_required
def strike(did):
    row = _owned("ward_med_doses", did)
    return _do(lambda: M.strike(get_db(), g.clinic, g.user, did, request.form.get("reason")), "The dose is struck out.",
               _back(url_for("wardmed.patient", pid=row["patient_id"])))


# 0.202: medicines reconciliation on admission
def _rec_words():
    return {"sources": MR.SOURCES, "routes": MR.ROUTES, "actions": MR.ACTIONS, "rec_strikes": MR.STRIKE_REASONS, "states": MR.STATES}


def _rec_do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except MR.RecError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _rec(rid):
    rec = MR.get(get_db(), g.clinic["id"], rid)
    if not rec:
        abort(404)
    return rec


@bp.get("/ward-medicines/reconciliation")
@clinical_required
def rec_board():
    from .services.timeutil import now_local
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        rep = MR.report(db, g.clinic, start, end)
    except MR.RecError as exc:
        flash(str(exc), "error")
        rep = None
    return render_template("wardmed_reconcile.html", rows=MR.board(db, g.clinic), rep=rep, start=start, end=end,
                           hours=MR.hours(db, g.clinic["id"]), **_rec_words())


@bp.get("/ward-medicines/reconciliation/visit/<int:vid>")
@clinical_required
def rec_visit(vid):
    db = get_db()
    v = MR.stay(db, g.clinic["id"], vid)
    if not v:
        abort(404)
    rec = MR.live(db, g.clinic["id"], vid)
    return render_template("wardmed_reconcile_visit.html", v=v, rec=rec, chosen=MR.sources(rec) if rec else [],
                           lines=MR.items(db, g.clinic["id"], rec["id"]) if rec else [], past=MR.history(db, g.clinic["id"], vid),
                           **_rec_words())


@bp.post("/ward-medicines/reconciliation/visit/<int:vid>/start")
@clinical_required
def rec_start(vid):
    if not MR.stay(get_db(), g.clinic["id"], vid):
        abort(404)
    return _rec_do(lambda: MR.start(get_db(), g.clinic, g.user, vid), "The medicines reconciliation is started.",
                   url_for("wardmed.rec_visit", vid=vid))


@bp.post("/ward-medicines/reconciliation/<int:rid>/sources")
@clinical_required
def rec_sources(rid):
    rec = _rec(rid)
    return _rec_do(lambda: MR.set_sources(get_db(), g.clinic, g.user, rid, request.form.getlist("source")), "The sources are saved.",
                   url_for("wardmed.rec_visit", vid=rec["visit_id"]))


@bp.post("/ward-medicines/reconciliation/<int:rid>/item")
@clinical_required
def rec_item(rid):
    rec = _rec(rid)
    f = request.form
    return _rec_do(lambda: MR.add_item(get_db(), g.clinic, g.user, rid, f.get("name"), f.get("dose"), f.get("frequency"), f.get("route"),
                                       f.get("action"), difference=f.get("difference") == "1"),
                   "The medicine is on the list.", url_for("wardmed.rec_visit", vid=rec["visit_id"]))


@bp.post("/ward-medicines/reconciliation/item/<int:iid>/remove")
@clinical_required
def rec_remove(iid):
    row = MR.item(get_db(), g.clinic["id"], iid)
    if not row:
        abort(404)
    rec = _rec(row["reconciliation_id"])
    return _rec_do(lambda: MR.remove_item(get_db(), g.clinic, g.user, iid), "The medicine is off the list.",
                   url_for("wardmed.rec_visit", vid=rec["visit_id"]))


@bp.post("/ward-medicines/reconciliation/<int:rid>/finish")
@clinical_required
def rec_finish(rid):
    rec = _rec(rid)
    f = request.form
    return _rec_do(lambda: MR.finish(get_db(), g.clinic, g.user, rid, no_medicines=f.get("no_medicines") == "1",
                                     at=(f.get("at") or "").strip() or None),
                   "The medicines reconciliation is finished.", url_for("wardmed.rec_visit", vid=rec["visit_id"]))


@bp.post("/ward-medicines/reconciliation/<int:rid>/strike")
@clinical_required
def rec_strike(rid):
    rec = _rec(rid)
    return _rec_do(lambda: MR.strike(get_db(), g.clinic, g.user, rid, request.form.get("reason")), "The medicines reconciliation is struck out.",
                   url_for("wardmed.rec_visit", vid=rec["visit_id"]))


@bp.post("/ward-medicines/reconciliation/hours")
@clinical_required
def rec_hours():
    return _rec_do(lambda: MR.set_hours(get_db(), g.clinic, g.user, request.form.get("hours", "")), "The time is saved.",
                   url_for("wardmed.rec_board"))
