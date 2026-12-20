"""0.88: the pharmacy month report: it adds up, respects months, and is for managers only."""
from dental_os.services import pharm as PH, pharmreport as PR, prescriptions as RX, stock as ST

from tests.test_v17 import Care


class Base(Care):
    def setUp(self):
        super().setUp()
        self.cl = self.clinic()
        self.drug = RX.save_drug(self.conn, self.cl, 1, None, "Amoxicillin", "500 mg", "capsule", "1 capsule", 5, "15 capsules", "other", False, None)
        self.item = ST.save_item(self.conn, self.cl, 1, None, "Amoxicillin stock", "AMX", "capsules", "Medicines", None, 5, 0, 10, None)
        PH.link(self.conn, self.cl, 1, self.drug, self.item)
        self.plain = ST.save_item(self.conn, self.cl, 1, None, "Gauze", None, "each", "General", None, 0, 0, 5, None)
        m = lambda kind, qty, day, **k: ST.move(self.conn, self.cl, 1, self.item, kind, qty, moved_on=day, **k)
        m("receive", 100, "2026-10-20", unit_cost_p=10)
        m("use", 10, "2026-10-25")
        m("receive", 50, "2026-11-02", unit_cost_p=12)
        m("use", 30, "2026-11-10")
        m("waste", 5, "2026-11-12")
        m("adjust", -2, "2026-11-20", note="Broken box")
        m("use", 4, "2026-12-01")
        self.conn.commit()

    def row(self, month):
        rep = PR.report(self.conn, self.cl, month)
        self.assertEqual(len(rep["rows"]), 1)               # only medicines linked to stock
        return rep["rows"][0]


class Figures(Base):
    def test_november_adds_up(self):
        r = self.row("2026-11")
        self.assertEqual((r["opening"], r["received"], r["used"], r["wasted"], r["corrected"], r["closing"]), (90, 50, 30, 5, -2, 103))
        self.assertEqual(r["opening"] + r["received"] - r["used"] - r["wasted"] + r["corrected"], r["closing"])

    def test_each_month_opens_with_the_last_months_close_and_later_moves_are_left_out(self):
        self.assertEqual(self.row("2026-10")["closing"], self.row("2026-11")["opening"])
        self.assertEqual(self.row("2026-12")["opening"], 103)
        self.assertEqual(self.row("2026-12")["closing"], 99)
        self.assertEqual(self.row("2026-09")["closing"], 0)

    def test_waste_and_received_values(self):
        r = self.row("2026-11")
        self.assertEqual(r["received_value_p"], 50 * 12)
        self.assertEqual(r["waste_value_p"], 5 * 12)       # costed at the item cost when it was wasted

    def test_the_month_must_look_like_a_month(self):
        for bad in ("2026-13", "2026-1", "nov", "2026-11-01", "2026-00"):
            with self.assertRaises(PR.ReportError):
                PR.month_of(self.cl, bad)
        self.assertEqual(PR.month_of(self.cl, "2026-02"), "2026-02")

    def test_december_rolls_over_the_year(self):
        self.assertEqual(PR._bounds("2026-12"), ("2026-12-01", "2027-01-01"))

    def test_the_export_is_formula_safe_and_has_the_figures(self):
        rows = PR.csv_rows(self.conn, self.cl, "2026-11")
        self.assertEqual(rows[1][3:9], [90, 50, 30, 5, -2, 103])
        self.conn.execute("UPDATE drugs SET name = '=cmd' WHERE id = ?", (self.drug,))
        self.assertTrue(PR.csv_rows(self.conn, self.cl, "2026-11")[1][1].startswith("'="))


class Web(Base):
    def test_only_a_manager_can_open_it(self):
        urls = ["/pharmacy/report", "/pharmacy/report?month=2026-11", "/pharmacy/report.csv?month=2026-11"]
        anon = self.app.test_client()
        for u in urls:
            self.assertEqual(anon.get(u).status_code, 302, u)
        for who in ("dent", "asst", "desk"):
            c = self.login(who)
            for u in urls:
                self.assertEqual(c.get(u).status_code, 403, (who, u))

    def test_a_manager_sees_the_page_and_the_export_and_another_clinic_sees_none_of_it(self):
        c = self.login("mgr")
        page = c.get("/pharmacy/report?month=2026-11").get_data(as_text=True)
        self.assertIn("Amoxicillin 500 mg", page)
        self.assertIn("103", page)
        r = c.get("/pharmacy/report.csv?month=2026-11")
        self.assertEqual(r.mimetype, "text/csv")
        self.assertIn("no-store", r.headers["Cache-Control"])
        self.assertEqual(c.get("/pharmacy/report.csv?month=bad").status_code, 400)
        self.assertEqual(c.get("/pharmacy/report?month=bad").status_code, 200)
        other = self.login("mgr2").get("/pharmacy/report?month=2026-11").get_data(as_text=True)
        self.assertNotIn("Amoxicillin", other)
