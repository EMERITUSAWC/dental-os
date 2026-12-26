"""v0.241: a cover from the old system brings its yearly maximum, excess, orthodontic limit, benefit year and waiting periods, from a
covers file, and the excess from FHIR Coverage. Nothing is guessed. All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from tests.test_v239 import PATIENTS
from dental_os.services import migrate as MI

HEAD = "Cover ID,Patient ID,Payer,Member number,Share,Yearly maximum,Excess,Orthodontic limit,Benefit year starts,Waiting from,Waiting periods,Currency\n"


def files(rows):
    return MI.files_in("old.zip", zipped({"patients.csv": PATIENTS, "covers.csv": HEAD + rows}))


class CoverTerms(Move):
    def cats(self):
        got = [r[0] for r in self.conn.execute("SELECT DISTINCT category FROM procedure_codes WHERE clinic_id = 1 ORDER BY category")]
        self.assertGreaterEqual(len(got), 2)
        return got

    def cover(self, member):
        return self.conn.execute("SELECT * FROM patient_cover WHERE clinic_id = 1 AND member_no = ?", (member,)).fetchone()

    def test_the_terms_come_in(self):
        a, b = self.cats()[:2]
        rows = (f"v1,1,Acme Health,DEMO-1,80,5000,200,3000,July,2026-02-01,{a.upper()}=6; {b}: 12 months,\n"
                "v2,2,Acme Health,DEMO-2,70,,,,,,,\n")
        res = MI.run(self.conn, self.c(), 1, files(rows), keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["covers"], 2)
        v1 = self.cover("DEMO-1")
        self.assertEqual((v1["annual_max_p"], v1["deductible_p"], v1["ortho_max_p"], v1["year_start_month"], v1["waiting_from"]),
                         (500000, 20000, 300000, 7, "2026-02-01"))
        waits = {r["category"]: (r["waiting_months"], r["pct"]) for r in self.conn.execute("SELECT * FROM cover_benefits WHERE cover_id = ?", (v1["id"],))}
        self.assertEqual(waits, {a: (6, 80), b: (12, 80)})                      # the general share stays the share for those
        v2 = self.cover("DEMO-2")
        self.assertEqual((v2["annual_max_p"], v2["deductible_p"], v2["ortho_max_p"], v2["year_start_month"], v2["waiting_from"]),
                         (None, 0, None, 1, None))                               # left as a cover added by hand starts
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM cover_benefits WHERE cover_id = ?", (v2["id"],)).fetchone()[0], 0)

    def test_terms_that_cannot_be_used(self):
        a = self.cats()[0]
        rows = ("w1,1,Acme Health,DEMO-1,80,lots,,,,,,\n"
                "w2,1,Acme Health,DEMO-2,80,0,,,,,,\n"
                "w3,1,Acme Health,DEMO-3,80,,-5,,,,,\n"
                "w4,1,Acme Health,DEMO-4,80,,,,13,,,\n"
                "w5,1,Acme Health,DEMO-5,80,,,,Ju,,,\n"
                "w6,1,Acme Health,DEMO-6,80,,,,,someday,,\n"
                f"w7,1,Acme Health,DEMO-7,80,,,,,,{a}=61,\n"
                "w8,1,Acme Health,DEMO-8,80,,,,,,Spaceflight=6,\n"
                f"w9,1,Acme Health,DEMO-9,80,,,,,,{a} six,\n"
                "w10,1,Acme Health,DEMO-10,80,100,,,,,,USD\n"
                "w11,1,Acme Health,DEMO-11,80,,,,3,,,\n")
        res = MI.run(self.conn, self.c(), 1, files(rows), keep=True)
        self.balanced(res)
        texts = sorted(p["text"] for p in res["problems"] if p["kind"] == "covers")
        self.assertEqual(texts, sorted(["An amount on the cover is not a number.",
                                        "A yearly or orthodontic limit must be above zero, and an excess cannot be below zero.",
                                        "A yearly or orthodontic limit must be above zero, and an excess cannot be below zero.",
                                        "The month the benefit year starts should be 1 to 12 or a month's name.",
                                        "The month the benefit year starts should be 1 to 12 or a month's name.",
                                        "A date on the cover could not be read.",
                                        "Write waiting periods as category=months, 0 to 60, separated by ;.",
                                        "A waiting period names a treatment category not used here.",
                                        "Write waiting periods as category=months, 0 to 60, separated by ;.",
                                        "A cover in another currency. Bring it in by hand."]))
        self.assertEqual(res["counts"]["covers"], 1)
        self.assertEqual(self.cover("DEMO-11")["year_start_month"], 3)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM patient_cover WHERE clinic_id = 1").fetchone()[0], 1)   # nothing half brought in

    def test_fhir_excess(self):
        def cov(cid, cost):
            return {"resourceType": "Coverage", "id": cid, "status": "active", "beneficiary": {"reference": "Patient/p1"},
                    "payor": [{"display": "Star Assurance"}], "subscriberId": "DEMO-" + cid, "costToBeneficiary": cost}
        copay = {"type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/coverage-copay-type", "code": "copaypct"}]},
                 "valueQuantity": {"value": 20}}
        ded = lambda v, c="GHS": {"type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/coverage-copay-type", "code": "deductible"}]},  # noqa: E731
                                  "valueMoney": {"value": v, "currency": c}}
        fhir = {"Patient.ndjson": json.dumps({"resourceType": "Patient", "id": "p1", "name": [{"family": "Demo-Mensah", "given": ["Ato"]}]}) + "\n",
                "Coverage.ndjson": "".join(json.dumps(x) + "\n" for x in (cov("k1", [copay, ded(150)]), cov("k2", [copay, ded(150, "USD")]),
                                                                           cov("k3", [copay])))}
        fs = MI.files_in("export.zip", zipped(fhir))
        rows = {r[0]: r for r in {f[0]: f[2] for f in fs}["covers.fhir"]}
        self.assertEqual((rows["k1"][9], rows["k1"][10], rows["k3"][9]), ("150", "GHS", ""))
        res = MI.run(self.conn, self.c(), 1, fs, keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["covers"], 2)
        self.assertEqual((self.cover("DEMO-k1")["deductible_p"], self.cover("DEMO-k1")["coverage_pct"], self.cover("DEMO-k3")["deductible_p"]), (15000, 80, 0))
        self.assertEqual([p["text"] for p in res["problems"]], ["A cover in another currency. Bring it in by hand."])
