"""v0.112: the printed lab report. A clinician prints the checked results of one person between two dates (the last 30 days by default), in the
person's language, with the limits used, the flag, whether a result was critical or corrected, and who checked it. Results not checked yet are only
counted, never printed. Service rules first, then the page."""
import datetime

from tests.test_v04 import Base
from dental_os.services import labtests as LT
from dental_os.services.timeutil import now_local


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.glu = LT.save_test(self.conn, self.clinic, 1, None, "GLU", "Glucose", "blood", "mmol/L", "3.9", "5.5", "0", crit_low="2.5", crit_high="20")
        self.uri = LT.save_test(self.conn, self.clinic, 1, None, "UPT", "Urine pregnancy", "urine", "", None, None, "0")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="mgr"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def result(self, test, value, on="2026-12-10", pid=1, verify=True, collect=True, enter=True):
        oid = LT.place(self.conn, self.clinic, self.user("dent"), pid, test)
        if collect:
            LT.collect(self.conn, self.clinic, self.user("dent"), oid)
        if enter:
            LT.enter(self.conn, self.clinic, self.user("dent"), oid, value)
        if verify:
            LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
            self.conn.execute("UPDATE lab_orders SET verified_at = ? WHERE id = ?", (on + " 09:00:00", oid))
        self.conn.commit()
        return oid

    def rep(self, start="2026-12-01", end="2026-12-31", pid=1, clinic=None):
        return LT.report(self.conn, clinic or self.clinic, pid, start, end)


class Report(Svc):
    def test_checked_results_in_the_dates_are_listed_oldest_first_with_what_the_report_needs(self):
        late = self.result(self.glu, "7.1", on="2026-12-20")
        early = self.result(self.uri, "Negative", on="2026-12-05")
        r = self.rep()
        self.assertEqual([o["id"] for o in r["rows"]], [early, late])
        g = r["rows"][1]
        self.assertEqual((g["test_name"], g["specimen"], g["result_value"], g["result_unit"], g["ref_low"], g["ref_high"], g["flag"], g["critical"]),
                         ("Glucose", "blood", "7.1", "mmol/L", "3.9", "5.5", "H", False))
        self.assertEqual(g["verified_name"], self.user("mgr")["display_name"])
        self.assertTrue(g["collected_at"])
        self.assertEqual((r["start"], r["end"]), ("2026-12-01", "2026-12-31"))

    def test_both_end_dates_are_included_and_outside_ones_left_out(self):
        self.result(self.glu, "5.0", on="2026-11-30")
        a = self.result(self.glu, "5.0", on="2026-12-01")
        b = self.result(self.glu, "5.0", on="2026-12-31")
        self.result(self.glu, "5.0", on="2027-01-01")
        self.assertEqual([o["id"] for o in self.rep()["rows"]], [a, b])

    def test_results_not_checked_are_counted_and_never_printed(self):
        third = LT.save_test(self.conn, self.clinic, 1, None, "HB", "Haemoglobin", "blood", "g/dL", "12", "16", "0")
        self.result(self.glu, "5.0", verify=False)
        self.result(self.uri, "", verify=False, enter=False)
        self.result(third, "", verify=False, enter=False, collect=False)
        done = self.result(self.glu, "5.0")
        r = self.rep()
        self.assertEqual(([o["id"] for o in r["rows"]], r["waiting"]), ([done], 3))

    def test_cancelled_tests_are_neither_printed_nor_counted(self):
        oid = self.result(self.glu, "", verify=False, enter=False)
        LT.cancel(self.conn, self.clinic, self.user("mgr"), oid, "spilt")
        self.conn.commit()
        r = self.rep()
        self.assertEqual((r["rows"], r["waiting"]), ([], 0))

    def test_critical_and_corrected_results_are_marked(self):
        crit = self.result(self.glu, "1.9")
        fixed = self.result(self.glu, "6.0", on="2026-12-11")
        LT.correct(self.conn, self.clinic, self.user("mgr"), fixed, "6.1", "typo")
        self.conn.commit()
        rows = {o["id"]: o for o in self.rep()["rows"]}
        self.assertEqual((rows[crit]["critical"], rows[crit]["flag"], rows[crit]["corrections"]), (True, "L", 0))
        self.assertEqual((rows[fixed]["critical"], rows[fixed]["corrections"], rows[fixed]["result_value"]), (False, 1, "6.1"))

    def test_only_the_persons_own_results_in_their_clinic(self):
        mine = self.result(self.glu, "5.0", pid=1)
        self.result(self.glu, "5.0", pid=2)
        self.assertEqual([o["id"] for o in self.rep()["rows"]], [mine])
        self.assertEqual(self.rep(clinic=self.other)["rows"], [])

    def test_the_default_is_the_last_30_days_ending_today(self):
        today = now_local(self.clinic["timezone"]).date()
        r = LT.report(self.conn, self.clinic, 1)
        self.assertEqual((r["start"], r["end"], r["printed_on"]), ((today - datetime.timedelta(days=29)).isoformat(), today.isoformat(), today.isoformat()))
        r = LT.report(self.conn, self.clinic, 1, None, "2026-12-31")
        self.assertEqual(r["start"], "2026-12-02")

    def test_bad_dates_are_refused(self):
        for start, end, msg in (("2026-12-31", "2026-12-01", "The first date comes after the last."),
                                ("2026-1-1", "2026-12-01", "Give both dates as 2026-12-31."),
                                ("2026-12-01", "tomorrow", "Give both dates as 2026-12-31."),
                                ("20261201", "2026-12-31", "Give both dates as 2026-12-31."),
                                ("2025-11-30", "2026-12-01", "A report can cover up to 366 days.")):
            with self.assertRaises(LT.LabError) as cm:
                self.rep(start, end)
            self.assertEqual(str(cm.exception), msg, (start, end))
        self.assertEqual(self.rep("2025-12-01", "2026-12-01")["rows"], [])      # exactly 366 days, both ends included, is allowed


