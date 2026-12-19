"""v0.119: postnatal care. Contacts after a delivery recorded here are checked against the WHO 2022 schedule: first 24 hours, 48 to 72 hours, 7 to 14
days, week six. Marks: blood pressure 140/90 or more, temperature 38.0 C or more, heavy bleeding, a mood concern. All data here is made up."""
import datetime

from tests.test_v116 import Svc as DeliverySvc, baby
from tests.test_v115 import day, iso
from dental_os.services import maternity as M, postnatal as PN, privacy


class Svc(DeliverySvc):
    def born(self, ago=0, pid=1):
        """A delivery `ago` days before day(0)."""
        self.book(weeks=39, pid=pid, at=-ago)
        return self.deliver(at=iso(-ago) + " 06:00", pid=pid)

    def check(self, sys=120, dia=80, on=None, pid=1, user="dent", **kw):
        k = PN.record(self.conn, self.clinic, self.user(user), pid, sys, dia, seen_on=on, now=day(), **kw)
        self.conn.commit()
        return k

    def prefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM postnatal_contacts ORDER BY id")]
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM postnatal_contacts ORDER BY id")], snap)
        return str(cm.exception)


class Record(Svc):
    def test_a_check_is_stored(self):
        d = self.born(ago=2)
        k = self.check(150, 95, on=iso(-1), temp="38.2", bleeding="heavy", feeding="exclusive", mood_concern=True, note=" Tired. ")
        r = self.conn.execute("SELECT * FROM postnatal_contacts WHERE id = ?", (k,)).fetchone()
        self.assertEqual((r["delivery_id"], r["seen_on"], r["day_after_birth"], r["systolic"], r["diastolic"], r["temp_tenths"], r["bleeding"], r["feeding"],
                          r["mood_concern"], r["note"]), (d, iso(-1), 1, 150, 95, 382, "heavy", "exclusive", 1, "Tired."))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'postnatal.contact'").fetchone()[0], "flag")
        k2 = self.check()
        r = self.conn.execute("SELECT * FROM postnatal_contacts WHERE id = ?", (k2,)).fetchone()
        self.assertEqual((r["seen_on"], r["day_after_birth"], r["temp_tenths"], r["bleeding"], r["feeding"], r["mood_concern"]), (iso(0), 2, None, "", "", 0))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'postnatal.contact' ORDER BY id DESC").fetchone()[0], "ok")
        self.assertEqual(PN._temp("37"), 370)

    def test_bad_checks_are_refused(self):
        self.assertIn("Record the delivery first", self.prefused(self.check))
        self.born(ago=10)
        cases = (({"on": iso(1)}, "future"), ({"on": iso(-11)}, "before the birth"), ({"on": "2026/12/01"}, "2026-12-31"),
                 ({"sys": 49}, "top blood pressure"), ({"sys": 261}, "top blood pressure"), ({"dia": 29}, "lower blood pressure"),
                 ({"dia": 120, "sys": 120}, "lower blood pressure"), ({"dia": 181, "sys": 200}, "lower blood pressure"),
                 ({"temp": "33.9"}, "temperature"), ({"temp": "43.1"}, "temperature"), ({"temp": "37.45"}, "temperature"), ({"temp": "abc"}, "temperature"),
                 ({"temp": "7.5"}, "temperature"), ({"temp": "375"}, "temperature"), ({"bleeding": "some"}, "bleeding"), ({"feeding": "bottle"}, "fed"),
                 ({"mood_concern": 1}, "mood"), ({"note": "x" * 301}, "300 characters"), ({"pid": 2}, "No delivery"))
        for kw, words in cases:
            self.assertIn(words, self.prefused(self.check, **kw))
        self.check(on=iso(-10), sys=260, dia=180, temp="34.0", note="x" * 300)
        self.check(sys=51, dia=30, temp="43.0")
        self.conn.execute("UPDATE patients SET gender = 'Male' WHERE id = 1")
        self.conn.commit()
        self.assertTrue(self.prefused(self.check))

    def test_only_within_six_weeks(self):
        self.born(ago=43)
        self.assertIn("six weeks after birth", self.prefused(self.check))
        self.check(on=iso(-1))                       # day 42 is still in

    def test_the_latest_delivery_is_used(self):
        self.born(ago=300)
        d2 = self.born(ago=3)
        k = self.check()
        self.assertEqual(self.conn.execute("SELECT delivery_id, day_after_birth FROM postnatal_contacts WHERE id = ?", (k,)).fetchone()[:], (d2, 3))

    def test_strike(self):
        self.born(ago=3)
        k = self.check(user="asst")
        self.assertIn("Only the person who recorded it", self.prefused(PN.strike, self.conn, self.clinic, self.user("desk"), k, "duplicate"))
        self.assertIn("Pick why", self.prefused(PN.strike, self.conn, self.clinic, self.user("asst"), k, "bad"))
        self.assertIn("was not found", self.prefused(PN.strike, self.conn, self.clinic, self.user("asst"), 9999, "duplicate"))
        self.assertIn("was not found", self.prefused(PN.strike, self.conn, dict(self.other), self.user("asst"), k, "duplicate"))
        PN.strike(self.conn, self.clinic, self.user("dent"), k, "wrong_value", now=day())
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT void_reason, voided_at, voided_by FROM postnatal_contacts").fetchone()),
                         ("wrong_value", iso(0), self.user("dent")["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'postnatal.strike'").fetchone()[0], "wrong_value")
        self.assertIn("already struck out", self.prefused(PN.strike, self.conn, self.clinic, self.user("dent"), k, "duplicate"))


