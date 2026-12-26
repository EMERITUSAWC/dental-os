"""Moving a clinic's records in from another system (versions 0.48 and 0.49).

A clinic sends one ZIP of CSV files, or a single CSV. Two layouts are read:

  Open Dental   tables exported as they are (patient, provider, procedurecode, procedurelog, appointment, operatory, payment,
                adjustment, recall, commlog), recognised from their column names. Status codes follow Open Dental's own
                documentation: procedurelog.ProcStatus 1 treatment planned, 2 complete, 3 and 4 existing work, 5 referred out,
                6 deleted, 7 condition, 8 inactive plan; appointment.AptStatus 1 scheduled, 2 complete, 3 unscheduled, 4 ASAP,
                5 broken, 6 planned, 7 and 8 patient notes; patient.PatStatus 0 patient, 1 non-patient, 2 inactive, 3 archived,
                4 deleted, 5 deceased, 6 prospective. The text forms that Open Dental's API uses (TP, C, Scheduled ...) are read too.
                Tooth numbers are Universal; durations come from the appointment's time pattern, one character per 5 minutes.
  Our own       files named for what they hold (patients, providers, treatment, appointments, payments, adjustments, balances,
                recalls, notes) with plain column names. This is the layout for Dentrix, other systems and spreadsheets: export
                from the old system, and on the preview screen match any column the system did not recognise.

Nothing is written until a manager has seen the preview. The preview runs the whole import and then undoes it, so the numbers it
shows are exactly what a real run will do. Every record keeps a link to its number in the old system, so the same files (or newer
ones, the night before going live) can be brought in again: what is already here is skipped, only new records are added.

What is never brought across: consent to messages and offers (it must come from the patient, here); card details; deleted records.
Payments are matched to the patient on the payment, not split across a family. Imported money is history: it is entered as it
was, with its own dates, and the books-closed date does not apply to it. No web framework here.

0.91 adds:
  Excel         .xlsx workbooks, each sheet read as one file (named for the sheet). Read with the standard library: the workbook
                is a ZIP of XML parts. Cells formatted as dates become dates. Files that declare a DOCTYPE or entities are refused.
  Open Dental   a copy of Open Dental's own MySQL database (a mysqldump .sql file, or .sql.gz), so nobody has to export table by
  database      table. Only the tables listed above are read; every other table in the copy is passed over.
  Duplicates    a patient who is already here (same first name, last name and date of birth, and no different phone) is linked,
                not added again; later rows (treatment, payments) go on that record. Anything less certain is brought in as a
                new record and listed as a possible duplicate for the merge tool.
  The count     every row read is accounted for: new, already here, matched to an existing record, left out (with the reason)
                or could not be read. "Not accounted for" should always be 0.
  The file      its SHA-256 and size are kept and written to the activity log when it is uploaded, and checked again before
                each preview and import, so a changed file is refused. It is never changed, and it is deleted when the run ends."""
import base64
import binascii
import csv
import datetime
import gzip
import hashlib
import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import audit, identifiers, medical, phone, teeth, vitals as vitals_svc
from .money import currency_digits
from .timeutil import now_local

MAX_BYTES = 100 * 1024 * 1024
KINDS = {"patients": "Patients", "providers": "Dentists and hygienists", "codes": "Treatment list", "chairs": "Chairs (operatories)",
         "treatment": "Treatment, done and planned", "appointments": "Appointments", "payments": "Payments", "adjustments": "Adjustments",
         "balances": "Opening balances", "recalls": "Recalls", "notes": "Notes and contact history", "allergies": "Allergies",
         "diagnoses": "Diagnoses (problem list)", "medicines": "Current medicines",
         "results": "Lab results", "vitals": "Vital signs", "beds": "Wards and beds", "visits": "Visits and ward stays",
         "imaging": "Imaging reports", "covers": "Insurance covers", "claims": "Claims waiting for payment"}
ORDER = ("providers", "chairs", "codes", "patients", "appointments", "treatment", "payments", "adjustments", "balances", "recalls", "notes",
         "allergies", "diagnoses", "medicines", "results", "vitals", "beds", "visits", "imaging", "covers", "claims")

