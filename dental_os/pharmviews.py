"""Pharmacy screens (version 0.77): the dispensing queue, a prescription's lines, labels, returns and stock links."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import permissions, cdregister as CD, pharm as P, pharmrecall as RC, prescriptions as RX, pharmreport as PR, purchase as PO, pharmcount as PCT, stock as ST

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
    return render_template("pharm_home.html", att=P.attention(db, g.clinic), rows=P.queue(db, cid), low=P.low_stock(db, g.clinic), waiting_orders=PO.waiting(db, cid),
                           cd=CD.attention(db, g.clinic) if CD.items(db, g.clinic) else None)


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


@bp.route("/pharmacy/receive", methods=["GET", "POST"])
@clinical_required
def receive():
    db, cid = get_db(), g.clinic["id"]
    linked = {l["stock_item_id"] for l in P.links(db, cid)}
    if request.method == "POST":
        f = request.form
        try:
            item_id = f.get("item_id", type=int)
            if item_id not in linked:
                raise RC.RecallError("Pick a stock item that is linked to a medicine.")
            qty = f.get("qty", type=int)
            if not qty:
                raise RC.RecallError("Enter how many came in, as a whole number.")
            RC.receive(db, g.clinic, g.user["id"], item_id, qty, f.get("lot"), expires_on=(f.get("expires_on") or "").strip() or None,
                       note=(f.get("note") or "").strip() or None)
            db.commit()
            flash("Delivery recorded.", "ok")
            return redirect(url_for("pharm.receive"))
        except RC.RecallError as exc:
            _fail(exc)
    items = [r["item"] for r in ST.items(db, g.clinic) if r["item"]["id"] in linked]
    return render_template("pharm_receive.html", items=items, lots={i["id"]: RC.lots(db, cid, i["id"]) for i in items})


@bp.route("/pharmacy/recalls", methods=["GET", "POST"])
@clinical_required
def recalls():
    db, cid = get_db(), g.clinic["id"]
    if request.method == "POST":
        if g.user["role"] != "manager":
            abort(403)
        f = request.form
        try:
            rid = RC.open_recall(db, g.clinic, g.user, f.get("item_id", type=int), f.get("lot"), f.get("reason"))
            db.commit()
            flash("Recall opened. Everyone who was given that lot is listed below.", "ok")
            return redirect(url_for("pharm.recall", rid=rid))
        except RC.RecallError as exc:
            _fail(exc)
    linked = {l["stock_item_id"] for l in P.links(db, cid)}
    items = [r["item"] for r in ST.items(db, g.clinic) if r["item"]["id"] in linked]
    return render_template("pharm_recalls.html", rows=RC.recalls(db, cid), items=items, lots={i["id"]: RC.lots(db, cid, i["id"]) for i in items},
                           can_open=g.user["role"] == "manager")


@bp.get("/pharmacy/recalls/<int:rid>")
@clinical_required
def recall(rid):
    db, cid = get_db(), g.clinic["id"]
    r = RC.get(db, cid, rid)
    if not r:
        abort(404)
    rows = RC.affected(db, cid, rid)
    return render_template("pharm_recall.html", r=r, rows=rows, outcomes=RC.OUTCOMES, reached=RC.REACHED,
                           left=len([a for a in rows if a["outcome"] not in RC.REACHED]), can_close=g.user["role"] == "manager",
                           on_hand=[x for x in RC.lots(db, cid, r["item_id"]) if x["lot"] == r["lot"]])


@bp.post("/pharmacy/recalls/<int:rid>/action")
@clinical_required
def recall_action(rid):
    db, cid = get_db(), g.clinic["id"]
    if not RC.get(db, cid, rid):
        abort(404)
    f = request.form
    try:
        RC.record_action(db, g.clinic, g.user, rid, f.get("dispense_id", type=int), f.get("outcome"), f.get("note"))
        db.commit()
        flash("Saved.", "ok")
    except RC.RecallError as exc:
        _fail(exc)
    return redirect(url_for("pharm.recall", rid=rid))


@bp.post("/pharmacy/recalls/<int:rid>/close")
@manager_required
def recall_close(rid):
    db, cid = get_db(), g.clinic["id"]
    if not RC.get(db, cid, rid):
        abort(404)
    try:
        RC.close(db, g.clinic, g.user, rid, request.form.get("note"))
        db.commit()
        flash("Recall closed.", "ok")
    except RC.RecallError as exc:
        _fail(exc)
    return redirect(url_for("pharm.recall", rid=rid))


# ------------------------------------------------------------------------------------------------ controlled drugs register
def _cd_item_or_404(item_id):
    db, cid = get_db(), g.clinic["id"]
    if not CD.is_controlled(db, cid, item_id) or not ST.get_item(db, cid, item_id):
        abort(404)
    return ST.get_item(db, cid, item_id)


def _staff(db, cid):
    return _checkers(db, cid)


@bp.get("/pharmacy/controlled")
@clinical_required
def controlled():
    return render_template("cd_home.html", rows=CD.items(get_db(), g.clinic), every=CD.CHECK_EVERY_DAYS)


@bp.get("/pharmacy/controlled/<int:item_id>")
@clinical_required
def controlled_item(item_id):
    db, cid = get_db(), g.clinic["id"]
    item = _cd_item_or_404(item_id)
    return render_template("cd_item.html", item=item, entries=CD.register(db, cid, item_id), balance=ST.level(db, cid, item_id),
                           checks=CD.checks(db, cid, item_id), open_d={d["id"] for d in CD.discrepancies(db, cid, item_id)},
                           staff=[u for u in _staff(db, cid) if u["id"] != g.user["id"]], can_resolve=g.user["role"] == "manager")


@bp.get("/pharmacy/controlled/<int:item_id>.csv")
@clinical_required
def controlled_csv(item_id):
    import csv
    import io
    from flask import Response
    db, cid = get_db(), g.clinic["id"]
    item = _cd_item_or_404(item_id)
    buf = io.StringIO()
    csv.writer(buf).writerows(CD.csv_rows(db, cid, item_id))
    r = Response(buf.getvalue(), mimetype="text/csv")
    r.headers["Content-Disposition"] = 'attachment; filename="controlled-drug-register-%d.csv"' % item["id"]
    r.headers["Cache-Control"] = "no-store"
    return r


@bp.post("/pharmacy/controlled/<int:item_id>/check")
@clinical_required
def controlled_check(item_id):
    db = get_db()
    _cd_item_or_404(item_id)
    f = request.form
    try:
        CD.check(db, g.clinic, g.user, item_id, f.get("counted", type=int), f.get("witness_id", type=int), f.get("note"))
        db.commit()
        flash("Check recorded.", "ok")
    except CD.CdError as exc:
        _fail(exc)
    return redirect(url_for("pharm.controlled_item", item_id=item_id))


@bp.post("/pharmacy/controlled/<int:item_id>/destroy")
@clinical_required
def controlled_destroy(item_id):
    db = get_db()
    _cd_item_or_404(item_id)
    f = request.form
    try:
        CD.destroy(db, g.clinic, g.user, item_id, f.get("qty", type=int), f.get("reason"), f.get("witness_id", type=int))
        db.commit()
        flash("Destruction recorded.", "ok")
    except CD.CdError as exc:
        _fail(exc)
    return redirect(url_for("pharm.controlled_item", item_id=item_id))


@bp.post("/pharmacy/controlled/<int:item_id>/resolve/<int:check_id>")
@manager_required
def controlled_resolve(item_id, check_id):
    db = get_db()
    _cd_item_or_404(item_id)
    f = request.form
    try:
        row = db.execute("SELECT item_id FROM cd_checks WHERE id = ? AND clinic_id = ?", (check_id, g.clinic["id"])).fetchone()
        if not row or row["item_id"] != item_id:
            abort(404)
        CD.resolve(db, g.clinic, g.user, check_id, f.get("note"), adjust=bool(f.get("adjust")))
        db.commit()
        flash("Discrepancy closed.", "ok")
    except CD.CdError as exc:
        _fail(exc)
    return redirect(url_for("pharm.controlled_item", item_id=item_id))


# ------------------------------------------------------------------------------------------------------- purchase orders
def _order_or_404(oid):
    o = PO.get(get_db(), g.clinic["id"], oid)
    if not o:
        abort(404)
    return o


@bp.get("/pharmacy/orders")
@clinical_required
def orders():
    db, cid = get_db(), g.clinic["id"]
    return render_template("pharm_orders.html", rows=PO.orders(db, cid), groups=PO.suggestions(db, g.clinic) if g.user["role"] == "manager" else [],
                           suppliers=ST.suppliers(db, cid, True))


@bp.post("/pharmacy/orders")
@manager_required
def order_new():
    db = get_db()
    f = request.form
    try:
        oid = PO.create(db, g.clinic, g.user, f.get("supplier_id", type=int), f.get("note"), from_suggestion=f.get("from_suggestion") == "1")
        db.commit()
        flash("Order made.", "ok")
        return redirect(url_for("pharm.order", oid=oid))
    except PO.PurchaseError as exc:
        _fail(exc)
        return redirect(url_for("pharm.orders"))


@bp.get("/pharmacy/orders/<int:oid>")
@clinical_required
def order(oid):
    db, cid = get_db(), g.clinic["id"]
    o = _order_or_404(oid)
    ls = PO.lines(db, cid, oid)
    items = [r["item"] for r in ST.items(db, g.clinic) if r["item"]["supplier_id"] == o["supplier_id"]] if o["status"] == "draft" else []
    return render_template("pharm_order.html", o=o, lines=ls, state=PO.state(o, ls), items=items, total_p=sum(l["total_p"] for l in ls))


@bp.get("/pharmacy/orders/<int:oid>/text")
@clinical_required
def order_text(oid):
    _order_or_404(oid)
    return PO.as_text(get_db(), g.clinic, oid), 200, {"Content-Type": "text/plain; charset=utf-8"}


def _order_action(oid, fn, ok):
    db = get_db()
    _order_or_404(oid)
    try:
        fn(db)
        db.commit()
        flash(ok, "ok")
    except PO.PurchaseError as exc:
        _fail(exc)
    return redirect(url_for("pharm.order", oid=oid))


@bp.post("/pharmacy/orders/<int:oid>/line")
@manager_required
def order_add(oid):
    f = request.form
    return _order_action(oid, lambda db: PO.add_line(db, g.clinic, g.user, oid, f.get("item_id", type=int), f.get("qty", type=int)), "Line added.")


@bp.post("/pharmacy/orders/<int:oid>/line/<int:lid>/qty")
@manager_required
def order_qty(oid, lid):
    f = request.form
    return _order_action(oid, lambda db: PO.set_qty(db, g.clinic, g.user, oid, lid, f.get("qty", type=int)), "Saved.")


@bp.post("/pharmacy/orders/<int:oid>/line/<int:lid>/remove")
@manager_required
def order_remove(oid, lid):
    return _order_action(oid, lambda db: PO.remove_line(db, g.clinic, g.user, oid, lid), "Line removed.")


@bp.post("/pharmacy/orders/<int:oid>/send")
@manager_required
def order_send(oid):
    return _order_action(oid, lambda db: PO.send(db, g.clinic, g.user, oid), "Order marked as sent.")


@bp.post("/pharmacy/orders/<int:oid>/cancel")
@manager_required
def order_cancel(oid):
    return _order_action(oid, lambda db: PO.cancel(db, g.clinic, g.user, oid), "Order cancelled.")


@bp.post("/pharmacy/orders/<int:oid>/receive/<int:lid>")
@clinical_required
def order_receive(oid, lid):
    f = request.form
    return _order_action(oid, lambda db: PO.receive(db, g.clinic, g.user, oid, lid, f.get("qty", type=int), f.get("lot"), f.get("expires_on")),
                         "Delivery recorded.")


# --------------------------------------------------------------------------------------------------------- month report
@bp.get("/pharmacy/report")
@manager_required
def report():
    try:
        month = PR.month_of(g.clinic, request.args.get("month"))
    except PR.ReportError as exc:
        flash(str(exc), "error")
        month = PR.month_of(g.clinic)
    return render_template("pharm_report.html", rep=PR.report(get_db(), g.clinic, month), month=month)


@bp.get("/pharmacy/report.csv")
@manager_required
def report_csv():
    import csv
    import io
    from flask import Response
    try:
        month = PR.month_of(g.clinic, request.args.get("month"))
    except PR.ReportError:
        abort(400)
    buf = io.StringIO()
    csv.writer(buf).writerows(PR.csv_rows(get_db(), g.clinic, month))
    r = Response(buf.getvalue(), mimetype="text/csv")
    r.headers["Content-Disposition"] = 'attachment; filename="pharmacy-report-%s.csv"' % month
    r.headers["Cache-Control"] = "no-store"
    return r


# --------------------------------------------------------------------------------------------------------- stock counts
def _count_or_404(cid_):
    c = PCT.get(get_db(), g.clinic["id"], cid_)
    if not c:
        abort(404)
    return c


@bp.get("/pharmacy/counts")
@clinical_required
def counts():
    return render_template("pharm_counts.html", rows=PCT.counts(get_db(), g.clinic["id"]), open_=PCT.open_count(get_db(), g.clinic["id"]))


@bp.post("/pharmacy/counts")
@clinical_required
def count_start():
    db = get_db()
    try:
        cid_ = PCT.start(db, g.clinic, g.user, request.form.get("note"))
        db.commit()
        flash("Count started. Count each medicine and write the number down.", "ok")
        return redirect(url_for("pharm.count", cid_=cid_))
    except PCT.CountError as exc:
        _fail(exc)
        return redirect(url_for("pharm.counts"))


@bp.get("/pharmacy/counts/<int:cid_>")
@clinical_required
def count(cid_):
    c = _count_or_404(cid_)
    ls = PCT.lines(get_db(), g.clinic["id"], cid_)
    return render_template("pharm_count.html", c=c, lines=ls, differences=sum(1 for l in ls if l["variance"]), counted=sum(1 for l in ls if l["counted"] is not None))


def _count_action(cid_, fn, ok):
    db = get_db()
    _count_or_404(cid_)
    try:
        fn(db)
        db.commit()
        flash(ok, "ok")
    except PCT.CountError as exc:
        _fail(exc)
    return redirect(url_for("pharm.count", cid_=cid_))


@bp.post("/pharmacy/counts/<int:cid_>/line")
@clinical_required
def count_line(cid_):
    f = request.form
    return _count_action(cid_, lambda db: PCT.record(db, g.clinic, g.user, cid_, f.get("item_id", type=int), f.get("counted", type=int), f.get("note")), "Saved.")


@bp.post("/pharmacy/counts/<int:cid_>/apply")
@manager_required
def count_apply(cid_):
    return _count_action(cid_, lambda db: PCT.apply(db, g.clinic, g.user, cid_), "Count applied. The stock record now shows what was counted.")


@bp.post("/pharmacy/counts/<int:cid_>/cancel")
@manager_required
def count_cancel(cid_):
    return _count_action(cid_, lambda db: PCT.cancel(db, g.clinic, g.user, cid_), "Count cancelled. Nothing in the stock record changed.")
