"""v0.131: dated tariff prices. A hospital price list changes on a day (the NHIA raised its prices in August 2026), and a visit that ended
before the change is still charged at the old price when it is charged late. A manager gives a tariff group a price that starts on a
date. A visit or a theatre case is charged with the price in force on the day it ended. A group with no dated price keeps its single
price. Charges already made never change. The groups, codes and prices here are made up."""
import re

from tests import test_v94 as T94
from dental_os.services import hospitalbill as HB, privacy

DAY = 24 * 60            # minutes
OLD, NEW = 4000, 5500     # OPD-T1 starts at 40.00


class Svc(T94.Svc):
    def refused(self, fn, *a, tables=("tariff_prices",), **kw):
        return super().refused(fn, *a, tables=tables, **kw)

    def price(self, code="OPD-T1", on="2026-12-01", amount="55", pid=None):
        pid = HB.schedule_price(self.conn, self.clinic, 1, self.g[code], amount, on)
        self.conn.commit()
        return pid

    def amount_of(self, vid):
        return self.conn.execute("SELECT amount_p FROM visit_charges WHERE visit_id = ?", (vid,)).fetchone()[0]


class PriceOn(Svc):
    def test_a_group_with_no_dated_price_keeps_its_single_price(self):
        self.assertEqual(HB.price_on(self.conn, 1, self.g["OPD-T1"], "2026-12-08"), OLD)
        self.assertEqual(HB.price_on(self.conn, 1, self.g["IPD-T1"], "1999-01-01"), 90050)

    def test_a_dated_price_starts_on_its_day_and_not_before(self):
        self.price(on="2026-12-10", amount="55")
        g = self.g["OPD-T1"]
        self.assertEqual(HB.price_on(self.conn, 1, g, "2026-12-09"), OLD)
        self.assertEqual(HB.price_on(self.conn, 1, g, "2026-12-10"), NEW)
        self.assertEqual(HB.price_on(self.conn, 1, g, "2027-06-01"), NEW)

    def test_the_latest_start_on_or_before_the_day_wins_whatever_order_they_were_saved_in(self):
        self.price(on="2026-12-20", amount="70")
        self.price(on="2026-12-01", amount="55")
        self.price(on="2026-12-10", amount="60")
        g = self.g["OPD-T1"]
        got = [HB.price_on(self.conn, 1, g, d) for d in ("2026-11-30", "2026-12-01", "2026-12-09", "2026-12-10", "2026-12-19", "2026-12-20")]
        self.assertEqual(got, [OLD, 5500, 5500, 6000, 6000, 7000])

    def test_a_free_price_from_a_date_is_a_real_price(self):
        self.price(on="2026-12-01", amount="0")
        self.assertEqual(HB.price_on(self.conn, 1, self.g["OPD-T1"], "2026-12-08"), 0)

    def test_one_group_never_borrows_another_groups_or_clinics_price(self):
        self.price(code="OPD-T1", on="2026-12-01", amount="55")
        self.assertEqual(HB.price_on(self.conn, 1, self.g["IPD-T1"], "2026-12-08"), 90050)
        self.assertIsNone(HB.price_on(self.conn, 2, self.g["OPD-T1"], "2026-12-08"))

    def test_a_dated_price_of_the_same_day_as_the_charge_counts_even_late_in_the_day(self):
        self.price(on="2026-12-08", amount="55")
        vid = self.finished(left=13 * 60 + 59)              # 10:00 to 23:59, still the same day
        self.assertEqual(self.conn.execute("SELECT substr(ended_at, 1, 10) FROM visits WHERE id = ?", (vid,)).fetchone()[0], "2026-12-08")
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        self.assertEqual(self.amount_of(vid), NEW)


