"""Ward and bed screens (version 0.81): the board of wards, beds and who is in them (clinical staff), and the set-up of wards and beds (managers)."""
from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import bedcharges as BC, dischargeplan as D, visits as V, wards as W, wardstaff as WS, infection as INF
from .services import bedclean as BCL, transfers as TR
from .services.timeutil import now_local

bp = Blueprint("wards", __name__)


def _visit(vid):
    row = V.get(get_db(), g.clinic["id"], vid)
    if not row:
        abort(404)
    return row


def _bed(bid):
    row = W.get_bed(get_db(), g.clinic["id"], bid)
    if not row:
        abort(404)
    return row


def _ward(wid):
    row = W.get_ward(get_db(), g.clinic["id"], wid)
    if not row:
        abort(404)
    return row


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except (W.WardError, D.PlanError, WS.StaffError, BCL.CleaningError, TR.TransferError) as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/wards")
@clinical_required
def board():
    b = W.board(get_db(), g.clinic)
    ids = [bed["occupant"]["visit_id"] for w in b["wards"] for bed in w["beds"] if bed["occupant"]]
    pids = [bed["occupant"]["patient_id"] for w in b["wards"] for bed in w["beds"] if bed["occupant"]]
    transfers = TR.waiting(get_db(), g.clinic)                                                            # 0.223
    return render_template("ward_board.html", b=b, kinds=W.KINDS, types=V.TYPES, edd=D.days_for_visits(get_db(), g.clinic["id"], ids),   # 0.190
                           infection=INF.open_for(get_db(), g.clinic["id"], pids),   # 0.193
                           transfers=transfers, moving={t["visit_id"] for t in transfers}, transfer_reasons=TR.REASONS,
                           decline_reasons=TR.DECLINE_REASONS, active_wards=[w for w in b["wards"] if w["active"]])


@bp.post("/wards/assign")
@clinical_required
def assign():
    visit = _visit(request.form.get("visit_id", type=int))
    bed_id = request.form.get("bed_id", type=int)
    if bed_id is None:
        flash("Pick a bed.", "error")
        return redirect(url_for("wards.board"))
    _bed(bed_id)
    return _do(lambda: W.assign(get_db(), g.clinic, g.user["id"], visit["id"], bed_id), "The bed is given.", url_for("wards.board"))


@bp.post("/wards/move")
@clinical_required
def move():
    visit = _visit(request.form.get("visit_id", type=int))
    bed_id = request.form.get("bed_id", type=int)
    if bed_id is None:
        flash("Pick a bed.", "error")
        return redirect(url_for("wards.board"))
    _bed(bed_id)
    return _do(lambda: W.move(get_db(), g.clinic, g.user["id"], visit["id"], bed_id), "Moved to the new bed.", url_for("wards.board"))


@bp.post("/wards/undo")
@clinical_required
def undo():                                                                                          # 0.239
    visit = _visit(request.form.get("visit_id", type=int))
    return _do(lambda: W.undo_last(get_db(), g.clinic, g.user["id"], visit["id"]), "The last bed step is taken back.", url_for("wards.board"))


@bp.post("/wards/release")
@clinical_required
def release():
    visit = _visit(request.form.get("visit_id", type=int))
    return _do(lambda: W.release(get_db(), g.clinic, g.user["id"], visit["id"], request.form.get("left_at") or None), "The bed is free.", url_for("wards.board"))


