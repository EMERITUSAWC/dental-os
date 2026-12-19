"""Blood bank screens (version 0.141): the blood fridge (units in stock, soonest expiry first, receive a unit, discard one) and one person's blood
page (grouping samples, the group and whether it is confirmed, and the units in stock that suit them). Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import bloodbank as BB, maternity as M, patients as P

bp = Blueprint("blood", __name__)


def _words():
    return {"abo": BB.ABO, "rhd": BB.RHD, "products": BB.PRODUCTS, "discard_reasons": BB.DISCARD_REASONS, "group_states": BB.GROUP_STATES,
            "strike_reasons": M.STRIKE_REASONS}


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
    return render_template("blood_stock.html", s=BB.stock(get_db(), g.clinic), recent=BB.recent_units(get_db(), g.clinic),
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
    return render_template("blood_patient.html", p=p, grp=grp, matches=matches, active="blood",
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
