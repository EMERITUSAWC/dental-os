"""Theatre screens (version 0.87): the day list of operating theatres and their cases, one person's theatre page where a case is booked, the report,
and the set-up of theatres (managers). Clinical staff only (not front desk). Each case moves through its seven steps with one button at a time."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .safeurl import local_path
from .services import patients as P, permissions, surgerylist as SL, prefcards as PC, theatre as T, theatreitems as TI, theatresessions as TS, theatreteam as TT, recovery as RC, whochecklist as WC, surgeryurgency as SU, makeroom as MR, ssi as SSI
from .services.timeutil import now_local

bp = Blueprint("theatre", __name__)

SLUGS = {"bring-in": "bring_in", "sign-in": "sign_in", "time-out": "time_out", "start": "start", "end": "end", "sign-out": "sign_out", "out": "patient_out"}
STEP_DONE = {"bring_in": "The person is in the theatre.", "sign_in": "The sign in check is recorded.", "time_out": "The time out check is recorded.",
             "start": "The operation is started.", "end": "The operation is ended.", "sign_out": "The sign out check is recorded.",
             "patient_out": "The person has left the theatre."}


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except T.TheatreError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text, blank=None):
    """The number typed, -1 when it is not a plain whole number (so the service refuses it), or `blank` when nothing was typed."""
    text = (text or "").strip()
    if not text:
        return blank
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _case(cid):
    row = T.get(get_db(), g.clinic["id"], cid)
    if not row:
        abort(404)
    return row


def _theatre(tid):
    row = T.get_theatre(get_db(), g.clinic["id"], tid)
    if not row:
        abort(404)
    return row


def _providers():
    return get_db().execute("SELECT id, name FROM providers WHERE clinic_id = ? AND active = 1 ORDER BY name", (g.clinic["id"],)).fetchall()


def _back(default):
    return local_path(request.form.get("back")) or default


def _words():
    return {"priorities": T.PRIORITIES, "cancel_reasons": T.CANCEL_REASONS, "status_words": T.STATUS_WORDS, "step_words": T.STEP_WORDS, "next_step": T.next_step,
            "checklist_required": T.checklist_required(get_db(), g.clinic["id"])}


@bp.get("/theatre")
@clinical_required
def day():
    db = get_db()
    try:
        d = T.day(db, g.clinic, request.args.get("date") or None)
    except T.TheatreError as exc:
        flash(str(exc), "error")
        d = T.day(db, g.clinic, None)
    sessions = {}
    for s in TS.for_day(db, g.clinic["id"], d["date"]):          # 0.184
        sessions.setdefault(s["theatre_id"], []).append(s)
    moved = MR.moved_ids(db, g.clinic["id"], [c["id"] for t in d["theatres"] for c in t["cases"]])          # 0.188
    return render_template("theatre_day.html", d=d, theatres=[t for t in T.theatres(db, g.clinic["id"]) if t["active"]], sessions=sessions, moved=moved, **_words())


@bp.get("/theatre/report")
@clinical_required
def report():
    today = now_local(g.clinic["timezone"]).strftime("%Y-%m-%d")
    start, end = request.args.get("start") or today, request.args.get("end") or today
    data = counted = checked = used = team = recov = urgency = moves = None
    try:
        data = T.report(get_db(), g.clinic, start, end)
        from .services import surgicalcounts as SC
        counted = SC.report(get_db(), g.clinic["id"], start, end)                  # 0.180
        checked = WC.report(get_db(), g.clinic["id"], start, end)                  # 0.182
        used = TS.report(get_db(), g.clinic, start, end)                          # 0.184
        team = TT.report(get_db(), g.clinic, start, end)                          # 0.185
        recov = RC.report(get_db(), g.clinic, start, end)                         # 0.186
        urgency = SU.report(get_db(), g.clinic, start, end)                       # 0.187
        moves = MR.report(get_db(), g.clinic, start, end)                         # 0.188
    except T.TheatreError as exc:
        flash(str(exc), "error")
    return render_template("theatre_report.html", r=data, start=start, end=end, priorities=T.PRIORITIES, cancel_reasons=T.CANCEL_REASONS, counted=counted,
                           checked=checked, phases=WC.PHASES, used=used, session_reasons=TS.CANCEL_REASONS, team=team, roles=TT.ROLES, recov=recov, destinations=RC.DESTINATIONS,
                           urgency=urgency, categories=SU.CATEGORIES, moves=moves, late=T.late_minutes(get_db(), g.clinic["id"]))


@bp.get("/theatre/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    return render_template("theatre_patient.html", p=p, rows=T.for_patient(db, g.clinic["id"], pid), providers=_providers(),
                           theatres=[t for t in T.theatres(db, g.clinic["id"]) if t["active"]], waiting=SL.for_patient(db, g.clinic, pid),
                           implants=TI.implants_for_patient(db, g.clinic["id"], pid),
                           **_words(), **_wwords())


@bp.post("/theatre/patient/<int:pid>/book")
@clinical_required
def book(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: T.book(get_db(), g.clinic, g.user, pid, _whole(f.get("theatre_id"), -1), f.get("procedure"), f.get("priority"), _whole(f.get("surgeon_id"), -1),
                              f.get("start"), _whole(f.get("minutes"), -1), anaesthetist_id=_whole(f.get("anaesthetist_id"))),
               "The case is booked.", url_for("theatre.patient", pid=pid))


@bp.post("/theatre/case/<int:cid>/move")
@clinical_required
def move(cid):
    _case(cid)
    f = request.form
    return _do(lambda: T.reschedule(get_db(), g.clinic, g.user, cid, _whole(f.get("theatre_id"), -1), f.get("start"), _whole(f.get("minutes"), -1)),
               "The case is moved.", _back(url_for("theatre.day")))


@bp.post("/theatre/case/<int:cid>/cancel")
@clinical_required
def cancel(cid):
    _case(cid)
    return _do(lambda: T.cancel(get_db(), g.clinic, g.user, cid, request.form.get("reason")), "The case is cancelled.", _back(url_for("theatre.day")))


@bp.post("/theatre/case/<int:cid>/<slug>")
@clinical_required
def step(cid, slug):
    if slug not in SLUGS:
        abort(404)
    _case(cid)
    name = SLUGS[slug]
    return _do(lambda: getattr(T, name)(get_db(), g.clinic, g.user, cid, at=(request.form.get("at") or "").strip() or None), STEP_DONE[name],
               _back(url_for("theatre.day")))


# ----------------------------------------------------------------------------------------------------------------------------- set-up
@bp.get("/theatre/setup")
@manager_required
def setup():
    return render_template("theatre_setup.html", rows=T.theatres(get_db(), g.clinic["id"]), late=T.late_minutes(get_db(), g.clinic["id"]),
                           checklist_required=T.checklist_required(get_db(), g.clinic["id"]))


# 0.218: the clinic's own late-start limit
@bp.post("/theatre/setup/late")
@manager_required
def late_limit():
    return _do(lambda: T.set_late_minutes(get_db(), g.clinic, g.user, request.form.get("minutes")), "The late-start limit is saved.", url_for("theatre.setup"))


# 0.225: the WHO checklist questions at every step that has them
@bp.post("/theatre/setup/checklist")
@manager_required
def checklist_rule():
    on = request.form.get("required") == "on"
    return _do(lambda: T.set_checklist_required(get_db(), g.clinic, g.user, on),
               "The checklist questions are now needed at sign in, time out and sign out." if on else "The checklist questions are now optional.",
               url_for("theatre.setup"))


@bp.post("/theatre/setup/add")
@manager_required
def add():
    return _do(lambda: T.add_theatre(get_db(), g.clinic, g.user, request.form.get("name")), "The theatre is added.", url_for("theatre.setup"))


@bp.post("/theatre/setup/<int:tid>/rename")
@manager_required
def rename(tid):
    _theatre(tid)
    return _do(lambda: T.rename_theatre(get_db(), g.clinic, g.user, tid, request.form.get("name")), "The theatre is renamed.", url_for("theatre.setup"))


@bp.post("/theatre/setup/<int:tid>/active")
@manager_required
def active(tid):
    _theatre(tid)
    on = request.form.get("active") == "1"
    return _do(lambda: T.set_active(get_db(), g.clinic, g.user, tid, on), "The theatre is back in use." if on else "The theatre is out of use.", url_for("theatre.setup"))


# ----------------------------------------------------------------------------------------------------------------------------- anaesthetic record (0.162)
def _awords():
    from .services import anaesthesia as AN
    return {"plans": AN.PLANS, "asa_words": AN.ASA, "missing_words": AN.MISSING}


@bp.get("/theatre/case/<int:cid>/anaesthesia")
@clinical_required
def anaesthesia(cid):
    from .services import anaesthesia as AN
    case = _case(cid)
    p = _patient(case["patient_id"])
    db = get_db()
    staff = [u for u in db.execute("SELECT id, display_name, role FROM users WHERE clinic_id = ? AND active = 1 ORDER BY display_name", (g.clinic["id"],))
             if permissions.can_clinical(u) and u["id"] != g.user["id"]]
    now = now_local(g.clinic["timezone"]).replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M")
    from .services import theatreitems as TI
    stock_drugs = [r for r in TI.price_list(db, g.clinic["id"], active_only=True) if r["kind"] == "consumable"]      # 0.227
    return render_template("anaesthesia.html", c=case, p=p, a=AN.for_case(db, g.clinic, cid), staff=staff, now=now, stock_drugs=stock_drugs,
                           **_awords(), **_words())


def _an(cid, name, done, build):
    from .services import anaesthesia as AN
    _case(cid)
    f = request.form
    at = (f.get("at") or "").strip() or None
    return _do(lambda: build(AN, f, at), done, url_for("theatre.anaesthesia", cid=cid))


@bp.post("/theatre/case/<int:cid>/anaesthesia/assess")
@clinical_required
def an_assess(cid):
    return _an(cid, "assess", "The assessment is recorded.",
               lambda AN, f, at: AN.assess(get_db(), g.clinic, g.user, cid, _whole(f.get("asa"), -1), f.get("emergency") == "1", f.get("airway") == "1",
                                           f.get("consent") == "1", f.get("plan") or "", f.get("note") or "", at))


@bp.post("/theatre/case/<int:cid>/anaesthesia/check")
@clinical_required
def an_check(cid):
    return _an(cid, "check", "The equipment check is recorded.", lambda AN, f, at: AN.check(get_db(), g.clinic, g.user, cid, at))


@bp.post("/theatre/case/<int:cid>/anaesthesia/start")
@clinical_required
def an_start(cid):
    return _an(cid, "start", "The anaesthetic has started.", lambda AN, f, at: AN.start(get_db(), g.clinic, g.user, cid, at))


@bp.post("/theatre/case/<int:cid>/anaesthesia/reading")
@clinical_required
def an_reading(cid):
    return _an(cid, "reading", "The reading is recorded.",
               lambda AN, f, at: AN.add_reading(get_db(), g.clinic, g.user, cid, _whole(f.get("spo2"), -1), _whole(f.get("heart_rate"), -1),
                                                _whole(f.get("systolic")), _whole(f.get("diastolic")), _whole(f.get("etco2")),
                                                (f.get("temp") or "").strip() or None, at))


@bp.post("/theatre/case/<int:cid>/anaesthesia/drug")
@clinical_required
def an_drug(cid):
    item = _whole(request.form.get("item_id"))                                                         # 0.227: taken from stock when picked
    return _an(cid, "drug", "The drug is recorded.",
               lambda AN, f, at: AN.add_drug(get_db(), g.clinic, g.user, cid, f.get("drug") or "", f.get("dose") or "", at,
                                             item_id=item, qty=_whole(f.get("qty")) if item is not None else None))


@bp.post("/theatre/case/<int:cid>/anaesthesia/end")
@clinical_required
def an_end(cid):
    return _an(cid, "end", "The anaesthetic has ended.", lambda AN, f, at: AN.end(get_db(), g.clinic, g.user, cid, f.get("complications") or "", at))


@bp.post("/theatre/case/<int:cid>/anaesthesia/handover")
@clinical_required
def an_handover(cid):
    return _an(cid, "handover", "The handover is recorded.",
               lambda AN, f, at: AN.handover(get_db(), g.clinic, g.user, cid, _whole(f.get("to_user"), -1), _whole(f.get("pain"), -1), at))


@bp.get("/theatre/anaesthesia-report")
@clinical_required
def an_report():
    from .services import anaesthesia as AN
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = AN.report(get_db(), g.clinic, start, end)
    except T.TheatreError as exc:
        flash(str(exc), "error")
    return render_template("anaesthesia_report.html", r=data, start=start, end=end)


# ----------------------------------------------------------------------------------------------------------------------------- the waiting list (0.114)
def _wdo(work, done, back):
    """Run one waiting list change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except SL.WaitingError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _entry(eid):
    row = SL.get(get_db(), g.clinic["id"], eid)
    if not row:
        abort(404)
    return row


