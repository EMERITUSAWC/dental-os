"""v0.132: bed day rates that start on a date. A ward's daily rate changes on a day, and a stay that ended before the change is still charged
at the old rate when it is charged late. A manager gives a ward a rate that starts on a date. A stay is charged with the rate in force on the
day it ended. A ward with no dated rate keeps its single rate. Charges already made never change. The wards and rates here are made up."""
import re

from tests import test_v81 as T81, test_v82 as T82
from tests.test_v04 import Base
from dental_os.services import bedcharges as BC, privacy


class Svc(T82.Svc):
    def change(self, wid, on="2026-12-01", amount="200"):
        cid = BC.schedule_rate(self.conn, self.clinic, 1, wid, amount, on)
        self.conn.commit()
        return cid

    def refused(self, fn, *a, table="ward_rate_changes", **kw):
        return super().refused(table, fn, *a, **kw)


class RateOn(Svc):
    def test_a_ward_with_no_dated_rate_keeps_its_single_rate(self):
        wid = self.ward_with_rate("150")
        self.assertEqual(BC.rate_on(self.conn, 1, wid, "2026-12-08"), 15000)
        self.assertEqual(BC.rate_on(self.conn, 1, wid, "1999-01-01"), 15000)

    def test_a_ward_with_no_rate_at_all_has_none(self):
        self.assertIsNone(BC.rate_on(self.conn, 1, self.ward(), "2026-12-08"))

    def test_a_dated_rate_starts_on_its_day_and_not_before(self):
        wid = self.ward_with_rate("150")
        self.change(wid, "2026-12-10", "200")
        got = [BC.rate_on(self.conn, 1, wid, d) for d in ("2026-12-09", "2026-12-10", "2027-06-01")]
        self.assertEqual(got, [15000, 20000, 20000])

    def test_the_latest_start_on_or_before_the_day_wins_whatever_order_they_were_saved_in(self):
        wid = self.ward_with_rate("150")
        self.change(wid, "2026-12-20", "300")
        self.change(wid, "2026-12-01", "200")
        self.change(wid, "2026-12-10", "250")
        days = ("2026-11-30", "2026-12-01", "2026-12-09", "2026-12-10", "2026-12-19", "2026-12-20")
        self.assertEqual([BC.rate_on(self.conn, 1, wid, d) for d in days], [15000, 20000, 20000, 25000, 25000, 30000])

    def test_a_ward_with_only_a_dated_rate_has_no_rate_before_it_starts(self):
        wid = self.ward("Only dated")
        self.change(wid, "2026-12-10", "200")
        self.assertIsNone(BC.rate_on(self.conn, 1, wid, "2026-12-09"))
        self.assertEqual(BC.rate_on(self.conn, 1, wid, "2026-12-10"), 20000)

    def test_a_zero_rate_from_a_date_is_a_real_rate(self):
        wid = self.ward_with_rate("150")
        self.change(wid, "2026-12-01", "0")
        self.assertEqual(BC.rate_on(self.conn, 1, wid, "2026-12-08"), 0)

    def test_one_ward_never_borrows_another_wards_or_clinics_rate(self):
        a, b = self.ward_with_rate("150", "Ward A"), self.ward_with_rate("100", "Ward B")
        self.change(a, "2026-12-01", "200")
        self.assertEqual(BC.rate_on(self.conn, 1, b, "2026-12-08"), 10000)
        self.assertIsNone(BC.rate_on(self.conn, 2, a, "2026-12-08"))

    def test_a_day_with_a_time_after_it_is_read_as_the_day(self):
        wid = self.ward_with_rate("150")
        self.change(wid, "2026-12-08", "200")
        self.assertEqual(BC.rate_on(self.conn, 1, wid, "2026-12-08 23:59"), 20000)


