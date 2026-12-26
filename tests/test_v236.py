"""v0.236: wards and beds from a FHIR bulk export (Location resources) or a plain file, so a person still on a ward is put in their bed.
All data here is made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import migrate as MI, wards as W

LT = "http://terminology.hl7.org/CodeSystem/location-physical-type"


def nd(*rs):
    return "\n".join(json.dumps(r) for r in rs) + "\n"


def loc(lid, name, kind, part=None, status="active"):
    r = {"resourceType": "Location", "id": lid, "name": name, "status": status, "physicalType": {"coding": [{"system": LT, "code": kind}]}}
    if part:
        r["partOf"] = {"reference": f"Location/{part}"}
    return r


PATIENT = nd({"resourceType": "Patient", "id": "p1", "name": [{"family": "Tetteh", "given": ["Selasi"]}], "birthDate": "1985-03-03"})
PLACES = nd(loc("site", "Main hospital", "si"), loc("w1", "Maternity", "wa", part="site"), loc("r1", "Room 2", "ro", part="w1"),
            loc("b1", "M1", "bd", part="r1"), loc("b2", "M2", "bd", part="w1"), loc("b3", "M3", "bd", part="w1", status="inactive"),
            loc("b4", "Lost", "bd"), loc("w2", "Surgical", "wa"), loc("b5", "S1", "bd", part="w2"))
STAY = nd({"resourceType": "Encounter", "id": "e1", "status": "in-progress", "class": {"code": "IMP"}, "subject": {"reference": "Patient/p1"},
           "period": {"start": "2026-12-22T06:00:00Z"}, "location": [{"location": {"reference": "Location/b1"}, "status": "active"}]})


class Beds(Move):
    def files(self, places=PLACES):
        return MI.files_in("export.zip", zipped({"Patient.ndjson": PATIENT, "Location.ndjson": places, "Encounter.ndjson": STAY}))

    def test_read_into_a_table(self):
        tables = {f[0]: f[2] for f in self.files()}
        rows = {r[0]: r for r in tables["wards and beds.fhir"]}
        self.assertEqual(rows["b1"], ["b1", "Maternity", "M1", "active"])                     # the ward is found through the room
        self.assertEqual(rows["w2"], ["w2", "Surgical", "", "active"])
        self.assertEqual(rows["b4"][1], "")
        self.assertEqual(tables["other resources.fhir"], [["Location (not a ward or bed)", "2"]])   # the site and the room

    def test_wards_and_beds_are_made_and_the_person_is_put_in_their_bed(self):
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        got = sorted(tuple(r) for r in self.conn.execute("""SELECT w.name, w.kind, b.label FROM beds b JOIN wards w ON w.id = b.ward_id
                                                            WHERE b.clinic_id = 1 AND w.name IN ('Maternity', 'Surgical')"""))
        self.assertEqual(got, [("Maternity", "general", "M1"), ("Maternity", "general", "M2"), ("Surgical", "general", "S1")])
        self.assertEqual(res["counts"]["beds"], 5)                                              # two wards and three beds
        self.assertEqual(res["skipped"], {"Wards and beds no longer in use": 1})
        self.assertIn("A bed with no ward.", [p["text"] for p in res["problems"]])
        stay = self.conn.execute("""SELECT b.label FROM bed_stays s JOIN beds b ON b.id = s.bed_id JOIN visits v ON v.id = s.visit_id
                                    WHERE s.ended_at IS NULL AND v.note = 'From the old system'""").fetchone()
        self.assertEqual(stay["label"], "M1")
        self.assertEqual(res["no_bed"], 0)

    def test_a_ward_already_here_is_used(self):
        wid = W.add_ward(self.conn, self.c(), 1, "MATERNITY", "maternity")
        W.add_bed(self.conn, self.c(), 1, wid, "m2")
        self.conn.commit()
        res = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(res)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM wards WHERE clinic_id = 1 AND LOWER(name) = 'maternity'").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT kind FROM wards WHERE id = ?", (wid,)).fetchone()[0], "maternity")   # not changed
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM beds WHERE ward_id = ?", (wid,)).fetchone()[0], 2)        # M1 added, m2 used
        self.assertEqual((res["counts"]["beds"], res["already"]["beds"]), (3, 2))

    def test_another_clinic_ward_is_not_used(self):
        c2 = self.conn.execute("SELECT id FROM clinics WHERE id != 1 LIMIT 1").fetchone()[0]
        wid = W.add_ward(self.conn, self.c(c2), 1, "Maternity", "general")
        W.add_bed(self.conn, self.c(c2), 1, wid, "M1")
        self.conn.commit()
        MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM wards WHERE clinic_id = 1 AND name = 'Maternity'").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM beds WHERE ward_id = ?", (wid,)).fetchone()[0], 1)

    def test_brought_in_once_and_a_preview_keeps_nothing(self):
        wards = self.count("wards")
        res = MI.run(self.conn, self.c(), 1, self.files())
        self.assertEqual((res["counts"]["beds"], res["counts"]["visits"], res["no_bed"]), (5, 1, 0))
        self.assertEqual(self.count("wards"), wards)
        MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        again = MI.run(self.conn, self.c(), 1, self.files(), keep=True)
        self.balanced(again)
        self.assertEqual((again["counts"]["beds"], again["already"]["beds"]), (0, 5))

    def test_a_long_name_is_listed(self):
        res = MI.run(self.conn, self.c(), 1, self.files(nd(loc("w9", "W" * 61, "wa"))), keep=True)
        self.assertIn("A ward name over 60 characters or a bed label over 20.", [p["text"] for p in res["problems"]])
        self.assertEqual(res["counts"]["beds"], 0)

    def test_a_plain_csv_of_wards_and_beds(self):
        files = MI.files_in("all.zip", zipped({"wards.csv": "Ward,Bed\nChildren,C1\nChildren,C2\nChildren,\n"}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        self.assertEqual(res["counts"]["beds"], 3)
        self.assertEqual(sorted(r[0] for r in self.conn.execute(
            "SELECT b.label FROM beds b JOIN wards w ON w.id = b.ward_id WHERE w.clinic_id = 1 AND w.name = 'Children'")), ["C1", "C2"])