def _wwords():
    return {"wait_priorities": SL.PRIORITIES, "remove_reasons": SL.REMOVE_REASONS}


@bp.get("/theatre/waiting-list")
@clinical_required
def waiting_list():
    prio = request.args.get("priority") or None
    prio = prio if prio in SL.PRIORITIES else None
    db = get_db()
    return render_template("theatre_waiting.html", w=SL.waiting_list(db, g.clinic, prio), prio=prio, providers=_providers(),
                           theatres=[t for t in T.theatres(db, g.clinic["id"]) if t["active"]], **_wwords())


@bp.post("/theatre/patient/<int:pid>/waiting")
@clinical_required
def waiting_add(pid):
    _patient(pid)
    f = request.form
    return _wdo(lambda: SL.add(get_db(), g.clinic, g.user, pid, f.get("procedure"), f.get("priority"), surgeon_id=_whole(f.get("surgeon_id")), note=f.get("note")),
                "The person is on the waiting list.", url_for("theatre.patient", pid=pid))


@bp.post("/theatre/waiting/<int:eid>/priority")
@clinical_required
def waiting_priority(eid):
    row = _entry(eid)
    return _wdo(lambda: SL.reprioritise(get_db(), g.clinic, g.user, eid, request.form.get("priority")), "The priority is changed.",
                _back(url_for("theatre.patient", pid=row["patient_id"])))