class Scheduling(Svc):
    def test_a_rate_is_saved_with_its_day_and_listed_oldest_first_with_the_ward(self):
        wid = self.ward_with_rate("150", "Ward A")
        self.change(wid, "2026-12-20", "300")
        self.change(wid, "2026-12-01", "200")
        rows = BC.rate_changes(self.conn, 1)
        self.assertEqual([(r["ward"], r["effective_from"], r["daily_rate_p"]) for r in rows],
                         [("Ward A", "2026-12-01", 20000), ("Ward A", "2026-12-20", 30000)])
        self.assertEqual(BC.rate_changes(self.conn, 2), [])

    def test_the_list_can_be_limited_to_one_ward(self):
        a, b = self.ward_with_rate("150", "Ward A"), self.ward_with_rate("100", "Ward B")
        self.change(a, "2026-12-01", "200")
        self.change(b, "2026-12-02", "120")
        self.assertEqual([r["ward"] for r in BC.rate_changes(self.conn, 1, b)], ["Ward B"])

    def test_the_same_day_again_changes_the_rate_and_does_not_add_a_second_row(self):
        wid = self.ward_with_rate("150")
        first = self.change(wid, "2026-12-01", "200")
        second = BC.schedule_rate(self.conn, self.clinic, 1, wid, "250", "2026-12-01")
        self.assertEqual(first, second)
        self.assertEqual(self.count("ward_rate_changes"), 1)
        self.assertEqual(BC.rate_on(self.conn, 1, wid, "2026-12-08"), 25000)
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'ward.rate_change' ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in log], ["new", "changed"])

    def test_a_day_that_is_not_a_real_day_is_refused_and_stores_nothing(self):
        wid = self.ward_with_rate("150")
        for bad in ("", None, "soon", "2026-13-01", "2026-02-30", "01/12/2026", "20261201", "2026-W50-1", "2026-12-1", " ", 5):
            self.assertIn("Give the day the rate starts", self.refused(BC.schedule_rate, self.conn, self.clinic, 1, wid, "200", bad), bad)

    def test_a_day_outside_the_years_the_clinic_could_use_is_refused(self):
        wid = self.ward_with_rate("150")
        for bad in ("1999-12-31", "2101-01-01"):
            self.assertIn("between 2000 and 2100", self.refused(BC.schedule_rate, self.conn, self.clinic, 1, wid, "200", bad))
        self.change(wid, "2000-01-01", "100")
        self.change(wid, "2100-12-31", "100")

    def test_a_rate_that_is_not_an_amount_is_refused_and_stores_nothing(self):
        wid = self.ward_with_rate("150")
        for bad in ("", "abc", "-5", "1e5", None):
            self.refused(BC.schedule_rate, self.conn, self.clinic, 1, wid, bad, "2026-12-01")

    def test_a_ward_of_another_clinic_or_a_missing_one_is_not_found(self):
        other = self.ward("Their ward", clinic=self.other)
        for wid in (other, 99999, None, "x"):
            self.assertIn("not found", self.refused(BC.schedule_rate, self.conn, self.clinic, 1, wid, "200", "2026-12-01"))

    def test_removing_a_rate_change_puts_the_earlier_rate_back(self):
        wid = self.ward_with_rate("150")
        cid = self.change(wid, "2026-12-01", "200")
        BC.remove_rate_change(self.conn, self.clinic, 1, cid)
        self.assertEqual(self.count("ward_rate_changes"), 0)
        self.assertEqual(BC.rate_on(self.conn, 1, wid, "2026-12-08"), 15000)

    def test_a_rate_change_of_another_clinic_or_a_missing_one_cannot_be_removed(self):
        wid = self.ward_with_rate("150")
        cid = self.change(wid, "2026-12-01", "200")
        for who, target in ((self.other, cid), (self.clinic, 99999), (self.clinic, None)):
            self.assertIn("not found", self.refused(BC.remove_rate_change, self.conn, who, 1, target) if False else self._remove_refused(who, target))
        self.assertEqual(self.count("ward_rate_changes"), 1)

    def _remove_refused(self, clinic, target):
        before = self.count("ward_rate_changes")
        with self.assertRaises(BC.BedChargeError) as cm:
            BC.remove_rate_change(self.conn, clinic, 1, target)
        self.assertEqual(self.count("ward_rate_changes"), before)
        return str(cm.exception)

    def test_the_audit_trail_says_what_happened_without_the_words_typed(self):
        wid = self.ward_with_rate("150")
        cid = self.change(wid, "2026-12-01", "200")
        BC.remove_rate_change(self.conn, self.clinic, 1, cid)
        rows = self.conn.execute("SELECT action, object_type, object_id, detail FROM audit_log WHERE action LIKE 'ward.rate%' ORDER BY id").fetchall()
        self.assertEqual([(r["action"], r["detail"]) for r in rows],
                         [("ward.rate", None), ("ward.rate_change", "new"), ("ward.rate_change_remove", None)])
        for r in rows[1:]:
            self.assertEqual((r["object_type"], r["object_id"]), ("ward", wid))


