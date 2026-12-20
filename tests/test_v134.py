"""v0.134: payer prices that start on a day. A payer such as the NHIA sets the price it pays for a tariff group, and changes it on a day. The
price a payer allows is what an estimate or a claim works from, so it has to be the price on the day of service. A manager gives a payer a
price for a group from a day, by hand or through the import with a start day. A group with no dated payer price keeps the payer's single
price. Charges and claims already made never change. Payers, groups and prices here are made up."""
import datetime
import io
import re

from tests import test_v94 as T94
from dental_os.services import hospitalbill as HB, insurance as INS, privacy

D = datetime.date
LIST = ("code,name,applies to,price\n"
        "OPD-T1,Test outpatient group,outpatient,33\n"
        "IPD-T1,Test inpatient group,inpatient,800\n"
        "FRESH-1,Brand new group,theatre,700\n")


class Svc(T94.Svc):
    def setUp(self):
        super().setUp()
        self.payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        self.payer2 = INS.save_payer(self.conn, self.clinic, 1, None, "Other scheme", "insurer", False, None, None, None)
        self.conn.commit()

    def refused(self, fn, *a, tables=("payer_fee_changes", "payer_fees"), **kw):
        return super().refused(fn, *a, tables=tables, **kw)

    def base(self, code="OPD-T1", amount=3300, payer=None):
        INS.set_payer_fees(self.conn, self.clinic, 1, payer or self.payer, {self.g[code]: amount})
        self.conn.commit()

    def change(self, code="OPD-T1", on="2026-12-01", amount="55", payer=None):
        cid = HB.schedule_payer_price(self.conn, self.clinic, 1, payer or self.payer, self.g[code], amount, on)
        self.conn.commit()
        return cid

    def on(self, day, code="OPD-T1", payer=None):
        return HB.payer_price_on(self.conn, 1, payer or self.payer, self.g[code], day)


class PriceOn(Svc):
    def test_a_payer_with_no_price_for_a_group_has_none(self):
        self.assertIsNone(self.on("2026-12-08"))

    def test_a_group_with_no_dated_price_keeps_the_payers_single_price(self):
        self.base()
        self.assertEqual(self.on("2026-12-08"), 3300)
        self.assertEqual(self.on("1999-01-01"), 3300)

    def test_a_dated_price_starts_on_its_day_and_not_before(self):
        self.base()
        self.change(on="2026-12-10", amount="55")
        self.assertEqual([self.on(d) for d in ("2026-12-09", "2026-12-10", "2027-06-01")], [3300, 5500, 5500])

    def test_the_latest_start_on_or_before_the_day_wins_whatever_order_they_were_saved_in(self):
        self.base()
        for on, amount in (("2026-12-20", "70"), ("2026-12-01", "55"), ("2026-12-10", "60")):
            self.change(on=on, amount=amount)
        days = ("2026-11-30", "2026-12-01", "2026-12-09", "2026-12-10", "2026-12-19", "2026-12-20")
        self.assertEqual([self.on(d) for d in days], [3300, 5500, 5500, 6000, 6000, 7000])

    def test_a_dated_price_with_no_single_price_has_none_before_it_starts(self):
        self.change(on="2026-12-10", amount="55")
        self.assertIsNone(self.on("2026-12-09"))
        self.assertEqual(self.on("2026-12-10"), 5500)

    def test_a_zero_price_from_a_date_is_a_real_price(self):
        self.base()
        self.change(on="2026-12-01", amount="0")
        self.assertEqual(self.on("2026-12-08"), 0)

    def test_one_payer_group_or_clinic_never_borrows_anothers_price(self):
        self.base()
        self.change(on="2026-12-01", amount="55")
        self.assertIsNone(self.on("2026-12-08", payer=self.payer2))
        self.assertIsNone(self.on("2026-12-08", code="IPD-T1"))
        self.assertIsNone(HB.payer_price_on(self.conn, 2, self.payer, self.g["OPD-T1"], "2026-12-08"))

    def test_a_day_with_a_time_after_it_is_read_as_the_day(self):
        self.change(on="2026-12-08", amount="55")
        self.assertEqual(self.on("2026-12-08 23:59"), 5500)


