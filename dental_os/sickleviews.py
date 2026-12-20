"""Sickle cell register screens (version 0.147): the register board (people with sickle cell disease or with tests that disagree, most due first,
with a count of traits, how far the three HbSS measures reach and a report for a period) and one person's page (tests, reviews and what is due).
Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import maternity as M, patients as P, sickle as SC

bp = Blueprint("sickle", __name__)


def _words():
    return {"sc_results": SC.RESULTS, "sc_methods": SC.METHODS, "sc_states": SC.STATES, "sc_penicillin": SC.PENICILLIN, "sc_hydroxyurea": SC.HYDROXYUREA,
            "sc_bands": SC.TCD_BANDS, "sc_dues": SC.DUES, "strike_reasons": M.STRIKE_REASONS}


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


def _whole(text):
    text = (text or "").strip()
    if not text:
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _today():
    from .services.timeutil import now_local
    return now_local(g.clinic["timezone"]).date()


@bp.get("/sickle")
@clinical_required
def board():
    today = _today()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = SC.report(get_db(), g.clinic, start, end)
    except M.MaternityError as exc:
        flash(str(exc), "error")
    return render_template("sickle_board.html", b=SC.board(get_db(), g.clinic), r=data, start=start, end=end, **_words())


@bp.get("/sickle/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("sickle_patient.html", p=p, s=SC.for_patient(get_db(), g.clinic, pid), today=_today().isoformat(), active="sickle", **_words())


@bp.post("/sickle/patient/<int:pid>/test")
@clinical_required
def test(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: SC.add_test(get_db(), g.clinic, g.user, pid, f.get("method") or "", f.get("result") or "", (f.get("tested_on") or "").strip() or None,
                                   f.get("sample_ref") or ""), "The test is recorded.", url_for("sickle.patient", pid=pid))


@bp.post("/sickle/patient/<int:pid>/review")
@clinical_required
def review(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: SC.add_review(get_db(), g.clinic, g.user, pid, f.get("penicillin") or "", f.get("hydroxyurea") or "", _whole(f.get("tcd")),
                                     (f.get("seen_on") or "").strip() or None, f.get("note") or ""), "The review is recorded.", url_for("sickle.patient", pid=pid))


def _back(table, row_id):
    row = get_db().execute(f"SELECT patient_id FROM {table} WHERE id = ? AND clinic_id = ?", (row_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return url_for("sickle.patient", pid=row["patient_id"])


@bp.post("/sickle/test/<int:test_id>/strike")
@clinical_required
def test_strike(test_id):
    back = _back("sickle_tests", test_id)
    return _do(lambda: SC.strike_test(get_db(), g.clinic, g.user, test_id, request.form.get("reason")), "The test is struck out.", back)


@bp.post("/sickle/review/<int:review_id>/strike")
@clinical_required
def review_strike(review_id):
    back = _back("sickle_reviews", review_id)
    return _do(lambda: SC.strike_review(get_db(), g.clinic, g.user, review_id, request.form.get("reason")), "The review is struck out.", back)
