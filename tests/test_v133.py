"""v0.133: a tariff list imported with a start day. A payer such as the NHIA publishes a whole new list that begins on a day. Until now an
import overwrote each group's one price, so visits from before the day were charged the new price when charged late. Now a start day can be
given with the file: each group already here gets a dated price (0.131) and keeps its own price for earlier days. A group that is new has no
earlier price, so it takes the price straight away. A payer's price has no start day yet. Groups, codes and prices here are made up."""
import io
import re
from unittest import mock

from tests import test_v94 as T94
from dental_os.services import hospitalbill as HB, insurance as INS

NEW_LIST = ("code,name,applies to,price\n"
            "OPD-T1,Test outpatient group,outpatient,55\n"
            "IPD-T1,Test inpatient group,inpatient,1000\n"
            "FRESH-1,Brand new group,theatre,700\n")


class Svc(T94.Svc):
    def refused(self, fn, *a, tables=("tariff_prices", "procedure_codes", "tariff_groups"), **kw):
        return super().refused(fn, *a, tables=tables, **kw)

    def load(self, text=NEW_LIST, on="2026-08-01", keep=True, **kw):
        res = HB.import_list(self.conn, self.clinic, 1, "new.csv", text.encode(), keep=keep, starts_on=on, **kw)
        self.conn.commit()
        return res


class Dated(Svc):
    def test_a_group_already_here_keeps_its_own_price_and_gets_a_dated_one(self):
        self.load(on="2026-08-01")
        g = self.g["OPD-T1"]
        self.assertEqual(HB.get_group(self.conn, 1, g)["fee_p"], 4000)
        self.assertEqual([(r["effective_from"], r["fee_p"]) for r in HB.prices(self.conn, 1, g)], [("2026-08-01", 5500)])
        self.assertEqual(HB.price_on(self.conn, 1, g, "2026-07-31"), 4000)
        self.assertEqual(HB.price_on(self.conn, 1, g, "2026-08-01"), 5500)

    def test_every_group_on_the_list_gets_its_own_dated_price(self):
        res = self.load(on="2026-08-01")
        self.assertEqual(self.count("tariff_prices"), 2)
        self.assertEqual(HB.price_on(self.conn, 1, self.g["IPD-T1"], "2026-09-01"), 100000)
        self.assertEqual(HB.price_on(self.conn, 1, self.g["IPD-T1"], "2026-07-01"), 90050)
        self.assertEqual((res["rows"], res["new"], res["changed"], res["dated"]), (3, 1, 2, 2))

    def test_a_group_that_is_new_takes_the_price_straight_away_and_gets_no_dated_price(self):
        self.load(on="2026-08-01")
        fresh = {r["code"]: r for r in HB.groups(self.conn, 1)}["FRESH-1"]
        self.assertEqual(fresh["fee_p"], 70000)
        self.assertEqual(HB.prices(self.conn, 1, fresh["code_id"]), [])

    def test_a_group_not_on_the_list_is_left_alone(self):
        self.load(on="2026-08-01")
        self.assertEqual(HB.prices(self.conn, 1, self.g["DAY-T1"]), [])
        self.assertEqual(HB.get_group(self.conn, 1, self.g["DAY-T1"])["fee_p"], 30000)

    def test_the_name_and_what_a_group_applies_to_still_change(self):
        self.load("code,name,applies to,price\nOPD-T1,Renamed group,day case,55\n", on="2026-08-01")
        row = HB.get_group(self.conn, 1, self.g["OPD-T1"])
        self.assertEqual((row["name"], row["applies_to"], row["fee_p"]), ("Renamed group", "day_case", 4000))

    def test_the_same_list_again_changes_the_prices_and_does_not_add_rows(self):
        self.load(on="2026-08-01")
        self.load(NEW_LIST.replace(",55\n", ",60\n"), on="2026-08-01")
        self.assertEqual(self.count("tariff_prices"), 3)          # the group that was new the first time is now here, so it is dated too
        self.assertEqual(self.count("tariff_prices", "code_id = %d" % self.g["OPD-T1"]), 1)
        self.assertEqual(HB.price_on(self.conn, 1, self.g["OPD-T1"], "2026-08-02"), 6000)

    def test_a_later_list_with_a_later_day_stacks_on_the_first(self):
        self.load(on="2026-08-01")
        self.load(NEW_LIST.replace(",55\n", ",70\n"), on="2027-01-01")
        g = self.g["OPD-T1"]
        self.assertEqual([HB.price_on(self.conn, 1, g, d) for d in ("2026-07-01", "2026-12-31", "2027-01-01")], [4000, 5500, 7000])

    def test_a_preview_keeps_nothing_and_counts_the_dated_rows(self):
        res = self.load(on="2026-08-01", keep=False)
        self.assertEqual((res["rows"], res["new"], res["changed"], res["dated"]), (3, 1, 2, 2))
        self.assertEqual(self.count("tariff_prices"), 0)
        self.assertEqual(self.count("procedure_codes", "code = 'FRESH-1'"), 0)

    def test_the_result_carries_the_day_so_the_preview_can_name_it(self):
        self.assertEqual(self.load(on=" 2026-08-01 ", keep=False)["starts_on"], "2026-08-01")
        self.assertIsNone(self.load(on="", keep=False)["starts_on"])

    def test_without_a_start_day_the_import_works_as_before(self):
        res = HB.import_list(self.conn, self.clinic, 1, "new.csv", NEW_LIST.encode(), keep=True)
        self.assertEqual(self.count("tariff_prices"), 0)
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], 5500)
        self.assertEqual(res["dated"], 0)

    def test_a_blank_start_day_means_no_start_day(self):
        for blank in ("", "  ", None):
            HB.import_list(self.conn, self.clinic, 1, "new.csv", NEW_LIST.encode(), keep=True, starts_on=blank)
        self.assertEqual(self.count("tariff_prices"), 0)

    def test_the_dated_prices_belong_to_the_clinic_and_record_who_imported(self):
        self.load(on="2026-08-01")
        rows = self.conn.execute("SELECT clinic_id, created_by FROM tariff_prices").fetchall()
        self.assertEqual({(r["clinic_id"], r["created_by"]) for r in rows}, {(1, 1)})