@bp.post("/theatre/waiting/<int:eid>/book")
@clinical_required
def waiting_book(eid):
    row = _entry(eid)
    f = request.form
    return _wdo(lambda: SL.book(get_db(), g.clinic, g.user, eid, _whole(f.get("theatre_id"), -1), f.get("start"), _whole(f.get("minutes"), -1),
                                surgeon_id=_whole(f.get("surgeon_id")), anaesthetist_id=_whole(f.get("anaesthetist_id"))),
                "The case is booked.", _back(url_for("theatre.patient", pid=row["patient_id"])))


@bp.post("/theatre/waiting/<int:eid>/remove")
@clinical_required
def waiting_remove(eid):
    row = _entry(eid)
    return _wdo(lambda: SL.remove(get_db(), g.clinic, g.user, eid, request.form.get("reason")), "The person is taken off the waiting list.",
                _back(url_for("theatre.patient", pid=row["patient_id"])))


# ----------------------------------------------------------------------------------------------------------------------------- surgical counts (0.180)
def _cwords():
    from .services import surgicalcounts as SC
    return {"kinds": SC.KINDS, "stages": SC.STAGES, "hows": SC.HOW, "items": SC.ITEMS, "item_words": SC.ITEM_WORDS, "state_words": SC.STATE_WORDS}


