"""Infection prevention summary by month (version 0.199).

One table for an infection prevention committee: for each month in a range of up to twelve, the new infection alerts (and how many began in
hospital), operations and surgical site infections with the rate per 100 operations, infections linked to lines and catheters with device days
and the rate per 1,000 device days, and hand hygiene opportunities with compliance. Each figure comes from that measure's own report
(versions 0.193 to 0.198), so the numbers match the pages they come from. The range as a whole is given on the last row. A spreadsheet copy
can be downloaded. Nothing is stored and no person is named."""
import csv
import io
from calendar import monthrange
from datetime import date

from . import deviceinfections as DI, handhygiene as HH, infection as I, ssi as SSI

MAX_MONTHS = 12
MONTH_HELP = "Give the months as 2026-12."
COLUMNS = ("alerts", "hospital_onset", "operations", "ssi", "ssi_rate", "line_days", "clabsi", "clabsi_rate", "catheter_days", "cauti",
           "cauti_rate", "hh_opportunities", "hh_compliance")


class SummaryError(Exception):
    pass


def _month(text):
    if not isinstance(text, str):
        raise SummaryError(MONTH_HELP)
    text = text.strip()
    parts = text.split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2 or not all(p.isascii() and p.isdigit() for p in parts):
        raise SummaryError(MONTH_HELP)
    year, month = int(parts[0]), int(parts[1])
    if not 1 <= month <= 12 or year < 1900:
        raise SummaryError(MONTH_HELP)
    return year, month


def _figures(db, clinic, start, end):
    alerts = I.report(db, clinic, start, end)
    ssi = SSI.report(db, clinic, start, end)
    dai = DI.report(db, clinic, start, end)["rows"]
    hh = HH.report(db, clinic, start, end)
    return {"start": start, "end": end, "alerts": alerts["new"], "hospital_onset": alerts["hospital_onset"],
            "operations": ssi["cases"], "ssi": ssi["infections"], "ssi_rate": ssi["rate"],
            "line_days": dai["clabsi"]["device_days"], "clabsi": dai["clabsi"]["infections"], "clabsi_rate": dai["clabsi"]["rate"],
            "catheter_days": dai["cauti"]["device_days"], "cauti": dai["cauti"]["infections"], "cauti_rate": dai["cauti"]["rate"],
            "hh_opportunities": hh["opportunities"], "hh_compliance": hh["compliance"]}


def summary(db, clinic, first, last):
    """Each month from the first to the last (as 2026-01 and 2026-12), and the whole range."""
    y1, m1 = _month(first)
    y2, m2 = _month(last)
    if (y1, m1) > (y2, m2):
        raise SummaryError("The first month comes after the last.")
    count = (y2 - y1) * 12 + (m2 - m1) + 1
    if count > MAX_MONTHS:
        raise SummaryError("Pick twelve months or fewer.")
    months, y, m = [], y1, m1
    for _ in range(count):
        start, end = date(y, m, 1), date(y, m, monthrange(y, m)[1])
        months.append(dict(_figures(db, clinic, start.isoformat(), end.isoformat()), month="%04d-%02d" % (y, m)))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    total = _figures(db, clinic, months[0]["start"], months[-1]["end"])
    return {"first": "%04d-%02d" % (y1, m1), "last": "%04d-%02d" % (y2, m2), "months": months, "total": total}


def as_csv(result):
    """The summary as a spreadsheet: one row per month and a last row for the range. Blank where a rate has nothing to divide by."""
    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow(("month",) + COLUMNS)
    for row in result["months"] + [dict(result["total"], month="all")]:
        out.writerow([row["month"]] + [row[c] for c in COLUMNS])   # csv writes None as an empty cell
    return buf.getvalue()
