"""The month's hospital figures (version 0.211).

A hospital reports once a month to its board, its owner and often the health authority. This page puts the month's figures from the reports
already kept on one printable page, so nobody copies them by hand: bed occupancy and length of stay (0.204), the emergency department (0.86),
theatre (0.87), medicines reconciliation (0.203) and the turnaround of lab tests and imaging exams (0.208, 0.209). It stores nothing and adds
no rule: each figure is the one its own report gives for the same days. Lab and imaging times are kept in UTC, so their month is a UTC month.
Since 0.213 the same figures can be downloaded as a spreadsheet (as_csv), one figure a row, to copy into a return such as the district's.
Every cell is a number or a fixed label: nothing typed by staff and nothing about a person goes in it.
Since 0.216 the month also shows the births report (0.116): deliveries, babies born alive and stillborn, caesareans, blood loss of 500 ml or more,
low birth weight and a low five-minute Apgar score, with the same rules as the births page.
Since 0.217 twelve months can be laid side by side (year): the main figures of each month, from the same figures, so a board can see the trend,
and the whole twelve months as one spreadsheet (one figure a row, the month in its own column)."""
import calendar
import csv
import io
from datetime import date

from . import bedstats as BS, emergency as ED, medrec as MR, theatre as TH, turnaround as TA
from .maternity import births_report
from .timeutil import now_local


class MonthError(Exception):
    pass


def _month(text):
    if not isinstance(text, str) or len(text) != 7 or text[4] != "-" or not (text[:4] + text[5:]).isascii() \
            or not (text[:4] + text[5:]).isdigit():
        raise MonthError("Give the month as 2026-12.")
    year, month = int(text[:4]), int(text[5:])
    if not 1 <= month <= 12 or year < 2000:
        raise MonthError("Give the month as 2026-12.")
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def figures(db, clinic, month, now=None):
    first, last = _month(month)
    start, end = first.isoformat(), last.isoformat()
    now = now or now_local(clinic["timezone"])
    prev = date(first.year - (first.month == 1), 12 if first.month == 1 else first.month - 1, 1)
    nxt = date(first.year + (first.month == 12), 1 if first.month == 12 else first.month + 1, 1)
    return {"month": month, "start": start, "end": end, "previous": prev.strftime("%Y-%m"), "next": nxt.strftime("%Y-%m"),
            "beds": BS.report(db, clinic, start, end, now=now), "ed": ED.report(db, clinic, start, end),
            "theatre": TH.report(db, clinic, start, end), "medrec": MR.report(db, clinic, start, end),
            "turnaround": TA.report(db, clinic, start, end), "births": births_report(db, clinic, start, end)}


def _row(section, measure, value):
    return (section, measure, "" if value is None else value)


def rows(f):
    """The month's figures as (section, figure, value) rows, in the order of the page. A figure with nothing to count is blank."""
    b, e, t, m = f["beds"], f["ed"], f["theatre"], f["medrec"]
    out = [_row("beds", "days_counted", b["days"]), _row("beds", "available_bed_days", b["total"]["available"]),
           _row("beds", "occupied_bed_days", b["total"]["occupied"]), _row("beds", "occupancy_percent", b["total"]["share"]),
           _row("beds", "stays_begun", b["admissions"]), _row("beds", "stays_ended", b["discharges"]), _row("beds", "deaths", b["deaths"]),
           _row("beds", "length_of_stay_mean_days", b["los_mean"]), _row("beds", "length_of_stay_median_days", b["los_median"]),
           _row("emergency", "arrivals", e["arrivals"]), _row("emergency", "seen_in_target_percent", e["seen_in_target_pct"]),
           _row("emergency", "finished_within_4h_percent", e["within_4h_pct"]), _row("emergency", "left_without_being_seen", e["left_unseen"]),
           _row("emergency", "admitted", e["admitted"]),
           _row("theatre", "booked", t["booked"]), _row("theatre", "done", t["done"]), _row("theatre", "cancelled", t["cancelled"]),
           _row("theatre", "on_time_percent", t["on_time_pct"]), _row("theatre", "overrun_percent", t["overrun_pct"]),
           _row("medicines_reconciliation", "inpatient_stays", m["stays"]), _row("medicines_reconciliation", "finished", m["done"]),
           _row("medicines_reconciliation", "finished_in_time", m["in_time"]), _row("medicines_reconciliation", "hours_allowed", m["hours"])]
    n = f["births"]
    out += [_row("births", "deliveries", n["deliveries"]), _row("births", "babies", n["babies"]), _row("births", "live_births", n["live"]),
            _row("births", "stillbirths", n["stillbirths"]), _row("births", "caesareans", n["caesareans"]), _row("births", "caesarean_percent", n["caesarean_pct"]),
            _row("births", "blood_loss_500ml_or_more", n["pph"]), _row("births", "low_birth_weight", n["low_weight"]),
            _row("births", "low_apgar_5_minutes", n["low_apgar"])]
    for kind in ("lab", "imaging"):
        a = f["turnaround"][kind]["all"]
        whole = a["steps"][-1]
        out += [_row(kind, "orders", a["orders"]), _row(kind, "checked", a["checked"]), _row(kind, "cancelled", a["cancelled"]),
                _row(kind, "order_to_checked_median_minutes", whole["median"]), _row(kind, "order_to_checked_p90_minutes", whole["p90"]),
                _row(kind, "with_target", a["with_target"]), _row(kind, "in_target", a["in_target"])]
    return out


