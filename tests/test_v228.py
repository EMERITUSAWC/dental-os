"""v0.228: ward rotas. A manager copies one week of a ward's shifts to the next one to four weeks (clashes and anything over 62 days ahead
left out and counted), and swaps the people on two shifts of the same role when neither then clashes. All data here is made up."""
import datetime

from tests.test_v192 import Svc as Base, NOW, t
from dental_os.services import wardstaff as S

DAY0 = NOW.date().isoformat()                       # 2026-12-08


class Rota(Base):
    def rows(self):
        return [(r["user_id"], r["role"], r["starts_at"], r["ends_at"]) for r in self.conn.execute(
            "SELECT * FROM ward_shifts WHERE cancel_reason = '' ORDER BY starts_at, id")]

    def copy(self, weeks=1, start=DAY0, wid=None):
        out = S.copy_week(self.conn, self.clinic, self.user(), wid or self.wid, start, weeks, now=NOW)
        self.conn.commit()
        return out

    def test_copying_a_week(self):
        n1, n2 = self.user("nurse1")["id"], self.user("nurse2")["id"]
        self.shift("nurse1", start=-60, end=660)                                                         # day 0
        self.shift("nurse2", role="nurse", start=60 * 24 * 3, end=60 * 24 * 3 + 720)                     # day 3
        self.shift("nurse3", start=60 * 24 * 7, end=60 * 24 * 7 + 600)                                    # day 7: next week, not copied
        out = self.copy(2)
        self.assertEqual(out, {"added": 4, "clash": 0, "too_far": 0})
        got = self.rows()
        self.assertIn((n1, "nurse", t(-60, days=7), t(660, days=7)), got)
        self.assertIn((n1, "nurse", t(-60, days=14), t(660, days=14)), got)
        self.assertIn((n2, "nurse", t(60 * 24 * 3, days=7), t(60 * 24 * 3 + 720, days=7)), got)
        self.assertEqual(len(got), 7)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'wardstaff.copy_week'").fetchone()[0],
                         "4 added, 0 clash, 0 too far")

    def test_clashes_and_too_far_are_left_out(self):
        self.shift("nurse1", start=-60, end=660)
        self.shift("nurse1", start=60 * 24 * 7, end=60 * 24 * 7 + 60)                                    # already on next week at that time
        self.assertEqual(self.copy(1), {"added": 0, "clash": 1, "too_far": 0})
        self.shift("nurse2", start=60 * 24 * 55, end=60 * 24 * 55 + 600)                                  # day 55: +7 is day 62, +14 is past
        late_week = (NOW + datetime.timedelta(days=55)).date().isoformat()
        out = self.copy(2, start=late_week)
        self.assertEqual((out["added"], out["too_far"]), (1, 1))

    def test_refusals(self):
        self.shift("nurse1")
        self.assertIn("Only a manager", self.srefused(S.copy_week, self.user("dent"), self.wid, DAY0, 1))
        for bad in (None, 99999, True):
            self.assertIn("ward was not found", self.srefused(S.copy_week, self.user(), bad, DAY0, 1))
        for bad in ("", "2026-12-8", "tomorrow", None):
            self.assertIn("first day of the week", self.srefused(S.copy_week, self.user(), self.wid, bad, 1))
        for bad in (0, 5, None, True, "2"):
            self.assertIn("1, 2, 3 or 4", self.srefused(S.copy_week, self.user(), self.wid, DAY0, bad))
        self.assertIn("no shifts", self.srefused(S.copy_week, self.user(), self.wid, "2026-12-20", 1))
        other = self.ward("Ward B")
        self.conn.commit()
        self.assertIn("no shifts", self.srefused(S.copy_week, self.user(), other, DAY0, 1))

    def test_swapping(self):
        a = self.shift("nurse1", start=60, end=600)
        b = self.shift("nurse2", start=60 * 24, end=60 * 24 + 600)
        n1, n2 = self.user("nurse1")["id"], self.user("nurse2")["id"]
        S.swap(self.conn, self.clinic, self.user(), a, b, now=NOW)
        self.conn.commit()
        self.assertEqual((S.get(self.conn, 1, a)["user_id"], S.get(self.conn, 1, b)["user_id"]), (n2, n1))
        sw = S.swaps(self.conn, 1)
        self.assertEqual([(x["name_a"], x["name_b"], x["starts_a"]) for x in sw], [("Nurse 1", "Nurse 2", t(60))])
        self.assertEqual(S.swaps(self.conn, 2), [])
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'wardstaff.swap'").fetchone()[0], "nurse")

    def test_swap_refusals(self):
        a = self.shift("nurse1", start=60, end=600)
        b = self.shift("nurse2", start=60 * 24, end=60 * 24 + 600)
        c = self.shift("nurse3", role="nursing_assistant", start=60 * 48, end=60 * 48 + 600)
        d = self.shift("nurse1", start=60 * 24 + 120, end=60 * 24 + 300)                                  # nurse 1 is busy during b
        done = self.shift("nurse3", start=-600, end=-60)
        self.assertIn("Only a manager", self.srefused(S.swap, self.user("dent"), a, b))
        for x, y in ((a, a), (a, 99999), (None, b), (True, b)):
            self.assertIn("two different shifts", self.srefused(S.swap, self.user(), x, y))
        self.assertIn("same person", self.srefused(S.swap, self.user(), a, d))
        self.assertIn("same role", self.srefused(S.swap, self.user(), a, c))
        self.assertIn("two shifts at once", self.srefused(S.swap, self.user(), a, b))
        self.assertIn("has ended", self.srefused(S.swap, self.user(), done, b))
        S.cancel_shift(self.conn, self.clinic, self.user(), d, "sick", now=NOW)
        self.conn.commit()
        self.assertIn("cancelled shift", self.srefused(S.swap, self.user(), d, b))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM ward_shift_swaps").fetchone()[0], 0)


