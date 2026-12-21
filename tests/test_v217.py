"""v0.217: twelve months of the hospital figures side by side, oldest first, each taken from that month's own figures (0.211), with links to each
month and a spreadsheet of every figure of the twelve months. All data here is made up."""
import csv
import io

from tests import test_v204
from tests.test_v204 import Svc as WardBase, at
from dental_os.services import hospitalmonth as HM


class Year(WardBase):
    scene = test_v204.Report.scene

    def test_twelve_months(self):
        self.scene()
        y = HM.year(self.conn, self.clinic, "2027-02", now=at(12, 10))
        self.assertEqual([r["month"] for r in y["months"]], ["2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10",
                                                             "2026-11", "2026-12", "2027-01", "2027-02"])
        self.assertEqual((y["previous"], y["next"], y["last"]), ("2026-02", "2027-03", "2027-02"))
        dec = y["months"][9]
        self.assertEqual(dec["figures"], HM.figures(self.conn, self.clinic, "2026-12", now=at(12, 10)))
        main = dict(zip(y["names"], dec["main"]))
        self.assertEqual(main[("beds", "stays_begun")], 4)
        self.assertEqual(main[("beds", "deaths")], 1)
        self.assertEqual(main[("beds", "length_of_stay_median_days")], 1.5)
        self.assertEqual(main[("emergency", "finished_within_4h_percent")], "")                          # nothing to count: blank
        self.assertEqual(main[("births", "deliveries")], 0)
        self.assertEqual(dict(zip(y["names"], y["months"][8]["main"]))[("beds", "stays_begun")], 0)       # November: nothing
        self.assertEqual(len(y["names"]), len(HM.YEAR_WORDS))
        self.assertEqual(set(y["names"]), set(HM.YEAR_WORDS))
        self.assertEqual(len(y["months"][0]["main"]), 12)
        self.assertEqual(HM.year(self.conn, self.other, "2026-12", now=at(12, 10))["months"][-1]["figures"]["beds"]["admissions"], 0)

    def test_a_year_near_2000_and_bad_months(self):
        y = HM.year(self.conn, self.clinic, "2000-03", now=at(12, 10))
        self.assertEqual([r["month"] for r in y["months"]], ["2000-01", "2000-02", "2000-03"])        # nothing before 2000
        self.assertIsNone(y["previous"])
        self.assertEqual(HM.year(self.conn, self.clinic, "2001-01", now=at(12, 10))["previous"], "2000-01")
        self.assertEqual(HM.year(self.conn, self.clinic, "2026-12", now=at(12, 10))["next"], "2027-01")
        for bad in ("2026-13", "1999-12", "2026", None):
            with self.assertRaises(HM.MonthError, msg=bad):
                HM.year(self.conn, self.clinic, bad, now=at(12, 10))

    def test_the_spreadsheet(self):
        self.scene()
        y = HM.year(self.conn, self.clinic, "2026-12", now=at(12, 10))
        t = list(csv.reader(io.StringIO(HM.year_csv(y))))
        self.assertEqual(t[0], ["month", "section", "figure", "value"])
        months = [r[0] for r in t[1:]]
        self.assertEqual(sorted(set(months)), [f"2026-{m:02d}" for m in range(1, 13)])
        per = len(HM.rows(y["months"][0]["figures"]))
        self.assertEqual(len(t) - 1, 12 * per)
        self.assertIn(["2026-12", "beds", "stays_begun", "4"], t)
        self.assertIn(["2026-11", "beds", "stays_begun", "0"], t)


class Pages(WardBase):
    def test_the_page(self):
        asst, desk = self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/hospital/year").status_code, 200)
        page = asst.get("/hospital/year?to=2026-12").get_data(as_text=True)
        self.assertIn("Twelve months of hospital figures to 2026-12", page)
        for words in ('href="/hospital/month?month=2026-01"', 'href="/hospital/month?month=2026-12"', 'href="/hospital/year?to=2025-12"',
                      'href="/hospital/year?to=2027-01"', 'href="/hospital/year.csv?to=2026-12"', "Bed occupancy", "Deliveries"):
            self.assertIn(words, page)
        self.assertNotIn("2025-12</a></th>", page)
        r = asst.get("/hospital/year?to=2026-13")
        self.assertEqual(r.status_code, 302)
        self.assertIn("Give the month as 2026-12.", asst.get(r.headers["Location"]).get_data(as_text=True))
        r = asst.get("/hospital/year.csv?to=2026-12")
        self.assertEqual((r.status_code, r.mimetype), (200, "text/csv"))
        self.assertIn('filename="hospital-figures-12-months-to-2026-12.csv"', r.headers["Content-Disposition"])
        self.assertEqual(asst.get("/hospital/year.csv?to=x").status_code, 302)
        self.assertIn('href="/hospital/year?to=2026-12"', asst.get("/hospital/month?month=2026-12").get_data(as_text=True))


class PageFigures(WardBase):
    scene = test_v204.Report.scene

    def test_each_row_shows_its_own_figure(self):
        self.scene()
        page = self.login("asst").get("/hospital/year?to=2026-12").get_data(as_text=True)
        self.assertIn("<tr><td>Deaths in a stay</td>" + "<td>0</td>" * 11 + "<td>1</td></tr>", page)
        self.assertIn("<tr><td>Stays begun</td>" + "<td>0</td>" * 11 + "<td>4</td></tr>", page)
        self.assertNotIn("None", page)