class Scheduling(Svc):
    def test_a_price_is_saved_with_its_day_and_listed_oldest_first(self):
        self.price(on="2026-12-20", amount="70")
        self.price(on="2026-12-01", amount="55")
        rows = HB.prices(self.conn, 1, self.g["OPD-T1"])
        self.assertEqual([(r["effective_from"], r["fee_p"]) for r in rows], [("2026-12-01", 5500), ("2026-12-20", 7000)])
        self.assertEqual(HB.prices(self.conn, 2, self.g["OPD-T1"]), [])

    def test_the_same_day_again_changes_the_price_and_does_not_add_a_second_row(self):
        first = self.price(on="2026-12-01", amount="55")
        second = HB.schedule_price(self.conn, self.clinic, 1, self.g["OPD-T1"], "60", "2026-12-01")
        self.assertEqual(first, second)
        self.assertEqual(self.count("tariff_prices"), 1)
        self.assertEqual(HB.price_on(self.conn, 1, self.g["OPD-T1"], "2026-12-08"), 6000)
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tariff.price' ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in log], ["new", "changed"])

    def test_the_groups_own_price_is_not_touched(self):
        self.price(on="2026-12-01", amount="55")
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], OLD)

    def test_a_group_must_exist_in_this_clinic(self):
        self.assertIn("group", self.refused(HB.schedule_price, self.conn, self.clinic, 1, 99999, "10", "2026-12-01").lower())
        other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.refused(HB.schedule_price, self.conn, other, 2, self.g["OPD-T1"], "10", "2026-12-01")

    def test_a_dental_treatment_code_is_not_a_tariff_group(self):
        code = self.conn.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (1,'D0120','Check-up','Diagnostic',5000,1)").lastrowid
        self.conn.commit()
        self.refused(HB.schedule_price, self.conn, self.clinic, 1, code, "10", "2026-12-01")

    def test_bad_days_are_refused(self):
        for bad in ("", None, "12/12/2026", "2026-13-01", "2026-02-30", "2026-1-5", "next week", "2026-12-01 10:00", "20261201", "2026-W50-1"):
            self.assertIn("day", self.refused(HB.schedule_price, self.conn, self.clinic, 1, self.g["OPD-T1"], "10", bad).lower(), bad)

    def test_the_first_and_last_day_allowed_are_fine_and_one_past_each_is_not(self):
        g = self.g["OPD-T1"]
        for ok in ("2000-01-01", "2100-12-31"):
            HB.schedule_price(self.conn, self.clinic, 1, g, "10", ok)
        self.conn.commit()
        for bad in ("1999-12-31", "2101-01-01"):
            self.refused(HB.schedule_price, self.conn, self.clinic, 1, g, "10", bad)

    def test_bad_prices_are_refused(self):
        for bad in ("", "abc", "-1", None):
            self.refused(HB.schedule_price, self.conn, self.clinic, 1, self.g["OPD-T1"], bad, "2026-12-01")

    def test_a_price_may_be_zero(self):
        self.price(on="2026-12-01", amount="0")
        self.assertEqual(HB.prices(self.conn, 1, self.g["OPD-T1"])[0]["fee_p"], 0)

    def test_removing_a_price_puts_the_earlier_one_back_in_force(self):
        self.price(on="2026-12-01", amount="55")
        late = self.price(on="2026-12-10", amount="70")
        HB.remove_price(self.conn, self.clinic, 1, late)
        self.conn.commit()
        self.assertEqual(HB.price_on(self.conn, 1, self.g["OPD-T1"], "2026-12-20"), NEW)
        self.assertEqual(self.conn.execute("SELECT action, object_type, object_id FROM audit_log WHERE action = 'tariff.price_remove'").fetchone()[:],
                         ("tariff.price_remove", "procedure_code", self.g["OPD-T1"]))

    def test_removing_a_price_that_is_not_there_or_is_another_clinics_is_refused(self):
        pid = self.price(on="2026-12-01", amount="55")
        other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.refused(HB.remove_price, self.conn, other, 2, pid)
        self.refused(HB.remove_price, self.conn, self.clinic, 1, 99999)
        self.assertEqual(self.count("tariff_prices"), 1)

    def test_the_audit_trail_says_what_happened_and_no_typed_words(self):
        pid = self.price(on="2026-12-01", amount="55")
        row = self.conn.execute("SELECT object_type, object_id, detail FROM audit_log WHERE action = 'tariff.price'").fetchone()
        self.assertEqual((row[0], row[1], row[2]), ("procedure_code", self.g["OPD-T1"], "new"))
        self.assertNotIn("55", " ".join(str(c) for c in row))
        self.assertTrue(pid)