@bp.get("/theatre/case/<int:cid>/counts")
@clinical_required
def counts(cid):
    from .services import surgicalcounts as SC
    case = _case(cid)
    db = get_db()
    staff = [u for u in db.execute("SELECT id, display_name, role FROM users WHERE clinic_id = ? AND active = 1 ORDER BY display_name", (g.clinic["id"],))
             if permissions.can_clinical(u) and u["id"] != g.user["id"]]
    return render_template("theatre_counts.html", c=case, p=_patient(case["patient_id"]), rows=SC.counts(db, g.clinic["id"], cid),
                           want=SC.expected(db, g.clinic["id"], cid), state=SC.state(db, g.clinic["id"], cid),
                           resolved=SC.resolutions(db, g.clinic["id"], cid), staff=staff, **_cwords())


@bp.post("/theatre/case/<int:cid>/counts")
@clinical_required
def count_record(cid):
    from .services import surgicalcounts as SC
    _case(cid)
    f = request.form
    values = {name: _whole(f.get(name)) for name in SC.ITEMS}
    return _do(lambda: SC.record(get_db(), g.clinic, g.user, cid, f.get("kind"), values, _whole(f.get("checked_by")), f.get("stage") or "",
                                 (f.get("at") or "").strip() or None), "The count is recorded.", url_for("theatre.counts", cid=cid))