def as_csv(f):
    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow(("month", "section", "figure", "value"))
    for section, measure, value in rows(f):
        out.writerow((f["month"], section, measure, value))
    return buf.getvalue()


YEAR_MONTHS = 12
YEAR_FIGURES = (("beds", "occupancy_percent"), ("beds", "stays_begun"), ("beds", "deaths"), ("beds", "length_of_stay_median_days"),
                ("emergency", "arrivals"), ("emergency", "finished_within_4h_percent"), ("theatre", "done"), ("theatre", "on_time_percent"),
                ("births", "deliveries"), ("births", "caesarean_percent"), ("lab", "order_to_checked_median_minutes"),
                ("imaging", "order_to_checked_median_minutes"))

YEAR_WORDS = {("beds", "occupancy_percent"): "Bed occupancy", ("beds", "stays_begun"): "Stays begun", ("beds", "deaths"): "Deaths in a stay",
              ("beds", "length_of_stay_median_days"): "Median length of stay (days)", ("emergency", "arrivals"): "Emergency arrivals",
              ("emergency", "finished_within_4h_percent"): "Emergency finished within four hours", ("theatre", "done"): "Theatre cases done",
              ("theatre", "on_time_percent"): "Theatre started on time", ("births", "deliveries"): "Deliveries",
              ("births", "caesarean_percent"): "Caesarean share", ("lab", "order_to_checked_median_minutes"): "Lab: median minutes to a checked result",
              ("imaging", "order_to_checked_median_minutes"): "Imaging: median minutes to a checked report"}


def year(db, clinic, last_month, now=None):
    """The twelve months up to and including `last_month` (YYYY-MM), oldest first: each month's figures and its main figures by name."""
    first, _ = _month(last_month)
    now = now or now_local(clinic["timezone"])
    months = []
    y, m = first.year, first.month
    for _ in range(YEAR_MONTHS):
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    out = []
    for month in reversed(months):
        if int(month[:4]) < 2000:
            continue
        f = figures(db, clinic, month, now=now)
        values = {(sec, name): ("" if value is None else value) for sec, name, value in rows(f)}
        out.append({"month": month, "figures": f, "main": [values[k] for k in YEAR_FIGURES]})
    nxt = date(first.year + (first.month == 12), 1 if first.month == 12 else first.month + 1, 1).strftime("%Y-%m")
    prev = date(first.year - 1, first.month, 1).strftime("%Y-%m") if first.year > 2000 else None
    return {"last": last_month, "months": out, "names": YEAR_FIGURES, "next": nxt, "previous": prev}


def year_csv(result):
    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow(("month", "section", "figure", "value"))
    for row in result["months"]:
        for section, measure, value in rows(row["figures"]):
            out.writerow((row["month"], section, measure, value))
    return buf.getvalue()
