"""v0.150: a start day on each row of a tariff list. A payer's list (the NHIA's, for example) often gives each group its own effective date.
Since 0.133 an import took one start day for the whole file. Now a list can carry an optional "starts on" column: a row's own day wins, a
blank cell uses the day given with the file, and with neither the price changes at once, as before. A group that is new takes its price at
once. Charges already made never change. Groups, payers, codes and prices here are made up."""
import io
import re

from tests import test_v94 as T94
from tests.test_v91 import xlsx
from dental_os.services import hospitalbill as HB, insurance as INS

LIST = ("code,name,applies to,price,starts on\n"
        "OPD-T1,Test outpatient group,outpatient,55,2026-08-01\n"
        "IPD-T1,Test inpatient group,inpatient,1000,2026-10-01\n")


class Svc(T94.Svc):
    def refused(self, fn, *a, tables=("tariff_prices", "procedure_codes", "tariff_groups"), **kw):
        return super().refused(fn, *a, tables=tables, **kw)

    def load(self, text=LIST, on=None, keep=True, **kw):
        res = HB.import_list(self.conn, self.clinic, 1, "new.csv", text.encode(), keep=keep, starts_on=on, **kw)
        self.conn.commit()
        return res

    def days(self, code):
        return [(r["effective_from"], r["fee_p"]) for r in HB.prices(self.conn, 1, self.g[code])]

    def price(self, code, day):
        return HB.price_on(self.conn, 1, self.g[code], day)


class RowDays(Svc):
    def test_each_row_gets_a_dated_price_from_its_own_day(self):
        res = self.load()
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)])
        self.assertEqual(self.days("IPD-T1"), [("2026-10-01", 100000)])
        self.assertEqual((res["rows"], res["changed"], res["dated"], res["problems"]), (2, 2, 2, []))

    def test_a_group_keeps_its_own_price_until_its_day(self):
        self.load()
        self.assertEqual([self.price("OPD-T1", d) for d in ("2026-07-31", "2026-08-01")], [4000, 5500])
        self.assertEqual([self.price("IPD-T1", d) for d in ("2026-09-30", "2026-10-01")], [90050, 100000])

    def test_the_rows_own_day_beats_the_day_given_with_the_file(self):
        self.load(on="2026-01-01")
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)])

    def test_a_blank_cell_uses_the_day_given_with_the_file(self):
        text = "code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,\nIPD-T1,Test inpatient group,inpatient,1000,2026-10-01\n"
        res = self.load(text, on="2026-06-01")
        self.assertEqual(self.days("OPD-T1"), [("2026-06-01", 5500)])
        self.assertEqual(self.days("IPD-T1"), [("2026-10-01", 100000)])
        self.assertEqual(res["row_days"], 1)

    def test_a_blank_cell_and_no_day_given_changes_the_price_at_once(self):
        text = "code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,\n"
        res = self.load(text)
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], 5500)
        self.assertEqual(self.days("OPD-T1"), [])
        self.assertEqual((res["dated"], res["row_days"]), (0, 0))

    def test_a_cell_with_only_spaces_counts_as_blank(self):
        text = "code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,   \n"
        self.load(text, on="2026-06-01")
        self.assertEqual(self.days("OPD-T1"), [("2026-06-01", 5500)])

    def test_a_list_with_no_starts_on_column_works_exactly_as_before(self):
        text = "code,name,applies to,price\nOPD-T1,Test outpatient group,outpatient,55\n"
        res = self.load(text, on="2026-08-01")
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)])
        self.assertEqual(res["row_days"], 0)
        self.load(text.replace("55", "56"))
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], 5600)

    def test_a_group_that_is_new_takes_its_price_at_once_whatever_its_row_says(self):
        text = "code,name,applies to,price,starts on\nFRESH-1,Brand new group,theatre,700,2027-01-01\n"
        res = self.load(text)
        row = {r["code"]: r for r in HB.groups(self.conn, 1)}["FRESH-1"]
        self.assertEqual(row["fee_p"], 70000)
        self.assertEqual(HB.prices(self.conn, 1, row["code_id"]), [])
        self.assertEqual((res["new"], res["dated"]), (1, 0))

    def test_the_same_day_again_changes_that_price_and_adds_no_row(self):
        self.load()
        self.load(LIST.replace(",55,", ",58,"))
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5800)])

    def test_a_later_row_day_stacks_on_an_earlier_one(self):
        self.load()
        self.load(LIST.replace("2026-08-01", "2027-02-01").replace(",55,", ",60,"))
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500), ("2027-02-01", 6000)])

    def test_a_group_not_on_the_list_is_left_alone(self):
        self.load()
        self.assertEqual(self.days("DAY-T1"), [])
        self.assertEqual(HB.get_group(self.conn, 1, self.g["DAY-T1"])["fee_p"], 30000)

    def test_the_name_and_what_a_group_applies_to_still_change(self):
        self.load("code,name,applies to,price,starts on\nOPD-T1,Renamed group,day case,55,2026-08-01\n")
        row = HB.get_group(self.conn, 1, self.g["OPD-T1"])
        self.assertEqual((row["name"], row["applies_to"], row["fee_p"]), ("Renamed group", "day_case", 4000))


