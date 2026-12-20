"""Ward safety board page (version 0.175). Clinical staff only."""
from flask import Blueprint, abort, g, render_template, request

from .auth import clinical_required
from .db import get_db
from .services import safetyboard as SB

bp = Blueprint("safety", __name__)

LINKS = {"news": None, "sepsis": "sepsis.board", "vte": "vte.worklist", "pressure": "pressure.board", "falls": "falls.board",
         "nutrition": "nutrition.board", "delirium": "delirium.board"}


@bp.get("/safety")
@clinical_required
def board():
    text = (request.args.get("ward") or "").strip()
    ward = int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None
    data = SB.board(get_db(), g.clinic, ward)
    if text and not data:
        abort(404)
    wards = get_db().execute("SELECT id, name FROM wards WHERE clinic_id = ? AND active = 1 ORDER BY name, id", (g.clinic["id"],)).fetchall()
    return render_template("safety.html", data=data, wards=wards, ward=ward, checks=SB.CHECKS, links=LINKS)