# Plain column names for our own layout, and the other names people use for them.
FIELDS = {
    "patients": {"id": {"id", "patient id", "patient number", "chart number", "chart no", "patnum"},
                 "first_name": {"first name", "firstname", "given name", "forename", "fname"},
                 "last_name": {"last name", "lastname", "surname", "family name", "lname"},
                 "phone": {"phone", "mobile", "mobile phone", "cell", "cell phone", "wirelessphone", "whatsapp"},
                 "phone2": {"home phone", "hmphone", "telephone", "tel"}, "phone3": {"work phone", "wkphone"},
                 "dob": {"dob", "date of birth", "birthdate", "birth date", "born"}, "gender": {"gender", "sex"},
                 "email": {"email", "e mail", "email address"}, "address": {"address", "street", "address1"},
                 "address2": {"address2", "address 2"}, "city": {"city", "town"},
                 "notes": {"notes", "note", "comments"}, "medical_alert": {"medical alert", "medical note", "medurgnote", "alert"},
                 "family_head": {"family head", "guarantor", "guarantor id", "head of household"}, "status": {"status", "patstatus"},
                 "ghana_card": {"ghana card", "ghana card number", "ghanacard", "national id", "nia pin", "ghana card pin"},
                 "nhis": {"nhis", "nhis number", "nhis membership number", "nhia number", "nhis no"}},
    "providers": {"id": {"id", "provider id", "provnum", "provider number"}, "name": {"name", "provider", "dentist", "full name"},
                  "first_name": {"first name", "fname"}, "last_name": {"last name", "lname"}, "abbr": {"abbr", "short name", "initials"},
                  "active": {"active", "is active"}},
    "chairs": {"id": {"id", "chair id", "operatorynum", "op"}, "name": {"name", "chair", "opname", "operatory", "room"}},
    "codes": {"id": {"id", "codenum", "code id"}, "code": {"code", "proccode", "procedure code", "item code"},
              "name": {"name", "description", "descript", "procedure", "treatment"}, "fee": {"fee", "price", "standard fee"}},
    "treatment": {"id": {"id", "procnum", "treatment id", "procedure id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                  "code": {"code", "proccode", "procedure code", "codenum"}, "description": {"description", "descript", "procedure", "treatment"},
                  "tooth": {"tooth", "toothnum", "tooth number"}, "surfaces": {"surfaces", "surface", "surf"},
                  "status": {"status", "procstatus"}, "date": {"date", "procdate", "date done", "service date"},
                  "fee": {"fee", "procfee", "amount", "charge"}, "provider_id": {"provider id", "provnum", "provider", "dentist"},
                  "note": {"note", "notes"}},
    "appointments": {"id": {"id", "aptnum", "appointment id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                     "start": {"start", "aptdatetime", "date and time", "appointment date", "date"}, "time": {"time", "start time"},
                     "minutes": {"minutes", "length", "duration"}, "pattern": {"pattern"}, "status": {"status", "aptstatus"},
                     "provider_id": {"provider id", "provnum", "provider", "dentist"}, "chair": {"chair", "op", "operatory", "room"},
                     "note": {"note", "notes", "procdescript", "reason"}},
    "payments": {"id": {"id", "paynum", "payment id", "receipt"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                 "date": {"date", "paydate", "payment date"}, "amount": {"amount", "payamt", "paid"},
                 "method": {"method", "paytype", "payment type", "how paid"}, "reference": {"reference", "checknum", "cheque number", "ref"},
                 "note": {"note", "paynote", "notes"}},
    "adjustments": {"id": {"id", "adjnum", "adjustment id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                    "date": {"date", "adjdate"}, "amount": {"amount", "adjamt"}, "note": {"note", "adjnote", "reason"}},
    "balances": {"patient_id": {"patient id", "patnum", "patient", "chart number"}, "balance": {"balance", "baltotal", "amount owed", "owes"},
                 "date": {"date", "as of", "balance date"}},
    "recalls": {"id": {"id", "recallnum"}, "patient_id": {"patient id", "patnum", "patient", "chart number"}, "due": {"due", "datedue", "due date"}},
    "notes": {"id": {"id", "commlognum", "note id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
              "date": {"date", "commdatetime", "when"}, "note": {"note", "notes", "text", "summary"}},
    "allergies": {"id": {"id", "allergy id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                  "allergy": {"allergy", "allergen", "substance", "allergic to"}, "reaction": {"reaction", "manifestation"},
                  "criticality": {"criticality", "severity"}},
    "medicines": {"id": {"id", "medication id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                  "medicine": {"medicine", "medication", "drug", "drug name"}, "dose": {"dose", "dosage", "directions", "sig"},
                  "status": {"status"}},
    "results": {"id": {"id", "result id", "observation id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                "code": {"code", "test code", "loinc"}, "name": {"name", "test", "test name"}, "value": {"value", "result"},
                "units": {"units", "unit"}, "ref_range": {"reference range", "range", "normal range"}, "flag": {"flag", "abnormal flag", "interpretation"},
                "status": {"status"}, "observed_at": {"date", "observed", "observed at", "collected", "result date"}},
    "vitals": {"id": {"id", "reading id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
               "taken_at": {"taken at", "date", "when", "taken"}, "bp_systolic": {"systolic", "bp systolic", "systolic bp"},
               "bp_diastolic": {"diastolic", "bp diastolic", "diastolic bp"}, "pulse": {"pulse", "heart rate", "hr"},
               "temperature_c": {"temperature", "temp", "temperature c"}, "spo2": {"spo2", "oxygen saturation", "sats"},
               "resp_rate": {"respiratory rate", "breathing rate", "rr", "resp rate"}, "other": {"other"}},
    "visits": {"id": {"id", "visit id", "encounter id", "admission id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
               "type": {"type", "visit type", "class", "encounter class"}, "status": {"status", "visit status"},
               "start": {"start", "arrived", "admitted", "admission date", "start date", "date"},
               "end": {"end", "left", "discharged", "discharge date", "end date"}, "ward": {"ward", "unit"}, "bed": {"bed", "bed number", "bed label"},
               "triage": {"triage", "triage level", "manchester"}, "outcome": {"outcome", "disposition", "discharge disposition"},
               "reason": {"reason", "complaint", "presenting complaint", "reason for visit"},
               "clinician": {"clinician", "doctor", "consultant", "attending", "provider", "provider id", "practitioner"}},
    "beds": {"id": {"id", "location id", "bed id"}, "ward": {"ward", "ward name", "unit"}, "bed": {"bed", "bed label", "bed number", "bed name"},
             "status": {"status"}},
    "imaging": {"id": {"id", "report id", "imaging id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                "exam": {"exam", "study", "examination", "test"}, "modality": {"modality", "kind", "type"},
                "done_at": {"date", "done", "done at", "study date", "performed", "reported"}, "status": {"status"},
                "report": {"report", "findings", "conclusion", "impression", "result"}},
    "covers": {"id": {"id", "cover id", "coverage id", "policy id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
               "payer": {"payer", "insurer", "insurance", "scheme", "carrier", "carriername", "insurance company"},
               "member_no": {"member number", "member no", "membership number", "nhis number", "policy number", "subscriber id", "subscriberid",
                             "card number", "insurance number"},
               "share": {"share", "coverage", "coverage percent", "percent covered", "payer share", "% covered", "percent", "covered percent"},
               "valid_from": {"valid from", "start", "from", "effective", "effective date", "start date"},
               "valid_to": {"valid to", "end", "to", "expires", "expiry", "expiry date", "end date"},
               "holder": {"holder", "policy holder", "subscriber", "holder name"}, "status": {"status"},
               "annual_max": {"yearly maximum", "annual maximum", "annual max", "annual limit", "yearly limit", "yearly max"},
               "excess": {"excess", "deductible"}, "ortho_max": {"orthodontic limit", "ortho max", "ortho maximum", "orthodontic maximum"},
               "year_start": {"benefit year starts", "year starts", "benefit year start", "year start month"},
               "waiting_from": {"waiting from", "waiting periods from", "waiting start"},
               "waiting": {"waiting periods", "waiting", "waiting months"}, "currency": {"currency"}},
    "claims": {"id": {"id", "claim id", "claim number", "claim no", "claimnum"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
               "payer": {"payer", "insurer", "insurance", "scheme", "carrier", "carriername", "insurance company"},
               "sent_on": {"sent", "sent on", "date sent", "datesent", "submitted", "date submitted", "submitted on", "claim date"},
               "claimed": {"claimed", "amount claimed", "claim amount", "claimfee", "total", "total claimed", "fee billed"},
               "expected": {"expected", "amount expected", "insest", "insurance estimate", "estimate", "approved", "amount approved"},
               "paid": {"paid", "amount paid", "paid so far", "inspayamt", "received", "amount received"},
               "status": {"status", "claim status", "claimstatus"}, "reference": {"reference", "payer reference", "payer ref", "claim reference", "claimidentifier"},
               "treatment": {"treatment", "treatment ids", "procedures", "procedure ids", "lines", "procnums"}, "currency": {"currency"}},
    "diagnoses": {"id": {"id", "condition id", "diagnosis id"}, "patient_id": {"patient id", "patnum", "patient", "chart number"},
                 "code": {"code", "icd10", "icd 10", "icd-10", "icd code", "diagnosis code"}, "title": {"title", "diagnosis", "description", "name"},
                 "onset": {"onset", "onset date", "start", "since"}, "status": {"status", "clinical status"},
                 "resolved_on": {"resolved on", "resolved", "abatement", "end date"}},
}
NEEDED = {"patients": ("id", "first_name", "last_name"), "providers": ("id",), "chairs": ("id", "name"), "codes": ("id", "code"),
          "treatment": ("patient_id", "status"), "appointments": ("patient_id", "start"), "payments": ("patient_id", "amount", "date"),
          "adjustments": ("patient_id", "amount", "date"), "balances": ("patient_id", "balance"), "recalls": ("patient_id", "due"),
          "notes": ("patient_id", "note"), "allergies": ("patient_id", "allergy"), "diagnoses": ("patient_id", "code"), "medicines": ("patient_id", "medicine"), "results": ("patient_id", "code", "value"), "vitals": ("patient_id", "taken_at"),
          "visits": ("patient_id", "start"), "imaging": ("patient_id", "report"), "beds": ("ward",),
          "claims": ("patient_id", "payer", "claimed"), "covers": ("patient_id", "payer")}

# Open Dental tables, recognised by two of their columns, and the kind each becomes.
OPEN_DENTAL = [({"patnum", "lname", "fname"}, "patients"), ({"provnum", "abbr"}, "providers"), ({"codenum", "proccode"}, "codes"),
               ({"procnum", "procstatus"}, "treatment"), ({"aptnum", "aptstatus"}, "appointments"), ({"operatorynum", "opname"}, "chairs"),
               ({"paynum", "payamt"}, "payments"), ({"adjnum", "adjamt"}, "adjustments"), ({"recallnum", "datedue"}, "recalls"),
               ({"commlognum", "note"}, "notes")]
FILE_NAMES = {"patient": "patients", "patients": "patients", "provider": "providers", "providers": "providers", "dentists": "providers",
              "staff": "providers", "practitioner": "providers", "practitioners": "providers",
              "chairs": "chairs", "operatory": "chairs", "codes": "codes", "procedurecode": "codes", "treatment": "treatment",
              "procedures": "treatment", "procedurelog": "treatment", "appointments": "appointments", "appointment": "appointments",
              "payments": "payments", "payment": "payments", "adjustments": "adjustments", "adjustment": "adjustments",
              "balances": "balances", "recalls": "recalls", "recall": "recalls", "notes": "notes", "commlog": "notes",
              "allergies": "allergies", "allergy": "allergies", "allergyintolerance": "allergies", "problems": "diagnoses",
              "conditions": "diagnoses", "condition": "diagnoses", "diagnoses": "diagnoses",
              "medicines": "medicines", "medications": "medicines", "medicationstatement": "medicines",
              "medicationrequest": "medicines", "results": "results", "labresults": "results", "observation": "results",
              "vitals": "vitals", "vitalsigns": "vitals", "visits": "visits", "visit": "visits", "encounters": "visits",
              "encounter": "visits", "admissions": "visits", "imaging": "imaging", "imagingreports": "imaging", "radiology": "imaging",
              "diagnosticreport": "imaging", "beds": "beds", "wards": "beds", "wardsandbeds": "beds", "location": "beds", "locations": "beds",
              "claims": "claims", "claim": "claims", "openclaims": "claims", "insuranceclaims": "claims", "claimswaiting": "claims",
              "covers": "covers", "cover": "covers", "coverage": "covers", "coverages": "covers", "insurance": "covers", "policies": "covers"}

OD_PROC = {"1": "planned", "2": "done", "3": "existing", "4": "existing", "5": "referred", "6": "deleted", "7": "condition", "8": "planned",
           "tp": "planned", "c": "done", "ec": "existing", "eo": "existing", "r": "referred", "d": "deleted", "cn": "condition", "tpi": "planned"}
TREAT_STATUS = {"done": "done", "complete": "done", "completed": "done", "planned": "planned", "plan": "planned", "treatment plan": "planned",
                "to do": "planned"}
OD_APT = {"1": "scheduled", "2": "complete", "3": "unscheduled", "4": "asap", "5": "broken", "6": "planned", "7": None, "8": None,
          "scheduled": "scheduled", "complete": "complete", "unschedlist": "unscheduled", "asap": "asap", "broken": "broken",
          "planned": "planned", "ptnote": None, "ptnotecompleted": None, "completed": "complete", "attended": "complete",
          "missed": "broken", "no show": "broken", "cancelled": "broken", "unscheduled": "unscheduled", "waiting list": "asap"}
OD_PAT = {"0": "active", "1": "active", "2": "archived", "3": "archived", "4": None, "5": "archived", "6": "active",
          "patient": "active", "nonpatient": "active", "inactive": "archived", "archived": "archived", "deleted": None,
          "deceased": "archived", "prospective": "active", "active": "active"}
METHOD_WORDS = [("mobile_money", ("momo", "mobile", "mtn", "vodafone", "telecel", "airtel", "mpesa", "m-pesa")),
                ("card", ("card", "visa", "master", "credit", "debit", "pos")),
                ("bank_transfer", ("bank", "transfer", "cheque", "check", "eft", "ach", "wire")),
                ("insurance", ("insur", "claim", "nhis")), ("cash", ("cash",))]
OLD_SOURCE = "Old system (move-in)"     # 0.232: lab results brought in are history from here
PROBLEM_CAP = 2000          # lines kept in the error report; the count of all of them is always kept
OD_TABLES = {"patient", "provider", "procedurecode", "procedurelog", "appointment", "operatory", "payment", "adjustment", "recall", "commlog"}
DATE_FORMATS = set(range(14, 23)) | set(range(27, 37)) | set(range(45, 48)) | set(range(50, 59))   # Excel's built-in date formats
SURFACE = {"B": "B", "F": "B", "V": "B", "M": "M", "O": "O", "I": "I", "D": "D", "L": "L"}


class MigrateError(ValueError):
    pass


# --------------------------------------------------------------------------------------------------------- reading files
def _norm(h):
    return re.sub(r"\s+", " ", re.sub(r"[_\-]+", " ", (h or "").replace("﻿", "").strip().lower()))


def _read_csv(text):
    text = text.lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    return (rows[0], rows[1:]) if rows else ([], [])


def _decode(raw):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise MigrateError("A file could not be read as text.")


def _unzip_limit(z, info, budget):
    """Read one member of a ZIP, counting it against what may be unpacked in all."""
    budget[0] += info.file_size
    if budget[0] > MAX_BYTES * 3:
        raise MigrateError("The files in that ZIP are too large once unpacked.")
    return z.read(info)


def files_in(name, data):
    """[(file name, header, rows)] from a ZIP, a single CSV, an Excel workbook or an Open Dental database copy."""
    if len(data) > MAX_BYTES:
        raise MigrateError("That file is bigger than 100 MB. Split it, or use the command line import.")
    out = []
    low = name.lower()
    if low.endswith((".ndjson", ".jsonl")):
        out.extend(_fhir([(Path(name).name, _decode(data))]))
    elif low.endswith((".sql", ".sql.gz")) or data[:2] == b"\x1f\x8b":
        out.extend(_sql_dump(_gunzip(data) if data[:2] == b"\x1f\x8b" else data, Path(name).name))
    elif low.endswith((".zip", ".xlsx")) or data[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise MigrateError("That ZIP file is damaged.")
        if "xl/workbook.xml" in z.namelist():
            out.extend(_xlsx(z, Path(name).name))
        else:
            budget = [0]
            bulk = []
            for info in z.infolist():
                member = info.filename.lower()
                if info.is_dir() or "__macosx" in member:
                    continue
                if member.endswith((".csv", ".txt", ".tsv")):
                    header, rows = _read_csv(_decode(_unzip_limit(z, info, budget)))
                    out.append((Path(info.filename).name, header, rows))
                elif member.endswith(".xlsx"):
                    try:
                        inner = zipfile.ZipFile(io.BytesIO(_unzip_limit(z, info, budget)))
                    except zipfile.BadZipFile:
                        raise MigrateError("An Excel file in that ZIP is damaged.")
                    out.extend(_xlsx(inner, Path(info.filename).name))
                elif member.endswith(".sql"):
                    out.extend(_sql_dump(_unzip_limit(z, info, budget), Path(info.filename).name))
                elif member.endswith((".ndjson", ".jsonl")):
                    bulk.append((Path(info.filename).name, _decode(_unzip_limit(z, info, budget))))
            if bulk:
                out.extend(_fhir(bulk))
    else:
        header, rows = _read_csv(_decode(data))
        out.append((Path(name).name, header, rows))
    if not out:
        raise MigrateError("No CSV files were found.")
    return out


# ------------------------------------------------------------------------------------------------------ Excel workbooks
_X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_XR = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _xml(z, part, budget):
    try:
        info = z.getinfo(part)
    except KeyError:
        return None
    raw = _unzip_limit(z, info, budget)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:            # no entity tricks: a real workbook never needs them
        raise MigrateError("That Excel file could not be read.")
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        raise MigrateError("That Excel file could not be read.")


def _col(ref):
    n = 0
    for ch in re.match(r"[A-Z]*", ref or "").group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _date_style(code):
    """'date', 'time' or None for a custom number format."""
    code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", (code or "").lower())
    if "y" in code or "d" in code:
        return "date"
    return "time" if "h" in code else None


def _serial(value, kind, base):
    try:
        f = float(value)
    except ValueError:
        return value
    days, minutes = divmod(int(round(f * 1440)), 1440)                  # whole minutes first, so 23:59:59.9 becomes midnight of the next day
    hhmm = f"{minutes // 60:02d}:{minutes % 60:02d}"
    if kind == "time" or days == 0:
        return hhmm
    day = (base + datetime.timedelta(days=days)).isoformat()
    return f"{day} {hhmm}" if minutes else day


def _number(v):
    try:
        f = float(v)
    except ValueError:
        return v
    return str(int(f)) if f.is_integer() and abs(f) < 1e15 else v


def _xlsx(z, book):
    """One (name, header, rows) for each sheet that has anything in it."""
    budget = [0]
    wb = _xml(z, "xl/workbook.xml", budget)
    if wb is None:
        raise MigrateError("That Excel file could not be read.")
    pr = wb.find(_X + "workbookPr")
    base = datetime.date(1904, 1, 1) if pr is not None and pr.get("date1904") in ("1", "true") else datetime.date(1899, 12, 30)
    rels = _xml(z, "xl/_rels/workbook.xml.rels", budget)
    targets = {r.get("Id"): r.get("Target") for r in (rels if rels is not None else [])}
    shared = []
    sst = _xml(z, "xl/sharedStrings.xml", budget)
    for si in (sst if sst is not None else []):
        parts = [t.text or "" for t in si.findall(_X + "t")] + [t.text or "" for r in si.findall(_X + "r") for t in r.findall(_X + "t")]
        shared.append("".join(parts))
    styles, custom = [], {}
    st = _xml(z, "xl/styles.xml", budget)
    if st is not None:
        for nf in st.iter(_X + "numFmt"):
            custom[int(nf.get("numFmtId", "0"))] = _date_style(nf.get("formatCode"))
        xfs = st.find(_X + "cellXfs")
        for xf in (xfs if xfs is not None else []):
            fid = int(xf.get("numFmtId", "0"))
            styles.append("date" if fid in DATE_FORMATS else custom.get(fid))
    stem = Path(book).stem
    sheets = wb.find(_X + "sheets")
    out = []
    for sh in (sheets if sheets is not None else []):
        target = targets.get(sh.get(_XR + "id")) or ""
        part = target.lstrip("/") if target.startswith("/") else "xl/" + target
        data = _xml(z, part, budget)
        if data is None:
            continue
        rows, first = [], None
        for row in data.iter(_X + "row"):
            r = int(row.get("r") or (len(rows) + (first or 1)))
            if first is None:
                first = r
            while len(rows) < r - first:
                rows.append([])
            cells = []
            for c in row.findall(_X + "c"):
                i = _col(c.get("r")) if c.get("r") else len(cells)
                while len(cells) < i:
                    cells.append("")
                t, v = c.get("t"), c.find(_X + "v")
                v = v.text if v is not None and v.text is not None else ""
                if t == "s":
                    v = shared[int(v)] if v.isdigit() and int(v) < len(shared) else ""
                elif t == "inlineStr":
                    v = "".join(x.text or "" for x in c.iter(_X + "t"))
                elif t == "b":
                    v = "TRUE" if v == "1" else "FALSE"
                elif t == "e":
                    v = ""
                elif t in (None, "n") and v:
                    s = int(c.get("s", "0"))
                    kind = styles[s] if s < len(styles) else None
                    v = _serial(v, kind, base) if kind else _number(v)
                cells.append(v)
            rows.append(cells)
        if rows and any(x.strip() for x in rows[0]):
            out.append((f"{sh.get('name')} ({stem})", rows[0], rows[1:]))
    return out


# ---------------------------------------------------------------------------------------- an Open Dental database copy
_SQL_TOKEN = re.compile(r"""'(?:[^'\\]|\\.|'')*'|"(?:[^"\\]|\\.)*"|[(),;]|[^\s(),;'"]+|\s+""", re.S)
_SQL_ESC = {"0": "\0", "n": "\n", "r": "\r", "t": "\t", "Z": "\x1a", "b": "\b"}
_INSERT = re.compile(r"INSERT\s+(?:IGNORE\s+)?INTO\s+`?(\w+)`?\s*(?:\(([^)]*)\))?\s*VALUES\s*", re.I)


def _gunzip(data):
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
            out = g.read(MAX_BYTES * 3 + 1)
    except (OSError, EOFError):
        raise MigrateError("That compressed file is damaged.")
    if len(out) > MAX_BYTES * 3:
        raise MigrateError("The files in that ZIP are too large once unpacked.")
    return out


def _sql_value(tok):
    if tok[0] in "'\"":
        return re.sub(r"\\(.)|''", lambda m: _SQL_ESC.get(m.group(1), m.group(1)) if m.group(1) is not None else "'", tok[1:-1], flags=re.S)
    return "" if tok.upper() == "NULL" else tok


def _sql_rows(text, pos):
    """The rows of one INSERT, from just after VALUES to its semicolon. Returns (rows, where the statement ended)."""
    rows, row, depth, want = [], None, 0, pos
    for m in _SQL_TOKEN.finditer(text, pos):
        if m.start() != want:
            raise MigrateError("The database copy could not be read.")
        want = m.end()
        tok = m.group(0)
        if tok.isspace():
            continue
        if tok == "(":
            if depth:
                raise MigrateError("The database copy could not be read.")
            depth, row = 1, []
        elif tok == ")":
            if not depth:
                raise MigrateError("The database copy could not be read.")
            depth = 0
            rows.append(row)
        elif tok == ",":
            continue
        elif tok == ";":
            if depth:
                raise MigrateError("The database copy could not be read.")
            return rows, m.end()
        elif depth:
            if tok.lower().startswith("_binary") or tok.lower().startswith("_utf8"):
                continue
            row.append(_sql_value(tok))
        else:
            raise MigrateError("The database copy could not be read.")
    raise MigrateError("The database copy stops part way through.")


def _sql_dump(raw, label):
    """Open Dental's own tables from a mysqldump copy of its database. Other tables are passed over."""
    text = _decode(raw)
    columns = {}
    for m in re.finditer(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?(\w+)`?\s*\((.*?)\n\)", text, re.S | re.I):
        if m.group(1).lower() in OD_TABLES:
            columns[m.group(1).lower()] = re.findall(r"^\s*`(\w+)`", m.group(2), re.M)
    found, pos = {}, 0
    while True:
        m = _INSERT.search(text, pos)
        if not m:
            break
        rows, pos = _sql_rows(text, m.end())
        table = m.group(1).lower()
        if table not in OD_TABLES:
            continue
        if m.group(2):
            columns.setdefault(table, [c.strip().strip("`") for c in m.group(2).split(",")])
        found.setdefault(table, []).extend(rows)
    out = []
    for table in sorted(set(found) | set(columns)):
        if columns.get(table):
            out.append((f"{table} ({label})", columns[table], found.get(table, [])))
    if not out:
        raise MigrateError("No Open Dental tables were found in that database copy.")
    return out


# ------------------------------------------------------------------------------------------------- FHIR bulk export (0.230)
# A FHIR R4 bulk data export is one NDJSON file for each kind of resource: one JSON resource on each line. Patient, AllergyIntolerance
# and Condition are read; each becomes a table in our own layout, so the preview, the links to the old system's numbers and the
# matching to people already here work as for any other file. Any other kind of resource is listed as a file that was not read.
FHIR_TABLES = {
    "Patient": ("patients.fhir", ["id", "first_name", "last_name", "dob", "gender", "phone", "phone2", "email", "address", "city", "status",
                                  "ghana_card", "nhis"]),
    "AllergyIntolerance": ("allergies.fhir", ["id", "patient_id", "allergy", "reaction", "criticality"]),
    "Condition": ("diagnoses.fhir", ["id", "patient_id", "code", "title", "onset", "status", "resolved_on"]),
    "MedicationStatement": ("medicines.fhir", ["id", "patient_id", "medicine", "dose", "status"]),
    "MedicationRequest": ("medicines.fhir", ["id", "patient_id", "medicine", "dose", "status"]),
    "Observation": ("results.fhir", ["id", "patient_id", "code", "name", "value", "units", "ref_range", "flag", "status", "observed_at"]),
    "DiagnosticReport": ("imaging reports.fhir", ["id", "patient_id", "exam", "modality", "done_at", "status", "report"]),
    "Encounter": ("visits.fhir", ["id", "patient_id", "type", "status", "start", "end", "ward", "bed", "triage", "outcome", "reason", "clinician"]),
    "Practitioner": ("staff.fhir", ["id", "first_name", "last_name", "active"]),
    "Appointment": ("appointments.fhir", ["id", "patient_id", "start", "time", "minutes", "pattern", "status", "provider_id", "chair", "note"]),
    "Coverage": ("covers.fhir", ["id", "patient_id", "payer", "member_no", "share", "valid_from", "valid_to", "holder", "status", "excess", "currency"]),
    "Claim": ("claims.fhir", ["id", "patient_id", "payer", "sent_on", "claimed", "expected", "paid", "status", "reference", "treatment", "currency"]),
}
# 0.239: what a claim's status says, from a claims file or FHIR (hl7.org/fhir/R4/claim.html and codesystem-remittance-outcome.html,
# read 26 December 2026). Open Dental's letters: U unsent, H hold, W waiting to send, I hold until the first payer pays, S sent, R received.
CLAIM_OPEN = {"", "sent", "s", "submitted", "waiting", "pending", "awaiting payment", "open", "active", "queued", "partial", "partly paid",
              "partially paid", "part paid"}
CLAIM_LEFT = {"paid": "Claims already paid in full", "r": "Claims already paid in full", "received": "Claims already paid in full",
              "closed": "Claims already paid in full", "settled": "Claims already paid in full",
              "complete": "Claims the payer has already answered in full",
              "u": "Claims never sent to the payer", "unsent": "Claims never sent to the payer", "draft": "Claims never sent to the payer",
              "w": "Claims never sent to the payer", "h": "Claims never sent to the payer", "i": "Claims never sent to the payer",
              "hold": "Claims never sent to the payer", "waiting to send": "Claims never sent to the payer",
              "rejected": "Claims rejected, cancelled or entered in error", "denied": "Claims rejected, cancelled or entered in error",
              "error": "Claims rejected, cancelled or entered in error", "cancelled": "Claims rejected, cancelled or entered in error",
              "canceled": "Claims rejected, cancelled or entered in error", "entered-in-error": "Claims rejected, cancelled or entered in error",
              "preauthorization": "Pre-authorisations and estimates, not claims", "predetermination": "Pre-authorisations and estimates, not claims"}
# 0.240: a cover's status (hl7.org/fhir/R4/coverage.html, read 26 December 2026), and the copay type that gives the person's own share
# (CodeSystem coverage-copay-type, valueset-coverage-copay-type.html, read the same day).
# 0.242: what a FHIR appointment's status becomes here (AppointmentStatus, hl7.org/fhir/R4/valueset-appointmentstatus.html, read
# 26 December 2026). Cancelled and entered in error are left out and counted.
FHIR_APT = {"booked": "scheduled", "arrived": "scheduled", "checked-in": "scheduled", "fulfilled": "complete", "noshow": "broken",
            "waitlist": "asap", "pending": "unscheduled", "proposed": "unscheduled"}
FHIR_APT_LEFT = {"cancelled": "Appointments cancelled in the old system", "entered-in-error": "Appointments entered in error"}
COVER_OPEN = {"", "active", "current", "in force", "valid", "yes"}
COVER_LEFT = {"cancelled": "Covers ended, cancelled or entered in error", "canceled": "Covers ended, cancelled or entered in error",
              "entered-in-error": "Covers ended, cancelled or entered in error", "ended": "Covers ended, cancelled or entered in error",
              "inactive": "Covers ended, cancelled or entered in error", "expired": "Covers ended, cancelled or entered in error",
              "draft": "Covers not yet in force", "selfpay": "Covers paid by the person themselves"}
COPAY_TYPES = "http://terminology.hl7.org/CodeSystem/coverage-copay-type"
CLAIM_NOTE = "From the old system: sent there and still waiting for payment."
VITALS_HEADER = ["id", "patient_id", "taken_at", "bp_systolic", "bp_diastolic", "pulse", "temperature_c", "spo2", "resp_rate", "other"]
# The LOINC codes of the FHIR vital signs profile (hl7.org/fhir/observation-vitalsigns.html, read 21 December 2026). Oxygen saturation
# 2708-6 replaces 59408-5; both are read. Height, weight, head circumference and BMI have no place on the vitals record.
VITAL_LOINC = {"8480-6": "bp_systolic", "8462-4": "bp_diastolic", "8867-4": "pulse", "8310-5": "temperature_c", "2708-6": "spo2",
               "59408-5": "spo2", "9279-1": "resp_rate"}
VITAL_NO_PLACE = {"8302-2", "9843-4", "29463-7", "39156-5"}
# 0.234: visits. The Encounter class codes are the v3 ActEncounterCode value set (terminology.hl7.org, read 24 December 2026); the outcome
# codes are the discharge-disposition code system. Plain files may use the words instead. PRENC (pre-admission) is a visit still to come.
VISIT_CLASS = {"amb": "outpatient", "ambulatory": "outpatient", "outpatient": "outpatient", "opd": "outpatient", "vr": "outpatient",
               "virtual": "outpatient", "hh": "outpatient", "home health": "outpatient", "fld": "outpatient", "field": "outpatient",
               "emer": "emergency", "emergency": "emergency", "ed": "emergency", "a&e": "emergency", "casualty": "emergency",
               "imp": "inpatient", "acute": "inpatient", "nonac": "inpatient", "inpatient": "inpatient", "ipd": "inpatient",
               "admission": "inpatient", "ss": "day_case", "short stay": "day_case", "obsenc": "day_case", "observation": "day_case",
               "day case": "day_case", "day_case": "day_case", "prenc": None, "pre-admission": None}
VISIT_DONE = {"finished", "completed", "complete", "discharged", "done", "left"}
VISIT_OPEN = {"in-progress", "arrived", "triaged", "onleave", "in", "admitted", "current", "here"}
VISIT_OUTCOME = {"home": "home", "alt-home": "home", "other-hcf": "transferred", "hosp": "transferred", "long": "transferred",
                 "psy": "transferred", "rehab": "transferred", "snf": "transferred", "aadvice": "left_against_advice", "exp": "died",
                 "transferred": "transferred", "referred": "referred", "died": "died", "dead": "died", "left against advice": "left_against_advice",
                 "absconded": "left_against_advice", "discharged home": "home", "admitted": "admitted"}
# 0.235: imaging reports. A DiagnosticReport is an imaging one when its category is an imaging section of the v2-0074 diagnostic service
# section codes (terminology.hl7.org, version 5.3.0, read 24 December 2026). Other reports (laboratory ones) are counted, because their
# results come in from the Observations.
IMAGING_SECTION = {"RX": "xray", "XRC": "xray", "CT": "ct", "NMR": "mri", "RUS": "ultrasound", "OUS": "ultrasound", "VUS": "ultrasound",
                   "CUS": "ultrasound", "RAD": "other", "IMG": "other", "NMS": "other"}
IMAGING_WORDS = {"x-ray": "xray", "xray": "xray", "x ray": "xray", "radiograph": "xray", "opg": "opg", "panoramic": "opg", "cbct": "cbct",
                 "cone beam ct": "cbct", "ct": "ct", "cat scan": "ct", "mri": "mri", "ultrasound": "ultrasound", "scan": "other", "other": "other"}
REPORT_CAP = 20000          # characters of a report kept; a longer one is cut and says so
CUT_NOTE = "The rest of this report is in the old system."
OUTCOME_NOT_GIVEN = "From the old system. The outcome was not given there."
ICD10_SYSTEMS = ("http://hl7.org/fhir/sid/icd-10", "http://hl7.org/fhir/sid/icd-10-cm", "http://hl7.org/fhir/sid/icd-10-who")


def _txt(v):
    return v.strip() if isinstance(v, str) else ""


def _concept(c):
    """The words for a CodeableConcept: its text, else the first coding's display."""
    if not isinstance(c, dict):
        return ""
    if _txt(c.get("text")):
        return _txt(c["text"])
    for cd in c.get("coding") or []:
        if isinstance(cd, dict) and _txt(cd.get("display")):
            return _txt(cd["display"])
    return ""


def _ref(r):
    """'Patient/123' (or a full address ending in it) to '123'."""
    ref = _txt(r.get("reference")) if isinstance(r, dict) else ""
    m = re.search(r"(?:^|/)Patient/([A-Za-z0-9\-.]{1,64})$", ref)
    return m.group(1) if m else ""


def _codings(c):
    return [cd for cd in (c.get("coding") or []) if isinstance(cd, dict)] if isinstance(c, dict) else []


def _fhir_patient(r):
    names = [n for n in r.get("name") or [] if isinstance(n, dict)]
    name = next((n for n in names if n.get("use") == "official"), names[0] if names else {})
    given = " ".join(_txt(g) for g in name.get("given") or [] if _txt(g))
    tele = [t for t in r.get("telecom") or [] if isinstance(t, dict)]
    phones = [t for t in tele if t.get("system") == "phone" and _txt(t.get("value"))]
    phones.sort(key=lambda t: 0 if t.get("use") == "mobile" else 1)
    email = next((_txt(t.get("value")) for t in tele if t.get("system") == "email"), "")
    addr = next((a for a in r.get("address") or [] if isinstance(a, dict)), {})
    dead = r.get("deceasedBoolean") is True or bool(r.get("deceasedDateTime"))
    status = "deceased" if dead else ("inactive" if r.get("active") is False else "active")
    numbers = {"ghana_card": "", "nhis": ""}
    for ident in r.get("identifier") or []:
        if not isinstance(ident, dict) or not _txt(ident.get("value")):
            continue
        label = " ".join([_txt(ident.get("system")), _concept(ident.get("type"))] + [_txt(c.get("code")) for c in _codings(ident.get("type"))]).lower()
        kind = "nhis" if ("nhis" in label or "nhia" in label) else "ghana_card" if ("ghana" in label or "nia.gov.gh" in label) else None
        if kind and not numbers[kind]:
            numbers[kind] = _txt(ident["value"])
    return [_txt(r.get("id")), given, _txt(name.get("family")), _txt(r.get("birthDate")), {"male": "Male", "female": "Female"}.get(r.get("gender"), ""),
            _txt(phones[0]["value"]) if phones else "", _txt(phones[1]["value"]) if len(phones) > 1 else "", email,
            ", ".join(_txt(x) for x in addr.get("line") or [] if _txt(x)), _txt(addr.get("city")), status, numbers["ghana_card"], numbers["nhis"]]


def _fhir_allergy(r):
    reactions = []
    for x in r.get("reaction") or []:
        for m in (x.get("manifestation") or []) if isinstance(x, dict) else []:
            words = _concept(m)
            if words and words not in reactions:
                reactions.append(words)
    return [_txt(r.get("id")), _ref(r.get("patient")), _concept(r.get("code")), ", ".join(reactions), _txt(r.get("criticality"))]


def _fhir_condition(r):
    code = next((_txt(cd.get("code")) for cd in _codings(r.get("code")) if cd.get("system") in ICD10_SYSTEMS and _txt(cd.get("code"))), "")
    status = next((_txt(cd.get("code")) for cd in _codings(r.get("clinicalStatus")) if _txt(cd.get("code"))), "")
    return [_txt(r.get("id")), _ref(r.get("subject")), code, _concept(r.get("code")), _txt(r.get("onsetDateTime")), status,
            _txt(r.get("abatementDateTime"))]


def _fhir_medicine(r):
    dose = next((_txt(d.get("text")) for d in (r.get("dosage") or r.get("dosageInstruction") or []) if isinstance(d, dict) and _txt(d.get("text"))), "")
    return [_txt(r.get("id")), _ref(r.get("subject")), _concept(r.get("medicationCodeableConcept")), dose, _txt(r.get("status"))]


def _fhir_observation(r):
    """A laboratory result. Returns None for any other kind of observation (vital signs, social history and so on)."""
    cats = [cd for c in r.get("category") or [] for cd in _codings(c)]
    if not any(cd.get("code") == "laboratory" for cd in cats):
        return None
    codings = _codings(r.get("code"))
    loinc = next((cd for cd in codings if cd.get("system") == "http://loinc.org" and _txt(cd.get("code"))), None)
    first = loinc or next((cd for cd in codings if _txt(cd.get("code"))), {})
    value, units = "", ""
    q = r.get("valueQuantity")
    if isinstance(q, dict) and isinstance(q.get("value"), (int, float)) and not isinstance(q.get("value"), bool):
        value, units = str(q["value"]), _txt(q.get("unit")) or _txt(q.get("code"))
    elif _txt(r.get("valueString")):
        value = _txt(r["valueString"])
    elif isinstance(r.get("valueCodeableConcept"), dict):
        value = _concept(r["valueCodeableConcept"])
    rng = next((x for x in r.get("referenceRange") or [] if isinstance(x, dict)), {})
    low, high = rng.get("low") if isinstance(rng.get("low"), dict) else {}, rng.get("high") if isinstance(rng.get("high"), dict) else {}
    ref = _txt(rng.get("text")) or (f"{low.get('value', '')}-{high.get('value', '')}" if (low.get("value") is not None or high.get("value") is not None) else "")
    flag = next((_txt(cd.get("code")) for i in r.get("interpretation") or [] for cd in _codings(i) if _txt(cd.get("code"))), "")
    return [_txt(r.get("id")), _ref(r.get("subject")), _txt(first.get("code")), _concept(r.get("code")), value, units, ref, flag,
            _txt(r.get("status")), _txt(r.get("effectiveDateTime")) or _txt(r.get("issued"))]


def _loc_id(ref):
    m = re.search(r"(?:^|/)Location/([A-Za-z0-9\-.]{1,64})$", _txt(ref.get("reference")) if isinstance(ref, dict) else "")
    return m.group(1) if m else ""


def _prac(ref):
    m = re.search(r"(?:^|/)Practitioner/([A-Za-z0-9\-.]{1,64})$", _txt(ref.get("reference")) if isinstance(ref, dict) else "")
    return m.group(1) if m else ""


def _fhir_practitioner(r):
    """0.237: a member of staff, so a visit can name its clinician."""
    names = [n for n in r.get("name") or [] if isinstance(n, dict)]
    name = next((n for n in names if n.get("use") == "official"), names[0] if names else {})
    given = " ".join(_txt(g) for g in name.get("given") or [] if _txt(g))
    return [_txt(r.get("id")), given, _txt(name.get("family")) or _txt(name.get("text")), "false" if r.get("active") is False else ""]


def _fhir_encounter(r, places):
    """One visit. `places` is {Location id: (name, physical type code, part of id)} from the Location resources in the export. The ward
    and bed are taken from the location the person is in now (status active), else the last one listed."""
    cls = r.get("class") if isinstance(r.get("class"), dict) else {}
    period = r.get("period") if isinstance(r.get("period"), dict) else {}
    hosp = r.get("hospitalization") if isinstance(r.get("hospitalization"), dict) else {}
    outcome = next((_txt(cd.get("code")) for cd in _codings(hosp.get("dischargeDisposition")) if _txt(cd.get("code"))), "")
    reason = next((_concept(c) for c in r.get("reasonCode") or [] if _concept(c)), "")
    locs = [x for x in r.get("location") or [] if isinstance(x, dict)]
    now = [x for x in locs if x.get("status") == "active"] or locs[-1:]
    ward = bed = ""
    for x in now:
        lid = _loc_id(x.get("location"))
        name, kind, parent = places.get(lid, ("", "", ""))
        name = name or _txt((x.get("location") or {}).get("display"))
        kind = next((_txt(cd.get("code")) for cd in _codings(x.get("physicalType")) if _txt(cd.get("code"))), "") or kind
        if kind == "bd":
            bed = bed or name
            seen = set()
            while parent and parent not in seen and not ward:
                seen.add(parent)
                pname, pkind, parent2 = places.get(parent, ("", "", ""))
                if pkind == "wa":
                    ward = pname
                parent = parent2
        elif kind == "wa" or (not kind and not ward):
            ward = name
    people = [p for p in r.get("participant") or [] if isinstance(p, dict) and _prac(p.get("individual"))]
    roles = lambda p: {_txt(cd.get("code")) for t in p.get("type") or [] for cd in _codings(t)}                       # noqa: E731
    lead = next((p for p in people if "ATND" in roles(p)), None) or next((p for p in people if "PPRF" in roles(p)), None) or (people[0] if people else None)
    return [_txt(r.get("id")), _ref(r.get("subject")), _txt(cls.get("code")), _txt(r.get("status")), _txt(period.get("start")),
            _txt(period.get("end")), ward, bed, "", outcome, reason, _prac(lead.get("individual")) if lead else ""]


def _fhir_report(r):
    """An imaging report, or None for any other kind of DiagnosticReport. The report is the conclusion and any plain text attached."""
    codes = [_txt(cd.get("code")).upper() for c in r.get("category") or [] for cd in _codings(c)]
    section = next((c for c in codes if c in IMAGING_SECTION), None)
    if not section:
        return None
    parts = [_txt(r.get("conclusion"))]
    for form in r.get("presentedForm") or []:
        if isinstance(form, dict) and _txt(form.get("contentType")).lower().startswith("text/plain") and _txt(form.get("data")):
            try:
                parts.append(base64.b64decode(form["data"], validate=True).decode("utf-8").strip())
            except (binascii.Error, ValueError):
                pass
    report = "\n\n".join(p for p in parts if p)
    return [_txt(r.get("id")), _ref(r.get("subject")), _concept(r.get("code")), IMAGING_SECTION[section],
            _txt(r.get("effectiveDateTime")) or _txt((r.get("effectivePeriod") or {}).get("start") if isinstance(r.get("effectivePeriod"), dict) else "") or _txt(r.get("issued")),
            _txt(r.get("status")), report]


def _fhir_vitals(r):
    """A vital signs observation as one row of readings, or None when it is not one."""
    cats = [cd for c in r.get("category") or [] for cd in _codings(c)]
    if not any(cd.get("code") == "vital-signs" for cd in cats):
        return None
    row = {k: "" for k in VITALS_HEADER}
    row["id"], row["patient_id"] = _txt(r.get("id")), _ref(r.get("subject"))
    row["taken_at"] = _txt(r.get("effectiveDateTime")) or _txt(r.get("issued"))
    if r.get("status") in ("entered-in-error", "cancelled", "registered", "preliminary"):
        row["other"] = "not final"
        return [row[k] for k in VITALS_HEADER]
    parts = [(r.get("code"), r.get("valueQuantity"))] + [(c.get("code"), c.get("valueQuantity")) for c in r.get("component") or [] if isinstance(c, dict)]
    for code, q in parts:
        loinc = next((_txt(cd.get("code")) for cd in _codings(code) if cd.get("system") == "http://loinc.org"), "")
        if not isinstance(q, dict) or not isinstance(q.get("value"), (int, float)) or isinstance(q.get("value"), bool):
            continue
        if loinc in VITAL_LOINC:
            value = q["value"]
            if loinc == "8310-5" and (q.get("code") == "[degF]" or _txt(q.get("unit")).lower() in ("[degf]", "degf", "°f", "f")):
                value = round((value - 32) * 5 / 9, 1)
            row[VITAL_LOINC[loinc]] = str(value)
        elif loinc in VITAL_NO_PLACE:
            row["other"] = "no place"
    return [row[k] for k in VITALS_HEADER]


def _org(ref):
    m = re.search(r"(?:^|/)Organization/([A-Za-z0-9\-.]{1,64})$", _txt(ref.get("reference")) if isinstance(ref, dict) else "")
    return m.group(1) if m else ""


def _claim_ref(ref):
    m = re.search(r"(?:^|/)Claim/([A-Za-z0-9\-.]{1,64})$", _txt(ref.get("reference")) if isinstance(ref, dict) else "")
    return m.group(1) if m else ""


def _amount(m):
    """A Money as (value text, currency), or ('', '')."""
    if not isinstance(m, dict) or not isinstance(m.get("value"), (int, float)) or isinstance(m.get("value"), bool):
        return "", ""
    return str(m["value"]), _txt(m.get("currency")).upper()


def _fhir_appointment(r, places):
    """0.242: one appointment. The person is the Patient participant, the clinician the first Practitioner, the chair or room the
    first Location, by its name. The length is minutesDuration, else the minutes from start to end."""
    acts = [p.get("actor") for p in r.get("participant") or [] if isinstance(p, dict) and isinstance(p.get("actor"), dict)]
    pid = next((_ref(a) for a in acts if _ref(a)), "")
    prac = next((_prac(a) for a in acts if _prac(a)), "")
    room = next((places.get(_loc_id(a), ("",))[0] or _txt(a.get("display")) for a in acts if _loc_id(a)), "")
    minutes = r.get("minutesDuration")
    minutes = str(minutes) if isinstance(minutes, int) and not isinstance(minutes, bool) and minutes > 0 else ""
    start, end = _txt(r.get("start")), _txt(r.get("end"))
    if not minutes and start and end:
        try:
            gap = (datetime.datetime.fromisoformat(end.replace("Z", "+00:00")) - datetime.datetime.fromisoformat(start.replace("Z", "+00:00")))
            minutes = str(int(gap.total_seconds() // 60)) if gap.total_seconds() > 0 else ""
        except (ValueError, TypeError):
            minutes = ""
    kinds = [_concept(c) for c in (r.get("serviceType") or []) if _concept(c)] + ([_concept(r.get("appointmentType"))] if _concept(r.get("appointmentType")) else [])
    note = "; ".join(x for x in [_txt(r.get("description"))] + kinds[:1] if x)
    return [_txt(r.get("id")), pid, start, "", minutes, "", _txt(r.get("status")), prac, room, note]


def _local(v, tz):
    """0.242: an ISO date and time with an offset, as 'YYYY-MM-DD HH:MM' in the clinic's time zone; None when it has no offset or
    cannot be read."""
    v = _txt(v)
    if not re.search(r"T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$", v):
        return None
    try:
        from zoneinfo import ZoneInfo
        when = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
        return when.astimezone(ZoneInfo(tz or "UTC")).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return None


def _fhir_coverage(r, orgs):
    """0.240: one cover. The payer's share is 100 less the person's copay percentage, when the export gives one; else it is left empty."""
    payors = [p for p in r.get("payor") or [] if isinstance(p, dict)]
    person = lambda p: re.search(r"(?:^|/)(Patient|RelatedPerson)/", _txt(p.get("reference")))                       # noqa: E731
    named = [orgs.get(_org(p), "") or _txt(p.get("display")) for p in payors if not person(p)]
    payer = next((n for n in named if n), "")
    status = _txt(r.get("status"))
    if payors and all(person(p) for p in payors) and status in ("", "active"):
        status = "selfpay"
    member = _txt(r.get("subscriberId")) or next((_txt(i.get("value")) for i in r.get("identifier") or [] if isinstance(i, dict) and _txt(i.get("value"))), "")
    share, excess, cur = "", "", ""
    for c in [c for c in r.get("costToBeneficiary") or [] if isinstance(c, dict)]:
        if any(cd.get("code") == "deductible" and cd.get("system") in (None, COPAY_TYPES) for cd in _codings(c.get("type"))):
            excess, cur = _amount(c.get("valueMoney"))                    # 0.241: the excess the person pays first
        q = c.get("valueQuantity")
        if any(cd.get("code") == "copaypct" and cd.get("system") in (None, COPAY_TYPES) for cd in _codings(c.get("type"))) and isinstance(q, dict) \
                and isinstance(q.get("value"), (int, float)) and not isinstance(q.get("value"), bool) and q["value"] == int(q["value"]) \
                and 0 <= q["value"] <= 100:
            share = str(100 - int(q["value"]))
    period = r.get("period") if isinstance(r.get("period"), dict) else {}
    sub = r.get("subscriber") if isinstance(r.get("subscriber"), dict) else {}
    return [_txt(r.get("id")), _ref(r.get("beneficiary")), payer, member, share, _txt(period.get("start")), _txt(period.get("end")),
            _txt(sub.get("display")), status, excess, cur]


def _fhir_claim(r, orgs, answers):
    """0.239: one claim. `orgs` is {Organization id: name}; `answers` is {Claim id: ClaimResponse}. The status column says what is
    known: the claim's own use and status first, then the payer's answer (its outcome), else active."""
    cid = _txt(r.get("id"))
    insurer = r.get("insurer") if isinstance(r.get("insurer"), dict) else {}
    payer = orgs.get(_org(insurer), "") or _txt(insurer.get("display"))
    total, cur = _amount(r.get("total"))
    if not total:
        nets = [_amount(i.get("net")) for i in r.get("item") or [] if isinstance(i, dict)]
        if nets and all(v for v, _ in nets):
            total, cur = str(sum(float(v) for v, _ in nets)), next((c for _, c in nets if c), "")
    use, status = _txt(r.get("use")), _txt(r.get("status"))
    paid, said = "", status
    if use and use != "claim":
        said = use
    elif status == "active":
        ans = answers.get(cid)
        said = _txt(ans.get("outcome")) if ans else "active"
        if ans and said in ("partial", "queued"):
            paid = _amount(ans.get("payment").get("amount") if isinstance(ans.get("payment"), dict) else None)[0]
    ref = next((_txt(i.get("value")) for i in r.get("identifier") or [] if isinstance(i, dict) and _txt(i.get("value"))), "")
    return [cid, _ref(r.get("patient")), payer, _txt(r.get("created")), total, "", paid, said or "", ref, "", cur]


_FHIR_ROW = {"Practitioner": _fhir_practitioner, "Patient": _fhir_patient, "AllergyIntolerance": _fhir_allergy, "Condition": _fhir_condition, "MedicationStatement": _fhir_medicine,
             "MedicationRequest": _fhir_medicine, "Observation": _fhir_observation,
             "DiagnosticReport": _fhir_report}


def _fhir(parts):
    """[(file name, text)] of NDJSON to tables: one for each kind read, and one listing the kinds that were not read."""
    rows = {k: [] for k in FHIR_TABLES}
    other, vitals = {}, []
    places, live = {}, {}                           # Location resources, read first so a visit can find its ward and bed
    orgs, answers = {}, {}                          # 0.239: payers' names and their answers, read first so a claim can use them
    for name, text in parts:
        for line in text.splitlines():
            try:
                res = json.loads(line) if ('"Location"' in line or '"Organization"' in line or '"ClaimResponse"' in line) else None
            except ValueError:
                res = None
            if isinstance(res, dict) and res.get("resourceType") == "Organization" and _txt(res.get("id")):
                orgs[_txt(res["id"])] = _txt(res.get("name"))
            if isinstance(res, dict) and res.get("resourceType") == "ClaimResponse" and _claim_ref(res.get("request")):
                answers[_claim_ref(res["request"])] = res
            if isinstance(res, dict) and res.get("resourceType") == "Location" and _txt(res.get("id")):
                kind = next((_txt(cd.get("code")) for cd in _codings(res.get("physicalType")) if _txt(cd.get("code"))), "")
                places[_txt(res["id"])] = (_txt(res.get("name")), kind, _loc_id(res.get("partOf")))
                live[_txt(res["id"])] = _txt(res.get("status"))
    for name, text in parts:
        for n, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                res = json.loads(line)
            except ValueError:
                raise MigrateError(f"Line {n} of {name} is not a FHIR resource. Check the export is complete.")
            kind = res.get("resourceType") if isinstance(res, dict) else None
            row = (_fhir_encounter(res, places) if kind == "Encounter" else _fhir_appointment(res, places) if kind == "Appointment"
                   else _fhir_claim(res, orgs, answers) if kind == "Claim"
                   else _fhir_coverage(res, orgs) if kind == "Coverage" else _FHIR_ROW[kind](res)) if kind in rows else None
            vital = _fhir_vitals(res) if kind == "Observation" and row is None else None
            if row is not None:
                rows[kind].append(row)
            elif vital is not None:
                vitals.append(vital)
            elif kind == "Location":
                continue                            # read above, to place visits
            elif kind == "ClaimResponse" and not _claim_ref(res.get("request")):
                other["ClaimResponse (names no claim)"] = other.get("ClaimResponse (names no claim)", 0) + 1
            elif kind in ("Organization", "ClaimResponse"):
                continue                            # read above, for the claims; counted below when no claim used them
            elif kind == "DiagnosticReport":
                other["DiagnosticReport (not imaging: its results come from the Observations)"] = other.get(
                    "DiagnosticReport (not imaging: its results come from the Observations)", 0) + 1
            elif kind == "Observation":
                other["Observation (not a lab result)"] = other.get("Observation (not a lab result)", 0) + 1
            else:
                other[str(kind)] = other.get(str(kind), 0) + 1
    merged = {}
    for k in FHIR_TABLES:
        if rows[k]:
            name, header = FHIR_TABLES[k]
            merged.setdefault(name, (header, []))[1].extend(rows[k])
    out = [(name, header, got) for name, (header, got) in merged.items()]
    if vitals:
        out.append(("vital signs.fhir", VITALS_HEADER, vitals))
    beds = []                                       # 0.236: wards and beds, from the Location resources
    for lid, (lname, lkind, parent) in places.items():
        if lkind == "wa":
            beds.append([lid, lname, "", live[lid]])
        elif lkind == "bd":
            ward, seen = "", set()
            while parent and parent not in seen and not ward:
                seen.add(parent)
                pname, pkind, parent2 = places.get(parent, ("", "", ""))
                ward = pname if pkind == "wa" else ""
                parent = parent2
            beds.append([lid, ward, lname, live[lid]])
        else:
            other["Location (not a ward or bed)"] = other.get("Location (not a ward or bed)", 0) + 1
    if beds:
        out.append(("wards and beds.fhir", ["id", "ward", "bed", "status"], beds))
    claimed = {row[0] for row in rows["Claim"]}
    payers = {row[2] for row in rows["Claim"]} | {row[2] for row in rows["Coverage"]}
    for oid, oname in orgs.items():
        if not oname or oname not in payers:
            other["Organization (not a payer on a claim or cover)"] = other.get("Organization (not a payer on a claim or cover)", 0) + 1
    for ref in answers:
        if ref not in claimed:
            other["ClaimResponse (its claim is not in the export)"] = other.get("ClaimResponse (its claim is not in the export)", 0) + 1
    if other:
        out.append(("other resources.fhir", ["resource type", "count"], [[k, str(v)] for k, v in sorted(other.items())]))
    return out


def detect(file_name, header):
    """(kind, source) for one file: source is 'opendental' or 'plain'. kind is None when it cannot be told."""
    cols = {_norm(h).replace(" ", "") for h in header}
    for need, kind in OPEN_DENTAL:
        if need <= cols:
            return kind, "opendental"
    stem = re.sub(r"[^a-z]", "", Path(file_name).stem.lower())
    for key, kind in FILE_NAMES.items():
        if stem == key or stem.endswith(key) or stem.startswith(key):
            return kind, "plain"
    return None, "plain"


def auto_map(kind, header):
    """{column index: field} from the header."""
    mapping, used = {}, set()
    names = FIELDS.get(kind, {})
    for i, h in enumerate(header):
        n, flat = _norm(h), _norm(h).replace(" ", "")
        for field, aliases in names.items():
            if field in used:
                continue
            if n == field.replace("_", " ") or n in aliases or flat in {a.replace(" ", "") for a in aliases}:
                mapping[i] = field
                used.add(field)
                break
    return mapping


def describe(files, overrides=None):
    """What the preview screen shows for each file before anything runs."""
    overrides = overrides or {}
    out = []
    for idx, (name, header, rows) in enumerate(files):
        o = overrides.get(str(idx), {})
        kind, source = detect(name, header)
        kind = o.get("kind", kind)
        mapping = auto_map(kind, header) if kind else {}
        for col, field in (o.get("map") or {}).items():
            col = int(col)
            mapping = {k: v for k, v in mapping.items() if v != field or not field}
            if field:
                mapping[col] = field
            else:
                mapping.pop(col, None)
        missing = [f for f in NEEDED.get(kind, ())if f not in mapping.values()] if kind else []
        out.append({"index": idx, "name": name, "kind": kind, "source": source, "header": header, "rows": len(rows),
                    "mapping": mapping, "missing": missing, "fields": list(FIELDS.get(kind, {}))})
    return out


# ------------------------------------------------------------------------------------------------------- reading values
def _blank(v):
    v = (v or "").strip()
    return "" if v in ("0001-01-01", "0001-01-01 00:00:00", "1900-01-01", "0000-00-00", "NULL", "null") else v


def _date(v, order):
    v = _blank(v)
    if not v:
        return None
    v = v.replace("T", " ")
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", v)
    try:
        if m:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        parts = re.split(r"[/.\-]", v.split(" ")[0])
        if len(parts) == 3 and all(p.isdigit() for p in parts) and len(parts[2]) == 4:
            a, b, y = int(parts[0]), int(parts[1]), int(parts[2])
            d, mth = (a, b) if order == "DMY" else (b, a)
            return datetime.date(y, mth, d).isoformat()
    except ValueError:
        return None
    return None


def _time(v):
    m = re.search(r"(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp][Mm])?", v or "")
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if m.group(3):
        h = h % 12 + (12 if m.group(3).lower() == "pm" else 0)
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


def _money(v, digits):
    v = re.sub(r"[^\d.,\-()]", "", _blank(v))
    if not v:
        return None
    neg = v.startswith("(") and v.endswith(")") or v.startswith("-")
    v = v.strip("()-")
    if re.fullmatch(r"\d+,\d{1,2}", v):
        v = v.replace(",", ".")
    v = v.replace(",", "")
    try:
        d = Decimal(v)
    except InvalidOperation:
        return None
    minor = int((d * (10 ** digits)).to_integral_value())
    return -minor if neg else minor


def _phone(values, country):
    for v in values:
        v = _blank(v)
        if not v:
            continue
        try:
            return phone.normalise_phone(v, country)
        except ValueError:
            continue
    return ""


def _gender(v):
    v = _blank(v).lower()
    return "Male" if v in ("0", "m", "male", "man", "boy") else "Female" if v in ("1", "f", "female", "woman", "girl") else ""


def _tooth(v, notation):
    v = _blank(v)
    if not v:
        return None
    try:
        return teeth.parse(v, notation)
    except teeth.ToothError:
        return None


def _surfaces(v):
    letters = {SURFACE[c] for c in (_blank(v) or "").upper() if c in SURFACE}
    return "".join(s for s in "MODBLI" if s in letters) or None


def _method(v):
    t = _blank(v).lower()
    for method, words in METHOD_WORDS:
        if any(w in t for w in words):
            return method
    return None


# --------------------------------------------------------------------------------------------------------------- the run
class _Run:
    def __init__(self, db, clinic, user_id, files, overrides, notation):
        self.db, self.clinic, self.user_id = db, clinic, user_id
        self.cid = clinic["id"]
        self.files = files
        self.info = describe(files, overrides)
        self.order = "MDY" if (clinic["country"] or "").upper() in ("US", "CA") else "DMY"
        self.digits = currency_digits(clinic["currency"])
        self.notation = notation
        self.counts = {k: 0 for k in KINDS}
        self.skipped = {}
        self.already = {k: 0 for k in KINDS}
        self.problems = []
        self.no_phone = 0
        self.no_bed = 0                        # 0.234: people still on a ward who came in without a bed
        self.claim_lines_unmatched = 0         # 0.239: treatment named on an old claim that was not found here
        self.cache = {}
        self.kind = None
        self.tally = {k: {"read": 0, "matched": 0, "left_out": {}, "problems": 0} for k in KINDS}
        self.possible = []                     # (new record, record already here) pairs for the merge tool
        self.first_new = db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM patients").fetchone()[0]

    def skip(self, why, n=1):
        self.skipped[why] = self.skipped.get(why, 0) + n
        left = self.tally[self.kind]["left_out"]
        left[why] = left.get(why, 0) + n

    def problem(self, file_name, line, text):
        self.tally[self.kind]["problems"] += 1
        if len(self.problems) < PROBLEM_CAP:
            self.problems.append({"file": file_name, "line": line, "kind": self.kind, "text": text})

    def link(self, kind, source_id):
        if not source_id:
            return None
        key = (kind, source_id)
        if key not in self.cache:
            r = self.db.execute("SELECT new_id FROM migration_links WHERE clinic_id = ? AND kind = ? AND source_id = ?",
                                (self.cid, kind, source_id)).fetchone()
            self.cache[key] = r["new_id"] if r else None
        return self.cache[key]

    def remember(self, kind, source_id, new_id):
        if source_id:
            self.db.execute("INSERT INTO migration_links(clinic_id, kind, source_id, new_id) VALUES (?,?,?,?)", (self.cid, kind, source_id, new_id))
            self.cache[(kind, source_id)] = new_id

    def records(self, kind):
        for f in self.info:
            if f["kind"] != kind or f["missing"]:
                continue
            for line, cells in enumerate(self.files[f["index"]][2], start=2):
                if not any((c or "").strip() for c in cells):
                    continue
                self.tally[kind]["read"] += 1
                yield f, line, {field: (cells[i] if i < len(cells) else "").strip() for i, field in f["mapping"].items()}

    # ----- each kind
    def providers(self):
        for f, line, r in self.records("providers"):
            sid = r.get("id")
            if self.link("providers", sid):
                self.already["providers"] += 1
                continue
            name = r.get("name") or " ".join(x for x in (r.get("first_name"), r.get("last_name")) if x) or r.get("abbr")
            if not name:
                self.problem(f["name"], line, "No name.")
                continue
            same = self.db.execute("SELECT id FROM providers WHERE clinic_id = ? AND LOWER(name) = LOWER(?)", (self.cid, name[:80])).fetchone()
            off = (r.get("active") or "").strip().lower() in ("false", "0", "no", "inactive")                        # 0.237
            pid = same["id"] if same else self.db.execute("INSERT INTO providers(clinic_id, name, active) VALUES (?,?,?)",
                                                          (self.cid, name[:80], 0 if off else 1)).lastrowid
            self.remember("providers", sid, pid)
            self.counts["providers"] += 1

    def chairs(self):
        for f, line, r in self.records("chairs"):
            sid = r.get("id")
            if self.link("chairs", sid):
                self.already["chairs"] += 1
                continue
            name = (r.get("name") or "").strip()[:60] or f"Chair {sid}"
            same = self.db.execute("SELECT id FROM chairs WHERE clinic_id = ? AND LOWER(name) = LOWER(?)", (self.cid, name)).fetchone()
            new = same["id"] if same else self.db.execute("INSERT INTO chairs(clinic_id, name) VALUES (?,?)", (self.cid, name)).lastrowid
            self.remember("chairs", sid, new)
            self.counts["chairs"] += 1

    def codes(self):
        for f, line, r in self.records("codes"):
            sid, code = r.get("id"), (r.get("code") or "").strip()[:20]
            if self.link("codes", sid):
                self.already["codes"] += 1
                continue
            self.remember("codes", sid, self._code(code, r.get("name"), _money(r.get("fee"), self.digits)))
            self.counts["codes"] += 1

    def _code(self, code, name, fee=None):
        code = (code or "").strip()[:20]
        if not code:
            code = "IMP-" + re.sub(r"[^A-Z0-9]", "", (name or "X").upper())[:12]
        row = self.db.execute("SELECT id FROM procedure_codes WHERE clinic_id = ? AND code = ?", (self.cid, code)).fetchone()
        if row:
            return row["id"]
        return self.db.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p) VALUES (?,?,?, 'Imported', ?)",
                               (self.cid, code, ((name or "").strip() or code)[:120], max(fee or 0, 0))).lastrowid

    def patients(self):
        heads = []
        for f, line, r in self.records("patients"):
            sid = r.get("id")
            if self.link("patients", sid):
                self.already["patients"] += 1
                continue
            status = OD_PAT.get((r.get("status") or "").strip().lower(), "active")
            if status is None:
                self.skip("Deleted in the old system")
                continue
            first, last = (r.get("first_name") or "").strip()[:60], (r.get("last_name") or "").strip()[:60]
            if not first or not last:
                self.problem(f["name"], line, "A first name and a last name are both needed.")
                continue
            tel = _phone([r.get("phone"), r.get("phone2"), r.get("phone3")], self.clinic["country"])
            if not tel:
                self.no_phone += 1
            email = (r.get("email") or "").strip().lower()
            if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                email = ""
            address = ", ".join(x for x in (r.get("address"), r.get("address2"), r.get("city")) if x and x.strip())[:300] or None
            dob = _date(r.get("dob"), self.order)
            if dob and (dob > datetime.date.today().isoformat() or dob < "1900-01-01"):
                dob = None
            numbers = {k: identifiers.normalise(r.get(k)) for k in ("ghana_card", "nhis") if r.get(k)}
            owners = {identifiers.find(self.db, self.cid, k, v) for k, v in numbers.items() if v} - {None}
            if owners:                                   # 0.231: a Ghana Card or NHIS number already here decides who this is
                owner = self.db.execute("SELECT id, first_name, last_name FROM patients WHERE id = ?", (min(owners),)).fetchone()
                if len(owners) > 1 or (owner["first_name"].casefold(), owner["last_name"].casefold()) != (first.casefold(), last.casefold()):
                    self.problem(f["name"], line, "This Ghana Card or NHIS number is on a different person already here, so this person was not brought in. Check both records.")
                    continue
                self.remember("patients", sid, owner["id"])
                self.tally["patients"]["matched"] += 1
                continue
            same, maybe = self._match(first, last, dob, tel)
            if same:
                self._alert(same, r.get("medical_alert"))
                self._numbers(same, numbers)
                self.remember("patients", sid, same)
                self.tally["patients"]["matched"] += 1
                continue
            pid = self.db.execute("""INSERT INTO patients(clinic_id, first_name, last_name, dob, gender, phone, email, address, notes, status)
                                     VALUES (?,?,?,?,?,?,?,?,?,?)""",
                                  (self.cid, first, last, dob, _gender(r.get("gender")), tel, email or None, address,
                                   (r.get("notes") or "").strip()[:4000] or None, status)).lastrowid
            self._alert(pid, r.get("medical_alert"))
            self._numbers(pid, numbers)
            for other in maybe:
                if len(self.possible) < PROBLEM_CAP:
                    self.possible.append({"new": pid, "here": other, "file": f["name"], "line": line})
            self.remember("patients", sid, pid)
            self.counts["patients"] += 1
            if r.get("family_head") and r["family_head"] != sid:
                heads.append((pid, r["family_head"]))
        for pid, head_sid in heads:
            head = self.link("patients", head_sid)
            if head and head != pid:
                self.db.execute("UPDATE patients SET guarantor_id = ? WHERE id = ?", (head, pid))

    def _numbers(self, pid, numbers):
        """Keep the Ghana Card and NHIS numbers that can be kept on this person; a number that cannot be read or would clash is left off."""
        for kind, value in numbers.items():
            if not value:
                continue
            try:
                value = identifiers.check(self.db, self.cid, pid, kind, value)
            except identifiers.IdentifierError:
                continue
            self.db.execute("INSERT INTO patient_identifiers(clinic_id, patient_id, kind, value, added_by) VALUES (?,?,?,?,?)",
                            (self.cid, pid, kind, value, self.user_id))

    def _match(self, first, last, dob, tel):
        """(record to link to, [possible duplicates]). Linked only when one record already here has the same first name,
        last name and date of birth, and no different phone. Anything less certain is a possible duplicate."""
        rows = self.db.execute("""SELECT id, first_name, last_name, dob, phone FROM patients
                                  WHERE clinic_id = ? AND status = 'active' AND (dob = ? OR phone = ?) ORDER BY id LIMIT 50""",
                               (self.cid, dob, tel or None)).fetchall()
        name = (first.casefold(), last.casefold())
        sure, maybe = [], []
        for x in rows:
            same_name = ((x["first_name"] or "").casefold(), (x["last_name"] or "").casefold()) == name
            same_phone = bool(tel) and x["phone"] == tel
            if same_name and dob and x["dob"] == dob:
                if x["id"] < self.first_new and (not tel or not x["phone"] or same_phone):
                    sure.append(x["id"])
                else:
                    maybe.append(x["id"])
            elif same_phone and (x["first_name"] or "").casefold() == name[0]:
                maybe.append(x["id"])
        if len(sure) == 1:
            return sure[0], []
        return None, sorted(set(maybe + sure))

    def _alert(self, pid, text):
        text = (text or "").strip()[:500]
        if text and not self.db.execute("SELECT 1 FROM patient_alerts WHERE clinic_id = ? AND patient_id = ? AND text = ?",
                                        (self.cid, pid, text)).fetchone():
            self.db.execute("INSERT INTO patient_alerts(clinic_id, patient_id, kind, severity, text, created_by) VALUES (?,?, 'medical', 'warning', ?, ?)",
                            (self.cid, pid, text, self.user_id))

    def _patient(self, f, line, r):
        pid = self.link("patients", r.get("patient_id"))
        if not pid:
            self.problem(f["name"], line, "The patient is not in the patient file.")
        return pid

    def _provider(self, sid):
        new = self.link("providers", sid) if sid else None
        if not new and sid:
            row = self.db.execute("SELECT id FROM providers WHERE clinic_id = ? AND LOWER(name) = LOWER(?)", (self.cid, sid)).fetchone()
            new = row["id"] if row else None
        return new

    def _fallback(self, table, name):
        row = self.db.execute(f"SELECT id FROM {table} WHERE clinic_id = ? AND active = 1 ORDER BY id LIMIT 1", (self.cid,)).fetchone()
        return row["id"] if row else self.db.execute(f"INSERT INTO {table}(clinic_id, name) VALUES (?,?)", (self.cid, name)).lastrowid

    def appointments(self):
        for f, line, r in self.records("appointments"):
            sid = r.get("id")
            if sid and self.link("appointments", sid):
                self.already["appointments"] += 1
                continue
            fhir = f["name"].endswith(".fhir")
            said = (r.get("status") or "").strip().lower()
            if fhir and said in FHIR_APT_LEFT:
                self.skip(FHIR_APT_LEFT[said])
                continue
            if fhir and said not in FHIR_APT:
                self.problem(f["name"], line, "An appointment whose status is not known.")
                continue
            if fhir and _blank(r.get("start")):
                local = _local(r.get("start"), self.clinic["timezone"])
                if not local:
                    self.problem(f["name"], line, "An appointment time that could not be read.")
                    continue
                r["start"] = local
            status = FHIR_APT[said] if fhir else OD_APT.get((r.get("status") or "scheduled").strip().lower(), "scheduled")
            if status is None:
                self.skip("Appointment notes, not visits")
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            day = _date(r.get("start"), self.order)
            hhmm = _time(r.get("time") or r.get("start"))
            start = f"{day} {hhmm or '09:00'}" if day else None
            if status in ("scheduled", "complete") and not start:
                self.problem(f["name"], line, "A booked or finished visit needs a date.")
                continue
            if status in ("unscheduled", "asap", "planned"):
                start = None
            minutes = int(r["minutes"]) if (r.get("minutes") or "").isdigit() else (len(r["pattern"]) * 5 if r.get("pattern") else 30)
            minutes = min(max(minutes, 5), 480)
            prov = self._provider(r.get("provider_id"))
            chair = self.link("chairs", r.get("chair")) if r.get("chair") else None
            if not chair and r.get("chair"):
                row = self.db.execute("SELECT id FROM chairs WHERE clinic_id = ? AND LOWER(name) = LOWER(?)", (self.cid, r["chair"])).fetchone()
                chair = row["id"] if row else None
            if status in ("scheduled", "complete"):
                prov = prov or self._fallback("providers", "Dentist (imported)")
                chair = chair or self._fallback("chairs", "Chair (imported)")
            aid = self.db.execute("""INSERT INTO appointments(clinic_id, patient_id, provider_id, chair_id, start_at, duration_min, status, notes)
                                     VALUES (?,?,?,?,?,?,?,?)""", (self.cid, pid, prov, chair, start, minutes, status,
                                                                 (r.get("note") or "").strip()[:500] or None)).lastrowid
            self.remember("appointments", sid, aid)
            self.counts["appointments"] += 1

    def treatment(self):
        for f, line, r in self.records("treatment"):
            sid = r.get("id")
            if sid and self.link("treatment", sid):
                self.already["treatment"] += 1
                continue
            raw = (r.get("status") or "").strip().lower()
            status = OD_PROC.get(raw) if f["source"] == "opendental" or raw in OD_PROC else TREAT_STATUS.get(raw)
            status = status or TREAT_STATUS.get(raw)
            if status in ("existing", "referred", "deleted", "condition"):
                self.skip({"existing": "Existing work from before (not charged here)", "referred": "Referred to someone else",
                           "deleted": "Deleted in the old system", "condition": "Conditions, not treatment"}[status])
                continue
            if status not in ("done", "planned"):
                self.problem(f["name"], line, "The status should say done or planned.")
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            code_id = self.link("codes", r.get("code")) or self._code(r.get("code"), r.get("description"))
            day = _date(r.get("date"), self.order) or datetime.date.today().isoformat()
            fee = _money(r.get("fee"), self.digits) or 0
            if fee < 0:
                self.problem(f["name"], line, "A fee can't be below zero.")
                continue
            pr = self.db.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, tooth, surfaces, status, fee_p, provider_id, planned_on,
                                    done_on, notes, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                                 (self.cid, pid, code_id, _tooth(r.get("tooth"), self.notation), _surfaces(r.get("surfaces")), status, fee,
                                  self._provider(r.get("provider_id")), day, day if status == "done" else None,
                                  (r.get("note") or "").strip()[:500] or None, self.user_id)).lastrowid
            self.remember("treatment", sid, pr)
            self.counts["treatment"] += 1

    def _next_receipt(self):
        if "receipt" not in self.cache:
            self.cache["receipt"] = self.db.execute("SELECT COALESCE(MAX(receipt_no), 0) FROM payments WHERE clinic_id = ?", (self.cid,)).fetchone()[0]
        self.cache["receipt"] += 1
        return self.cache["receipt"]

    def _correction(self, pid, amount, day, note):
        self.db.execute("INSERT INTO adjustments(clinic_id, patient_id, amount_p, reason, note, adjusted_on, created_by) VALUES (?,?,?, 'correction', ?, ?, ?)",
                        (self.cid, pid, amount, note[:500], day, self.user_id))

    def payments(self):
        for f, line, r in self.records("payments"):
            sid = r.get("id")
            if sid and self.link("payments", sid):
                self.already["payments"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            amount = _money(r.get("amount"), self.digits)
            day = _date(r.get("date"), self.order)
            if amount is None or not day:
                self.problem(f["name"], line, "A payment needs an amount and a date.")
                continue
            if amount == 0:
                self.skip("Payments of nothing")
                continue
            old = f"Old system payment {sid}" if sid else "Old system payment"
            if amount < 0:                                  # money paid back in the old system
                self._correction(pid, -amount, day, f"{old}: money paid back")
                self.remember("payments", sid, -1)            # entered as an adjustment, not a payment
                self.counts["payments"] += 1
                continue
            method = _method(r.get("method")) or "cash"
            note = "; ".join(x for x in (old, f"paid by {r['method']}" if r.get("method") else "", (r.get("note") or "").strip()) if x)[:500]
            new = self.db.execute("""INSERT INTO payments(clinic_id, patient_id, amount_p, method, reference, note, receipt_no, received_on, received_by)
                                     VALUES (?,?,?,?,?,?,?,?,?)""", (self.cid, pid, amount, method, (r.get("reference") or "").strip()[:60] or None,
                                                                    note, self._next_receipt(), day, self.user_id)).lastrowid
            self.remember("payments", sid, new)
            self.counts["payments"] += 1

    def adjustments(self):
        for f, line, r in self.records("adjustments"):
            sid = r.get("id")
            if sid and self.link("adjustments", sid):
                self.already["adjustments"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            amount, day = _money(r.get("amount"), self.digits), _date(r.get("date"), self.order)
            if not amount or not day:
                self.problem(f["name"], line, "An adjustment needs an amount and a date.")
                continue
            self._correction(pid, amount, day, "Old system adjustment" + (f": {r['note'].strip()}" if (r.get("note") or "").strip() else ""))
            self.remember("adjustments", sid, -1)
            self.counts["adjustments"] += 1

    def balances(self):
        from . import billing
        for f, line, r in self.records("balances"):
            pid = self._patient(f, line, r)
            if not pid:
                continue
            if self.link("balances", r.get("patient_id")):
                self.already["balances"] += 1
                continue
            want = _money(r.get("balance"), self.digits)
            if want is None:
                self.problem(f["name"], line, "The balance is not a number.")
                continue
            diff = want - billing.totals(self.db, self.cid, pid)["balance"]
            if diff:
                self._correction(pid, diff, _date(r.get("date"), self.order) or datetime.date.today().isoformat(), "Opening balance from the old system")
            self.remember("balances", r.get("patient_id"), pid)
            self.counts["balances"] += 1

    def recalls(self):
        tid = None
        for f, line, r in self.records("recalls"):
            sid = r.get("id") or f"{r.get('patient_id')}:{r.get('due')}"
            if self.link("recalls", sid):
                self.already["recalls"] += 1
                continue
            pid = self._patient(f, line, r)
            due = _date(r.get("due"), self.order)
            if not pid or not due:
                if pid:
                    self.problem(f["name"], line, "No due date.")
                continue
            if tid is None:
                row = self.db.execute("SELECT id FROM recall_types WHERE clinic_id = ? AND active = 1 ORDER BY id LIMIT 1", (self.cid,)).fetchone()
                tid = row["id"] if row else self.db.execute("INSERT INTO recall_types(clinic_id, name, interval_months) VALUES (?, 'Check-up', 6)",
                                                            (self.cid,)).lastrowid
            if self.db.execute("SELECT 1 FROM recalls WHERE clinic_id = ? AND patient_id = ? AND type_id = ?", (self.cid, pid, tid)).fetchone():
                self.skip("A second recall for the same patient")
                continue
            self.db.execute("INSERT INTO recalls(clinic_id, patient_id, type_id, due_on) VALUES (?,?,?,?)", (self.cid, pid, tid, due))
            self.remember("recalls", sid, pid)
            self.counts["recalls"] += 1

    def notes(self):
        for f, line, r in self.records("notes"):
            sid = r.get("id")
            if sid and self.link("notes", sid):
                self.already["notes"] += 1
                continue
            pid = self._patient(f, line, r)
            text = (r.get("note") or "").strip()
            if not pid:
                continue
            if not text:
                self.skip("Notes with no words in them")
                continue
            day = _date(r.get("date"), self.order)
            cl = self.db.execute("INSERT INTO contact_log(clinic_id, patient_id, kind, summary, outcome, created_by, created_at) VALUES (?,?, 'other', ?, ?, ?, ?)",
                                 (self.cid, pid, text[:2000], "From the old system", self.user_id,
                                  (day + " 12:00:00") if day else datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))).lastrowid
            self.remember("notes", sid, cl)
            self.counts["notes"] += 1

    def allergies(self):
        """An allergy is added to the person's medical history, never dropped: a line that cannot be placed is a problem, shown first."""
        for f, line, r in self.records("allergies"):
            allergy = (r.get("allergy") or "").strip()
            sid = r.get("id") or f"{r.get('patient_id')}:{allergy.casefold()}"
            if self.link("allergies", sid):
                self.already["allergies"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            if not allergy:
                self.problem(f["name"], line, "An allergy with no substance named. Check it in the old system.")
                continue
            words = allergy[:200] + (f" ({r['reaction'][:200]})" if r.get("reaction") else "")
            if (r.get("criticality") or "").strip().lower() == "high":
                words += " [high risk of a severe reaction]"
            row = self.db.execute("SELECT * FROM medical_history WHERE clinic_id = ? AND patient_id = ?", (self.cid, pid)).fetchone()
            have = (row["allergies"] or "") if row else ""
            if allergy.casefold() in have.casefold():
                self.remember("allergies", sid, pid)
                self.tally["allergies"]["matched"] += 1
                continue
            joined = (have.rstrip("; ") + "; " + words) if have.strip() else words
            if len(joined) > 1000:                                      # the history form holds 1000 characters: never cut an allergy off
                self.problem(f["name"], line, "This allergy does not fit in the medical history. Add it by hand.")
                continue
            if row:
                self.db.execute("UPDATE medical_history SET allergies = ?, updated_by = ? WHERE id = ?", (joined, self.user_id, row["id"]))
            else:
                self.db.execute("INSERT INTO medical_history(clinic_id, patient_id, allergies, updated_by) VALUES (?,?,?,?)",
                                (self.cid, pid, joined, self.user_id))
            medical._sync_alerts(self.db, self.cid, self.user_id, pid, joined, row["blood_thinners"] if row else 0, row["pregnant"] if row else "")
            self.remember("allergies", sid, pid)
            self.counts["allergies"] += 1

    def diagnoses(self):
        """A diagnosis goes on the person's problem list. Only an ICD-10 code is taken: one without is left out and counted."""
        now = now_local(self.clinic["timezone"])
        stamp, today = now.strftime("%Y-%m-%d %H:%M"), now.date().isoformat()
        for f, line, r in self.records("diagnoses"):
            code = (r.get("code") or "").strip().upper()
            sid = r.get("id") or f"{r.get('patient_id')}:{code}:{r.get('onset')}"
            if self.link("diagnoses", sid):
                self.already["diagnoses"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            if not re.fullmatch(r"[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?", code):
                self.skip("Diagnoses with no ICD-10 code")
                continue
            status = (r.get("status") or "active").strip().lower()
            if status == "entered-in-error":
                self.skip("Diagnoses entered in error")
                continue
            resolved = status in ("inactive", "remission", "resolved")
            onset = _date(r.get("onset"), self.order)
            resolved_on = (_date(r.get("resolved_on"), self.order) or today) if resolved else None
            if not resolved and self.db.execute("""SELECT 1 FROM patient_problems WHERE clinic_id = ? AND patient_id = ? AND code = ?
                                                   AND status = 'active'""", (self.cid, pid, code)).fetchone():
                self.remember("diagnoses", sid, pid)
                self.tally["diagnoses"]["matched"] += 1
                continue
            title = ((r.get("title") or "").strip() or code)[:200]
            self.db.execute("""INSERT INTO patient_problems(clinic_id, patient_id, code, title, onset, status, resolved_on, recorded_by, recorded_at)
                               VALUES (?,?,?,?,?,?,?,?,?)""", (self.cid, pid, code, title, onset, "resolved" if resolved else "active",
                                                               resolved_on, self.user_id, stamp))
            self.remember("diagnoses", sid, pid)
            self.counts["diagnoses"] += 1

    def medicines(self):
        """A medicine the person takes now (or whose status is unknown) goes on their medical history. One stopped, finished, entered in error
        or only drafted is left out and counted."""
        for f, line, r in self.records("medicines"):
            medicine = (r.get("medicine") or "").strip()
            sid = r.get("id") or f"{r.get('patient_id')}:{medicine.casefold()}"
            if self.link("medicines", sid):
                self.already["medicines"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            if not medicine:
                self.problem(f["name"], line, "A medicine with no name.")
                continue
            status = (r.get("status") or "").strip().lower()
            if status in ("completed", "stopped", "cancelled", "not-taken"):
                self.skip("Medicines no longer taken")
                continue
            if status in ("entered-in-error", "draft"):
                self.skip("Medicines entered in error or never issued")
                continue
            words = medicine[:200] + (f" ({r['dose'][:200]})" if r.get("dose") else "")
            row = self.db.execute("SELECT id, medications FROM medical_history WHERE clinic_id = ? AND patient_id = ?", (self.cid, pid)).fetchone()
            have = (row["medications"] or "") if row else ""
            if medicine.casefold() in have.casefold():
                self.remember("medicines", sid, pid)
                self.tally["medicines"]["matched"] += 1
                continue
            joined = (have.rstrip("; ") + "; " + words) if have.strip() else words
            if len(joined) > 2000:
                self.problem(f["name"], line, "This medicine does not fit in the medical history. Add it by hand.")
                continue
            if row:
                self.db.execute("UPDATE medical_history SET medications = ?, updated_by = ? WHERE id = ?", (joined, self.user_id, row["id"]))
            else:
                self.db.execute("INSERT INTO medical_history(clinic_id, patient_id, medications, updated_by) VALUES (?,?,?,?)",
                                (self.cid, pid, joined, self.user_id))
            self.remember("medicines", sid, pid)
            self.counts["medicines"] += 1

    def results(self):
        """A lab result from the old system comes in as history: shown with the person's results, marked as from the old system, with no
        task to review it. A result entered in error or not yet reported is left out and counted."""
        status_map = {"final": "final", "amended": "corrected", "corrected": "corrected", "preliminary": "preliminary", "cancelled": "cancelled"}
        for f, line, r in self.records("results"):
            code = (r.get("code") or "").strip()[:40]
            sid = r.get("id") or f"{r.get('patient_id')}:{code}:{r.get('observed_at')}"
            if self.link("results", sid):
                self.already["results"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            status = status_map.get((r.get("status") or "final").strip().lower())
            if (r.get("status") or "").strip().lower() == "entered-in-error":
                self.skip("Results entered in error")
                continue
            if status is None:
                self.skip("Results not yet reported")
                continue
            value = (r.get("value") or "").strip()
            if not code:
                self.problem(f["name"], line, "A result with no test code.")
                continue
            if not value and status != "cancelled":
                self.skip("Results with no value")
                continue
            when = (r.get("observed_at") or "").strip()
            day = _date(when, self.order)
            stamp = (day + " " + (_time(when) or "00:00")) if day else None
            self.db.execute("""INSERT INTO external_results(clinic_id, patient_id, source, placer_number, filler_number, panel_code, panel_name, set_id,
                               code, name, value, units, ref_range, flag, status, observed_at, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (self.cid, pid, OLD_SOURCE, "", "", "", "From the old system", sid[:64], code,
                             ((r.get("name") or "").strip() or code)[:200], value[:200], (r.get("units") or "").strip()[:40],
                             (r.get("ref_range") or "").strip()[:60], (r.get("flag") or "").strip()[:10], status, stamp, "From the old system"))
            self.remember("results", sid, pid)
            self.counts["results"] += 1

    def vitals(self):
        """Readings taken at the same time for the same person make one vitals record. A reading outside what the vitals form takes is
        listed as a line to check; a reading the vitals record has no place for (height, weight) is left out and counted."""
        made = {}
        for f, line, r in self.records("vitals"):
            sid = r.get("id") or f"{r.get('patient_id')}:{r.get('taken_at')}"
            if self.link("vitals", sid):
                self.already["vitals"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            if r.get("other") == "not final":
                self.skip("Readings not final or entered in error")
                continue
            when = (r.get("taken_at") or "").strip()
            day = _date(when, self.order)
            if not day:
                self.problem(f["name"], line, "A reading with no date.")
                continue
            vals, bad = {}, False
            for k in ("bp_systolic", "bp_diastolic", "pulse", "temperature_c", "spo2", "resp_rate"):
                v = (r.get(k) or "").strip()
                if not v:
                    continue
                try:
                    num = float(v)
                except ValueError:
                    bad = True
                    continue
                low, high = vitals_svc.RANGES[k]
                if not low <= num <= high:
                    bad = True
                    continue
                vals[k] = num if k == "temperature_c" else int(round(num))
            if bad:
                self.problem(f["name"], line, "A reading outside what the vitals form takes. Check it in the old system.")
                continue
            if not vals:
                self.skip("Readings the vitals record has no place for" if r.get("other") else "Readings with no value")
                continue
            stamp = day + " " + (_time(when) or "00:00")
            key = (pid, stamp)
            if key in made:
                sets = ", ".join(f"{k} = COALESCE({k}, ?)" for k in vals)
                self.db.execute(f"UPDATE vitals SET {sets} WHERE id = ?", list(vals.values()) + [made[key]])
            else:
                cols = ", ".join(vals)
                made[key] = self.db.execute(f"""INSERT INTO vitals(clinic_id, patient_id, taken_at, {cols}, note, recorded_by)
                                                VALUES (?,?,?,{",".join("?" * len(vals))},?,?)""",
                                            [self.cid, pid, stamp] + list(vals.values()) + ["From the old system", self.user_id]).lastrowid
            self.remember("vitals", sid, pid)
            self.counts["vitals"] += 1

    def beds(self):
        """0.236. Wards and beds from the old system, so people still on a ward can be put in their bed (0.234). A ward or bed already here
        with the same name (whatever the case) is used, not made twice. A new ward is a general ward: change the kind on the ward set-up page.
        Wards and beds no longer in use in the old system are left out and counted."""
        rows = sorted(self.records("beds"), key=lambda t: 0 if not (t[2].get("bed") or "").strip() else 1)    # wards before their beds
        for f, line, r in rows:
            ward, bed = (r.get("ward") or "").strip(), (r.get("bed") or "").strip()
            sid = r.get("id") or f"{ward}:{bed}"
            if self.link("beds", sid):
                self.already["beds"] += 1
                continue
            if (r.get("status") or "active").strip().lower() in ("inactive", "suspended", "closed"):
                self.skip("Wards and beds no longer in use")
                continue
            if not ward:
                self.problem(f["name"], line, "A bed with no ward.")
                continue
            if len(ward) > 60 or len(bed) > 20:
                self.problem(f["name"], line, "A ward name over 60 characters or a bed label over 20.")
                continue
            w = self.db.execute("SELECT id FROM wards WHERE clinic_id = ? AND LOWER(name) = LOWER(?)", (self.cid, ward)).fetchone()
            wid = w["id"] if w else self.db.execute("INSERT INTO wards(clinic_id, name, kind) VALUES (?,?, 'general')", (self.cid, ward)).lastrowid
            new = not w
            made = wid
            if bed:
                b = self.db.execute("SELECT id FROM beds WHERE clinic_id = ? AND ward_id = ? AND LOWER(label) = LOWER(?)", (self.cid, wid, bed)).fetchone()
                made = b["id"] if b else self.db.execute("INSERT INTO beds(clinic_id, ward_id, label) VALUES (?,?,?)", (self.cid, wid, bed)).lastrowid
                new = not b
            self.remember("beds", sid, made)
            if new:
                self.counts["beds"] += 1
            else:
                self.already["beds"] += 1

    def visits(self):
        """0.234. A finished visit comes in as history. A person still on a ward or in a day unit in the old system comes in as here now, and
        is put in the bed of the same name on the ward of the same name when it is free; the bed stay starts at the move, so the nights before
        it stay on the old system's bill. Nothing is sent to other systems. A visit still open as an outpatient or emergency one is listed to
        finish in the old system or register here by hand, because a waiting list cannot be rebuilt from an export."""
        now = now_local(self.clinic["timezone"]).strftime("%Y-%m-%d %H:%M")
        for f, line, r in self.records("visits"):
            sid = r.get("id") or f"{r.get('patient_id')}:{r.get('start')}"
            if self.link("visits", sid):
                self.already["visits"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            status = (r.get("status") or "finished").strip().lower()
            if status in ("cancelled", "entered-in-error", "no show", "no-show"):
                self.skip("Visits cancelled or entered in error")
                continue
            if status in ("planned", "booked") or status not in VISIT_DONE | VISIT_OPEN:
                self.skip("Visits still to come or with an unknown status")
                continue
            word = (r.get("type") or "").strip().lower()
            if word not in VISIT_CLASS:
                self.problem(f["name"], line, "A visit whose kind is not known. Give outpatient, day case, inpatient or emergency.")
                continue
            kind = VISIT_CLASS[word]
            if kind is None:
                self.skip("Visits still to come or with an unknown status")
                continue
            start, end = (r.get("start") or "").strip(), (r.get("end") or "").strip()
            day = _date(start, self.order)
            if not day:
                self.problem(f["name"], line, "A visit with no start date.")
                continue
            arrived = day + " " + (_time(start) or "00:00")
            left = (_date(end, self.order) + " " + (_time(end) or "00:00")) if _date(end, self.order) else None
            if left and left < arrived:
                self.problem(f["name"], line, "A visit that ends before it starts.")
                continue
            ward, bed = (r.get("ward") or "").strip()[:80], (r.get("bed") or "").strip()[:40]
            place = (ward + (", " if ward and bed else "") + bed)[:120]
            triage = None
            if kind == "emergency":
                try:
                    triage = int((r.get("triage") or "").strip())
                except ValueError:
                    triage = None
                if triage not in (1, 2, 3, 4, 5):
                    self.skip("Emergency visits with no triage level from 1 to 5")
                    continue
            reason = (r.get("reason") or "").strip()[:200]
            clinician = self._provider((r.get("clinician") or "").strip()) if (r.get("clinician") or "").strip() else None    # 0.237
            if status in VISIT_DONE:
                if not left:
                    self.problem(f["name"], line, "A finished visit with no end time.")
                    continue
                said = (r.get("outcome") or "").strip().lower()
                outcome = VISIT_OUTCOME.get(said)
                if outcome == "admitted" and kind != "emergency":
                    outcome = None
                vid = self.db.execute("""INSERT INTO visits(clinic_id, patient_id, visit_type, status, reason, location, triage_level, arrived_at,
                                         ended_at, disposition, note, created_by, provider_id) VALUES (?,?,?,'finished',?,?,?,?,?,?,?,?,?)""",
                                      (self.cid, pid, kind, reason, place, triage, arrived, left, outcome or "home",
                                       "From the old system" if outcome else OUTCOME_NOT_GIVEN, self.user_id, clinician)).lastrowid
            else:
                if kind in ("outpatient", "emergency"):
                    self.problem(f["name"], line, "An outpatient or emergency visit still open in the old system. Finish it there or register it here by hand.")
                    continue
                if self.db.execute("SELECT 1 FROM visits WHERE clinic_id = ? AND patient_id = ? AND visit_type = ? AND status = 'in'",
                                   (self.cid, pid, kind)).fetchone():
                    self.problem(f["name"], line, "This person already has a visit open here of the same kind.")
                    continue
                vid = self.db.execute("""INSERT INTO visits(clinic_id, patient_id, visit_type, status, reason, location, arrived_at, note, created_by,
                                         provider_id) VALUES (?,?,?,'in',?,?,?,?,?,?)""",
                                      (self.cid, pid, kind, reason, place, arrived, "From the old system", self.user_id, clinician)).lastrowid
                free = self.db.execute("""SELECT b.id FROM beds b JOIN wards w ON w.id = b.ward_id
                                          WHERE b.clinic_id = ? AND w.active = 1 AND b.active = 1 AND b.needs_cleaning = 0
                                            AND LOWER(w.name) = LOWER(?) AND LOWER(b.label) = LOWER(?)
                                            AND NOT EXISTS (SELECT 1 FROM bed_stays s WHERE s.bed_id = b.id AND s.ended_at IS NULL)""",
                                       (self.cid, ward, bed)).fetchone() if ward and bed else None
                if free:
                    self.db.execute("INSERT INTO bed_stays(clinic_id, visit_id, bed_id, started_at, created_by) VALUES (?,?,?,?,?)",
                                    (self.cid, vid, free["id"], max(now, arrived), self.user_id))
                else:
                    self.no_bed += 1
            self.remember("visits", sid, vid)
            self.counts["visits"] += 1

    def imaging(self):
        """0.235. An imaging report from the old system comes in as history on the person's imaging page: no order, no charge and no review
        step. A report not final, or entered in error or cancelled, is left out and counted."""
        status_map = {"final": "final", "amended": "corrected", "corrected": "corrected", "appended": "corrected"}
        for f, line, r in self.records("imaging"):
            sid = r.get("id") or f"{r.get('patient_id')}:{r.get('done_at')}:{(r.get('exam') or '')[:40]}"
            if self.link("imaging", sid):
                self.already["imaging"] += 1
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            said = (r.get("status") or "final").strip().lower()
            if said in ("cancelled", "entered-in-error"):
                self.skip("Imaging reports cancelled or entered in error")
                continue
            if said not in status_map:
                self.skip("Imaging reports not final")
                continue
            report = (r.get("report") or "").strip()
            if not report:
                self.problem(f["name"], line, "An imaging report with no words in it.")
                continue
            modality = (r.get("modality") or "").strip()
            modality = modality if modality in IMAGING_SECTION.values() else IMAGING_WORDS.get(modality.lower(), "other")
            when = (r.get("done_at") or "").strip()
            day = _date(when, self.order)
            self.db.execute("""INSERT INTO old_imaging_reports(clinic_id, patient_id, exam, modality, done_at, status, report, created_by)
                               VALUES (?,?,?,?,?,?,?,?)""",
                            (self.cid, pid, (r.get("exam") or "").strip()[:200], modality,
                             (day + " " + (_time(when) or "00:00")) if day else None, status_map[said],
                             report if len(report) <= REPORT_CAP else report[:REPORT_CAP] + "\n[" + CUT_NOTE + "]", self.user_id))
            self.remember("imaging", sid, pid)
            self.counts["imaging"] += 1

    def _payer(self, name):
        """0.239: the payer here of that name, whatever the case. A new NHIS is set up as the NHIS starter does; any other new
        payer comes in as an insurer, to check under Payers."""
        key = ("payer", name.lower())
        if key not in self.cache:
            row = self.db.execute("SELECT id FROM payers WHERE clinic_id = ? AND lower(name) = ?", (self.cid, name.lower())).fetchone()
            nhis = re.sub(r"[^a-z]", "", name.lower()) in ("nhis", "nhia", "nationalhealthinsurance", "nationalhealthinsurancescheme")
            if not row and nhis:
                row = self.db.execute("SELECT id FROM payers WHERE clinic_id = ? AND name = 'NHIS'", (self.cid,)).fetchone()
            if row:
                self.cache[key] = row["id"]
            elif nhis:
                from . import ghclaims
                self.cache[key] = ghclaims.add_nhis(self.db, self.clinic, self.user_id)
            else:
                self.cache[key] = self.db.execute("INSERT INTO payers(clinic_id, name, kind, notes) VALUES (?,?, 'insurer', ?)",
                                                  (self.cid, name[:80], "Added when moving in from the old system. Check its details.")).lastrowid
        return self.cache[key]

    def covers(self):
        """0.240. A cover in force comes in as the person's cover with that payer, so a claim brought in after it is tied to it and new
        claims can be raised. The payer's share is never guessed: a cover with no share given is left out and counted."""
        from . import insurance as INS
        today = datetime.date.today().isoformat()
        for f, line, r in self.records("covers"):
            sid = r.get("id") or f"{r.get('patient_id')}:{r.get('payer')}:{r.get('member_no')}"
            if self.link("covers", sid):
                self.already["covers"] += 1
                continue
            said = (r.get("status") or "").strip().lower()
            if said in COVER_LEFT:
                self.skip(COVER_LEFT[said])
                continue
            if said not in COVER_OPEN:
                self.problem(f["name"], line, "A cover whose status is not known. Give active or ended.")
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            payer = (r.get("payer") or "").strip()
            if not payer:
                self.problem(f["name"], line, "A cover needs the payer's name.")
                continue
            start, end = _date(r.get("valid_from"), self.order), _date(r.get("valid_to"), self.order)
            if (_blank(r.get("valid_from")) and not start) or (_blank(r.get("valid_to")) and not end):
                self.problem(f["name"], line, "A date on the cover could not be read.")
                continue
            if start and end and end < start:
                self.problem(f["name"], line, "The end date is before the start date.")
                continue
            if end and end < today:
                self.skip("Covers that have run out")
                continue
            raw = (r.get("share") or "").strip().rstrip("%").strip()
            if not raw:
                self.skip("Covers with no share given (add the share by hand)")
                continue
            if not re.fullmatch(r"\d{1,3}(\.0+)?", raw) or int(float(raw)) > 100:
                self.problem(f["name"], line, "The share should be a whole number from 0 to 100.")
                continue
            terms = self._cover_terms(f, line, r)
            if terms is None:
                continue
            payer_id = self._payer(payer)
            member = (r.get("member_no") or "").strip()
            same = self.db.execute("""SELECT id FROM patient_cover WHERE clinic_id = ? AND patient_id = ? AND payer_id = ? AND active = 1
                                      AND lower(COALESCE(member_no, '')) = ?""", (self.cid, pid, payer_id, member.lower())).fetchone()
            if same:
                self.remember("covers", sid, same["id"])
                self.already["covers"] += 1
                continue
            try:
                new = INS.add_cover(self.db, self.clinic, self.user_id, pid, payer_id, member, r.get("holder") or "", int(float(raw)),
                                    terms["annual_max"], start, end)
                if terms["set"]:
                    INS.save_benefit_terms(self.db, self.clinic, self.user_id, new, terms["excess"], False, terms["year_start"] or 1,
                                           terms["ortho_max"], terms["waiting_from"], {c: (None, m) for c, m in terms["waiting"].items()}, [])
            except INS.InsuranceError as exc:
                self.problem(f["name"], line, str(exc))
                continue
            self.remember("covers", sid, new)
            self.counts["covers"] += 1

    def _cover_terms(self, f, line, r):
        """0.241: the yearly maximum, excess, orthodontic limit, benefit year and waiting periods a cover row gives, checked, or None
        (with the problem noted) when one cannot be used. Waiting periods are written as category=months, separated by ;. Nothing is
        guessed: what the file leaves out stays as a cover added by hand starts."""
        cur = (r.get("currency") or "").strip().upper()
        if cur and cur != (self.clinic["currency"] or "").upper():
            self.problem(f["name"], line, "A cover in another currency. Bring it in by hand.")
            return None
        out = {"set": False, "waiting": {}}
        for key in ("annual_max", "excess", "ortho_max"):
            raw = _blank(r.get(key))
            out[key] = _money(raw, self.digits) if raw else None
            if raw and out[key] is None:
                self.problem(f["name"], line, "An amount on the cover is not a number.")
                return None
        if (out["annual_max"] is not None and out["annual_max"] <= 0) or (out["ortho_max"] is not None and out["ortho_max"] <= 0) \
                or (out["excess"] is not None and out["excess"] < 0):
            self.problem(f["name"], line, "A yearly or orthodontic limit must be above zero, and an excess cannot be below zero.")
            return None
        month = (r.get("year_start") or "").strip().lower()
        names = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
        out["year_start"] = (int(month) if month.isdigit() else next((n + 1 for n, x in enumerate(names) if len(month) >= 3 and x.startswith(month[:3])), 0)) if month else None
        if month and out["year_start"] not in range(1, 13):
            self.problem(f["name"], line, "The month the benefit year starts should be 1 to 12 or a month's name.")
            return None
        raw = _blank(r.get("waiting_from"))
        out["waiting_from"] = _date(raw, self.order) if raw else None
        if raw and not out["waiting_from"]:
            self.problem(f["name"], line, "A date on the cover could not be read.")
            return None
        cats = {x[0].lower(): x[0] for x in self.db.execute("SELECT DISTINCT category FROM procedure_codes WHERE clinic_id = ? AND category IS NOT NULL",
                                                             (self.cid,)) if x[0]}
        for part in [p.strip() for p in (r.get("waiting") or "").split(";") if p.strip()]:
            m = re.fullmatch(r"(.+?)\s*[=:]\s*(\d{1,3})(?:\s*months?)?", part, re.I)
            if not m or int(m.group(2)) > 60:
                self.problem(f["name"], line, "Write waiting periods as category=months, 0 to 60, separated by ;.")
                return None
            if m.group(1).strip().lower() not in cats:
                self.problem(f["name"], line, "A waiting period names a treatment category not used here.")
                return None
            out["waiting"][cats[m.group(1).strip().lower()]] = int(m.group(2))
        out["set"] = any(out[k] is not None for k in ("excess", "ortho_max", "year_start", "waiting_from")) or bool(out["waiting"])
        return out

    def claims(self):
        """0.239. A claim sent in the old system and not yet paid in full comes in as a sent claim here, so the payer's money is
        recorded against it when it arrives and it shows in what payers still owe. Money the payer already paid stays the old system's:
        it is noted on the claim, and no payment is made here. Treatment it names that came in from the treatment file goes on it, so
        the same work cannot be claimed twice."""
        for f, line, r in self.records("claims"):
            sid = r.get("id") or f"{r.get('patient_id')}:{r.get('payer')}:{r.get('sent_on')}:{r.get('claimed')}"
            if self.link("claims", sid):
                self.already["claims"] += 1
                continue
            said = (r.get("status") or "").strip().lower()
            if said in CLAIM_LEFT:
                self.skip(CLAIM_LEFT[said])
                continue
            if said not in CLAIM_OPEN:
                self.problem(f["name"], line, "A claim whose status is not known. Give sent, partly paid, paid or rejected.")
                continue
            pid = self._patient(f, line, r)
            if not pid:
                continue
            payer = (r.get("payer") or "").strip()
            if not payer:
                self.problem(f["name"], line, "A claim needs the payer's name.")
                continue
            cur = (r.get("currency") or "").strip().upper()
            if cur and cur != (self.clinic["currency"] or "").upper():
                self.problem(f["name"], line, "A claim in another currency. Bring it in by hand.")
                continue
            claimed, expected, paid = (_money(r.get(k), self.digits) for k in ("claimed", "expected", "paid"))
            expected = claimed if not _blank(r.get("expected")) else expected
            paid = 0 if not _blank(r.get("paid")) else paid
            if claimed is None or expected is None or paid is None:
                self.problem(f["name"], line, "An amount on the claim is not a number.")
                continue
            if claimed <= 0 or expected < 0 or paid < 0:
                self.problem(f["name"], line, "A claim needs an amount claimed above zero, and no amount below zero.")
                continue
            if expected > claimed:
                self.problem(f["name"], line, "The amount expected is more than the amount claimed.")
                continue
            if paid >= expected:
                self.skip("Claims already paid in full")
                continue
            sent = _date(r.get("sent_on"), self.order)
            if not sent:
                self.problem(f["name"], line, "A claim needs the day it was sent.")
                continue
            payer_id = self._payer(payer)
            lines = []
            for old in re.split(r"[;,| ]+", r.get("treatment") or ""):
                if not old:
                    continue
                pr = self.link("treatment", old)
                row = self.db.execute("SELECT * FROM procedures WHERE id = ? AND clinic_id = ? AND patient_id = ? AND status = 'done'",
                                      (pr, self.cid, pid)).fetchone() if pr and pr > 0 else None
                taken = row and self.db.execute("""SELECT 1 FROM claim_items ci JOIN claims c ON c.id = ci.claim_id WHERE ci.procedure_id = ?
                                                   AND c.kind = 'claim' AND c.status NOT IN ('rejected','cancelled')""", (row["id"],)).fetchone()
                if row and not taken and row["id"] not in {x["id"] for x in lines}:
                    lines.append(row)
                else:
                    self.claim_lines_unmatched += 1
            no = self.db.execute("SELECT COALESCE(MAX(claim_no), 0) + 1 FROM claims WHERE clinic_id = ?", (self.cid,)).fetchone()[0]
            cover = self.db.execute("SELECT id FROM patient_cover WHERE clinic_id = ? AND patient_id = ? AND payer_id = ? AND active = 1 ORDER BY cover_rank",
                                    (self.cid, pid, payer_id)).fetchone()
            ref = (r.get("reference") or r.get("id") or "").strip()[:80] or None
            note = CLAIM_NOTE + (f" Paid there so far: {paid / 10 ** self.digits:.{self.digits}f}." if paid else "")
            claim = self.db.execute("""INSERT INTO claims(clinic_id, claim_no, patient_id, payer_id, cover_id, kind, status, submitted_on,
                                       total_fee_p, estimate_p, paid_p, payer_ref, note, created_by) VALUES (?,?,?,?,?, 'claim', ?,?,?,?,?,?,?,?)""",
                                    (self.cid, no, pid, payer_id, cover["id"] if cover else None, "partly_paid" if paid else "submitted", sent,
                                     claimed, expected, paid, ref, note, self.user_id)).lastrowid
            fees = sum(x["fee_p"] for x in lines)
            left = expected
            for n, x in enumerate(lines):
                share = left if n == len(lines) - 1 else (expected * x["fee_p"] // fees if fees else 0)
                left -= share
                self.db.execute("""INSERT INTO claim_items(clinic_id, claim_id, procedure_id, fee_p, allowed_p, estimate_p, dx_code)
                                   VALUES (?,?,?,?,?,?,?)""", (self.cid, claim, x["id"], x["fee_p"], x["fee_p"], share, x["dx_code"]))
            self.remember("claims", sid, claim)
            self.counts["claims"] += 1

    def go(self):
        for kind in ORDER:
            self.kind = kind
            getattr(self, kind)()
        self.problems.sort(key=lambda p: 0 if p["kind"] == "allergies" else 1)                      # an allergy that cannot be read comes first
        return {"counts": self.counts, "already": self.already, "skipped": self.skipped, "problems": self.problems, "no_phone": self.no_phone, "no_bed": self.no_bed,
                "claim_lines_unmatched": self.claim_lines_unmatched,
                "problem_total": sum(t["problems"] for t in self.tally.values()), "matched": self.tally["patients"]["matched"],
                "possible": self.possible, "count": self.reconcile(), "left_files": self.left_files(),
                "files": [{k: v for k, v in f.items() if k != "header"} | {"header": f["header"][:60]} for f in self.info]}

    def reconcile(self):
        """One line per kind: every row read is new, already here, matched, left out or could not be read."""
        out = []
        for kind in ORDER:
            t = self.tally[kind]
            if not t["read"]:
                continue
            left = sum(t["left_out"].values())
            seen = self.counts[kind] + self.already[kind] + t["matched"] + left + t["problems"]
            out.append({"kind": kind, "read": t["read"], "new": self.counts[kind], "already": self.already[kind], "matched": t["matched"],
                        "left_out": left, "reasons": dict(t["left_out"]), "problems": t["problems"], "unaccounted": t["read"] - seen})
        return out

    def left_files(self):
        """Files that were not read at all, and how many rows each held."""
        out = []
        for f in self.info:
            if f["kind"] and not f["missing"]:
                continue
            rows = sum(1 for cells in self.files[f["index"]][2] if any((c or "").strip() for c in cells))
            out.append({"name": f["name"], "rows": rows, "why": "missing" if f["kind"] else "unknown", "missing": f["missing"]})
        return out


def run(db, clinic, user_id, files, overrides=None, notation="universal", keep=False, rid=None):
    """Bring the files in. With keep=False everything is undone at the end, so the result is a true preview."""
    if notation not in teeth.NOTATIONS:
        raise MigrateError("Pick how the old system numbers teeth.")
    if not db.in_transaction:
        db.execute("BEGIN")
    try:
        result = _Run(db, clinic, user_id, files, overrides or {}, notation).go()
    except Exception:
        db.rollback()
        raise
    if keep:
        audit.log(db, clinic["id"], user_id, "migrate.import", "migration_run" if rid else None, rid,
                  json.dumps(result["counts"] | {"matched to records already here": result["matched"],
                                                 "lines that could not be read": result["problem_total"]}))
        db.commit()
    else:
        db.rollback()
    return result


# ----------------------------------------------------------------------------------------------------- staging uploads
def folder(instance_path):
    p = Path(instance_path) / "migrations"
    p.mkdir(parents=True, exist_ok=True)
    return p


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def stage(db, clinic, user_id, instance_path, name, data):
    files_in(name, data)                                   # checks it can be read before anything is kept
    digest = fingerprint(data)
    rid = db.execute("""INSERT INTO migration_runs(clinic_id, file_name, status, overrides, created_by, file_sha256, file_bytes)
                        VALUES (?,?, 'preview', '{}', ?, ?, ?)""", (clinic["id"], Path(name).name[:200], user_id, digest, len(data))).lastrowid
    (folder(instance_path) / f"{clinic['id']}-{rid}.bin").write_bytes(data)
    audit.log(db, clinic["id"], user_id, "migrate.upload", "migration_run", rid, f"{Path(name).name[:200]}, sha256 {digest}, {len(data)} bytes")
    return rid


def get_run(db, cid, rid):
    return db.execute("SELECT * FROM migration_runs WHERE id = ? AND clinic_id = ?", (rid, cid)).fetchone()


def load(instance_path, cid, run_row):
    p = folder(instance_path) / f"{cid}-{run_row['id']}.bin"
    if not p.exists():
        raise MigrateError("The uploaded file is no longer here. Upload it again.")
    data = p.read_bytes()
    if run_row["file_sha256"] and fingerprint(data) != run_row["file_sha256"]:
        raise MigrateError("The uploaded file has changed since it was checked. Upload it again.")
    return files_in(run_row["file_name"], data)


def finish(db, instance_path, cid, rid, status, summary=None, user_id=None):
    db.execute("UPDATE migration_runs SET status = ?, summary = ?, finished_at = datetime('now') WHERE id = ?",
               (status, json.dumps(summary) if summary else None, rid))
    if status == "cancelled" and user_id:
        audit.log(db, cid, user_id, "migrate.cancel", "migration_run", rid)
    p = folder(instance_path) / f"{cid}-{rid}.bin"
    if p.exists():
        p.unlink()                                         # the uploaded records are not kept once the import is done or cancelled


def runs(db, cid):
    return db.execute("""SELECT m.*, u.display_name AS by_name FROM migration_runs m LEFT JOIN users u ON u.id = m.created_by
                         WHERE m.clinic_id = ? ORDER BY m.id DESC LIMIT 30""", (cid,)).fetchall()


def problems_csv(result):
    """The error report: one line per row that could not be read. Line numbers only, no patient details."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["file", "line", "what", "problem"])
    for p in result.get("problems") or []:
        w.writerow([_cell(p.get("file")), p.get("line"), KINDS.get(p.get("kind"), ""), p.get("text")])
    more = (result.get("problem_total") or 0) - len(result.get("problems") or [])
    if more > 0:
        w.writerow(["", "", "", f"{more} more lines are not listed"])
    return buf.getvalue()


def _cell(v):
    v = v or ""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
