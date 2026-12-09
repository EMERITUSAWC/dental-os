"""v0.82: bed charges. A ward has a daily rate. When a person has left a bed, the stay can be charged: it becomes finished work on the person's
account (so the balance, invoices and statements all see it) and is recorded against the stay so it is never charged twice.
The rules are tested on their own (service level) and then through the pages."""
import datetime
import unittest

from tests.test_v04 import Base
from tests import test_v81 as T81
from dental_os.services import bedcharges as BC, billing, invoices, merge, money, privacy, treatment, wards as W

NOW = T81.NOW
H = datetime.timedelta


class Svc(T81.Service):
    def rate_p(self, text):
        return money.parse_money(text, self.clinic["currency"])

    def ward_with_rate(self, rate="150", name="Ward A"):
        wid = self.ward(name)
        BC.set_rate(self.conn, self.clinic, 1, wid, rate)
        return wid

    def finished_stay(self, pid=1, rate="150", hours=26, wid=None):
        """A person who was in a bed for the given hours, then left. Returns (stay id, visit id, ward id)."""
        wid = wid or self.ward_with_rate(rate)
        bid = W.add_bed(self.conn, self.clinic, 1, wid, f"B{self.count('beds') + 1}")
        vid = self.stay(pid)
        self.assign(vid, bid)
        W.release(self.conn, self.clinic, 1, vid, now=NOW + H(hours=hours))
        return self.stays(vid)[0]["id"], vid, wid

    def balance(self, pid=1):
        return billing.totals(self.conn, 1, pid)["balance"]


