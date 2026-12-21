"""v0.211: the month's hospital figures. One printable page, /hospital/month, that puts a month's figures from the reports already kept side by
side: bed occupancy and stays (0.204), the emergency department (0.86), theatre (0.87), medicines reconciliation (0.203) and lab and imaging
turnaround (0.208). It stores nothing and adds no rule: each figure must be the one its own report gives for the same days. All data here
is made up."""
from unittest import mock

from tests import test_v204
from tests.test_v204 import Svc as WardBase, at
from dental_os.services import bedstats as BS, emergency as ED, hospitalmonth as HM, medrec as MR, theatre as TH, turnaround as TA


class Figures(WardBase):
    scene = test_v204.Report.scene

    def test_each_figure_is_its_own_reports(self):
        self.scene()
        f = HM.figures(self.conn, self.clinic, "2026-12", now=at(12, 10))
        self.assertEqual((f["month"], f["start"], f["end"], f["previous"], f["next"]), ("2026-12", "2026-12-01", "2026-12-31", "2026-11", "2027-01"))
        self.assertEqual(f["beds"], BS.report(self.conn, self.clinic, "2026-12-01", "2026-12-31", now=at(12, 10)))
        self.assertEqual((f["beds"]["admissions"], f["beds"]["discharges"], f["beds"]["deaths"]), (4, 4, 1))
        self.assertEqual(f["ed"], ED.report(self.conn, self.clinic, "2026-12-01", "2026-12-31"))
        self.assertEqual(f["theatre"], TH.report(self.conn, self.clinic, "2026-12-01", "2026-12-31"))
        self.assertEqual(f["medrec"], MR.report(self.conn, self.clinic, "2026-12-01", "2026-12-31"))
        self.assertEqual(f["turnaround"], TA.report(self.conn, self.clinic, "2026-12-01", "2026-12-31"))
        self.assertEqual(HM.figures(self.conn, self.other, "2026-12", now=at(12, 10))["beds"]["admissions"], 0)   # another clinic: apart
        self.assertEqual(HM.figures(self.conn, self.clinic, "2026-11", now=at(12, 10))["beds"]["admissions"], 0)  # the month before: nothing

    def test_month_edges_and_bad_months(self):
        f = HM.figures(self.conn, self.clinic, "2027-01", now=at(12, 10))
        self.assertEqual((f["start"], f["end"], f["previous"], f["next"]), ("2027-01-01", "2027-01-31", "2026-12", "2027-02"))
        self.assertEqual(HM.figures(self.conn, self.clinic, "2028-02", now=at(12, 10))["end"], "2028-02-29")     # a leap year
        self.assertEqual(HM.figures(self.conn, self.clinic, "2026-02", now=at(12, 10))["end"], "2026-02-28")
        for bad in ("2026-13", "2026-00", "1999-12", "2026-1", "2026/12", "26-12-01", "", "２０２６-12", None, "2026-12-01", "2026-012"):
            with self.assertRaises(HM.MonthError, msg=bad):
                HM.figures(self.conn, self.clinic, bad)

    def test_now_defaults_to_the_clinics_clock(self):
        self.scene()
        with mock.patch.object(HM, "now_local", return_value=at(12, 10)) as clock:
            f = HM.figures(self.conn, self.clinic, "2026-12")
        clock.assert_called_once_with(self.clinic["timezone"])
        self.assertEqual(f["beds"]["counted_to"], "2026-12-11")


class Pages(WardBase):
    def page(self, c, url):
        r = c.get(url)
        self.assertEqual(r.status_code, 200, url)
        return r.get_data(as_text=True)

    def test_the_page(self):
        from dental_os.services.timeutil import now_local
        this = now_local(self.clinic["timezone"]).strftime("%Y-%m")
        asst, desk = self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/hospital/month").status_code, 200)
        page = self.page(asst, "/hospital/month")
        self.assertIn(f"Hospital figures for {this}", page)
        for heading in ("Beds and stays", "Emergency department", "Theatre", "Medicines reconciliation", "Turnaround times"):
            self.assertIn(heading, page)
        page = self.page(asst, "/hospital/month?month=2026-12")
        self.assertIn("From 2026-12-01 to 2026-12-31.", page)
        self.assertIn('href="/hospital/month?month=2026-11"', page)
        self.assertIn('href="/hospital/month?month=2027-01"', page)
        self.assertIn("0 arrivals.", page)
        self.assertIn("0 cases booked, 0 done, 0 cancelled.", page)
        self.assertIn("0 orders, 0 checked.", page)
        r = asst.get("/hospital/month?month=2026-13")
        self.assertEqual(r.status_code, 302)
        self.assertIn("Give the month as 2026-12.", self.page(asst, r.headers["Location"]))
        self.assertIn('href="/hospital/month"', self.page(asst, "/hospital/now"))