class Refusals(Svc):
    def test_a_start_day_that_is_not_a_real_day_is_refused_and_stores_nothing(self):
        for bad in ("soon", "2026-13-01", "2026-02-30", "01/08/2026", "20260801", "2026-W31-1", "2026-8-1", "1999-12-31", "2101-01-01"):
            self.assertIn("price starts", self.refused(HB.import_list, self.conn, self.clinic, 1, "n.csv", NEW_LIST.encode(), keep=True, starts_on=bad), bad)

    def test_a_start_day_with_a_payers_list_is_refused_because_a_payer_price_has_no_start_day(self):
        payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        self.conn.commit()
        msg = self.refused(HB.import_list, self.conn, self.clinic, 1, "n.csv", NEW_LIST.encode(), keep=True, payer_id=payer, starts_on="2026-08-01")
        self.assertIn("payer", msg)
        self.assertEqual(self.count("payer_fees"), 0)

    def test_a_row_that_cannot_be_read_makes_no_price_and_is_listed(self):
        text = NEW_LIST + "BAD 1,Bad code,outpatient,10\nIPD-T1,Twice,outpatient,5\nOPD-T2,No price,outpatient,\n"
        res = self.load(text, on="2026-08-01")
        self.assertEqual(len(res["problems"]), 3)
        self.assertEqual(self.count("tariff_prices"), 2)
        self.assertEqual(HB.price_on(self.conn, 1, self.g["IPD-T1"], "2026-09-01"), 100000)

    def test_a_code_used_for_an_ordinary_treatment_is_still_refused_with_a_start_day(self):
        self.conn.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (1, 'D0120', 'Check up', 'Dental', 10, 1)")
        self.conn.commit()
        res = self.load("code,name,applies to,price\nD0120,Check up,outpatient,99\n", on="2026-08-01")
        self.assertEqual((res["new"], res["changed"], len(res["problems"])), (0, 0, 1))
        self.assertEqual(self.count("tariff_prices"), 0)

    def test_a_failure_part_way_through_keeps_nothing(self):
        self.conn.commit()
        before = (self.count("tariff_prices"), self.count("procedure_codes"))
        with mock.patch.object(HB, "_put_price", side_effect=[(1, "new"), RuntimeError("boom")]):
            with self.assertRaises(RuntimeError):
                HB.import_list(self.conn, self.clinic, 1, "n.csv", NEW_LIST.encode(), keep=True, starts_on="2026-08-01")
        self.assertEqual((self.count("tariff_prices"), self.count("procedure_codes")), before)