class Estimates(Svc):
    def cover(self, payer=None):
        INS.add_cover(self.conn, self.clinic, 1, 1, payer or self.payer, "M1", "Holder", 80, None, None, None)
        self.conn.commit()
        return INS.covers_for(self.conn, 1, 1)[0]

    def est(self, cover, day, fee=4000):
        return INS.estimate(self.conn, self.clinic, cover, self.g["OPD-T1"], fee, day)

    def test_an_estimate_uses_the_payer_price_in_force_on_the_day_of_service(self):
        self.base()
        self.change(on="2026-12-10", amount="55")
        cv = self.cover()
        self.assertEqual(self.est(cv, D(2026, 12, 9), fee=6000)["allowed_p"], 3300)
        self.assertEqual(self.est(cv, D(2026, 12, 10), fee=6000)["allowed_p"], 5500)

    def test_the_contracted_write_off_follows_the_price_of_the_day(self):
        self.base()
        self.change(on="2026-12-10", amount="55")
        cv = self.cover()
        self.assertEqual(self.est(cv, D(2026, 12, 9), fee=6000)["writeoff_p"], 2700)
        self.assertEqual(self.est(cv, D(2026, 12, 10), fee=6000)["writeoff_p"], 500)

    def test_a_dated_price_helps_a_payer_with_no_single_price(self):
        self.change(on="2026-12-10", amount="55")
        cv = self.cover()
        self.assertEqual(self.est(cv, D(2026, 12, 9))["allowed_p"], 4000)        # no price yet: the clinic's price
        self.assertEqual(self.est(cv, D(2026, 12, 10))["allowed_p"], 5500)

    def test_without_a_day_allowed_fee_works_as_before(self):
        self.base()
        self.change(on="2026-12-10", amount="55")
        self.assertEqual(INS.allowed_fee(self.conn, 1, self.payer, self.g["OPD-T1"], 4000), 3300)
        self.assertEqual(INS.allowed_fee(self.conn, 1, self.payer, self.g["OPD-T1"], 4000, "2026-12-10"), 5500)
        self.assertEqual(INS.allowed_fee(self.conn, 1, self.payer, self.g["IPD-T1"], 90050, "2026-12-10"), 90050)

    def test_a_payer_price_of_zero_is_a_price_and_not_a_missing_one(self):
        self.base(amount=0)
        self.assertEqual(INS.allowed_fee(self.conn, 1, self.payer, self.g["OPD-T1"], 4000), 0)
        self.assertEqual(INS.allowed_fee(self.conn, 1, self.payer, self.g["OPD-T1"], 4000, "2026-12-08"), 0)
        self.change(on="2026-12-10", amount="0")
        self.assertEqual(INS.allowed_fee(self.conn, 1, self.payer, self.g["IPD-T1"], 90050, "2026-12-10"), 90050)
        self.assertEqual(INS.allowed_fee(self.conn, 1, self.payer, self.g["OPD-T1"], 4000, "2026-12-10"), 0)

    def test_a_payer_of_another_clinic_never_changes_an_estimate(self):
        self.change(on="2026-12-01", amount="55")
        self.assertEqual(INS.allowed_fee(self.conn, 2, self.payer, self.g["OPD-T1"], 4000, "2026-12-10"), 4000)


