"""Death register screens (version 0.135): one person's death page (record a death as the WHO medical certificate of cause of death lays it out,
strike a wrong record out), a printable certificate, and the deaths report for any dates. Clinical staff only (not front desk); recording and striking
need a dentist or a manager, which the service checks."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import deaths as D, maternity as M, patients as P

bp = Blueprint("deaths", __name__)


def _words():
    return {"places": D.PLACES, "manners": D.MANNERS, "external": D.EXTERNAL, "external_places": D.EXTERNAL_PLACES, "yes_no": D.YES_NO,
            "timings": D.TIMINGS, "death_marks": D.MARKS, "strike_reasons": M.STRIKE_REASONS}


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _whole(text):
    text = (text or "").strip()
    if not text:
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except D.DeathError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/deaths")
@clinical_required
def report():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = D.report(get_db(), g.clinic, start, end)
    except D.DeathError as exc:
        flash(str(exc), "error")
    return render_template("deaths_report.html", r=data, start=start, end=end, **_words())


@bp.get("/deaths/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("deaths_patient.html", p=p, d=D.for_patient(get_db(), g.clinic, pid), **_words())


@bp.post("/deaths/patient/<int:pid>")
@clinical_required
def record(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: D.record(get_db(), g.clinic, g.user, pid, f.get("died_at") or "", f.get("place") or "",
                                [f.get("cause_" + k) or "" for k in D.LINES], f.get("manner") or "", f.get("surgery") or "", f.get("autopsy") or "",
                                intervals=[f.get("interval_" + k) or "" for k in D.LINES], other_conditions=f.get("other_conditions") or "",
                                external={"on": (f.get("external_on") or "").strip() or None, "how": f.get("external_how") or "",
                                          "place": f.get("external_place") or ""},
                                surgery_on=(f.get("surgery_on") or "").strip() or None, surgery_reason=f.get("surgery_reason") or "",
                                autopsy_used=f.get("autopsy_used") or "", was_pregnant=f.get("was_pregnant") or "",
                                pregnancy_timing=f.get("pregnancy_timing") or "", pregnancy_contributed=f.get("pregnancy_contributed") or "",
                                infant={"multiple": f.get("multiple_birth") or "", "weight_g": _whole(f.get("birth_weight_g")),
                                        "weeks": _whole(f.get("birth_weeks")), "mother_age": _whole(f.get("mother_age"))}),
               "The death is recorded.", url_for("deaths.patient", pid=pid))


@bp.post("/deaths/<int:death_id>/strike")
@clinical_required
def strike(death_id):
    row = get_db().execute("SELECT patient_id FROM deaths WHERE id = ? AND clinic_id = ?", (death_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: D.strike(get_db(), g.clinic, g.user, death_id, request.form.get("reason")), "The death record is struck out.",
               url_for("deaths.patient", pid=row["patient_id"]))


@bp.get("/deaths/<int:death_id>/certificate")
@clinical_required
def certificate(death_id):
    db = get_db()
    row = db.execute("SELECT * FROM deaths WHERE id = ? AND clinic_id = ?", (death_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    certifier = db.execute("SELECT * FROM users WHERE id = ?", (row["certified_by"],)).fetchone()
    return render_template("deaths_certificate.html", p=_patient(row["patient_id"]), r=D._show(row), certifier=certifier, **_words())
