"""v0.185: planning when an inpatient goes home. A clinician sets the expected day of discharge for an inpatient stay and changes it with a
reason from a list; every change is kept. A dentist or a manager marks the person ready to leave. A board lists who is expected to go today,
tomorrow or has passed the day, and who is ready but still here; the bed board shows the day for each person; the report gives how many left
by the first expected day and the days lost after the person was ready. All data here is made up."""
import datetime

from tests.test_v81 import Service as Base, NOW, TODAY
from dental_os.services import dischargeplan as D, merge, privacy, visits as V, wards as W


def day(n):
    return (NOW.date() + datetime.timedelta(days=n)).isoformat()


def later(days=0, minutes=0):
    return NOW + datetime.timedelta(days=days, minutes=minutes)


class Svc(Base):
    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def drefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("discharge_plans", "discharge_plan_changes")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        if fn is not D.report:
            kw.setdefault("now", later(minutes=60))
        with self.assertRaises(D.PlanError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)

    def plan(self, vid, n=3, reason=None, who="asst", now=None):
        D.set_day(self.conn, self.clinic, self.user(who), vid, day(n), reason, now=now or later(minutes=60))
        self.conn.commit()

    def leave(self, vid, days, minutes=0):
        V.finish(self.conn, self.clinic, 1, vid, "home", now=later(days, minutes))
        self.conn.commit()


class Days(Svc):
    def test_setting_and_changing(self):
        vid = self.stay()
        self.conn.commit()
        a = self.user("asst")
        self.assertIn("clinical staff", self.drefused(D.set_day, self.user("desk"), vid, day(3)))
        self.assertIn("not found", self.drefused(D.set_day, a, 9999, day(3)))
        self.assertIn("not found", self.drefused(D.set_day, a, True, day(3)))
        theirs = V.arrive(self.conn, self.other, 1, 3, "inpatient", now=NOW)
        self.conn.commit()
        self.assertIn("not found", self.drefused(D.set_day, a, theirs, day(3)))
        for bad in ("soon", "2026-13-01", "", None, "2026-12-8"):
            self.assertIn("2026-12-31", self.drefused(D.set_day, a, vid, bad))
        self.assertIn("has passed", self.drefused(D.set_day, a, vid, day(-1)))
        self.assertIn("a year", self.drefused(D.set_day, a, vid, day(367)))
        self.plan(vid, 3)
        p = D.plan_for(self.conn, 1, vid)
        self.assertEqual((p["first_day"], p["day"], p["ready_at"], [c["reason"] for c in p["changes"]]), (day(3), day(3), None, [""]))
        self.assertIn("already the expected day", self.drefused(D.set_day, a, vid, day(3), "tests"))
        self.assertIn("why the day changed", self.drefused(D.set_day, a, vid, day(5)))
        self.assertIn("why the day changed", self.drefused(D.set_day, a, vid, day(5), "bored"))
        self.plan(vid, 5, "tests")
        self.plan(vid, 4, "other", who="dent")
        p = D.plan_for(self.conn, 1, vid)
        self.assertEqual((p["first_day"], p["day"]), (day(3), day(4)))
        self.assertEqual([(c["old_day"], c["new_day"], c["reason"]) for c in p["changes"]], [(None, day(3), ""), (day(3), day(5), "tests"), (day(5), day(4), "other")])
        self.assertIsNone(D.plan_for(self.conn, 2, vid))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'discharge.expected_day' ORDER BY id")], ["", "tests", "other"])

    def test_only_inpatients_here(self):
        a = self.user("asst")
        day_case = self.stay(pid=2, kind="day_case")
        self.conn.commit()
        self.assertIn("inpatient stay that is going on", self.drefused(D.set_day, a, day_case, day(0)))
        vid = self.stay()
        self.conn.commit()
        self.leave(vid, 1)
        self.assertIn("inpatient stay that is going on", self.drefused(D.set_day, a, vid, day(3), now=later(1, 60)))