class Edges(Rota):
    def test_copying_edges(self):
        n1, n2, n3 = (self.user(x)["id"] for x in ("nurse1", "nurse2", "nurse3"))
        self.shift("nurse1", start=-60, end=660)
        mw = S.add_shift(self.conn, self.clinic, self.user(), self.wid, n2, "midwife", t(60 * 24), t(60 * 24 + 600), now=NOW)
        gone = self.shift("nurse3", start=60 * 48, end=60 * 48 + 600)
        S.cancel_shift(self.conn, self.clinic, self.user(), gone, "sick", now=NOW)
        self.shift("nurse3", start=60 * 24 * 7 - 600, end=60 * 24 * 7 - 60)                             # day 7 at 00:00 is the next week
        self.shift("nurse1", start=60 * 24 * 7 - 600, end=60 * 24 * 7 - 60)                             # ends as the copy starts: no clash
        self.shift("nurse1", start=60 * 24 * 7 + 660, end=60 * 24 * 7 + 1000)                            # starts as the copy ends: no clash
        cancelled_then = self.shift("nurse2", start=60 * 24 * 8, end=60 * 24 * 8 + 600)
        S.cancel_shift(self.conn, self.clinic, self.user(), cancelled_then, "leave", now=NOW)            # a cancelled shift is no clash
        self.conn.commit()
        out = self.copy(1)
        self.assertEqual(out, {"added": 2, "clash": 0, "too_far": 0})                                    # day 7 at 00:00 is left out
        got = self.rows()
        self.assertIn((n2, "midwife", t(60 * 24, days=7), t(60 * 24 + 600, days=7)), got)
        self.assertNotIn(n3, [r[0] for r in got if r[2] >= t(60 * 24 * 9)])                             # the cancelled one is not copied
        del mw

    def test_swap_edges(self):
        other = self.ward("Ward B")
        self.conn.commit()
        a = self.shift("nurse1", start=60, end=600)
        b = self.shift("nurse2", start=60, end=600, wid=other)                                          # the same hours on another ward
        S.swap(self.conn, self.clinic, self.user(), a, b, now=NOW)
        self.conn.commit()
        self.assertEqual(S.get(self.conn, 1, a)["user_id"], self.user("nurse2")["id"])
        c = self.shift("nurse3", start=60 * 24, end=60 * 24 + 600)
        self.shift("nurse3", start=120, end=300, wid=other)                                             # nurse 3 is busy during a
        self.assertIn("two shifts at once", self.srefused(S.swap, self.user(), a, c))
        d = self.shift("nurse1", start=60 * 72, end=60 * 72 + 600)
        S.cancel_shift(self.conn, self.clinic, self.user(), d, "sick", now=NOW)
        self.conn.commit()
        self.assertIn("cancelled shift", self.srefused(S.swap, self.user(), c, d))


class Pages(Base):
    def test_the_page(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        fmt = lambda d: d.strftime("%Y-%m-%d %H:%M")
        mk = lambda who, h: S.add_shift(self.conn, self.clinic, self.user(), self.wid, self.user(who)["id"], "nurse",
                                        fmt(now + datetime.timedelta(hours=h)), fmt(now + datetime.timedelta(hours=h + 8)), now=now)
        a, b = mk("nurse1", 1), mk("nurse2", 24)
        self.conn.commit()
        mgr, asst = self.login("mgr"), self.login("asst")
        page = self.page(mgr, "/wards/staffing")
        self.assertIn("Copy the week starting", page)
        self.assertIn("Swap the people on", page)
        self.assertNotIn("Copy the week starting", self.page(asst, "/wards/staffing"))
        out = self.post(mgr, "/wards/staffing/copy-week", {"ward_id": str(self.wid), "week_start": now.date().isoformat(), "weeks": "1"},
                        follow_redirects=True).get_data(as_text=True)
        self.assertIn("2 shifts copied. Left out: 0 that would clash, 0 too far ahead.", out)
        out = self.post(mgr, "/wards/staffing/copy-week", {"ward_id": str(self.wid), "week_start": "soon", "weeks": "1"},
                        follow_redirects=True).get_data(as_text=True)
        self.assertIn("first day of the week", out)
        out = self.post(mgr, "/wards/staffing/swap", {"shift_a": str(a), "shift_b": str(b)}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("The shifts are swapped.", out)
        self.assertEqual(S.get(self.conn, 1, a)["user_id"], self.user("nurse2")["id"])
        self.assertIn("Nurse 1 and Nurse 2 swapped shifts starting", self.page(mgr, "/wards/staffing"))
        self.post(asst, "/wards/staffing/swap", {"shift_a": str(a), "shift_b": str(b)})
        self.assertEqual(S.get(self.conn, 1, a)["user_id"], self.user("nurse2")["id"])
