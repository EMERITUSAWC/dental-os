"""The hospital at a glance (version 0.205).

One screen for whoever runs the hospital on the day: the numbers from the boards already kept, each linked to its own page, so that the
place to act is one click away. It stores nothing and adds no rule of its own; every number comes from the board that owns it.

- Beds: the beds in use, how many are taken and free (0.81), and the inpatients still waiting for a bed.
- Emergency department: who is here, who is waiting to be seen, those past the clinic's target for their triage level, and those here
  more than four hours (0.86, 0.107).
- Theatre today: the cases booked for today, in theatre, done and cancelled, and those booked that have not started on time (0.87).
- Going home: inpatients expected to go home today or whose expected day has passed, and those marked ready to leave (0.190).
- Critical lab results still open and those past the clinic's time to pass them on (0.202).
- Medicines reconciliation lists due (0.203) and antibiotic reviews due on the ward (0.200), at the times the clinic sets.
- People in a bed with an open infection alert, and those whose room does not suit the precautions (0.193).
- Since 0.210: last night's bed occupancy (0.204) and the open lab tests and imaging exams past the clinic's turnaround target (0.209).
- Since 0.215: women in labour and those with an alert (0.143), women with a maternity early warning score to act on in the last 24 hours and
  those whose prompt is to contact a clinician (0.141), and children here with readings and those whose flagged readings still need a response
  (0.191)."""
from . import abxreview as AR, dischargeplan as DP, emergency as ED, infection as INF, labcritical as LC, medrec as MR, theatre as TH
from . import bedstats as BS, turnaround as TA, wards as W
from . import childobs as CO, labour as LB, mews as MEWS
from datetime import timedelta

from .timeutil import now_local


def summary(db, clinic, now=None):
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    b = W.board(db, clinic, now=now)
    beds = {"total": sum(w["total"] for w in b["wards"] if w["active"]), "occupied": sum(w["occupied"] for w in b["wards"] if w["active"]),
            "free": sum(w["free"] for w in b["wards"] if w["active"]), "waiting": len(b["waiting"])}
    e = ED.board(db, clinic, now=now)
    ed = {"here": e["total"], "waiting": e["waiting_count"], "over_target": e["over_count"], "over_4h": e["over_4h_count"]}
    t = TH.day(db, clinic, now=now)
    cases = [c for row in t["theatres"] for c in row["cases"]]
    theatre = dict(t["counts"], late=sum(1 for c in cases if c["late"]))
    plans = DP.board(db, clinic, now=now)
    going = {"today": sum(1 for p in plans if p["when"] == "today"), "passed": sum(1 for p in plans if p["when"] == "passed"),
             "ready": sum(1 for p in plans if p["ready_at"])}
    alerts = LC.open_list(db, clinic)
    lab = {"open": len(alerts), "late": sum(1 for a in alerts if a["overdue"])}
    medrec = MR.board(db, clinic, now=now)
    abx = AR.board(db, clinic, now=now)
    iso = INF.board(db, clinic, now=now)
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    night = BS.report(db, clinic, yesterday, yesterday, now=now)["total"]
    late = TA.overdue(db, clinic)
    turnaround = {"lab": sum(1 for r in late if r["kind"] == "lab"), "imaging": sum(1 for r in late if r["kind"] == "imaging"),
                  "targets": len(TA.targets(db, clinic["id"]))}
    labour = LB.board(db, clinic, now=now)
    mews = MEWS.watch(db, clinic, now=now)["rows"]
    children = CO.board(db, clinic, now=now)
    maternity = {"labour": len(labour), "labour_attention": sum(1 for v in labour if v["attention"]), "mews": len(mews),
                 "mews_clinician": sum(1 for r in mews if r["prompts"]["contact"] == "clinician")}
    kids = {"here": len(children), "needs_response": sum(1 for r in children if r["needs_response"])}
    return {"maternity": maternity, "children": kids, "last_night": night["share"], "turnaround": turnaround, "beds": beds, "ed": ed, "theatre": theatre, "going": going, "lab": lab,
            "medrec": {"inpatients": len(medrec), "due": sum(1 for r in medrec if r["due"]), "not_done": sum(1 for r in medrec if r["state"] != "done")},
            "abx": {"on_round": len(abx), "due": sum(1 for r in abx if r["due"])},
            "isolation": {"people": len(iso), "unsuited": sum(1 for r in iso if not r["suitable"])}}