# ----------------------------------------------------------------------------------------------------------------------------- set-up
@bp.get("/wards/setup")
@manager_required
def setup():
    b = W.board(get_db(), g.clinic)
    db, cid = get_db(), g.clinic["id"]
    rates = {w["id"]: BC.rate(db, cid, w["id"]) for w in b["wards"]}
    today = now_local(g.clinic["timezone"]).date().isoformat()
    today_rate = {w["id"]: BC.rate_on(db, cid, w["id"], today) for w in b["wards"]}
    changes = {}
    for r in BC.rate_changes(db, cid):
        changes.setdefault(r["ward_id"], []).append(r)
    out = {c["bed_id"]: c for c in W.closures(db, cid) if c["reopened_at"] is None}          # 0.206
    ward_out = {c["ward_id"]: c for c in W.ward_closures(db, cid) if c["reopened_at"] is None}   # 0.207
    bed_today = {bed["id"]: BC.bed_rate_on(db, cid, bed["id"], today) for w in b["wards"] for bed in w["beds"]}
    bed_changes = {}
    for r in BC.bed_rate_changes(db, cid):
        bed_changes.setdefault(r["bed_id"], []).append(r)
    return render_template("ward_setup.html", wards=b["wards"], kinds=W.KINDS, rates=rates, today=today, today_rate=today_rate, changes=changes,
                           bed_today=bed_today, bed_changes=bed_changes, out=out, ward_out=ward_out, close_reasons=W.CLOSE_REASONS,
                           cleaning_step=BCL.is_on(db, cid), split=BC.split_on(db, cid))


@bp.post("/wards/setup/ward")
@manager_required
def add_ward():
    f = request.form
    return _do(lambda: W.add_ward(get_db(), g.clinic, g.user["id"], f.get("name"), f.get("kind")), "Ward added.", url_for("wards.setup"))


@bp.post("/wards/<int:wid>/update")
@manager_required
def update_ward(wid):
    _ward(wid)
    f = request.form
    return _do(lambda: W.update_ward(get_db(), g.clinic, g.user["id"], wid, f.get("name"), f.get("kind")), "Ward changed.", url_for("wards.setup"))


@bp.post("/wards/<int:wid>/active")
@manager_required
def ward_active(wid):
    _ward(wid)
    on = request.form.get("active") == "1"
    return _do(lambda: W.set_ward_active(get_db(), g.clinic, g.user["id"], wid, on, reason=request.form.get("reason") or "other"),
               "Ward back in use." if on else "Ward taken out of use.", url_for("wards.setup"))


@bp.post("/wards/<int:wid>/bed")
@manager_required
def add_bed(wid):
    _ward(wid)
    return _do(lambda: W.add_bed(get_db(), g.clinic, g.user["id"], wid, request.form.get("label")), "Bed added.", url_for("wards.setup"))


@bp.post("/wards/<int:wid>/beds")
@manager_required
def add_beds(wid):
    _ward(wid)
    f = request.form
    return _do(lambda: W.add_beds(get_db(), g.clinic, g.user["id"], wid, f.get("prefix"), f.get("count")), "Beds added.", url_for("wards.setup"))


@bp.post("/wards/beds/<int:bid>/active")
@manager_required
def bed_active(bid):
    _bed(bid)
    on = request.form.get("active") == "1"
    return _do(lambda: W.set_bed_active(get_db(), g.clinic, g.user["id"], bid, on, reason=request.form.get("reason") or "other"),
               "Bed back in use." if on else "Bed taken out of use.", url_for("wards.setup"))


@bp.post("/wards/<int:wid>/rate")
@manager_required
def ward_rate(wid):
    _ward(wid)
    return _do(lambda: BC.set_rate(get_db(), g.clinic, g.user["id"], wid, request.form.get("daily_rate")), "Daily rate saved.", url_for("wards.setup"))


@bp.post("/wards/<int:wid>/rates")
@manager_required
def add_rate_change(wid):
    _ward(wid)
    f = request.form
    return _do(lambda: BC.schedule_rate(get_db(), g.clinic, g.user["id"], wid, f.get("daily_rate"), f.get("effective_from")), "Rate change saved.", url_for("wards.setup"))


@bp.post("/wards/rates/<int:rid>/remove")
@manager_required
def remove_rate_change(rid):
    if not any(r["id"] == rid for r in BC.rate_changes(get_db(), g.clinic["id"])):
        abort(404)
    return _do(lambda: BC.remove_rate_change(get_db(), g.clinic, g.user["id"], rid), "Rate change removed.", url_for("wards.setup"))