class Rates(Svc):
    def test_a_ward_rate_is_kept_in_minor_units(self):
        wid = self.ward_with_rate("150")
        self.assertEqual(BC.rate(self.conn, 1, wid), self.rate_p("150"))
        self.assertEqual(self.count("ward_rates"), 1)

    def test_a_ward_without_a_rate_has_none(self):
        self.assertIsNone(BC.rate(self.conn, 1, self.ward()))

    def test_changing_a_rate_keeps_one_row_per_ward(self):
        wid = self.ward_with_rate("150")
        BC.set_rate(self.conn, self.clinic, 1, wid, "200.50")
        self.assertEqual(self.count("ward_rates"), 1)
        self.assertEqual(BC.rate(self.conn, 1, wid), self.rate_p("200.50"))

    def test_a_rate_can_be_zero_to_mean_no_charge(self):
        wid = self.ward_with_rate("0")
        self.assertEqual(BC.rate(self.conn, 1, wid), 0)

    def test_a_rate_that_is_not_an_amount_is_refused_and_stores_nothing(self):
        wid = self.ward()
        for bad in ("", "abc", "-5", "1e5", None):
            self.refused("ward_rates", BC.set_rate, self.conn, self.clinic, 1, wid, bad)

    def test_a_ward_of_another_clinic_or_a_missing_one_is_not_found(self):
        other = self.ward("Their ward", clinic=self.other)
        self.assertIn("not found", self.refused("ward_rates", BC.set_rate, self.conn, self.clinic, 1, other, "100"))
        self.assertIn("not found", self.refused("ward_rates", BC.set_rate, self.conn, self.clinic, 1, 99999, "100"))
        self.assertIsNone(BC.rate(self.conn, 1, other))

    def test_the_database_refuses_a_negative_rate_and_a_second_row_for_a_ward(self):
        wid = self.ward_with_rate("150")
        self.conn.commit()
        for sql in ("INSERT INTO ward_rates(clinic_id, ward_id, daily_rate_p) VALUES (1, %d, 5)" % wid,
                    "UPDATE ward_rates SET daily_rate_p = -1"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()


class Counting(Svc):
    def test_bed_days_are_the_midnights_between_going_in_and_leaving_with_a_minimum_of_one(self):
        cases = [("2026-12-08 10:00", "2026-12-08 10:00", 1), ("2026-12-08 10:00", "2026-12-08 23:59", 1),
                 ("2026-12-08 10:00", "2026-12-09 09:00", 1), ("2026-12-08 10:00", "2026-12-09 11:00", 1),
                 ("2026-12-08 10:00", "2026-12-10 08:00", 2), ("2026-12-08 23:30", "2026-12-11 00:10", 3),
                 ("2026-12-31 20:00", "2027-01-02 07:00", 2)]
        for start, end, days in cases:
            self.assertEqual(BC.bed_days(start, end), days, (start, end))


class Charging(Svc):
    def test_a_finished_stay_becomes_work_done_on_the_persons_account(self):
        sid, vid, wid = self.finished_stay(hours=50)                     # 8 Dec 10:00 to 10 Dec 12:00: two midnights
        before = self.balance()
        pid = BC.charge(self.conn, self.clinic, 1, sid)
        proc = self.conn.execute("SELECT * FROM procedures WHERE id = ?", (pid,)).fetchone()
        self.assertEqual((proc["patient_id"], proc["status"], proc["fee_p"], proc["clinic_id"]), (1, "done", 2 * self.rate_p("150"), 1))
        self.assertEqual(proc["done_on"], "2026-12-10")
        self.assertEqual(self.balance(), before + 2 * self.rate_p("150"))

    def test_the_charge_is_recorded_against_the_stay_with_its_days_and_rate(self):
        sid, _v, _w = self.finished_stay(hours=50)
        pid = BC.charge(self.conn, self.clinic, 1, sid)
        row = self.conn.execute("SELECT * FROM bed_stay_charges").fetchone()
        self.assertEqual((row["clinic_id"], row["bed_stay_id"], row["procedure_id"], row["days"], row["rate_p"], row["amount_p"]),
                         (1, sid, pid, 2, self.rate_p("150"), 2 * self.rate_p("150")))

    def test_a_stay_still_going_on_cannot_be_charged(self):
        wid = self.ward_with_rate()
        vid = self.stay()
        self.assign(vid, W.add_bed(self.conn, self.clinic, 1, wid, "B1"))
        sid = self.stays(vid)[0]["id"]
        self.assertIn("still in the bed", self.refused("bed_stay_charges", BC.charge, self.conn, self.clinic, 1, sid))
        self.assertEqual(self.count("procedures"), 0)

    def test_a_ward_with_no_rate_or_a_zero_rate_cannot_be_charged(self):
        for rate in (None, "0"):
            wid = self.ward(f"W-{rate}")
            if rate is not None:
                BC.set_rate(self.conn, self.clinic, 1, wid, rate)
            sid, _v, _w = self.finished_stay(wid=wid, pid=1 if rate is None else 2)
            self.assertIn("daily rate", self.refused("bed_stay_charges", BC.charge, self.conn, self.clinic, 1, sid))
        self.assertEqual(self.count("procedures"), 0)

    def test_a_stay_cannot_be_charged_twice(self):
        sid, _v, _w = self.finished_stay()
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertIn("already charged", self.refused("bed_stay_charges", BC.charge, self.conn, self.clinic, 1, sid))
        self.assertEqual(self.count("procedures"), 1)

    def test_a_stay_of_another_clinic_or_a_missing_one_is_not_found(self):
        self.assertIn("not found", self.refused("bed_stay_charges", BC.charge, self.conn, self.clinic, 1, 99999))
        sid, _v, _w = self.finished_stay()
        self.assertIn("not found", self.refused("bed_stay_charges", BC.charge, self.conn, self.other, 1, sid))
        self.assertEqual(self.count("procedures"), 0)

    def test_changing_the_rate_later_does_not_change_a_charge_already_made(self):
        sid, _v, wid = self.finished_stay(hours=50)
        pid = BC.charge(self.conn, self.clinic, 1, sid)
        BC.set_rate(self.conn, self.clinic, 1, wid, "999")
        self.assertEqual(self.conn.execute("SELECT fee_p FROM procedures WHERE id = ?", (pid,)).fetchone()[0], 2 * self.rate_p("150"))
        self.assertEqual(self.conn.execute("SELECT rate_p FROM bed_stay_charges").fetchone()[0], self.rate_p("150"))

    def test_a_closed_period_refuses_the_charge_and_stores_nothing(self):
        sid, _v, _w = self.finished_stay(hours=50)
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to) VALUES (1, '2026-12-31')")
        self.assertIn("closed", self.refused("bed_stay_charges", BC.charge, self.conn, self.clinic, 1, sid).lower())
        self.assertEqual(self.count("procedures"), 0)

    def test_the_bed_day_code_is_made_once_and_is_not_offered_in_the_dental_pick_lists(self):
        wid = self.ward_with_rate("150")
        for pid in (1, 2):
            BC.charge(self.conn, self.clinic, 1, self.finished_stay(pid, wid=wid)[0])
        codes = self.conn.execute("SELECT * FROM procedure_codes WHERE code = 'BEDDAY'").fetchall()
        self.assertEqual([(c["clinic_id"], c["name"], c["category"], c["active"], c["fee_p"]) for c in codes], [(1, "Bed day", "Hospital", 0, 0)])

    def test_the_charge_can_go_on_an_invoice_and_the_stay_is_then_not_charged_again(self):
        sid, _v, _w = self.finished_stay(hours=50)
        pid = BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual([r["id"] for r in invoices.uninvoiced(self.conn, 1, 1)], [pid])
        inv = invoices.create(self.conn, self.clinic, 1, 1, [pid])
        self.assertEqual(invoices.get(self.conn, 1, inv)["total_p"], 2 * self.rate_p("150"))
        self.assertEqual(invoices.lines(self.conn, 1, inv)[0]["description"], "Bed day")

    def test_the_database_refuses_a_charge_whose_amount_is_not_days_times_rate(self):
        sid, _v, _w = self.finished_stay(hours=50)
        pid = BC.charge(self.conn, self.clinic, 1, sid)
        self.conn.commit()
        for sql in ("INSERT INTO bed_stay_charges(clinic_id, bed_stay_id, procedure_id, days, rate_p, amount_p) VALUES (1, %d, %d, 2, 100, 999)" % (sid, pid),
                    "INSERT INTO bed_stay_charges(clinic_id, bed_stay_id, procedure_id, days, rate_p, amount_p) VALUES (1, %d, %d, 0, 100, 0)" % (sid, pid),
                    "INSERT INTO bed_stay_charges(clinic_id, bed_stay_id, procedure_id, days, rate_p, amount_p) VALUES (1, %d, %d, 1, 0, 0)" % (sid, pid)):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertEqual(self.count("bed_stay_charges"), 1)