class Charging(Svc):
    def test_a_late_charge_uses_the_price_in_force_on_the_day_the_visit_ended(self):
        self.price(on="2026-12-01", amount="55")
        self.price(on="2026-12-20", amount="70")                      # after the visit: not used
        vid = self.finished()                                         # ended 2026-12-08
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        self.assertEqual(self.amount_of(vid), NEW)
        work = self.conn.execute("SELECT p.fee_p FROM visit_charges c JOIN procedures p ON p.id = c.procedure_id").fetchone()[0]
        self.assertEqual(work, NEW)
        self.assertEqual(self.balance(), NEW)

    def test_a_visit_before_the_first_dated_price_keeps_the_groups_own_price(self):
        self.price(on="2026-12-10", amount="55")
        vid = self.finished()
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        self.assertEqual(self.amount_of(vid), OLD)

    def test_a_visit_from_before_a_rise_is_charged_the_old_price_after_the_rise(self):
        vid = self.finished(at=-5 * DAY)                              # ended 2026-12-03
        self.price(on="2026-12-05", amount="55")                      # the rise, saved after the visit
        later = self.finished(at=0)                                   # ended 2026-12-08
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        HB.charge_visit(self.conn, self.clinic, 1, later, self.g["OPD-T1"])
        self.assertEqual((self.amount_of(vid), self.amount_of(later)), (OLD, NEW))

    def test_the_price_of_the_day_is_the_day_it_ended_for_an_overnight_visit(self):
        self.price(on="2026-12-09", amount="55")
        vid = self.finished(left=16 * 60)                             # 10:00 to 02:00 next day
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        self.assertEqual(self.amount_of(vid), NEW)

    def test_a_theatre_case_uses_the_price_on_the_day_the_person_left_theatre(self):
        cid, _ = self.done_case()
        out = self.case(cid)["patient_out_at"][:10]
        self.price(code="THR-T1", on=out, amount="2000")
        HB.charge_case(self.conn, self.clinic, 1, cid, self.g["THR-T1"])
        self.assertEqual(self.conn.execute("SELECT amount_p FROM theatre_case_charges").fetchone()[0], 200000)

    def test_a_theatre_case_before_the_start_day_keeps_the_old_price(self):
        cid, _ = self.done_case()
        self.price(code="THR-T1", on="2099-01-01", amount="2000")
        HB.charge_case(self.conn, self.clinic, 1, cid, self.g["THR-T1"])
        self.assertEqual(self.conn.execute("SELECT amount_p FROM theatre_case_charges").fetchone()[0], 150000)

    def test_a_price_set_afterwards_never_changes_a_charge_already_made(self):
        vid = self.finished()
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        self.price(on="2000-01-01", amount="99")
        self.assertEqual(self.amount_of(vid), OLD)
        self.assertEqual(self.balance(), OLD)

    def test_a_voided_charge_that_is_charged_again_takes_the_price_in_force_then(self):
        vid = self.finished()
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        ch = self.conn.execute("SELECT id FROM visit_charges").fetchone()[0]
        HB.void_charge(self.conn, self.clinic, 1, "visit", ch, "Wrong group")
        self.price(on="2026-12-01", amount="55")
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        amounts = [r[0] for r in self.conn.execute("SELECT amount_p FROM visit_charges ORDER BY id")]
        self.assertEqual(amounts, [OLD, NEW])
        self.assertEqual(self.balance(), NEW)

    def test_the_payer_price_list_is_not_changed_by_a_dated_clinic_price(self):
        self.conn.execute("INSERT INTO payers(clinic_id, name) VALUES (1, 'Test payer')")
        payer = self.conn.execute("SELECT id FROM payers").fetchone()[0]
        HB.save_group(self.conn, self.clinic, 1, "OPD-T1", "Test outpatient group", "outpatient", "33", payer)
        self.price(on="2026-12-01", amount="55")
        fee = self.conn.execute("SELECT fee_p FROM payer_fees WHERE payer_id = ?", (payer,)).fetchone()[0]
        self.assertEqual(fee, 3300)


class Records(Svc):
    def test_the_table_is_a_clinic_setting_and_not_a_patient_record(self):
        self.assertIn("tariff_prices", privacy.NOT_RECORDS)
        self.assertNotIn("tariff_prices", privacy.DIRECT)

    def test_the_table_carries_the_clinic_and_one_row_per_group_and_day(self):
        self.price(on="2026-12-01", amount="55")
        self.assertEqual(self.conn.execute("SELECT clinic_id FROM tariff_prices").fetchone()[0], 1)
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO tariff_prices(clinic_id, code_id, effective_from, fee_p) VALUES (1, ?, '2026-12-01', 1)", (self.g["OPD-T1"],))
        self.conn.rollback()

    def test_the_database_refuses_a_negative_price(self):
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO tariff_prices(clinic_id, code_id, effective_from, fee_p) VALUES (1, ?, '2026-12-01', -1)", (self.g["OPD-T1"],))
        self.conn.rollback()