class Ready(Svc):
    def test_ready(self):
        vid = self.stay()
        self.conn.commit()
        self.assertIn("dentist or a manager", self.drefused(D.mark_ready, self.user("asst"), vid))
        self.assertIn("future", self.drefused(D.mark_ready, self.user("dent"), vid, "2026-12-08 12:00", now=later(minutes=60)))
        self.assertIn("before the person arrived", self.drefused(D.mark_ready, self.user("dent"), vid, "2026-12-08 09:00"))
        self.assertNotEqual(self.drefused(D.mark_ready, self.user("dent"), vid, "soon"), "")
        D.mark_ready(self.conn, self.clinic, self.user("dent"), vid, None, now=later(1))
        self.conn.commit()
        p = D.plan_for(self.conn, 1, vid)
        self.assertEqual((p["ready_at"], p["ready_by"], p["day"]), (later(1).strftime("%Y-%m-%d %H:%M"), self.user("dent")["id"], None))
        self.assertIn("already marked ready", self.drefused(D.mark_ready, self.user("mgr"), vid, now=later(2)))
        self.assertEqual(D.days_for_visits(self.conn, 1, [vid]), {})
        D.set_day(self.conn, self.clinic, self.user("asst"), vid, day(2), "tests", now=later(1, 5))   # the first day, after the ready mark
        self.conn.commit()
        self.assertEqual([c["reason"] for c in D.plan_for(self.conn, 1, vid)["changes"]], [""])
        other = self.stay(pid=2)
        self.conn.commit()
        D.mark_ready(self.conn, self.clinic, self.user("dent"), other, "2026-12-08T11:15", now=later(1))
        self.plan(other, 3, now=later(1, 5))
        self.assertEqual(D.plan_for(self.conn, 1, other)["ready_at"], "2026-12-08 11:15")
        third = Board.add_person(self)
        tv = self.stay(pid=third)
        self.conn.commit()
        self.plan(tv, 3)
        D.mark_ready(self.conn, self.clinic, self.user("dent"), tv, "2026-12-08 12:30", now=later(1))
        self.conn.commit()
        self.assertEqual(D.plan_for(self.conn, 1, tv)["ready_at"], "2026-12-08 12:30")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT action FROM audit_log WHERE action LIKE 'discharge.%' ORDER BY id")][:2],
                         ["discharge.ready", "discharge.expected_day"])


class Board(Svc):
    def test_board_and_bed_board(self):
        wid = self.ward()
        b1, b2 = self.bed(wid, "B1"), self.bed(wid, "B2")
        v1, v2 = self.stay(pid=1), self.stay(pid=2)
        self.assign(v1, b1)
        self.conn.commit()
        self.plan(v2, 0)
        self.plan(v1, 1)
        self.assertEqual([r["visit_id"] for r in D.board(self.conn, self.clinic, now=later(minutes=90))], [v2, v1])
        self.plan(v1, 0, "other")
        self.plan(v2, 1, "other")
        rows = D.board(self.conn, self.clinic, now=later(minutes=90))
        self.assertEqual([(r["visit_id"], r["day"], r["when"], r["bed"]) for r in rows], [(v1, day(0), "today", "Ward A, B1"), (v2, day(1), "tomorrow", None)])
        rows = D.board(self.conn, self.clinic, now=later(1, 90))
        self.assertEqual([(r["visit_id"], r["when"]) for r in rows], [(v1, "passed"), (v2, "today")])
        D.mark_ready(self.conn, self.clinic, self.user("dent"), v2, None, now=later(1, 60))
        self.conn.commit()
        rows = D.board(self.conn, self.clinic, now=later(3, 90))
        self.assertEqual([(r["visit_id"], r["when"], r["ready_days"]) for r in rows], [(v1, "passed", None), (v2, "passed", 2)])
        self.assertEqual(D.board(self.conn, self.other, now=later(3)), [])
        self.assertEqual([r["when"] for r in D.board(self.conn, self.clinic, now=later(-4, 90))], ["later", "later"])
        self.assertEqual(D.days_for_visits(self.conn, 1, [v1, v2, 9999]), {v1: day(0), v2: day(1)})
        self.assertEqual(D.days_for_visits(self.conn, 2, [v1, v2]), {})
        v3 = self.stay(pid=self.add_person())
        self.conn.commit()
        rows = D.board(self.conn, self.clinic, now=later(3, 90))
        self.assertEqual([(r["visit_id"], r["when"]) for r in rows][-1], (v3, "none"))
        self.leave(v1, 3, 100)
        self.assertNotIn(v1, [r["visit_id"] for r in D.board(self.conn, self.clinic, now=later(3, 120))])

    def add_person(self):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Ama', 'Testcase', '+233200000098')").lastrowid
        self.conn.commit()
        return pid


