"""Shift handover pages (version 0.163): the list of wards and handovers waiting, the report, and one ward's handover page. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import handover as H
from .services.timeutil import now_local

bp = Blueprint("handover", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except H.HandoverError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _ward(wid):
    row = get_db().execute("SELECT * FROM wards WHERE id = ? AND clinic_id = ?", (wid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _handover(hid):
    row = get_db().execute("SELECT * FROM shift_handovers WHERE id = ? AND clinic_id = ?", (hid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


@bp.get("/handover")
@clinical_required
def index():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = H.report(db, g.clinic, start, end)
    except H.HandoverError as exc:
        flash(str(exc), "error")
    wards = db.execute("SELECT * FROM wards WHERE clinic_id = ? AND active = 1 ORDER BY name, id", (g.clinic["id"],)).fetchall()
    return render_template("handover.html", wards=wards, rows=H.waiting(db, g.clinic), r=data, start=start, end=end)


@bp.get("/handover/ward/<int:wid>")
@clinical_required
def ward(wid):
    w = _ward(wid)
    db = get_db()
    return render_template("handover_ward.html", w=w, data=H.for_ward(db, g.clinic["id"], wid), people=H.people(db, g.clinic["id"], wid), parts=H.PARTS)


@bp.post("/handover/ward/<int:wid>/start")
@clinical_required
def start(wid):
    _ward(wid)
    return _do(lambda: H.start(get_db(), g.clinic, g.user, wid), "The handover is started.", url_for("handover.ward", wid=wid))


@bp.post("/handover/<int:hid>/entry")
@clinical_required
def entry(hid):
    row = _handover(hid)
    f = request.form
    return _do(lambda: H.write(get_db(), g.clinic, g.user, hid, _whole(f.get("visit_id")), f.get("situation"), f.get("background"), f.get("assessment"),
                               f.get("recommendation")), "The entry is saved.", url_for("handover.ward", wid=row["ward_id"]))


@bp.post("/handover/<int:hid>/give")
@clinical_required
def give(hid):
    row = _handover(hid)
    return _do(lambda: H.give(get_db(), g.clinic, g.user, hid), "The handover is given.", url_for("handover.ward", wid=row["ward_id"]))


@bp.post("/handover/<int:hid>/accept")
@clinical_required
def accept(hid):
    row = _handover(hid)
    return _do(lambda: H.accept(get_db(), g.clinic, g.user, hid), "You have accepted the handover.", url_for("handover.ward", wid=row["ward_id"]))
