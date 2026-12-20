"""v0.136: the tariff list download shows the price in force on a day. Since 0.131 a group's price can start on a day, and since 0.134 so
can a payer's. The download still wrote the single price, so a list taken out and brought back in would have undone a price change. Now the
download takes a day (today if none) and writes the price in force on that day, for the clinic or for one payer. Groups, payers and prices
here are made up."""
import datetime
import re

from tests import test_v94 as T94
from dental_os.services import hospitalbill as HB, insurance as INS
from dental_os.services.timeutil import now_local


def rows(text):
    """The download as {code: price as a number}."""
    out = {}
    for line in text.strip().split("\n")[1:]:
        code, _name, _applies, price = line.strip().split(",")[:4]
        out[code] = float(price)
    return out


class Svc(T94.Svc):
    def setUp(self):
        super().setUp()
        self.payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        self.conn.commit()

    def price(self, code="OPD-T1", on="2026-12-01", amount="55"):
        HB.schedule_price(self.conn, self.clinic, 1, self.g[code], amount, on)
        self.conn.commit()

    def payer_price(self, code="OPD-T1", on="2026-12-01", amount="60"):
        HB.schedule_payer_price(self.conn, self.clinic, 1, self.payer, self.g[code], amount, on)
        self.conn.commit()

    def single(self, code="OPD-T1", amount=3300):
        INS.set_payer_fees(self.conn, self.clinic, 1, self.payer, {self.g[code]: amount})
        self.conn.commit()

    def csv(self, day=None, payer=None):
        return rows(HB.export_csv(self.conn, self.clinic, payer, day))


class ClinicPrices(Svc):
    def test_with_no_dated_price_the_download_is_the_single_price_as_before(self):
        self.assertEqual(self.csv("2026-12-08")["OPD-T1"], 40)
        self.assertEqual(self.csv("2026-12-08")["IPD-T1"], 900.50)
        self.assertEqual(self.csv(), self.csv("2026-12-08"))

    def test_a_dated_price_shows_from_its_day_and_not_before(self):
        self.price(on="2026-12-10", amount="55")
        self.assertEqual([self.csv(d)["OPD-T1"] for d in ("2026-12-09", "2026-12-10", "2027-03-01")], [40, 55, 55])

    def test_the_latest_start_on_or_before_the_day_wins(self):
        for on, amount in (("2026-12-20", "70"), ("2026-12-01", "55"), ("2026-12-10", "60")):
            self.price(on=on, amount=amount)
        self.assertEqual([self.csv(d)["OPD-T1"] for d in ("2026-11-30", "2026-12-01", "2026-12-12", "2026-12-20")], [40, 55, 60, 70])

    def test_only_the_group_with_a_dated_price_changes(self):
        self.price(on="2026-12-10", amount="55")
        out = self.csv("2026-12-10")
        self.assertEqual((out["DAY-T1"], out["EM-T1"], out["THR-T1"]), (300, 120, 1500))
        self.assertEqual(out["IPD-T1"], 900.50)
        self.assertEqual(self.csv("2026-12-09")["IPD-T1"], 900.50)

    def test_a_zero_price_from_a_day_is_a_real_price(self):
        self.price(on="2026-12-01", amount="0")
        self.assertEqual(self.csv("2026-12-02")["OPD-T1"], 0)

    def test_no_day_means_today(self):
        today = now_local(self.clinic["timezone"]).date()
        self.price(on=(today - datetime.timedelta(days=2)).isoformat(), amount="55")
        self.price(code="IPD-T1", on=(today + datetime.timedelta(days=2)).isoformat(), amount="999")
        out = self.csv()
        self.assertEqual((out["OPD-T1"], out["IPD-T1"]), (55, 900.50))

    def test_a_blank_day_means_today(self):
        today = now_local(self.clinic["timezone"]).date().isoformat()
        self.assertEqual(HB.export_day("", today), today)
        self.assertEqual(HB.export_day("   ", today), today)
        self.assertEqual(HB.export_day(None, today), today)
        self.assertEqual(HB.export_day(" 2026-12-10 ", today), "2026-12-10")
        self.price(on=today, amount="77")
        self.assertEqual(rows(HB.export_csv(self.conn, self.clinic, None, ""))["OPD-T1"], 77)

    def test_a_day_with_a_time_after_it_is_not_accepted(self):
        for bad in ("2026-12-08 10:00", "08/12/2026", "tomorrow", "2026-13-01", "1999-01-01", "2101-01-01"):
            with self.assertRaises(HB.HospitalBillError, msg=bad):
                HB.export_csv(self.conn, self.clinic, None, bad)

    def test_another_clinics_prices_never_appear(self):
        self.price(on="2026-12-01", amount="55")
        other = dict(self.clinic)
        other["id"] = 2
        self.assertNotIn("OPD-T1", rows(HB.export_csv(self.conn, other, None, "2026-12-08")))


