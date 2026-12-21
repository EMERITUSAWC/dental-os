"""v0.218: the clinic's own late-start limit in theatre. A manager sets how many minutes after the planned time a start counts as late (1 to
120); with none set it stays 15, as since 0.87. The theatre list, the theatre report and session use all follow it. All data here is made up."""
from tests import test_v87
from tests.test_v184 import Svc as Base
from tests.test_v87 import DAY, mins
from dental_os.services import theatre as T, theatresessions as TS


class Limit(Base):
    done = test_v87.Report.done

    def set(self, text, user="mgr"):
        T.set_late_minutes(self.conn, self.clinic, self.user(user), text)
        self.conn.commit()

    def refused(self, text, user="mgr"):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM theatre_settings")]
        with self.assertRaises(T.TheatreError) as cm:
            T.set_late_minutes(self.conn, self.clinic, self.user(user) if user else None, text)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM theatre_settings")], snap)
        return str(cm.exception)

    def test_setting_it(self):
        self.assertEqual(T.late_minutes(self.conn, self.clinic["id"]), 15)
        for bad in ("0", "121", "10.5", "-5", "ten", "１０", None, 10):
            self.assertIn("whole minutes from 1 to 120", self.refused(bad), bad)
        self.assertIn("Only a manager", self.refused("10", user="dent"))
        self.assertIn("Only a manager", self.refused("10", user=None))
        self.set(" 30 ")
        self.assertEqual(T.late_minutes(self.conn, self.clinic["id"]), 30)
        self.assertEqual(T.late_minutes(self.conn, self.other["id"]), 15)                                  # another clinic keeps 15
        self.set("1")
        self.set("120")
        self.assertEqual(T.late_minutes(self.conn, self.clinic["id"]), 120)
        self.set("")
        self.assertEqual(T.late_minutes(self.conn, self.clinic["id"]), 15)
        acts = [r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.late_limit' ORDER BY id")]
        self.assertEqual(acts, ["30", "1", "120", "default"])

    def test_the_list_follows_it(self):
        self.book(start=60)
        get = lambda n: [c for t in T.day(self.conn, self.clinic, DAY, now=mins(n))["theatres"] for c in t["cases"]][0]["late"]
        self.assertEqual((get(75), get(76)), (False, True))
        self.set("5")
        self.assertEqual((get(65), get(66)), (False, True))
        self.assertEqual(T.day(self.conn, self.clinic, DAY, now=mins(0))["late_minutes"], 5)

    def test_the_report_follows_it(self):
        self.done(1, self.t1, 60, 30, 20, late=10)
        self.done(2, self.t2, 60, 30, 20, late=20, surgeon=self.second)
        r = T.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["late_starts"], r["late_minutes"]), (1, 15))
        self.set("10")
        r = T.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["late_starts"], r["late_minutes"]), (1, 10))                                 # 10 is not more than 10
        self.set("9")
        self.assertEqual(T.report(self.conn, self.clinic, DAY, DAY)["late_starts"], 2)
        self.set("30")
        self.assertEqual(T.report(self.conn, self.clinic, DAY, DAY)["late_starts"], 0)

    def test_sessions_follow_it(self):
        sid = self.session("10:00", "12:00")
        self.done_case(1, 60, 10)                                                                         # in at 10:10, 10 minutes after the start
        u = lambda: TS.use(self.conn, 1, TS.get(self.conn, 1, sid))
        self.assertFalse(u()["late_start"])
        self.set("9")
        self.assertTrue(u()["late_start"])
        self.assertEqual(u()["early_finish_minutes"] > 9, u()["early_finish"])


class Pages(Base):
    def test_the_setup_and_the_words(self):
        mgr, dent = self.login("mgr"), self.login("dent")
        page = mgr.get("/theatre/setup").get_data(as_text=True)
        self.assertIn('name="minutes" inputmode="numeric" value="15"', page)
        r = self.post(mgr, "/theatre/setup/late", {"minutes": "20"}, follow_redirects=True)
        self.assertIn("The late-start limit is saved.", r.get_data(as_text=True))
        self.assertEqual(T.late_minutes(self.conn, self.clinic["id"]), 20)
        r = self.post(mgr, "/theatre/setup/late", {"minutes": "500"}, follow_redirects=True)
        self.assertIn("Give the late-start limit as whole minutes from 1 to 120", r.get_data(as_text=True))
        self.assertIn("more than 20 minutes ago", mgr.get(f"/theatre?date={DAY}").get_data(as_text=True))
        self.assertIn("more than 20 minutes after its planned time", mgr.get(f"/theatre/report?start={DAY}&end={DAY}").get_data(as_text=True))
        self.assertIn("more than 20 minutes after the session began", mgr.get(f"/theatre/sessions?date={DAY}").get_data(as_text=True))
        self.assertNotEqual(self.post(dent, "/theatre/setup/late", {"minutes": "25"}).status_code, 302)
        self.assertEqual(T.late_minutes(self.conn, self.clinic["id"]), 20)
