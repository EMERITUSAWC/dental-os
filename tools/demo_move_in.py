"""Write the demo move-in pack: a FHIR R4 bulk export of a made-up hospital, one NDJSON file for each kind of resource.

Every person, number and reading here is made up for demonstrations. Nothing comes from a real patient.

    python tools/demo_move_in.py                 # writes docs/demo-move-in/*.ndjson
    python tools/demo_move_in.py --zip out.zip   # also writes them into one ZIP to upload on the Move in page
"""
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "docs" / "demo-move-in"
LT = "http://terminology.hl7.org/CodeSystem/location-physical-type"
SEC = "http://terminology.hl7.org/CodeSystem/v2-0074"
OBS = "http://terminology.hl7.org/CodeSystem/observation-category"
DD = "http://terminology.hl7.org/CodeSystem/discharge-disposition"
PT = "http://terminology.hl7.org/CodeSystem/v3-ParticipationType"
ICD = "http://hl7.org/fhir/sid/icd-10"
LOINC = "http://loinc.org"


def loc(lid, name, kind, part=None):
    r = {"resourceType": "Location", "id": lid, "status": "active", "name": name, "physicalType": {"coding": [{"system": LT, "code": kind}]}}
    if part:
        r["partOf"] = {"reference": f"Location/{part}"}
    return r


def staff(sid, given, family):
    return {"resourceType": "Practitioner", "id": sid, "active": True, "name": [{"use": "official", "given": [given], "family": family}]}


def person(pid, given, family, born, sex, card, nhis, phone):
    return {"resourceType": "Patient", "id": pid, "active": True, "name": [{"use": "official", "given": [given], "family": family}],
            "birthDate": born, "gender": sex, "telecom": [{"system": "phone", "use": "mobile", "value": phone}],
            "address": [{"line": ["Demo Street"], "city": "Accra"}],
            "identifier": [{"system": "https://demo.example/ghana-card", "type": {"text": "Ghana Card"}, "value": card},
                           {"system": "https://demo.example/nhis", "type": {"text": "NHIS"}, "value": nhis}]}


def visit(eid, pid, cls, status, start, end=None, outcome=None, bed=None, clinician=None, reason=None):
    r = {"resourceType": "Encounter", "id": eid, "status": status, "class": {"code": cls}, "subject": {"reference": f"Patient/{pid}"},
         "period": {"start": start} | ({"end": end} if end else {})}
    if outcome:
        r["hospitalization"] = {"dischargeDisposition": {"coding": [{"system": DD, "code": outcome}]}}
    if bed:
        r["location"] = [{"location": {"reference": f"Location/{bed}"}, "status": "active"}]
    if clinician:
        r["participant"] = [{"type": [{"coding": [{"system": PT, "code": "ATND"}]}], "individual": {"reference": f"Practitioner/{clinician}"}}]
    if reason:
        r["reasonCode"] = [{"text": reason}]
    return r


def lab(oid, pid, code, name, value, unit, low, high, when):
    return {"resourceType": "Observation", "id": oid, "status": "final", "subject": {"reference": f"Patient/{pid}"},
            "category": [{"coding": [{"system": OBS, "code": "laboratory"}]}],
            "code": {"coding": [{"system": LOINC, "code": code, "display": name}], "text": name},
            "valueQuantity": {"value": value, "unit": unit}, "referenceRange": [{"low": {"value": low}, "high": {"value": high}}],
            "effectiveDateTime": when}


def vital(oid, pid, when, sys_bp, dia_bp, pulse, temp):
    vs = [{"coding": [{"system": OBS, "code": "vital-signs"}]}]
    return [
        {"resourceType": "Observation", "id": oid + "bp", "status": "final", "category": vs, "subject": {"reference": f"Patient/{pid}"},
         "code": {"coding": [{"system": LOINC, "code": "85354-9"}]}, "effectiveDateTime": when,
         "component": [{"code": {"coding": [{"system": LOINC, "code": "8480-6"}]}, "valueQuantity": {"value": sys_bp, "unit": "mm[Hg]"}},
                       {"code": {"coding": [{"system": LOINC, "code": "8462-4"}]}, "valueQuantity": {"value": dia_bp, "unit": "mm[Hg]"}}]},
        {"resourceType": "Observation", "id": oid + "hr", "status": "final", "category": vs, "subject": {"reference": f"Patient/{pid}"},
         "code": {"coding": [{"system": LOINC, "code": "8867-4"}]}, "effectiveDateTime": when, "valueQuantity": {"value": pulse, "unit": "/min"}},
        {"resourceType": "Observation", "id": oid + "t", "status": "final", "category": vs, "subject": {"reference": f"Patient/{pid}"},
         "code": {"coding": [{"system": LOINC, "code": "8310-5"}]}, "effectiveDateTime": when, "valueQuantity": {"value": temp, "unit": "Cel"}},
    ]