class Schedule(Svc):
    def states(self, ago, days_seen=()):
        born = datetime.date(2026, 12, 8) - datetime.timedelta(days=ago)
        contacts = [{"day_after_birth": n, "void_reason": ""} for n in days_seen]
        return [(r["key"], "met" if r["met"] else "missed" if r["missed"] else "open" if r["open"] else "to_come")
                for r in PN.schedule(born, contacts, datetime.date(2026, 12, 8))["rows"]]

    def test_the_windows_and_their_edges(self):
        self.assertEqual(self.states(0), [("first_day", "open"), ("days_2_3", "to_come"), ("days_7_14", "to_come"), ("week_6", "to_come")])
        self.assertEqual(self.states(1), [("first_day", "open"), ("days_2_3", "to_come"), ("days_7_14", "to_come"), ("week_6", "to_come")])
        self.assertEqual(self.states(2, [1]), [("first_day", "met"), ("days_2_3", "open"), ("days_7_14", "to_come"), ("week_6", "to_come")])
        self.assertEqual(self.states(4, [0]), [("first_day", "met"), ("days_2_3", "missed"), ("days_7_14", "to_come"), ("week_6", "to_come")])
        self.assertEqual(self.states(14, [0, 3, 14]), [("first_day", "met"), ("days_2_3", "met"), ("days_7_14", "met"), ("week_6", "to_come")])
        self.assertEqual(self.states(42, [0, 2, 7, 35]), [("first_day", "met"), ("days_2_3", "met"), ("days_7_14", "met"), ("week_6", "met")])
        self.assertEqual(self.states(42, [4, 6, 15, 34, 42]), [("first_day", "missed"), ("days_2_3", "missed"), ("days_7_14", "missed"), ("week_6", "missed")])
        self.assertEqual(self.states(41, [41]), [("first_day", "missed"), ("days_2_3", "missed"), ("days_7_14", "missed"), ("week_6", "met")])
        self.assertEqual(self.states(41, [])[-1], ("week_6", "open"))
        s = PN.schedule(datetime.date(2026, 12, 1), [{"day_after_birth": 0, "void_reason": "duplicate"}], datetime.date(2026, 12, 8))
        self.assertEqual((s["met"], s["missed"], s["next"]["key"], s["next"]["from"], s["next"]["to"]), (0, 2, "days_7_14", "2026-12-08", "2026-12-15"))

    def test_marks(self):
        self.assertEqual(PN.flags_of(140, 80, None, "", False), ["bp"])
        self.assertEqual(PN.flags_of(139, 90, None, "", False), ["bp"])
        self.assertEqual(PN.flags_of(139, 89, 379, "normal", False), [])
        self.assertEqual(PN.flags_of(120, 70, 380, "heavy", True), ["fever", "bleeding", "mood"])

    def test_the_page_summary_and_the_board(self):
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 2")
        self.conn.commit()
        d = self.born(ago=3)
        self.check(on=iso(-3))
        self.check(150, 90)
        s = PN.for_delivery(self.conn, 1, self.conn.execute("SELECT * FROM deliveries WHERE id = ?", (d,)).fetchone(), datetime.date(2026, 12, 8))
        self.assertEqual((s["day"], s["in_care"], s["schedule"]["met"], s["schedule"]["missed"], s["latest"]["flags"], len(s["contacts"])),
                         (3, True, 2, 0, ["bp"], 2))
        self.born(ago=43, pid=2)
        b = PN.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["patient_id"], r["schedule"]["met"]) for r in b["rows"]], [(1, 2)])
        self.assertEqual((b["missed"], b["flagged"], b["today"]), (0, 1, iso(0)))
        self.assertEqual(PN.board(self.conn, dict(self.other), now=day())["rows"], [])
        self.born(ago=42, pid=2)
        self.assertEqual([r["patient_id"] for r in PN.board(self.conn, self.clinic, now=day())["rows"]], [1, 2])
        self.assertEqual(PN.board(self.conn, self.clinic, now=day())["missed"], 1)
        self.check(pid=2, on=iso(-1))                                   # a check with no marks is not counted as marked
        self.assertEqual(PN.board(self.conn, self.clinic, now=day())["flagged"], 1)

    def test_in_care_to_day_42_and_one_row_per_woman(self):
        d = self.born(ago=40)
        row = lambda: self.conn.execute("SELECT * FROM deliveries WHERE id = ?", (d,)).fetchone()
        self.assertTrue(PN.for_delivery(self.conn, 1, row(), datetime.date(2026, 12, 10))["in_care"])
        self.assertFalse(PN.for_delivery(self.conn, 1, row(), datetime.date(2026, 12, 11))["in_care"])
        self.born(ago=2)
        b = PN.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["patient_id"], r["day"]) for r in b["rows"]], [(1, 2)])