class Pages(Svc):
    def csrf(self, c, url):
        return re.search(r'name="_csrf" value="([^"]+)"', self.page(c, url)).group(1)

    def test_only_a_manager_may_change_the_price_changes(self):
        self.conn.commit()
        for who in ("dent", "asst", "desk"):
            c = self.login(who)
            self.assertEqual(self.post(c, "/hospital/tariffs/prices", {"code_id": str(self.g["OPD-T1"]), "effective_from": "2026-12-01", "price": "55"}).status_code, 403, who)
        self.assertEqual(self.count("tariff_prices"), 0)

    def test_a_manager_adds_a_price_change_and_sees_it_listed(self):
        self.conn.commit()
        mgr = self.login("mgr")
        self.post(mgr, "/hospital/tariffs/prices", {"code_id": str(self.g["OPD-T1"]), "effective_from": "2026-12-01", "price": "55"})
        page = self.page(mgr, "/hospital/tariffs")
        self.assertIn("Price changes", page)
        self.assertIn("2026-12-01", page)
        self.assertIn("OPD-T1", page)
        self.assertEqual(self.db().execute("SELECT fee_p FROM tariff_prices").fetchone()[0], 5500)

    def test_a_refused_price_change_shows_its_reason_and_stores_nothing(self):
        self.conn.commit()
        mgr = self.login("mgr")
        page = self.post(mgr, "/hospital/tariffs/prices", {"code_id": str(self.g["OPD-T1"]), "effective_from": "soon", "price": "55"},
                         follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the day the price starts", page)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 0)

    def test_a_manager_removes_a_price_change_and_another_clinic_cannot(self):
        pid = self.price(on="2026-12-01", amount="55")
        mgr, mgr2 = self.login("mgr"), self.login("mgr2")
        self.assertEqual(self.post(mgr2, f"/hospital/tariffs/prices/{pid}/remove", {}).status_code, 404)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 1)
        self.assertEqual(self.post(self.login("dent"), f"/hospital/tariffs/prices/{pid}/remove", {}).status_code, 403)
        self.post(mgr, f"/hospital/tariffs/prices/{pid}/remove", {})
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM tariff_prices").fetchone()[0], 0)

    def row(self, page, text):
        return re.search(r"<tr>(?:(?!</tr>).)*?" + re.escape(text) + r"(?:(?!</tr>).)*?</tr>", page, re.S).group(0)

    def test_the_list_shows_the_price_in_force_today_and_not_one_that_has_not_started(self):
        self.price(on="2001-01-01", amount="77")
        self.price(on="2099-01-01", amount="88")
        page = self.page(self.login("mgr"), "/hospital/tariffs")
        self.assertIn("Price today", page)
        row = self.row(page, ">OPD-T1</td><td>Test outpatient group")
        self.assertIn("40.00", row)                                    # the group's own price
        self.assertIn("77.00", row)                                    # today's price
        self.assertNotIn("88.00", row)

    def test_a_price_change_that_has_not_started_is_marked_and_one_that_has_is_not(self):
        self.price(on="2001-01-01", amount="77")
        self.price(on="2099-01-01", amount="88")
        page = self.page(self.login("mgr"), "/hospital/tariffs")
        self.assertIn("Not yet", self.row(page, "2099-01-01"))
        self.assertNotIn("Not yet", self.row(page, "2001-01-01"))

    def test_the_picker_for_a_visit_that_ended_the_next_day_shows_the_price_of_the_day_it_ended(self):
        self.price(on="2026-12-09", amount="55")
        self.finished(left=16 * 60)                                    # 10:00 to 02:00 the next day
        page = self.page(self.login("dent"), "/patients/1/hospital-charges")
        option = re.search(r"<option[^>]*>OPD-T1 Test outpatient group \(([^)]*)\)</option>", page)
        self.assertIn("55.00", option.group(1))

    def test_the_picker_for_a_theatre_case_shows_the_price_of_the_day_the_person_left(self):
        cid, _ = self.done_case()
        self.price(code="THR-T1", on=self.case(cid)["patient_out_at"][:10], amount="20")
        page = self.page(self.login("dent"), "/patients/1/hospital-charges")
        option = re.search(r"<option[^>]*>THR-T1 Test theatre group \(([^)]*)\)</option>", page)
        self.assertIn("20.00", option.group(1))

    def test_the_picker_on_a_persons_page_shows_the_price_on_the_day_of_the_visit(self):
        self.price(on="2026-12-01", amount="55")
        self.price(on="2026-12-20", amount="70")
        self.finished()                                                # ended 2026-12-08
        page = self.page(self.login("dent"), "/patients/1/hospital-charges")
        option = re.search(r"<option[^>]*>OPD-T1 Test outpatient group \(([^)]*)\)</option>", page)
        self.assertTrue(option, "the group is offered")
        self.assertIn("55.00", option.group(1))
        self.assertNotIn("70.00", option.group(1))

    def test_charging_through_the_page_uses_the_price_of_the_day(self):
        self.price(on="2026-12-01", amount="55")
        vid = self.finished()
        self.post(self.login("dent"), f"/visits/{vid}/charge", {"code_id": str(self.g["OPD-T1"]), "dx": ""})
        self.assertEqual(self.db().execute("SELECT amount_p FROM visit_charges WHERE visit_id = ?", (vid,)).fetchone()[0], NEW)
