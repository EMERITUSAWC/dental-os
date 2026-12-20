"""v0.201: critical lab results passed on in time. A manager sets how many minutes a critical result may stay open before someone is told
(no number is built in). The open alerts show the minutes open and a mark past that time, and the report counts the results passed on, those
in time and the median minutes. Alert times are UTC, as the database keeps them. All data here is made up."""
import datetime

from tests.test_v95 import Svc as Base
from dental_os.services import labcritical as C, labpanels as LP


def utc(text):
    return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M")


class Svc(Base):
    def alert(self, raised, told_at=None, pid=1, value="6.8"):
        """A critical potassium result for the person, its alert raised at a set UTC time and passed on at another (or left open)."""
        tid = self.conn.execute("SELECT id FROM lab_tests WHERE code = 'K' AND clinic_id = 1").fetchone()
        oid = self.resulted(value, tid=tid[0] if tid else self.crit(), pid=pid)
        self.conn.commit()
        aid = self.conn.execute("SELECT id FROM lab_alerts WHERE order_id = ?", (oid,)).fetchone()[0]
        self.conn.execute("UPDATE lab_alerts SET raised_at = ? WHERE id = ?", (raised + ":00", aid))
        if told_at:
            LP.acknowledge(self.conn, self.clinic, self.user("asst"), aid, "Dr Mensah, by phone")
            self.conn.execute("UPDATE lab_alerts SET acknowledged_at = ? WHERE id = ?", (told_at + ":00", aid))
        self.conn.commit()
        return aid

    def crefused(self, fn, *a, **kw):
        self.conn.commit()
        snap = [tuple(r) for x in ("lab_critical_settings", "audit_log") for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        with self.assertRaises(C.CriticalError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in ("lab_critical_settings", "audit_log") for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def limit(self, n):
        C.set_minutes(self.conn, self.clinic, self.user("mgr"), n)
        self.conn.commit()


class Setting(Svc):
    def test_a_manager_sets_the_minutes(self):
        self.assertIsNone(C.minutes(self.conn, 1))
        self.assertIn("manager", self.crefused(C.set_minutes, self.user("dent"), "30"))
        for bad in ("0", "1441", "x", "6 0", "1.5", None, 30, "６"):
            self.assertIn("1 to 1440", self.crefused(C.set_minutes, self.user("mgr"), bad))
        self.limit(" 30 ")
        self.assertEqual((C.minutes(self.conn, 1), C.minutes(self.conn, 2)), (30, None))
        self.limit("1440")
        self.assertEqual(C.minutes(self.conn, 1), 1440)
        self.limit("")
        self.assertIsNone(C.minutes(self.conn, 1))
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'lab.critical_minutes' ORDER BY id").fetchall()
        self.assertEqual([x["detail"] for x in log], ["30", "1440", "none"])
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO lab_critical_settings(clinic_id, minutes) VALUES (2, 1441)")
        self.conn.rollback()


class OpenList(Svc):
    def test_minutes_open_and_past_the_time(self):
        a = self.alert("2026-12-08 10:00")
        b = self.alert("2026-12-08 10:30", pid=2)
        self.alert("2026-12-08 09:00", told_at="2026-12-08 09:05")                 # passed on: not listed
        now = utc("2026-12-08 11:00")
        rows = C.open_list(self.conn, self.clinic, now=now)
        self.assertEqual([(r["id"], r["minutes_open"], r["overdue"]) for r in rows], [(a, 60, False), (b, 30, False)])   # no time set
        self.limit("30")
        rows = C.open_list(self.conn, self.clinic, now=now)
        self.assertEqual([(r["id"], r["overdue"]) for r in rows], [(a, True), (b, False)])                             # 30 on the dot is not late
        self.assertEqual(C.open_list(self.conn, self.clinic, now=utc("2026-12-08 09:00"))[0]["minutes_open"], 0)
        self.assertEqual(C.open_list(self.conn, self.other, now=now), [])
        real = C._utc_now
        C._utc_now = lambda: utc("2026-12-08 10:10")                                # without a time given, the UTC clock is read
        try:
            self.assertEqual(C.open_list(self.conn, self.clinic)[0]["minutes_open"], 10)
        finally:
            C._utc_now = real
        self.assertEqual(real().tzinfo, None)


class Report(Svc):
    def test_passed_on_in_time(self):
        self.alert("2026-12-08 10:00", told_at="2026-12-08 10:20")                  # 20 minutes
        self.alert("2026-12-08 10:45", told_at="2026-12-08 11:45", pid=2)           # 60 minutes
        self.alert("2026-12-09 23:59")                                              # still open
        self.alert("2026-12-10 00:00", told_at="2026-12-10 00:01")                  # the next day
        rep = C.report(self.conn, self.clinic, "2026-12-08", "2026-12-09")
        self.assertEqual((rep["minutes"], rep["raised"], rep["passed_on"], rep["open"], rep["in_time"], rep["in_time_share"], rep["median_minutes"]),
                         (None, 3, 2, 1, None, None, 40))
        self.limit("30")
        rep = C.report(self.conn, self.clinic, "2026-12-08", "2026-12-09")
        self.assertEqual((rep["in_time"], rep["in_time_share"]), (1, 33.3))
        self.limit("60")
        self.assertEqual(C.report(self.conn, self.clinic, "2026-12-08", "2026-12-09")["in_time"], 2)                  # 60 on the dot counts
        self.assertEqual(C.report(self.conn, self.clinic, "2026-12-10", "2026-12-10")["median_minutes"], 1)
        empty = C.report(self.conn, self.clinic, "2026-12-01", "2026-12-07")
        self.assertEqual((empty["raised"], empty["in_time"], empty["in_time_share"], empty["median_minutes"]), (0, 0, None, None))
        self.assertEqual(C.report(self.conn, self.other, "2026-12-08", "2026-12-09")["raised"], 0)
        for a, b in (("8 Dec", "2026-12-09"), ("2026-12-8", "2026-12-09"), (None, "2026-12-09")):
            self.assertIn("2026-12-31", self.crefused(C.report, a, b))
        self.assertIn("comes after", self.crefused(C.report, "2026-12-09", "2026-12-08"))
        self.assertIn("one year", self.crefused(C.report, "2025-01-01", "2026-12-31"))


class Pages(Svc):
    def test_pages(self):
        self.alert("2026-12-08 10:00")
        mgr, asst, desk = self.login("mgr"), self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/labtests/critical").status_code, 200)
        page = self.page(asst, "/labtests/critical")
        self.assertIn("Potassium", page)
        self.assertIn("Not set", page)
        self.assertNotIn("past the clinic", self.page(asst, "/labtests"))
        self.assertIn('href="/labtests/critical"', self.page(asst, "/labtests"))
        self.post(asst, "/labtests/critical/minutes", {"minutes": "20"})
        self.assertIsNone(C.minutes(self.conn, 1))
        out = self.post(mgr, "/labtests/critical/minutes", {"minutes": "0"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("1 to 1440", out)
        self.post(mgr, "/labtests/critical/minutes", {"minutes": "20"})
        self.assertEqual(C.minutes(self.conn, 1), 20)
        self.assertIn("past the clinic", self.page(asst, "/labtests"))
        self.assertIn("Past the clinic", self.page(asst, "/labtests/critical"))
        self.assertIn("1 critical results, 0 passed on, 1 still open.", self.page(asst, "/labtests/critical?start=2026-12-08&end=2026-12-08"))