class Charging(Svc):
    def test_a_stay_is_charged_with_the_rate_in_force_on_the_day_it_ended(self):
        sid, _v, wid = self.finished_stay(hours=50)                       # ends 10 December
        self.change(wid, "2026-12-10", "200")
        BC.charge(self.conn, self.clinic, 1, sid)
        row = self.conn.execute("SELECT days, rate_p, amount_p FROM bed_stay_charges").fetchone()
        self.assertEqual((row["days"], row["rate_p"], row["amount_p"]), (2, 20000, 40000))
        self.assertEqual(self.conn.execute("SELECT fee_p FROM procedures").fetchone()[0], 40000)
        self.assertEqual(self.balance(), 40000)

    def test_a_rate_that_starts_after_the_stay_ended_does_not_apply(self):
        sid, _v, wid = self.finished_stay(hours=50)
        self.change(wid, "2026-12-11", "200")
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.conn.execute("SELECT rate_p FROM bed_stay_charges").fetchone()[0], 15000)

    def test_a_stay_that_began_before_a_change_is_charged_at_the_rate_on_the_day_it_ended(self):
        sid, _v, wid = self.finished_stay(hours=74)                       # 8 December to 11 December
        self.change(wid, "2026-12-09", "200")
        BC.charge(self.conn, self.clinic, 1, sid)
        row = self.conn.execute("SELECT days, rate_p, amount_p FROM bed_stay_charges").fetchone()
        self.assertEqual((row["days"], row["rate_p"], row["amount_p"]), (3, 20000, 60000))

    def test_a_late_charge_uses_the_old_rate_for_a_stay_that_ended_before_the_change(self):
        sid, _v, wid = self.finished_stay(hours=50)                       # ended 10 December
        self.change(wid, "2026-12-15", "200")                              # the new rate began after
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.conn.execute("SELECT amount_p FROM bed_stay_charges").fetchone()[0], 30000)

    def test_a_charge_already_made_never_changes_when_a_rate_is_added_changed_or_removed(self):
        sid, _v, wid = self.finished_stay(hours=50)
        pid = BC.charge(self.conn, self.clinic, 1, sid)
        cid = self.change(wid, "2026-12-01", "999")
        BC.schedule_rate(self.conn, self.clinic, 1, wid, "888", "2026-12-01")
        BC.remove_rate_change(self.conn, self.clinic, 1, cid)
        self.assertEqual(self.conn.execute("SELECT fee_p FROM procedures WHERE id = ?", (pid,)).fetchone()[0], 30000)
        self.assertEqual(self.conn.execute("SELECT rate_p, amount_p FROM bed_stay_charges").fetchone()[:], (15000, 30000))

    def test_a_ward_with_only_a_future_rate_cannot_be_charged_for_a_stay_that_ended_before_it(self):
        wid = self.ward("Only dated")
        sid, _v, _w = self.finished_stay(wid=wid, hours=50)
        self.change(wid, "2026-12-15", "200")
        self.assertIn("daily rate", self.refused(BC.charge, self.conn, self.clinic, 1, sid, table="bed_stay_charges"))
        self.assertEqual(self.count("procedures"), 0)

    def test_a_zero_rate_from_the_day_the_stay_ended_cannot_be_charged(self):
        sid, _v, wid = self.finished_stay(hours=50)
        self.change(wid, "2026-12-10", "0")
        self.assertIn("daily rate", self.refused(BC.charge, self.conn, self.clinic, 1, sid, table="bed_stay_charges"))

    def test_a_ward_with_only_a_dated_rate_is_charged_once_the_rate_has_started(self):
        wid = self.ward("Only dated")
        sid, _v, _w = self.finished_stay(wid=wid, hours=50)
        self.change(wid, "2026-12-01", "200")
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.conn.execute("SELECT rate_p FROM bed_stay_charges").fetchone()[0], 20000)

    def test_the_list_of_stays_to_charge_shows_the_rate_that_charging_would_use(self):
        sid, _v, wid = self.finished_stay(hours=50)
        self.change(wid, "2026-12-10", "200")
        rows = BC.unbilled(self.conn, self.clinic, 1)
        self.assertEqual([(r["stay_id"], r["days"], r["rate_p"], r["amount_p"]) for r in rows], [(sid, 2, 20000, 40000)])
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.conn.execute("SELECT amount_p FROM bed_stay_charges").fetchone()[0], 40000)

    def test_the_list_shows_no_amount_when_no_rate_has_started_by_the_day_the_stay_ended(self):
        wid = self.ward("Only dated")
        sid, _v, _w = self.finished_stay(wid=wid, hours=50)
        self.change(wid, "2026-12-15", "200")
        self.assertEqual([(r["stay_id"], r["rate_p"], r["amount_p"]) for r in BC.unbilled(self.conn, self.clinic, 1)], [(sid, None, None)])

    def test_a_zero_rate_from_a_date_is_listed_with_no_amount(self):
        sid, _v, wid = self.finished_stay(hours=50)
        self.change(wid, "2026-12-01", "0")
        self.assertEqual([(r["rate_p"], r["amount_p"]) for r in BC.unbilled(self.conn, self.clinic, 1)], [(None, None)])

    def test_a_voided_charge_is_charged_again_at_the_rate_in_force_then(self):
        sid, _v, wid = self.finished_stay(hours=50)
        BC.charge(self.conn, self.clinic, 1, sid)
        BC.void_charge(self.conn, self.clinic, 1, self.conn.execute("SELECT id FROM bed_stay_charges").fetchone()[0], "Wrong rate")
        self.change(wid, "2026-12-10", "200")
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT rate_p FROM bed_stay_charges ORDER BY id")], [15000, 20000])