class Claims(Svc):
    def claim_allowed(self, offset_days):
        """Charge a finished visit, then claim it. The payer's price changes offset_days after the day the treatment was done."""
        self.base()
        vid = self.finished()
        proc = HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"], dx="K04.7")
        done = self.conn.execute("SELECT done_on FROM procedures WHERE id = ?", (proc,)).fetchone()[0][:10]
        start = (D.fromisoformat(done) + datetime.timedelta(days=offset_days)).isoformat()
        self.change(on=start, amount="55")
        cover = INS.add_cover(self.conn, self.clinic, 1, 1, self.payer, "TS-0001", "Ama Mensah", 100, None, None, None)
        INS.create_claim(self.conn, self.clinic, 1, 1, cover, [proc])
        self.conn.commit()
        return self.conn.execute("SELECT allowed_p FROM claim_items WHERE procedure_id = ?", (proc,)).fetchone()[0]

    def test_a_claim_uses_the_price_in_force_on_the_day_the_treatment_was_done(self):
        self.assertEqual(self.claim_allowed(0), 5500)

    def test_a_claim_for_a_visit_from_before_a_change_still_uses_the_old_price(self):
        self.assertEqual(self.claim_allowed(1), 3300)


class Scheduling(Svc):
    def test_a_price_is_saved_with_its_day_and_listed_oldest_first_with_the_group(self):
        self.change(on="2026-12-20", amount="70")
        self.change(on="2026-12-01", amount="55")
        rows = HB.payer_prices(self.conn, 1, self.payer)
        self.assertEqual([(r["code"], r["effective_from"], r["fee_p"]) for r in rows], [("OPD-T1", "2026-12-01", 5500), ("OPD-T1", "2026-12-20", 7000)])
        self.assertEqual(HB.payer_prices(self.conn, 1, self.payer2), [])
        self.assertEqual(HB.payer_prices(self.conn, 2, self.payer), [])

    def test_the_same_day_again_changes_the_price_and_does_not_add_a_second_row(self):
        first = self.change(on="2026-12-01", amount="55")
        second = HB.schedule_payer_price(self.conn, self.clinic, 1, self.payer, self.g["OPD-T1"], "60", "2026-12-01")
        self.assertEqual(first, second)
        self.assertEqual(self.count("payer_fee_changes"), 1)
        self.assertEqual(self.on("2026-12-08"), 6000)
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tariff.payer_price' ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in log], ["new", "changed"])

    def test_two_payers_can_have_different_prices_on_the_same_day(self):
        self.change(on="2026-12-01", amount="55")
        self.change(on="2026-12-01", amount="44", payer=self.payer2)
        self.assertEqual((self.on("2026-12-08"), self.on("2026-12-08", payer=self.payer2)), (5500, 4400))

    def test_a_day_that_is_not_a_real_day_is_refused_and_stores_nothing(self):
        for bad in ("", None, "soon", "2026-13-01", "2026-02-30", "01/12/2026", "20261201", "2026-W50-1", "2026-12-1", 5, "1999-12-31", "2101-01-01"):
            self.assertIn("price starts", self.refused(HB.schedule_payer_price, self.conn, self.clinic, 1, self.payer, self.g["OPD-T1"], "55", bad), bad)

    def test_a_price_that_is_not_an_amount_is_refused_and_stores_nothing(self):
        for bad in ("", "abc", "-5", "1e5", None):
            self.refused(HB.schedule_payer_price, self.conn, self.clinic, 1, self.payer, self.g["OPD-T1"], bad, "2026-12-01")

    def test_a_payer_that_is_missing_or_belongs_to_another_clinic_is_not_found(self):
        self.conn.execute("INSERT INTO payers(clinic_id, name, kind, contracted) VALUES (2, 'Their payer', 'insurer', 0)")
        theirs = self.conn.execute("SELECT id FROM payers WHERE clinic_id = 2").fetchone()[0]
        self.conn.commit()
        for bad in (theirs, 99999, None, 0):
            self.assertIn("payer", self.refused(HB.schedule_payer_price, self.conn, self.clinic, 1, bad, self.g["OPD-T1"], "55", "2026-12-01"))

    def test_a_group_that_is_missing_or_is_an_ordinary_treatment_is_refused(self):
        self.conn.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (1, 'D0120', 'Check up', 'Dental', 10, 1)")
        plain = self.conn.execute("SELECT id FROM procedure_codes WHERE code = 'D0120'").fetchone()[0]
        self.conn.commit()
        for bad in (plain, 99999, None, "x"):
            self.assertIn("tariff group", self.refused(HB.schedule_payer_price, self.conn, self.clinic, 1, self.payer, bad, "55", "2026-12-01"))

    def test_removing_a_price_puts_the_earlier_price_back(self):
        self.base()
        cid = self.change(on="2026-12-01", amount="55")
        HB.remove_payer_price(self.conn, self.clinic, 1, cid)
        self.assertEqual(self.count("payer_fee_changes"), 0)
        self.assertEqual(self.on("2026-12-08"), 3300)

    def test_a_price_of_another_clinic_or_a_missing_one_cannot_be_removed(self):
        cid = self.change(on="2026-12-01", amount="55")
        for clinic, target in ((self.other, cid), (self.clinic, 99999), (self.clinic, None)):
            before = self.count("payer_fee_changes")
            with self.assertRaises(HB.HospitalBillError) as cm:
                HB.remove_payer_price(self.conn, clinic, 1, target)
            self.assertIn("not found", str(cm.exception))
            self.assertEqual(self.count("payer_fee_changes"), before)

    def test_the_audit_trail_says_what_happened_without_the_price_or_typed_words(self):
        cid = self.change(on="2026-12-01", amount="55")
        HB.remove_payer_price(self.conn, self.clinic, 1, cid)
        rows = self.conn.execute("SELECT action, object_type, object_id, detail FROM audit_log WHERE action LIKE 'tariff.payer_price%' ORDER BY id").fetchall()
        self.assertEqual([(r["action"], r["object_type"], r["object_id"], r["detail"]) for r in rows],
                         [("tariff.payer_price", "payer", self.payer, "new"), ("tariff.payer_price_remove", "payer", self.payer, None)])


