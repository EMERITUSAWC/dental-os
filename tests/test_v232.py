"""v0.232: lab results from a FHIR bulk export (laboratory Observations) come in as history: shown with the person's results, marked as from
the old system, with no task to review them. All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import hl7inbound as HI, migrate as MI

LAB = [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory"}]}]


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


PATIENT = nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Quaye", "given": ["Naa"]}], "birthDate": "1985-01-02"})
OBS = nd(
    {"resourceType": "Observation", "id": "o1", "status": "final", "category": LAB, "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": "urn:lab:local", "code": "HB"}, {"system": "http://loinc.org", "code": "718-7", "display": "Hemoglobin [Mass/volume] in Blood"}]},
     "valueQuantity": {"value": 9.8, "unit": "g/dL"}, "referenceRange": [{"low": {"value": 12}, "high": {"value": 16}}],
     "interpretation": [{"coding": [{"code": "L"}]}], "effectiveDateTime": "2024-03-05T08:30:00+00:00"},
    {"resourceType": "Observation", "id": "o2", "status": "amended", "category": LAB, "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": "urn:local", "code": "MPS"}], "text": "Malaria parasites"}, "valueString": "Not seen",
     "referenceRange": [{"text": "Not seen"}], "effectiveDateTime": "2024-03-05"},
    {"resourceType": "Observation", "id": "o3", "status": "final", "category": LAB, "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": "http://loinc.org", "code": "882-1"}], "text": "ABO and Rh group"},
     "valueCodeableConcept": {"text": "O Rh positive"}},
    {"resourceType": "Observation", "id": "o4", "status": "registered", "category": LAB, "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": "http://loinc.org", "code": "2345-7"}]}},
    {"resourceType": "Observation", "id": "o5", "status": "entered-in-error", "category": LAB, "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": "http://loinc.org", "code": "2345-7"}]}, "valueQuantity": {"value": 5}},
    {"resourceType": "Observation", "id": "o6", "status": "final", "category": LAB, "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": "http://loinc.org", "code": "2345-7"}]}},
    {"resourceType": "Observation", "id": "o7", "status": "final", "category": LAB, "subject": {"reference": "Patient/p1"},
     "code": {"text": "No code"}, "valueString": "x"},
    {"resourceType": "Observation", "id": "v1", "status": "final", "subject": {"reference": "Patient/p1"},
     "category": [{"coding": [{"code": "vital-signs"}]}], "code": {"coding": [{"system": "http://loinc.org", "code": "8867-4"}]}, "valueQuantity": {"value": 80}},
)


class Results(Move):
    def files(self):
        return MI.files_in("export.zip", zipped({"Patient.ndjson": PATIENT, "Observation.ndjson": OBS}))

    def test_read_into_a_table(self):
        files = self.files()
        res = {f[0]: f[2] for f in files}
        self.assertEqual(res["results.fhir"][0], ["o1", "p1", "718-7", "Hemoglobin [Mass/volume] in Blood", "9.8", "g/dL", "12-16", "L", "final",
                                                   "2024-03-05T08:30:00+00:00"])
        self.assertEqual(res["results.fhir"][1][2:8], ["MPS", "Malaria parasites", "Not seen", "", "Not seen", ""])
        self.assertEqual(res["results.fhir"][2][4], "O Rh positive")
        self.assertEqual(len(res["results.fhir"]), 7)
        self.assertNotIn("other resources.fhir", res)                                                  # since 0.233 the pulse is a vital sign
        self.assertEqual(res["vital signs.fhir"][0][:6], ["v1", "p1", "", "", "", "80"])
        self.assertEqual({f["name"]: f["kind"] for f in MI.describe(files)}["results.fhir"], "results")

    def test_brought_in_as_history(self):
        tasks = self.count("tasks")
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["results"], 3)
        self.assertEqual(res["skipped"], {"Results not yet reported": 1, "Results entered in error": 1, "Results with no value": 1})
        self.assertIn("A result with no test code.", [p["text"] for p in res["problems"]])
        pid = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Naa'").fetchone()[0]
        rows = {r["code"]: r for r in self.conn.execute("SELECT * FROM external_results WHERE patient_id = ?", (pid,))}
        hb = rows["718-7"]
        self.assertEqual((hb["source"], hb["value"], hb["units"], hb["ref_range"], hb["flag"], hb["status"], hb["observed_at"], hb["note"]),
                         ("Old system (move-in)", "9.8", "g/dL", "12-16", "L", "final", "2024-03-05 08:30", "From the old system"))
        self.assertEqual((rows["MPS"]["status"], rows["MPS"]["observed_at"]), ("corrected", "2024-03-05 00:00"))
        self.assertIsNone(rows["882-1"]["observed_at"])
        self.assertEqual(self.count("tasks"), tasks)                                                  # nothing to review
        groups = HI.results_for_patient(self.conn, 1, pid)
        self.assertEqual([(g["title"], len(g["rows"])) for g in groups], [("From the old system", 3)])
        again = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertEqual((again["counts"]["results"], again["already"]["results"]), (0, 3))
        page = self.page(self.login("dent"), f"/patients/{pid}/results")
        self.assertIn("From the old system", page)
        self.assertIn("9.8", page)

    def test_a_plain_csv_of_results(self):
        files = MI.files_in("all.zip", zipped({"patients.csv": "ID,First name,Last name\n9,Esi,Owusu\n",
                                               "lab results.csv": "Patient ID,Test code,Test name,Result,Units,Date\n9,GLU,Fasting glucose,5.4,mmol/L,05/03/2024\n"}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        r = self.conn.execute("SELECT code, value, observed_at FROM external_results WHERE code = 'GLU'").fetchone()
        self.assertEqual(tuple(r), ("GLU", "5.4", "2024-03-05 00:00"))
