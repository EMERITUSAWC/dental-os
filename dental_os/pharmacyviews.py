"""Pharmacy screens (version 0.83): the queue of prescribed medicines waiting to be handed over, with what was dispensed lately (clinical staff,
not front desk), and the set-up that links each medicine to a stock item and a price (managers)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import drugprices as DP, insurance as INS, owings as OW, pharmacy as PH, stock as ST

bp = Blueprint("pharmacy", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except (PH.PharmacyError, OW.OwingError, DP.DrugPriceError) as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    """The number typed, or None when it is not a plain whole number."""
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 7 else None


@bp.get("/pharmacy")
@clinical_required
def queue():
    db = get_db()
    return render_template("pharmacy.html", waiting=PH.waiting(db, g.clinic), recent=PH.recent(db, g.clinic), owings=OW.open_list(db, g.clinic))


@bp.post("/pharmacy/dispense/<int:item_id>")
@clinical_required
def dispense(item_id):
    if not PH.get_item(get_db(), g.clinic["id"], item_id):
        abort(404)
    owed = (request.form.get("owed") or "").strip()
    if owed:                                                                       # 0.179: part supply, the rest owed
        return _do(lambda: OW.part_dispense(get_db(), g.clinic, g.user, item_id, _whole(request.form.get("qty")), _whole(owed),
                                            request.form.get("reason")), "Dispensed. The rest is owed.", url_for("pharmacy.queue"))
    return _do(lambda: PH.dispense(get_db(), g.clinic, g.user, item_id, _whole(request.form.get("qty")),
                                       request.form.get("reason")), "Dispensed.", url_for("pharmacy.queue"))


@bp.post("/pharmacy/owing/<int:oid>/supply")
@clinical_required
def owing_supply(oid):
    if not OW.get(get_db(), g.clinic["id"], oid):
        abort(404)
    return _do(lambda: OW.supply(get_db(), g.clinic, g.user, oid, request.form.get("reason")), "The rest is handed over.", url_for("pharmacy.queue"))


@bp.post("/pharmacy/owing/<int:oid>/close")
@clinical_required
def owing_close(oid):
    if not OW.get(get_db(), g.clinic["id"], oid):
        abort(404)
    return _do(lambda: OW.cancel(get_db(), g.clinic, g.user, oid, request.form.get("reason")), "The owing is closed.", url_for("pharmacy.queue"))


@bp.post("/pharmacy/return/<int:did>")
@manager_required
def return_dispense(did):
    if not PH.get_dispense(get_db(), g.clinic["id"], did):
        abort(404)
    return _do(lambda: PH.return_dispense(get_db(), g.clinic, g.user, did, request.form.get("reason")), "The dispense is taken back.", url_for("pharmacy.queue"))


@bp.get("/pharmacy/setup")
@manager_required
def setup():
    db = get_db()
    cid, today = g.clinic["id"], PH._today(g.clinic).isoformat()
    rows = PH.links(db, cid)
    clinic_changes, payer_changes = {}, {}
    for r in DP.clinic_changes(db, cid):
        clinic_changes.setdefault(r["drug_id"], []).append(r)
    for r in DP.payer_changes(db, cid):
        payer_changes.setdefault(r["drug_id"], []).append(r)
    price_today = {r["drug_id"]: DP.clinic_price_on(db, cid, r["drug_id"], today) for r in rows if r["item_id"] is not None}
    return render_template("pharmacy_setup.html", rows=rows, items=ST.items(db, g.clinic), today=today, price_today=price_today,
                           clinic_changes=clinic_changes, payer_changes=payer_changes, payers=INS.list_payers(db, cid, active_only=True))


@bp.post("/pharmacy/link")
@manager_required
def link():
    return _do(lambda: PH.link(get_db(), g.clinic, g.user["id"], _whole(request.form.get("drug_id")), _whole(request.form.get("item_id")),
                               request.form.get("unit_price")), "Saved.", url_for("pharmacy.setup"))


@bp.post("/pharmacy/prices")
@manager_required
def add_price():
    f = request.form
    return _do(lambda: DP.schedule_clinic_price(get_db(), g.clinic, g.user["id"], _whole(f.get("drug_id")), f.get("unit_price"), f.get("effective_from")),
               "Price saved.", url_for("pharmacy.setup"))


@bp.post("/pharmacy/prices/<int:rid>/remove")
@manager_required
def remove_price(rid):
    if not any(r["id"] == rid for r in DP.clinic_changes(get_db(), g.clinic["id"])):
        abort(404)
    return _do(lambda: DP.remove_clinic_change(get_db(), g.clinic, g.user["id"], rid), "Price removed.", url_for("pharmacy.setup"))


@bp.post("/pharmacy/payer-prices")
@manager_required
def add_payer_price():
    f = request.form
    return _do(lambda: DP.schedule_payer_price(get_db(), g.clinic, g.user["id"], _whole(f.get("payer_id")), _whole(f.get("drug_id")),
                                               f.get("unit_price"), f.get("effective_from")), "Payer price saved.", url_for("pharmacy.setup"))


@bp.post("/pharmacy/payer-prices/<int:rid>/remove")
@manager_required
def remove_payer_price(rid):
    if not any(r["id"] == rid for r in DP.payer_changes(get_db(), g.clinic["id"])):
        abort(404)
    return _do(lambda: DP.remove_payer_change(get_db(), g.clinic, g.user["id"], rid), "Payer price removed.", url_for("pharmacy.setup"))