class Records(Svc):
    def test_the_table_is_a_clinic_setting_and_not_a_patient_record(self):
        self.assertIn("ward_rate_changes", privacy.NOT_RECORDS)
        self.assertNotIn("ward_rate_changes", privacy.DIRECT)

    def test_the_table_carries_the_clinic_and_one_row_per_ward_and_day(self):
        wid = self.ward_with_rate("150")
        self.change(wid, "2026-12-01", "200")
        self.assertEqual(self.conn.execute("SELECT clinic_id FROM ward_rate_changes").fetchone()[0], 1)
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO ward_rate_changes(clinic_id, ward_id, effective_from, daily_rate_p) VALUES (1, ?, '2026-12-01', 1)", (wid,))
        self.conn.rollback()

    def test_the_database_refuses_a_negative_rate(self):
        wid = self.ward_with_rate("150")
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO ward_rate_changes(clinic_id, ward_id, effective_from, daily_rate_p) VALUES (1, ?, '2026-12-01', -1)", (wid,))
        self.conn.rollback()


class Pages(Base):
    sql = T82.Pages.sql
    stay_through_pages = T82.Pages.stay_through_pages

    def setUp(self):
        super().setUp()
        self.conn = self.db()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def ward_through_pages(self):
        mgr = self.login("mgr")
        self.post(mgr, "/wards/setup/ward", {"name": "Ward A", "kind": "general"})
        wid = self.sql("SELECT id FROM wards")[0]["id"]
        self.post(mgr, f"/wards/{wid}/rate", {"daily_rate": "150"})
        return mgr, wid

    def row(self, page, text):
        return re.search(r"<li[^>]*>(?:(?!</li>).)*?" + re.escape(text) + r"(?:(?!</li>).)*?</li>", page, re.S).group(0)

    def test_only_a_manager_may_change_the_rate_changes(self):
        _mgr, wid = self.ward_through_pages()
        for who in ("dent", "asst", "desk"):
            c = self.login(who)
            self.assertEqual(self.post(c, f"/wards/{wid}/rates", {"effective_from": "2026-12-01", "daily_rate": "200"}).status_code, 403, who)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM ward_rate_changes")[0]["n"], 0)

    def test_a_manager_adds_a_rate_change_and_sees_it_listed(self):
        mgr, wid = self.ward_through_pages()
        self.post(mgr, f"/wards/{wid}/rates", {"effective_from": "2026-12-01", "daily_rate": "200"})
        page = self.page(mgr, "/wards/setup")
        self.assertIn("Rate changes", page)
        self.assertIn("2026-12-01", page)
        self.assertEqual(self.sql("SELECT daily_rate_p FROM ward_rate_changes")[0]["daily_rate_p"], 20000)

    def test_a_refused_rate_change_shows_its_reason_and_stores_nothing(self):
        mgr, wid = self.ward_through_pages()
        page = self.post(mgr, f"/wards/{wid}/rates", {"effective_from": "soon", "daily_rate": "200"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the day the rate starts", page)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM ward_rate_changes")[0]["n"], 0)

    def test_a_ward_that_does_not_exist_or_belongs_to_another_clinic_is_a_404(self):
        _mgr, wid = self.ward_through_pages()
        self.assertEqual(self.post(self.login("mgr"), "/wards/99999/rates", {"effective_from": "2026-12-01", "daily_rate": "1"}).status_code, 404)
        self.assertEqual(self.post(self.login("mgr2"), f"/wards/{wid}/rates", {"effective_from": "2026-12-01", "daily_rate": "1"}).status_code, 404)

    def test_a_manager_removes_a_rate_change_and_another_clinic_cannot(self):
        mgr, wid = self.ward_through_pages()
        self.post(mgr, f"/wards/{wid}/rates", {"effective_from": "2026-12-01", "daily_rate": "200"})
        rid = self.sql("SELECT id FROM ward_rate_changes")[0]["id"]
        self.assertEqual(self.post(self.login("mgr2"), f"/wards/rates/{rid}/remove", {}).status_code, 404)
        self.assertEqual(self.post(self.login("dent"), f"/wards/rates/{rid}/remove", {}).status_code, 403)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM ward_rate_changes")[0]["n"], 1)
        self.post(mgr, f"/wards/rates/{rid}/remove", {})
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM ward_rate_changes")[0]["n"], 0)

    def test_the_setup_page_shows_the_rate_in_force_today_and_marks_one_that_has_not_started(self):
        mgr, wid = self.ward_through_pages()
        self.post(mgr, f"/wards/{wid}/rates", {"effective_from": "2001-01-01", "daily_rate": "210"})
        self.post(mgr, f"/wards/{wid}/rates", {"effective_from": "2099-01-01", "daily_rate": "880"})
        page = self.page(mgr, "/wards/setup")
        self.assertRegex(page, r"Rate today[^<]*:?\s*(?:<[^>]+>\s*)*210\.00")
        self.assertNotRegex(page, r"Rate today[^<]*:?\s*(?:<[^>]+>\s*)*880\.00")
        self.assertNotIn("Not yet", self.row(page, "2001-01-01"))
        self.assertIn("Not yet", self.row(page, "2099-01-01"))

    def test_the_charges_page_shows_the_rate_the_stay_would_be_charged_at(self):
        mgr, wid = self.ward_through_pages()
        wid, sid = self.stay_through_pages()                              # ended 3 December
        self.post(mgr, f"/wards/{wid}/rates", {"effective_from": "2026-12-03", "daily_rate": "200"})
        dent = self.login("dent")
        page = self.page(dent, "/wards/charges/1")
        self.assertIn("400.00", page)
        self.post(dent, f"/wards/charges/{sid}/charge", {})
        self.assertEqual(self.sql("SELECT rate_p FROM bed_stay_charges")[0]["rate_p"], 20000)