@bp.post("/wards/beds/<int:bid>/rates")
@manager_required
def add_bed_rate(bid):
    if not W.get_bed(get_db(), g.clinic["id"], bid):
        abort(404)
    f = request.form
    return _do(lambda: BC.schedule_bed_rate(get_db(), g.clinic, g.user["id"], bid, f.get("daily_rate"), f.get("effective_from")), "Bed rate saved.", url_for("wards.setup"))


@bp.post("/wards/bed-rates/<int:rid>/remove")
@manager_required
def remove_bed_rate(rid):
    if not any(r["id"] == rid for r in BC.bed_rate_changes(get_db(), g.clinic["id"])):
        abort(404)
    return _do(lambda: BC.remove_bed_rate_change(get_db(), g.clinic, g.user["id"], rid), "Bed rate removed.", url_for("wards.setup"))


# ------------------------------------------------------------------------------------------------------------------- bed charges (0.82)
@bp.get("/wards/charges/<int:pid>")
@clinical_required
def charges(pid):
    db = get_db()
    p = db.execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (pid, g.clinic["id"])).fetchone()
    if not p:
        abort(404)
    return render_template("ward_charges.html", p=p, unbilled=BC.unbilled(db, g.clinic, pid), done=BC.charges(db, g.clinic, pid))


@bp.post("/wards/charges/<int:sid>/charge")
@clinical_required
def charge(sid):
    stay = BC.get_stay(get_db(), g.clinic["id"], sid)
    if not stay:
        abort(404)
    return _do(lambda: BC.charge(get_db(), g.clinic, g.user["id"], sid), "The stay is charged to the account.", url_for("wards.charges", pid=stay["patient_id"]))


@bp.post("/wards/charges/<int:cid>/void")
@manager_required
def void_charge(cid):
    row = BC.get_charge(get_db(), g.clinic["id"], cid)
    if not row:
        abort(404)
    return _do(lambda: BC.void_charge(get_db(), g.clinic, g.user["id"], cid, request.form.get("reason")), "The charge is voided.", url_for("wards.charges", pid=row["patient_id"]))


# ------------------------------------------------------------------------------------------------------------------- discharge plans (0.190)
@bp.get("/discharges")
@clinical_required
def discharges():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    r = None
    try:
        r = D.report(db, g.clinic, start, end)
    except D.PlanError as exc:
        flash(str(exc), "error")
    return render_template("discharges.html", rows=D.board(db, g.clinic), r=r, start=start, end=end, when=D.WHEN, reasons=D.REASONS)


@bp.route("/discharges/visit/<int:vid>", methods=["GET", "POST"])
@clinical_required
def discharge_plan(vid):
    visit = _visit(vid)
    if request.method == "POST":
        f = request.form
        return _do(lambda: D.set_day(get_db(), g.clinic, g.user, vid, (f.get("day") or "").strip(), f.get("reason") or None),
                   "The expected day of discharge is saved.", url_for("wards.discharge_plan", vid=vid))
    from .services import permissions
    return render_template("discharge_plan.html", v=visit, plan=D.plan_for(get_db(), g.clinic["id"], vid), reasons=D.REASONS,
                           can_ready=permissions.can_sign(g.user), going_on=visit["status"] == "in" and visit["visit_type"] == "inpatient")


@bp.post("/discharges/visit/<int:vid>/ready")
@clinical_required
def discharge_ready(vid):
    _visit(vid)
    return _do(lambda: D.mark_ready(get_db(), g.clinic, g.user, vid, (request.form.get("at") or "").strip() or None),
               "The person is marked ready to leave.", url_for("wards.discharge_plan", vid=vid))