class Voiding(Svc):
    def test_voiding_a_charge_takes_the_money_off_the_account_and_lets_the_stay_be_charged_again(self):
        sid, _v, _w = self.finished_stay(hours=50)
        before = self.balance()
        BC.charge(self.conn, self.clinic, 1, sid)
        cid = self.conn.execute("SELECT id FROM bed_stay_charges").fetchone()[0]
        BC.void_charge(self.conn, self.clinic, 1, cid, "Wrong ward rate")
        self.assertEqual(self.balance(), before)
        self.assertEqual(self.conn.execute("SELECT status FROM procedures").fetchone()[0], "voided")
        self.assertEqual([s["stay_id"] for s in BC.unbilled(self.conn, self.clinic, 1)], [sid])
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.balance(), before + 2 * self.rate_p("150"))

    def test_a_reason_is_needed_and_a_charge_is_voided_only_once(self):
        sid, _v, _w = self.finished_stay()
        BC.charge(self.conn, self.clinic, 1, sid)
        cid = self.conn.execute("SELECT id FROM bed_stay_charges").fetchone()[0]
        for reason in ("", "  ", "x", None):
            with self.assertRaises(W.WardError) as cm:
                BC.void_charge(self.conn, self.clinic, 1, cid, reason)
            self.assertIn("why the charge is being voided", str(cm.exception))
        self.assertEqual(self.conn.execute("SELECT status FROM procedures").fetchone()[0], "done")
        BC.void_charge(self.conn, self.clinic, 1, cid, "Charged by mistake")
        with self.assertRaises(W.WardError):
            BC.void_charge(self.conn, self.clinic, 1, cid, "Again")

    def test_a_charge_of_another_clinic_is_not_found(self):
        sid, _v, _w = self.finished_stay()
        BC.charge(self.conn, self.clinic, 1, sid)
        cid = self.conn.execute("SELECT id FROM bed_stay_charges").fetchone()[0]
        with self.assertRaises(W.WardError):
            BC.void_charge(self.conn, self.other, 1, cid, "Not yours")
        self.assertEqual(self.conn.execute("SELECT status FROM procedures").fetchone()[0], "done")

    def test_voiding_the_work_on_the_treatment_screen_also_frees_the_stay_to_be_charged(self):
        sid, _v, _w = self.finished_stay()
        pid = BC.charge(self.conn, self.clinic, 1, sid)
        treatment.void(self.conn, 1, 1, pid, "Entered in error")
        self.assertEqual([s["stay_id"] for s in BC.unbilled(self.conn, self.clinic, 1)], [sid])
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.count("procedures", "status = 'done'"), 1)


