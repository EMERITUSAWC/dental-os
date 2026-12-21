"""The month's hospital figures (version 0.211).

A hospital reports once a month to its board, its owner and often the health authority. This page puts the month's figures from the reports
already kept on one printable page, so nobody copies them by hand: bed occupancy and length of stay (0.204), the emergency department (0.86),
theatre (0.87), medicines reconciliation (0.203) and the turnaround of lab tests and imaging exams (0.208, 0.209). It stores nothing and adds
no rule: each figure is the one its own report gives for the same days. Lab and imaging times are kept in UTC, so their month is a UTC month."""
import calendar
from datetime import date

from . import bedstats as BS, emergency as ED, medrec as MR, theatre as TH, turnaround as TA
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
            "turnaround": TA.report(db, clinic, start, end)}
