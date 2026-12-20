"""v0.166: screens for suspected sepsis in people aged 16 or over: the band from NEWS2 and the clinician's criteria (NICE NG253), the review, lactate and
antibiotic times, what is overdue (antibiotics within 1 hour for high risk; review within 1 hour; lactate within 1 hour for moderate risk; an
antibiotics decision within 6 hours for low risk), closing, board and report. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import merge, privacy, sepsis as S


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1980-01-01' WHERE id IN (1, 2)")
        self.conn.commit()

    def visit(self, pid=1, at=0):
        vid = self.reg(pid=pid, mode="walk_in", at=at)
        self.conn.commit()
        return vid

    def scr(self, vid, news2=7, at=5, **kw):
        sid = S.screen(self.conn, self.clinic, self.user("dent"), vid, news2, at=stamp(mins(at)), now=mins(at), **kw)
        self.conn.commit()
        return sid

    def st(self, sid, name, at):
        S.step(self.conn, self.clinic, self.user("asst"), sid, name, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()

    def shut(self, sid, outcome="not_sepsis", at=200):
        S.close(self.conn, self.clinic, self.user("dent"), sid, outcome, now=mins(at))
        self.conn.commit()

    def srefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM sepsis_screens ORDER BY id")]
        kw.setdefault("now", mins(300))
        with self.assertRaises(S.SepsisError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM sepsis_screens ORDER BY id")], snap)
        return str(cm.exception)

    def person(self):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Esi', 'Test', '1970-01-01', '0200000000')").lastrowid
        self.conn.commit()
        return pid

    def row(self, sid):
        return self.conn.execute("SELECT * FROM sepsis_screens WHERE id = ?", (sid,)).fetchone()


class Bands(Svc):
    def test_band(self):
        for args, want in (((7,), "high"), ((20,), "high"), ((6,), "moderate"), ((5,), "moderate"), ((4,), "low"), ((1,), "low"), ((0,), "very_low"),
                           ((0, True), "high"), ((4, True), "high"), ((0, False, True), "moderate"), ((4, False, True), "moderate"),
                           ((0, False, False, True), "low"), ((6, False, False, True), "moderate")):
            self.assertEqual(S.band(*args), want, args)


class Screen(Svc):
    def test_screen(self):
        vid = self.visit()
        d = self.user("dent")
        self.assertIn("clinical staff", self.srefused(S.screen, self.user("desk"), vid, 7))
        for v, n, words in ((9999, 7, "going on"), (True, 7, "going on"), (str(vid), 7, "going on"), (vid, 21, "0 to 20"), (vid, -1, "0 to 20"),
                            (vid, "7", "0 to 20"), (vid, True, "0 to 20"), (vid, None, "0 to 20")):
            self.assertIn(words, self.srefused(S.screen, d, v, n))
        self.assertIn("before the visit began", self.srefused(S.screen, d, vid, 7, at=stamp(mins(-1))))
        self.assertIn("future", self.srefused(S.screen, d, vid, 7, at=stamp(mins(301))))
        self.assertIn("2026-12-31 14:30", self.srefused(S.screen, d, vid, 7, at="noon"))
        self.conn.execute("UPDATE patients SET dob = '2010-12-09' WHERE id = 1")
        self.assertIn("16 or over", self.srefused(S.screen, d, vid, 7, at=stamp(mins(5))))
        self.conn.execute("UPDATE patients SET dob = '2010-12-08' WHERE id = 1")
        self.conn.commit()
        sid = self.scr(vid, 3, other_moderate=1, concern="yes")
        r = self.row(sid)
        self.assertEqual((r["news2"], r["other_high"], r["other_moderate"], r["concern"], r["band"], r["screened_at"], r["patient_id"]),
                         (3, 0, 1, 1, "moderate", stamp(mins(5)), 1))
        self.assertIn("already has an open", self.srefused(S.screen, d, vid, 7))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'sepsis.screen'").fetchone()[0], "moderate")
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 2")
        other = self.visit(pid=2, at=1)
        self.assertIn("date of birth", self.srefused(S.screen, d, other, 7))
        self.leave(other, at=10)
        self.conn.commit()
        self.assertIn("going on", self.srefused(S.screen, d, other, 7))
        with self.assertRaises(S.SepsisError):
            S.screen(self.conn, self.other, self.user("mgr2"), vid, 7, now=mins(10))
        self.conn.rollback()

    def test_steps_and_close(self):
        vid = self.visit()
        sid = self.scr(vid, 8, at=5)
        a = self.user("asst")
        self.assertIn("clinical staff", self.srefused(S.step, self.user("desk"), sid, "review"))
        self.assertIn("not found", self.srefused(S.step, a, 9999, "review"))
        self.assertIn("not found", self.srefused(S.step, a, True, "review"))
        for name in ("", "fluids", None):
            self.assertIn("from the list", self.srefused(S.step, a, sid, name))
        self.assertIn("before the screen", self.srefused(S.step, a, sid, "review", at=stamp(mins(4))))
        self.assertIn("future", self.srefused(S.step, a, sid, "review", at=stamp(mins(301))))
        self.assertIn("Record the clinical review", self.srefused(S.close, self.user(), sid, "not_sepsis"))
        self.st(sid, "review", 20)
        self.assertEqual((self.row(sid)["review_at"], self.row(sid)["review_by"]), (stamp(mins(20)), a["id"]))
        self.assertIn("already recorded", self.srefused(S.step, a, sid, "review"))
        self.assertIn("Record the antibiotics", self.srefused(S.close, self.user(), sid, "treated"))
        for outcome in ("", "better", None):
            self.assertIn("outcome", self.srefused(S.close, self.user(), sid, outcome))
        self.st(sid, "antibiotics", 50)
        self.st(sid, "lactate", 30)
        self.assertIn("before its last step", self.srefused(S.close, self.user(), sid, "treated", at=stamp(mins(49))))
        S.close(self.conn, self.clinic, self.user(), sid, "treated", at=stamp(mins(50)), now=mins(60))
        self.conn.commit()
        self.assertEqual((self.row(sid)["outcome"], self.row(sid)["closed_at"]), ("treated", stamp(mins(50))))
        self.assertIn("already closed", self.srefused(S.close, self.user(), sid, "not_sepsis"))
        self.assertIn("is closed", self.srefused(S.step, a, sid, "lactate"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'sepsis.close'").fetchone()[0], "treated")
        again = self.scr(vid, 2, at=70)
        self.assertEqual(self.row(again)["band"], "low")
        with self.assertRaises(S.SepsisError):
            S.step(self.conn, self.other, self.user("mgr2"), again, "review", now=mins(80))
        self.conn.rollback()


class Board(Svc):
    def test_overdue_and_board(self):
        v1 = self.visit(pid=1, at=0)
        h = self.scr(v1, 9, at=0)
        r = self.row(h)
        self.assertEqual(S.overdue(r, mins(60)), [])
        self.assertEqual(S.overdue(r, mins(61)), ["antibiotics", "review"])
        self.st(h, "antibiotics", 30)
        self.assertEqual(S.overdue(self.row(h), mins(61)), ["review"])
        v2 = self.visit(pid=2, at=1)
        m = self.scr(v2, 5, at=2)
        self.assertEqual(S.overdue(self.row(m), mins(63)), ["review", "lactate"])
        self.st(m, "lactate", 10)
        self.assertEqual(S.overdue(self.row(m), mins(63)), ["review"])
        S.step(self.conn, self.clinic, self.user("dent"), m, "review", at=stamp(mins(11)), now=mins(11))
        S.close(self.conn, self.clinic, self.user("dent"), m, "not_sepsis", at=stamp(mins(12)), now=mins(12))
        self.conn.commit()
        self.assertEqual(S.overdue(self.row(m), mins(500)), [])
        v3 = self.visit(pid=self.person(), at=13)
        low = self.scr(v3, 2, at=14)
        self.st(low, "review", 20)
        self.assertEqual(S.overdue(self.row(low), mins(14 + 360)), [])
        self.assertEqual(S.overdue(self.row(low), mins(14 + 361)), ["decision"])
        b = S.board(self.conn, self.clinic, now=mins(100))
        self.assertEqual([(x["id"], x["minutes"], x["overdue"]) for x in b], [(h, 100, ["review"]), (low, 86, [])])
        self.assertEqual(S.board(self.conn, self.clinic, now=mins(0))[0]["minutes"], 0)
        self.assertEqual(S.board(self.conn, self.other, now=mins(100)), [])
        self.assertEqual([x["id"] for x in S.for_patient(self.conn, 1, 2)], [m])
        vl = self.row(self.scr(self.visit_for_very_low(), 0, at=20))
        self.assertEqual((vl["band"], S.overdue(vl, mins(1000))), ("very_low", []))

    def visit_for_very_low(self):
        return self.visit(pid=self.person(), at=15)


class Report(Svc):
    def test_report(self):
        empty = S.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(empty, {"screens": 0, "by_band": {"high": 0, "moderate": 0, "low": 0, "very_low": 0}, "by_outcome": {"treated": 0, "not_sepsis": 0},
                                 "open": 0, "high_abx_in_hour": None, "high_abx_median": None, "reviewed_in_hour": None})
        v1 = self.visit(pid=1, at=0)
        h1 = self.scr(v1, 7, at=0)
        self.st(h1, "antibiotics", 40)
        self.st(h1, "review", 10)
        self.shut(h1, "treated", at=100)
        h2 = self.scr(v1, 8, at=101)
        self.st(h2, "antibiotics", 101 + 61)
        h3 = self.scr(self.visit(pid=2, at=0), 9, at=2)
        self.st(h3, "antibiotics", 62)
        self.st(h3, "review", 3)
        self.shut(h3, "treated", at=150)
        m = self.scr(self.visit(pid=self.person(), at=151), 6, at=152)
        self.st(m, "review", 152 + 60)
        r = S.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(r, {"screens": 4, "by_band": {"high": 3, "moderate": 1, "low": 0, "very_low": 0}, "by_outcome": {"treated": 2, "not_sepsis": 0},
                             "open": 2, "high_abx_in_hour": 67, "high_abx_median": 60, "reviewed_in_hour": 100})
        self.st(m, "lactate", 300)
        self.shut(m, "not_sepsis", at=300)
        low = self.scr(self.visit(pid=self.person(), at=301), 1, at=302)
        self.st(low, "review", 302 + 61)
        r = S.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((r["reviewed_in_hour"], r["by_outcome"]["not_sepsis"], r["open"]), (50, 1, 2))
        self.assertEqual(S.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["screens"], 0)
        self.assertEqual(S.report(self.conn, self.other, TODAY, TODAY)["screens"], 0)
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(S.SepsisError) as cm:
                S.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(S.report(self.conn, self.clinic, "2025-12-07", TODAY)["screens"], 5)


class Database(Svc):
    def test_checks_privacy_merge(self):
        vid = self.visit(pid=2)
        sid = self.scr(vid, 7, at=5)
        for sql in ("UPDATE sepsis_screens SET band = 'low'", "UPDATE sepsis_screens SET news2 = 21, band = 'high'",
                    "UPDATE sepsis_screens SET review_at = '2026-12-08 10:04'", "UPDATE sepsis_screens SET lactate_at = '2026-12-08 10:04'",
                    "UPDATE sepsis_screens SET antibiotics_at = '2026-12-08 10:04'", "UPDATE sepsis_screens SET outcome = 'not_sepsis'",
                    "UPDATE sepsis_screens SET closed_at = '2026-12-08 11:00', outcome = 'not_sepsis'",
                    "UPDATE sepsis_screens SET review_at = '2026-12-08 10:10', closed_at = '2026-12-08 11:00', outcome = 'treated'",
                    "UPDATE sepsis_screens SET other_high = 2", "UPDATE sepsis_screens SET outcome = 'better'"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("""INSERT INTO sepsis_screens(clinic_id, patient_id, visit_id, news2, band, screened_at, screened_by)
                                 VALUES (1, 2, ?, 1, 'low', '2026-12-08 10:06', 1)""", (vid,))
        self.conn.rollback()
        self.assertIn("sepsis_screens", privacy.DIRECT)
        self.st(sid, "review", 6)
        self.shut(sid, at=7)
        self.leave(vid, at=8)
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.row(sid)["patient_id"], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services import emergency as E
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        dent = self.login("dent")
        self.assertIn("/sepsis", self.page(dent, "/ed"))
        self.assertIn("/sepsis/patient/1", self.page(dent, "/ed/patient/1"))
        self.assertIn("no visit going on", self.page(dent, "/sepsis/patient/1"))
        vid = E.register(self.conn, self.clinic, self.user("dent"), 1, 3, "walk_in", "Fever", now=now)
        self.conn.commit()
        self.assertIn("Record the screen", self.page(dent, "/sepsis/patient/1"))
        bad = self.post(dent, "/sepsis/patient/1/screen", {"visit_id": str(vid), "news2": "x"}, follow_redirects=True)
        self.assertIn("0 to 20", bad.get_data(as_text=True))
        self.post(dent, "/sepsis/patient/1/screen", {"visit_id": str(vid), "news2": "3", "other_high": "1"})
        sid = self.conn.execute("SELECT id FROM sepsis_screens").fetchone()[0]
        self.assertEqual(self.row(sid)["band"], "high")
        self.post(dent, f"/sepsis/{sid}/step", {"step": "review"})
        self.post(dent, f"/sepsis/{sid}/step", {"step": "antibiotics"})
        self.assertIsNotNone(self.row(sid)["antibiotics_at"])
        self.assertIn("High risk", self.page(dent, "/sepsis"))
        self.post(dent, f"/sepsis/{sid}/close", {"outcome": "treated"})
        self.assertEqual(self.row(sid)["outcome"], "treated")
        page = self.page(dent, "/sepsis")
        for word in ("No sepsis screen is open.", "High risk with antibiotics within 1 hour", "100%"):
            self.assertIn(word, page)
        for url in ("/sepsis/9999/step", "/sepsis/9999/close"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertEqual(self.post(dent, "/sepsis/patient/9999/screen", {}).status_code, 404)
        self.assertEqual(dent.get("/sepsis/patient/9999").status_code, 404)
        self.assertIn("one year or less", self.page(dent, "/sepsis?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/sepsis").status_code, 200)


class Gaps(Svc):
    def test_board_edges(self):
        low = self.scr(self.visit(pid=1, at=0), 2, at=0)
        high = self.scr(self.visit(pid=2, at=1), 8, at=3)
        self.assertEqual([x["id"] for x in S.board(self.conn, self.clinic, now=mins(10))], [high, low])
        self.assertEqual([x["minutes"] for x in S.board(self.conn, self.clinic, now=mins(-5))], [0, 0])
        self.st(high, "review", 4)
        S.close(self.conn, self.clinic, self.user(), high, "not_sepsis", at=stamp(mins(5)), now=mins(5))
        self.conn.commit()
        self.assertEqual(S.overdue(self.row(high), mins(500)), [])
        again = self.scr(self.conn.execute("SELECT visit_id FROM sepsis_screens WHERE id = ?", (high,)).fetchone()[0], 0, at=20)
        self.assertEqual([x["id"] for x in S.for_patient(self.conn, 1, 2)], [again, high])

    def test_report_edges(self):
        h = self.scr(self.visit(pid=1, at=0), 7, at=0)
        self.st(h, "antibiotics", 30)
        m = self.scr(self.visit(pid=2, at=0), 5, at=0)
        self.st(m, "antibiotics", 200)
        self.scr(self.visit(pid=self.person(), at=24 * 60), 9, at=24 * 60)
        self.scr(self.visit(pid=self.person(), at=1), 9, at=1)
        r = S.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((r["screens"], r["high_abx_median"], r["high_abx_in_hour"]), (3, 30, 50))

    def test_close_page_needs_an_outcome(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        from dental_os.services import emergency as E
        vid = E.register(self.conn, self.clinic, self.user("dent"), 1, 3, "walk_in", "Fever", now=now)
        sid = S.screen(self.conn, self.clinic, self.user("dent"), vid, 7, now=now)
        S.step(self.conn, self.clinic, self.user("dent"), sid, "review", now=now)
        S.step(self.conn, self.clinic, self.user("dent"), sid, "antibiotics", now=now)
        self.conn.commit()
        dent = self.login("dent")
        self.post(dent, f"/sepsis/{sid}/close", {})
        self.assertIsNone(self.row(sid)["closed_at"])
