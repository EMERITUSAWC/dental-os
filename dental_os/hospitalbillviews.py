"""Hospital billing screens (version 0.94): the tariff group list with its import, a person's hospital charges (finished visits and theatre
cases, charged by group), and the clinic's list of what is left to charge. Charging is clinical staff (not front desk), as for bed charges.
The tariff list, voiding a charge and the clinic-wide list are managers only."""
from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import drg as DRG, hospitalbill as HB, insurance as INS, visits as V
from .services.ghclaims import diagnoses
from .services.timeutil import now_local
from .services.theatre import STATUS_WORDS

bp = Blueprint("hospitalbill", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except HB.HospitalBillError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _payer_arg():
    return request.values.get("payer_id", type=int) or None


@bp.get("/hospital/tariffs")
@manager_required
def tariffs(result=None):
    db = get_db()
    cid = g.clinic["id"]
    payer_id = _payer_arg()
    today = now_local(g.clinic["timezone"]).date().isoformat()
    groups = HB.groups(db, cid, payer_id=payer_id)
    return render_template("hospital_tariffs.html", groups=groups, applies=HB.APPLIES,
                           payers=INS.list_payers(db, cid, active_only=True), payer_id=payer_id, result=result,
                           price_changes=HB.prices(db, cid), today=today,
                           today_price={t["code_id"]: HB.price_on(db, cid, t["code_id"], today) for t in groups},
                           payer_today={t["code_id"]: HB.payer_price_on(db, cid, payer_id, t["code_id"], today) for t in groups} if payer_id else {},
                           payer_changes=HB.payer_prices(db, cid, payer_id) if payer_id else [])


@bp.post("/hospital/tariffs/prices")
@manager_required
def save_price():
    f = request.form
    return _do(lambda: HB.schedule_price(get_db(), g.clinic, g.user["id"], f.get("code_id", type=int), f.get("price"), f.get("effective_from")),
               "Price change saved.", url_for("hospitalbill.tariffs"))


@bp.post("/hospital/tariffs/prices/<int:price_id>/remove")
@manager_required
def remove_price(price_id):
    if not get_db().execute("SELECT 1 FROM tariff_prices WHERE id = ? AND clinic_id = ?", (price_id, g.clinic["id"])).fetchone():
        abort(404)
    return _do(lambda: HB.remove_price(get_db(), g.clinic, g.user["id"], price_id), "Price change removed.", url_for("hospitalbill.tariffs"))


@bp.post("/hospital/tariffs/payer-prices")
@manager_required
def save_payer_price():
    f = request.form
    payer_id = f.get("payer_id", type=int)
    return _do(lambda: HB.schedule_payer_price(get_db(), g.clinic, g.user["id"], payer_id, f.get("code_id", type=int), f.get("price"),
                                               f.get("effective_from")),
               "Payer price change saved.", url_for("hospitalbill.tariffs", payer_id=payer_id or None))


@bp.post("/hospital/tariffs/payer-prices/<int:change_id>/remove")
@manager_required
def remove_payer_price(change_id):
    row = get_db().execute("SELECT payer_id FROM payer_fee_changes WHERE id = ? AND clinic_id = ?", (change_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: HB.remove_payer_price(get_db(), g.clinic, g.user["id"], change_id), "Payer price change removed.",
               url_for("hospitalbill.tariffs", payer_id=row["payer_id"]))


@bp.post("/hospital/tariffs")
@manager_required
def save_tariff():
    f = request.form
    return _do(lambda: HB.save_group(get_db(), g.clinic, g.user["id"], f.get("code"), f.get("name"), f.get("applies_to"), f.get("price"),
                                     f.get("payer_id", type=int)),
               "Tariff group saved.", url_for("hospitalbill.tariffs", payer_id=f.get("payer_id", type=int) or None))


@bp.post("/hospital/tariffs/import")
@manager_required
def import_tariffs():
    db = get_db()
    up = request.files.get("file")
    if not up or not up.filename:
        flash("Choose a file first.", "error")
        return redirect(url_for("hospitalbill.tariffs"))
    keep = request.form.get("keep") == "1"
    try:
        result = HB.import_list(db, g.clinic, g.user["id"], up.filename, up.read(HB.migrate.MAX_BYTES + 1), _payer_arg(), keep=keep,
                              starts_on=request.form.get("starts_on"))
    except HB.HospitalBillError as exc:
        db.rollback()
        flash(str(exc), "error")
        return redirect(url_for("hospitalbill.tariffs"))
    result["kept"] = keep
    if keep:
        flash("Tariff list imported.", "ok")
    return tariffs(result=result)


@bp.get("/hospital/tariffs.csv")
@manager_required
def tariffs_csv():
    today = now_local(g.clinic["timezone"]).date().isoformat()
    try:
        day = HB.export_day(request.args.get("day"), today)
        text = HB.export_csv(get_db(), g.clinic, _payer_arg(), day)
    except HB.HospitalBillError as exc:
        flash(str(exc), "error")
        return redirect(url_for("hospitalbill.tariffs", payer_id=_payer_arg()))
    return Response(text, mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename=tariff-groups-{day}.csv"})


@bp.get("/patients/<int:pid>/hospital-charges")
@clinical_required
def patient(pid):
    db = get_db()
    cid = g.clinic["id"]
    p = db.execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (pid, cid)).fetchone()
    if not p:
        abort(404)
    d = HB.for_patient(db, g.clinic, pid)
    hints = {("visit", v["id"]): DRG.for_visit(db, cid, pid, v) for v in d["visits"] if not v["charge_id"]}
    hints.update({("case", c["id"]): DRG.for_case(db, cid, pid, c) for c in d["cases"] if not c["charge_id"]})
    return render_template("hospital_charges.html", p=p, d=d, types=V.TYPES, applies=HB.APPLIES, hints=hints,
                           groups=HB.groups(db, cid), dx=diagnoses(db, cid), case_words=STATUS_WORDS,
                           price_on=lambda code_id, day: HB.price_on(db, cid, code_id, day))


def _visit(vid):
    row = get_db().execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


@bp.post("/visits/<int:vid>/charge")
@clinical_required
def charge_visit(vid):
    v = _visit(vid)
    return _do(lambda: HB.charge_visit(get_db(), g.clinic, g.user["id"], vid, request.form.get("code_id"), request.form.get("dx")),
               "The visit is charged to the account.", url_for("hospitalbill.patient", pid=v["patient_id"]))


@bp.post("/visits/<int:vid>/payer-ref")
@clinical_required
def payer_ref(vid):
    v = _visit(vid)
    return _do(lambda: HB.set_payer_ref(get_db(), g.clinic, g.user["id"], vid, request.form.get("payer_ref")),
               "Attendance code saved.", url_for("hospitalbill.patient", pid=v["patient_id"]))


@bp.post("/theatre/cases/<int:case_id>/charge")
@clinical_required
def charge_case(case_id):
    c = get_db().execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, g.clinic["id"])).fetchone()
    if not c:
        abort(404)
    return _do(lambda: HB.charge_case(get_db(), g.clinic, g.user["id"], case_id, request.form.get("code_id"), request.form.get("dx")),
               "The theatre case is charged to the account.", url_for("hospitalbill.patient", pid=c["patient_id"]))


