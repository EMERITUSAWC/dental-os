"""v0.235: imaging reports from a FHIR bulk export (DiagnosticReport in an imaging section) or a plain file come in as history on the
person's imaging page. All data here is made up."""
import base64
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import migrate as MI, privacy

SEC = "http://terminology.hl7.org/CodeSystem/v2-0074"


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


def rep(rid, section, status="final", conclusion=None, text=None, when="2024-02-10T11:20:00Z", exam="Chest X-ray"):
    r = {"resourceType": "DiagnosticReport", "id": rid, "status": status, "category": [{"coding": [{"system": SEC, "code": section}]}],
         "code": {"text": exam}, "subject": {"reference": "Patient/p1"}, "effectiveDateTime": when}
    if conclusion:
        r["conclusion"] = conclusion
    if text:
        r["presentedForm"] = [{"contentType": "text/plain; charset=utf-8", "data": base64.b64encode(text.encode()).decode()}]
    return r


PATIENT = nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Quaye", "given": ["Nana"]}], "birthDate": "1965-01-01"})
REPORTS = nd(
    rep("r1", "RX", conclusion="No active lung disease."),
    rep("r2", "CT", text="Findings: small renal stone on the left.", exam="CT abdomen", status="amended"),
    rep("r3", "US", conclusion="x"),                                               # US is not an imaging section code; counted as not imaging
    rep("r4", "RUS", status="preliminary", conclusion="Draft"),
    rep("r5", "NMR", status="entered-in-error", conclusion="Wrong person"),
    rep("r6", "RAD"),
    rep("r7", "LAB", conclusion="Full blood count normal"),
    rep("r8", "NMR", conclusion="Normal brain.", text="Technique: T1 and T2.", exam="MRI head"),
)


class Imaging(Move):
    def files(self, reports=REPORTS):
        return MI.files_in("export.zip", zipped({"Patient.ndjson": PATIENT, "DiagnosticReport.ndjson": reports}))

    def test_read_into_a_table(self):
        tables = {f[0]: f[2] for f in self.files()}
        rows = tables["imaging reports.fhir"]
        self.assertEqual([r[0] for r in rows], ["r1", "r2", "r4", "r5", "r6", "r8"])
        self.assertEqual(rows[0], ["r1", "p1", "Chest X-ray", "xray", "2024-02-10T11:20:00Z", "final", "No active lung disease."])
        self.assertEqual(rows[1][3:], ["ct", "2024-02-10T11:20:00Z", "amended", "Findings: small renal stone on the left."])
        self.assertEqual(rows[5][6], "Normal brain.\n\nTechnique: T1 and T2.")
        self.assertEqual(tables["other resources.fhir"], [["DiagnosticReport (not imaging: its results come from the Observations)", "2"]])

    def test_brought_in_as_history(self):
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        pid = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Nana'").fetchone()[0]
        got = [tuple(r) for r in self.conn.execute("SELECT exam, modality, done_at, status, report FROM old_imaging_reports WHERE patient_id = ? ORDER BY id", (pid,))]
        self.assertEqual(got, [("Chest X-ray", "xray", "2024-02-10 11:20", "final", "No active lung disease."),
                               ("CT abdomen", "ct", "2024-02-10 11:20", "corrected", "Findings: small renal stone on the left."),
                               ("MRI head", "mri", "2024-02-10 11:20", "final", "Normal brain.\n\nTechnique: T1 and T2.")])
        self.assertEqual(res["skipped"], {"Imaging reports not final": 1, "Imaging reports cancelled or entered in error": 1})
        self.assertIn("An imaging report with no words in it.", [p["text"] for p in res["problems"]])
        self.assertEqual((self.count("imaging_orders"), self.count("procedures") - self._procs), (0, 0))      # no order and no charge
        again = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertEqual((again["counts"]["imaging"], again["already"]["imaging"]), (0, 3))

    def setUp(self):
        super().setUp()
        self._procs = self.count("procedures")

    def test_a_preview_changes_nothing(self):
        res = MI.run(self.conn, self.c(), 1, self.files())
        self.assertEqual(res["counts"]["imaging"], 3)
        self.assertEqual(self.count("old_imaging_reports"), 0)

    def test_a_long_report_is_cut_and_says_so(self):
        res = MI.run(self.conn, self.c(), 1, self.files(nd(rep("big", "RX", conclusion="a" * (MI.REPORT_CAP + 5)))), keep=True)
        text = self.conn.execute("SELECT report FROM old_imaging_reports").fetchone()[0]
        self.assertTrue(text.endswith(MI.CUT_NOTE + "]"))
        self.assertEqual(text[:MI.REPORT_CAP], "a" * MI.REPORT_CAP)
        self.assertEqual(res["counts"]["imaging"], 1)

    def test_a_plain_csv_of_reports(self):
        files = MI.files_in("all.zip", zipped({"patients.csv": "ID,First name,Last name\n9,Esi,Owusu\n",
                                               "radiology.csv": "Patient ID,Exam,Modality,Date,Report\n9,Panoramic,OPG,05/03/2024,Bone levels normal.\n"
                                                                "9,Knee,Something,06/03/2024,Small effusion.\n"}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        got = [tuple(r) for r in self.conn.execute("SELECT exam, modality, done_at FROM old_imaging_reports ORDER BY id")]
        self.assertEqual(got, [("Panoramic", "opg", "2024-03-05 00:00"), ("Knee", "other", "2024-03-06 00:00")])

    def test_shown_on_the_imaging_page_and_in_the_record_export(self):
        MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        pid = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Nana'").fetchone()[0]
        self.assertIn("old_imaging_reports", privacy.DIRECT)
        page = self.page(self.login("dent"), f"/imagingorders/patient/{pid}")
        self.assertIn("Reports from the old system", page)
        self.assertIn("No active lung disease.", page)
        self.assertIn("Normal brain.\n\nTechnique: T1 and T2.", page)

    def test_another_clinic_sees_nothing(self):
        MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        pid = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Nana'").fetchone()[0]
        from dental_os.services import imagingorders as IO
        self.assertEqual(len(IO.old_reports(self.conn, 1, pid)), 3)
        self.assertEqual(IO.old_reports(self.conn, 2, pid), [])

    def test_words_typed_are_shown_as_text(self):
        MI.run(self.conn, self.c(), 1, self.files(nd(rep("h", "RX", conclusion="<b>bold</b>"))), keep=True)
        pid = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Nana'").fetchone()[0]
        page = self.page(self.login("dent"), f"/imagingorders/patient/{pid}")
        self.assertIn("&lt;b&gt;bold&lt;/b&gt;", page)
