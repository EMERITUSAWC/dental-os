"""v0.231: a person's numbers from outside the clinic (Ghana Card, NHIS, passport, other). A number belongs to one person in a clinic; the
patient search finds a person by it; anonymising removes it; the move-in tool uses a Ghana Card or NHIS number to decide who a person is.
All numbers here are made up."""
import json

from tests.test_v91 import Move
from tests.test_v48 import zipped
from dental_os.services import identifiers as I, migrate as MI, patients as P, privacy

CARD = "GHA-000000001-1"


class Numbers(Move):
    def user(self, name="mgr"):
        return self.conn.execute("SELECT id FROM users WHERE username = ?", (name,)).fetchone()[0]

    def add(self, pid, kind, value):
        iid = I.add(self.conn, self.c(), self.user(), pid, kind, value)
        self.conn.commit()
        return iid

    def no(self, fn, *a):
        self.conn.commit()
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM patient_identifiers ORDER BY id")]
        with self.assertRaises(I.IdentifierError) as cm:
            fn(self.conn, self.c(), self.user(), *a)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM patient_identifiers ORDER BY id")], snap)
        return str(cm.exception)

    def test_how_a_number_is_kept(self):
        self.assertEqual([I.normalise(v) for v in (" gha-000000001-1 ", "ab  12", "A1", "x" * 41, "AB_12", None, 12, "-AB12", "AB 12/3")],
                         ["GHA-000000001-1", "AB 12", None, None, None, None, None, None, "AB 12/3"])

    def test_adding_and_removing(self):
        self.assertIn("kind of number", self.no(I.add, 1, "voter", CARD))
        self.assertIn("3 to 40", self.no(I.add, 1, "ghana_card", "x"))
        for bad in (None, True, 99999, "1"):
            self.assertIn("not found", self.no(I.add, bad, "ghana_card", CARD))
        theirs = self.conn.execute("SELECT id FROM patients WHERE clinic_id = 2").fetchone()[0]
        self.assertIn("not found", self.no(I.add, theirs, "ghana_card", CARD))
        iid = self.add(1, "ghana_card", " gha-000000001-1")
        self.assertEqual([(r["kind"], r["value"]) for r in I.for_patient(self.conn, 1, 1)], [("ghana_card", CARD)])
        self.assertIn("already on this record", self.no(I.add, 1, "ghana_card", CARD))
        self.assertIn("another person's record", self.no(I.add, 2, "ghana_card", CARD))
        self.assertIn("already has a number of that kind", self.no(I.add, 1, "ghana_card", "GHA-000000002-2"))
        self.add(2, "nhis", CARD)                                                                      # another kind can share the digits
        self.add(1, "other", "STAFF 7")
        self.add(1, "other", "CLUB 9")                                                                 # "other" may repeat
        self.assertEqual(I.find(self.conn, 1, "ghana_card", "gha-000000001-1"), 1)
        self.assertIsNone(I.find(self.conn, 2, "ghana_card", CARD))
        self.assertIn("not found", self.no(I.remove, 2, iid))                                          # not that person's number
        self.assertIn("not found", self.no(I.remove, 1, 99999))
        I.remove(self.conn, self.c(), self.user(), 1, iid)
        self.conn.commit()
        self.assertIsNone(I.find(self.conn, 1, "ghana_card", CARD))
        acts = [tuple(r) for r in self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'identifier.%' ORDER BY id")]
        self.assertEqual(acts, [("identifier.add", "ghana_card"), ("identifier.add", "nhis"), ("identifier.add", "other"), ("identifier.add", "other"),
                                ("identifier.remove", "ghana_card")])
        self.assertFalse(any("GHA" in (r[0] or "") for r in self.conn.execute("SELECT detail FROM audit_log")))

    def test_the_database_keeps_one_owner(self):
        self.add(1, "ghana_card", CARD)
        for sql in ("INSERT INTO patient_identifiers(clinic_id, patient_id, kind, value) VALUES (1, 2, 'ghana_card', 'GHA-000000001-1')",
                    "INSERT INTO patient_identifiers(clinic_id, patient_id, kind, value) VALUES (1, 2, 'voter', 'ABC')",
                    "INSERT INTO patient_identifiers(clinic_id, patient_id, kind, value) VALUES (1, 2, 'other', 'AB')"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_search_finds_a_person_by_number(self):
        self.add(2, "passport", "G1234567")
        rows, total = P.search(self.conn, 1, "g1234567")
        self.assertEqual(([r["id"] for r in rows], total), ([2], 1))
        self.assertEqual(P.search(self.conn, 2, "G1234567")[1], 0)

    def test_anonymising_removes_the_numbers(self):
        self.add(1, "ghana_card", CARD)
        self.add(1, "nhis", "12345678")
        self.assertEqual(privacy.anonymise_check(self.conn, self.c(), 1), [])
        privacy.anonymise(self.conn, self.c(), self.user(), 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(I.for_patient(self.conn, 1, 1), [])
        self.assertIn("anonymised", self.no(I.add, 1, "ghana_card", CARD))

    def test_the_move_in_tool_uses_the_numbers(self):
        files = MI.files_in("p.zip", zipped({"patients.csv": "ID,First name,Last name,Phone,Ghana Card,NHIS number\n"
                                                             "1,Esi,Owusu,0277001122,gha-000000001-1,NH 555\n"
                                                             "2,Kofi,Annan,0277001133,GHA-000000001-1,\n"
                                                             "3,Ama,Badu,,bad_number,\n"}))
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.balanced(res)
        esi = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Esi'").fetchone()[0]
        self.assertEqual([(r["kind"], r["value"]) for r in I.for_patient(self.conn, 1, esi)], [("ghana_card", CARD), ("nhis", "NH 555")])
        self.assertIsNone(self.conn.execute("SELECT id FROM patients WHERE first_name = 'Kofi' AND last_name = 'Annan'").fetchone())   # same card, another name
        self.assertTrue(any("different person already here" in p["text"] for p in res["problems"]))
        ama = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Ama' AND last_name = 'Badu'").fetchone()[0]
        self.assertEqual(I.for_patient(self.conn, 1, ama), [])                                         # a number that cannot be read is left off
        here = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Abla', 'Kudjo', '1990-01-01', '')").lastrowid
        self.conn.commit()
        MI.run(self.conn, self.c(), 1, MI.files_in("patients more.csv", b"ID,First name,Last name,Date of birth,NHIS number\n50,Abla,Kudjo,1990-01-01,NH-777\n"), keep=True)
        self.assertEqual(I.find(self.conn, 1, "nhis", "NH-777"), here)                               # matched by name and birth date: the number is added
        again = MI.files_in("patients again.csv", b"ID,First name,Last name,Phone,Ghana Card\n77,esi,OWUSU,0200000000,GHA-000000001-1\n")
        res = MI.run(self.conn, self.c(), 1, again, keep=True)
        self.assertEqual((res["counts"]["patients"], res["matched"]), (0, 1))                         # the card decides, not the phone
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM patients WHERE first_name IN ('Esi', 'esi')").fetchone()[0], 1)

    def test_a_fhir_identifier(self):
        line = json.dumps({"resourceType": "Patient", "id": "x1", "name": [{"family": "Mensah", "given": ["Yaw"]}],
                           "identifier": [{"system": "https://nia.gov.gh/pin", "value": "GHA-000000003-3"},
                                          {"type": {"text": "NHIS membership"}, "value": "99887766"},
                                          {"system": "urn:hospital:mrn", "value": "MRN-1"}]})
        files = MI.files_in("Patient.ndjson", (line + "\n").encode())
        self.assertEqual(files[0][2][0][-2:], ["GHA-000000003-3", "99887766"])
        MI.run(self.conn, self.c(), 1, files, keep=True)
        yaw = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Yaw'").fetchone()[0]
        self.assertEqual([(r["kind"], r["value"]) for r in I.for_patient(self.conn, 1, yaw)], [("ghana_card", "GHA-000000003-3"), ("nhis", "99887766")])

    def test_the_page(self):
        c = self.login("desk")
        out = self.post(c, "/patients/1/identifiers", {"kind": "ghana_card", "value": CARD}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("The number is added.", out)
        self.assertIn(CARD, out)
        self.assertIn("Ghana Card number", out)
        out = self.post(c, "/patients/2/identifiers", {"kind": "ghana_card", "value": CARD}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("another person", out)
        iid = self.conn.execute("SELECT id FROM patient_identifiers").fetchone()[0]
        self.post(c, f"/patients/2/identifiers/{iid}/remove")                                         # the wrong person: nothing happens
        self.assertEqual(self.count("patient_identifiers"), 1)
        out = self.post(c, f"/patients/1/identifiers/{iid}/remove", follow_redirects=True).get_data(as_text=True)
        self.assertIn("The number is removed.", out)
        self.assertEqual(self.count("patient_identifiers"), 0)
