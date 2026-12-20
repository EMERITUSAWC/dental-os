"""HIV register screens (version 0.148): the register board (open cases, most due first, the three measures and a report for a period) and one
person's page (diagnosis, start of ART, regimen, viral loads, counselling, outcome). Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import hiv as H, maternity as M, patients as P

bp = Blueprint("hiv", __name__)


def _words():
    return {"hiv_outcomes": H.OUTCOMES, "hiv_dues": H.DUES, "hiv_states": H.STATES, "strike_reasons": M.STRIKE_REASONS}


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except H.HivError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    text = (text or "").strip().replace(",", "")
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


def _date(name):
    return (request.form.get(name) or "").strip() or None


@bp.get("/hiv")
@clinical_required
def board():
    today = _today()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = H.report(get_db(), g.clinic, start, end)
    except H.HivError as exc:
        flash(str(exc), "error")
    return render_template("hiv_board.html", b=H.board(get_db(), g.clinic), r=data, start=start, end=end, **_words())


@bp.get("/hiv/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("hiv_patient.html", p=p, h=H.for_patient(get_db(), g.clinic, pid), today=_today().isoformat(), **_words())


@bp.post("/hiv/patient/<int:pid>")
@clinical_required
def open_case(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: H.open_case(get_db(), g.clinic, g.user, pid, _date("diagnosed_on") or "", _date("art_started_on"), f.get("regimen") or ""),
               "The person is on the HIV register.", url_for("hiv.patient", pid=pid))


def _back(table, row_id):
    sql = ("SELECT patient_id FROM hiv_cases WHERE id = ? AND clinic_id = ?" if table == "hiv_cases" else
           f"SELECT c.patient_id FROM {table} x JOIN hiv_cases c ON c.id = x.case_id AND c.clinic_id = x.clinic_id WHERE x.id = ? AND x.clinic_id = ?")
    row = get_db().execute(sql, (row_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return url_for("hiv.patient", pid=row["patient_id"])


@bp.post("/hiv/case/<int:case_id>/art")
@clinical_required
def art(case_id):
    back = _back("hiv_cases", case_id)
    return _do(lambda: H.start_art(get_db(), g.clinic, g.user, case_id, _date("started_on"), request.form.get("regimen") or ""), "The start of ART is recorded.", back)


@bp.post("/hiv/case/<int:case_id>/regimen")
@clinical_required
def regimen(case_id):
    back = _back("hiv_cases", case_id)
    return _do(lambda: H.set_regimen(get_db(), g.clinic, g.user, case_id, request.form.get("regimen") or ""), "The regimen is saved.", back)


@bp.post("/hiv/case/<int:case_id>/viral-load")
@clinical_required
def viral_load(case_id):
    back = _back("hiv_cases", case_id)
    copies = _whole(request.form.get("copies"))
    return _do(lambda: H.add_viral_load(get_db(), g.clinic, g.user, case_id, -1 if copies is None else copies, _date("sampled_on")),
               "The viral load is recorded.", back)


@bp.post("/hiv/case/<int:case_id>/counselling")
@clinical_required
def counselling(case_id):
    back = _back("hiv_cases", case_id)
    return _do(lambda: H.add_counselling(get_db(), g.clinic, g.user, case_id, _date("held_on"), request.form.get("note") or ""),
               "The counselling session is recorded.", back)


@bp.post("/hiv/case/<int:case_id>/close")
@clinical_required
def close(case_id):
    back = _back("hiv_cases", case_id)
    return _do(lambda: H.close(get_db(), g.clinic, g.user, case_id, request.form.get("outcome") or "", _date("closed_on")), "The case is closed.", back)


@bp.post("/hiv/case/<int:case_id>/strike")
@clinical_required
def strike(case_id):
    back = _back("hiv_cases", case_id)
    return _do(lambda: H.strike_case(get_db(), g.clinic, g.user, case_id, request.form.get("reason")), "The case is struck out.", back)


@bp.post("/hiv/viral-load/<int:vid>/strike")
@clinical_required
def viral_load_strike(vid):
    back = _back("hiv_viral_loads", vid)
    return _do(lambda: H.strike_viral_load(get_db(), g.clinic, g.user, vid, request.form.get("reason")), "The viral load is struck out.", back)


@bp.post("/hiv/counselling/<int:sid>/strike")
@clinical_required
def counselling_strike(sid):
    back = _back("hiv_counselling", sid)
    return _do(lambda: H.strike_counselling(get_db(), g.clinic, g.user, sid, request.form.get("reason")), "The counselling session is struck out.", back)
