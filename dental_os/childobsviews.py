"""Children's readings pages (version 0.186): the board of children here with their latest set, one child's readings, and the clinic's age bands
and limits (set by a manager). Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import childobs as C, nursing as N, patients as P
from .services.timeutil import now_local

bp = Blueprint("childobs", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except C.ChildObsError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    """The number typed, -1 when it is not a plain whole number (so the service refuses it), None when blank."""
    text = (text or "").strip()
    if not text:
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _words():
    return {"measures": C.MEASURE_WORDS, "conscious": C.CONSCIOUSNESS, "flag_words": C.FLAG_WORDS, "responses": N.RESPONSES, "reasons": N.STRIKE_REASONS}


@bp.get("/children/readings")
@clinical_required
def board():
    return render_template("child_board.html", rows=C.board(get_db(), g.clinic), **_words())


@bp.get("/children/limits")
@clinical_required
def limits():
    db = get_db()
    bands = [dict(b, limits=C.limits(db, g.clinic["id"], b["id"])) for b in C.bands(db, g.clinic["id"])]
    return render_template("child_limits.html", bands=bands, **_words())


@bp.post("/children/limits/band")
@clinical_required
def add_band():
    f = request.form
    return _do(lambda: C.add_band(get_db(), g.clinic, g.user, f.get("label"), _whole(f.get("from_months")), _whole(f.get("to_months"))),
               "The age band is added.", url_for("childobs.limits"))


@bp.post("/children/limits/<int:bid>")
@clinical_required
def set_limits(bid):
    f = request.form

    def work():
        for m in C.MEASURES:
            if ("low_" + m) in f or ("high_" + m) in f:
                C.set_limit(get_db(), g.clinic, g.user, bid, m, f.get("low_" + m, ""), f.get("high_" + m, ""))
    return _do(work, "The limits are saved.", url_for("childobs.limits"))


@bp.post("/children/limits/<int:bid>/active")
@clinical_required
def band_active(bid):
    return _do(lambda: C.set_band_active(get_db(), g.clinic, g.user, bid, request.form.get("active") == "1"), "The band is changed.", url_for("childobs.limits"))


@bp.route("/children/patient/<int:pid>", methods=["GET", "POST"])
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    if request.method == "POST":
        f = request.form
        return _do(lambda: C.record(db, g.clinic, g.user, pid, _whole(f.get("resp")), _whole(f.get("pulse")), _whole(f.get("spo2")), f.get("temp", ""),
                                    f.get("consciousness"), systolic=_whole(f.get("systolic")), on_oxygen=f.get("on_oxygen") == "1",
                                    concern=f.get("concern") == "1", at=(f.get("at") or "").strip() or None),
                   "The readings are recorded.", url_for("childobs.patient", pid=pid))
    band = None
    try:
        band = C.band_for_age(db, g.clinic["id"], C.months_old(p["dob"], now_local(g.clinic["timezone"]).date())) if p["dob"] else None
    except (TypeError, ValueError):
        band = None
    return render_template("child_patient.html", p=p, rows=C.for_patient(db, g.clinic["id"], pid), band=band, **_words())


def _reading(oid):
    row = get_db().execute("SELECT * FROM child_observations WHERE id = ? AND clinic_id = ?", (oid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


@bp.post("/children/readings/<int:oid>/respond")
@clinical_required
def respond(oid):
    row = _reading(oid)
    return _do(lambda: C.respond(get_db(), g.clinic, g.user, oid, request.form.get("response"), (request.form.get("at") or "").strip() or None),
               "The response is recorded.", url_for("childobs.patient", pid=row["patient_id"]))


@bp.post("/children/readings/<int:oid>/strike")
@clinical_required
def strike(oid):
    row = _reading(oid)
    return _do(lambda: C.strike(get_db(), g.clinic, g.user, oid, request.form.get("reason")), "The set is struck out.",
               url_for("childobs.patient", pid=row["patient_id"]))