class Listing(Svc):
    def test_unbilled_lists_only_finished_stays_not_yet_charged_for_that_person(self):
        s1, v1, wid = self.finished_stay(1, hours=50)
        self.finished_stay(2, wid=wid)                                      # someone else
        wid2 = self.ward_with_rate("100", "Ward B")
        bid = W.add_bed(self.conn, self.clinic, 1, wid2, "B1")
        self.assign(v1, bid)                                                # the same person goes into another bed and is still there: not listed
        rows = BC.unbilled(self.conn, self.clinic, 1)
        self.assertEqual([(r["stay_id"], r["days"], r["rate_p"], r["amount_p"]) for r in rows],
                         [(s1, 2, self.rate_p("150"), 2 * self.rate_p("150"))])
        BC.charge(self.conn, self.clinic, 1, s1)
        self.assertEqual(BC.unbilled(self.conn, self.clinic, 1), [])

    def test_a_stay_in_a_ward_with_no_rate_is_listed_with_no_amount(self):
        wid = self.ward("No rate ward")
        sid, _v, _w = self.finished_stay(wid=wid)
        rows = BC.unbilled(self.conn, self.clinic, 1)
        self.assertEqual([(r["stay_id"], r["amount_p"]) for r in rows], [(sid, None)])

    def test_a_stay_in_a_ward_with_a_zero_rate_is_listed_with_no_amount(self):
        sid, _v, _w = self.finished_stay(rate="0")
        self.assertEqual([(r["stay_id"], r["rate_p"], r["amount_p"]) for r in BC.unbilled(self.conn, self.clinic, 1)], [(sid, None, None)])

    def test_unbilled_never_shows_another_clinics_stays(self):
        self.finished_stay()
        self.assertEqual(BC.unbilled(self.conn, self.other, 1), [])

    def test_charges_never_shows_another_clinics_charges(self):
        sid, _v, _w = self.finished_stay()
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(len(BC.charges(self.conn, self.clinic, 1)), 1)
        self.assertEqual(list(BC.charges(self.conn, self.other, 1)), [])

    def test_charges_lists_what_was_charged_with_its_state(self):
        sid, _v, _w = self.finished_stay(hours=50)
        BC.charge(self.conn, self.clinic, 1, sid)
        rows = BC.charges(self.conn, self.clinic, 1)
        self.assertEqual([(r["days"], r["amount_p"], r["live"]) for r in rows], [(2, 2 * self.rate_p("150"), 1)])
        BC.void_charge(self.conn, self.clinic, 1, rows[0]["id"], "Wrong rate")
        self.assertEqual([r["live"] for r in BC.charges(self.conn, self.clinic, 1)], [0])