# ----------------------------------------------------------------------------------------------------------------------- ward staffing (0.192)
@bp.get("/wards/staffing")
@clinical_required
def staffing():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.isoformat(), request.args.get("end") or today.isoformat()
    r = None
    try:
        r = WS.report(db, g.clinic, start, end)
    except WS.StaffError as exc:
        flash(str(exc), "error")
    staff = db.execute("SELECT id, display_name FROM users WHERE clinic_id = ? AND active = 1 ORDER BY display_name", (g.clinic["id"],)).fetchall()
    wards = db.execute("SELECT id, name FROM wards WHERE clinic_id = ? AND active = 1 ORDER BY name, id", (g.clinic["id"],)).fetchall()
    upcoming = db.execute("""SELECT s.*, u.display_name, w.name AS ward_name FROM ward_shifts s JOIN users u ON u.id = s.user_id JOIN wards w ON w.id = s.ward_id
                             WHERE s.clinic_id = ? AND s.cancel_reason = '' AND s.ends_at > ? ORDER BY s.starts_at, s.id LIMIT 100""",
                          (g.clinic["id"], now_local(g.clinic["timezone"]).strftime("%Y-%m-%d %H:%M"))).fetchall()
    return render_template("ward_staffing.html", b=WS.board(db, g.clinic), r=r, start=start, end=end, staff=staff, wards=wards, upcoming=upcoming,
                           roles=WS.ROLES, reasons=WS.CANCEL_REASONS, swaps=WS.swaps(db, g.clinic["id"], 10), today=today.isoformat())


@bp.post("/wards/staffing/shift")
@clinical_required
def staffing_add():
    f = request.form

    def whole(x):
        x = (x or "").strip()
        return int(x) if x.isascii() and x.isdigit() and len(x) < 10 else -1
    return _do(lambda: WS.add_shift(get_db(), g.clinic, g.user, whole(f.get("ward_id")), whole(f.get("user_id")), f.get("role"),
                                    f.get("starts_at", ""), f.get("ends_at", "")), "The shift is added.", url_for("wards.staffing"))


@bp.post("/wards/staffing/shift/<int:sid>/cancel")
@clinical_required
def staffing_cancel(sid):
    return _do(lambda: WS.cancel_shift(get_db(), g.clinic, g.user, sid, request.form.get("reason")), "The shift is cancelled.", url_for("wards.staffing"))


# 0.228: rotas
def _whole(text):
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


@bp.post("/wards/staffing/copy-week")
@clinical_required
def staffing_copy_week():
    f = request.form
    db = get_db()
    try:
        out = WS.copy_week(db, g.clinic, g.user, _whole(f.get("ward_id")), f.get("week_start") or "", _whole(f.get("weeks")))
        db.commit()
        from .services import i18n
        flash(i18n.t(g.get("lang") or "en", "%(a)s shifts copied. Left out: %(c)s that would clash, %(f)s too far ahead.",
                     a=out["added"], c=out["clash"], f=out["too_far"]), "ok")
    except WS.StaffError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("wards.staffing"))


@bp.post("/wards/staffing/swap")
@clinical_required
def staffing_swap():
    f = request.form
    return _do(lambda: WS.swap(get_db(), g.clinic, g.user, _whole(f.get("shift_a")), _whole(f.get("shift_b"))), "The shifts are swapped.",
               url_for("wards.staffing"))


@bp.post("/wards/staffing/<int:wid>/targets")
@clinical_required
def staffing_targets(wid):
    f = request.form
    return _do(lambda: WS.set_targets(get_db(), g.clinic, g.user, wid, f.get("max_patients", ""), f.get("min_registered", "")),
               "The targets are saved.", url_for("wards.staffing"))


# 0.204: bed occupancy and length of stay
@bp.get("/wards/occupancy")
@clinical_required
def occupancy():
    from .services import bedstats as BS
    today = now_local(g.clinic["timezone"]).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    r = None
    try:
        r = BS.report(get_db(), g.clinic, start, end)
    except BS.StatsError as exc:
        flash(str(exc), "error")
    return render_template("ward_occupancy.html", r=r, start=start, end=end, kinds=W.KINDS)


# 0.205: the hospital at a glance
@bp.get("/hospital/now")
@clinical_required
def hospital_now():
    from .services import hospitalnow as HN
    return render_template("hospital_now.html", s=HN.summary(get_db(), g.clinic))


# 0.211: the month's hospital figures
@bp.get("/hospital/month")
@clinical_required
def hospital_month():
    from .services import hospitalmonth as HM
    month = (request.args.get("month") or now_local(g.clinic["timezone"]).strftime("%Y-%m")).strip()
    try:
        f = HM.figures(get_db(), g.clinic, month)
    except HM.MonthError as exc:
        flash(str(exc), "error")
        return redirect(url_for("wards.hospital_month"))
    return render_template("hospital_month.html", f=f)