class Charging(Svc):
    def test_a_visit_before_the_day_is_charged_the_old_price_even_when_charged_after_the_import(self):
        old = self.finished(left=30)                                          # 8 December 2026
        self.load(on="2026-12-09")
        HB.charge_visit(self.conn, self.clinic, 1, old, self.g["OPD-T1"])
        self.assertEqual(self.conn.execute("SELECT amount_p FROM visit_charges WHERE visit_id = ?", (old,)).fetchone()[0], 4000)

    def test_a_visit_on_or_after_the_day_is_charged_the_new_price(self):
        self.load(on="2026-12-08")
        vid = self.finished(left=30)
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        self.assertEqual(self.conn.execute("SELECT amount_p FROM visit_charges WHERE visit_id = ?", (vid,)).fetchone()[0], 5500)


class Records(Svc):
    def test_the_audit_trail_says_the_counts_and_the_day_and_never_typed_words(self):
        self.load(NEW_LIST + "Secret words here,Hush,outpatient,1\n", on="2026-08-01")
        detail = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tariff.import' ORDER BY id DESC").fetchone()[0]
        self.assertEqual(detail, "1 new, 2 changed, 1 not read, starts 2026-08-01")
        self.assertNotIn("Secret", detail)

    def test_the_audit_detail_is_as_before_without_a_start_day(self):
        HB.import_list(self.conn, self.clinic, 1, "n.csv", NEW_LIST.encode(), keep=True)
        detail = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tariff.import' ORDER BY id DESC").fetchone()[0]
        self.assertEqual(detail, "1 new, 2 changed, 0 not read")


class Pages(Svc):
    def csrf(self, c, url):
        return re.search(r'name="_csrf" value="([^"]+)"', self.page(c, url)).group(1)

    def upload(self, c, tok, on="2026-08-01", keep=False, text=NEW_LIST):
        data = {"_csrf": tok, "file": (io.BytesIO(text.encode()), "l.csv"), "starts_on": on}
        if keep:
            data["keep"] = "1"
        return c.post("/hospital/tariffs/import", data=data, content_type="multipart/form-data")

    def test_the_import_form_asks_for_an_optional_start_day(self):
        self.conn.commit()
        page = self.page(self.login("mgr"), "/hospital/tariffs")
        self.assertRegex(page, r'<input[^>]*name="starts_on"[^>]*type="date"|<input[^>]*type="date"[^>]*name="starts_on"')
        self.assertNotRegex(page, r'name="starts_on"[^>]*required')

    def test_a_preview_names_the_day_and_saves_nothing(self):
        self.conn.commit()
        mgr = self.login("mgr")
        page = self.upload(mgr, self.csrf(mgr, "/hospital/tariffs")).get_data(as_text=True)
        self.assertIn("Preview: nothing has been saved", page)
        self.assertIn("Prices start on", page)
        self.assertIn("2026-08-01", page)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 0)

    def test_importing_for_real_saves_the_dated_prices_and_lists_them_as_price_changes(self):
        self.conn.commit()
        mgr = self.login("mgr")
        page = self.upload(mgr, self.csrf(mgr, "/hospital/tariffs"), keep=True).get_data(as_text=True)
        self.assertIn("Tariff list imported.", page)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 2)
        self.assertEqual(self.db().execute("SELECT fee_p FROM procedure_codes WHERE code = 'OPD-T1'").fetchone()[0], 4000)
        self.assertIn("2026-08-01", self.page(mgr, "/hospital/tariffs"))

    def test_a_bad_start_day_shows_its_reason_and_saves_nothing(self):
        self.conn.commit()
        mgr = self.login("mgr")
        page = mgr.post("/hospital/tariffs/import", data={"_csrf": self.csrf(mgr, "/hospital/tariffs"), "keep": "1", "starts_on": "soon",
                                                          "file": (io.BytesIO(NEW_LIST.encode()), "l.csv")},
                        content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the day the price starts", page)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 0)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM procedure_codes WHERE code = 'FRESH-1'").fetchone()[0], 0)

    def test_only_a_manager_may_import_with_a_start_day(self):
        self.conn.commit()
        for who in ("dent", "asst", "desk"):
            c = self.login(who)
            self.assertEqual(self.upload(c, self.csrf(c, "/"), keep=True).status_code, 403, who)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 0)
