"""Antenatal care screens (version 0.115): the antenatal list (every pregnancy going on) and one woman's pregnancy page, where a pregnancy is booked,
contacts are recorded and struck out, and a pregnancy is ended. Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .safeurl import local_path
from .services import maternity as M, patients as P

bp = Blueprint("maternity", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except M.MaternityError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text, blank=None):
    text = (text or "").strip()
    if not text:
        return blank
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _words():
    return {"outcomes": M.OUTCOMES, "protein": M.PROTEIN, "strike_reasons": M.STRIKE_REASONS}


@bp.get("/antenatal")
@clinical_required
def board():
    return render_template("maternity_board.html", b=M.board(get_db(), g.clinic), **_words())


@bp.get("/antenatal/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("maternity_patient.html", p=p, d=M.for_patient(get_db(), g.clinic, pid), **_words())


@bp.post("/antenatal/patient/<int:pid>/book")
@clinical_required
def book(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: M.book(get_db(), g.clinic, g.user, pid, _whole(f.get("gravida"), -1), _whole(f.get("para"), -1), lmp=(f.get("lmp") or "").strip() or None,
                              scan_edd=(f.get("scan_edd") or "").strip() or None, risk_note=f.get("risk_note")),
               "The pregnancy is booked.", url_for("maternity.patient", pid=pid))


@bp.post("/antenatal/patient/<int:pid>/contact")
@clinical_required
def contact(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: M.record_contact(get_db(), g.clinic, g.user, pid, _whole(f.get("systolic"), -1), _whole(f.get("diastolic"), -1),
                                        seen_on=(f.get("seen_on") or "").strip() or None, weight=(f.get("weight") or "").strip() or None,
                                        fundal_cm=_whole(f.get("fundal")), fetal_heart=_whole(f.get("fetal_heart")), protein=f.get("protein") or "",
                                        note=f.get("note")),
               "The contact is recorded.", url_for("maternity.patient", pid=pid))


@bp.post("/antenatal/contact/<int:kid>/strike")
@clinical_required
def strike(kid):
    row = get_db().execute("SELECT patient_id FROM anc_contacts WHERE id = ? AND clinic_id = ?", (kid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: M.strike_contact(get_db(), g.clinic, g.user, kid, request.form.get("reason")), "The contact is struck out.",
               local_path(request.form.get("back")) or url_for("maternity.patient", pid=row["patient_id"]))


@bp.post("/antenatal/pregnancy/<int:gid>/end")
@clinical_required
def end(gid):
    row = M.get(get_db(), g.clinic["id"], gid)
    if not row:
        abort(404)
    f = request.form
    return _do(lambda: M.end(get_db(), g.clinic, g.user, gid, f.get("outcome"), ended_on=(f.get("ended_on") or "").strip() or None),
               "The pregnancy is ended.", url_for("maternity.patient", pid=row["patient_id"]))
