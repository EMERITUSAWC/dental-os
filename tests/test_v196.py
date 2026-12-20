"""v0.196: a rate for one bed. A ward has a daily rate, but a private room in a general ward, or a bed with a monitor, costs more. A manager
gives a bed its own rate that starts on a day. A stay is charged with the bed's rate in force on the day the stay ended; before the bed's first
day, or for a bed with none, the ward's rate is used as before. A rate that starts after a stay ended never touches it, so a late charge still
uses the old rate. Charges already made never change. The wards, beds and rates here are made up."""
import re

from tests import test_v81 as T81, test_v82 as T82
from tests.test_v04 import Base
from dental_os.services import bedcharges as BC, hospitalbill as HB, privacy, wards as W

NOW, H = T82.NOW, T82.H


class Svc(T82.Svc):
    def own(self, bid, on="2026-12-01", amount="400"):
        rid = BC.schedule_bed_rate(self.conn, self.clinic, 1, bid, amount, on)
        self.conn.commit()
        return rid

    def refused(self, fn, *a, table="bed_rate_changes", **kw):
        return super().refused(table, fn, *a, **kw)

    def two_beds(self, rate="150"):
        """A ward with a rate and two beds. Returns (ward id, bed one, bed two)."""
        wid = self.ward_with_rate(rate)
        return wid, W.add_bed(self.conn, self.clinic, 1, wid, "Room 1"), W.add_bed(self.conn, self.clinic, 1, wid, "Bay 2")

    def stay_in(self, bid, hours=50, pid=1):
        """A person in the bed for the given hours (from 8 December 10:00), then out. Returns the stay id."""
        vid = self.stay(pid)
        self.assign(vid, bid)
        W.release(self.conn, self.clinic, 1, vid, now=NOW + H(hours=hours))
        return self.stays(vid)[0]["id"]


class BedRateOn(Svc):
    def test_a_bed_with_no_own_rate_has_none(self):
        _w, a, _b = self.two_beds()
        self.assertIsNone(BC.bed_rate_on(self.conn, 1, a, "2026-12-08"))

    def test_an_own_rate_starts_on_its_day_and_not_before(self):
        _w, a, _b = self.two_beds()
        self.own(a, "2026-12-10", "400")
        self.assertEqual([BC.bed_rate_on(self.conn, 1, a, d) for d in ("2026-12-09", "2026-12-10", "2027-06-01")], [None, 40000, 40000])

    def test_the_latest_start_on_or_before_the_day_wins_whatever_order_they_were_saved_in(self):
        _w, a, _b = self.two_beds()
        self.own(a, "2026-12-20", "600")
        self.own(a, "2026-12-01", "400")
        self.own(a, "2026-12-10", "500")
        days = ("2026-11-30", "2026-12-01", "2026-12-09", "2026-12-10", "2026-12-19", "2026-12-20")
        self.assertEqual([BC.bed_rate_on(self.conn, 1, a, d) for d in days], [None, 40000, 40000, 50000, 50000, 60000])

    def test_a_zero_rate_is_a_real_rate_not_none(self):
        _w, a, _b = self.two_beds()
        self.own(a, "2026-12-01", "0")
        self.assertEqual(BC.bed_rate_on(self.conn, 1, a, "2026-12-08"), 0)

    def test_one_bed_never_borrows_another_beds_or_clinics_rate(self):
        _w, a, b = self.two_beds()
        self.own(a, "2026-12-01", "400")
        self.assertIsNone(BC.bed_rate_on(self.conn, 1, b, "2026-12-08"))
        self.assertIsNone(BC.bed_rate_on(self.conn, 2, a, "2026-12-08"))

    def test_a_day_with_a_time_after_it_is_read_as_the_day(self):
        _w, a, _b = self.two_beds()
        self.own(a, "2026-12-08", "400")
        self.assertEqual(BC.bed_rate_on(self.conn, 1, a, "2026-12-08 23:59"), 40000)


