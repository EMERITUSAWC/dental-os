"""v0.184: theatre sessions and how much of them was used. A manager plans sessions (a theatre, a day, a start, an end and the surgeon whose
list it is), one day or weekly for up to 12 weeks, and can cancel one with a reason from a list. Two planned sessions in one theatre cannot
overlap. Each session shows capped utilisation (touch time inside the session, as a share of its planned time), the uncapped figure, late
starts, early finishes and overruns (Anaesthesiology and Perioperative Science, 2024). All data here is made up."""
from tests.test_v183 import Svc as Base
from tests.test_v87 import DAY, mins
from dental_os.services import theatre as T, theatresessions as TS


class Svc(Base):
    def srefused(self, fn, *a, **kw):
        self.conn.commit()
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM theatre_sessions ORDER BY id")]
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM theatre_sessions ORDER BY id")], snap)
        return str(cm.exception)

    def session(self, starts="10:00", ends="12:00", day=DAY, theatre=None, weeks=1, surgeon=None):
        ids = TS.add(self.conn, self.clinic, self.user("mgr"), theatre or self.t1, day, starts, ends, surgeon, weeks)
        self.conn.commit()
        return ids[0] if weeks == 1 else ids

    def done_case(self, pid, start, base, theatre=None):
        cid = self.book(pid=pid, theatre=theatre, start=start)
        self.here(pid, at=base - 5)
        self.run_to(cid, "patient_out", base=base)
        self.conn.commit()
        return cid