class PayerPrices(Svc):
    def test_a_payer_with_no_price_gets_the_clinics_price_in_force_that_day(self):
        self.price(on="2026-12-10", amount="55")
        self.assertEqual([self.csv(d, self.payer)["OPD-T1"] for d in ("2026-12-09", "2026-12-10")], [40, 55])

    def test_the_payers_single_price_shows_before_its_first_dated_price(self):
        self.single(amount=3300)
        self.payer_price(on="2026-12-10", amount="60")
        self.assertEqual([self.csv(d, self.payer)["OPD-T1"] for d in ("2026-12-09", "2026-12-10", "2027-01-01")], [33, 60, 60])

    def test_a_payers_dated_price_beats_a_clinic_dated_price(self):
        self.price(on="2026-12-01", amount="55")
        self.payer_price(on="2026-12-05", amount="48")
        self.assertEqual(self.csv("2026-12-06", self.payer)["OPD-T1"], 48)
        self.assertEqual(self.csv("2026-12-06")["OPD-T1"], 55)

    def test_the_clinics_own_download_ignores_payer_prices(self):
        self.single()
        self.payer_price(on="2026-12-01", amount="60")
        self.assertEqual(self.csv("2026-12-08")["OPD-T1"], 40)

    def test_one_payer_never_borrows_anothers_price(self):
        other = INS.save_payer(self.conn, self.clinic, 1, None, "Other scheme", "insurer", False, None, None, None)
        self.conn.commit()
        self.payer_price(on="2026-12-01", amount="60")
        self.assertEqual(self.csv("2026-12-08", other)["OPD-T1"], 40)

    def test_the_download_matches_the_price_a_claim_would_use(self):
        self.single()
        self.payer_price(on="2026-12-10", amount="60")
        for day in ("2026-12-09", "2026-12-10"):
            fee = INS.allowed_fee(self.conn, 1, self.payer, self.g["OPD-T1"], 4000, day)
            self.assertEqual(self.csv(day, self.payer)["OPD-T1"], fee / 100)

    def test_a_payer_that_is_not_the_clinics_is_ignored_as_before(self):
        self.assertEqual(self.csv("2026-12-08", 9999)["OPD-T1"], 40)


class Safety(Svc):
    def test_a_name_that_looks_like_a_formula_is_still_made_safe(self):
        HB.save_group(self.conn, self.clinic, 1, "SUM1", "=HYPERLINK(1)", "outpatient", "1")
        self.assertIn("SUM1,'=HYPERLINK(1)", HB.export_csv(self.conn, self.clinic, None, "2026-12-08"))

    def test_the_download_reads_back_in_with_no_problems(self):
        self.price(on="2026-12-01", amount="55")
        out = HB.export_csv(self.conn, self.clinic, None, "2026-12-08")
        res = HB.import_list(self.conn, self.clinic, 1, "back.csv", out.encode())
        self.assertEqual(res["problems"], [])

    def test_a_download_changes_nothing(self):
        self.price(on="2026-12-01", amount="55")
        before = [self.count(t) for t in ("tariff_prices", "procedure_codes", "audit_log")]
        HB.export_csv(self.conn, self.clinic, None, "2026-12-08")
        self.assertEqual([self.count(t) for t in ("tariff_prices", "procedure_codes", "audit_log")], before)


