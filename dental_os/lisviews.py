"""Laboratory screens (version 0.76): catalogue, orders, specimens, results, release, corrections."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import barcode as BC, lis as L, instrument as IM, lisqc as Q, lisreagent as RG, permissions, portalres
from .views import _patient_or_404

bp = Blueprint("lis", __name__)


def _fail(exc):
    get_db().rollback()
    flash(str(exc), "error")


def _signer():
    if not permissions.can_sign(g.user):
        abort(403)


def _order_or_404(oid):
    o = L.get_order(get_db(), g.clinic["id"], oid)
    if not o:
        abort(404)
    return o


def _back(oid):
    return redirect(url_for("lis.order", oid=oid))


@bp.get("/lis")
@clinical_required
def home():
    db, cid = get_db(), g.clinic["id"]
    status = request.args.get("status")
    status = status if status in L.STATUS else None
    return render_template("lis_home.html", att=L.attention(db, cid), rows=L.orders(db, cid, status), status=status, labels=L.STATUS, flags=L.FLAGS)


@bp.route("/lis/catalogue", methods=["GET", "POST"])
@manager_required
def catalogue():
    db = get_db()
    if request.method == "POST":
        f = request.form
        try:
            L.save_test(db, g.clinic, g.user["id"], f.get("code"), f.get("name"), f.get("unit"), f.get("ref_low"), f.get("ref_high"),
                        f.get("crit_low"), f.get("crit_high"), tid=f.get("tid", type=int), active=f.get("active", "1") == "1")
            db.commit()
            flash("Saved.", "ok")
        except L.LisError as exc:
            _fail(exc)
        return redirect(url_for("lis.catalogue"))
    return render_template("lis_catalogue.html", rows=L.tests(db, g.clinic["id"]))


@bp.route("/lis/reagents", methods=["GET", "POST"])
@manager_required
def reagents():
    db = get_db()
    if request.method == "POST":
        f = request.form
        try:
            RG.add_reagent(db, g.clinic, g.user["id"], f.get("test_id", type=int), f.get("name"), f.get("lot"), f.get("expires_on"))
            db.commit()
            flash("Reagent lot added.", "ok")
        except RG.ReagentError as exc:
            _fail(exc)
        return redirect(url_for("lis.reagents"))
    return render_template("lis_reagents.html", rows=RG.reagents(db, g.clinic), cals=RG.calibrations(db, g.clinic["id"]), tests=L.tests(db, g.clinic["id"], active_only=True),
                           states=RG.STATE, outcomes=RG.OUTCOMES)


@bp.post("/lis/reagents/<int:rid>/retire")
@manager_required
def reagent_retire(rid):
    db = get_db()
    if not db.execute("SELECT 1 FROM lis_reagents WHERE id = ? AND clinic_id = ?", (rid, g.clinic["id"])).fetchone():
        abort(404)
    try:
        RG.retire(db, g.clinic, g.user["id"], rid, request.form.get("reason"))
        db.commit()
        flash("Reagent lot retired.", "ok")
    except RG.ReagentError as exc:
        _fail(exc)
    return redirect(url_for("lis.reagents"))


@bp.post("/lis/calibrations")
@manager_required
def calibration_add():
    db = get_db()
    f = request.form
    try:
        RG.record_calibration(db, g.clinic, g.user["id"], f.get("test_id", type=int), f.get("outcome"), f.get("next_due"), f.get("note"))
        db.commit()
        flash("Calibration recorded.", "ok")
    except RG.ReagentError as exc:
        _fail(exc)
    return redirect(url_for("lis.reagents"))


@bp.route("/lis/orders/new", methods=["GET", "POST"])
@clinical_required
def order_new():
    db = get_db()
    pid = request.values.get("pid", type=int)
    patient = _patient_or_404(pid) if pid else None
    if not patient:
        flash("Open a patient first, then choose New lab order on their Lab results tab.", "error")
        return redirect(url_for("views.patients"))
    if request.method == "POST":
        ids = [int(x) for x in request.form.getlist("test_id") if x.isdigit()]
        try:
            oid = L.place_order(db, g.clinic, g.user["id"], pid, ids, request.form.get("note"))
            db.commit()
            flash("Order placed.", "ok")
            return _back(oid)
        except L.LisError as exc:
            _fail(exc)
    return render_template("lis_order_new.html", p=patient, tests=L.tests(db, g.clinic["id"], active_only=True))


@bp.get("/lis/orders/<int:oid>")
@clinical_required
def order(oid):
    db, cid = get_db(), g.clinic["id"]
    o = _order_or_404(oid)
    patient = db.execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (o["patient_id"], cid)).fetchone()
    return render_template("lis_order.html", o=o, p=patient, items=L.items(db, cid, oid), eff=L.effective(db, cid, oid),
                           labels=L.STATUS, flags=L.FLAGS, can_sign=permissions.can_sign(g.user),
                           shared=portalres.active_share(db, cid, oid), lots=RG.lots_for_order(db, cid, oid))


@bp.post("/lis/orders/<int:oid>/collect")
@clinical_required
def collect(oid):
    _order_or_404(oid)
    db = get_db()
    try:
        L.collect(db, g.clinic, g.user["id"], oid, request.form.get("specimen"), scanned=request.form.get("scanned"))
        db.commit()
        flash("Specimen recorded.", "ok")
    except L.LisError as exc:
        _fail(exc)
    return _back(oid)


@bp.post("/lis/items/<int:item_id>/result")
@clinical_required
def result(item_id):
    db = get_db()
    row = db.execute("SELECT order_id FROM lis_order_items WHERE id = ? AND clinic_id = ?", (item_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    try:
        L.record_result(db, g.clinic, g.user["id"], item_id, request.form.get("value"))
        db.commit()
        flash("Result saved.", "ok")
    except L.LisError as exc:
        _fail(exc)
    return _back(row["order_id"])


@bp.post("/lis/orders/<int:oid>/release")
@clinical_required
def release(oid):
    _signer()
    _order_or_404(oid)
    db = get_db()
    try:
        L.release(db, g.clinic, g.user["id"], oid)
        db.commit()
        flash("Released.", "ok")
    except L.LisError as exc:
        _fail(exc)
    return _back(oid)


@bp.post("/lis/orders/<int:oid>/share")
@clinical_required
def share(oid):
    _signer()
    _order_or_404(oid)
    db = get_db()
    try:
        portalres.share(db, g.clinic, g.user["id"], oid)
        db.commit()
        flash("Shared with the patient.", "ok")
    except portalres.PortalError as exc:
        _fail(exc)
    return _back(oid)


@bp.post("/lis/orders/<int:oid>/withdraw")
@clinical_required
def withdraw(oid):
    _signer()
    _order_or_404(oid)
    db = get_db()
    try:
        portalres.withdraw(db, g.clinic, g.user["id"], oid, request.form.get("reason"))
        db.commit()
        flash("Withdrawn from the patient.", "ok")
    except portalres.PortalError as exc:
        _fail(exc)
    return _back(oid)


@bp.route("/lis/import", methods=["GET", "POST"])
@clinical_required
def import_results():
    _signer()
    db = get_db()
    pv, text, name = None, "", ""
    if request.method == "POST":
        upload = request.files.get("file")
        if upload and upload.filename:
            raw = upload.read(IM.MAX_BYTES + 1)
            text, name = raw.decode("utf-8-sig", "replace"), upload.filename
        else:
            text, name = request.form.get("text", ""), request.form.get("filename", "")
        try:
            if request.form.get("action") == "apply":
                IM.apply(db, g.clinic, g.user["id"], name, text)
                db.commit()
                flash("Results imported. The list below shows what was applied.", "ok")
                return redirect(url_for("lis.import_results"))
            pv = IM.preview(db, g.clinic, text)
        except (IM.ImportError_, L.LisError) as exc:
            _fail(exc)
    return render_template("lis_import.html", pv=pv, text=text, name=name, recent=IM.recent(db, g.clinic["id"]), states=IM.STATES)


@bp.post("/lis/orders/<int:oid>/cancel")
@clinical_required
def cancel(oid):
    _signer()
    _order_or_404(oid)
    db = get_db()
    try:
        L.cancel(db, g.clinic, g.user["id"], oid, request.form.get("reason"))
        db.commit()
        flash("Order cancelled.", "ok")
    except L.LisError as exc:
        _fail(exc)
    return _back(oid)


@bp.post("/lis/items/<int:item_id>/correct")
@clinical_required
def correct(item_id):
    _signer()
    db = get_db()
    row = db.execute("SELECT order_id FROM lis_order_items WHERE id = ? AND clinic_id = ?", (item_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    try:
        L.correct_result(db, g.clinic, g.user["id"], item_id, request.form.get("value"), request.form.get("reason"))
        db.commit()
        flash("Correction recorded. The original is kept.", "ok")
    except L.LisError as exc:
        _fail(exc)
    return _back(row["order_id"])


@bp.get("/patients/<int:pid>/lab-results")
@clinical_required
def patient(pid):
    p = _patient_or_404(pid)
    return render_template("lis_patient.html", p=p, rows=L.orders(get_db(), g.clinic["id"], patient_id=pid), labels=L.STATUS)


@bp.get("/lis/scan")
@clinical_required
def scan():
    o = L.find_by_barcode(get_db(), g.clinic["id"], request.args.get("code"))
    if not o:
        flash("No order has that barcode.", "error")
        return redirect(url_for("lis.home"))
    return redirect(url_for("lis.order", oid=o["id"]))


@bp.get("/lis/orders/<int:oid>/label")
@clinical_required
def label(oid):
    o = _order_or_404(oid)
    db = get_db()
    p = db.execute("SELECT first_name, last_name FROM patients WHERE id = ? AND clinic_id = ?", (o["patient_id"], g.clinic["id"])).fetchone()
    return render_template("lis_label.html", o=o, p=p, bar=BC.bars(o["order_no"]), items=L.items(db, g.clinic["id"], oid))


@bp.get("/lis/qc")
@clinical_required
def qc():
    db, cid = get_db(), g.clinic["id"]
    return render_template("lis_qc.html", rows=Q.targets(db, cid), tests=L.tests(db, cid, active_only=True), levels=Q.LEVELS, status=Q.STATUS,
                           is_manager=g.user["role"] == "manager")


@bp.post("/lis/qc/targets")
@manager_required
def qc_target():
    db, f = get_db(), request.form
    try:
        Q.save_target(db, g.clinic, g.user["id"], f.get("test_id", type=int), f.get("level"), f.get("lot"), f.get("mean"), f.get("sd"))
        db.commit()
        flash("Control target saved.", "ok")
    except Q.QcError as exc:
        _fail(exc)
    return redirect(url_for("lis.qc"))


@bp.post("/lis/qc/run")
@clinical_required
def qc_run():
    db, f = get_db(), request.form
    t = Q.get_target(db, g.clinic["id"], f.get("target_id", type=int))
    if not t:
        abort(404)
    try:
        Q.record_run(db, g.clinic, g.user["id"], t["id"], f.get("value"), f.get("note"))
        db.commit()
        flash("Control run recorded.", "ok")
    except Q.QcError as exc:
        _fail(exc)
    return redirect(url_for("lis.qc_chart", tid=t["id"]))


@bp.get("/lis/qc/targets/<int:tid>")
@clinical_required
def qc_chart(tid):
    db, cid = get_db(), g.clinic["id"]
    t = Q.get_target(db, cid, tid)
    if not t:
        abort(404)
    test = L.get_test(db, cid, t["test_id"])
    return render_template("lis_qc_chart.html", t=t, test=test, points=Q.chart(db, cid, tid), runs=Q.runs(db, cid, tid), levels=Q.LEVELS, status=Q.STATUS)
