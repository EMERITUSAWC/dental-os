"""Antenatal care screens (version 0.115): the antenatal list (every pregnancy going on) and one woman's pregnancy page, where a pregnancy is booked,
contacts are recorded and struck out, and a pregnancy is ended. Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .safeurl import local_path
from .services import childwelfare as CW, familyplanning as FP, iptp as IPTP, labour as LB, perinatal as PNR, maternity as M, mchreport as MCH, mews as MEWS, newborn as NB, patients as P, postnatal as PN

bp = Blueprint("maternity", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except M.MaternityError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text, blank=None):
    text = (text or "").strip()
    if not text:
        return blank
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else -1


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _words():
    return {"outcomes": M.OUTCOMES, "protein": M.PROTEIN, "strike_reasons": M.STRIKE_REASONS, "modes": M.MODES, "perineum": M.PERINEUM,
            "sexes": M.SEXES, "birth_outcomes": M.BIRTH_OUTCOMES, "bleeding": PN.BLEEDING, "feeding": PN.FEEDING, "windows": PN.WINDOWS}


@bp.get("/antenatal")
@clinical_required
def board():
    return render_template("maternity_board.html", b=M.board(get_db(), g.clinic), **_words())


@bp.get("/antenatal/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    providers = get_db().execute("SELECT id, name FROM providers WHERE clinic_id = ? AND active = 1 ORDER BY name", (g.clinic["id"],)).fetchall()
    from .services.timeutil import now_local
    last = PN._delivery(get_db(), g.clinic["id"], pid)
    pn = PN.for_delivery(get_db(), g.clinic["id"], last, now_local(g.clinic["timezone"]).date()) if last else None
    return render_template("maternity_patient.html", p=p, d=M.for_patient(get_db(), g.clinic, pid), providers=providers, pn=pn, **_words())


@bp.post("/antenatal/patient/<int:pid>/book")
@clinical_required
def book(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: M.book(get_db(), g.clinic, g.user, pid, _whole(f.get("gravida"), -1), _whole(f.get("para"), -1), lmp=(f.get("lmp") or "").strip() or None,
                              scan_edd=(f.get("scan_edd") or "").strip() or None, risk_note=f.get("risk_note")),
               "The pregnancy is booked.", url_for("maternity.patient", pid=pid))


@bp.post("/antenatal/patient/<int:pid>/contact")
@clinical_required
def contact(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: M.record_contact(get_db(), g.clinic, g.user, pid, _whole(f.get("systolic"), -1), _whole(f.get("diastolic"), -1),
                                        seen_on=(f.get("seen_on") or "").strip() or None, weight=(f.get("weight") or "").strip() or None,
                                        fundal_cm=_whole(f.get("fundal")), fetal_heart=_whole(f.get("fetal_heart")), protein=f.get("protein") or "",
                                        note=f.get("note")),
               "The contact is recorded.", url_for("maternity.patient", pid=pid))


@bp.post("/antenatal/contact/<int:kid>/strike")
@clinical_required
def strike(kid):
    row = get_db().execute("SELECT patient_id FROM anc_contacts WHERE id = ? AND clinic_id = ?", (kid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: M.strike_contact(get_db(), g.clinic, g.user, kid, request.form.get("reason")), "The contact is struck out.",
               local_path(request.form.get("back")) or url_for("maternity.patient", pid=row["patient_id"]))


@bp.post("/antenatal/pregnancy/<int:gid>/end")
@clinical_required
def end(gid):
    row = M.get(get_db(), g.clinic["id"], gid)
    if not row:
        abort(404)
    f = request.form
    return _do(lambda: M.end(get_db(), g.clinic, g.user, gid, f.get("outcome"), ended_on=(f.get("ended_on") or "").strip() or None),
               "The pregnancy is ended.", url_for("maternity.patient", pid=row["patient_id"]))


# ----------------------------------------------------------------------------------------------------------------------------- IPTp-SP (0.139)
@bp.post("/antenatal/pregnancy/<int:gid>/iptp")
@clinical_required
def iptp_give(gid):
    row = M.get(get_db(), g.clinic["id"], gid)
    if not row:
        abort(404)
    return _do(lambda: IPTP.give(get_db(), g.clinic, g.user, gid, given_on=(request.form.get("given_on") or "").strip() or None),
               "The SP dose is recorded.", url_for("maternity.patient", pid=row["patient_id"]))


@bp.post("/antenatal/pregnancy/<int:gid>/cotrimoxazole")
@clinical_required
def iptp_cotrimoxazole(gid):
    row = M.get(get_db(), g.clinic["id"], gid)
    if not row:
        abort(404)
    return _do(lambda: IPTP.set_cotrimoxazole(get_db(), g.clinic, g.user, gid, request.form.get("on") == "1"),
               "Co-trimoxazole is saved.", url_for("maternity.patient", pid=row["patient_id"]))


@bp.post("/antenatal/iptp/<int:did>/strike")
@clinical_required
def iptp_strike(did):
    row = get_db().execute("SELECT patient_id FROM iptp_doses WHERE id = ? AND clinic_id = ?", (did, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: IPTP.strike(get_db(), g.clinic, g.user, did, request.form.get("reason"), put_back=request.form.get("used") != "1"),
               "The dose is struck out.",
               url_for("maternity.patient", pid=row["patient_id"]))


# ----------------------------------------------------------------------------------------------------------------------------- delivery and birth (0.116)
FORM_BABIES = 3


def _babies(f):
    """The babies typed on the form: a row counts when its weight box is filled."""
    out = []
    for n in range(1, FORM_BABIES + 1):
        if not (f.get(f"b{n}_weight") or "").strip():
            continue
        live = f.get(f"b{n}_outcome") == "live"
        out.append({"sex": f.get(f"b{n}_sex"), "outcome": f.get(f"b{n}_outcome"), "weight_g": _whole(f.get(f"b{n}_weight"), -1),
                    "apgar1": _whole(f.get(f"b{n}_apgar1"), -1) if live else _whole(f.get(f"b{n}_apgar1")),
                    "apgar5": _whole(f.get(f"b{n}_apgar5"), -1) if live else _whole(f.get(f"b{n}_apgar5")),
                    "resuscitated": f.get(f"b{n}_resus") == "1"})
    return out


@bp.post("/antenatal/patient/<int:pid>/delivery")
@clinical_required
def delivery(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: M.record_delivery(get_db(), g.clinic, g.user, pid, f.get("mode"), _whole(f.get("blood_loss"), -1), _babies(f),
                                         delivered_at=(f.get("delivered_at") or "").strip() or None, perineum=f.get("perineum") or "",
                                         attendant_id=_whole(f.get("attendant_id")), note=f.get("note")),
               "The delivery is recorded and the pregnancy is ended.", url_for("maternity.patient", pid=pid))


@bp.post("/antenatal/birth/<int:bid>/record")
@clinical_required
def baby_record(bid):
    row = get_db().execute("SELECT patient_id FROM births WHERE id = ? AND clinic_id = ?", (bid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    db = get_db()
    try:
        new = M.register_baby(db, g.clinic, g.user, bid, request.form.get("first_name") or "", request.form.get("last_name") or "")
        db.commit()
        flash("The baby's record is made.", "ok")
        return redirect(url_for("views.patient_view", pid=new))
    except M.MaternityError as exc:
        db.rollback()
        flash(str(exc), "error")
        return redirect(url_for("maternity.patient", pid=row["patient_id"]))


@bp.get("/antenatal/births")
@clinical_required
def births():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = M.births_report(get_db(), g.clinic, start, end)
    except M.MaternityError as exc:
        flash(str(exc), "error")
    return render_template("maternity_births.html", r=data, start=start, end=end, modes=M.MODES)


# ----------------------------------------------------------------------------------------------------------------------------- postnatal care (0.119)
@bp.get("/antenatal/postnatal")
@clinical_required
def postnatal_board():
    return render_template("maternity_postnatal.html", b=PN.board(get_db(), g.clinic), **_words())


@bp.post("/antenatal/patient/<int:pid>/postnatal")
@clinical_required
def postnatal(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: PN.record(get_db(), g.clinic, g.user, pid, _whole(f.get("systolic"), -1), _whole(f.get("diastolic"), -1),
                                 seen_on=(f.get("seen_on") or "").strip() or None, temp=(f.get("temp") or "").strip(), bleeding=f.get("bleeding") or "",
                                 feeding=f.get("feeding") or "", mood_concern=f.get("mood") == "1", note=f.get("note")),
               "The postnatal contact is recorded.", url_for("maternity.patient", pid=pid))


@bp.post("/antenatal/postnatal/<int:kid>/strike")
@clinical_required
def postnatal_strike(kid):
    row = get_db().execute("SELECT patient_id FROM postnatal_contacts WHERE id = ? AND clinic_id = ?", (kid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: PN.strike(get_db(), g.clinic, g.user, kid, request.form.get("reason")), "The contact is struck out.",
               url_for("maternity.patient", pid=row["patient_id"]))


# ----------------------------------------------------------------------------------------------------------------------------- newborn checks (0.120)
def _nb_words():
    return {"nb_feeding": NB.FEEDING, "nb_jaundice": NB.JAUNDICE, "nb_cord": NB.CORD, "nb_signs": NB.SIGNS, "strike_reasons": M.STRIKE_REASONS}


@bp.get("/antenatal/newborn")
@clinical_required
def newborn_board():
    return render_template("newborn_board.html", b=NB.board(get_db(), g.clinic), **_nb_words())


@bp.get("/antenatal/newborn/<int:pid>")
@clinical_required
def newborn(pid):
    p = _patient(pid)
    return render_template("newborn_patient.html", p=p, n=NB.for_baby(get_db(), g.clinic, pid), born=M.birth_of(get_db(), g.clinic["id"], pid), **_nb_words())


@bp.post("/antenatal/newborn/<int:pid>/check")
@clinical_required
def newborn_check(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: NB.record(get_db(), g.clinic, g.user, pid, seen_on=(f.get("seen_on") or "").strip() or None, weight_g=_whole(f.get("weight")),
                                 temp=(f.get("temp") or "").strip(), resp_rate=_whole(f.get("resp_rate")), feeding=f.get("feeding") or "",
                                 jaundice=f.get("jaundice") or "", cord=f.get("cord") or "", convulsions=f.get("convulsions") == "1",
                                 lethargy=f.get("lethargy") == "1", chest_indrawing=f.get("indrawing") == "1", note=f.get("note")),
               "The newborn check is recorded.", url_for("maternity.newborn", pid=pid))


@bp.post("/antenatal/newborn/check/<int:kid>/strike")
@clinical_required
def newborn_strike(kid):
    row = get_db().execute("SELECT patient_id FROM newborn_checks WHERE id = ? AND clinic_id = ?", (kid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: NB.strike(get_db(), g.clinic, g.user, kid, request.form.get("reason")), "The check is struck out.",
               url_for("maternity.newborn", pid=row["patient_id"]))


# ----------------------------------------------------------------------------------------------------------------------------- the MCH summary (0.122)
@bp.get("/antenatal/summary")
@clinical_required
def summary():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = MCH.report(get_db(), g.clinic, start, end)
    except M.MaternityError as exc:
        flash(str(exc), "error")
    return render_template("maternity_summary.html", r=data, start=start, end=end, methods=FP.METHODS)


# ----------------------------------------------------------------------------------------------------------------------------- family planning (0.123)
def _fp_words():
    return {"client_types": FP.CLIENT_TYPES, "methods": FP.METHODS, "stop_reasons": FP.STOP_REASONS, "strike_reasons": M.STRIKE_REASONS}


@bp.get("/family-planning")
@clinical_required
def fp_board():
    items = get_db().execute("SELECT id, name FROM stock_items WHERE clinic_id = ? AND active = 1 ORDER BY lower(name), id", (g.clinic["id"],)).fetchall()
    return render_template("fp_board.html", d=FP.defaulters(get_db(), g.clinic), links=FP.method_items(get_db(), g.clinic["id"]), items=items, **_fp_words())


@bp.post("/family-planning/stock")
@clinical_required
def fp_stock():
    return _do(lambda: FP.link_stock(get_db(), g.clinic, g.user, request.form.get("method") or "", _whole(request.form.get("item_id"))),
               "The stock link is saved.", url_for("maternity.fp_board"))


@bp.get("/family-planning/patient/<int:pid>")
@clinical_required
def fp_patient(pid):
    p = _patient(pid)
    return render_template("fp_patient.html", p=p, f=FP.for_patient(get_db(), g.clinic, pid), **_fp_words())


@bp.post("/family-planning/patient/<int:pid>/visit")
@clinical_required
def fp_visit(pid):
    _patient(pid)
    f = request.form
    stopped = f.get("stopped") == "1"
    return _do(lambda: FP.record(get_db(), g.clinic, g.user, pid, f.get("client_type") or "", f.get("method") or "",
                                 seen_on=(f.get("seen_on") or "").strip() or None, quantity=_whole(f.get("quantity")),
                                 return_on=(f.get("return_on") or "").strip() or None, stopped=stopped,
                                 stop_reason=(f.get("stop_reason") or "") if stopped else "", note=f.get("note")),
               "The family planning visit is recorded.", url_for("maternity.fp_patient", pid=pid))


@bp.post("/family-planning/visit/<int:vid>/strike")
@clinical_required
def fp_strike(vid):
    row = get_db().execute("SELECT patient_id FROM fp_visits WHERE id = ? AND clinic_id = ?", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: FP.strike(get_db(), g.clinic, g.user, vid, request.form.get("reason"), put_back=request.form.get("put_back") == "1"),
               "The visit is struck out.",
               url_for("maternity.fp_patient", pid=row["patient_id"]))


# ----------------------------------------------------------------------------------------------------------------------------- child welfare (0.125)
CW_MARKS = CW.MARK_WORDS


@bp.get("/child-welfare")
@clinical_required
def cwc_board():
    return render_template("cwc_board.html", d=CW.marked(get_db(), g.clinic), cw_marks=CW_MARKS)


@bp.get("/child-welfare/patient/<int:pid>")
@clinical_required
def cwc_patient(pid):
    p = _patient(pid)
    return render_template("cwc_patient.html", p=p, c=CW.for_child(get_db(), g.clinic, pid), cw_marks=CW_MARKS, strike_reasons=M.STRIKE_REASONS)


@bp.post("/child-welfare/patient/<int:pid>/visit")
@clinical_required
def cwc_visit(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: CW.record(get_db(), g.clinic, g.user, pid, seen_on=(f.get("seen_on") or "").strip() or None, weight_g=_whole(f.get("weight")),
                                 length_mm=_whole(f.get("length")), muac_mm=_whole(f.get("muac")), oedema=f.get("oedema") == "1",
                                 vitamin_a=f.get("vitamin_a") == "1", deworming=f.get("deworming") == "1", note=f.get("note")),
               "The child welfare visit is recorded.", url_for("maternity.cwc_patient", pid=pid))


@bp.post("/child-welfare/visit/<int:vid>/strike")
@clinical_required
def cwc_strike(vid):
    row = get_db().execute("SELECT patient_id FROM cwc_visits WHERE id = ? AND clinic_id = ?", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: CW.strike(get_db(), g.clinic, g.user, vid, request.form.get("reason")), "The visit is struck out.",
               url_for("maternity.cwc_patient", pid=row["patient_id"]))


# ------------------------------------------------------------------------------------------------------------------- 0.141 maternity early warning score
def _mews_words():
    return {"periods": MEWS.PERIODS, "contact_words": MEWS.CONTACT_WORDS, "repeat_words": MEWS.REPEAT_WORDS, "strike_reasons": M.STRIKE_REASONS,
            "mews_parts": MEWS.PART_WORDS}


@bp.get("/antenatal/mews")
@clinical_required
def mews_board():
    return render_template("mews_board.html", w=MEWS.watch(get_db(), g.clinic), **_mews_words())


@bp.get("/antenatal/mews/<int:pid>")
@clinical_required
def mews_patient(pid):
    p = _patient(pid)
    return render_template("mews_patient.html", p=p, m=MEWS.for_patient(get_db(), g.clinic, pid), **_mews_words())


@bp.post("/antenatal/mews/<int:pid>")
@clinical_required
def mews_record(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: MEWS.record(get_db(), g.clinic, g.user, pid, _whole(f.get("resp_rate"), -1), _whole(f.get("spo2"), -1), f.get("temp") or "",
                                   _whole(f.get("pulse"), -1), _whole(f.get("systolic"), -1), _whole(f.get("diastolic"), -1),
                                   concern=f.get("concern") == "1", at=(f.get("at") or "").strip() or None),
               "The maternity early warning score is recorded.", url_for("maternity.mews_patient", pid=pid))


@bp.post("/antenatal/mews/reading/<int:rid>/strike")
@clinical_required
def mews_strike(rid):
    row = get_db().execute("SELECT patient_id FROM mews_readings WHERE id = ? AND clinic_id = ?", (rid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: MEWS.strike(get_db(), g.clinic, g.user, rid, request.form.get("reason")), "The readings are struck out.",
               url_for("maternity.mews_patient", pid=row["patient_id"]))


# 0.214: the clinic's own maternity early warning chart
@bp.get("/antenatal/mews/chart")
@clinical_required
def mews_chart():
    db, cid = get_db(), g.clinic["id"]
    return render_template("mews_chart.html", bands=MEWS.chart_bands(db, cid), own=MEWS.own_chart(db, cid), words=MEWS.CHART_WORDS)


@bp.post("/antenatal/mews/chart/band")
@manager_required
def mews_chart_band():
    f = request.form
    points = {"1": 1, "2": 2}.get(f.get("points"))
    return _do(lambda: MEWS.add_chart_band(get_db(), g.clinic, g.user, f.get("measure"), f.get("low") or "", f.get("high") or "", points),
               "The band is added to the chart.", url_for("maternity.mews_chart"))


@bp.post("/antenatal/mews/chart/band/<int:bid>/remove")
@manager_required
def mews_chart_band_remove(bid):
    return _do(lambda: MEWS.remove_chart_band(get_db(), g.clinic, g.user, bid), "The band is removed.", url_for("maternity.mews_chart"))


@bp.post("/antenatal/mews/chart/use")
@manager_required
def mews_chart_use():
    on = request.form.get("on") == "1"
    return _do(lambda: MEWS.set_own_chart(get_db(), g.clinic, g.user, on),
               "The clinic's chart is in use." if on else "The built-in bands are in use.", url_for("maternity.mews_chart"))


# ------------------------------------------------------------------------------------------------------------------- 0.143 WHO Labour Care Guide
def _lb_words():
    return {"ynd": LB.YND, "postures": LB.POSTURES, "decelerations": LB.DECELERATIONS, "fluids": LB.FLUIDS, "positions": LB.POSITIONS,
            "urine": LB.URINE, "grades": LB.GRADES, "stop_reasons": LB.STOP_REASONS, "alert_words": LB.ALERT_WORDS, "strike_reasons": M.STRIKE_REASONS}


def _labour_patient(labour_id):
    row = get_db().execute("SELECT patient_id FROM labour_records WHERE id = ? AND clinic_id = ?", (labour_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row["patient_id"]


@bp.get("/antenatal/labour")
@clinical_required
def labour_board():
    return render_template("labour_board.html", rows=LB.board(get_db(), g.clinic), **_lb_words())


@bp.get("/antenatal/labour/patient/<int:pid>")
@clinical_required
def labour_patient(pid):
    p = _patient(pid)
    return render_template("labour_patient.html", p=p, d=LB.for_patient(get_db(), g.clinic, pid), **_lb_words())


@bp.post("/antenatal/labour/patient/<int:pid>/start")
@clinical_required
def labour_start(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: LB.start(get_db(), g.clinic, g.user, pid, active_from=(f.get("active_from") or "").strip() or None,
                                membranes_at=(f.get("membranes_at") or "").strip() or None, risk_factors=f.get("risk_factors") or ""),
               "The labour record is started.", url_for("maternity.labour_patient", pid=pid))


@bp.post("/antenatal/labour/<int:labour_id>/observe")
@clinical_required
def labour_observe(labour_id):
    pid = _labour_patient(labour_id)
    f = request.form
    readings = {k: f.get(k) or "" for k in LB.CODES}
    readings.update({k: _whole(f.get(k)) for k in LB.NUMBERS})
    readings.update({k: f.get(k) or "" for k in LB.TEXTS})
    readings["temp"] = f.get("temp") or ""
    return _do(lambda: LB.observe(get_db(), g.clinic, g.user, labour_id, readings, at=(f.get("at") or "").strip() or None),
               "The observations are recorded.", url_for("maternity.labour_patient", pid=pid))


@bp.post("/antenatal/labour/<int:labour_id>/membranes")
@clinical_required
def labour_membranes(labour_id):
    pid = _labour_patient(labour_id)
    return _do(lambda: LB.set_membranes(get_db(), g.clinic, g.user, labour_id, at=(request.form.get("at") or "").strip() or None),
               "The time the membranes ruptured is recorded.", url_for("maternity.labour_patient", pid=pid))


@bp.post("/antenatal/labour/<int:labour_id>/second-stage")
@clinical_required
def labour_second_stage(labour_id):
    pid = _labour_patient(labour_id)
    return _do(lambda: LB.set_second_stage(get_db(), g.clinic, g.user, labour_id, at=(request.form.get("at") or "").strip() or None),
               "The second stage is recorded.", url_for("maternity.labour_patient", pid=pid))


@bp.post("/antenatal/labour/<int:labour_id>/stop")
@clinical_required
def labour_stop(labour_id):
    pid = _labour_patient(labour_id)
    return _do(lambda: LB.stop(get_db(), g.clinic, g.user, labour_id, request.form.get("reason")), "The labour record is stopped.",
               url_for("maternity.labour_patient", pid=pid))


@bp.post("/antenatal/labour/observation/<int:obs_id>/strike")
@clinical_required
def labour_strike(obs_id):
    row = get_db().execute("""SELECT l.patient_id FROM labour_observations o JOIN labour_records l ON l.id = o.labour_id AND l.clinic_id = o.clinic_id
                              WHERE o.id = ? AND o.clinic_id = ?""", (obs_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: LB.strike(get_db(), g.clinic, g.user, obs_id, request.form.get("reason")), "The observations are struck out.",
               url_for("maternity.labour_patient", pid=row["patient_id"]))


# ------------------------------------------------------------------------------------------------------------------- 0.151 perinatal death review
def _pn_words():
    from .services import deathreview as DR, deaths as D
    return {"timings": PNR.TIMINGS, "icd_pm": PNR.ICD_PM, "maternal": PNR.MATERNAL, "answers": DR.ANSWERS, "delays": DR.DELAYS,
            "action_states": DR.ACTION_STATES, "strike_reasons": M.STRIKE_REASONS}


def _pn_do(work, done, back):
    from .services.deaths import DeathError
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except DeathError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _pn_case(kind, case_id):
    from .services.deaths import DeathError
    try:
        return PNR.for_case(get_db(), g.clinic, birth_id=case_id if kind == "stillbirth" else None, death_id=case_id if kind == "newborn" else None)
    except DeathError:
        abort(404)


def _pn_back(review_id):
    row = get_db().execute("SELECT birth_id, death_id FROM perinatal_reviews WHERE id = ? AND clinic_id = ?", (review_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    if row["birth_id"]:
        return url_for("maternity.perinatal_case", kind="stillbirth", case_id=row["birth_id"])
    return url_for("maternity.perinatal_case", kind="newborn", case_id=row["death_id"])


@bp.get("/antenatal/perinatal")
@clinical_required
def perinatal_board():
    from .services.deaths import DeathError
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = PNR.summary(get_db(), g.clinic, start, end)
    except DeathError as exc:
        flash(str(exc), "error")
    return render_template("perinatal_board.html", w=PNR.worklist(get_db(), g.clinic), s=data, start=start, end=end, **_pn_words())


@bp.get("/antenatal/perinatal/<any(stillbirth, newborn):kind>/<int:case_id>")
@clinical_required
def perinatal_case(kind, case_id):
    c = _pn_case(kind, case_id)
    p = _patient(c["case"]["patient_id"])
    return render_template("perinatal_case.html", p=p, c=c, kind=kind, **_pn_words())


@bp.post("/antenatal/perinatal/<any(stillbirth, newborn):kind>/<int:case_id>/review")
@clinical_required
def perinatal_review(kind, case_id):
    _pn_case(kind, case_id)
    f = request.form
    return _pn_do(lambda: PNR.add_review(get_db(), g.clinic, g.user, f.get("summary") or "", f.get("timing") or "", f.get("icd_pm") or "",
                                         f.get("maternal") or "", f.get("avoidable") or "", {k: f.get(k) or "" for k in ("delay_seeking", "delay_reaching", "delay_receiving")},
                                         birth_id=case_id if kind == "stillbirth" else None, death_id=case_id if kind == "newborn" else None,
                                         reviewed_on=(f.get("reviewed_on") or "").strip() or None, factors=f.get("factors") or ""),
                  "The review is recorded.", url_for("maternity.perinatal_case", kind=kind, case_id=case_id))


@bp.post("/antenatal/perinatal/review/<int:review_id>/strike")
@clinical_required
def perinatal_strike(review_id):
    back = _pn_back(review_id)
    return _pn_do(lambda: PNR.strike_review(get_db(), g.clinic, g.user, review_id, request.form.get("reason")), "The review is struck out.", back)


@bp.post("/antenatal/perinatal/review/<int:review_id>/action")
@clinical_required
def perinatal_action(review_id):
    back = _pn_back(review_id)
    f = request.form
    return _pn_do(lambda: PNR.add_action(get_db(), g.clinic, g.user, review_id, f.get("action") or "", f.get("owner") or "", (f.get("due_on") or "").strip()),
                  "The action is added.", back)


@bp.post("/antenatal/perinatal/action/<int:action_id>/close")
@clinical_required
def perinatal_close(action_id):
    row = get_db().execute("SELECT review_id FROM perinatal_review_actions WHERE id = ? AND clinic_id = ?", (action_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    back = url_for("maternity.perinatal_board") if request.form.get("back") == "list" else _pn_back(row["review_id"])
    return _pn_do(lambda: PNR.close_action(get_db(), g.clinic, g.user, action_id, request.form.get("status") or ""), "The action is closed.", back)


# ------------------------------------------------------------------------------------------------------------------- 0.155 postpartum haemorrhage
def _pph_words():
    from .services import pph as PPH
    return {"pph_methods": PPH.METHODS, "pph_triggers": PPH.TRIGGERS, "pph_elements": PPH.ELEMENTS, "pph_outcomes": PPH.OUTCOMES, "pph_core": PPH.CORE,
            "strike_reasons": M.STRIKE_REASONS}


def _pph_back(table, row_id):
    col = "delivery_id"
    row = get_db().execute(f"SELECT {col} FROM {table} WHERE id = ? AND clinic_id = ?", (row_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return url_for("maternity.pph_delivery", delivery_id=row[col])


@bp.get("/antenatal/pph")
@clinical_required
def pph_board():
    from .services import pph as PPH
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = PPH.report(get_db(), g.clinic, start, end)
    except M.MaternityError as exc:
        flash(str(exc), "error")
    return render_template("pph_board.html", rows=PPH.board(get_db(), g.clinic), r=data, start=start, end=end, **_pph_words())


@bp.get("/antenatal/pph/delivery/<int:delivery_id>")
@clinical_required
def pph_delivery(delivery_id):
    from .services import pph as PPH
    try:
        c = PPH.for_delivery(get_db(), g.clinic, delivery_id)
    except M.MaternityError:
        abort(404)
    p = _patient(c["delivery"]["patient_id"])
    return render_template("pph_delivery.html", p=p, c=c, **_pph_words())


@bp.post("/antenatal/pph/delivery/<int:delivery_id>/loss")
@clinical_required
def pph_loss(delivery_id):
    from .services import pph as PPH
    if not get_db().execute("SELECT 1 FROM deliveries WHERE id = ? AND clinic_id = ?", (delivery_id, g.clinic["id"])).fetchone():
        abort(404)
    f = request.form
    return _do(lambda: PPH.record_loss(get_db(), g.clinic, g.user, delivery_id, _whole(f.get("loss_ml"), -1), f.get("method") or "", f.get("abnormal") == "1",
                                       (f.get("taken_at") or "").strip() or None),
               "The blood loss is recorded.", url_for("maternity.pph_delivery", delivery_id=delivery_id))


@bp.post("/antenatal/pph/delivery/<int:delivery_id>/judgement")
@clinical_required
def pph_judgement(delivery_id):
    from .services import pph as PPH
    if not get_db().execute("SELECT 1 FROM deliveries WHERE id = ? AND clinic_id = ?", (delivery_id, g.clinic["id"])).fetchone():
        abort(404)
    return _do(lambda: PPH.open_on_judgement(get_db(), g.clinic, g.user, delivery_id, (request.form.get("at") or "").strip() or None),
               "The haemorrhage is recorded. Start the bundle.", url_for("maternity.pph_delivery", delivery_id=delivery_id))


@bp.post("/antenatal/pph/<int:eid>/give/<element>")
@clinical_required
def pph_give(eid, element):
    from .services import pph as PPH
    back = _pph_back("pph_episodes", eid)
    return _do(lambda: PPH.give(get_db(), g.clinic, g.user, eid, element, (request.form.get("at") or "").strip() or None), "The time is recorded.", back)


@bp.post("/antenatal/pph/<int:eid>/close")
@clinical_required
def pph_close(eid):
    from .services import pph as PPH
    back = _pph_back("pph_episodes", eid)
    f = request.form
    return _do(lambda: PPH.close(get_db(), g.clinic, g.user, eid, f.get("outcome") or "", _whole(f.get("final_loss_ml"), -1), (f.get("at") or "").strip() or None),
               "The haemorrhage record is closed.", back)


@bp.post("/antenatal/pph/<int:eid>/strike")
@clinical_required
def pph_strike(eid):
    from .services import pph as PPH
    back = _pph_back("pph_episodes", eid)
    return _do(lambda: PPH.strike(get_db(), g.clinic, g.user, eid, request.form.get("reason")), "The haemorrhage record is struck out.", back)


@bp.post("/antenatal/pph/loss/<int:reading_id>/strike")
@clinical_required
def pph_loss_strike(reading_id):
    from .services import pph as PPH
    back = _pph_back("pph_losses", reading_id)
    return _do(lambda: PPH.strike_loss(get_db(), g.clinic, g.user, reading_id, request.form.get("reason")), "The reading is struck out.", back)


# ------------------------------------------------------------------------------------------------------------------- 0.157 kangaroo mother care
@bp.get("/antenatal/kmc")
@clinical_required
def kmc_board():
    from .services import kmc as KMC
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = KMC.report(get_db(), g.clinic, start, end)
    except M.MaternityError as exc:
        flash(str(exc), "error")
    return render_template("kmc_board.html", rows=KMC.board(get_db(), g.clinic), r=data, start=start, end=end, carers=KMC.CARERS)


@bp.get("/antenatal/kmc/baby/<int:birth_id>")
@clinical_required
def kmc_baby(birth_id):
    from .services import kmc as KMC
    try:
        c = KMC.for_baby(get_db(), g.clinic, birth_id)
    except M.MaternityError:
        abort(404)
    p = _patient(c["baby"]["patient_id"])
    return render_template("kmc_baby.html", p=p, c=c, carers=KMC.CARERS, strike_reasons=M.STRIKE_REASONS)


@bp.post("/antenatal/kmc/baby/<int:birth_id>/start")
@clinical_required
def kmc_start(birth_id):
    from .services import kmc as KMC
    try:
        KMC.for_baby(get_db(), g.clinic, birth_id)
    except M.MaternityError:
        abort(404)
    f = request.form
    return _do(lambda: KMC.start(get_db(), g.clinic, g.user, birth_id, f.get("carer") or "", (f.get("at") or "").strip() or None),
               "Kangaroo care has started.", url_for("maternity.kmc_baby", birth_id=birth_id))


def _kmc_back(session_id):
    row = get_db().execute("SELECT birth_id FROM kmc_sessions WHERE id = ? AND clinic_id = ?", (session_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return url_for("maternity.kmc_baby", birth_id=row["birth_id"])


@bp.post("/antenatal/kmc/spell/<int:session_id>/end")
@clinical_required
def kmc_end(session_id):
    from .services import kmc as KMC
    back = _kmc_back(session_id)
    return _do(lambda: KMC.end(get_db(), g.clinic, g.user, session_id, (request.form.get("at") or "").strip() or None), "Kangaroo care has ended.", back)


@bp.post("/antenatal/kmc/spell/<int:session_id>/strike")
@clinical_required
def kmc_strike(session_id):
    from .services import kmc as KMC
    back = _kmc_back(session_id)
    return _do(lambda: KMC.strike(get_db(), g.clinic, g.user, session_id, request.form.get("reason")), "The spell of care is struck out.", back)


# ------------------------------------------------------------------------------------------------------------------- 0.158 treatment for wasting
def _ws_words():
    from .services import wasting as WS
    return {"ws_oedema": WS.OEDEMA, "ws_categories": WS.CATEGORIES, "ws_care": WS.CARE, "ws_outcomes": WS.OUTCOMES, "strike_reasons": M.STRIKE_REASONS}


def _ws_measures(f):
    return (_whole(f.get("muac_mm"), -1), (f.get("whz") or "").strip() or None, f.get("oedema") or "", _whole(f.get("weight_g"), -1),
            _whole(f.get("rutf"), 0))


@bp.get("/child-welfare/wasting")
@clinical_required
def wasting_board():
    from .services import wasting as WS
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = WS.report(get_db(), g.clinic, start, end)
    except M.MaternityError as exc:
        flash(str(exc), "error")
    return render_template("wasting_board.html", rows=WS.board(get_db(), g.clinic), r=data, start=start, end=end, **_ws_words())


@bp.get("/child-welfare/wasting/patient/<int:pid>")
@clinical_required
def wasting_patient(pid):
    from .services import wasting as WS
    p = _patient(pid)
    from .services.timeutil import now_local
    return render_template("wasting_patient.html", p=p, w=WS.for_patient(get_db(), g.clinic, pid), today=now_local(g.clinic["timezone"]).date().isoformat(),
                           **_ws_words())


@bp.post("/child-welfare/wasting/patient/<int:pid>")
@clinical_required
def wasting_open(pid):
    from .services import wasting as WS
    _patient(pid)
    f = request.form
    muac, whz, oedema, weight, rutf = _ws_measures(f)
    return _do(lambda: WS.open_case(get_db(), g.clinic, g.user, pid, muac, whz, oedema, weight, f.get("care") or "", rutf, (f.get("seen_on") or "").strip() or None),
               "The case is opened.", url_for("maternity.wasting_patient", pid=pid))


def _ws_back(table, row_id):
    sql = ("SELECT c.patient_id FROM wasting_visits v JOIN wasting_cases c ON c.id = v.case_id AND c.clinic_id = v.clinic_id WHERE v.id = ? AND v.clinic_id = ?"
           if table == "visit" else "SELECT patient_id FROM wasting_cases WHERE id = ? AND clinic_id = ?")
    row = get_db().execute(sql, (row_id, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return url_for("maternity.wasting_patient", pid=row["patient_id"])


@bp.post("/child-welfare/wasting/case/<int:case_id>/visit")
@clinical_required
def wasting_visit(case_id):
    from .services import wasting as WS
    back = _ws_back("case", case_id)
    f = request.form
    muac, whz, oedema, weight, rutf = _ws_measures(f)
    return _do(lambda: WS.add_visit(get_db(), g.clinic, g.user, case_id, muac, whz, oedema, weight, rutf, (f.get("seen_on") or "").strip() or None),
               "The visit is recorded.", back)


@bp.post("/child-welfare/wasting/case/<int:case_id>/close")
@clinical_required
def wasting_close(case_id):
    from .services import wasting as WS
    back = _ws_back("case", case_id)
    f = request.form
    return _do(lambda: WS.close(get_db(), g.clinic, g.user, case_id, f.get("outcome") or "", (f.get("closed_on") or "").strip() or None), "The case is closed.", back)


@bp.post("/child-welfare/wasting/case/<int:case_id>/strike")
@clinical_required
def wasting_strike(case_id):
    from .services import wasting as WS
    back = _ws_back("case", case_id)
    return _do(lambda: WS.strike_case(get_db(), g.clinic, g.user, case_id, request.form.get("reason")), "The case is struck out.", back)


@bp.post("/child-welfare/wasting/visit/<int:visit_id>/strike")
@clinical_required
def wasting_visit_strike(visit_id):
    from .services import wasting as WS
    back = _ws_back("visit", visit_id)
    return _do(lambda: WS.strike_visit(get_db(), g.clinic, g.user, visit_id, request.form.get("reason")), "The visit is struck out.", back)
