"""v0.234: visits from a FHIR bulk export (Encounter) or a plain file come in as history, and a person still on a ward in the old system
comes in as here now, in the bed of the same name when it is free. All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import migrate as MI, wards as W, webhooks as WH

DD = "http://terminology.hl7.org/CodeSystem/discharge-disposition"
LT = "http://terminology.hl7.org/CodeSystem/location-physical-type"


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


def enc(eid, cls, status, start, end=None, outcome=None, locs=None, reason=None, pat="p1"):
    r = {"resourceType": "Encounter", "id": eid, "status": status, "class": {"code": cls}, "subject": {"reference": f"Patient/{pat}"},
         "period": {"start": start} | ({"end": end} if end else {})}
    if outcome:
        r["hospitalization"] = {"dischargeDisposition": {"coding": [{"system": DD, "code": outcome}]}}
    if locs:
        r["location"] = locs
    if reason:
        r["reasonCode"] = [{"text": reason}]
    return r


def loc(lid, name, kind, part=None):
    r = {"resourceType": "Location", "id": lid, "name": name, "physicalType": {"coding": [{"system": LT, "code": kind}]}}
    if part:
        r["partOf"] = {"reference": f"Location/{part}"}
    return r


PATIENTS = nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Darko", "given": ["Abena"]}], "birthDate": "1980-02-02"},
              {"resourceType": "Patient", "id": "p2", "name": [{"family": "Boateng", "given": ["Yaw"]}], "birthDate": "1975-05-05"},
              {"resourceType": "Patient", "id": "p3", "name": [{"family": "Asante", "given": ["Efua"]}], "birthDate": "1990-09-09"})
PLACES = nd(loc("w1", "Ward A", "wa"), loc("b1", "A3", "bd", part="w1"))
BD = {"coding": [{"system": LT, "code": "bd"}]}
WA = {"coding": [{"system": LT, "code": "wa"}]}
VISITS = nd(
    enc("e1", "AMB", "finished", "2024-03-01T09:00:00Z", "2024-03-01T09:40:00Z", reason="Cough"),
    enc("e2", "IMP", "finished", "2024-04-01T10:00:00Z", "2024-04-05T12:00:00Z", outcome="exp"),
    enc("e3", "SS", "finished", "2024-05-01T08:00:00Z", "2024-05-01T16:00:00Z"),
    enc("e4", "IMP", "in-progress", "2026-12-20T07:30:00Z", locs=[
        {"location": {"reference": "Location/b9"}, "status": "completed"},
        {"location": {"reference": "Location/b1"}, "status": "active"}]),
    enc("e5", "IMP", "in-progress", "2026-12-21T11:00:00Z", locs=[{"location": {"display": "B9"}, "physicalType": BD, "status": "active"},
                                                                  {"location": {"display": "Ward B"}, "physicalType": WA, "status": "active"}], pat="p2"),
    enc("e6", "EMER", "finished", "2024-06-01T01:00:00Z", "2024-06-01T03:00:00Z"),
    enc("e7", "AMB", "in-progress", "2026-12-23T09:00:00Z", pat="p3"),
    enc("e8", "AMB", "planned", "2027-01-10T09:00:00Z"),
    enc("e9", "IMP", "cancelled", "2024-01-01T09:00:00Z"),
    enc("e10", "IMP", "finished", "2024-07-02T09:00:00Z", "2024-07-01T09:00:00Z"),
    enc("e11", "IMP", "finished", "2024-08-01T09:00:00Z"),
    enc("e12", "XYZ", "finished", "2024-08-01T09:00:00Z", "2024-08-01T10:00:00Z"),
    enc("e13", "PRENC", "arrived", "2024-08-01T09:00:00Z"),
)


class Setup(Move):
    def setUp(self):
        super().setUp()
        c = self.c()
        wa = W.add_ward(self.conn, c, 1, "Ward A", "general")
        W.add_bed(self.conn, c, 1, wa, "A3")
        self.conn.commit()

    def files(self, visits=VISITS):
        return MI.files_in("export.zip", zipped({"Patient.ndjson": PATIENTS, "Location.ndjson": PLACES, "Encounter.ndjson": visits}))

    def pid(self, first):
        return self.conn.execute("SELECT id FROM patients WHERE first_name = ?", (first,)).fetchone()[0]


class Visits(Setup):
    def test_read_into_a_table(self):
        tables = {f[0]: f[2] for f in self.files()}
        rows = tables["visits.fhir"]
        self.assertEqual(len(rows), 13)
        self.assertNotIn("other resources.fhir", tables)                                   # Location resources are read, not listed
        self.assertEqual(rows[0], ["e1", "p1", "AMB", "finished", "2024-03-01T09:00:00Z", "2024-03-01T09:40:00Z", "", "", "", "", "Cough", ""])
        self.assertEqual(rows[1][9], "exp")
        self.assertEqual(rows[3][6:8], ["Ward A", "A3"])                                    # the active location, its ward from partOf
        self.assertEqual(rows[4][6:8], ["Ward B", "B9"])

    def test_history_comes_in_finished(self):
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        ama = self.pid("Abena")
        got = [tuple(r) for r in self.conn.execute("""SELECT visit_type, status, reason, arrived_at, ended_at, disposition, note FROM visits
                                                       WHERE patient_id = ? AND status = 'finished' ORDER BY arrived_at""", (ama,))]
        self.assertEqual(got, [("outpatient", "finished", "Cough", "2024-03-01 09:00", "2024-03-01 09:40", "home", MI.OUTCOME_NOT_GIVEN),
                               ("inpatient", "finished", "", "2024-04-01 10:00", "2024-04-05 12:00", "died", "From the old system"),
                               ("day_case", "finished", "", "2024-05-01 08:00", "2024-05-01 16:00", "home", MI.OUTCOME_NOT_GIVEN)])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM bed_stays WHERE visit_id IN (SELECT id FROM visits WHERE status = 'finished')").fetchone()[0], 0)
        self.assertEqual(res["skipped"], {"Emergency visits with no triage level from 1 to 5": 1, "Visits still to come or with an unknown status": 2,
                                          "Visits cancelled or entered in error": 1})
        texts = [p["text"] for p in res["problems"]]
        for t in ("A visit that ends before it starts.", "A finished visit with no end time.",
                  "A visit whose kind is not known. Give outpatient, day case, inpatient or emergency.",
                  "An outpatient or emergency visit still open in the old system. Finish it there or register it here by hand."):
            self.assertIn(t, texts)
        self.assertEqual(res["counts"]["visits"], 5)

    def test_a_person_on_a_ward_is_put_in_their_bed(self):
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        ama, yaw = self.pid("Abena"), self.pid("Yaw")
        v = self.conn.execute("SELECT id, status, arrived_at, location FROM visits WHERE patient_id = ? AND status = 'in'", (ama,)).fetchone()
        self.assertEqual((v["arrived_at"], v["location"]), ("2026-12-20 07:30", "Ward A, A3"))
        stay = self.conn.execute("""SELECT b.label, s.started_at, s.ended_at FROM bed_stays s JOIN beds b ON b.id = s.bed_id WHERE s.visit_id = ?""",
                                 (v["id"],)).fetchone()
        self.assertEqual((stay["label"], stay["ended_at"]), ("A3", None))
        self.assertGreater(stay["started_at"], "2026-12-20 07:30")                                 # nights before the move stay with the old bill
        y = self.conn.execute("SELECT id FROM visits WHERE patient_id = ? AND status = 'in'", (yaw,)).fetchone()   # Ward B is not set up here
        self.assertIsNotNone(y)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM bed_stays WHERE visit_id = ?", (y["id"],)).fetchone())
        self.assertEqual(res["no_bed"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM visits WHERE patient_id = ?", (self.pid("Efua"),)).fetchone()[0], 0)

    def test_nothing_is_sent_to_other_systems(self):
        WH.add_endpoint(self.conn, self.c(), 1, "https://receiver.example.org/hook", allow_private=True)
        WH.add_endpoint(self.conn, self.c(), 1, "https://hl7.example.org/in", allow_private=True, fmt="hl7v2")
        self.conn.commit()
        MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM webhook_deliveries WHERE event LIKE 'visit.%'").fetchone()[0], 0)

    def test_a_taken_bed_is_not_given_twice(self):
        c = self.c()
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Kojo', 'Ofori', '')").lastrowid
        vid = self.conn.execute("""INSERT INTO visits(clinic_id, patient_id, visit_type, status, arrived_at) VALUES (1, ?, 'inpatient', 'in', '2026-12-01 08:00')""",
                                (pid,)).lastrowid
        bed = self.conn.execute("SELECT id FROM beds WHERE label = 'A3'").fetchone()[0]
        W.assign(self.conn, c, 1, vid, bed)
        self.conn.commit()
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertEqual(res["no_bed"], 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM bed_stays WHERE bed_id = ? AND ended_at IS NULL", (bed,)).fetchone()[0], 1)

    def test_a_bed_waiting_to_be_cleaned_is_not_given(self):
        self.conn.execute("UPDATE beds SET needs_cleaning = 1 WHERE label = 'A3'")
        self.conn.commit()
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertEqual(res["no_bed"], 2)

    def test_brought_in_once(self):
        MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        again = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(again)
        self.assertEqual((again["counts"]["visits"], again["already"]["visits"]), (0, 5))
        self.assertEqual(self.count("visits"), 5)

    def test_a_preview_changes_nothing(self):
        res = MI.run(self.conn, self.c(), 1, self.files())
        self.assertEqual(res["counts"]["visits"], 5)
        self.assertEqual((self.count("visits"), self.count("bed_stays")), (0, 0))

    def test_an_open_visit_already_here_is_not_doubled(self):
        MI.run(self.conn, self.c(), 1, MI.files_in("p.zip", zipped({"Patient.ndjson": PATIENTS})), keep=True)
        ama = self.pid("Abena")
        self.conn.execute("INSERT INTO visits(clinic_id, patient_id, visit_type, status, arrived_at) VALUES (1, ?, 'inpatient', 'in', '2026-12-22 08:00')", (ama,))
        self.conn.commit()
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertIn("This person already has a visit open here of the same kind.", [p["text"] for p in res["problems"]])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM visits WHERE patient_id = ? AND status = 'in'", (ama,)).fetchone()[0], 1)

    def test_another_clinic_bed_is_not_used(self):
        c2 = self.conn.execute("SELECT id FROM clinics WHERE id != 1 LIMIT 1").fetchone()
        if not c2:
            self.skipTest("one clinic only")
        w2 = W.add_ward(self.conn, self.c(c2[0]), 1, "Ward B", "general")
        W.add_bed(self.conn, self.c(c2[0]), 1, w2, "B9")
        self.conn.commit()
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertEqual(res["no_bed"], 1)

    def test_a_plain_csv_with_triage_and_outcome(self):
        files = MI.files_in("all.zip", zipped({"patients.csv": "ID,First name,Last name\n9,Esi,Owusu\n",
                                               "visits.csv": "Patient ID,Type,Status,Start,End,Triage,Outcome,Ward,Bed\n"
                                                             "9,Emergency,Finished,05/03/2024 14:20,05/03/2024 18:00,2,Admitted,,\n"
                                                             "9,Inpatient,Admitted,20/12/2026 10:00,,,,ward a,a3\n"}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        got = [tuple(r) for r in self.conn.execute("SELECT visit_type, status, triage_level, disposition, arrived_at, ended_at FROM visits ORDER BY arrived_at")]
        self.assertEqual(got, [("emergency", "finished", 2, "admitted", "2024-03-05 14:20", "2024-03-05 18:00"),
                               ("inpatient", "in", None, "", "2026-12-20 10:00", None)])
        self.assertEqual(self.count("bed_stays"), 1)                                             # names match whatever the case
        self.assertEqual(res["no_bed"], 0)


class Edges(Setup):
    def test_an_unknown_status_is_left_out(self):
        res = MI.run(self.conn, self.c(), 1, self.files(nd(enc("u1", "IMP", "unknown", "2026-12-20T07:30:00Z"))), keep=True)
        self.balanced(res)
        self.assertEqual(res["skipped"], {"Visits still to come or with an unknown status": 1})
        self.assertEqual(self.count("visits"), 0)

    def test_a_place_with_no_type_is_taken_as_the_ward(self):
        tables = {f[0]: f[2] for f in self.files(nd(enc("u2", "IMP", "in-progress", "2026-12-20T07:30:00Z",
                                                         locs=[{"location": {"display": "Ward C"}, "status": "active"}])))}
        self.assertEqual(tables["visits.fhir"][0][6:8], ["Ward C", ""])

    def test_admitted_is_only_an_outcome_of_an_emergency_visit(self):
        files = MI.files_in("all.zip", zipped({"patients.csv": "ID,First name,Last name\n9,Esi,Owusu\n",
                                               "visits.csv": "Patient ID,Type,Status,Start,End,Outcome\n9,Inpatient,Finished,05/03/2024 14:20,07/03/2024 10:00,Admitted\n"}))
        MI.run(self.conn, self.c(), 1, files, keep=True)
        r = self.conn.execute("SELECT disposition, note FROM visits").fetchone()
        self.assertEqual((r["disposition"], r["note"]), ("home", MI.OUTCOME_NOT_GIVEN))

    def test_a_closed_ward_or_bed_is_not_used(self):
        for sql in ("UPDATE wards SET active = 0 WHERE name = 'Ward A'", "UPDATE beds SET active = 0 WHERE label = 'A3'"):
            self.conn.execute("UPDATE wards SET active = 1")
            self.conn.execute("UPDATE beds SET active = 1")
            self.conn.execute(sql)
            self.conn.commit()
            res = MI.run(self.conn, self.c(), 1, self.files())
            self.assertEqual(res["no_bed"], 2, sql)
