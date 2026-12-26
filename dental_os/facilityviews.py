"""0.245: the page where a manager says whether the clinic is a dental clinic or a hospital."""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .auth import manager_required
from .db import get_db
from .services import facility as F

bp = Blueprint("facility", __name__)


@bp.route("/settings/kind", methods=["GET", "POST"])
@manager_required
def home():
    db = get_db()
    if request.method == "POST":
        try:
            F.save(db, g.clinic, g.user, request.form.get("kind"), request.form.get("hospital_pages") == "1")
            db.commit()
            flash("Saved.", "ok")
        except F.FacilityError as exc:
            db.rollback()
            flash(str(exc), "error")
        return redirect(url_for("facility.home"))
    return render_template("facility.html", s=F.settings(db, g.clinic["id"]), kinds=F.KINDS)