class DatabasePrivacy(Svc):
    def test_the_database_refuses_bad_rows(self):
        d = self.born(ago=3)
        for sql in (f"INSERT INTO postnatal_contacts(clinic_id, patient_id, delivery_id, seen_on, day_after_birth, systolic, diastolic) VALUES (1,1,{d},'x',43,120,80)",
                    f"INSERT INTO postnatal_contacts(clinic_id, patient_id, delivery_id, seen_on, day_after_birth, systolic, diastolic) VALUES (1,1,{d},'x',1,120,120)",
                    f"INSERT INTO postnatal_contacts(clinic_id, patient_id, delivery_id, seen_on, day_after_birth, systolic, diastolic, temp_tenths) VALUES (1,1,{d},'x',1,120,80,431)",
                    f"INSERT INTO postnatal_contacts(clinic_id, patient_id, delivery_id, seen_on, day_after_birth, systolic, diastolic, bleeding) VALUES (1,1,{d},'x',1,120,80,'some')",
                    f"INSERT INTO postnatal_contacts(clinic_id, patient_id, delivery_id, seen_on, day_after_birth, systolic, diastolic, mood_concern) VALUES (1,1,{d},'x',1,120,80,2)",
                    f"INSERT INTO postnatal_contacts(clinic_id, patient_id, delivery_id, seen_on, day_after_birth, systolic, diastolic, void_reason) VALUES (1,1,{d},'x',1,120,80,'duplicate')"):
            with self.subTest(sql=sql[-30:]):
                with self.assertRaises(Exception):
                    self.conn.execute(sql)
                self.conn.rollback()

    def test_privacy(self):
        self.assertIn("postnatal_contacts", privacy.DIRECT)
        self.born(ago=3)
        self.check(note="Private words")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT note FROM postnatal_contacts").fetchone()[0], "")


class Pages(Svc):
    def test_record_and_see(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=(today - datetime.timedelta(days=275)).isoformat())
        M.record_delivery(self.conn, self.clinic, self.user(), 1, "vaginal", 300, [baby()], delivered_at=(today - datetime.timedelta(days=2)).isoformat() + " 05:00")
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/antenatal/patient/1")
        for word in ("Postnatal care", "48 to 72 hours", "Due now", "Record a postnatal check"):
            self.assertIn(word, page)
        self.post(dent, "/antenatal/patient/1/postnatal", {"seen_on": "", "systolic": "145", "diastolic": "85", "temp": "38.1", "bleeding": "normal",
                                                           "feeding": "mixed", "mood": "1", "note": "<b>x</b>"})
        r = self.conn.execute("SELECT * FROM postnatal_contacts").fetchone()
        self.assertEqual((r["systolic"], r["temp_tenths"], r["bleeding"], r["feeding"], r["mood_concern"], r["day_after_birth"]), (145, 381, "normal", "mixed", 1, 2))
        page = self.page(dent, "/antenatal/patient/1")
        for word in ("140/90 or more", "38.0 or more", "Mood concern", "Breast milk and formula", "&lt;b&gt;x&lt;/b&gt;", "Checks kept: 1 of 4."):
            self.assertIn(word, page)
        board = self.page(dent, "/antenatal/postnatal")
        self.assertIn("Ama Mensah", board)
        self.assertIn("/antenatal/postnatal", self.page(dent, "/antenatal"))
        self.post(dent, f"/antenatal/postnatal/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM postnatal_contacts").fetchone()[0], "duplicate")

    def test_bad_input_and_who_is_kept_out(self):
        self.born(ago=0)
        r = self.post(self.login("dent"), "/antenatal/patient/1/postnatal", {"systolic": "", "diastolic": "80"}, follow_redirects=True)
        self.assertIn("Give the top blood pressure as a whole number from 50 to 260.", r.get_data(as_text=True))
        self.assertNotEqual(self.login("desk").get("/antenatal/postnatal").status_code, 200)
        self.assertEqual(self.post(self.login("dent"), "/antenatal/postnatal/9999/strike", {"reason": "duplicate"}).status_code, 404)