def pack():
    """{file name: [resources]} for the whole demo hospital."""
    people = [person("p1", "Akosua", "Demo-Mensah", "1984-03-12", "female", "DEMO-CARD-0001", "DEMO-NHIS-0001", "0200000001"),
              person("p2", "Kwabena", "Demo-Owusu", "1971-07-30", "male", "DEMO-CARD-0002", "DEMO-NHIS-0002", "0200000002"),
              person("p3", "Esinam", "Demo-Agbeko", "1995-11-05", "female", "DEMO-CARD-0003", "DEMO-NHIS-0003", "0200000003"),
              person("p4", "Yaw", "Demo-Boakye", "1962-01-19", "male", "DEMO-CARD-0004", "DEMO-NHIS-0004", "0200000004"),
              person("p5", "Adjoa", "Demo-Quaye", "2016-09-09", "female", "DEMO-CARD-0005", "DEMO-NHIS-0005", "0200000005"),
              person("p6", "Kofi", "Demo-Asare", "1958-04-22", "male", "DEMO-CARD-0006", "DEMO-NHIS-0006", "0200000006")]
    return {
        "Location.ndjson": [loc("site", "Demo Hospital", "si"), loc("wm", "Medical Ward", "wa", "site"), loc("wc", "Children's Ward", "wa", "site"),
                            loc("m1", "M1", "bd", "wm"), loc("m2", "M2", "bd", "wm"), loc("m3", "M3", "bd", "wm"),
                            loc("c1", "C1", "bd", "wc"), loc("c2", "C2", "bd", "wc")],
        "Practitioner.ndjson": [staff("d1", "Ama", "Demo-Physician"), staff("d2", "Kojo", "Demo-Paediatrician"), staff("d3", "Efua", "Demo-Radiologist")],
        "Patient.ndjson": people,
        "Encounter.ndjson": [
            visit("e1", "p1", "AMB", "finished", "2026-10-02T09:00:00Z", "2026-10-02T09:40:00Z", "home", clinician="d1", reason="Headache"),
            visit("e2", "p2", "IMP", "finished", "2026-11-10T14:00:00Z", "2026-11-15T10:00:00Z", "home", clinician="d1", reason="Malaria"),
            visit("e3", "p4", "IMP", "in-progress", "2026-12-20T08:15:00Z", bed="m2", clinician="d1", reason="Stroke"),
            visit("e4", "p5", "IMP", "in-progress", "2026-12-22T19:30:00Z", bed="c1", clinician="d2", reason="Sickle cell crisis"),
            visit("e5", "p3", "SS", "finished", "2026-12-01T07:30:00Z", "2026-12-01T15:00:00Z", "home", clinician="d1", reason="Hernia repair"),
            visit("e6", "p6", "EMER", "finished", "2026-12-05T02:00:00Z", "2026-12-05T05:00:00Z", "home", reason="Chest pain"),
        ],
        "AllergyIntolerance.ndjson": [
            {"resourceType": "AllergyIntolerance", "id": "a1", "patient": {"reference": "Patient/p1"}, "code": {"text": "Penicillin"},
             "criticality": "high", "reaction": [{"manifestation": [{"text": "Rash"}]}]},
            {"resourceType": "AllergyIntolerance", "id": "a2", "patient": {"reference": "Patient/p4"}, "code": {"text": "Sulfonamides"},
             "reaction": [{"manifestation": [{"text": "Swelling"}]}]}],
        "Condition.ndjson": [
            {"resourceType": "Condition", "id": "c1", "subject": {"reference": "Patient/p2"}, "clinicalStatus": {"coding": [{"code": "active"}]},
             "code": {"coding": [{"system": ICD, "code": "I10", "display": "Essential hypertension"}]}, "onsetDateTime": "2019-05-01"},
            {"resourceType": "Condition", "id": "c2", "subject": {"reference": "Patient/p4"}, "clinicalStatus": {"coding": [{"code": "active"}]},
             "code": {"coding": [{"system": ICD, "code": "E11.9", "display": "Type 2 diabetes mellitus"}]}, "onsetDateTime": "2015-02-01"},
            {"resourceType": "Condition", "id": "c3", "subject": {"reference": "Patient/p5"}, "clinicalStatus": {"coding": [{"code": "active"}]},
             "code": {"coding": [{"system": ICD, "code": "D57.1", "display": "Sickle-cell disease without crisis"}]}, "onsetDateTime": "2017-01-01"}],
        "MedicationStatement.ndjson": [
            {"resourceType": "MedicationStatement", "id": "ms1", "status": "active", "subject": {"reference": "Patient/p2"},
             "medicationCodeableConcept": {"text": "Amlodipine 5 mg tablet"}, "dosage": [{"text": "One tablet each morning"}]},
            {"resourceType": "MedicationStatement", "id": "ms2", "status": "active", "subject": {"reference": "Patient/p4"},
             "medicationCodeableConcept": {"text": "Metformin 500 mg tablet"}, "dosage": [{"text": "One tablet twice a day"}]}],
        "Observation.ndjson": [
            lab("l1", "p2", "718-7", "Haemoglobin", 12.9, "g/dL", 13.0, 17.0, "2026-11-11T08:00:00Z"),
            lab("l2", "p4", "2345-7", "Glucose", 11.2, "mmol/L", 3.9, 7.8, "2026-12-20T09:00:00Z"),
            lab("l3", "p5", "718-7", "Haemoglobin", 7.4, "g/dL", 11.5, 15.5, "2026-12-22T20:00:00Z"),
        ] + vital("v1", "p4", "2026-12-21T06:00:00Z", 162, 98, 88, 37.1) + vital("v2", "p5", "2026-12-23T06:00:00Z", 104, 66, 112, 38.4),
        "DiagnosticReport.ndjson": [
            {"resourceType": "DiagnosticReport", "id": "r1", "status": "final", "category": [{"coding": [{"system": SEC, "code": "CT"}]}],
             "code": {"text": "CT head"}, "subject": {"reference": "Patient/p4"}, "effectiveDateTime": "2026-12-20T10:30:00Z",
             "conclusion": "Made-up demo report: small area of low density in the left side of the brain, in keeping with an early stroke."},
            {"resourceType": "DiagnosticReport", "id": "r2", "status": "final", "category": [{"coding": [{"system": SEC, "code": "RX"}]}],
             "code": {"text": "Chest X-ray"}, "subject": {"reference": "Patient/p6"}, "effectiveDateTime": "2026-12-05T03:00:00Z",
             "conclusion": "Made-up demo report: heart size normal, lungs clear."}],
        "Organization.ndjson": [{"resourceType": "Organization", "id": "nhis", "name": "NHIS"}],
        "Appointment.ndjson": [  # 0.242: Akosua's follow-up, booked after the move; one cancelled that is left out and counted
            {"resourceType": "Appointment", "id": "ap1", "status": "booked", "start": "2027-01-05T09:30:00Z", "end": "2027-01-05T10:00:00Z",
             "description": "Follow-up for headaches", "participant": [{"actor": {"reference": "Patient/p1"}, "status": "accepted"},
                                                                       {"actor": {"reference": "Practitioner/d1"}, "status": "accepted"}]},
            {"resourceType": "Appointment", "id": "ap2", "status": "cancelled", "start": "2026-12-28T11:00:00Z", "end": "2026-12-28T11:30:00Z",
             "participant": [{"actor": {"reference": "Patient/p3"}, "status": "declined"}]}],
        "Coverage.ndjson": [  # 0.240: Kwabena's NHIS card; the NHIS pays all of what it covers (the person's own share is 0%)
            {"resourceType": "Coverage", "id": "cov1", "status": "active", "beneficiary": {"reference": "Patient/p2"},
             "payor": [{"reference": "Organization/nhis"}], "subscriberId": "DEMO-NHIS-0002", "period": {"start": "2026-01-01", "end": "2027-12-31"},
             "costToBeneficiary": [{"type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/coverage-copay-type", "code": "copaypct"}]},
                                    "valueQuantity": {"value": 0, "unit": "%"}}]}],
        "Claim.ndjson": [  # 0.239: Kwabena's ward stay, sent to the NHIS and part paid
            {"resourceType": "Claim", "id": "cl1", "status": "active", "use": "claim", "patient": {"reference": "Patient/p2"},
             "created": "2026-11-20T09:00:00Z", "insurer": {"reference": "Organization/nhis"}, "identifier": [{"value": "DEMO-CLAIM-0001"}],
             "insurance": [{"sequence": 1, "focal": True, "coverage": {"display": "NHIS"}}], "total": {"value": 650, "currency": "GHS"}}],
        "ClaimResponse.ndjson": [
            {"resourceType": "ClaimResponse", "id": "cr1", "status": "active", "use": "claim", "patient": {"reference": "Patient/p2"},
             "request": {"reference": "Claim/cl1"}, "outcome": "partial", "payment": {"amount": {"value": 200, "currency": "GHS"}}}],
    }


def write(folder=HERE):
    folder.mkdir(parents=True, exist_ok=True)
    for name, rows in pack().items():
        (folder / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def zipped():
    out = __import__("io").BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, rows in pack().items():
            z.writestr(name, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return out.getvalue()


if __name__ == "__main__":
    write()
    if "--zip" in sys.argv:
        Path(sys.argv[sys.argv.index("--zip") + 1]).write_bytes(zipped())
