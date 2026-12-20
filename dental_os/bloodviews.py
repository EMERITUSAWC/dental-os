"""Blood bank screens (version 0.153): the blood fridge (units in stock, soonest expiry first, receive a unit, discard one) and one person's blood
page (grouping samples, the group and whether it is confirmed, and the units in stock that suit them). Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import bloodbank as BB, maternity as M, patients as P, permissions, transfusion as TR

bp = Blueprint("blood", __name__)


def _words():
    return {"abo": BB.ABO, "rhd": BB.RHD, "products": BB.PRODUCTS, "discard_reasons": BB.DISCARD_REASONS, "group_states": BB.GROUP_STATES,
            "strike_reasons": M.STRIKE_REASONS, "signs": TR.SIGNS, "outcomes": TR.OUTCOMES, "missing_words": TR.MISSING, "steps": TR.STEPS}


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except BB.BloodError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/blood")
@clinical_required
def fridge():
    from .services.timeutil import now_local
    return render_template("blood_stock.html", s=BB.stock(get_db(), g.clinic), recent=BB.recent_units(get_db(), g.clinic), prices=BB.prices(get_db(), g.clinic["id"]),
                           today=now_local(g.clinic["timezone"]).date().isoformat(), **_words())


@bp.post("/blood/unit")
@clinical_required
def receive():
    f = request.form
    return _do(lambda: BB.receive_unit(get_db(), g.clinic, g.user, f.get("unit_number") or "", f.get("product") or "", f.get("abo") or "",
                                       f.get("rhd") or "", (f.get("expires_on") or "").strip(), (f.get("received_on") or "").strip() or None),
               "The unit is in stock.", url_for("blood.fridge"))


@bp.post("/blood/unit/<int:unit_id>/discard")
@clinical_required
def discard(unit_id):
    if not get_db().execute("SELECT 1 FROM blood_units WHERE id = ? AND clinic_id = ?", (unit_id, g.clinic["id"])).fetchone():
        abort(404)
    return _do(lambda: BB.discard_unit(get_db(), g.clinic, g.user, unit_id, request.form.get("reason")), "The unit is discarded.", url_for("blood.fridge"))


@bp.get("/blood/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    from .services.timeutil import now_local
    grp = BB.group_of(get_db(), g.clinic["id"], pid)
    matches = {}
    if grp["state"] == "confirmed":
        matches = {k: BB.matching_units(get_db(), g.clinic, pid, k) for k in BB.PRODUCTS}
    staff = [u for u in get_db().execute("SELECT id, display_name, role FROM users WHERE clinic_id = ? AND active = 1 ORDER BY display_name", (g.clinic["id"],))
             if permissions.can_clinical(u) and u["id"] != g.user["id"]]
    return render_template("blood_patient.html", p=p, grp=grp, matches=matches, active="blood", tx=TR.for_patient(get_db(), g.clinic, pid), staff=staff,
                           today=now_local(g.clinic["timezone"]).date().isoformat(), **_words())


@bp.post("/blood/patient/<int:pid>/group")
@clinical_required
def group(pid):
    if not P.get(get_db(), g.clinic["id"], pid):
        abort(404)
    f = request.form
    return _do(lambda: BB.add_grouping(get_db(), g.clinic, g.user, pid, f.get("abo") or "", f.get("rhd") or "", (f.get("sampled_on") or "").strip() or None,
                                       f.get("sample_ref") or ""), "The blood group is recorded.", url_for("blood.patient", pid=pid))


@bp.post("/blood/group/<int:grouping_id>/strike")
@clinical_required
def group_strike(grouping_id):
    row = get_db().execute("SELECT patient_id FROM blood_groupings WHERE id = ? AND clinic_id = ?", (grouping_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: BB.strike_grouping(get_db(), g.clinic, g.user, grouping_id, request.form.get("reason")), "The grouping is struck out.",
               url_for("blood.patient", pid=row["patient_id"]))


@bp.get("/blood/transfusions")
@clinical_required
def transfusions():
    return render_template("blood_transfusions.html", rows=TR.board(get_db(), g.clinic), **_words())


@bp.post("/blood/patient/<int:pid>/issue")
@clinical_required
def issue(pid):
    if not P.get(get_db(), g.clinic["id"], pid):
        abort(404)
    unit = request.form.get("unit_id") or ""
    return _do(lambda: TR.issue(get_db(), g.clinic, g.user, pid, int(unit) if unit.isascii() and unit.isdigit() else None),
               "The unit is issued. Check it at the bedside with a second person.", url_for("blood.patient", pid=pid))


def _tx_patient(tid):
    row = get_db().execute("SELECT patient_id FROM transfusions WHERE id = ? AND clinic_id = ?", (tid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return url_for("blood.patient", pid=row["patient_id"])


def _whole(text):
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 6 else None


@bp.post("/blood/transfusion/<int:tid>/check")
@clinical_required
def tx_check(tid):
    back = _tx_patient(tid)
    f = request.form
    return _do(lambda: TR.bedside_check(get_db(), g.clinic, g.user, tid, _whole(f.get("second")), f.get("unit_number") or ""), "The bedside check is recorded.", back)


@bp.post("/blood/transfusion/<int:tid>/observe")
@clinical_required
def tx_observe(tid):
    back = _tx_patient(tid)
    f = request.form
    return _do(lambda: TR.observe(get_db(), g.clinic, g.user, tid, (f.get("temperature") or "").strip(), _whole(f.get("pulse")), _whole(f.get("systolic")),
                                  _whole(f.get("diastolic")), _whole(f.get("resp_rate")), (f.get("taken_at") or "").strip() or None),
               "The observations are recorded.", back)


@bp.post("/blood/transfusion/<int:tid>/start")
@clinical_required
def tx_start(tid):
    back = _tx_patient(tid)
    return _do(lambda: TR.start(get_db(), g.clinic, g.user, tid, (request.form.get("started_at") or "").strip() or None), "The transfusion has started.", back)


@bp.post("/blood/transfusion/<int:tid>/finish")
@clinical_required
def tx_finish(tid):
    back = _tx_patient(tid)
    f = request.form
    return _do(lambda: TR.finish(get_db(), g.clinic, g.user, tid, f.get("outcome") or "", f.getlist("signs"), (f.get("ended_at") or "").strip() or None,
                                 f.get("note") or ""), "The transfusion is ended.", back)


@bp.post("/blood/transfusion/<int:tid>/not-used")
@clinical_required
def tx_not_used(tid):
    back = _tx_patient(tid)
    return _do(lambda: TR.not_used(get_db(), g.clinic, g.user, tid, request.form.get("note") or ""), "The unit is marked as not used and discarded.", back)


@bp.post("/blood/prices")
@clinical_required
def set_price():
    f = request.form
    return _do(lambda: BB.set_price(get_db(), g.clinic, g.user, f.get("product") or "", f.get("price") or ""), "The price is saved.", url_for("blood.fridge"))
