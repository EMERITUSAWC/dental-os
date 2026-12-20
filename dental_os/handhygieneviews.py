"""Hand hygiene observation pages (version 0.190): sessions with the compliance report, and one session's opportunities. Clinical staff
only. Staff practice data: no person cared for and no health worker is named."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import handhygiene as H
from .services.timeutil import now_local

bp = Blueprint("handhygiene", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except H.HygieneError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _int(text):
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _words():
    return {"categories": H.CATEGORIES, "moments": H.MOMENTS, "actions": H.ACTIONS}


@bp.route("/hand-hygiene", methods=["GET", "POST"])
@clinical_required
def board():
    db = get_db()
    if request.method == "POST":
        f = request.form
        sid = []

        def work():
            sid.append(H.start(db, g.clinic, g.user, _int(f.get("ward_id")), at=f.get("at")))
        resp = _do(work, "The session is started.", url_for("handhygiene.board"))
        return redirect(url_for("handhygiene.session", sid=sid[0])) if sid else resp
    today = now_local(g.clinic["timezone"]).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        rep = H.report(db, g.clinic, start, end)
    except H.HygieneError as exc:
        flash(str(exc), "error")
        rep = None
    wards = db.execute("SELECT id, name FROM wards WHERE clinic_id = ? AND active = 1 ORDER BY name, id", (g.clinic["id"],)).fetchall()
    return render_template("hh_board.html", rows=H.sessions(db, g.clinic["id"]), rep=rep, start=start, end=end, wards=wards, **_words())


@bp.route("/hand-hygiene/<int:sid>", methods=["GET", "POST"])
@clinical_required
def session(sid):
    db = get_db()
    s = H.get(db, g.clinic["id"], sid)
    if not s:
        abort(404)
    if request.method == "POST":
        f = request.form
        moments = [_int(m) for m in f.getlist("moment")]
        return _do(lambda: H.record(db, g.clinic, g.user, sid, f.get("category"), [m for m in moments if m is not None] if None not in moments else [0],
                                    f.get("action"), f.get("gloves") == "1"), "The opportunity is recorded.", url_for("handhygiene.session", sid=sid))
    ward = db.execute("SELECT name FROM wards WHERE id = ?", (s["ward_id"],)).fetchone()
    return render_template("hh_session.html", s=s, ward=ward["name"], rows=H.opportunities(db, g.clinic["id"], sid), **_words())


@bp.post("/hand-hygiene/<int:sid>/close")
@clinical_required
def close(sid):
    if not H.get(get_db(), g.clinic["id"], sid):
        abort(404)
    return _do(lambda: H.close(get_db(), g.clinic, g.user, sid), "The session is closed.", url_for("handhygiene.session", sid=sid))


@bp.post("/hand-hygiene/opportunity/<int:oid>/strike")
@clinical_required
def strike(oid):
    row = get_db().execute("SELECT session_id FROM hh_opportunities WHERE id = ? AND clinic_id = ?", (oid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: H.strike(get_db(), g.clinic, g.user, oid), "The opportunity is struck out.", url_for("handhygiene.session", sid=row["session_id"]))