@bp.post("/theatre/case/<int:cid>/counts/<int:count_id>/resolve")
@clinical_required
def count_resolve(cid, count_id):
    from .services import surgicalcounts as SC
    _case(cid)
    return _do(lambda: SC.resolve(get_db(), g.clinic, g.user, count_id, request.form.get("how"), request.form.get("note")),
               "The resolution is recorded.", url_for("theatre.counts", cid=cid))


# ----------------------------------------------------------------------------------------------------------------- implants and consumables (0.181)
@bp.get("/theatre/case/<int:cid>/items")
@clinical_required
def items(cid):
    from .services import stock as ST
    case = _case(cid)
    db = get_db()
    prices = TI.price_list(db, g.clinic["id"], active_only=True)
    lots = {p["item_id"]: ST.usable(db, g.clinic, p["item_id"]) for p in prices if p["kind"] == "implant"}
    card = PC.card_for_case(db, g.clinic["id"], case)
    return render_template("theatre_items.html", c=case, p=_patient(case["patient_id"]), rows=TI.for_case(db, g.clinic["id"], cid), prices=prices,
                           lots=lots, kinds=TI.KINDS, card=card, card_hows=PC.HOW, card_items=PC.items(db, g.clinic["id"], card["id"]) if card else [])


@bp.post("/theatre/case/<int:cid>/items/card")
@clinical_required
def item_card(cid):
    _case(cid)
    f = request.form
    picks = {}
    for name in f:
        if name.startswith("qty_") and name[4:].isascii() and name[4:].isdigit() and len(name) < 14:
            n = _whole(f.get(name), 0)
            picks[int(name[4:])] = n
    return _do(lambda: PC.use_card(get_db(), g.clinic, g.user, cid, _whole(f.get("card_id")), picks), "The items from the card are recorded.",
               url_for("theatre.items", cid=cid))


@bp.post("/theatre/case/<int:cid>/items")
@clinical_required
def item_use(cid):
    _case(cid)
    f = request.form
    return _do(lambda: TI.use(get_db(), g.clinic, g.user, cid, _whole(f.get("item_id")), _whole(f.get("qty"), 1), _whole(f.get("batch_id")),
                              f.get("lot"), f.get("serial"), f.get("udi"), f.get("site")), "The item is recorded.", url_for("theatre.items", cid=cid))


@bp.post("/theatre/case/<int:cid>/items/<int:use_id>/back")
@manager_required
def item_back(cid, use_id):
    _case(cid)
    return _do(lambda: TI.take_back(get_db(), g.clinic, g.user, use_id, request.form.get("reason")), "The item is taken back.",
               url_for("theatre.items", cid=cid))


@bp.route("/theatre/item-prices", methods=["GET", "POST"])
@manager_required
def item_prices():
    from .services import stock as ST
    db = get_db()
    if request.method == "POST":
        f = request.form
        return _do(lambda: TI.set_price(db, g.clinic, g.user, _whole(f.get("item_id")), f.get("kind"), f.get("price"), f.get("active") == "1"),
                   "Saved.", url_for("theatre.item_prices"))
    return render_template("theatre_item_prices.html", rows=TI.price_list(db, g.clinic["id"]), items=ST.items(db, g.clinic), kinds=TI.KINDS)


@bp.get("/theatre/implants")
@clinical_required
def implants():
    lot = request.args.get("lot") or ""
    rows = []
    if lot:
        try:
            rows = TI.by_lot(get_db(), g.clinic["id"], lot)
        except T.TheatreError as exc:
            flash(str(exc), "error")
    return render_template("theatre_implants.html", lot=lot, rows=rows)