class Records(Svc):
    def test_the_audit_trail_says_what_happened_without_the_words_typed(self):
        sid, _v, wid = self.finished_stay(hours=50)
        BC.set_rate(self.conn, self.clinic, 1, wid, "175")
        BC.charge(self.conn, self.clinic, 1, sid)
        cid = self.conn.execute("SELECT id FROM bed_stay_charges").fetchone()[0]
        BC.void_charge(self.conn, self.clinic, 1, cid, "Secret reason words")
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action IN ('ward.rate', 'bed.charge', 'bed.charge_void') ORDER BY id").fetchall()
        self.assertEqual([r["action"] for r in rows], ["ward.rate", "ward.rate", "bed.charge", "bed.charge_void"])
        for r in rows:
            self.assertNotIn("Secret", r["detail"] or "")

    def test_charges_are_part_of_a_copy_of_the_record_through_their_stay_and_rates_are_not_patient_data(self):
        self.assertEqual(privacy.CHILD.get("bed_stay_charges"), ("bed_stay_id", "bed_stays"))
        self.assertIn("ward_rates", privacy.NOT_RECORDS)
        sid, _v, _w = self.finished_stay()
        BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(len(privacy.record_data(self.conn, 1, 1)["bed_stay_charges"]), 1)

    def test_merging_two_records_keeps_the_charge_with_the_moved_visit(self):
        sid, _v, _w = self.finished_stay(2, hours=50)
        BC.charge(self.conn, self.clinic, 1, sid)
        merge.merge(self.conn, self.clinic, 1, 1, 2, True)
        self.assertEqual(self.conn.execute("SELECT patient_id FROM procedures").fetchone()[0], 1)
        self.assertEqual(self.balance(1), 2 * self.rate_p("150"))


