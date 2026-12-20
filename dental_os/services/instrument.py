"""Analyser result files (version 0.80).

A lab analyser or middleware exports a CSV: one row per sample and test. This reads it, shows what would happen, and on
confirmation records only the rows that are safe. A row is never guessed: the sample must match an order of this clinic, the test must be
on that order, the specimen must be collected, the value must be valid, quality control must not hold the test, and nothing already on
file is overwritten (a wrong result is fixed with a correction, which keeps the history)."""
import csv
import io
import os

from . import audit, lis as L, lisqc

MAX_BYTES = 400_000
MAX_ROWS = 5000
DELIMS = (",", ";", "\t")
ALIASES = {
    "sample": ("sample_id", "sample", "barcode", "order_no", "order", "specimen", "sampleid", "sample id", "accession"),
    "test": ("test_code", "test", "code", "assay", "parameter", "analyte"),
    "value": ("value", "result", "result_value", "reading"),
}
STATES = {
    "ready": "Ready",
    "unknown_sample": "No order has that sample number",
    "unknown_test": "No test has that code",
    "not_on_order": "That test is not on this order",
    "not_collected": "The specimen has not been collected",
    "closed": "The order is already released or cancelled",
    "bad_value": "The value is not valid",
    "already_resulted": "A result is already on file",
    "duplicate": "The same test appears twice in this file",
    "qc_held": "Quality control is holding this test",
}


class ImportError_(Exception):
    pass


def _stamp(clinic):
    return L._stamp(clinic)


def _columns(header):
    names = [h.strip().lower().lstrip("\ufeff") for h in header]
    found = {}
    for key, options in ALIASES.items():
        for o in options:
            if o in names:
                found[key] = names.index(o)
                break
    if len(found) < 3:
        raise ImportError_("The file needs three columns: the sample number, the test code and the value.")
    return found


def _read(text):
    text = text or ""
    if len(text.encode("utf-8", "ignore")) > MAX_BYTES:
        raise ImportError_("That file is too large. Split it into smaller files.")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        raise ImportError_("The file is empty. It needs a header line and at least one result.")
    if len(lines) - 1 > MAX_ROWS:
        raise ImportError_("That file has too many rows. Split it into files of at most 5,000 rows.")
    delim = max(DELIMS, key=lambda d: lines[0].count(d))
    rows = list(csv.reader(lines, delimiter=delim))
    cols = _columns(rows[0])
    return [(r[cols["sample"]].strip() if len(r) > cols["sample"] else "", r[cols["test"]].strip() if len(r) > cols["test"] else "",
             r[cols["value"]].strip() if len(r) > cols["value"] else "") for r in rows[1:]]


def preview(db, clinic, text):
    cid = clinic["id"]
    seen, out, held = set(), [], {}
    for n, (sample, code, value) in enumerate(_read(text), start=2):
        row = {"line": n, "sample": sample[:60], "test": code[:40], "value": value[:60], "state": "ready", "item_id": None}
        order = L.find_by_barcode(db, cid, sample)
        test = db.execute("SELECT * FROM lis_tests WHERE clinic_id = ? AND UPPER(code) = ?", (cid, code.upper())).fetchone() if code else None
        item = db.execute("SELECT * FROM lis_order_items WHERE clinic_id = ? AND order_id = ? AND test_id = ?",
                          (cid, order["id"], test["id"])).fetchone() if order and test else None
        if not order:
            row["state"] = "unknown_sample"
        elif not test:
            row["state"] = "unknown_test"
        elif not item:
            row["state"] = "not_on_order"
        elif order["status"] == "ordered":
            row["state"] = "not_collected"
        elif order["status"] not in ("collected", "resulted"):
            row["state"] = "closed"
        elif (order["id"], test["id"]) in seen:
            row["state"] = "duplicate"
        elif item["result_value"] is not None:
            row["state"] = "already_resulted"
        else:
            try:
                L._clean_value(value, item)
            except L.LisError:
                row["state"] = "bad_value"
            else:
                if test["id"] not in held:
                    held[test["id"]] = lisqc.hold_reason(db, clinic, test["id"])
                row["state"] = "qc_held" if held[test["id"]] else "ready"
        if order and test:
            seen.add((order["id"], test["id"]))
        if row["state"] == "ready":
            row["item_id"] = item["id"]
        out.append(row)
    ready = sum(1 for r in out if r["state"] == "ready")
    return {"rows": out, "ready": ready, "skipped": len(out) - ready, "states": STATES}


def apply(db, clinic, user_id, filename, text):
    pv = preview(db, clinic, text)
    for r in pv["rows"]:
        if r["state"] == "ready":
            L.record_result(db, clinic, user_id, r["item_id"], r["value"])
    name = os.path.basename((filename or "pasted text").replace("\\", "/")).strip()[:100] or "pasted text"
    db.execute("INSERT INTO lis_imports(clinic_id, filename, imported_at, imported_by, rows_total, applied, skipped) VALUES (?,?,?,?,?,?,?)",
               (clinic["id"], name, _stamp(clinic), user_id, len(pv["rows"]), pv["ready"], pv["skipped"]))
    audit.log(db, clinic["id"], user_id, "lis.import", "lis_import", None)
    return {"applied": pv["ready"], "skipped": pv["skipped"], "rows": pv["rows"]}


def recent(db, cid, limit=20):
    return db.execute("SELECT i.*, u.display_name AS by_name FROM lis_imports i LEFT JOIN users u ON u.id = i.imported_by "
                      "WHERE i.clinic_id = ? ORDER BY i.id DESC LIMIT ?", (cid, limit)).fetchall()