class Pages(Svc):
    def test_a_manager_downloads_the_price_of_a_day(self):
        self.price(on="2026-12-10", amount="55")
        mgr = self.login("mgr")
        r = mgr.get("/hospital/tariffs.csv?day=2026-12-10")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(rows(r.get_data(as_text=True))["OPD-T1"], 55)
        self.assertEqual(rows(mgr.get("/hospital/tariffs.csv?day=2026-12-09").get_data(as_text=True))["OPD-T1"], 40)

    def test_a_payer_and_a_day_go_together(self):
        self.single()
        self.payer_price(on="2026-12-10", amount="60")
        mgr = self.login("mgr")
        r = mgr.get(f"/hospital/tariffs.csv?payer_id={self.payer}&day=2026-12-10")
        self.assertEqual(rows(r.get_data(as_text=True))["OPD-T1"], 60)

    def test_the_file_name_says_the_day(self):
        mgr = self.login("mgr")
        r = mgr.get("/hospital/tariffs.csv?day=2026-12-10")
        self.assertIn("tariff-groups-2026-12-10.csv", r.headers["Content-Disposition"])

    def test_with_no_day_the_file_name_says_today(self):
        today = now_local(self.clinic["timezone"]).date().isoformat()
        r = self.login("mgr").get("/hospital/tariffs.csv")
        self.assertIn(f"tariff-groups-{today}.csv", r.headers["Content-Disposition"])

    def test_a_bad_day_goes_back_to_the_page_with_the_reason(self):
        mgr = self.login("mgr")
        r = mgr.get("/hospital/tariffs.csv?day=nonsense")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/hospital/tariffs", r.headers["Location"])
        self.assertIn("year-month-day", self.page(mgr, "/hospital/tariffs"))

    def test_the_page_offers_a_day_for_the_download(self):
        page = self.page(self.login("mgr"), "/hospital/tariffs")
        self.assertIn('name="day"', page)
        self.assertIn("Prices on", page)

    def download_form(self, url="/hospital/tariffs"):
        page = self.page(self.login("mgr"), url)
        forms = [f for f in re.findall(r"<form.*?</form>", page, re.S) if 'action="/hospital/tariffs.csv"' in f]
        self.assertEqual(len(forms), 1, "one form must send the download to the CSV route")
        return forms[0]

    def test_the_download_form_keeps_the_payer_chosen(self):
        form = self.download_form(f"/hospital/tariffs?payer_id={self.payer}")
        self.assertIn(f'<input type="hidden" name="payer_id" value="{self.payer}">', form)

    def test_with_no_payer_chosen_the_download_form_sends_none(self):
        self.assertNotIn('name="payer_id"', self.download_form())

    def test_the_download_form_starts_on_today(self):
        today = now_local(self.clinic["timezone"]).date().isoformat()
        self.assertRegex(self.download_form(), r'name="day" type="date" value="%s"' % today)

    def test_a_cleared_day_box_means_today(self):
        today = now_local(self.clinic["timezone"]).date().isoformat()
        self.price(on=today, amount="77")
        mgr = self.login("mgr")
        for url in ("/hospital/tariffs.csv?day=", "/hospital/tariffs.csv?day=%20%20"):
            r = mgr.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertEqual(rows(r.get_data(as_text=True))["OPD-T1"], 77)
            self.assertIn(f"tariff-groups-{today}.csv", r.headers["Content-Disposition"])

    def test_the_file_is_sent_as_csv(self):
        r = self.login("mgr").get("/hospital/tariffs.csv?day=2026-12-10")
        self.assertEqual(r.mimetype, "text/csv")

    def test_only_managers_download_it(self):
        for who in ("dent", "desk"):
            self.assertEqual(self.login(who).get("/hospital/tariffs.csv?day=2026-12-10").status_code, 403, who)

    def test_the_download_writes_no_audit_line_and_no_price(self):
        mgr = self.login("mgr")
        before = self.count("audit_log")
        mgr.get("/hospital/tariffs.csv?day=2026-12-10")
        self.assertEqual(self.count("audit_log"), before)
        self.assertEqual(self.count("tariff_prices"), 0)

    def test_the_day_in_the_page_is_plain_text(self):
        page = self.page(self.login("mgr"), '/hospital/tariffs?day=<script>x</script>')
        self.assertNotIn("<script>x</script>", page)