# 0.213: the month's hospital figures as a spreadsheet
@bp.get("/hospital/month.csv")
@clinical_required
def hospital_month_csv():
    from .services import hospitalmonth as HM
    month = (request.args.get("month") or now_local(g.clinic["timezone"]).strftime("%Y-%m")).strip()
    try:
        f = HM.figures(get_db(), g.clinic, month)
    except HM.MonthError as exc:
        flash(str(exc), "error")
        return redirect(url_for("wards.hospital_month"))
    return Response(HM.as_csv(f), mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="hospital-figures-{f["month"]}.csv"'})


# 0.217: twelve months of the hospital figures side by side
def _year():
    from .services import hospitalmonth as HM
    last = (request.args.get("to") or now_local(g.clinic["timezone"]).strftime("%Y-%m")).strip()
    return HM, HM.year(get_db(), g.clinic, last)


@bp.get("/hospital/year")
@clinical_required
def hospital_year():
    from .services import hospitalmonth as HM
    try:
        _hm, y = _year()
    except HM.MonthError as exc:
        flash(str(exc), "error")
        return redirect(url_for("wards.hospital_year"))
    return render_template("hospital_year.html", y=y, words=HM.YEAR_WORDS)


@bp.get("/hospital/year.csv")
@clinical_required
def hospital_year_csv():
    from .services import hospitalmonth as HM
    try:
        _hm, y = _year()
    except HM.MonthError as exc:
        flash(str(exc), "error")
        return redirect(url_for("wards.hospital_year"))
    return Response(HM.year_csv(y), mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="hospital-figures-12-months-to-{y["last"]}.csv"'})



# 0.222: beds marked clean before they are given again
@bp.post("/wards/beds/<int:bid>/clean")
@clinical_required
def bed_clean(bid):
    return _do(lambda: BCL.clean(get_db(), g.clinic, g.user, bid), "The bed is marked clean.", url_for("wards.board"))


@bp.post("/wards/setup/cleaning")
@manager_required
def cleaning_step():
    on = request.form.get("cleaning_step") == "on"
    return _do(lambda: BCL.set_on(get_db(), g.clinic, g.user, on),
               "Beds must now be marked clean before they are given again." if on else "Beds no longer need to be marked clean.", url_for("wards.setup"))


# 0.223: transfer requests between wards
def _num(name):
    text = (request.form.get(name) or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


@bp.post("/wards/transfers")
@clinical_required
def transfer_request():
    return _do(lambda: TR.request(get_db(), g.clinic, g.user, _num("visit_id"), _num("ward_id"), request.form.get("reason")),
               "The transfer is asked for.", url_for("wards.board"))


@bp.post("/wards/transfers/<int:tid>/accept")
@clinical_required
def transfer_accept(tid):
    return _do(lambda: TR.accept(get_db(), g.clinic, g.user, tid, _num("bed_id")), "The person is moved.", url_for("wards.board"))


@bp.post("/wards/transfers/<int:tid>/decline")
@clinical_required
def transfer_decline(tid):
    return _do(lambda: TR.decline(get_db(), g.clinic, g.user, tid, request.form.get("reason")), "The transfer is declined.", url_for("wards.board"))


@bp.post("/wards/transfers/<int:tid>/cancel")
@clinical_required
def transfer_cancel(tid):
    return _do(lambda: TR.cancel(get_db(), g.clinic, g.user, tid), "The transfer is cancelled.", url_for("wards.board"))


# 0.224: how a stay over a rate change is charged
@bp.post("/wards/setup/bed-charges")
@manager_required
def bed_charge_rule():
    on = request.form.get("split") == "on"
    return _do(lambda: BC.set_split(get_db(), g.clinic, g.user, on),
               "A stay over a rate change is now charged night by night." if on else "A stay is now charged at the rate on the day it ended.",
               url_for("wards.setup"))