class Names(Svc):
    def test_the_column_can_be_called_by_the_names_payers_use(self):
        for head in ("starts on", "Start Date", "effective from", "Effective_Date", "valid from", "STARTS ON"):
            self.conn.rollback()
            text = f"code,name,applies to,price,{head}\nOPD-T1,Test outpatient group,outpatient,55,2026-08-01\n"
            res = self.load(text)
            self.assertEqual(res["row_days"], 1, head)
            self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)], head)
            self.conn.execute("DELETE FROM tariff_prices")
            self.conn.commit()

    def test_the_column_may_sit_anywhere_in_the_row(self):
        text = "starts on,price,applies to,name,code\n2026-08-01,55,outpatient,Test outpatient group,OPD-T1\n"
        self.load(text)
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)])

    def test_a_column_that_is_not_a_start_day_is_not_taken_for_one(self):
        text = "code,name,applies to,price,notes\nOPD-T1,Test outpatient group,outpatient,55,2026-08-01\n"
        res = self.load(text)
        self.assertEqual((res["row_days"], res["dated"]), (0, 0))
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], 5500)


class BadDays(Svc):
    def test_a_row_with_a_bad_day_is_listed_and_makes_no_price_but_the_others_go_in(self):
        text = ("code,name,applies to,price,starts on\n"
                "OPD-T1,Test outpatient group,outpatient,55,soon\n"
                "IPD-T1,Test inpatient group,inpatient,1000,2026-10-01\n")
        res = self.load(text)
        self.assertEqual([(p["line"], "year-month-day" in p["text"]) for p in res["problems"]], [(2, True)])
        self.assertEqual(self.days("OPD-T1"), [])
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], 4000)
        self.assertEqual(self.days("IPD-T1"), [("2026-10-01", 100000)])
        self.assertEqual((res["changed"], res["dated"], res["row_days"]), (1, 1, 1))

    def test_days_that_are_not_real_or_outside_the_years_allowed_are_refused(self):
        for bad in ("2026-13-01", "2026-02-30", "1999-12-31", "2101-01-01", "01/08/2026", "1 August 2026", "2026-8-1"):
            res = self.load(f"code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,{bad}\n")
            self.assertEqual(len(res["problems"]), 1, bad)
            self.assertEqual(self.days("OPD-T1"), [], bad)

    def test_a_bad_row_day_is_refused_even_when_a_day_is_given_with_the_file(self):
        res = self.load("code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,soon\n", on="2026-08-01")
        self.assertEqual(len(res["problems"]), 1)
        self.assertEqual(self.days("OPD-T1"), [])

    def test_a_bad_day_given_with_the_file_is_still_refused_whole(self):
        self.assertIn("Give the day the price starts", self.refused(HB.import_list, self.conn, self.clinic, 1, "n.csv", LIST.encode(),
                                                                        keep=True, starts_on="soon"))

    def test_the_line_number_is_the_line_in_the_file(self):
        text = ("code,name,applies to,price,starts on\n"
                "OPD-T1,Test outpatient group,outpatient,55,2026-08-01\n"
                "IPD-T1,Test inpatient group,inpatient,1000,never\n")
        self.assertEqual([p["line"] for p in self.load(text)["problems"]], [3])


