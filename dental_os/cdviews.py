"""Controlled drugs register screens (0.229): the register's items, each item's lines with witnesses, and stock checks. Clinical staff only."""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import cdregister as CD, stock as ST

bp = Blueprint("cd", __name__)


def _whole(text):
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except CD.CDError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/cd")
@clinical_required
def register():
    db = get_db()
    return render_template("cd_register.html", items=CD.items(db, g.clinic), should=CD.should_be_on(db, g.clinic["id"]),
                           others=CD.other_items(db, g.clinic["id"]), every=CD.interval(db, g.clinic["id"]),
                           waiting=CD.unwitnessed(db, g.clinic["id"]))


@bp.get("/cd/item/<int:item_id>")
@clinical_required
def item(item_id):
    db = get_db()
    try:
        rows = CD.lines(db, g.clinic["id"], item_id)
    except CD.CDError as exc:
        flash(str(exc), "error")
        return redirect(url_for("cd.register"))
    name = db.execute("SELECT name, unit FROM stock_items WHERE id = ?", (item_id,)).fetchone()
    return render_template("cd_item.html", item_id=item_id, name=name, rows=list(reversed(rows)), checks=CD.checks(db, g.clinic["id"], item_id), kinds=ST.KINDS, sources=CD.SOURCES)


@bp.post("/cd/items")
@clinical_required
def add():
    return _do(lambda: CD.add_item(get_db(), g.clinic, g.user, _whole(request.form.get("item_id"))), "The item is on the register.",
               url_for("cd.register"))


@bp.post("/cd/line/<int:move_id>/witness")
@clinical_required
def witness(move_id):
    back = url_for("cd.item", item_id=_whole(request.form.get("item_id"))) if _whole(request.form.get("item_id")) > 0 else url_for("cd.register")
    return _do(lambda: CD.witness(get_db(), g.clinic, g.user, move_id), "The line is witnessed.", back)


@bp.post("/cd/item/<int:item_id>/check")
@clinical_required
def check(item_id):
    return _do(lambda: CD.check(get_db(), g.clinic, g.user, item_id, _whole(request.form.get("counted"))),
               "The count is saved. A second person confirms it.", url_for("cd.item", item_id=item_id))


@bp.post("/cd/check/<int:check_id>/confirm")
@clinical_required
def confirm(check_id):
    back = url_for("cd.item", item_id=_whole(request.form.get("item_id"))) if _whole(request.form.get("item_id")) > 0 else url_for("cd.register")
    return _do(lambda: CD.confirm(get_db(), g.clinic, g.user, check_id), "The check is confirmed.", back)


@bp.post("/cd/setting")
@clinical_required
def setting():
    return _do(lambda: CD.set_interval(get_db(), g.clinic, g.user, request.form.get("days", "")), "The check interval is saved.",
               url_for("cd.register"))