class StayRate(Svc):
    def test_a_bed_with_its_own_rate_uses_it_and_a_bed_without_uses_the_wards(self):
        wid, a, b = self.two_beds("150")
        self.own(a, "2026-12-01", "400")
        self.assertEqual(BC.stay_rate(self.conn, 1, a, wid, "2026-12-08"), 40000)
        self.assertEqual(BC.stay_rate(self.conn, 1, b, wid, "2026-12-08"), 15000)

    def test_before_the_beds_first_day_the_wards_rate_is_used(self):
        wid, a, _b = self.two_beds("150")
        self.own(a, "2026-12-10", "400")
        self.assertEqual([BC.stay_rate(self.conn, 1, a, wid, d) for d in ("2026-12-09", "2026-12-10")], [15000, 40000])

    def test_a_dated_ward_rate_still_applies_to_a_bed_with_no_rate_of_its_own(self):
        wid, a, b = self.two_beds("150")
        BC.schedule_rate(self.conn, self.clinic, 1, wid, "200", "2026-12-01")
        self.own(a, "2026-12-05", "400")
        self.assertEqual(BC.stay_rate(self.conn, 1, b, wid, "2026-12-08"), 20000)

    def test_the_wards_dated_rise_does_not_move_a_bed_that_has_its_own_rate(self):
        wid, a, _b = self.two_beds("150")
        self.own(a, "2026-12-01", "400")
        BC.schedule_rate(self.conn, self.clinic, 1, wid, "900", "2026-12-05")
        self.assertEqual(BC.stay_rate(self.conn, 1, a, wid, "2026-12-08"), 40000)

    def test_a_ward_with_no_rate_and_a_bed_with_one_gives_the_bed_its_rate_and_the_other_none(self):
        wid = self.ward("No rate")
        a, b = W.add_bed(self.conn, self.clinic, 1, wid, "Room 1"), W.add_bed(self.conn, self.clinic, 1, wid, "Bay 2")
        self.own(a, "2026-12-01", "400")
        self.assertEqual(BC.stay_rate(self.conn, 1, a, wid, "2026-12-08"), 40000)
        self.assertIsNone(BC.stay_rate(self.conn, 1, b, wid, "2026-12-08"))


