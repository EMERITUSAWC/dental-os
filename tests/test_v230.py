"""v0.230: bringing a hospital's records in from a FHIR R4 bulk export (NDJSON). Patient, AllergyIntolerance and Condition are read
into people, the allergies on their medical history (and its alert) and their problem list with ICD-10 codes. Allergies are never
dropped quietly. All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import migrate as MI

ICD = "http://hl7.org/fhir/sid/icd-10"


def nd(*resources):
    return "\n".join(json.dumps(r) for r in resources) + "\n"


PATIENTS = nd(
    {"resourceType": "Patient", "id": "p1", "name": [{"use": "usual", "given": ["Akos"]}, {"use": "official", "family": "Mensah", "given": ["Akosua", "Ama"]}],
     "gender": "female", "birthDate": "1990-03-04", "telecom": [{"system": "phone", "use": "home", "value": "0302123456"},
                                                               {"system": "phone", "use": "mobile", "value": "0244000111"},
                                                               {"system": "email", "value": "akosua@example.com"}],
     "address": [{"line": ["12 Ring Road"], "city": "Accra"}]},
    {"resourceType": "Patient", "id": "p2", "name": [{"family": "Boateng", "given": ["Kojo"]}], "gender": "male", "deceasedBoolean": True},
    {"resourceType": "Patient", "id": "p3", "name": [{"given": ["Nobody"]}]},
)
ALLERGIES = nd(
    {"resourceType": "AllergyIntolerance", "id": "a1", "patient": {"reference": "Patient/p1"}, "criticality": "high",
     "code": {"coding": [{"system": "http://snomed.info/sct", "code": "764146007", "display": "Penicillin"}]},
     "reaction": [{"manifestation": [{"text": "Hives"}, {"coding": [{"display": "Wheeze"}]}]}, {"manifestation": [{"text": "Hives"}]}]},
    {"resourceType": "AllergyIntolerance", "id": "a2", "patient": {"reference": "Patient/p1"}, "code": {"text": "Latex"}},
    {"resourceType": "AllergyIntolerance", "id": "a3", "patient": {"reference": "Patient/p1"}},
    {"resourceType": "AllergyIntolerance", "id": "a4", "patient": {"reference": "Patient/zz"}, "code": {"text": "Sulfa"}},
    {"resourceType": "AllergyIntolerance", "id": "a5", "patient": {"reference": "Group/p1"}, "code": {"text": "Codeine"}},
)
CONDITIONS = nd(
    {"resourceType": "Condition", "id": "c1", "subject": {"reference": "Patient/p1"}, "onsetDateTime": "2019-05-01",
     "code": {"coding": [{"system": ICD, "code": "E11.9", "display": "Type 2 diabetes mellitus without complications"}]},
     "clinicalStatus": {"coding": [{"code": "active"}]}},
    {"resourceType": "Condition", "id": "c2", "subject": {"reference": "Patient/p1"}, "abatementDateTime": "2024-02-10",
     "code": {"coding": [{"system": ICD, "code": "j18.9"}], "text": "Pneumonia"}, "clinicalStatus": {"coding": [{"code": "resolved"}]}},
    {"resourceType": "Condition", "id": "c3", "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": "http://snomed.info/sct", "code": "38341003", "display": "Hypertension"}]}},
    {"resourceType": "Condition", "id": "c4", "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": ICD, "code": "I10"}]}, "clinicalStatus": {"coding": [{"code": "active"}]},
     "verificationStatus": {"coding": [{"code": "confirmed"}]}},
    {"resourceType": "Condition", "id": "c5", "subject": {"reference": "Patient/p1"},
     "code": {"coding": [{"system": ICD, "code": "E11.9"}]}},
    {"resourceType": "Condition", "id": "c6", "subject": {"reference": "Patient/p1"}, "code": {"coding": [{"system": ICD, "code": "Z99"}]},
     "clinicalStatus": {"coding": [{"code": "entered-in-error"}]}},
    {"resourceType": "Condition", "id": "c7", "subject": {"reference": "Patient/p1"}, "code": {"coding": [{"system": ICD, "code": "K02.1"}]},
     "clinicalStatus": {"coding": [{"code": "inactive"}]}, "abatementDateTime": "2023-01-01"},
)
MEDICINES = nd(
    {"resourceType": "MedicationStatement", "id": "m1", "subject": {"reference": "Patient/p1"}, "status": "active",
     "medicationCodeableConcept": {"coding": [{"display": "Metformin 500 mg tablet"}]}, "dosage": [{"text": "One twice a day"}]},
    {"resourceType": "MedicationRequest", "id": "m2", "subject": {"reference": "Patient/p1"}, "status": "unknown",
     "medicationCodeableConcept": {"text": "Amlodipine 5 mg"}, "dosageInstruction": [{"text": "One each morning"}]},
    {"resourceType": "MedicationStatement", "id": "m3", "subject": {"reference": "Patient/p1"}, "status": "completed",
     "medicationCodeableConcept": {"text": "Amoxicillin 500 mg"}},
    {"resourceType": "MedicationRequest", "id": "m4", "subject": {"reference": "Patient/p1"}, "status": "draft",
     "medicationCodeableConcept": {"text": "Ibuprofen"}},
    {"resourceType": "MedicationStatement", "id": "m5", "subject": {"reference": "Patient/p1"}, "status": "active"},
    {"resourceType": "MedicationRequest", "id": "m6", "subject": {"reference": "Patient/p1"}, "status": "stopped",
     "medicationCodeableConcept": {"text": "Diclofenac 50 mg"}},
    {"resourceType": "MedicationStatement", "id": "m7", "subject": {"reference": "Patient/p1"}, "status": "active",
     "medicationCodeableConcept": {"text": "metformin 500 mg tablet"}},
)
OTHER = nd({"resourceType": "Observation", "id": "o1"}, {"resourceType": "Observation", "id": "o2"}, {"resourceType": "Procedure", "id": "e1"})


def export():
    return zipped({"Patient.ndjson": PATIENTS, "AllergyIntolerance.ndjson": ALLERGIES, "Condition.ndjson": CONDITIONS, "Observation.ndjson": OTHER,
                   "MedicationStatement.ndjson": MEDICINES})


class Fhir(Move):
    def files(self):
        return MI.files_in("export.zip", export())

    def akosua(self):
        return self.conn.execute("SELECT * FROM patients WHERE first_name = 'Akosua Ama'").fetchone()

    def test_the_export_is_read_into_tables(self):
        files = self.files()
        self.assertEqual([f[0] for f in files], ["patients.fhir", "allergies.fhir", "diagnoses.fhir", "medicines.fhir", "other resources.fhir"])
        self.assertEqual({f["name"]: f["kind"] for f in MI.describe(files)},
                         {"patients.fhir": "patients", "allergies.fhir": "allergies", "diagnoses.fhir": "diagnoses", "medicines.fhir": "medicines",
                          "other resources.fhir": None})
        p1 = files[0][2][0]
        self.assertEqual(p1, ["p1", "Akosua Ama", "Mensah", "1990-03-04", "Female", "0244000111", "0302123456", "akosua@example.com",
                              "12 Ring Road", "Accra", "active", "", ""])                               # the official name, the mobile first
        self.assertEqual(files[0][2][1][10], "deceased")
        self.assertEqual(files[1][2][0], ["a1", "p1", "Penicillin", "Hives, Wheeze", "high"])
        self.assertEqual(files[2][2][2][2], "")                                                        # no ICD-10 coding
        self.assertEqual(files[3][2][:2], [["m1", "p1", "Metformin 500 mg tablet", "One twice a day", "active"],
                                           ["m3", "p1", "Amoxicillin 500 mg", "", "completed"]])   # statements, then requests
        self.assertEqual(len(files[3][2]), 7)
        self.assertEqual(files[4][2], [["Observation (not a lab result)", "2"], ["Procedure", "1"]])   # since 0.232; an Encounter is read since 0.234
        self.assertEqual(MI.files_in("Patient.ndjson", PATIENTS.encode())[0][0], "patients.fhir")

    def test_a_broken_line_is_refused(self):
        with self.assertRaises(MI.MigrateError) as cm:
            MI.files_in("Patient.ndjson", (PATIENTS + "{not json\n").encode())
        self.assertIn("Line 4 of Patient.ndjson", str(cm.exception))

    def test_bringing_it_in(self):
        before = {t: self.count(t) for t in ("patients", "medical_history", "patient_problems", "patient_alerts")}
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=False)                                # the preview stores nothing
        self.assertEqual({t: self.count(t) for t in before}, before)
        self.assertEqual((res["counts"]["patients"], res["counts"]["allergies"], res["counts"]["diagnoses"]), (2, 2, 4))
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        ak = self.akosua()
        self.assertEqual((ak["last_name"], ak["dob"], ak["gender"], ak["phone"], ak["email"], ak["address"]),
                         ("Mensah", "1990-03-04", "Female", "+233244000111", "akosua@example.com", "12 Ring Road, Accra"))
        kojo = self.conn.execute("SELECT status FROM patients WHERE first_name = 'Kojo'").fetchone()
        self.assertEqual(kojo["status"], "archived")
        hist = self.conn.execute("SELECT allergies FROM medical_history WHERE patient_id = ?", (ak["id"],)).fetchone()[0]
        self.assertEqual(hist, "Penicillin (Hives, Wheeze) [high risk of a severe reaction]; Latex")
        alert = self.conn.execute("SELECT kind, severity, text FROM patient_alerts WHERE patient_id = ? AND active = 1", (ak["id"],)).fetchone()
        self.assertEqual((alert["kind"], alert["severity"], alert["text"]), ("allergy", "critical", hist))
        probs = [tuple(r) for r in self.conn.execute("""SELECT code, title, onset, status, resolved_on FROM patient_problems
                                                         WHERE patient_id = ? ORDER BY code""", (ak["id"],))]
        self.assertEqual(probs, [("E11.9", "Type 2 diabetes mellitus without complications", "2019-05-01", "active", None),
                                 ("I10", "I10", None, "active", None), ("J18.9", "Pneumonia", None, "resolved", "2024-02-10"),
                                 ("K02.1", "K02.1", None, "resolved", "2023-01-01")])
        self.assertEqual(res["skipped"], {"Diagnoses with no ICD-10 code": 1, "Diagnoses entered in error": 1, "Medicines no longer taken": 2,
                                          "Medicines entered in error or never issued": 1})
        meds = self.conn.execute("SELECT medications FROM medical_history WHERE patient_id = ?", (ak["id"],)).fetchone()[0]
        self.assertEqual(meds, "Metformin 500 mg tablet (One twice a day); Amlodipine 5 mg (One each morning)")
        self.assertIn(("medicines", "A medicine with no name."), [(p["kind"], p["text"]) for p in res["problems"]])
        self.assertEqual([c for c in res["count"] if c["kind"] == "medicines"][0]["matched"], 1)       # the same medicine written again
        self.assertEqual([c for c in res["count"] if c["kind"] == "diagnoses"][0]["matched"], 1)
        self.assertEqual([(p["kind"], p["text"]) for p in res["problems"]][:2],
                         [("allergies", "An allergy with no substance named. Check it in the old system."),
                          ("allergies", "The patient is not in the patient file.")])                # allergies come first
        self.assertEqual([p["kind"] for p in res["problems"]][:3], ["allergies"] * 3)                  # a Group is not a person
        self.assertEqual(res["problems"][3]["kind"], "patients")                                      # then in the order read
        self.assertEqual(res["left_files"], [{"name": "other resources.fhir", "rows": 2, "why": "unknown", "missing": []}])
        again = MI.run(self.conn, self.c(), 1, self.files(), keep=True)                                # the same export again adds nothing
        self.assertEqual((again["counts"]["patients"], again["counts"]["allergies"], again["counts"]["diagnoses"], again["counts"]["medicines"]), (0, 0, 0, 0))
        self.assertEqual((again["already"]["patients"], again["already"]["allergies"], again["already"]["diagnoses"]), (2, 2, 5))
        self.assertEqual(self.conn.execute("SELECT allergies FROM medical_history WHERE patient_id = ?", (ak["id"],)).fetchone()[0], hist)

    def test_someone_already_here_gets_the_allergy_once(self):
        pid = self.conn.execute("""INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Akosua Ama', 'Mensah', '1990-03-04',
                                   '+233244000111')""").lastrowid
        self.conn.execute("INSERT INTO medical_history(clinic_id, patient_id, allergies) VALUES (1, ?, 'penicillin, hives')", (pid,))
        self.conn.commit()
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM patients WHERE first_name = 'Akosua Ama'").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT allergies FROM medical_history WHERE patient_id = ?", (pid,)).fetchone()[0], "penicillin, hives; Latex")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM patient_problems WHERE patient_id = ?", (pid,)).fetchone()[0], 4)

    def test_an_allergy_that_does_not_fit_is_a_problem_not_cut(self):
        long = nd({"resourceType": "AllergyIntolerance", "id": "big", "patient": {"reference": "Patient/p1"}, "code": {"text": "A" * 150},
                   "reaction": [{"manifestation": [{"text": "B" * 200}]}]})
        many = "".join(nd({"resourceType": "AllergyIntolerance", "id": f"x{i}", "patient": {"reference": "Patient/p1"},
                           "code": {"text": f"Substance number {i} " + "C" * 150}}) for i in range(6))
        files = MI.files_in("e.zip", zipped({"Patient.ndjson": PATIENTS, "AllergyIntolerance.ndjson": many + long}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        hist = self.conn.execute("SELECT allergies FROM medical_history WHERE patient_id = ?", (self.akosua()["id"],)).fetchone()[0]
        self.assertLessEqual(len(hist), 1000)
        self.assertTrue(any(p["text"].startswith("This allergy does not fit") for p in res["problems"]))
        self.assertEqual(res["problems"][0]["kind"], "allergies")

    def test_plain_csv_files_of_allergies_and_diagnoses(self):
        files = MI.files_in("all.zip", zipped({"patients.csv": "ID,First name,Last name\n9,Esi,Owusu\n",
                                               "allergies.csv": "Patient ID,Allergy,Reaction\n9,Aspirin,Rash\n",
                                               "diagnoses.csv": "Patient ID,ICD10,Diagnosis\n9,K02.1,Caries of dentine\n9,HTN,Raised blood pressure\n"}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        pid = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Esi'").fetchone()[0]
        self.assertEqual(self.conn.execute("SELECT allergies FROM medical_history WHERE patient_id = ?", (pid,)).fetchone()[0], "Aspirin (Rash)")
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT code, title FROM patient_problems WHERE patient_id = ?", (pid,))], [("K02.1", "Caries of dentine")])
        self.assertEqual(res["skipped"], {"Diagnoses with no ICD-10 code": 1})

    def test_the_page_says_so(self):
        self.assertIn("FHIR R4 bulk export", self.page(self.login("mgr"), "/tools/move-in"))
