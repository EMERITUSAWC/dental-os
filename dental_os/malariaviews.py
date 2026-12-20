"""Malaria test-and-treat screens (version 0.129): the cases of the last week, one person's malaria page (record a case, strike one out) and the
report for any dates. Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import malaria as MAL, maternity as M, patients as P

bp = Blueprint("malaria", __name__)


def _words():
    return {"tests": MAL.TESTS, "results": MAL.RESULTS, "severity": MAL.SEVERITY, "treatments": MAL.TREATMENTS, "marks": MAL.MARKS,
            "strike_reasons": M.STRIKE_REASONS}


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except MAL.MalariaError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/malaria")
@clinical_required
def board():
    return render_template("malaria_board.html", d=MAL.recent(get_db(), g.clinic), **_words())


@bp.get("/malaria/report")
@clinical_required
def report():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = MAL.report(get_db(), g.clinic, start, end)
    except MAL.MalariaError as exc:
        flash(str(exc), "error")
    return render_template("malaria_report.html", r=data, start=start, end=end, **_words())


@bp.get("/malaria/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("malaria_patient.html", p=p, rows=MAL.for_patient(get_db(), g.clinic, pid), **_words())


@bp.post("/malaria/patient/<int:pid>/case")
@clinical_required
def case(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: MAL.record(get_db(), g.clinic, g.user, pid, f.get("test") or "", f.get("result") or "", f.get("treatment") or "",
                                  severity=f.get("severity") or "", referred=f.get("referred") == "1", pregnant=f.get("pregnant") == "1",
                                  seen_on=(f.get("seen_on") or "").strip() or None, note=f.get("note")),
               "The malaria case is recorded.", url_for("malaria.patient", pid=pid))


@bp.post("/malaria/case/<int:case_id>/strike")
@clinical_required
def strike(case_id):
    row = get_db().execute("SELECT patient_id FROM malaria_cases WHERE id = ? AND clinic_id = ?", (case_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: MAL.strike(get_db(), g.clinic, g.user, case_id, request.form.get("reason"), put_back=request.form.get("used") != "1"),
               "The case is struck out.",
               url_for("malaria.patient", pid=row["patient_id"]))


# ----------------------------------------------------------------------------------------------------------------------------- supplies from stock (0.139)
@bp.get("/malaria/stock")
@clinical_required
def stock_page():
    items = get_db().execute("SELECT id, name, unit FROM stock_items WHERE clinic_id = ? AND active = 1 ORDER BY lower(name), id", (g.clinic["id"],)).fetchall()
    return render_template("malaria_stock.html", links=MAL.stock_links(get_db(), g.clinic["id"]), items=items, kinds=MAL.STOCK_KINDS)


@bp.post("/malaria/stock")
@clinical_required
def stock_link():
    f = request.form
    item = (f.get("item_id") or "").strip()
    qty = (f.get("quantity") or "").strip()
    item_id = None if not item else (int(item) if item.isascii() and item.isdigit() and len(item) < 10 else -1)
    quantity = int(qty) if qty.isascii() and qty.isdigit() and len(qty) < 4 else -1
    return _do(lambda: MAL.link_stock(get_db(), g.clinic, g.user, f.get("kind") or "", item_id, quantity if item_id is not None else 1),
               "The stock link is saved.", url_for("malaria.stock_page"))