class Scheduling(Svc):
    def test_a_rate_is_saved_with_its_day_and_listed_with_the_ward_and_bed(self):
        _w, a, b = self.two_beds()
        self.own(b, "2026-12-20", "300")
        self.own(a, "2026-12-01", "400")
        rows = BC.bed_rate_changes(self.conn, 1)
        self.assertEqual([(r["ward"], r["bed"], r["effective_from"], r["daily_rate_p"]) for r in rows],
                         [("Ward A", "Bay 2", "2026-12-20", 30000), ("Ward A", "Room 1", "2026-12-01", 40000)])
        self.assertEqual(BC.bed_rate_changes(self.conn, 2), [])

    def test_the_list_is_in_order_of_ward_then_bed_then_day(self):
        _w, a, b = self.two_beds()
        self.own(a, "2026-12-05", "450")
        self.own(b, "2026-12-03", "300")
        self.own(a, "2026-12-01", "400")
        got = [(r["bed"], r["effective_from"]) for r in BC.bed_rate_changes(self.conn, 1)]
        self.assertEqual(got, [("Bay 2", "2026-12-03"), ("Room 1", "2026-12-01"), ("Room 1", "2026-12-05")])

    def test_the_list_can_be_limited_to_one_bed(self):
        _w, a, b = self.two_beds()
        self.own(a, "2026-12-01", "400")
        self.own(b, "2026-12-02", "300")
        self.assertEqual([r["bed"] for r in BC.bed_rate_changes(self.conn, 1, b)], ["Bay 2"])

    def test_the_same_day_again_changes_the_rate_and_does_not_add_a_second_row(self):
        _w, a, _b = self.two_beds()
        first = self.own(a, "2026-12-01", "400")
        second = BC.schedule_bed_rate(self.conn, self.clinic, 1, a, "450", "2026-12-01")
        self.assertEqual(first, second)
        self.assertEqual(self.count("bed_rate_changes"), 1)
        self.assertEqual(BC.bed_rate_on(self.conn, 1, a, "2026-12-08"), 45000)
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'bed.rate_change' ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in log], ["new", "changed"])

    def test_a_day_that_is_not_a_real_day_is_refused_and_stores_nothing(self):
        _w, a, _b = self.two_beds()
        for bad in ("", None, "soon", "2026-13-01", "2026-02-30", "01/12/2026", "20261201", "2026-12-1", " ", 5):
            self.assertIn("Give the day the rate starts", self.refused(BC.schedule_bed_rate, self.conn, self.clinic, 1, a, "400", bad), bad)

    def test_a_day_outside_the_years_the_clinic_could_use_is_refused(self):
        _w, a, _b = self.two_beds()
        for bad in ("1999-12-31", "2101-01-01"):
            self.assertIn("between 2000 and 2100", self.refused(BC.schedule_bed_rate, self.conn, self.clinic, 1, a, "400", bad))
        self.own(a, "2000-01-01", "100")
        self.own(a, "2100-12-31", "100")

    def test_a_rate_that_is_not_an_amount_is_refused_and_stores_nothing(self):
        _w, a, _b = self.two_beds()
        for bad in ("", "abc", "-5", "1e5", None):
            self.refused(BC.schedule_bed_rate, self.conn, self.clinic, 1, a, bad, "2026-12-01")

    def test_a_bed_of_another_clinic_or_a_missing_one_is_not_found(self):
        wid = self.ward("Their ward", clinic=self.other)
        other = W.add_bed(self.conn, self.other, 1, wid, "X1")
        for bid in (other, 99999, None, "x"):
            self.assertIn("not found", self.refused(BC.schedule_bed_rate, self.conn, self.clinic, 1, bid, "400", "2026-12-01"))

    def test_removing_a_rate_puts_the_wards_rate_back(self):
        wid, a, _b = self.two_beds()
        rid = self.own(a, "2026-12-01", "400")
        BC.remove_bed_rate_change(self.conn, self.clinic, 1, rid)
        self.assertEqual(self.count("bed_rate_changes"), 0)
        self.assertEqual(BC.stay_rate(self.conn, 1, a, wid, "2026-12-08"), 15000)

    def test_a_rate_of_another_clinic_or_a_missing_one_cannot_be_removed(self):
        _w, a, _b = self.two_beds()
        rid = self.own(a, "2026-12-01", "400")
        for who, target in ((self.other, rid), (self.clinic, 99999), (self.clinic, None)):
            with self.assertRaises(BC.BedChargeError) as cm:
                BC.remove_bed_rate_change(self.conn, who, 1, target)
            self.assertIn("not found", str(cm.exception))
        self.assertEqual(self.count("bed_rate_changes"), 1)

    def test_the_audit_trail_says_what_happened_without_the_words_typed(self):
        _w, a, b = self.two_beds()
        self.own(b, "2026-12-01", "300")
        rid = self.own(a, "2026-12-01", "400")
        self.assertNotEqual(rid, a)  # so the audit line cannot name the rate's id and pass as the bed's
        BC.remove_bed_rate_change(self.conn, self.clinic, 1, rid)
        rows = self.conn.execute("SELECT action, object_type, object_id, detail FROM audit_log WHERE action LIKE 'bed.rate%' ORDER BY id").fetchall()
        self.assertEqual([(r["action"], r["detail"]) for r in rows], [("bed.rate_change", "new")] * 2 + [("bed.rate_change_remove", None)])
        self.assertEqual([(r["object_type"], r["object_id"]) for r in rows], [("bed", b), ("bed", a), ("bed", a)])


