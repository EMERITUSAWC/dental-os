"""Infection alerts and isolation pages (version 0.193): the isolation board with the report, the clinic's list of alert conditions, the
isolation rooms, and one person's alerts. Clinical staff only; a manager changes the lists, a dentist or a manager clears an alert."""
from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import infection as I, ipcsummary as IPC, outbreak as OB, patients as P
from .services.timeutil import now_local

bp = Blueprint("infection", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except I.InfectionError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _int(text):
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _words():
    return {"precautions": I.PRECAUTIONS, "room_words": I.ROOMS, "sources": I.SOURCES, "clear_reasons": I.CLEAR_REASONS,
            "strike_reasons": I.STRIKE_REASONS}


@bp.get("/infection")
@clinical_required
def board():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        rep = I.report(db, g.clinic, start, end)
    except I.InfectionError as exc:
        flash(str(exc), "error")
        rep = None
    return render_template("infection_board.html", rows=I.board(db, g.clinic), rep=rep, start=start, end=end,
                           outbreaks=len(OB.watch(db, g.clinic)["clusters"]), **_words())


@bp.route("/infection/conditions", methods=["GET", "POST"])
@clinical_required
def conditions():
    if request.method == "POST":
        f = request.form
        return _do(lambda: I.add_condition(get_db(), g.clinic, g.user, f.get("name"), f.get("precaution")), "The condition is added.",
                   url_for("infection.conditions"))
    return render_template("infection_conditions.html", rows=I.conditions(get_db(), g.clinic["id"]), **_words())


@bp.post("/infection/conditions/<int:cid>/active")
@clinical_required
def condition_active(cid):
    return _do(lambda: I.set_condition_active(get_db(), g.clinic, g.user, cid, request.form.get("active") == "1"), "The list is changed.",
               url_for("infection.conditions"))


@bp.get("/infection/rooms")
@clinical_required
def rooms():
    return render_template("infection_rooms.html", rows=I.rooms(get_db(), g.clinic["id"]), **_words())


@bp.post("/infection/rooms/<int:bid>")
@clinical_required
def set_room(bid):
    return _do(lambda: I.set_room(get_db(), g.clinic, g.user, bid, request.form.get("kind", "")), "The room is saved.", url_for("infection.rooms"))


@bp.route("/infection/patient/<int:pid>", methods=["GET", "POST"])
@clinical_required
def patient(pid):
    db = get_db()
    p = P.get(db, g.clinic["id"], pid)
    if not p:
        abort(404)
    if request.method == "POST":
        f = request.form
        return _do(lambda: I.raise_alert(db, g.clinic, g.user, pid, _int(f.get("condition_id")), f.get("identified_on", ""), f.get("source")),
                   "The alert is raised.", url_for("infection.patient", pid=pid))
    return render_template("infection_patient.html", p=p, rows=I.for_patient(db, g.clinic["id"], pid),
                           conds=I.conditions(db, g.clinic["id"], active_only=True), today=now_local(g.clinic["timezone"]).date().isoformat(), **_words())


def _alert(aid):
    row = I.get(get_db(), g.clinic["id"], aid)
    if not row:
        abort(404)
    return row


@bp.post("/infection/alert/<int:aid>/clear")
@clinical_required
def clear(aid):
    row = _alert(aid)
    return _do(lambda: I.clear(get_db(), g.clinic, g.user, aid, request.form.get("reason")), "The alert is cleared.",
               url_for("infection.patient", pid=row["patient_id"]))


@bp.post("/infection/alert/<int:aid>/strike")
@clinical_required
def strike(aid):
    row = _alert(aid)
    return _do(lambda: I.strike(get_db(), g.clinic, g.user, aid, request.form.get("reason")), "The alert is struck out.",
               url_for("infection.patient", pid=row["patient_id"]))


# 0.199: infection prevention summary by month
def _summary_range():
    today = now_local(g.clinic["timezone"]).date()
    y, m = (today.year, today.month - 11) if today.month > 11 else (today.year - 1, today.month + 1)
    first = (request.args.get("first") or "%04d-%02d" % (y, m)).strip()
    last = (request.args.get("last") or "%04d-%02d" % (today.year, today.month)).strip()
    return first, last


@bp.get("/infection/summary")
@clinical_required
def summary():
    first, last = _summary_range()
    try:
        result = IPC.summary(get_db(), g.clinic, first, last)
    except IPC.SummaryError as exc:
        flash(str(exc), "error")
        result = None
    return render_template("infection_summary.html", result=result, first=first, last=last)


@bp.get("/infection/summary.csv")
@clinical_required
def summary_csv():
    first, last = _summary_range()
    try:
        result = IPC.summary(get_db(), g.clinic, first, last)
    except IPC.SummaryError as exc:
        flash(str(exc), "error")
        return redirect(url_for("infection.summary"))
    return Response(IPC.as_csv(result), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="infection-summary-{result["first"]}-to-{result["last"]}.csv"'})


# 0.201: outbreak watch
@bp.get("/infection/outbreaks")
@clinical_required
def outbreaks():
    return render_template("infection_outbreaks.html", w=OB.watch(get_db(), g.clinic), sources=I.SOURCES)


@bp.post("/infection/outbreaks/rule")
@clinical_required
def outbreak_rule():
    db = get_db()
    f = request.form
    try:
        OB.set_rule(db, g.clinic, g.user, f.get("cases", ""), f.get("days", ""))
        db.commit()
        flash("The outbreak rule is saved.", "ok")
    except OB.OutbreakError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("infection.outbreaks"))
