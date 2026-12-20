"""Emergency department flow page (version 0.172): people waiting for admission, with the report. Clinical staff only."""
from flask import Blueprint, flash, g, render_template, request

from .auth import clinical_required
from .db import get_db
from .services import edflow as EF
from .services.timeutil import now_local

bp = Blueprint("edflow", __name__)


@bp.get("/ed/admissions")
@clinical_required
def admissions():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = EF.report(db, g.clinic, start, end)
    except EF.FlowError as exc:
        flash(str(exc), "error")
    return render_template("ed_admissions.html", rows=EF.waiting(db, g.clinic), r=data, start=start, end=end)