class ExcelDays(Svc):
    def book(self, *cells):
        head = ["code", "name", "applies to", "price", "starts on"]
        return {"Tariffs": [head] + [list(c) for c in cells]}

    def test_a_date_cell_in_an_excel_file_is_the_day(self):
        data = xlsx(self.book(["OPD-T1", "Test outpatient group", "outpatient", ("n", 55), ("d", 46235)]))
        res = HB.import_list(self.conn, self.clinic, 1, "n.xlsx", data, keep=True)
        self.assertEqual((res["problems"], res["row_days"]), ([], 1))
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)])

    def test_a_date_cell_with_a_time_is_read_as_the_day(self):
        data = xlsx(self.book(["OPD-T1", "Test outpatient group", "outpatient", ("n", 55), ("d", 46235.5)]))
        res = HB.import_list(self.conn, self.clinic, 1, "n.xlsx", data, keep=True)
        self.assertEqual(res["problems"], [])
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)])

    def test_a_day_with_a_time_and_seconds_is_read_as_the_day(self):
        text = "code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,2026-08-01 12:30:45\n"
        res = self.load(text)
        self.assertEqual(res["problems"], [])
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)])

    def test_a_time_that_is_not_a_time_is_refused(self):
        for bad in ("2026-08-01 25", "2026-08-01 12:3", "2026-08-01T12:00", "2026-08-01 12:30:4"):
            res = self.load(f"code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,{bad}\n")
            self.assertEqual(len(res["problems"]), 1, bad)

    def test_a_day_typed_as_text_in_excel_is_the_day(self):
        data = xlsx(self.book(["OPD-T1", "Test outpatient group", "outpatient", ("n", 55), "2026-08-01"]))
        HB.import_list(self.conn, self.clinic, 1, "n.xlsx", data, keep=True)
        self.assertEqual(self.days("OPD-T1"), [("2026-08-01", 5500)])


class Payers(Svc):
    def setUp(self):
        super().setUp()
        self.payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        INS.set_payer_fees(self.conn, self.clinic, 1, self.payer, {self.g["OPD-T1"]: 3300})
        self.conn.commit()

    def test_a_payers_rows_give_that_payer_dated_prices_and_keep_its_single_price(self):
        res = self.load(payer_id=self.payer)
        on = lambda code, day: HB.payer_price_on(self.conn, 1, self.payer, self.g[code], day)    # noqa: E731
        self.assertEqual([on("OPD-T1", d) for d in ("2026-07-31", "2026-08-01")], [3300, 5500])
        self.assertEqual([on("IPD-T1", d) for d in ("2026-09-30", "2026-10-01")], [None, 100000])
        self.assertEqual((res["dated"], res["row_days"]), (2, 2))

    def test_a_payers_row_days_leave_the_clinics_prices_alone(self):
        self.load(payer_id=self.payer)
        self.assertEqual(self.days("OPD-T1"), [])
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], 4000)


class Preview(Svc):
    def test_a_preview_saves_nothing_and_counts_the_row_days(self):
        self.conn.commit()
        before = [self.count(t) for t in ("tariff_prices", "procedure_codes", "audit_log")]
        res = self.load(keep=False)
        self.assertEqual((res["dated"], res["row_days"]), (2, 2))
        self.assertEqual([self.count(t) for t in ("tariff_prices", "procedure_codes", "audit_log")], before)

    def test_a_failure_part_way_keeps_nothing(self):
        self.conn.commit()
        before = self.count("tariff_prices")
        real = HB._put_price
        calls = []

        def boom(*a, **k):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("stop")
            return real(*a, **k)
        HB._put_price = boom
        try:
            with self.assertRaises(RuntimeError):
                HB.import_list(self.conn, self.clinic, 1, "n.csv", LIST.encode(), keep=True)
        finally:
            HB._put_price = real
        self.conn.rollback()
        self.assertEqual(self.count("tariff_prices"), before)


class Records(Svc):
    def detail(self):
        return self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tariff.import' ORDER BY id DESC").fetchone()[0]

    def test_the_audit_trail_says_how_many_rows_had_their_own_day_and_never_typed_words(self):
        self.load(LIST + "Secret words here,Hush,outpatient,1,2026-01-01\n")
        self.assertEqual(self.detail(), "0 new, 2 changed, 1 not read, 2 with their own day")
        self.assertNotIn("Secret", self.detail())
        self.assertNotIn("2026-08-01", self.detail())

    def test_the_audit_detail_is_as_before_when_no_row_has_a_day(self):
        self.load("code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,\n")
        self.assertEqual(self.detail(), "0 new, 1 changed, 0 not read")

    def test_the_audit_detail_keeps_the_file_day_and_adds_the_row_count(self):
        self.load(LIST, on="2026-06-01")
        self.assertEqual(self.detail(), "0 new, 2 changed, 0 not read, starts 2026-06-01, 2 with their own day")

    def test_the_dated_prices_belong_to_the_clinic_and_record_who_imported(self):
        self.load()
        rows = self.conn.execute("SELECT clinic_id, created_by FROM tariff_prices").fetchall()
        self.assertEqual({(r["clinic_id"], r["created_by"]) for r in rows}, {(1, 1)})


