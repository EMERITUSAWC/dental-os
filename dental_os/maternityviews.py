"""Antenatal care screens (version 0.115): the antenatal list (every pregnancy going on) and one woman's pregnancy page, where a pregnancy is booked,
contacts are recorded and struck out, and a pregnancy is ended. Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .safeurl import local_path
from .services import childwelfare as CW, familyplanning as FP, iptp as IPTP, maternity as M, mchreport as MCH, mews as MEWS, newborn as NB, patients as P, postnatal as PN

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


# ----------------------------------------------------------------------------------------------------------------------------- IPTp-SP (0.132)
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


# ------------------------------------------------------------------------------------------------------------------- 0.134 maternity early warning score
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
