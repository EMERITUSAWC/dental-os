"""v0.110: lab results on the disease registers. A manager marks a lab test as counting as HbA1c (in mmol/mol, or in percent turned into mmol/mol).
A checked result of that test then counts as the person's newest HbA1c on the diabetes register, against the clinic's target, unless a review on a
later or the same day has its own. Service rules first, then the pages."""
import datetime

from tests.test_v04 import Base
from dental_os.services import labtests as LT, problems as PR


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.test = LT.save_test(self.conn, self.clinic, 1, None, "A1C", "HbA1c", "blood", "mmol/mol", "20", "42", "0")
        self.pct = LT.save_test(self.conn, self.clinic, 1, None, "A1CP", "HbA1c percent", "blood", "%", "4", "6", "0")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="mgr"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def result(self, test, value, on="2026-12-10", pid=1, verify=True):
        oid = LT.place(self.conn, self.clinic, self.user("dent"), pid, test)
        LT.collect(self.conn, self.clinic, self.user("dent"), oid)
        LT.enter(self.conn, self.clinic, self.user("dent"), oid, value)
        if verify:
            LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
            self.conn.execute("UPDATE lab_orders SET verified_at = ? WHERE id = ?", (on + " 09:00:00", oid))
        self.conn.commit()
        return oid

    def mark(self, test, kind):
        PR.set_lab_reading(self.conn, self.clinic, self.user(), test, kind)
        self.conn.commit()

    def refused(self, fn, *a):
        before = [tuple(r) for r in self.conn.execute("SELECT id, register_reading FROM lab_tests ORDER BY id")]
        with self.assertRaises(PR.ProblemError) as cm:
            fn(*a)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT id, register_reading FROM lab_tests ORDER BY id")], before)
        return str(cm.exception)