class Charging(Svc):
    def test_a_visit_from_before_a_rows_day_is_charged_the_old_price_when_charged_late(self):
        self.load(LIST.replace("2026-08-01", "2099-01-01"))
        vid = self.finished()
        # the visit ended before 2099-01-01, so it is charged the group's own price
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"], None)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT amount_p FROM visit_charges WHERE visit_id = ?", (vid,)).fetchone()[0], 4000)


class Pages(Svc):
    def csrf(self, c, url):
        return re.search(r'name="_csrf" value="([^"]+)"', self.page(c, url)).group(1)

    def upload(self, c, tok, text=LIST, keep=False, on=""):
        data = {"_csrf": tok, "file": (io.BytesIO(text.encode()), "l.csv"), "starts_on": on}
        if keep:
            data["keep"] = "1"
        return c.post("/hospital/tariffs/import", data=data, content_type="multipart/form-data")

    def test_the_import_help_says_a_starts_on_column_is_allowed(self):
        self.conn.commit()
        page = self.page(self.login("mgr"), "/hospital/tariffs")
        self.assertIn("A fifth column called starts on is allowed.", page)
        self.assertIn("takes that day as its own start day", page)

    def test_a_preview_counts_the_rows_with_their_own_day_and_saves_nothing(self):
        self.conn.commit()
        mgr = self.login("mgr")
        page = self.upload(mgr, self.csrf(mgr, "/hospital/tariffs")).get_data(as_text=True)
        self.assertIn("Preview: nothing has been saved", page)
        self.assertRegex(page, r"Rows with their own start day: 2")
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 0)

    def test_the_count_is_of_rows_with_a_day_not_of_all_rows(self):
        self.conn.commit()
        mgr = self.login("mgr")
        text = LIST + "DAY-T1,Test day case group,day case,310,\n"
        page = self.upload(mgr, self.csrf(mgr, "/hospital/tariffs"), text).get_data(as_text=True)
        self.assertRegex(page, r"Rows with their own start day: 2\.")
        self.assertRegex(page, r"Rows read: 3\.")

    def test_the_card_does_not_mention_row_days_when_there_are_none(self):
        self.conn.commit()
        mgr = self.login("mgr")
        text = "code,name,applies to,price\nOPD-T1,Test outpatient group,outpatient,55\n"
        page = self.upload(mgr, self.csrf(mgr, "/hospital/tariffs"), text).get_data(as_text=True)
        self.assertNotIn("Rows with their own start day", page)

    def test_importing_for_real_lists_the_dated_prices_as_price_changes(self):
        self.conn.commit()
        mgr = self.login("mgr")
        self.upload(mgr, self.csrf(mgr, "/hospital/tariffs"), keep=True)
        page = self.page(mgr, "/hospital/tariffs")
        self.assertIn("2026-08-01", page)
        self.assertIn("2026-10-01", page)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 2)

    def test_a_bad_row_day_shows_its_reason_on_the_page(self):
        self.conn.commit()
        mgr = self.login("mgr")
        text = "code,name,applies to,price,starts on\nOPD-T1,Test outpatient group,outpatient,55,soon\n"
        page = self.upload(mgr, self.csrf(mgr, "/hospital/tariffs"), text, keep=True).get_data(as_text=True)
        self.assertIn("year-month-day", page)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 0)

    def test_only_a_manager_may_import(self):
        self.conn.commit()
        for who in ("dent", "asst", "desk"):
            c = self.login(who)
            self.assertEqual(self.upload(c, self.csrf(c, "/"), keep=True).status_code, 403, who)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 0)

    def test_the_download_still_has_four_columns(self):
        self.conn.commit()
        text = self.login("mgr").get("/hospital/tariffs.csv").get_data(as_text=True)
        self.assertEqual(text.split("\n")[0].strip(), "code,name,applies to,price")
