"""v0.233: vital signs from a FHIR bulk export (vital-signs Observations) come in on the vitals record, readings taken at the same time
for the same person together. All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import migrate as MI

VS = [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs"}]}]
L = "http://loinc.org"


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


def obs(oid, code, value=None, unit="/min", when="2024-06-01T10:15:00Z", status="final", components=None):
    r = {"resourceType": "Observation", "id": oid, "status": status, "category": VS, "subject": {"reference": "Patient/p1"},
         "code": {"coding": [{"system": L, "code": code}]}, "effectiveDateTime": when}
    if value is not None:
        r["valueQuantity"] = {"value": value, "unit": unit}
    if components:
        r["component"] = [{"code": {"coding": [{"system": L, "code": c}]}, "valueQuantity": {"value": v, "unit": "mm[Hg]"}} for c, v in components]
    return r


PATIENT = nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Addo", "given": ["Kweku"]}], "birthDate": "1970-07-07"})
VITALS = nd(
    obs("bp", "85354-9", components=[("8480-6", 142), ("8462-4", 91)]),
    obs("hr", "8867-4", 76),
    obs("t", "8310-5", 100.4, unit="[degF]"),
    obs("sat", "59408-5", 97, unit="%"),
    obs("rr", "9279-1", 18),
    obs("wt", "29463-7", 70, unit="kg"),
    obs("hr2", "8867-4", 300, when="2024-06-02T09:00:00Z"),
    obs("hr3", "8867-4", 88, when="2024-06-02T09:00:00Z", status="entered-in-error"),
    obs("hr4", "8867-4", 64, when=""),
    obs("t2", "8310-5", 37.2, unit="Cel", when="2024-06-03"),
)
SOCIAL = nd({"resourceType": "Observation", "id": "s1", "status": "final", "subject": {"reference": "Patient/p1"},
             "category": [{"coding": [{"code": "social-history"}]}], "code": {"coding": [{"system": L, "code": "72166-2"}]}})


class Vitals(Move):
    def files(self):
        return MI.files_in("export.zip", zipped({"Patient.ndjson": PATIENT, "Observation.ndjson": VITALS + SOCIAL}))

    def test_read_into_a_table(self):
        tables = {f[0]: f[2] for f in self.files()}
        rows = tables["vital signs.fhir"]
        self.assertEqual(len(rows), 10)
        self.assertEqual(tables["other resources.fhir"], [["Observation (not a lab result)", "1"]])     # social history is not a vital sign
        self.assertEqual(rows[0], ["bp", "p1", "2024-06-01T10:15:00Z", "142", "91", "", "", "", "", ""])
        self.assertEqual(rows[2][6], "38.0")                                                           # 100.4 F is 38.0 C
        self.assertEqual(rows[3][7], "97")                                                             # the older SpO2 code is read
        self.assertEqual(rows[5][9], "no place")
        self.assertEqual(rows[7][9], "not final")

    def test_brought_in_together(self):
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        pid = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Kweku'").fetchone()[0]
        got = [tuple(r) for r in self.conn.execute("""SELECT taken_at, bp_systolic, bp_diastolic, pulse, temperature_c, spo2, resp_rate, note
                                                       FROM vitals WHERE patient_id = ? ORDER BY taken_at""", (pid,))]
        self.assertEqual(got, [("2024-06-01 10:15", 142, 91, 76, 38.0, 97, 18, "From the old system"),
                               ("2024-06-03 00:00", None, None, None, 37.2, None, None, "From the old system")])
        self.assertEqual(res["counts"]["vitals"], 6)
        self.assertEqual(res["skipped"], {"Readings the vitals record has no place for": 1, "Readings not final or entered in error": 1})
        texts = [p["text"] for p in res["problems"]]
        self.assertIn("A reading outside what the vitals form takes. Check it in the old system.", texts)
        self.assertIn("A reading with no date.", texts)
        again = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertEqual((again["counts"]["vitals"], again["already"]["vitals"]), (0, 6))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM vitals WHERE patient_id = ?", (pid,)).fetchone()[0], 2)

    def test_a_plain_csv_of_vital_signs(self):
        files = MI.files_in("all.zip", zipped({"patients.csv": "ID,First name,Last name\n9,Esi,Owusu\n",
                                               "vital signs.csv": "Patient ID,Date,Systolic,Diastolic,Pulse\n9,05/03/2024 14:20,120,80,70\n"}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        r = self.conn.execute("SELECT taken_at, bp_systolic, bp_diastolic, pulse FROM vitals WHERE note = 'From the old system'").fetchone()
        self.assertEqual(tuple(r), ("2024-03-05 14:20", 120, 80, 70))
