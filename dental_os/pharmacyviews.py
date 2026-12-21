"""Pharmacy screens (version 0.83): the queue of prescribed medicines waiting to be handed over, with what was dispensed lately (clinical staff,
not front desk), and the set-up that links each medicine to a stock item and a price (managers)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import insurance as INS, owings as OW, pharmacy as PH, stock as ST

bp = Blueprint("pharmacy", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except (PH.PharmacyError, OW.OwingError) as exc:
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
    changes = {}
    for r in PH.price_changes(db, g.clinic["id"]):
        changes.setdefault(r["drug_id"], []).append(r)
    payer_prices = {}
    for r in PH.payer_prices(db, g.clinic["id"]):
        payer_prices.setdefault(r["drug_id"], []).append(r)
    today = PH._today(g.clinic).isoformat()
    return render_template("pharmacy_setup.html", rows=PH.links(db, g.clinic["id"]), items=ST.items(db, g.clinic), changes=changes, today=today,
                           payer_prices=payer_prices, payers=INS.list_payers(db, g.clinic["id"], active_only=True),
                           today_price={r["drug_id"]: PH.price_on(db, g.clinic["id"], r["drug_id"], today) for r in PH.links(db, g.clinic["id"])})


@bp.post("/pharmacy/link")
@manager_required
def link():
    return _do(lambda: PH.link(get_db(), g.clinic, g.user["id"], _whole(request.form.get("drug_id")), _whole(request.form.get("item_id")),
                               request.form.get("unit_price")), "Saved.", url_for("pharmacy.setup"))


# 0.219: a medicine's price from a given day
@bp.post("/pharmacy/price")
@manager_required
def price_change():
    f = request.form
    return _do(lambda: PH.schedule_price(get_db(), g.clinic, g.user, _whole(f.get("drug_id")), f.get("effective_from") or "", f.get("unit_price") or ""),
               "The price change is saved.", url_for("pharmacy.setup"))


@bp.post("/pharmacy/price/<int:change_id>/remove")
@manager_required
def price_change_remove(change_id):
    return _do(lambda: PH.remove_price_change(get_db(), g.clinic, g.user, change_id), "The price change is removed.", url_for("pharmacy.setup"))


# 0.220: a payer's price for a medicine from a given day
@bp.post("/pharmacy/payer-price")
@manager_required
def payer_price():
    f = request.form
    return _do(lambda: PH.set_payer_price(get_db(), g.clinic, g.user, _whole(f.get("drug_id")), _whole(f.get("payer_id")),
                                          f.get("effective_from") or "", f.get("unit_price") or ""),
               "The payer's price is saved.", url_for("pharmacy.setup"))


@bp.post("/pharmacy/payer-price/<int:price_id>/remove")
@manager_required
def payer_price_remove(price_id):
    return _do(lambda: PH.remove_payer_price(get_db(), g.clinic, g.user, price_id), "The payer's price is removed.", url_for("pharmacy.setup"))
