"""Emergency department screens (version 0.86): the board of who is waiting and who has been seen, one person's emergency page where an arrival is
registered, and the report of waiting times. Clinical staff only (not front desk). Finishing a visit or admitting a person is done with the
existing visit buttons, which are shown on the board."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .safeurl import local_path
from .services import emergency as E, patients as P, visits as VS
from .services.timeutil import now_local

bp = Blueprint("emergency", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except E.EmergencyError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    """The number typed, or None when it is not a plain whole number."""
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _visit(vid):
    row = VS.get(get_db(), g.clinic["id"], vid)
    if not row:
        abort(404)
    return row


def _providers():
    return get_db().execute("SELECT id, name FROM providers WHERE clinic_id = ? AND active = 1 ORDER BY name", (g.clinic["id"],)).fetchall()


def _back(default):
    return local_path(request.form.get("back")) or default


def _words():
    return {"triage": VS.TRIAGE, "modes": E.ARRIVAL_MODES, "mode_words": E.ARRIVAL_WORDS, "reasons": E.RETRIAGE_REASONS, "decisions": E.DECISIONS,
            "allowed": VS.ALLOWED, "dispositions": VS.DISPOSITIONS, "breach_words": E.BREACH_REASONS,
            "news_levels": _news_levels()}



def _news_levels():
    from .services import nursing
    return nursing.LEVELS


@bp.get("/ed")
@clinical_required
def board():
    return render_template("ed.html", b=E.board(get_db(), g.clinic), providers=_providers(), **_words())


@bp.get("/ed/report")
@clinical_required
def report():
    today = now_local(g.clinic["timezone"]).strftime("%Y-%m-%d")
    start, end = request.args.get("start") or today, request.args.get("end") or today
    data = None
    try:
        data = E.report(get_db(), g.clinic, start, end)
    except E.EmergencyError as exc:
        flash(str(exc), "error")
    return render_template("ed_report.html", r=data, start=start, end=end, triage=VS.TRIAGE, mode_words=E.ARRIVAL_WORDS,
                           targets=data["targets"] if data else E.targets(get_db(), g.clinic["id"]), breach_words=E.BREACH_REASONS)


@bp.get("/ed/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    rows = E.for_patient(db, g.clinic["id"], pid)
    changes = {r["id"]: E.changes(db, g.clinic["id"], r["id"]) for r in rows if r["changes"]}
    return render_template("ed_patient.html", p=p, rows=rows, changes=changes, providers=_providers(), **_words())


@bp.post("/ed/patient/<int:pid>/register")
@clinical_required
def register(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: E.register(get_db(), g.clinic, g.user, pid, f.get("triage_level"), f.get("arrival_mode"), f.get("complaint"), _whole(f.get("provider_id"))),
               "The arrival is registered.", url_for("emergency.patient", pid=pid))


@bp.post("/ed/<int:vid>/retriage")
@clinical_required
def retriage(vid):
    _visit(vid)
    f = request.form
    return _do(lambda: E.retriage(get_db(), g.clinic, g.user, vid, f.get("triage_level"), f.get("reason_code")),
               "The triage level is changed.", _back(url_for("emergency.board")))


@bp.post("/ed/<int:vid>/see")
@clinical_required
def see(vid):
    _visit(vid)
    f = request.form
    return _do(lambda: E.see(get_db(), g.clinic, g.user, vid, _whole(f.get("provider_id")), (f.get("at") or "").strip() or None),
               "It is recorded that a clinician has seen the person.", _back(url_for("emergency.board")))


@bp.post("/ed/<int:vid>/decide")
@clinical_required
def decide(vid):
    _visit(vid)
    f = request.form
    return _do(lambda: E.decide(get_db(), g.clinic, g.user, vid, f.get("decision"), (f.get("at") or "").strip() or None),
               "The decision is recorded.", _back(url_for("emergency.board")))


@bp.post("/ed/<int:vid>/senior")
@clinical_required
def senior(vid):
    _visit(vid)
    f = request.form
    return _do(lambda: E.senior_review(get_db(), g.clinic, g.user, vid, _whole(f.get("provider_id")), (f.get("at") or "").strip() or None),
               "The senior review is recorded.", _back(url_for("emergency.board")))


@bp.post("/ed/<int:vid>/bed")
@clinical_required
def bed(vid):
    _visit(vid)
    f = request.form
    return _do(lambda: E.request_bed(get_db(), g.clinic, g.user, vid, (f.get("at") or "").strip() or None),
               "The bed request is recorded.", _back(url_for("emergency.board")))


@bp.post("/ed/<int:vid>/breach")
@clinical_required
def breach(vid):
    row = _visit(vid)
    return _do(lambda: E.record_breach(get_db(), g.clinic, g.user, vid, request.form.get("reason_code")),
               "The reason is recorded.", _back(url_for("emergency.patient", pid=row["patient_id"])))


@bp.get("/ed/targets")
@manager_required
def targets():
    return render_template("ed_targets.html", t=E.targets(get_db(), g.clinic["id"]), manchester=E.TARGET_MINUTES, triage=VS.TRIAGE)


@bp.post("/ed/targets")
@manager_required
def save_targets():
    f = request.form
    return _do(lambda: E.set_targets(get_db(), g.clinic, g.user, {level: f.get(f"t{level}") for level in E.TARGET_MINUTES}),
               "The targets are saved.", url_for("emergency.targets"))


@bp.post("/ed/targets/reset")
@manager_required
def reset_targets():
    return _do(lambda: E.reset_targets(get_db(), g.clinic, g.user), "The targets are back to the Manchester ones.", url_for("emergency.targets"))