class Report(Svc):
    def test_report(self):
        v1, v2, v3 = self.stay(pid=1), self.stay(pid=2), self.stay(pid=Board.add_person(self))
        self.conn.commit()
        self.plan(v1, 2)
        self.plan(v2, 2)
        self.plan(v2, 4, "family", now=later(1))
        D.mark_ready(self.conn, self.clinic, self.user("dent"), v2, None, now=later(1, 30))
        self.conn.commit()
        self.leave(v1, 2, 60)                    # on the first day
        self.leave(v2, 4, 60)                    # two days late, ready three days before leaving
        self.leave(v3, 1)                        # no plan
        r = D.report(self.conn, self.clinic, day(0), day(5))
        self.assertEqual((r["left"], r["with_day"], r["by_first_day"], r["by_first_day_pct"], r["changes"], r["ready"], r["days_after_ready"]),
                         (3, 2, 1, 50, {"clinical": 0, "tests": 0, "review": 0, "care": 0, "family": 1, "transport": 0, "other": 0}, 1, 3))
        self.assertEqual(D.report(self.conn, self.clinic, day(5), day(6))["left"], 0)
        self.assertEqual(D.report(self.conn, self.other, day(0), day(5))["left"], 0)
        self.assertIsNone(D.report(self.conn, self.other, day(0), day(5))["by_first_day_pct"])
        self.assertIn("comes after", self.drefused(D.report, day(5), day(0)))
        self.assertIn("one year", self.drefused(D.report, "2025-01-01", day(0)))
        self.assertIn("2026-12-31", self.drefused(D.report, "x", day(0)))


class Database(Svc):
    def test_database_and_privacy(self):
        vid = self.stay()
        self.conn.commit()
        self.plan(vid, 3)
        self.plan(vid, 4, "tests")
        bad = ["INSERT INTO discharge_plans(clinic_id, patient_id, visit_id, first_day, day) SELECT clinic_id, patient_id, visit_id, first_day, day FROM discharge_plans",
               "UPDATE discharge_plan_changes SET reason = 'bored' WHERE old_day IS NOT NULL", "UPDATE discharge_plans SET day = ''"]
        for sql in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertIn("discharge_plans", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["discharge_plan_changes"], ("plan_id", "discharge_plans"))
        merge.merge(self.conn, self.clinic, 1, 2, 1, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT patient_id FROM discharge_plans").fetchone()[0], 2)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        wid = self.ward()
        b1 = self.bed(wid, "B1")
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now - datetime.timedelta(hours=2))
        W.assign(self.conn, self.clinic, 1, vid, b1, now=now - datetime.timedelta(hours=1))
        self.conn.commit()
        tomorrow = (now.date() + datetime.timedelta(days=1)).isoformat()
        asst, dent, desk = self.login("asst"), self.login("dent"), self.login("desk")
        self.assertNotEqual(desk.get("/discharges").status_code, 200)
        self.assertIn(f"/discharges/visit/{vid}", self.page(asst, "/wards"))
        page = self.page(asst, f"/discharges/visit/{vid}")
        self.assertIn("Expected day of discharge", page)
        self.assertNotIn("Mark ready to leave", page)
        self.assertIn("Mark ready to leave", self.page(dent, f"/discharges/visit/{vid}"))
        out = self.post(asst, f"/discharges/visit/{vid}", {"day": "soon", "reason": ""}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("2026-12-31", out)
        self.post(asst, f"/discharges/visit/{vid}", {"day": tomorrow, "reason": ""})
        self.assertEqual(D.plan_for(self.conn, 1, vid)["day"], tomorrow)
        self.assertIn("Waiting for a test or result", self.page(asst, f"/discharges/visit/{vid}"))
        later_day = (now.date() + datetime.timedelta(days=2)).isoformat()
        self.post(asst, f"/discharges/visit/{vid}", {"day": later_day, "reason": "transport"})
        self.assertEqual(D.plan_for(self.conn, 1, vid)["changes"][-1]["reason"], "transport")
        self.post(asst, f"/discharges/visit/{vid}", {"day": tomorrow, "reason": "clinical"})
        self.post(dent, f"/discharges/visit/{vid}/ready", {"at": ""})
        self.assertIsNotNone(D.plan_for(self.conn, 1, vid)["ready_at"])
        board = self.page(asst, "/discharges")
        self.assertIn("Tomorrow", board)
        self.assertGreaterEqual(board.count("Ready to leave"), 2)
        self.assertIn(tomorrow, self.page(asst, "/wards"))
        self.assertEqual(asst.get("/discharges/visit/9999").status_code, 404)
