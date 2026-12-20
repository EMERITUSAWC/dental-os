"""v0.209: more on the hospital at a glance (last night's bed occupancy, and the open lab tests and imaging exams past the clinic's
turnaround target), and a button to it on the home page for clinical staff when the clinic has wards. All data here is made up."""
import datetime

from tests import test_v207
from tests.test_v203 import Svc as WardBase, at
from tests.test_v207 import Svc as LabBase
from dental_os.services import hospitalnow as HN, turnaround as TA, visits as V, wards as W


class LastNight(WardBase):
    def test_last_nights_occupancy(self):
        self.assertEqual(HN.summary(self.conn, self.clinic, now=at(9, 10))["last_night"], 0.0)          # nobody in a bed at midnight
        v = self.stay(1, at(8, 20), self.a1)
        self.assertEqual(HN.summary(self.conn, self.clinic, now=at(9, 10))["last_night"], 25.0)         # 1 of 4 at midnight (B1 set up on the 9th, the day unit left out)
        self.assertEqual(HN.summary(self.conn, self.clinic, now=at(8, 21))["last_night"], 0.0)          # the night before: nobody yet
        self.leave(v, at(9, 11))
        self.assertEqual(HN.summary(self.conn, self.clinic, now=at(10, 10))["last_night"], 0.0)


class Late(LabBase):
    scene = test_v207.Report.scene

    def test_open_orders_past_target(self):
        self.scene()
        s = HN.summary(self.conn, self.clinic)
        self.assertEqual(s["turnaround"], {"lab": 0, "imaging": 0, "targets": 0})
        TA.set_target(self.conn, self.clinic, self.user("mgr"), "lab", "routine", "60")
        TA.set_target(self.conn, self.clinic, self.user("mgr"), "imaging", "urgent", "30")
        self.conn.commit()
        s = HN.summary(self.conn, self.clinic)                                                            # long ago: every open one is late
        self.assertEqual(s["turnaround"], {"lab": 1, "imaging": 1, "targets": 2})
        TA.set_target(self.conn, self.clinic, self.user("mgr"), "lab", "urgent", "60")
        self.conn.commit()
        self.assertEqual(HN.summary(self.conn, self.clinic)["turnaround"], {"lab": 2, "imaging": 1, "targets": 3})
        self.assertEqual(HN.summary(self.conn, self.other)["turnaround"], {"lab": 0, "imaging": 0, "targets": 0})


class Pages(WardBase):
    def test_the_page_and_the_home_button(self):
        asst, desk, mgr = self.login("asst"), self.login("desk"), self.login("mgr")
        page = self.page(asst, "/hospital/now")
        self.assertIn("No turnaround targets are set.", page)
        self.assertIn("Last night 0.0% of beds were occupied.", page)
        self.assertIn('href="/labtests/turnaround"', page)
        TA.set_target(self.conn, self.clinic, self.user("mgr"), "lab", "urgent", "60")
        self.conn.commit()
        self.assertIn("0 lab tests and 0 imaging exams past their target.", self.page(asst, "/hospital/now"))
        for who in (asst, mgr):
            self.assertIn('href="/hospital/now"', self.page(who, "/"))
        self.assertNotIn('href="/hospital/now"', self.page(desk, "/"))
        self.conn.execute("DELETE FROM beds")
        self.conn.execute("DELETE FROM wards")
        self.conn.commit()
        self.assertNotIn('href="/hospital/now"', self.page(asst, "/"))                                  # no wards: no button
        self.assertNotIn("Last night", self.page(asst, "/hospital/now"))                                 # no beds: nothing to say
