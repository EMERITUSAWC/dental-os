"""v0.213: the month's hospital figures (0.211) as a spreadsheet, one figure a row, each the same number the page shows. Nothing typed by staff and
nothing about a person goes in it. All data here is made up."""
import csv
import io

from tests import test_v204, test_v208
from tests.test_v204 import Svc as WardBase, at
from tests.test_v208 import Svc as LabBase
from dental_os.services import hospitalmonth as HM, turnaround as TA


class Sheet(WardBase):
    scene = test_v204.Report.scene

    def table(self, text):
        return list(csv.reader(io.StringIO(text)))

    def test_one_figure_a_row(self):
        self.scene()
        f = HM.figures(self.conn, self.clinic, "2026-12", now=at(12, 10))
        t = self.table(HM.as_csv(f))
        self.assertEqual(t[0], ["month", "section", "figure", "value"])
        got = {(r[1], r[2]): r[3] for r in t[1:]}
        self.assertEqual(len(got), len(t) - 1)                                                       # no figure twice
        self.assertTrue(all(r[0] == "2026-12" for r in t[1:]))
        b = f["beds"]
        self.assertEqual(got[("beds", "stays_begun")], "4")
        self.assertEqual(got[("beds", "stays_ended")], "4")
        self.assertEqual(got[("beds", "deaths")], "1")
        self.assertEqual(got[("beds", "occupancy_percent")], str(b["total"]["share"]))
        self.assertEqual(got[("beds", "available_bed_days")], str(b["total"]["available"]))
        self.assertEqual(got[("beds", "occupied_bed_days")], str(b["total"]["occupied"]))
        self.assertEqual(got[("beds", "days_counted")], "11")
        self.assertEqual(got[("beds", "length_of_stay_mean_days")], "1.8")
        self.assertEqual(got[("beds", "length_of_stay_median_days")], "1.5")
        self.assertEqual(got[("emergency", "arrivals")], "0")
        self.assertEqual(got[("emergency", "seen_in_target_percent")], "")                              # nothing to divide by: blank
        self.assertEqual(got[("theatre", "on_time_percent")], "")
        self.assertEqual(got[("lab", "order_to_checked_median_minutes")], "")
        self.assertEqual(got[("imaging", "orders")], "0")
        self.assertEqual(got[("medicines_reconciliation", "inpatient_stays")], "4")
        self.assertEqual(got[("medicines_reconciliation", "hours_allowed")], "")
        self.assertEqual([k[0] for k in got][:1], ["beds"])
        self.assertEqual({k[0] for k in got}, {"beds", "emergency", "theatre", "medicines_reconciliation", "births", "lab", "imaging"})   # births since 0.216


class LabSheet(LabBase):
    scene = test_v208.Report.scene

    def test_turnaround_figures(self):
        self.scene()
        got = {(r[1], r[2]): r[3] for r in csv.reader(io.StringIO(HM.as_csv(HM.figures(self.conn, self.clinic, "2026-12"))))}
        whole = TA.report(self.conn, self.clinic, "2026-12-01", "2026-12-31")["lab"]["all"]["steps"][-1]
        self.assertEqual((got[("lab", "order_to_checked_median_minutes")], got[("lab", "order_to_checked_p90_minutes")]),
                         (str(whole["median"]), str(whole["p90"])))
        self.assertNotEqual(got[("lab", "order_to_checked_median_minutes")], "")
        self.assertEqual(got[("imaging", "orders")], "3")


class Pages(WardBase):
    def page(self, c, url):
        r = c.get(url)
        self.assertEqual(r.status_code, 200, url)
        return r

    def test_the_download(self):
        asst, desk = self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/hospital/month.csv?month=2026-12").status_code, 200)
        r = self.page(asst, "/hospital/month.csv?month=2026-12")
        self.assertEqual(r.mimetype, "text/csv")
        self.assertIn('filename="hospital-figures-2026-12.csv"', r.headers["Content-Disposition"])
        self.assertTrue(r.get_data(as_text=True).startswith("month,section,figure,value"))
        self.assertIn("2026-12,emergency,arrivals,0", r.get_data(as_text=True))
        bad = asst.get("/hospital/month.csv?month=2026-13")
        self.assertEqual(bad.status_code, 302)
        self.assertIn("Give the month as 2026-12.", self.page(asst, bad.headers["Location"]).get_data(as_text=True))
        self.assertIn('href="/hospital/month.csv?month=2026-12"', self.page(asst, "/hospital/month?month=2026-12").get_data(as_text=True))