class Planning(Svc):
    def test_a_session_is_planned(self):
        m = self.user("mgr")
        self.assertIn("Only a manager", self.srefused(TS.add, self.user("dent"), self.t1, DAY, "08:30", "13:00"))
        self.assertIn("theatre in use", self.srefused(TS.add, m, 9999, DAY, "08:30", "13:00"))
        self.assertIn("theatre in use", self.srefused(TS.add, m, True, DAY, "08:30", "13:00"))
        theirs = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Their theatre")
        old = T.add_theatre(self.conn, self.clinic, m, "Old theatre")
        self.conn.execute("UPDATE theatres SET active = 0 WHERE id = ?", (old,))
        self.conn.commit()
        self.assertIn("theatre in use", self.srefused(TS.add, m, theirs, DAY, "08:30", "13:00"))
        self.assertIn("theatre in use", self.srefused(TS.add, m, old, DAY, "08:30", "13:00"))
        for bad in ("2026-12-32", "08/12/2026", None):
            self.assertIn("day as", self.srefused(TS.add, m, self.t1, bad, "08:30", "13:00"))
        for bad in ("8:30", "25:00", "0830", None, " 08:30x"):
            self.assertIn("08:30", self.srefused(TS.add, m, self.t1, DAY, bad, "13:00"))
        self.assertIn("end after", self.srefused(TS.add, m, self.t1, DAY, "13:00", "13:00"))
        self.assertIn("end after", self.srefused(TS.add, m, self.t1, DAY, "13:00", "08:30"))
        self.assertIn("surgeon", self.srefused(TS.add, m, self.t1, DAY, "08:30", "13:00", self.foreign_doc))
        self.assertIn("surgeon", self.srefused(TS.add, m, self.t1, DAY, "08:30", "13:00", "1"))
        for bad in (0, 13, "2", True):
            self.assertIn("1 to 12 weeks", self.srefused(TS.add, m, self.t1, DAY, "08:30", "13:00", None, bad))
        sid = self.session(" 08:30 ".strip(), "13:00", surgeon=self.surgeon)
        row = TS.get(self.conn, 1, sid)
        self.assertEqual((row["theatre_id"], row["day"], row["starts"], row["ends"], row["surgeon_provider_id"], row["status"]),
                         (self.t1, DAY, "08:30", "13:00", self.surgeon, "planned"))
        self.assertIsNone(TS.get(self.conn, 2, sid))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.session_add'").fetchone()[0], "1 sessions")

    def test_no_overlap_in_one_theatre(self):
        m = self.user("mgr")
        self.session("08:30", "13:00")
        self.assertIn("already has a session at that time", self.srefused(TS.add, m, self.t1, DAY, "12:00", "17:00"))
        self.assertIn("already has a session at that time", self.srefused(TS.add, m, self.t1, DAY, "08:00", "09:00"))
        self.assertIn("already has a session at that time", self.srefused(TS.add, m, self.t1, DAY, "09:00", "10:00"))
        self.session("13:00", "17:00")
        self.session("13:00", "17:00", theatre=self.t2)
        self.session("08:30", "13:00", theatre=self.t2)
        self.session("08:30", "13:00", day="2026-12-09")

    def test_weekly(self):
        m = self.user("mgr")
        self.session("08:30", "13:00", day="2026-12-22")
        self.assertIn("one of those days", self.srefused(TS.add, m, self.t1, DAY, "09:00", "10:00", None, 4))
        ids = self.session("08:30", "13:00", weeks=2)
        days = [TS.get(self.conn, 1, i)["day"] for i in ids]
        self.assertEqual(days, ["2026-12-08", "2026-12-15"])

    def test_cancel(self):
        m = self.user("mgr")
        sid = self.session()
        self.assertIn("Only a manager", self.srefused(TS.cancel, self.user("dent"), sid, "no_surgeon"))
        self.assertIn("from the list", self.srefused(TS.cancel, m, sid, "bored"))
        self.assertIn("not found", self.srefused(TS.cancel, m, sid + 50, "no_surgeon"))
        TS.cancel(self.conn, self.clinic, m, sid, "no_surgeon")
        self.conn.commit()
        row = TS.get(self.conn, 1, sid)
        self.assertEqual((row["status"], row["cancel_reason"]), ("cancelled", "no_surgeon"))
        self.assertIsNotNone(row["cancelled_at"])
        self.assertIn("already cancelled", self.srefused(TS.cancel, m, sid, "other"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.session_cancel'").fetchone()[0], "no_surgeon")
        self.session()                       # a cancelled session leaves the time free
        self.assertEqual(TS.for_day(self.conn, 1, DAY)[0]["status"], "planned")
        self.assertEqual(len(TS.for_day(self.conn, 1, DAY)), 1)


class Use(Svc):
    def test_capped_and_uncapped(self):
        sid = self.session("10:00", "12:00")
        empty = TS.use(self.conn, 1, TS.get(self.conn, 1, sid))
        self.assertEqual((empty["cases"], empty["capped_minutes"], empty["capped_pct"], empty["late_start"], empty["late_start_minutes"]),
                         (0, 0, 0.0, False, None))
        self.done_case(1, 60, 10)            # in at 10:10, out at 11:10
        u = TS.use(self.conn, 1, TS.get(self.conn, 1, sid))
        self.assertEqual((u["planned_minutes"], u["cases"], u["capped_minutes"], u["uncapped_minutes"], u["capped_pct"]), (120, 1, 60, 60, 50.0))
        self.assertEqual((u["late_start_minutes"], u["late_start"], u["early_finish_minutes"], u["early_finish"], u["overrun"]), (10, False, 50, True, False))
        self.done_case(2, 130, 100)          # in at 11:40, out at 12:40
        u = TS.use(self.conn, 1, TS.get(self.conn, 1, sid))
        self.assertEqual((u["cases"], u["capped_minutes"], u["uncapped_minutes"], u["capped_pct"], u["uncapped_pct"]), (2, 80, 120, 66.7, 100.0))
        self.assertEqual((u["early_finish_minutes"], u["early_finish"], u["overrun_minutes"], u["overrun"]), (0, False, 40, True))
        self.assertEqual(u["late_start_minutes"], 10)

    def test_the_15_minute_limits(self):
        sid = self.session("10:00", "11:20")
        self.done_case(1, 60, 15)            # in at 10:15, out at 11:15
        u = TS.use(self.conn, 1, TS.get(self.conn, 1, sid))
        self.assertEqual((u["late_start_minutes"], u["late_start"], u["early_finish_minutes"], u["early_finish"]), (15, False, 5, False))

    def test_only_done_cases_in_that_theatre(self):
        sid = self.session("10:00", "12:00")
        self.done_case(1, 60, 10, theatre=self.t2)
        live = self.book(pid=2, start=30)
        self.here(2, at=20)
        self.step("bring_in", live, 25)
        self.conn.commit()
        self.assertEqual(TS.use(self.conn, 1, TS.get(self.conn, 1, sid))["cases"], 0)
        before = self.session("07:00", "09:00")
        self.assertEqual(TS.use(self.conn, 1, TS.get(self.conn, 1, before))["cases"], 0)
        for starts, ends in (("09:00", "10:10"), ("11:10", "12:00")):          # touching the case's ends, not overlapping
            touch = self.session(starts, ends, theatre=self.t2)
            self.assertEqual(TS.use(self.conn, 1, TS.get(self.conn, 1, touch))["cases"], 0)

    def test_a_late_start(self):
        sid = self.session("09:00", "12:00")
        self.done_case(1, 60, 10)            # in at 10:10: 70 minutes late
        u = TS.use(self.conn, 1, TS.get(self.conn, 1, sid))
        self.assertEqual((u["late_start_minutes"], u["late_start"]), (70, True))
        early = self.session("10:00", "10:30", theatre=self.t2)
        self.done_case(2, 60, 3, theatre=self.t2)     # in at 10:03, out at 11:03
        u = TS.use(self.conn, 1, TS.get(self.conn, 1, early))
        self.assertEqual((u["late_start_minutes"], u["late_start"], u["capped_minutes"], u["uncapped_minutes"]), (3, False, 27, 60))


class Week(Svc):
    def test_the_week(self):
        monday = self.session("08:00", "09:00", day="2026-12-07")
        sunday = self.session("08:00", "09:00", day="2026-12-13")
        self.session("08:00", "09:00", day="2026-12-14")
        gone = self.session("10:00", "11:00")
        TS.cancel(self.conn, self.clinic, self.user("mgr"), gone, "closed")
        self.conn.commit()
        w = TS.week(self.conn, self.clinic, DAY)
        self.assertEqual((w["monday"], w["sunday"], w["previous"], w["next"]), ("2026-12-07", "2026-12-13", "2026-11-30", "2026-12-14"))
        self.assertEqual([r["id"] for r in w["sessions"]], [monday, gone, sunday])
        self.assertIsNone([r for r in w["sessions"] if r["id"] == gone][0]["use"])
        self.assertEqual([r for r in w["sessions"] if r["id"] == monday][0]["use"]["planned_minutes"], 60)
        self.assertIn("date as", self.srefused(TS.week, "2026-13-01"))


class Report(Svc):
    def test_report(self):
        a = self.session("10:00", "12:00")
        self.session("13:00", "15:00")
        c = self.session("08:00", "09:00", theatre=self.t2)
        TS.cancel(self.conn, self.clinic, self.user("mgr"), c, "no_cases")
        self.session("08:00", "09:00", day="2026-12-09")
        self.conn.commit()
        self.done_case(1, 60, 10)
        r = TS.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["sessions"], r["cancelled"], r["planned_minutes"], r["capped_minutes"], r["capped_pct"], r["empty"]), (2, 1, 240, 60, 25.0, 1))
        self.assertEqual((r["late_starts"], r["early_finishes"], r["overruns"], r["cancel_reasons"]["no_cases"]), (0, 1, 0, 1))
        self.assertEqual(TS.report(self.conn, self.clinic, DAY, "2026-12-09")["sessions"], 3)
        self.assertEqual(TS.report(self.conn, self.other, DAY, DAY)["sessions"], 0)
        self.assertIn("comes after", self.srefused(TS.report, "2026-12-09", DAY))
        self.assertIn("one year", self.srefused(TS.report, "2025-01-01", DAY))
        self.assertNotEqual(a, c)


