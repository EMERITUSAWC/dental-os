"""v0.239: claims sent in the old system and still waiting for payment come in as sent claims, from a claims file or FHIR Claim
resources, so the payer's money is recorded against them and the same work cannot be claimed twice. All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import ghclaims, insurance as INS, migrate as MI

PATIENTS = "Patient ID,First name,Last name\n1,Kwesi,Demo-Arthur\n2,Efia,Demo-Nkrumah\n"
TREATMENT = ("ID,Patient ID,Code,Description,Status,Date,Fee\nt1,1,D7140,Extraction,done,2026-11-02,150\nt2,1,D2140,Filling,done,2026-11-02,100\n"
             "t3,1,D1110,Scale and polish,done,2026-11-20,80\nt4,2,D0120,Check-up,done,2026-11-05,60\n")
CLAIMS = ("Claim ID,Patient ID,Payer,Sent on,Claimed,Expected,Paid,Status,Treatment,Currency\n"
          "c1,1,NHIS,2026-11-05,250,,,sent,t1;t2,\n"
          "c2,2,Acme Health,2026-11-10,400,300,100,partly paid,,\n"
          "c3,2,Acme Health,2026-10-01,90,,90,paid,,\n"
          "c4,2,Acme Health,2026-10-02,90,,,U,,\n"
          "c5,2,Acme Health,2026-10-03,90,,,rejected,,\n"
          "c6,2,Acme Health,2026-10-04,90,,,maybe,,\n"
          "c7,2,Acme Health,,90,,,sent,,\n"
          "c8,2,Acme Health,2026-10-05,90,120,,sent,,\n"
          "c9,1,nhis,2026-11-25,80,,,S,t1 t99 t3,\n"
          "c10,2,Acme Health,2026-10-06,90,,,sent,,USD\n"
          "c11,2,Acme Health,2026-10-07,300,300,300,sent,,\n"
          "c12,9,Acme Health,2026-10-08,90,,,sent,,\n")


def csv_files(claims=CLAIMS):
    return MI.files_in("old.zip", zipped({"patients.csv": PATIENTS, "treatment.csv": TREATMENT, "claims.csv": claims}))


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


def claim(cid, status="active", use="claim", insurer=None, total=120.0, created="2026-11-30T09:00:00Z", items=None):
    r = {"resourceType": "Claim", "id": cid, "status": status, "use": use, "patient": {"reference": "Patient/p1"}, "created": created,
         "insurance": [{"sequence": 1, "focal": True, "coverage": {"display": "Coverage on file"}}], "identifier": [{"value": "OLD-" + cid}]}
    r["insurer"] = insurer if insurer is not None else {"reference": "Organization/o1"}
    if total is not None:
        r["total"] = {"value": total, "currency": "GHS"}
    if items:
        r["item"] = items
    return r


FHIR = {"Patient.ndjson": nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Demo-Mensah", "given": ["Ato"]}]}),
        "Organization.ndjson": nd({"resourceType": "Organization", "id": "o1", "name": "National Health Insurance Scheme"},
                                  {"resourceType": "Organization", "id": "o2", "name": "Demo Hospital"}),
        "Claim.ndjson": nd(claim("a"), claim("b"), claim("c"), claim("d", use="preauthorization"), claim("e", status="cancelled"), claim("h", status="entered-in-error"),
                           claim("f", insurer={"display": "Star Assurance"}, total=None,
                                 items=[{"sequence": 1, "productOrService": {"text": "X"}, "net": {"value": 30, "currency": "GHS"}},
                                        {"sequence": 2, "productOrService": {"text": "Y"}, "net": {"value": 20, "currency": "GHS"}}]),
                           claim("g", insurer={}, total=40.0)),
        "ClaimResponse.ndjson": nd({"resourceType": "ClaimResponse", "id": "rb", "request": {"reference": "Claim/b"}, "outcome": "partial",
                                    "payment": {"amount": {"value": 50, "currency": "GHS"}}},
                                   {"resourceType": "ClaimResponse", "id": "rc", "request": {"reference": "Claim/c"}, "outcome": "complete",
                                    "payment": {"amount": {"value": 120, "currency": "GHS"}}},
                                   {"resourceType": "ClaimResponse", "id": "rz", "request": {"reference": "Claim/zz"}, "outcome": "queued"},
                                   {"resourceType": "ClaimResponse", "id": "rn", "outcome": "queued"})}


class OpenClaims(Move):
    def claim(self, ref):
        return self.conn.execute("SELECT c.*, p.name AS payer FROM claims c JOIN payers p ON p.id = c.payer_id WHERE c.clinic_id = 1 AND c.payer_ref = ?",
                                 (ref,)).fetchone()

    def test_open_claims_come_in_and_the_rest_are_counted(self):
        res = MI.run(self.conn, self.c(), 1, csv_files(), keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["claims"], 3)
        self.assertEqual(res["skipped"], {"Claims already paid in full": 2, "Claims never sent to the payer": 1,
                                          "Claims rejected, cancelled or entered in error": 1})
        texts = sorted(p["text"] for p in res["problems"] if p["kind"] == "claims")
        self.assertEqual(texts, sorted(["A claim whose status is not known. Give sent, partly paid, paid or rejected.", "A claim needs the day it was sent.",
                                        "The amount expected is more than the amount claimed.", "A claim in another currency. Bring it in by hand.",
                                        "The patient is not in the patient file."]))
        c1, c2, c9 = self.claim("c1"), self.claim("c2"), self.claim("c9")
        self.assertEqual((c1["status"], c1["submitted_on"], c1["total_fee_p"], c1["estimate_p"], c1["paid_p"], c1["payer"], c1["kind"]),
                         ("submitted", "2026-11-05", 25000, 25000, 0, "NHIS", "claim"))
        self.assertEqual((c2["status"], c2["estimate_p"], c2["paid_p"], c2["payer"]), ("partly_paid", 30000, 10000, "Acme Health"))
        self.assertIn("Paid there so far: 100.00.", c2["note"])
        self.assertEqual(c9["payer_id"], c1["payer_id"])                           # the same NHIS, whatever the case
        nhis = self.conn.execute("SELECT * FROM payers WHERE id = ?", (c1["payer_id"],)).fetchone()
        self.assertEqual((nhis["kind"], nhis["needs_dx"], nhis["contracted"]), ("government", 1, 1))    # set up as the NHIS starter does
        self.assertEqual(self.conn.execute("SELECT kind FROM payers WHERE id = ?", (c2["payer_id"],)).fetchone()["kind"], "insurer")
        items = self.conn.execute("SELECT ci.estimate_p, ci.fee_p FROM claim_items ci WHERE ci.claim_id = ? ORDER BY ci.id", (c1["id"],)).fetchall()
        self.assertEqual([tuple(i) for i in items], [(15000, 15000), (10000, 10000)])
        self.assertEqual([tuple(i) for i in self.conn.execute("SELECT estimate_p, fee_p FROM claim_items WHERE claim_id = ?", (c9["id"],))], [(8000, 8000)])
        self.assertEqual(res["claim_lines_unmatched"], 2)                         # t1 is on c1 already, and t99 was never in the file
        self.assertEqual(INS.awaiting_total(self.conn, 1), 25000 + 20000 + 8000)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payments WHERE clinic_id = 1").fetchone()[0], 0)   # no money made here
        again = MI.run(self.conn, self.c(), 1, csv_files(), keep=True)
        self.balanced(again)
        self.assertEqual((again["counts"]["claims"], again["already"]["claims"]), (0, 3))

    def test_expected_shared_over_the_lines(self):
        claims = "Claim ID,Patient ID,Payer,Sent on,Claimed,Expected,Status,Treatment\nk1,1,NHIS,2026-11-05,250,100,sent,t1;t2\n"
        MI.run(self.conn, self.c(), 1, csv_files(claims), keep=True)
        got = [r[0] for r in self.conn.execute("SELECT estimate_p FROM claim_items WHERE claim_id = ? ORDER BY id", (self.claim("k1")["id"],))]
        self.assertEqual(got, [6000, 4000])

    def test_the_same_work_cannot_be_claimed_again(self):
        MI.run(self.conn, self.c(), 1, csv_files(), keep=True)
        c1 = self.claim("c1")
        cover = INS.add_cover(self.conn, self.c(), 1, c1["patient_id"], c1["payer_id"], "DEMO-NHIS-1", "", 100, None, "2026-01-01", None)
        left = {r["fee_p"] for r in INS.unclaimed(self.conn, 1, c1["patient_id"], "claim", cover)}
        self.assertEqual(left, set())                                             # t1 and t2 on c1, t3 on c9
        self.conn.execute("UPDATE claims SET status = 'rejected' WHERE id = ?", (c1["id"],))
        left = {r["fee_p"] for r in INS.unclaimed(self.conn, 1, c1["patient_id"], "claim", cover)}
        self.assertEqual(left, {15000, 10000})

    def test_a_payment_closes_the_claim(self):
        self.conn.execute("UPDATE clinics SET payment_methods = 'cash,insurance' WHERE id = 1")
        MI.run(self.conn, self.c(), 1, csv_files(), keep=True)
        c2 = self.claim("c2")
        INS.record_payer_payment(self.conn, self.c(), 1, c2["id"], 20000, "DEMO-REMIT-1")
        self.assertEqual(self.claim("c2")["status"], "paid")

    def test_an_nhis_already_here_is_used(self):
        pid = ghclaims.add_nhis(self.conn, self.c(), 1)
        self.conn.commit()
        MI.run(self.conn, self.c(), 1, csv_files(), keep=True)
        self.assertEqual(self.claim("c1")["payer_id"], pid)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payers WHERE clinic_id = 1 AND lower(name) = 'nhis'").fetchone()[0], 1)

    def test_a_payer_already_here_is_used_whatever_the_name_says(self):
        nhis = ghclaims.add_nhis(self.conn, self.c(), 1)
        acme = INS.save_payer(self.conn, self.c(), 1, None, "Acme Health", "insurer", False, "", "", "")
        self.conn.commit()
        claims = ("Claim ID,Patient ID,Payer,Sent on,Claimed,Status\nn1,1,National Health Insurance Scheme,2026-11-05,50,sent\n"
                  "n2,2,ACME HEALTH,2026-11-05,60,sent\n")
        res = MI.run(self.conn, self.c(), 1, csv_files(claims), keep=True)
        self.balanced(res)
        self.assertEqual((self.claim("n1")["payer_id"], self.claim("n2")["payer_id"]), (nhis, acme))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM payers WHERE clinic_id = 1").fetchone()[0], 2)

    def test_a_cover_here_is_used(self):
        MI.run(self.conn, self.c(), 1, MI.files_in("patients.csv", PATIENTS.encode()), keep=True)
        nhis = ghclaims.add_nhis(self.conn, self.c(), 1)
        pid = self.conn.execute("SELECT new_id FROM migration_links WHERE clinic_id = 1 AND kind = 'patients' AND source_id = '1'").fetchone()[0]
        cover = INS.add_cover(self.conn, self.c(), 1, pid, nhis, "DEMO-NHIS-1", "", 100, None, "2026-01-01", None)
        self.conn.commit()
        MI.run(self.conn, self.c(), 1, csv_files("Claim ID,Patient ID,Payer,Sent on,Claimed,Status\nm1,1,NHIS,2026-11-05,50,sent\n"), keep=True)
        self.assertEqual(self.claim("m1")["cover_id"], cover)

    def test_fhir_claims(self):
        files = MI.files_in("export.zip", zipped(FHIR))
        tables = {f[0]: f[2] for f in files}
        rows = {r[0]: r for r in tables["claims.fhir"]}
        self.assertEqual(rows["a"][2:9], ["National Health Insurance Scheme", "2026-11-30T09:00:00Z", "120.0", "", "", "active", "OLD-a"])
        self.assertEqual((rows["b"][6], rows["b"][7]), ("50", "partial"))
        self.assertEqual(rows["c"][7], "complete")
        self.assertEqual((rows["d"][7], rows["e"][7]), ("preauthorization", "cancelled"))
        self.assertEqual((rows["f"][2], rows["f"][4]), ("Star Assurance", "50.0"))
        self.assertEqual(sorted(tables["other resources.fhir"]), [["ClaimResponse (its claim is not in the export)", "1"],
                                                                 ["ClaimResponse (names no claim)", "1"], ["Organization (not a payer on a claim or cover)", "1"]])
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["claims"], 3)
        self.assertEqual(res["skipped"], {"Claims the payer has already answered in full": 1, "Pre-authorisations and estimates, not claims": 1,
                                          "Claims rejected, cancelled or entered in error": 2})
        self.assertEqual([p["text"] for p in res["problems"]], ["A claim needs the payer's name."])
        b = self.claim("OLD-b")
        self.assertEqual((b["status"], b["paid_p"], b["estimate_p"], b["submitted_on"], b["payer"]), ("partly_paid", 5000, 12000, "2026-11-30", "NHIS"))
        self.assertEqual(self.claim("OLD-f")["payer"], "Star Assurance")
