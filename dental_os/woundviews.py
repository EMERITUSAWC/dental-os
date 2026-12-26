"""Wound chart pages (version 0.246): the board of open wounds and one person's wounds. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import patients as P, wounds as W

bp = Blueprint("wounds", __name__)


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _wound(wid):
    w = W.get(get_db(), g.clinic["id"], wid)
    if not w:
        abort(404)
    return w


def _words():
    return {"kinds": W.KINDS, "tissues": W.TISSUE, "exudates": W.EXUDATE, "infections": W.INFECTION, "sources": W.SOURCES}


def _do(fn, ok, back):
    db = get_db()
    try:
        fn()
        db.commit()
        flash(ok, "ok")
    except W.WoundError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/wounds")
@clinical_required
def board():
    return render_template("wounds.html", rows=W.board(get_db(), g.clinic), **_words())


@bp.get("/wounds/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("wounds_patient.html", p=p, wounds=W.for_patient(get_db(), g.clinic["id"], pid), **_words())


@bp.post("/wounds/patient/<int:pid>")
@clinical_required
def open_wound(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: W.open_wound(get_db(), g.clinic, g.user, pid, f.get("site") or "", f.get("kind") or "", f.get("at")),
               "The wound is on the chart.", url_for("wounds.patient", pid=pid))


@bp.post("/wounds/<int:wid>/review")
@clinical_required
def review(wid):
    w = _wound(wid)
    f = request.form
    return _do(lambda: W.review(get_db(), g.clinic, g.user, wid, f.get("length_mm") or "", f.get("width_mm") or "", f.get("depth_mm") or None,
                                f.getlist("tissue"), f.get("exudate") or "", f.getlist("infection"), f.get("note") or "", f.get("dressing") or "",
                                f.get("next_due") or None, f.get("at")),
               "The wound review is recorded.", url_for("wounds.patient", pid=w["patient_id"]))


@bp.post("/wounds/<int:wid>/healed")
@clinical_required
def healed(wid):
    w = _wound(wid)
    return _do(lambda: W.heal(get_db(), g.clinic, g.user, wid, request.form.get("at")), "The wound is closed as healed.",
               url_for("wounds.patient", pid=w["patient_id"]))