class Pages(Svc):
    def today(self):
        return now_local(self.clinic["timezone"]).date().isoformat()

    def test_the_report_prints_the_checked_results(self):
        self.result(self.glu, "7.1", on=self.today())
        self.result(self.glu, "", verify=False, enter=False)
        page = self.page(self.login("dent"), "/labtests/patient/1/report")
        for word in ("Laboratory report", "Glucose", "7.1", "mmol/L", "3.9 - 5.5", "High", "Tests still waiting for a result are not on this report: 1."):
            self.assertIn(word, page)

    def test_the_lab_page_links_to_the_report(self):
        self.assertIn("/labtests/patient/1/report", self.page(self.login("dent"), "/labtests/patient/1"))

    def test_the_report_is_in_the_persons_language(self):
        self.conn.execute("UPDATE patients SET language = 'es' WHERE id = 1")
        self.conn.commit()
        self.result(self.uri, "Negative", on=self.today())
        page = self.page(self.login("dent"), "/labtests/patient/1/report")
        for word in ("Informe de laboratorio", "Orina", "Pregunte a la clínica"):
            self.assertIn(word, page)

    def test_viewing_it_is_in_the_access_log(self):
        self.page(self.login("dent"), "/labtests/patient/1/report")
        rows = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'record.view' AND object_id = 1").fetchall()
        self.assertIn("labtests.report", [r[0] for r in rows])

    def test_bad_dates_go_back_with_the_reason(self):
        r = self.login("dent").get("/labtests/patient/1/report?start=2026-12-31&end=2026-12-01", follow_redirects=True)
        self.assertIn("The first date comes after the last.", r.get_data(as_text=True))

    def test_front_desk_and_other_clinics_cannot_see_it(self):
        self.assertNotEqual(self.login("front").get("/labtests/patient/1/report").status_code, 200)
        other_pid = self.conn.execute("SELECT id FROM patients WHERE clinic_id = 2 LIMIT 1").fetchone()[0]
        self.assertEqual(self.login("dent").get(f"/labtests/patient/{other_pid}/report").status_code, 404)