# ----------------------------------------------------------------------------------------------------------------------------- WHO checklist (0.182)
@bp.get("/theatre/case/<int:cid>/checklist")
@clinical_required
def checklist(cid):
    case = _case(cid)
    db = get_db()
    return render_template("theatre_checklist.html", c=case, p=_patient(case["patient_id"]), done=WC.for_case(db, g.clinic["id"], cid),
                           questions=WC.QUESTIONS, phases=WC.PHASES, answer_words=WC.ANSWERS, next_phase=T.next_step(case))


@bp.post("/theatre/case/<int:cid>/checklist/<phase>")
@clinical_required
def checklist_answer(cid, phase):
    if phase not in WC.QUESTIONS:
        abort(404)
    _case(cid)
    f = request.form
    answers = {key: f.get(key) for key, _w, _a in WC.QUESTIONS[phase]}
    return _do(lambda: WC.answer(get_db(), g.clinic, g.user, cid, phase, answers, (f.get("antibiotic_at") or "").strip() or None,
                                 (f.get("at") or "").strip() or None), "The checklist is answered and the step is done.", url_for("theatre.checklist", cid=cid))


# --------------------------------------------------------------------------------------------------------------------- preference cards (0.183)
@bp.route("/theatre/cards", methods=["GET", "POST"])
@clinical_required
def cards():
    db = get_db()
    if request.method == "POST":
        f = request.form
        return _do(lambda: PC.save_card(db, g.clinic, g.user, f.get("procedure_name"), _whole(f.get("surgeon_id"))), "The card is saved.",
                   url_for("theatre.cards"))
    return render_template("theatre_cards.html", rows=PC.cards(db, g.clinic["id"]), providers=_providers(), can_sign=permissions.can_sign(g.user))


@bp.route("/theatre/cards/<int:card_id>", methods=["GET", "POST"])
@clinical_required
def card(card_id):
    db = get_db()
    row = PC.get(db, g.clinic["id"], card_id)
    if not row:
        abort(404)
    if request.method == "POST":
        f = request.form
        return _do(lambda: PC.save_card(db, g.clinic, g.user, f.get("procedure_name"), _whole(f.get("surgeon_id")), card_id=card_id,
                                        active=f.get("active") == "1"), "The card is saved.", url_for("theatre.card", card_id=card_id))
    prices = [x for x in TI.price_list(db, g.clinic["id"], active_only=True) if x["kind"] == "consumable"]
    return render_template("theatre_card.html", card=row, rows=PC.items(db, g.clinic["id"], card_id), usage=PC.usage(db, g.clinic["id"], row),
                           prices=prices, providers=_providers(), hows=PC.HOW, can_sign=permissions.can_sign(g.user))


@bp.post("/theatre/cards/<int:card_id>/items")
@clinical_required
def card_item(card_id):
    f = request.form
    return _do(lambda: PC.set_item(get_db(), g.clinic, g.user, card_id, _whole(f.get("item_id")), _whole(f.get("qty"), -1), f.get("open_how")),
               "The card is saved.", url_for("theatre.card", card_id=card_id))


# ------------------------------------------------------------------------------------------------------------------------- sessions (0.184)
@bp.route("/theatre/sessions", methods=["GET", "POST"])
@clinical_required
def sessions():
    db = get_db()
    if request.method == "POST":
        f = request.form
        if g.user["role"] != "manager":
            abort(403)
        return _do(lambda: TS.add(db, g.clinic, g.user, _whole(f.get("theatre_id")), (f.get("day") or "").strip(), f.get("starts"), f.get("ends"),
                                  _whole(f.get("surgeon_id")), _whole(f.get("weeks"), 1)), "The sessions are planned.",
                   url_for("theatre.sessions", date=(f.get("day") or "").strip() or None))
    try:
        w = TS.week(db, g.clinic, request.args.get("date") or None)
    except T.TheatreError as exc:
        flash(str(exc), "error")
        w = TS.week(db, g.clinic, None)
    return render_template("theatre_sessions.html", w=w, theatres=[t for t in T.theatres(db, g.clinic["id"]) if t["active"]], providers=_providers(),
                           reasons=TS.CANCEL_REASONS, late=T.late_minutes(db, g.clinic["id"]))