class Charging(Svc):
    def test_two_beds_in_one_ward_are_charged_at_their_own_rates(self):
        _w, a, b = self.two_beds("150")
        self.own(a, "2026-12-01", "400")
        sa, sb = self.stay_in(a, 50, 1), self.stay_in(b, 50, 2)
        BC.charge(self.conn, self.clinic, 1, sa)
        BC.charge(self.conn, self.clinic, 1, sb)
        got = {r["bed_stay_id"]: (r["days"], r["rate_p"], r["amount_p"]) for r in self.conn.execute("SELECT * FROM bed_stay_charges")}
        self.assertEqual(got, {sa: (2, 40000, 80000), sb: (2, 15000, 30000)})
        self.assertEqual(self.balance(1), 80000)

    def test_a_bed_rate_that_starts_after_the_stay_ended_does_not_apply(self):
        _w, a, _b = self.two_beds("150")
        self.own(a, "2026-12-11", "400")
        sid = self.stay_in(a, 50)                                          # ended 10 December
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.conn.execute("SELECT rate_p FROM bed_stay_charges").fetchone()[0], 15000)

    def test_a_late_charge_uses_the_old_rate_for_a_stay_that_ended_before_the_change(self):
        _w, a, _b = self.two_beds("150")
        sid = self.stay_in(a, 50)
        self.own(a, "2026-12-15", "400")                                    # the bed's own rate began after
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.conn.execute("SELECT amount_p FROM bed_stay_charges").fetchone()[0], 30000)

    def test_a_stay_that_began_before_a_beds_day_is_charged_at_the_rate_on_the_day_it_ended(self):
        _w, a, _b = self.two_beds("150")
        sid = self.stay_in(a, 74)                                          # 8 December to 11 December
        self.own(a, "2026-12-09", "400")
        BC.charge(self.conn, self.clinic, 1, sid)
        row = self.conn.execute("SELECT days, rate_p, amount_p FROM bed_stay_charges").fetchone()
        self.assertEqual((row["days"], row["rate_p"], row["amount_p"]), (3, 40000, 120000))

    def test_a_charge_already_made_never_changes_when_a_bed_rate_is_added_changed_or_removed(self):
        _w, a, _b = self.two_beds("150")
        sid = self.stay_in(a, 50)
        pid = BC.charge(self.conn, self.clinic, 1, sid)
        rid = self.own(a, "2026-12-01", "999")
        BC.schedule_bed_rate(self.conn, self.clinic, 1, a, "888", "2026-12-01")
        BC.remove_bed_rate_change(self.conn, self.clinic, 1, rid)
        self.assertEqual(self.conn.execute("SELECT fee_p FROM procedures WHERE id = ?", (pid,)).fetchone()[0], 30000)
        self.assertEqual(self.conn.execute("SELECT rate_p, amount_p FROM bed_stay_charges").fetchone()[:], (15000, 30000))

    def test_a_person_moved_between_beds_is_charged_for_each_stay_at_that_beds_rate(self):
        _w, a, b = self.two_beds("150")
        self.own(a, "2026-12-01", "400")
        vid = self.stay(1)
        self.assign(vid, a)
        W.move(self.conn, self.clinic, 1, vid, b, now=NOW + H(hours=26))
        W.release(self.conn, self.clinic, 1, vid, now=NOW + H(hours=52))
        first, second = [s["id"] for s in sorted(self.stays(vid), key=lambda s: s["started_at"])]
        BC.charge(self.conn, self.clinic, 1, first)
        BC.charge(self.conn, self.clinic, 1, second)
        got = {r["bed_stay_id"]: r["rate_p"] for r in self.conn.execute("SELECT * FROM bed_stay_charges")}
        self.assertEqual(got, {first: 40000, second: 15000})

    def test_a_bed_in_a_ward_with_no_rate_can_be_charged_by_its_own_rate(self):
        wid = self.ward("No rate")
        a = W.add_bed(self.conn, self.clinic, 1, wid, "Room 1")
        self.own(a, "2026-12-01", "400")
        sid = self.stay_in(a, 50)
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.conn.execute("SELECT rate_p FROM bed_stay_charges").fetchone()[0], 40000)

    def test_a_zero_rate_on_the_bed_cannot_be_charged_even_when_the_ward_has_a_rate(self):
        _w, a, _b = self.two_beds("150")
        self.own(a, "2026-12-01", "0")
        sid = self.stay_in(a, 50)
        self.assertIn("daily rate", self.refused(BC.charge, self.conn, self.clinic, 1, sid, table="bed_stay_charges"))
        self.assertEqual(self.count("procedures"), 0)

    def test_the_list_of_stays_to_charge_shows_the_rate_that_charging_would_use(self):
        _w, a, _b = self.two_beds("150")
        self.own(a, "2026-12-10", "400")
        sid = self.stay_in(a, 50)
        rows = BC.unbilled(self.conn, self.clinic, 1)
        self.assertEqual([(r["stay_id"], r["days"], r["rate_p"], r["amount_p"]) for r in rows], [(sid, 2, 40000, 80000)])
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.conn.execute("SELECT amount_p FROM bed_stay_charges").fetchone()[0], 80000)

    def test_the_list_shows_no_amount_for_a_zero_bed_rate(self):
        _w, a, _b = self.two_beds("150")
        self.own(a, "2026-12-01", "0")
        self.stay_in(a, 50)
        self.assertEqual([(r["rate_p"], r["amount_p"]) for r in BC.unbilled(self.conn, self.clinic, 1)], [(None, None)])

    def test_a_voided_charge_is_charged_again_at_the_rate_in_force_then(self):
        _w, a, _b = self.two_beds("150")
        sid = self.stay_in(a, 50)
        BC.charge(self.conn, self.clinic, 1, sid)
        BC.void_charge(self.conn, self.clinic, 1, self.conn.execute("SELECT id FROM bed_stay_charges").fetchone()[0], "Wrong bed")
        self.own(a, "2026-12-10", "400")
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT rate_p FROM bed_stay_charges ORDER BY id")], [15000, 40000])

    def test_charge_what_is_clear_uses_the_beds_rate(self):
        _w, a, _b = self.two_beds("150")
        self.own(a, "2026-12-01", "400")
        sid = self.stay_in(a, 50)
        out = HB.charge_clear(self.conn, self.clinic, 1, keep=True)
        self.assertIn(sid, [c["id"] for c in out["charged"] if c["kind"] == "stay"])
        self.assertEqual(self.conn.execute("SELECT rate_p FROM bed_stay_charges").fetchone()[0], 40000)


