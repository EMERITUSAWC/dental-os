"""Pharmacy screens (version 0.77): the dispensing queue, a prescription's lines, labels, returns and stock links."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import permissions, pharm as P, prescriptions as RX, stock as ST

bp = Blueprint("pharm", __name__)


def _fail(exc):
    get_db().rollback()
    flash(str(exc), "error")


def _rx_or_404(rid):
    r = RX.get(get_db(), g.clinic["id"], rid)
    if not r:
        abort(404)
    return r


def _checkers(db, cid):
    return [u for u in db.execute("SELECT id, display_name, role FROM users WHERE clinic_id = ? AND active = 1 ORDER BY display_name", (cid,))
            if permissions.can_clinical(u)]


@bp.get("/pharmacy")
@clinical_required
def home():
    db, cid = get_db(), g.clinic["id"]
    return render_template("pharm_home.html", att=P.attention(db, g.clinic), rows=P.queue(db, cid))


@bp.get("/pharmacy/rx/<int:rid>")
@clinical_required
def rx(rid):
    db, cid = get_db(), g.clinic["id"]
    r = _rx_or_404(rid)
    patient = db.execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (r["patient_id"], cid)).fetchone()
    linked = {l["drug_id"] for l in P.links(db, cid)}
    lines = []
    for it in RX.items(db, rid):
        lines.append({"item": it, "left": P.remaining(db, cid, it["id"]), "linked": it["drug_id"] in linked,
                      "level": ST.level(db, cid, _stock_for(db, cid, it["drug_id"])) if it["drug_id"] in linked else None})
    given = db.execute("SELECT d.*, u.display_name AS by_name FROM pharm_dispenses d JOIN users u ON u.id = d.dispensed_by "
                       "WHERE d.clinic_id = ? AND d.prescription_id = ? ORDER BY d.id DESC", (cid, rid)).fetchall()
    return render_template("pharm_rx.html", rx=r, patient=patient, lines=lines, given=given, checkers=_checkers(db, cid),
                           can_return=permissions.can_sign(g.user), status=P.STATUS)


def _stock_for(db, cid, drug_id):
    row = db.execute("SELECT stock_item_id FROM pharm_links WHERE clinic_id = ? AND drug_id = ?", (cid, drug_id)).fetchone()
    return row["stock_item_id"] if row else None


@bp.post("/pharmacy/items/<int:item_id>/dispense")
@clinical_required
def dispense(item_id):
    db, cid = get_db(), g.clinic["id"]
    item = P.rx_item(db, cid, item_id)
    if not item:
        abort(404)
    f = request.form
    try:
        qty = int(f.get("qty", "").strip())
    except ValueError:
        qty = None
    try:
        P.dispense(db, g.clinic, g.user, item_id, qty, witness_id=f.get("witness_id", type=int), note=f.get("note"),
                   override_reason=f.get("override_reason"))
        db.commit()
        flash("Dispensed.", "ok")
    except P.PharmError as exc:
        _fail(exc)
    return redirect(url_for("pharm.rx", rid=item["rx_id"]))


@bp.get("/pharmacy/dispenses/<int:did>/label")
@clinical_required
def label(did):
    db, cid = get_db(), g.clinic["id"]
    d = P.get(db, cid, did)
    if not d:
        abort(404)
    return render_template("pharm_label.html", d=d, text=P.label(db, cid, did))


@bp.post("/pharmacy/dispenses/<int:did>/return")
@clinical_required
def give_back(did):
    db, cid = get_db(), g.clinic["id"]
    d = P.get(db, cid, did)
    if not d:
        abort(404)
    try:
        P.return_dispense(db, g.clinic, g.user, did, request.form.get("reason"), request.form.get("restock") == "1")
        db.commit()
        flash("Return recorded.", "ok")
    except P.PharmError as exc:
        _fail(exc)
    return redirect(url_for("pharm.rx", rid=d["prescription_id"]))


@bp.route("/pharmacy/links", methods=["GET", "POST"])
@manager_required
def links():
    db, cid = get_db(), g.clinic["id"]
    if request.method == "POST":
        f = request.form
        try:
            if f.get("remove"):
                P.unlink(db, g.clinic, g.user["id"], f.get("drug_id", type=int))
            else:
                P.link(db, g.clinic, g.user["id"], f.get("drug_id", type=int), f.get("stock_item_id", type=int))
            db.commit()
            flash("Saved.", "ok")
        except P.PharmError as exc:
            _fail(exc)
        return redirect(url_for("pharm.links"))
    return render_template("pharm_links.html", rows=P.links(db, cid), drugs=RX.list_drugs(db, cid, active_only=True), items=[r["item"] for r in ST.items(db, g.clinic)])
