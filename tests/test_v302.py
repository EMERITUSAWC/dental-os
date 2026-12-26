"""v0.302: patients' insurance covers, NHIS included, come in from a covers file or FHIR Coverage resources, with the member number
and the share the payer pays. The share is never guessed. A claim brought in with them is tied to the cover. All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from tests.test_v301 import PATIENTS, TREATMENT
from dental_os.services import insurance as INS, migrate as MI

COVERS = ("Cover ID,Patient ID,Payer,Member number,Share,Valid from,Valid to,Holder,Status\n"
          "v1,1,NHIS,DEMO-NHIS-0101,100,2026-01-01,2099-12-31,,active\n"
          "v2,2,Acme Health,DEMO-ACME-7,80%,,,Demo Employer Ltd,\n"
          "v3,2,Acme Health,DEMO-ACME-6,80,2024-01-01,2025-12-31,,\n"
          "v4,2,Star Assurance,DEMO-STAR-1,,,,,active\n"
          "v5,2,Star Assurance,DEMO-STAR-2,120,,,,active\n"
          "v6,2,Star Assurance,DEMO-STAR-3,50,2026-05-01,2026-04-01,,active\n"
          "v7,2,Star Assurance,DEMO-STAR-4,50,,,,ended\n"
          "v8,2,Star Assurance,DEMO-STAR-5,50,,,,lost\n"
          "v9,2,,DEMO-X,50,,,,active\n"
          "v10,1,NHIS,DEMO-NHIS-0101,100,,,,active\n"
          "v11,2,Star Assurance,DEMO-STAR-6,50,soon,,,active\n"
          "v12,1,Acme Health,DEMO-ACME-8,70.0,,,,draft\n")
CLAIMS = "Claim ID,Patient ID,Payer,Sent on,Claimed,Status,Treatment\nc1,1,NHIS,2026-11-05,250,sent,t1;t2\n"


def files(covers=COVERS):
    return MI.files_in("old.zip", zipped({"patients.csv": PATIENTS, "treatment.csv": TREATMENT, "covers.csv": covers, "claims.csv": CLAIMS}))


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


def coverage(cid, payor, status="active", copay=None, sub_id="DEMO-NHIS-9", end=None):
    r = {"resourceType": "Coverage", "id": cid, "status": status, "beneficiary": {"reference": "Patient/p1"}, "payor": payor,
         "subscriberId": sub_id, "period": {"start": "2026-01-01"} | ({"end": end} if end else {})}
    if copay is not None:
        r["costToBeneficiary"] = [{"type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/coverage-copay-type", "code": "copaypct"}]},
                                   "valueQuantity": {"value": copay, "unit": "%"}}]
    return r


FHIR = {"Patient.ndjson": nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Demo-Mensah", "given": ["Ato"]}]}),
        "Organization.ndjson": nd({"resourceType": "Organization", "id": "o1", "name": "NHIS"}),
        "Coverage.ndjson": nd(coverage("k1", [{"reference": "Organization/o1"}], copay=0),
                              coverage("k2", [{"display": "Star Assurance"}], copay=25, sub_id="DEMO-STAR-9"),
                              coverage("k3", [{"display": "Gold Cover"}], sub_id="DEMO-GOLD-1"),
                              coverage("k4", [{"reference": "Patient/p1"}]),
                              coverage("k5", [{"display": "Old Cover"}], status="cancelled", copay=10),
                              coverage("k6", [{"display": "Half Cover"}], copay=12.5, sub_id="DEMO-HALF-1"))}


class Covers(Move):
    def covers(self):
        return {r["member_no"]: r for r in self.conn.execute("""SELECT c.*, p.name AS payer FROM patient_cover c JOIN payers p ON p.id = c.payer_id
                                                                WHERE c.clinic_id = 1 AND c.active = 1""")}

    def test_covers_in_force_come_in_and_the_rest_are_counted(self):
        res = MI.run(self.conn, self.c(), 1, files(), keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["covers"], 2)
        self.assertEqual(res["already"]["covers"], 1)                                           # v10 is the same card as v1
        self.assertEqual(res["skipped"], {"Covers that have run out": 1, "Covers with no share given (add the share by hand)": 1,
                                          "Covers ended, cancelled or entered in error": 1, "Covers not yet in force": 1})
        texts = sorted(p["text"] for p in res["problems"] if p["kind"] == "covers")
        self.assertEqual(texts, sorted(["The share should be a whole number from 0 to 100.", "The end date is before the start date.",
                                        "A cover whose status is not known. Give active or ended.", "A cover needs the payer's name.",
                                        "A date on the cover could not be read."]))
        got = self.covers()
        self.assertEqual((got["DEMO-NHIS-0101"]["payer"], got["DEMO-NHIS-0101"]["coverage_pct"], got["DEMO-NHIS-0101"]["valid_from"],
                          got["DEMO-NHIS-0101"]["valid_to"]), ("NHIS", 100, "2026-01-01", "2099-12-31"))
        self.assertEqual((got["DEMO-ACME-7"]["coverage_pct"], got["DEMO-ACME-7"]["holder_name"], got["DEMO-ACME-7"]["valid_from"]),
                         (80, "Demo Employer Ltd", None))
        claim = self.conn.execute("SELECT cover_id FROM claims WHERE clinic_id = 1 AND payer_ref = 'c1'").fetchone()
        self.assertEqual(claim["cover_id"], got["DEMO-NHIS-0101"]["id"])                       # the claim is tied to the cover
        self.assertEqual(INS.unclaimed(self.conn, 1, got["DEMO-NHIS-0101"]["patient_id"], "claim", got["DEMO-NHIS-0101"]["id"])[0]["fee_p"], 8000)
        again = MI.run(self.conn, self.c(), 1, files(), keep=True)
        self.balanced(again)
        self.assertEqual((again["counts"]["covers"], again["already"]["covers"]), (0, 3))

    def test_a_cover_already_here_is_not_doubled(self):
        MI.run(self.conn, self.c(), 1, MI.files_in("patients.csv", PATIENTS.encode()), keep=True)
        pid = self.conn.execute("SELECT new_id FROM migration_links WHERE clinic_id = 1 AND kind = 'patients' AND source_id = '1'").fetchone()[0]
        payer = INS.save_payer(self.conn, self.c(), 1, None, "NHIS", "government", True, "", "", "")
        mine = INS.add_cover(self.conn, self.c(), 1, pid, payer, "demo-nhis-0101", "", 100, None, None, None)
        self.conn.commit()
        res = MI.run(self.conn, self.c(), 1, files("Cover ID,Patient ID,Payer,Member number,Share\nv1,1,nhis,DEMO-NHIS-0101,90\n"), keep=True)
        self.balanced(res)
        self.assertEqual((res["counts"]["covers"], res["already"]["covers"]), (0, 1))
        self.assertEqual([c["id"] for c in self.covers().values()], [mine])

    def test_an_archived_patient_is_a_problem_not_a_crash(self):
        MI.run(self.conn, self.c(), 1, MI.files_in("patients.csv", PATIENTS.encode()), keep=True)
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE clinic_id = 1 AND last_name = 'Demo-Nkrumah'")
        self.conn.commit()
        res = MI.run(self.conn, self.c(), 1, files("Cover ID,Patient ID,Payer,Member number,Share\nv2,2,Acme Health,DEMO-ACME-7,80\n"), keep=True)
        self.balanced(res)
        self.assertIn("That patient was not found, or is archived.", [p["text"] for p in res["problems"]])

    def test_fhir_coverage(self):
        fs = MI.files_in("export.zip", zipped(FHIR))
        rows = {r[0]: r for r in {f[0]: f[2] for f in fs}["covers.fhir"]}
        self.assertEqual(rows["k1"][2:9], ["NHIS", "DEMO-NHIS-9", "100", "2026-01-01", "", "", "active"])
        self.assertEqual((rows["k2"][2], rows["k2"][4]), ("Star Assurance", "75"))
        self.assertEqual((rows["k3"][4], rows["k4"][8], rows["k5"][8], rows["k6"][4]), ("", "selfpay", "cancelled", ""))
        res = MI.run(self.conn, self.c(), 1, fs, keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["covers"], 2)
        self.assertEqual(res["skipped"], {"Covers with no share given (add the share by hand)": 2, "Covers paid by the person themselves": 1,
                                          "Covers ended, cancelled or entered in error": 1})
        self.assertEqual(self.covers()["DEMO-STAR-9"]["coverage_pct"], 75)