class DatabaseRules(Svc):
    def test_database_rules(self):
        sid = self.session()
        mgr = self.user("mgr")["id"]
        bad = [("UPDATE theatre_sessions SET ends = '09:00' WHERE id = ?", (sid,)),
               ("UPDATE theatre_sessions SET status = 'cancelled' WHERE id = ?", (sid,)),
               ("UPDATE theatre_sessions SET cancel_reason = 'other' WHERE id = ?", (sid,)),
               ("UPDATE theatre_sessions SET status = 'gone', cancel_reason = 'other', cancelled_at = '2026-12-08' WHERE id = ?", (sid,)),
               ("UPDATE theatre_sessions SET status = 'cancelled', cancel_reason = 'bored', cancelled_at = '2026-12-08' WHERE id = ?", (sid,)),
               ("UPDATE theatre_sessions SET day = '2026-1-8' WHERE id = ?", (sid,)),
               ("UPDATE theatre_sessions SET starts = '10:0' WHERE id = ?", (sid,)),
               ("UPDATE theatre_sessions SET ends = '12:0' WHERE id = ?", (sid,))]
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        self.conn.execute("UPDATE theatre_sessions SET status = 'cancelled', cancel_reason = 'other', cancelled_at = '2026-12-08', cancelled_by = ? WHERE id = ?", (mgr, sid))
        self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        mgr, dent = self.login("mgr"), self.login("dent")
        self.assertIn("/theatre/sessions", self.page(dent, "/theatre?date=" + DAY))
        self.assertNotIn("Plan the sessions", self.page(dent, "/theatre/sessions?date=" + DAY))
        self.assertEqual(self.post(dent, "/theatre/sessions", {"theatre_id": str(self.t1), "day": DAY, "starts": "08:30", "ends": "13:00"}).status_code, 403)
        self.post(mgr, "/theatre/sessions", {"theatre_id": str(self.t1), "day": DAY, "starts": "08:30", "ends": "13:00", "surgeon_id": str(self.surgeon), "weeks": "2"})
        self.assertEqual(self.count("theatre_sessions"), 2)
        out = self.post(mgr, "/theatre/sessions", {"theatre_id": str(self.t1), "day": DAY, "starts": "09:00", "ends": "10:00", "weeks": "x"},
                        follow_redirects=True).get_data(as_text=True)
        self.assertIn("1 to 12 weeks", out)
        page = self.page(mgr, "/theatre/sessions?date=" + DAY)
        self.assertIn("08:30 - 13:00", page)
        self.assertIn("Plan the sessions", page)
        self.assertIn("Session 08:30 - 13:00", self.page(dent, "/theatre?date=" + DAY))
        self.assertNotIn("Cancel the session", self.page(dent, "/theatre/sessions?date=" + DAY))
        self.assertIn("Cancel the session", page)
        sid = self.conn.execute("SELECT MIN(id) FROM theatre_sessions").fetchone()[0]
        self.assertEqual(self.post(dent, f"/theatre/sessions/{sid}/cancel", {"reason": "no_cases"}).status_code, 403)
        self.post(mgr, f"/theatre/sessions/{sid}/cancel", {"reason": "no_cases"})
        self.assertIn("No cases to book", self.page(mgr, "/theatre/sessions?date=" + DAY))
        self.assertEqual(self.post(mgr, "/theatre/sessions/9999/cancel", {"reason": "no_cases"}).status_code, 404)
        report = self.page(dent, f"/theatre/report?start={DAY}&end={DAY}")
        self.assertIn("Sessions cancelled", report)
        self.assertIn("Sessions planned", self.page(dent, f"/theatre/report?start={DAY}&end=2026-12-16"))
        self.assertIn("Give the date", self.page(dent, "/theatre/sessions?date=bad"))
