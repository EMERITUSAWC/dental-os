"""Pharmacy month report (version 0.88): for each medicine taken from stock, what was there, what came in, what was used, wasted or corrected,
what is left, and the value of waste and of stock that has expired. It reads the stock ledger only and changes nothing, so it always
adds up: opening + received + used + wasted + corrected = closing."""
import re
from datetime import date

from . import pharm as PH, stock as ST
from .timeutil import now_local

KINDS = ("receive", "use", "waste")


class ReportError(Exception):
    pass


def month_of(clinic, text=None):
    """A 'YYYY-MM' string: the one given, or the clinic's current month."""
    if not text:
        return now_local(clinic["timezone"]).strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text):
        raise ReportError("Pick a month like 2026-11.")
    return text


def _bounds(month):
    y, m = int(month[:4]), int(month[5:])
    start = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1)
    return start.isoformat(), end.isoformat()


def report(db, clinic, month):
    cid = clinic["id"]
    start, end = _bounds(month)
    today = now_local(clinic["timezone"]).date().isoformat()
    rows, seen = [], set()
    for l in PH.links(db, cid):
        if l["stock_item_id"] in seen:
            continue
        seen.add(l["stock_item_id"])
        iid = l["stock_item_id"]
        q = lambda sql, *a: db.execute(sql, (cid, iid) + a).fetchone()[0] or 0
        opening = q("SELECT SUM(qty) FROM stock_moves WHERE clinic_id=? AND item_id=? AND moved_on < ?", start)
        by = {k: q("SELECT SUM(qty) FROM stock_moves WHERE clinic_id=? AND item_id=? AND moved_on >= ? AND moved_on < ? AND kind = ?", start, end, k) for k in KINDS}
        corrected = q("SELECT SUM(qty) FROM stock_moves WHERE clinic_id=? AND item_id=? AND moved_on >= ? AND moved_on < ? AND kind IN ('adjust','count')", start, end)
        waste_value = -q("SELECT SUM(qty * unit_cost_p) FROM stock_moves WHERE clinic_id=? AND item_id=? AND moved_on >= ? AND moved_on < ? AND kind = 'waste'", start, end)
        received_value = q("SELECT SUM(qty * unit_cost_p) FROM stock_moves WHERE clinic_id=? AND item_id=? AND moved_on >= ? AND moved_on < ? AND kind = 'receive'", start, end)
        closing = opening + by["receive"] + by["use"] + by["waste"] + corrected
        expired_value = sum(b["qty"] * b["cost_p"] for b in ST.batches(db, cid, iid) if b["expires_on"] and b["expires_on"] < today)
        rows.append({"item_id": iid, "name": l["drug_name"] + (f" {l['strength']}" if l["strength"] else ""), "stock_name": l["stock_name"], "opening": opening,
                     "received": by["receive"], "used": -by["use"], "wasted": -by["waste"], "corrected": corrected, "closing": closing,
                     "received_value_p": received_value, "waste_value_p": waste_value, "expired_value_p": expired_value})
    totals = {k: sum(r[k] for r in rows) for k in ("received_value_p", "waste_value_p", "expired_value_p")}
    return {"month": month, "start": start, "end": end, "rows": rows, "totals": totals}


def csv_rows(db, clinic, month):
    def safe(v):
        if isinstance(v, int):
            return v
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    rep = report(db, clinic, month)
    out = [["Month", "Medicine", "Stock item", "Opening", "Received", "Used", "Wasted", "Corrected", "Closing", "Received value (minor units)",
            "Waste value (minor units)", "Expired stock value (minor units)"]]
    for r in rep["rows"]:
        out.append([safe(x) for x in (month, r["name"], r["stock_name"], r["opening"], r["received"], r["used"], r["wasted"], r["corrected"], r["closing"],
                                      r["received_value_p"], r["waste_value_p"], r["expired_value_p"])])
    return out