class Pages(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def stay_through_pages(self, rate="150"):
        """A ward with a rate; person 1 goes into a bed and leaves two days later. Returns (ward id, stay id)."""
        mgr, dent = self.login("mgr"), self.login("dent")
        self.post(mgr, "/wards/setup/ward", {"name": "Ward A", "kind": "general"})
        wid = self.sql("SELECT id FROM wards")[0]["id"]
        self.post(mgr, f"/wards/{wid}/beds", {"prefix": "B", "count": "1"})
        if rate is not None:
            self.post(mgr, f"/wards/{wid}/rate", {"daily_rate": rate})
        self.post(dent, "/patients/1/visits/arrive", {"visit_type": "inpatient", "triage_level": ""})
        vid = self.sql("SELECT id FROM visits")[0]["id"]
        self.post(dent, "/wards/assign", {"visit_id": vid, "bed_id": self.sql("SELECT id FROM beds")[0]["id"]})
        self.conn.execute("UPDATE bed_stays SET started_at = '2026-12-01 10:00', ended_at = '2026-12-03 12:00'")
        self.conn.commit()
        return wid, self.sql("SELECT id FROM bed_stays")[0]["id"]

    def test_a_manager_sets_a_ward_rate_through_the_page_and_the_setup_page_shows_it(self):
        mgr = self.login("mgr")
        self.post(mgr, "/wards/setup/ward", {"name": "Ward A", "kind": "general"})
        wid = self.sql("SELECT id FROM wards")[0]["id"]
        self.post(mgr, f"/wards/{wid}/rate", {"daily_rate": "150"})
        self.assertEqual(self.sql("SELECT daily_rate_p FROM ward_rates")[0]["daily_rate_p"], 15000)
        self.assertIn('value="150.00"', self.page(mgr, "/wards/setup"))

    def test_a_bad_rate_shows_its_reason_and_stores_nothing(self):
        mgr = self.login("mgr")
        self.post(mgr, "/wards/setup/ward", {"name": "Ward A", "kind": "general"})
        wid = self.sql("SELECT id FROM wards")[0]["id"]
        r = self.post(mgr, f"/wards/{wid}/rate", {"daily_rate": "lots"}, follow_redirects=True)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM ward_rates")[0]["n"], 0)
        self.assertIn(b"numbers", r.data.lower())

    def test_only_a_manager_may_set_a_rate_or_void_a_charge(self):
        wid, sid = self.stay_through_pages()
        self.post(self.login("dent"), f"/wards/charges/{sid}/charge", {})
        cid = self.sql("SELECT id FROM bed_stay_charges")[0]["id"]
        for user in ("dent", "desk"):
            c = self.login(user)
            self.assertEqual(self.post(c, f"/wards/{wid}/rate", {"daily_rate": "1"}).status_code, 403, user)
            self.assertEqual(self.post(c, f"/wards/charges/{cid}/void", {"reason": "nope nope"}).status_code, 403, user)
        self.assertEqual(self.sql("SELECT daily_rate_p FROM ward_rates")[0]["daily_rate_p"], 15000)
        self.assertEqual(self.sql("SELECT status FROM procedures")[0]["status"], "done")

    def test_clinical_staff_see_the_stays_to_charge_and_charge_one(self):
        _wid, sid = self.stay_through_pages()
        dent = self.login("dent")
        html = self.page(dent, "/wards/charges/1")
        self.assertIn("300.00", html)                                       # two days at 150.00
        self.post(dent, f"/wards/charges/{sid}/charge", {})
        self.assertEqual(self.sql("SELECT fee_p, status FROM procedures")[0]["fee_p"], 30000)
        html = self.page(dent, "/wards/charges/1")
        self.assertIn("300.00", html)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_stay_charges")[0]["n"], 1)
        self.post(dent, f"/wards/charges/{sid}/charge", {})                  # a second press charges nothing more
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_stay_charges")[0]["n"], 1)

    def test_a_manager_voids_a_charge_with_a_reason(self):
        _wid, sid = self.stay_through_pages()
        self.post(self.login("dent"), f"/wards/charges/{sid}/charge", {})
        cid = self.sql("SELECT id FROM bed_stay_charges")[0]["id"]
        mgr = self.login("mgr")
        self.post(mgr, f"/wards/charges/{cid}/void", {"reason": "x"})
        self.assertEqual(self.sql("SELECT status FROM procedures")[0]["status"], "done")
        self.post(mgr, f"/wards/charges/{cid}/void", {"reason": "Wrong ward rate"})
        self.assertEqual(self.sql("SELECT status FROM procedures")[0]["status"], "voided")

    def test_only_a_manager_is_offered_the_void_button(self):
        _wid, sid = self.stay_through_pages()
        self.post(self.login("dent"), f"/wards/charges/{sid}/charge", {})
        self.assertNotIn("/void", self.page(self.login("dent"), "/wards/charges/1"))
        self.assertIn("/void", self.page(self.login("mgr"), "/wards/charges/1"))

    def test_front_desk_cannot_open_or_use_the_charges_page(self):
        _wid, sid = self.stay_through_pages()
        desk = self.login("desk")
        self.assertEqual(desk.get("/wards/charges/1").status_code, 403)
        self.assertEqual(self.post(desk, f"/wards/charges/{sid}/charge", {}).status_code, 403)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM procedures")[0]["n"], 0)

    def test_a_person_or_stay_that_does_not_exist_is_a_404(self):
        self.stay_through_pages()
        dent = self.login("dent")
        self.assertEqual(dent.get("/wards/charges/99999").status_code, 404)
        self.assertEqual(self.post(dent, "/wards/charges/99999/charge", {}).status_code, 404)

    def test_a_ward_without_a_rate_shows_a_prompt_instead_of_an_amount(self):
        self.stay_through_pages(rate=None)
        html = self.page(self.login("dent"), "/wards/charges/1")
        self.assertIn("no daily rate", html.lower())
        self.assertNotIn('/charge"', html)                                  # and no button to charge it


if __name__ == "__main__":
    unittest.main()