class Import(Svc):
    def load(self, text=LIST, on="2026-08-01", keep=True, payer=None):
        res = HB.import_list(self.conn, self.clinic, 1, "p.csv", text.encode(), payer_id=payer or self.payer, keep=keep, starts_on=on)
        self.conn.commit()
        return res

    def test_a_payer_list_with_a_start_day_gives_groups_already_here_a_dated_payer_price(self):
        res = self.load()
        self.assertEqual((res["rows"], res["new"], res["changed"], res["dated"]), (3, 1, 2, 2))
        self.assertEqual([self.on(d, code="IPD-T1") for d in ("2026-07-31", "2026-08-01")], [None, 80000])
        self.assertEqual([self.on(d) for d in ("2026-07-31", "2026-08-01")], [None, 3300])

    def test_the_payers_single_price_is_kept_for_earlier_days(self):
        self.base("IPD-T1", 70000)
        self.load()
        self.assertEqual([self.on(d, code="IPD-T1") for d in ("2026-07-31", "2026-08-01")], [70000, 80000])
        self.assertEqual(self.conn.execute("SELECT fee_p FROM payer_fees WHERE code_id = ?", (self.g["IPD-T1"],)).fetchone()[0], 70000)

    def test_the_clinics_own_prices_are_not_touched(self):
        self.load()
        self.assertEqual(HB.get_group(self.conn, 1, self.g["IPD-T1"])["fee_p"], 90050)
        self.assertEqual(self.count("tariff_prices"), 0)

    def test_a_group_that_is_new_takes_the_payers_price_at_once(self):
        self.load()
        row = self.conn.execute("SELECT f.fee_p FROM payer_fees f JOIN procedure_codes c ON c.id = f.code_id WHERE c.code = 'FRESH-1'").fetchone()
        self.assertEqual(row[0], 70000)
        self.assertEqual(self.count("payer_fee_changes"), 2)

    def test_a_preview_saves_nothing_and_counts_the_dated_rows(self):
        res = self.load(keep=False)
        self.assertEqual((res["new"], res["changed"], res["dated"]), (1, 2, 2))
        self.assertEqual(self.count("payer_fee_changes"), 0)
        self.assertEqual(self.count("payer_fees"), 0)

    def test_the_same_list_again_changes_the_dated_prices_and_does_not_add_rows(self):
        self.load()
        self.load(LIST.replace(",800\n", ",900\n"))
        self.assertEqual(self.on("2026-08-02", code="IPD-T1"), 90000)
        self.assertEqual(self.count("payer_fee_changes", "code_id = %d" % self.g["IPD-T1"]), 1)

    def test_without_a_start_day_a_payer_list_works_as_before(self):
        self.load(on=None)
        self.assertEqual(self.count("payer_fee_changes"), 0)
        self.assertEqual(self.conn.execute("SELECT fee_p FROM payer_fees WHERE code_id = ?", (self.g["IPD-T1"],)).fetchone()[0], 80000)

    def test_a_bad_start_day_still_refuses_the_whole_import(self):
        self.assertIn("price starts", self.refused(HB.import_list, self.conn, self.clinic, 1, "p.csv", LIST.encode(), payer_id=self.payer, keep=True,
                                                   starts_on="soon"))

    def test_the_audit_line_names_the_day(self):
        self.load()
        detail = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tariff.import' ORDER BY id DESC").fetchone()[0]
        self.assertEqual(detail, "1 new, 2 changed, 0 not read, starts 2026-08-01")