class Records(Svc):
    def test_the_table_is_a_clinic_setting_and_not_a_patient_record(self):
        self.assertIn("bed_rate_changes", privacy.NOT_RECORDS)
        self.assertNotIn("bed_rate_changes", privacy.DIRECT)

    def test_the_table_carries_the_clinic_and_one_row_per_bed_and_day(self):
        _w, a, _b = self.two_beds()
        self.own(a, "2026-12-01", "400")
        self.assertEqual(self.conn.execute("SELECT clinic_id, created_by FROM bed_rate_changes").fetchone()[:], (1, 1))
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO bed_rate_changes(clinic_id, bed_id, effective_from, daily_rate_p) VALUES (1, ?, '2026-12-01', 1)", (a,))
        self.conn.rollback()

    def test_the_database_refuses_a_negative_rate(self):
        _w, a, _b = self.two_beds()
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO bed_rate_changes(clinic_id, bed_id, effective_from, daily_rate_p) VALUES (1, ?, '2026-12-01', -1)", (a,))
        self.conn.rollback()


class Pages(Base):
    sql = T82.Pages.sql

    def setUp(self):
        super().setUp()
        self.conn = self.db()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def beds_through_pages(self, rate="150"):
        mgr = self.login("mgr")
        self.post(mgr, "/wards/setup/ward", {"name": "Ward A", "kind": "general"})
        wid = self.sql("SELECT id FROM wards")[0]["id"]
        self.post(mgr, f"/wards/{wid}/beds", {"prefix": "B", "count": "2"})
        if rate is not None:
            self.post(mgr, f"/wards/{wid}/rate", {"daily_rate": rate})
        return mgr, wid, [r["id"] for r in self.sql("SELECT id FROM beds ORDER BY id")]

    def test_only_a_manager_may_change_a_beds_rate(self):
        _mgr, _w, beds = self.beds_through_pages()
        for who in ("dent", "asst", "desk"):
            c = self.login(who)
            self.assertEqual(self.post(c, f"/wards/beds/{beds[0]}/rates", {"effective_from": "2026-12-01", "daily_rate": "400"}).status_code, 403, who)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_rate_changes")[0]["n"], 0)

    def test_a_manager_gives_a_bed_its_own_rate_and_sees_it_listed(self):
        mgr, _w, beds = self.beds_through_pages()
        self.post(mgr, f"/wards/beds/{beds[0]}/rates", {"effective_from": "2026-12-01", "daily_rate": "400"})
        page = self.page(mgr, "/wards/setup")
        self.assertIn("Own rate for this bed", page)
        self.assertIn("2026-12-01", page)
        self.assertEqual(self.sql("SELECT bed_id, daily_rate_p FROM bed_rate_changes")[0]["daily_rate_p"], 40000)

    def test_a_refused_rate_shows_its_reason_and_stores_nothing(self):
        mgr, _w, beds = self.beds_through_pages()
        page = self.post(mgr, f"/wards/beds/{beds[0]}/rates", {"effective_from": "soon", "daily_rate": "400"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the day the rate starts", page)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_rate_changes")[0]["n"], 0)

    def test_a_bed_that_does_not_exist_or_belongs_to_another_clinic_is_a_404(self):
        _mgr, _w, beds = self.beds_through_pages()
        self.assertEqual(self.post(self.login("mgr"), "/wards/beds/99999/rates", {"effective_from": "2026-12-01", "daily_rate": "1"}).status_code, 404)
        self.assertEqual(self.post(self.login("mgr2"), f"/wards/beds/{beds[0]}/rates", {"effective_from": "2026-12-01", "daily_rate": "1"}).status_code, 404)

    def test_a_manager_removes_a_rate_and_another_clinic_cannot(self):
        mgr, _w, beds = self.beds_through_pages()
        self.post(mgr, f"/wards/beds/{beds[0]}/rates", {"effective_from": "2026-12-01", "daily_rate": "400"})
        rid = self.sql("SELECT id FROM bed_rate_changes")[0]["id"]
        self.assertEqual(self.post(self.login("mgr2"), f"/wards/bed-rates/{rid}/remove", {}).status_code, 404)
        self.assertEqual(self.post(self.login("dent"), f"/wards/bed-rates/{rid}/remove", {}).status_code, 403)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_rate_changes")[0]["n"], 1)
        self.post(mgr, f"/wards/bed-rates/{rid}/remove", {})
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_rate_changes")[0]["n"], 0)

    def test_the_setup_page_shows_the_beds_rate_today_and_marks_one_that_has_not_started(self):
        mgr, _w, beds = self.beds_through_pages()
        self.post(mgr, f"/wards/beds/{beds[0]}/rates", {"effective_from": "2001-01-01", "daily_rate": "410"})
        self.post(mgr, f"/wards/beds/{beds[0]}/rates", {"effective_from": "2099-01-01", "daily_rate": "880"})
        page = self.page(mgr, "/wards/setup")
        self.assertRegex(page, r"Rate today for this bed[^<]*:?\s*(?:<[^>]+>\s*)*410\.00")
        self.assertNotRegex(page, r"Rate today for this bed[^<]*:?\s*(?:<[^>]+>\s*)*880\.00")
        self.assertRegex(page, r"2099-01-01:[^<]*880\.00[^<]*(?:<[^>]+>\s*)*Not yet")

    def test_a_rate_that_starts_today_is_in_force_and_not_marked_not_yet(self):
        from dental_os.services.timeutil import now_local
        mgr, _w, beds = self.beds_through_pages()
        tz = self.sql("SELECT timezone FROM clinics")[0]["timezone"]
        before = now_local(tz).date().isoformat()
        self.post(mgr, f"/wards/beds/{beds[0]}/rates", {"effective_from": before, "daily_rate": "410"})
        page = self.page(mgr, "/wards/setup")
        if now_local(tz).date().isoformat() != before:
            self.skipTest("the clinic's day changed during the test")
        self.assertRegex(page, r"Rate today for this bed[^<]*:?\s*(?:<[^>]+>\s*)*410\.00")
        self.assertNotIn("Not yet", page)

    def test_a_zero_rate_on_a_bed_is_shown_as_a_rate_and_not_as_the_wards(self):
        mgr, _w, beds = self.beds_through_pages()
        self.post(mgr, f"/wards/beds/{beds[0]}/rates", {"effective_from": "2001-01-01", "daily_rate": "0"})
        page = self.page(mgr, "/wards/setup")
        self.assertRegex(page, r"Rate today for this bed[^<]*:?\s*(?:<[^>]+>\s*)*0\.00")
        self.assertEqual(page.count("Uses the ward&#39;s rate"), 1)  # only the other bed

    def test_a_bed_with_no_own_rate_says_it_uses_the_wards(self):
        mgr, _w, _beds = self.beds_through_pages()
        self.assertIn("Uses the ward&#39;s rate", self.page(mgr, "/wards/setup"))

    def test_the_charges_page_and_the_charge_use_the_beds_rate(self):
        mgr, _w, beds = self.beds_through_pages()
        dent = self.login("dent")
        self.post(dent, "/patients/1/visits/arrive", {"visit_type": "inpatient", "triage_level": ""})
        vid = self.sql("SELECT id FROM visits")[0]["id"]
        self.post(dent, "/wards/assign", {"visit_id": vid, "bed_id": beds[0]})
        self.conn.execute("UPDATE bed_stays SET started_at = '2026-12-01 10:00', ended_at = '2026-12-03 12:00'")
        self.conn.commit()
        sid = self.sql("SELECT id FROM bed_stays")[0]["id"]
        self.post(mgr, f"/wards/beds/{beds[0]}/rates", {"effective_from": "2026-12-03", "daily_rate": "400"})
        self.assertIn("800.00", self.page(dent, "/wards/charges/1"))
        self.post(dent, f"/wards/charges/{sid}/charge", {})
        self.assertEqual(self.sql("SELECT rate_p FROM bed_stay_charges")[0]["rate_p"], 40000)
