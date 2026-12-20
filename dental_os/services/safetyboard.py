"""Ward safety board: one line per person in a bed, with where each safety check stands (version 0.163).

The checks built from 0.154 to 0.162 each have their own board. A ward team needs the whole picture for the people in its beds at a glance, as
in a ward safety huddle. Here, for one ward or every ward, each person in a bed has a cell for each check: the latest NEWS2 score and level, an
open sepsis screen, the VTE assessment, the pressure ulcer risk, the falls assessment and falls this stay, the 'MUST' nutrition risk and the 4AT
delirium screen. A check is marked missing only where it is due for the person's age: VTE and sepsis from 16 (NICE NG89, NG253), pressure
ulcers and 'MUST' from 18 (NICE CG179, CG32), falls and delirium from 65 (NICE NG249, CG103). Each cell has a tone: missing or high risk is
marked red, medium amber. The board counts, for the ward, how many are missing each check. It reads only; nothing is stored."""
from .timeutil import now_local, parse_date

CHECKS = {"news": "NEWS2", "sepsis": "Sepsis", "vte": "VTE", "pressure": "Pressure ulcers", "falls": "Falls", "nutrition": "Nutrition", "delirium": "Delirium"}
DUE_FROM = {"news": 16, "vte": 16, "pressure": 18, "nutrition": 18, "falls": 65, "delirium": 65}
PRESSURE_WORDS = {"none": "Not at risk", "at_risk": "At risk", "high": "High risk"}
MUST_WORDS = {"low": "Low risk", "medium": "Medium risk", "high": "High risk"}
DELIRIUM_WORDS = {"unlikely": "4AT 0", "impairment": "4AT 1 to 3", "delirium": "4AT 4 or more"}
CELL_WORDS = {k: k for k in ("No readings", "Screen open", "No open screen", "Risk increased", "Risk not increased", "Not assessed", "Assessed",
                               "Not screened", "Delirium", "Not delirium")}
NEWS_WORDS = {"low": "Low", "low_medium": "Low to medium", "medium": "Medium", "high": "High"}


def _age(dob, on):
    if not dob:
        return None
    born = parse_date(dob)
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _one(db, sql, args):
    return db.execute(sql, args).fetchone()


def _missing(age, key):
    return age is not None and age >= DUE_FROM[key]