@bp.post("/theatre/sessions/<int:sid>/cancel")
@manager_required
def session_cancel(sid):
    row = TS.get(get_db(), g.clinic["id"], sid)
    if not row:
        abort(404)
    return _do(lambda: TS.cancel(get_db(), g.clinic, g.user, sid, request.form.get("reason")), "The session is cancelled.",
               url_for("theatre.sessions", date=row["day"]))


# ----------------------------------------------------------------------------------------------------------------------------- team (0.185)
@bp.route("/theatre/case/<int:cid>/team", methods=["GET", "POST"])
@clinical_required
def team(cid):
    case = _case(cid)
    db = get_db()
    if request.method == "POST":
        f = request.form
        return _do(lambda: TT.add(db, g.clinic, g.user, cid, _whole(f.get("user_id")), f.get("role"), (f.get("at") or "").strip() or None),
                   "The team member is recorded.", url_for("theatre.team", cid=cid))
    staff = [u for u in db.execute("SELECT id, display_name, role FROM users WHERE clinic_id = ? AND active = 1 ORDER BY display_name", (g.clinic["id"],))
             if permissions.can_clinical(u)]
    return render_template("theatre_team.html", c=case, p=_patient(case["patient_id"]), rows=TT.for_case(db, g.clinic["id"], cid), staff=staff,
                           roles=TT.ROLES, in_room=case["status"] in T.IN_THEATRE)


@bp.post("/theatre/case/<int:cid>/team/<int:mid>/leave")
@clinical_required
def team_leave(cid, mid):
    _case(cid)
    if not get_db().execute("SELECT 1 FROM theatre_team WHERE id = ? AND case_id = ? AND clinic_id = ?", (mid, cid, g.clinic["id"])).fetchone():
        abort(404)
    return _do(lambda: TT.leave(get_db(), g.clinic, g.user, mid, (request.form.get("at") or "").strip() or None), "The time they left is recorded.",
               url_for("theatre.team", cid=cid))


# ------------------------------------------------------------------------------------------------------------------------- recovery (0.186)
def _scores(f):
    return {k: _whole(f.get(k)) for k, _l, _w in RC.CRITERIA}


@bp.get("/theatre/recovery")
@clinical_required
def recovery_board():
    return render_template("theatre_recovery.html", rows=RC.board(get_db(), g.clinic), need=RC.DISCHARGE_SCORE)


@bp.post("/theatre/case/<int:cid>/recovery")
@clinical_required
def recovery_arrive(cid):
    _case(cid)
    db = get_db()
    try:
        sid = RC.arrive(db, g.clinic, g.user, cid, (request.form.get("at") or "").strip() or None)
        db.commit()
        flash("The arrival in recovery is recorded.", "ok")
        return redirect(url_for("theatre.recovery_stay", sid=sid))
    except T.TheatreError as exc:
        db.rollback()
        flash(str(exc), "error")
        return redirect(url_for("theatre.recovery_board"))


def _rstay(sid):
    row = RC.get(get_db(), g.clinic["id"], sid)
    if not row:
        abort(404)
    return row


@bp.get("/theatre/recovery/<int:sid>")
@clinical_required
def recovery_stay(sid):
    stay = _rstay(sid)
    return render_template("theatre_recovery_stay.html", s=stay, rows=RC.scores(get_db(), g.clinic["id"], sid), criteria=RC.CRITERIA,
                           destinations=RC.DESTINATIONS, need=RC.DISCHARGE_SCORE)


@bp.post("/theatre/recovery/<int:sid>/score")
@clinical_required
def recovery_score(sid):
    _rstay(sid)
    f = request.form
    return _do(lambda: RC.score(get_db(), g.clinic, g.user, sid, _scores(f), (f.get("at") or "").strip() or None), "The score is recorded.",
               url_for("theatre.recovery_stay", sid=sid))


@bp.post("/theatre/recovery/<int:sid>/discharge")
@clinical_required
def recovery_discharge(sid):
    _rstay(sid)
    f = request.form
    return _do(lambda: RC.discharge(get_db(), g.clinic, g.user, sid, f.get("destination"), (f.get("at") or "").strip() or None),
               "The person has left recovery.", url_for("theatre.recovery_stay", sid=sid))