class Records(Svc):
    def test_the_table_is_a_clinic_setting_and_not_a_patient_record(self):
        self.assertIn("payer_fee_changes", privacy.NOT_RECORDS)
        self.assertNotIn("payer_fee_changes", privacy.DIRECT)

    def test_the_table_carries_the_clinic_and_one_row_per_payer_group_and_day(self):
        self.change(on="2026-12-01", amount="55")
        self.assertEqual(self.conn.execute("SELECT clinic_id FROM payer_fee_changes").fetchone()[0], 1)
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO payer_fee_changes(clinic_id, payer_id, code_id, effective_from, fee_p) VALUES (1, ?, ?, '2026-12-01', 1)",
                              (self.payer, self.g["OPD-T1"]))
        self.conn.rollback()

    def test_a_change_keeps_who_made_it_whether_by_hand_or_by_import(self):
        self.change(on="2026-12-01", amount="55")
        HB.import_list(self.conn, self.clinic, 1, "p.csv", LIST.encode(), payer_id=self.payer, keep=True, starts_on="2026-08-01")
        self.conn.execute("UPDATE payer_fee_changes SET created_by = NULL")
        HB.import_list(self.conn, self.clinic, 1, "p.csv", LIST.encode(), payer_id=self.payer, keep=True, starts_on="2026-08-01")
        self.change(on="2026-12-01", amount="56")
        rows = self.conn.execute("SELECT effective_from, created_by FROM payer_fee_changes ORDER BY id").fetchall()
        self.assertTrue(rows)
        self.assertEqual({r["created_by"] for r in rows}, {1})

    def test_the_database_refuses_a_negative_price(self):
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO payer_fee_changes(clinic_id, payer_id, code_id, effective_from, fee_p) VALUES (1, ?, ?, '2026-12-01', -1)",
                              (self.payer, self.g["OPD-T1"]))
        self.conn.rollback()


