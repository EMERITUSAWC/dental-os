"""Nursing screens (version 0.90): the ward board (everyone in a bed, with the latest early warning score and when the next set is due), one person's
nursing page (readings, response, notes, care plan, fluid balance from 0.111), and the report. Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .safeurl import local_path
from .services import nursing as N, obschart as OC, patients as P, visits as V
from .services.timeutil import now_local

bp = Blueprint("nursing", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except N.NursingError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text, blank=None):
    """The number typed, -1 when it is not a plain whole number (so the service refuses it), or `blank` when nothing was typed."""
    text = (text or "").strip()
    if not text:
        return blank
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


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
    return {"consciousness": N.CONSCIOUSNESS, "levels": N.LEVELS, "responses": N.RESPONSES, "note_kinds": N.NOTE_KINDS, "needs": N.NEEDS,
            "strike_reasons": N.STRIKE_REASONS, "visit_types": V.TYPES,
            "fluid_in": N.FLUID_IN, "fluid_out": N.FLUID_OUT}


@bp.get("/nursing")
@clinical_required
def board():
    db = get_db()
    text = (request.args.get("ward") or "").strip()
    ward = int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None
    try:
        data = N.board(db, g.clinic, ward)
    except N.NursingError as exc:
        flash(str(exc), "error")
        data = N.board(db, g.clinic)
    return render_template("nursing_board.html", b=data, **_words())


@bp.get("/nursing/report")
@clinical_required
def report():
    today = now_local(g.clinic["timezone"]).strftime("%Y-%m-%d")
    start, end = request.args.get("start") or today, request.args.get("end") or today
    data = None
    try:
        data = N.report(get_db(), g.clinic, start, end)
    except N.NursingError as exc:
        flash(str(exc), "error")
    return render_template("nursing_report.html", r=data, start=start, end=end, **_words())


@bp.get("/nursing/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    d = N.for_patient(get_db(), g.clinic, pid)
    text = (request.args.get("hours") or "").strip()
    hours = int(text) if text in ("24", "72", "168") else 72
    chart = OC.chart(get_db(), g.clinic["id"], d["here"]["id"], now_local(g.clinic["timezone"]).replace(second=0, microsecond=0), hours) if d["here"] else None
    return render_template("nursing_patient.html", p=p, d=d, chart=chart, chart_windows=OC.WINDOWS, **_words())


@bp.post("/nursing/patient/<int:pid>/observe")
@clinical_required
def observe(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: N.record_observation(get_db(), g.clinic, g.user, pid, _whole(f.get("resp"), -1), _whole(f.get("spo2"), -1), _whole(f.get("systolic"), -1),
                                            _whole(f.get("pulse"), -1), f.get("consciousness"), f.get("temp"), on_oxygen=f.get("oxygen") == "1",
                                            spo2_scale=_whole(f.get("spo2_scale"), 1), diastolic=_whole(f.get("diastolic")), pain=_whole(f.get("pain")),
                                            at=(f.get("at") or "").strip() or None),
               "The readings are recorded.", url_for("nursing.patient", pid=pid))


@bp.post("/nursing/observation/<int:oid>/strike")
@clinical_required
def strike_observation(oid):
    row = _owned("nursing_observations", oid)
    return _do(lambda: N.strike_observation(get_db(), g.clinic, g.user, oid, request.form.get("reason")), "The readings are struck out.",
               _back(url_for("nursing.patient", pid=row["patient_id"])))


@bp.post("/nursing/observation/<int:oid>/respond")
@clinical_required
def respond(oid):
    row = _owned("nursing_observations", oid)
    return _do(lambda: N.respond(get_db(), g.clinic, g.user, oid, request.form.get("response"), at=(request.form.get("at") or "").strip() or None),
               "The response is recorded.", _back(url_for("nursing.patient", pid=row["patient_id"])))


@bp.post("/nursing/patient/<int:pid>/note")
@clinical_required
def note(pid):
    _patient(pid)
    return _do(lambda: N.add_note(get_db(), g.clinic, g.user, pid, request.form.get("kind"), request.form.get("body")), "The note is added.",
               url_for("nursing.patient", pid=pid))


@bp.post("/nursing/note/<int:nid>/strike")
@clinical_required
def strike_note(nid):
    row = _owned("nursing_notes", nid)
    return _do(lambda: N.strike_note(get_db(), g.clinic, g.user, nid, request.form.get("reason")), "The note is struck out.",
               _back(url_for("nursing.patient", pid=row["patient_id"])))


@bp.post("/nursing/patient/<int:pid>/care")
@clinical_required
def care(pid):
    _patient(pid)
    return _do(lambda: N.add_care_item(get_db(), g.clinic, g.user, pid, request.form.get("need"), request.form.get("instruction")), "The care item is added.",
               url_for("nursing.patient", pid=pid))


@bp.post("/nursing/care/<int:iid>/stop")
@clinical_required
def stop_care(iid):
    row = _owned("nursing_care_items", iid)
    return _do(lambda: N.stop_care_item(get_db(), g.clinic, g.user, iid), "The care item is stopped.", _back(url_for("nursing.patient", pid=row["patient_id"])))


@bp.post("/nursing/patient/<int:pid>/fluid")
@clinical_required
def fluid(pid):
    _patient(pid)
    f = request.form
    direction = f.get("direction")
    route = f.get("route_in") if direction == "in" else f.get("route_out")
    return _do(lambda: N.record_fluid(get_db(), g.clinic, g.user, pid, direction, route, _whole(f.get("ml"), -1), at=(f.get("at") or "").strip() or None),
               "The fluid is recorded.", url_for("nursing.patient", pid=pid))


@bp.post("/nursing/fluid/<int:fid>/strike")
@clinical_required
def strike_fluid(fid):
    row = _owned("nursing_fluids", fid)
    return _do(lambda: N.strike_fluid(get_db(), g.clinic, g.user, fid, request.form.get("reason")), "The fluid entry is struck out.",
               _back(url_for("nursing.patient", pid=row["patient_id"])))
