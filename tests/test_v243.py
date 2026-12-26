"""v0.243: appointments from a FHIR R4 bulk export (Appointment resources) come in with their person, clinician, room, length and status,
at the clinic's own time. Cancelled ones and ones entered in error are left out and counted. All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import migrate as MI


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


def apt(aid, status, start="2027-01-05T09:30:00Z", end="2027-01-05T10:00:00Z", minutes=None, people=("Patient/p1", "Practitioner/d1", "Location/r1"), **kw):
    r = {"resourceType": "Appointment", "id": aid, "status": status, "participant": [{"actor": {"reference": x}, "status": "accepted"} for x in people]}
    if start:
        r["start"] = start
    if end:
        r["end"] = end
    if minutes:
        r["minutesDuration"] = minutes
    return r | kw


FHIR = {"Patient.ndjson": nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Demo-Mensah", "given": ["Ato"]}]}),
        "Practitioner.ndjson": nd({"resourceType": "Practitioner", "id": "d1", "name": [{"given": ["Ama"], "family": "Demo-Physician"}]}),
        "Location.ndjson": nd({"resourceType": "Location", "id": "r1", "name": "Clinic Room 3", "status": "active"}),
        "Appointment.ndjson": nd(apt("a1", "booked", description="Follow-up after discharge"),
                                 apt("a2", "fulfilled", start="2026-12-01T08:00:00+01:00", end=None, minutes=45, serviceType=[{"text": "Review"}]),
                                 apt("a3", "noshow", start="2026-12-02T14:00:00Z", end="2026-12-02T14:20:00Z", description="Missed"),
                                 apt("a4", "waitlist", start=None, end=None, description="Waiting"),
                                 apt("a5", "cancelled"), apt("a6", "entered-in-error"), apt("a7", "maybe"),
                                 apt("a8", "booked", start="next week", end=None),
                                 apt("a9", "booked", people=("Patient/zz",)))}


class Appointments(Move):
    def apts(self):
        return {r["notes"] or "": r for r in self.conn.execute("""SELECT a.*, p.name AS provider, c.name AS chair FROM appointments a
                                                                 LEFT JOIN providers p ON p.id = a.provider_id LEFT JOIN chairs c ON c.id = a.chair_id
                                                                 JOIN patients pa ON pa.id = a.patient_id WHERE a.clinic_id = 1 AND pa.last_name = 'Demo-Mensah'""")}

    def test_read_into_a_table(self):
        rows = {r[0]: r for r in {f[0]: f[2] for f in MI.files_in("export.zip", zipped(FHIR))}["appointments.fhir"]}
        self.assertEqual(rows["a1"], ["a1", "p1", "2027-01-05T09:30:00Z", "", "30", "", "booked", "d1", "Clinic Room 3", "Follow-up after discharge"])
        self.assertEqual((rows["a2"][4], rows["a2"][9]), ("45", "Review"))

    def test_appointments_come_in_at_the_clinic_time(self):
        self.conn.execute("UPDATE clinics SET timezone = 'Africa/Accra' WHERE id = 1")
        res = MI.run(self.conn, self.c(), 1, MI.files_in("export.zip", zipped(FHIR)), keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["appointments"], 4)
        self.assertEqual(res["skipped"], {"Appointments cancelled in the old system": 1, "Appointments entered in error": 1})
        self.assertEqual(sorted(p["text"] for p in res["problems"]), ["An appointment time that could not be read.", "An appointment whose status is not known.",
                                                                      "The patient is not in the patient file."])
        got = self.apts()
        a1 = got["Follow-up after discharge"]
        self.assertEqual((a1["start_at"], a1["duration_min"], a1["status"], a1["provider"]), ("2027-01-05 09:30", 30, "scheduled", "Ama Demo-Physician"))
        self.assertIsNotNone(a1["chair_id"])                                    # no chair of that name, so the usual stand-in
        self.assertEqual((got["Review"]["start_at"], got["Review"]["duration_min"], got["Review"]["status"]), ("2026-12-01 07:00", 45, "complete"))
        statuses = sorted(r["status"] for r in got.values())
        self.assertEqual(statuses, ["asap", "broken", "complete", "scheduled"])
        again = MI.run(self.conn, self.c(), 1, MI.files_in("export.zip", zipped(FHIR)), keep=True)
        self.balanced(again)
        self.assertEqual((again["counts"]["appointments"], again["already"]["appointments"]), (0, 4))

    def test_a_room_that_is_a_chair_here_is_used(self):
        self.conn.execute("INSERT INTO chairs(clinic_id, name) VALUES (1, 'Clinic Room 3')")
        self.conn.commit()
        MI.run(self.conn, self.c(), 1, MI.files_in("export.zip", zipped(FHIR)), keep=True)
        self.assertEqual(self.apts()["Follow-up after discharge"]["chair"], "Clinic Room 3")

    def test_other_time_zones(self):
        self.conn.execute("UPDATE clinics SET timezone = 'Africa/Lagos' WHERE id = 1")
        MI.run(self.conn, self.c(), 1, MI.files_in("export.zip", zipped(FHIR)), keep=True)
        self.assertEqual(self.apts()["Follow-up after discharge"]["start_at"], "2027-01-05 10:30")
