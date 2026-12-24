"""v0.237: staff from a FHIR bulk export (Practitioner) come in with the clinic's people who treat patients, and a visit brought in
names its clinician (the attender, else the primary performer, else the first practitioner). All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import migrate as MI

PT = "http://terminology.hl7.org/CodeSystem/v3-ParticipationType"


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


def prac(pid, given, family, active=True):
    return {"resourceType": "Practitioner", "id": pid, "active": active, "name": [{"use": "official", "prefix": ["Dr"], "given": [given], "family": family}]}


def who(pid, role=None):
    p = {"individual": {"reference": f"Practitioner/{pid}"}}
    if role:
        p["type"] = [{"coding": [{"system": PT, "code": role}]}]
    return p


def enc(eid, people, start="2024-03-01T09:00:00Z"):
    return {"resourceType": "Encounter", "id": eid, "status": "finished", "class": {"code": "AMB"}, "subject": {"reference": "Patient/p1"},
            "period": {"start": start, "end": start.replace("09:00", "09:30")}, "participant": people}


PATIENT = nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Ankrah", "given": ["Dede"]}], "birthDate": "1992-04-04"})
STAFF = nd(prac("d1", "Kofi", "Amankwah"), prac("d2", "Akua", "Sarpong"), prac("d3", "Old", "Hand", active=False))
VISITS = nd(enc("e1", [who("d2", "PPRF"), who("d1", "ATND")]), enc("e2", [who("d2", "CON"), who("d1", "PPRF")], start="2024-03-02T09:00:00Z"),
            enc("e3", [who("d3")], start="2024-03-03T09:00:00Z"), enc("e4", [], start="2024-03-04T09:00:00Z"))


class Staff(Move):
    def files(self):
        return MI.files_in("export.zip", zipped({"Patient.ndjson": PATIENT, "Practitioner.ndjson": STAFF, "Encounter.ndjson": VISITS}))

    def test_read_into_a_table(self):
        tables = {f[0]: f[2] for f in self.files()}
        self.assertEqual(tables["staff.fhir"], [["d1", "Kofi", "Amankwah", ""], ["d2", "Akua", "Sarpong", ""], ["d3", "Old", "Hand", "false"]])
        self.assertEqual([r[11] for r in tables["visits.fhir"]], ["d1", "d1", "d3", ""])
        self.assertEqual(next(f["kind"] for f in MI.describe(self.files(), {}) if f["name"] == "staff.fhir"), "providers")

    def test_each_visit_names_its_clinician(self):
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        got = [tuple(r) for r in self.conn.execute("""SELECT v.arrived_at, p.name, p.active FROM visits v LEFT JOIN providers p ON p.id = v.provider_id
                                                       WHERE v.clinic_id = 1 AND v.note LIKE 'From the old system%' ORDER BY v.arrived_at""")]
        self.assertEqual(got, [("2024-03-01 09:00", "Kofi Amankwah", 1), ("2024-03-02 09:00", "Kofi Amankwah", 1),
                               ("2024-03-03 09:00", "Old Hand", 0), ("2024-03-04 09:00", None, None)])
        self.assertEqual(res["counts"]["providers"], 3)

    def test_a_plain_visits_file_names_the_clinician_by_name(self):
        self.conn.execute("INSERT INTO providers(clinic_id, name) VALUES (1, 'Dr Esi Badu')")
        self.conn.commit()
        files = MI.files_in("all.zip", zipped({"patients.csv": "ID,First name,Last name\n9,Esi,Owusu\n",
                                               "visits.csv": "Patient ID,Type,Status,Start,End,Doctor\n9,Outpatient,Finished,05/03/2024 09:00,05/03/2024 09:20,dr esi badu\n"
                                                             "9,Outpatient,Finished,06/03/2024 09:00,06/03/2024 09:20,Nobody Known\n"}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        got = [r[0] for r in self.conn.execute("SELECT p.name FROM visits v LEFT JOIN providers p ON p.id = v.provider_id ORDER BY v.arrived_at")]
        self.assertEqual(got, ["Dr Esi Badu", None])