@bp.post("/hospital/charges/<kind>/<int:charge_id>/void")
@manager_required
def void(kind, charge_id):
    row = HB.get_charge(get_db(), g.clinic["id"], kind, charge_id)
    if not row:
        abort(404)
    return _do(lambda: HB.void_charge(get_db(), g.clinic, g.user["id"], kind, charge_id, request.form.get("reason")),
               "The charge is voided.", url_for("hospitalbill.patient", pid=row["patient_id"]))


def _unbilled_page(result=None):
    return render_template("hospital_unbilled.html", u=HB.unbilled(get_db(), g.clinic), types=V.TYPES, result=result)


@bp.get("/hospital/unbilled")
@manager_required
def unbilled():
    return _unbilled_page()


@bp.post("/hospital/unbilled/charge-clear")
@manager_required
def charge_clear():
    """Charge what has one clear answer. Without the tick it is a preview and saves nothing."""
    db = get_db()
    keep = request.form.get("keep") == "1"
    limit = request.form.get("limit", type=int)
    if not limit or not 1 <= limit <= HB.MAX_CLEAR:
        limit = 200
    try:
        result = HB.charge_clear(db, g.clinic, g.user["id"], keep=keep, limit=limit)
    except HB.HospitalBillError as exc:
        db.rollback()
        flash(str(exc), "error")
        return redirect(url_for("hospitalbill.unbilled"))
    if keep:
        flash("Charges made." if result["charged"] else "Nothing was clear enough to charge.", "ok")
    return _unbilled_page(result)


# ------------------------------------------------------------------------------------------------------------- diagnosis rules (0.105)
def _drg_do(work, done):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except DRG.DrgError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("hospitalbill.drg_rules"))


@bp.get("/hospital/drg-rules")
@manager_required
def drg_rules(result=None):
    db = get_db()
    cid = g.clinic["id"]
    return render_template("hospital_drg_rules.html", rules=DRG.rules(db, cid), groups=HB.groups(db, cid), applies=HB.APPLIES, result=result)


@bp.post("/hospital/drg-rules")
@manager_required
def drg_add():
    f = request.form
    return _drg_do(lambda: DRG.add_rule(get_db(), g.clinic, g.user, f.get("dx"), f.get("code_id")), "The rule is added.")


@bp.post("/hospital/drg-rules/<int:rule_id>/remove")
@manager_required
def drg_remove(rule_id):
    return _drg_do(lambda: DRG.remove_rule(get_db(), g.clinic, g.user, rule_id), "The rule is removed.")


@bp.post("/hospital/drg-rules/import")
@manager_required
def drg_import():
    db = get_db()
    up = request.files.get("file")
    if not up or not up.filename:
        flash("Choose a file first.", "error")
        return redirect(url_for("hospitalbill.drg_rules"))
    keep = request.form.get("keep") == "1"
    try:
        result = DRG.import_rules(db, g.clinic, g.user, up.filename, up.read(HB.migrate.MAX_BYTES + 1), keep=keep)
    except DRG.DrgError as exc:
        db.rollback()
        flash(str(exc), "error")
        return redirect(url_for("hospitalbill.drg_rules"))
    result["kept"] = keep
    if keep:
        flash("Diagnosis rules imported.", "ok")
    return drg_rules(result=result)