class Pages(Svc):
    def csrf(self, c, url):
        return re.search(r'name="_csrf" value="([^"]+)"', self.page(c, url)).group(1)

    def add(self, c, follow_redirects=False, **kw):
        data = {"payer_id": str(self.payer), "code_id": str(self.g["OPD-T1"]), "effective_from": "2026-12-01", "price": "55"}
        data.update(kw)
        return self.post(c, "/hospital/tariffs/payer-prices", data, follow_redirects=follow_redirects)

    def row(self, page, text):
        return re.search(r"<tr>(?:(?!</tr>).)*?" + re.escape(text) + r"(?:(?!</tr>).)*?</tr>", page, re.S).group(0)

    def test_only_a_manager_may_change_payer_prices(self):
        pid = self.change()
        for who in ("dent", "asst", "desk"):
            c = self.login(who)
            self.assertEqual(self.add(c).status_code, 403, who)
            self.assertEqual(self.post(c, f"/hospital/tariffs/payer-prices/{pid}/remove", {}).status_code, 403, who)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM payer_fee_changes").fetchone()[0], 1)

    def test_a_manager_adds_a_payer_price_and_sees_it_listed_under_that_payer(self):
        self.conn.commit()
        mgr = self.login("mgr")
        self.add(mgr)
        page = self.page(mgr, f"/hospital/tariffs?payer_id={self.payer}")
        self.assertIn("Payer price changes", page)
        self.assertIn("2026-12-01", page)
        self.assertEqual(self.db().execute("SELECT fee_p FROM payer_fee_changes").fetchone()[0], 5500)
        self.assertNotIn("Payer price changes", self.page(mgr, "/hospital/tariffs"))

    def test_after_a_change_the_page_stays_on_the_same_payer(self):
        self.conn.commit()
        mgr = self.login("mgr")
        loc = self.add(mgr).headers["Location"]
        self.assertIn(f"payer_id={self.payer}", loc)
        pid = self.db().execute("SELECT id FROM payer_fee_changes").fetchone()[0]
        loc = self.post(mgr, f"/hospital/tariffs/payer-prices/{pid}/remove", {}).headers["Location"]
        self.assertIn(f"payer_id={self.payer}", loc)

    def test_the_form_carries_the_payer_it_belongs_to_and_only_when_a_payer_is_chosen(self):
        self.conn.commit()
        mgr = self.login("mgr")
        page = self.page(mgr, f"/hospital/tariffs?payer_id={self.payer}")
        form = re.search(r'<form[^>]*payer-prices"[^>]*>.*?</form>', page, re.S).group(0)
        self.assertRegex(form, r'name="payer_id" value="%d"' % self.payer)
        self.assertIn('name="effective_from"', form)
        self.assertIsNone(re.search(r'payer-prices"', self.page(mgr, "/hospital/tariffs")))

    def test_a_refused_payer_price_shows_its_reason_and_stores_nothing(self):
        self.conn.commit()
        mgr = self.login("mgr")
        page = self.add(mgr, effective_from="soon", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the day the price starts", page)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM payer_fee_changes").fetchone()[0], 0)

    def test_a_manager_removes_a_payer_price_and_another_clinic_cannot(self):
        pid = self.change()
        mgr, mgr2 = self.login("mgr"), self.login("mgr2")
        self.assertEqual(self.post(mgr2, f"/hospital/tariffs/payer-prices/{pid}/remove", {}).status_code, 404)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM payer_fee_changes").fetchone()[0], 1)
        self.post(mgr, f"/hospital/tariffs/payer-prices/{pid}/remove", {})
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM payer_fee_changes").fetchone()[0], 0)

    def test_the_payer_column_shows_the_price_in_force_today_and_the_list_marks_one_not_started(self):
        self.base(amount=3300)
        self.change(on="2001-01-01", amount="77")
        self.change(on="2099-01-01", amount="88")
        page = self.page(self.login("mgr"), f"/hospital/tariffs?payer_id={self.payer}")
        self.assertIn("77.00", self.row(page, "OPD-T1"))
        self.assertNotIn("88.00", self.row(page, "Test outpatient group"))
        self.assertNotIn("Not yet", self.row(page, "2001-01-01"))
        self.assertIn("Not yet", self.row(page, "2099-01-01"))

    def test_importing_a_payer_list_with_a_day_through_the_page_makes_dated_payer_prices(self):
        self.conn.commit()
        mgr = self.login("mgr")
        tok = self.csrf(mgr, "/hospital/tariffs")
        data = {"_csrf": tok, "keep": "1", "payer_id": str(self.payer), "starts_on": "2026-08-01", "file": (io.BytesIO(LIST.encode()), "l.csv")}
        mgr.post("/hospital/tariffs/import", data=data, content_type="multipart/form-data")
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM payer_fee_changes").fetchone()[0], 2)