def cells(db, cid, visit_id, age):
    """The cell for each check on one stay: text, tone (ok, warn, bad or none) and whether the check is missing where due."""
    out = {}
    o = _one(db, """SELECT news_score, news_level, taken_at FROM nursing_observations WHERE clinic_id = ? AND visit_id = ? AND void_reason = ''
                    ORDER BY taken_at DESC, id DESC LIMIT 1""", (cid, visit_id))
    if o:
        out["news"] = {"text": f"{o['news_score']}", "word": NEWS_WORDS[o["news_level"]], "tone": {"high": "bad", "medium": "warn", "low_medium": "warn"}.get(o["news_level"], "ok"),
                       "missing": False, "at": o["taken_at"]}
    else:
        out["news"] = {"text": "", "word": "No readings", "tone": "bad" if _missing(age, "news") else "none", "missing": _missing(age, "news"), "at": None}
    s = _one(db, "SELECT band, screened_at FROM sepsis_screens WHERE clinic_id = ? AND visit_id = ? AND closed_at IS NULL ORDER BY screened_at DESC, id DESC LIMIT 1",
             (cid, visit_id))
    out["sepsis"] = ({"text": "", "word": "Screen open", "tone": "bad" if s["band"] in ("high", "moderate") else "warn", "missing": False, "at": s["screened_at"]}
                     if s else {"text": "", "word": "No open screen", "tone": "none", "missing": False, "at": None})
    v = _one(db, "SELECT vte_risk, assessed_at FROM vte_assessments WHERE clinic_id = ? AND visit_id = ? ORDER BY assessed_at DESC, id DESC LIMIT 1",
             (cid, visit_id))
    out["vte"] = ({"text": "", "word": "Risk increased" if v["vte_risk"] == "increased" else "Risk not increased",
                   "tone": "warn" if v["vte_risk"] == "increased" else "ok", "missing": False, "at": v["assessed_at"]} if v else
                  {"text": "", "word": "Not assessed", "tone": "bad" if _missing(age, "vte") else "none", "missing": _missing(age, "vte"), "at": None})
    p = _one(db, "SELECT risk, assessed_at FROM pressure_assessments WHERE clinic_id = ? AND visit_id = ? ORDER BY assessed_at DESC, id DESC LIMIT 1",
             (cid, visit_id))
    out["pressure"] = ({"text": "", "word": PRESSURE_WORDS[p["risk"]], "tone": {"high": "bad", "at_risk": "warn"}.get(p["risk"], "ok"), "missing": False,
                        "at": p["assessed_at"]} if p else
                       {"text": "", "word": "Not assessed", "tone": "bad" if _missing(age, "pressure") else "none", "missing": _missing(age, "pressure"), "at": None})
    fa = _one(db, "SELECT assessed_at FROM falls_assessments WHERE clinic_id = ? AND visit_id = ? ORDER BY assessed_at DESC, id DESC LIMIT 1", (cid, visit_id))
    falls = _one(db, "SELECT COUNT(*) FROM inpatient_falls WHERE clinic_id = ? AND visit_id = ?", (cid, visit_id))[0]
    if fa:
        out["falls"] = {"text": str(falls) if falls else "", "word": "Assessed", "tone": "warn" if falls else "ok", "missing": False, "at": fa["assessed_at"]}
    else:
        out["falls"] = {"text": str(falls) if falls else "", "word": "Not assessed", "tone": "bad" if _missing(age, "falls") or falls else "none",
                        "missing": _missing(age, "falls"), "at": None}
    n = _one(db, "SELECT risk, screened_at FROM nutrition_screens WHERE clinic_id = ? AND visit_id = ? ORDER BY screened_at DESC, id DESC LIMIT 1",
             (cid, visit_id))
    out["nutrition"] = ({"text": "", "word": MUST_WORDS[n["risk"]], "tone": {"high": "bad", "medium": "warn"}.get(n["risk"], "ok"), "missing": False,
                         "at": n["screened_at"]} if n else
                        {"text": "", "word": "Not screened", "tone": "bad" if _missing(age, "nutrition") else "none", "missing": _missing(age, "nutrition"), "at": None})
    d = _one(db, "SELECT band, outcome, screened_at FROM delirium_screens WHERE clinic_id = ? AND visit_id = ? ORDER BY screened_at DESC, id DESC LIMIT 1",
             (cid, visit_id))
    if d:
        word = "Delirium" if d["outcome"] == "delirium" else "Not delirium" if d["outcome"] == "no_delirium" else DELIRIUM_WORDS[d["band"]]
        tone = "bad" if d["outcome"] == "delirium" or (d["band"] == "delirium" and not d["outcome"]) else "warn" if d["band"] == "impairment" else "ok"
        out["delirium"] = {"text": "", "word": word, "tone": tone, "missing": False, "at": d["screened_at"]}
    else:
        out["delirium"] = {"text": "", "word": "Not screened", "tone": "bad" if _missing(age, "delirium") else "none", "missing": _missing(age, "delirium"), "at": None}
    return out


def board(db, clinic, ward_id=None, now=None):
    """The wards (or one ward) with one row per person in a bed, and for each ward how many are missing each check."""
    cid = clinic["id"]
    now = now or now_local(clinic["timezone"])
    wards = db.execute("SELECT * FROM wards WHERE clinic_id = ? AND active = 1" + (" AND id = ?" if ward_id is not None else "") + " ORDER BY name, id",
                       (cid, ward_id) if ward_id is not None else (cid,)).fetchall()
    out = []
    for w in wards:
        rows = []
        for r in db.execute("""SELECT b.label AS bed, v.id AS visit_id, v.patient_id, v.arrived_at, v.visit_type, p.first_name, p.last_name, p.dob
                               FROM bed_stays s JOIN beds b ON b.id = s.bed_id AND b.clinic_id = s.clinic_id
                               JOIN visits v ON v.id = s.visit_id AND v.clinic_id = s.clinic_id
                               JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                               WHERE s.clinic_id = ? AND b.ward_id = ? AND s.ended_at IS NULL AND v.status = 'in' ORDER BY b.label, b.id""", (cid, w["id"])):
            age = _age(r["dob"], now.date())
            rows.append(dict(r, age=age, cells=cells(db, cid, r["visit_id"], age)))
        missing = {k: sum(1 for row in rows if row["cells"][k]["missing"]) for k in CHECKS}
        out.append({"ward": dict(w), "rows": rows, "missing": missing})
    return out