# -------------------------------------------------------------------------------------------------------------------------- urgency (0.187)
@bp.route("/theatre/case/<int:cid>/urgency", methods=["GET", "POST"])
@clinical_required
def urgency(cid):
    case = _case(cid)
    if request.method == "POST":
        f = request.form
        return _do(lambda: SU.set_urgency(get_db(), g.clinic, g.user, cid, f.get("category"), (f.get("decided_at") or "").strip() or None),
                   "The urgency is recorded.", url_for("theatre.urgency", cid=cid))
    u = SU.for_case(get_db(), g.clinic["id"], cid)
    can_set = permissions.can_sign(g.user) and case["status"] == "booked"
    movable = MR.movable(get_db(), g.clinic, dict(case, category=u["category"] if u else None)) if can_set else []
    return render_template("theatre_urgency.html", c=case, p=_patient(case["patient_id"]), u=u, categories=SU.CATEGORIES, can_set=can_set,
                           movable=movable, moves=MR.for_case(get_db(), g.clinic["id"], cid))


@bp.post("/theatre/case/<int:cid>/make-room")
@clinical_required
def make_room(cid):
    _case(cid)
    f = request.form
    return _do(lambda: MR.make_room(get_db(), g.clinic, g.user, cid, _whole(f.get("case_id"), -1), (f.get("new_start") or "").strip()),
               "The case is moved and this case has its slot.", url_for("theatre.urgency", cid=cid))


@bp.get("/theatre/urgent")
@clinical_required
def urgent_board():
    return render_template("theatre_urgent.html", rows=SU.waiting(get_db(), g.clinic), categories=SU.CATEGORIES, targets=SU.targets(get_db(), g.clinic["id"]),
                           targeted=SU.TARGETED, max_target=SU.MAX_TARGET)


@bp.post("/theatre/urgent/targets")
@clinical_required
def urgent_targets():
    f = request.form

    def work():
        for cat in SU.TARGETED:
            if "minutes_" + cat in f:
                SU.set_target(get_db(), g.clinic, g.user, cat, f.get("minutes_" + cat))
    return _do(work, "The targets are saved.", url_for("theatre.urgent_board"))


# 0.197: surgical site infection checks
def _ssi_do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except SSI.WoundError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _ssi_words():
    return {"ssi_types": SSI.TYPES, "ssi_how": SSI.HOW, "ssi_strike": SSI.STRIKE_REASONS}


@bp.get("/theatre/ssi")
@clinical_required
def ssi_board():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        rep = SSI.report(db, g.clinic, start, end)
    except SSI.WoundError as exc:
        flash(str(exc), "error")
        rep = None
    return render_template("theatre_ssi.html", b=SSI.board(db, g.clinic), rep=rep, start=start, end=end, **_ssi_words())


@bp.post("/theatre/ssi/days")
@clinical_required
def ssi_days():
    return _ssi_do(lambda: SSI.set_follow_days(get_db(), g.clinic, g.user, request.form.get("days", "")), "The follow-up time is saved.",
                   url_for("theatre.ssi_board"))


@bp.route("/theatre/case/<int:cid>/wound", methods=["GET", "POST"])
@clinical_required
def wound(cid):
    case = _case(cid)
    db = get_db()
    if request.method == "POST":
        f = request.form
        return _ssi_do(lambda: SSI.check(db, g.clinic, g.user, cid, f.get("checked_on", ""), f.get("how"), f.get("ssi_type")),
                       "The wound check is recorded.", url_for("theatre.wound", cid=cid))
    p = P.get(db, g.clinic["id"], case["patient_id"])
    return render_template("theatre_wound.html", case=case, p=p, rows=SSI.for_case(db, g.clinic["id"], cid),
                           today=now_local(g.clinic["timezone"]).date().isoformat(), **_ssi_words())


@bp.post("/theatre/ssi/check/<int:kid>/strike")
@clinical_required
def ssi_strike(kid):
    row = SSI.get(get_db(), g.clinic["id"], kid)
    if not row:
        abort(404)
    return _ssi_do(lambda: SSI.strike(get_db(), g.clinic, g.user, kid, request.form.get("reason")), "The check is struck out.",
                   url_for("theatre.wound", cid=row["case_id"]))