class Marking(Svc):
    def test_a_manager_marks_a_test_and_can_unmark_it(self):
        self.mark(self.test, "hba1c_mmol")
        self.assertEqual(self.conn.execute("SELECT register_reading FROM lab_tests WHERE id = ?", (self.test,)).fetchone()[0], "hba1c_mmol")
        self.mark(self.test, "")
        self.assertEqual(self.conn.execute("SELECT register_reading FROM lab_tests WHERE id = ?", (self.test,)).fetchone()[0], "")
        log = [r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'register.lab_reading' ORDER BY id")]
        self.assertEqual(log, ["hba1c_mmol", "none"])

    def test_only_a_manager_with_a_test_of_the_clinic_and_a_kind_from_the_list(self):
        self.assertEqual(self.refused(PR.set_lab_reading, self.conn, self.clinic, self.user("dent"), self.test, "hba1c_mmol"),
                         "Only a manager can change what counts on the registers.")
        self.assertEqual(self.refused(PR.set_lab_reading, self.conn, self.clinic, self.user(), self.test, "cholesterol"),
                         "Pick what the test counts as, from the list.")
        self.assertEqual(self.refused(PR.set_lab_reading, self.conn, self.clinic, self.user(), 99999, "hba1c_mmol"), "That lab test was not found.")
        self.assertEqual(self.refused(PR.set_lab_reading, self.conn, self.other, self.user("mgr2"), self.test, "hba1c_mmol"), "That lab test was not found.")


class Converting(Svc):
    def test_percent_is_turned_into_mmol_per_mol(self):
        self.assertEqual(PR.lab_hba1c("hba1c_percent", "6.5"), 48)
        self.assertEqual(PR.lab_hba1c("hba1c_percent", "7"), 53)
        self.assertEqual(PR.lab_hba1c("hba1c_percent", "10.0"), 86)
        self.assertEqual(PR.lab_hba1c("hba1c_mmol", "52.4"), 52)
        self.assertEqual(PR.lab_hba1c("hba1c_mmol", "52.5"), 52)        # rounds to even, as Python does

    def test_odd_values_are_left_out(self):
        for kind, value in (("hba1c_mmol", "high"), ("hba1c_mmol", None), ("hba1c_mmol", "14"), ("hba1c_mmol", "251"), ("hba1c_percent", "2"),
                            ("other", "50")):
            self.assertIsNone(PR.lab_hba1c(kind, value), (kind, value))
        self.assertEqual(PR.lab_hba1c("hba1c_mmol", "15"), 15)
        self.assertEqual(PR.lab_hba1c("hba1c_mmol", "250"), 250)


class Readings(Svc):
    def test_a_checked_result_of_a_marked_test_is_the_newest_hba1c(self):
        self.mark(self.test, "hba1c_mmol")
        self.result(self.test, "58", on="2026-12-10")
        r = PR.latest_readings(self.conn, 1, 1)
        self.assertEqual((r["hba1c"], r["hba1c_on"], r["hba1c_from"]), (58, "2026-12-10", "lab"))

    def test_an_unmarked_test_an_unchecked_result_or_another_person_does_not_count(self):
        self.result(self.test, "58")
        self.assertIsNone(PR.latest_readings(self.conn, 1, 1)["hba1c"])
        self.mark(self.test, "hba1c_mmol")
        self.conn.execute("UPDATE lab_orders SET status = 'resulted', verified_at = NULL, verified_by = NULL")
        self.conn.commit()
        self.assertIsNone(PR.latest_readings(self.conn, 1, 1)["hba1c"])
        self.result(self.test, "60", pid=2)
        self.assertIsNone(PR.latest_readings(self.conn, 1, 1)["hba1c"])

    def test_the_newest_of_review_and_lab_wins_and_a_review_wins_the_same_day(self):
        self.mark(self.pct, "hba1c_percent")
        PR.add(self.conn, self.clinic, self.user("dent"), 1, "E11.9", "Type 2 diabetes", now=datetime.datetime(2026, 11, 1, 9, 0))
        PR.review(self.conn, self.clinic, self.user("dent"), 1, "diabetes", on="2026-12-05", now=datetime.datetime(2026, 12, 12, 9, 0), readings={"hba1c": 50})
        self.conn.commit()
        self.result(self.pct, "7.0", on="2026-12-10")
        r = PR.latest_readings(self.conn, 1, 1)
        self.assertEqual((r["hba1c"], r["hba1c_from"]), (53, "lab"))
        PR.review(self.conn, self.clinic, self.user("dent"), 1, "diabetes", on="2026-12-10", now=datetime.datetime(2026, 12, 12, 9, 0), readings={"hba1c": 47})
        self.conn.commit()
        r = PR.latest_readings(self.conn, 1, 1)
        self.assertEqual((r["hba1c"], r["hba1c_from"]), (47, "review"))

    def test_the_newest_usable_result_is_taken_and_a_bad_newest_one_is_skipped(self):
        self.conn.execute("UPDATE lab_tests SET ref_low = NULL, ref_high = NULL WHERE id = ?", (self.test,))
        self.conn.commit()
        self.mark(self.test, "hba1c_mmol")
        self.result(self.test, "61", on="2026-12-01")
        self.result(self.test, "haemolysed", on="2026-12-09")
        r = PR.latest_readings(self.conn, 1, 1)
        self.assertEqual((r["hba1c"], r["hba1c_on"]), (61, "2026-12-01"))
        self.result(self.test, "66", on="2026-12-11")
        self.assertEqual(PR.latest_readings(self.conn, 1, 1)["hba1c"], 66)

    def test_a_lab_result_counts_against_the_target(self):
        self.mark(self.test, "hba1c_mmol")
        PR.add(self.conn, self.clinic, self.user("dent"), 1, "E11.9", "Type 2 diabetes", now=datetime.datetime(2026, 11, 1, 9, 0))
        PR.set_targets(self.conn, self.clinic, self.user(), "diabetes", hba1c="53")
        self.conn.commit()
        self.result(self.test, "54")
        m = PR.members(self.conn, self.clinic, "diabetes", now=datetime.datetime(2026, 12, 12, 9, 0))[0]
        self.assertTrue(m["hba1c_above"])


class Pages(Svc):
    def test_a_manager_marks_a_test_on_the_setup_page_and_the_register_shows_the_lab_reading(self):
        mgr = self.login("mgr")
        self.assertIn("Lab results on the disease registers", self.page(mgr, "/labtests/setup"))
        r = self.post(mgr, "/labtests/setup/register-reading", {"test_id": str(self.test), "kind": "hba1c_mmol"}, follow_redirects=True)
        self.assertIn("Saved.", r.get_data(as_text=True))
        PR.add(self.conn, self.clinic, self.user("dent"), 1, "E11.9", "Type 2 diabetes", now=datetime.datetime(2026, 11, 1, 9, 0))
        self.conn.commit()
        self.result(self.test, "59")
        self.assertIn("(Lab)", self.page(mgr, "/registers?register=diabetes"))
        self.assertIn("from a lab result", self.page(mgr, "/patients/1/problems"))
        r = self.post(mgr, "/labtests/setup/register-reading", {"test_id": str(self.test), "kind": "ldl"}, follow_redirects=True)
        self.assertIn("Pick what the test counts as, from the list.", r.get_data(as_text=True))

    def test_only_managers_change_it(self):
        for name in ("dent", "asst", "desk"):
            self.assertEqual(self.post(self.login(name), "/labtests/setup/register-reading", {"test_id": str(self.test), "kind": "hba1c_mmol"}).status_code, 403)
        r = self.post(self.login("mgr2"), "/labtests/setup/register-reading", {"test_id": str(self.test), "kind": "hba1c_mmol"}, follow_redirects=True)
        self.assertIn("That lab test was not found.", r.get_data(as_text=True))
        self.assertEqual(self.conn.execute("SELECT register_reading FROM lab_tests WHERE id = ?", (self.test,)).fetchone()[0], "")
