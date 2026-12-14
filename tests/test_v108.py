"""v0.108: as needed (PRN) doses and "every so many hours" on the ward round. A medicine given as needed has no set times but the most doses in any
24 hours and the least time between doses; each dose records why it was given and is refused when too soon or over the limit. Set times can be made
from a first time and a number of hours. Service rules first, then the database rules and the pages."""
import datetime
import unittest

from tests.test_v106 import NOW, Svc, mins, stamp
from dental_os.services import medrounds as M, visits as V, wards as W


class Every(unittest.TestCase):
    def test_every_so_many_hours_from_a_first_time(self):
        self.assertEqual(M.times_every("08:00", 6), ["02:00", "08:00", "14:00", "20:00"])
        self.assertEqual(M.times_every("21:30", 8), ["05:30", "13:30", "21:30"])
        self.assertEqual(M.times_every("09:00", 24), ["09:00"])
        self.assertEqual(len(M.times_every("00:00", 4)), 6)

    def test_odd_hours_or_first_times_are_refused(self):
        for hours in (5, 0, 3, "6", None, True):
            with self.assertRaises(M.RoundError, msg=hours):
                M.times_every("08:00", hours)
        for first in ("8:00", "08:00 09:00", "", None):
            with self.assertRaises(M.RoundError, msg=first):
                M.times_every(first, 6)


class PrnSvc(Svc):
    def prn(self, pid=1, max_per_day=4, gap=240, controlled=False, at=None, now=0):
        oid = M.start(self.conn, self.clinic, self.user("dent"), pid, self.item(pid=pid, controlled=controlled), None, at=None if at is None else stamp(mins(at)),
                      now=mins(now), schedule="prn", max_per_day=max_per_day, min_gap_minutes=gap)
        self.conn.commit()
        return oid

    def give_prn(self, oid, now, reason="pain", at=None, user="asst", witness=None):
        did = M.give_prn(self.conn, self.clinic, self.user(user), oid, reason, at=None if at is None else stamp(mins(at)), witness_id=witness, now=mins(now))
        self.conn.commit()
        return did

    def try_prn(self, oid, now, reason="pain", at=None, user="asst", witness=None):
        return self.refused(M.give_prn, self.conn, self.clinic, self.user(user), oid, reason, at=at, witness_id=witness, now=mins(now))


class Starting(PrnSvc):
    def test_a_medicine_is_put_on_the_round_as_needed_with_its_limits(self):
        self.here()
        oid = self.prn(max_per_day=4, gap=240)
        r = self.sql("SELECT schedule, times, max_per_day, min_gap_minutes FROM ward_med_orders WHERE id = ?", oid)[0]
        self.assertEqual(tuple(r), ("prn", "", 4, 240))
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'wardmed.start'")[0][0], "as needed")

    def test_the_limits_are_checked(self):
        self.here()
        item = self.item()
        go = lambda **kw: self.refused(M.start, self.conn, self.clinic, self.user("dent"), 1, item, kw.pop("times", None), now=mins(0), **kw)
        self.assertEqual(go(schedule="prn", max_per_day=0, min_gap_minutes=60), "Give the most doses in 24 hours as a whole number from 1 to 24.")
        self.assertEqual(go(schedule="prn", max_per_day=25, min_gap_minutes=60), "Give the most doses in 24 hours as a whole number from 1 to 24.")
        self.assertEqual(go(schedule="prn", max_per_day="4", min_gap_minutes=60), "Give the most doses in 24 hours as a whole number from 1 to 24.")
        self.assertEqual(go(schedule="prn", max_per_day=4, min_gap_minutes=14), "Give the least time between doses, from 15 minutes to 24 hours.")
        self.assertEqual(go(schedule="prn", max_per_day=4, min_gap_minutes=1441), "Give the least time between doses, from 15 minutes to 24 hours.")
        self.assertEqual(go(schedule="prn", max_per_day=4, min_gap_minutes=None), "Give the least time between doses, from 15 minutes to 24 hours.")
        self.assertEqual(go(schedule="prn", max_per_day=4, min_gap_minutes=60, times="08:00"), "A medicine given as needed has no set times.")
        self.assertEqual(go(schedule="times", times="08:00", max_per_day=4), "A limit per day and a gap belong to a medicine given as needed.")
        self.assertEqual(go(schedule="sometimes", times="08:00"), "Pick set times or as needed.")
        M.start(self.conn, self.clinic, self.user("dent"), 1, item, None, now=mins(0), schedule="prn", max_per_day=24, min_gap_minutes=15)

    def test_the_edges_of_the_limits_are_allowed(self):
        self.here()
        a = self.prn(max_per_day=1, gap=1440)
        self.assertTrue(a)


class Giving(PrnSvc):
    def setUp(self):
        super().setUp()
        self.here()
        self.oid = self.prn(max_per_day=3, gap=240, at=-120)

    def test_a_dose_is_given_with_why(self):
        did = self.give_prn(self.oid, 30, reason="nausea")
        r = self.sql("SELECT outcome, reason, prn_reason, due_at, given_at, recorded_by FROM ward_med_doses WHERE id = ?", did)[0]
        self.assertEqual(tuple(r), ("given", "", "nausea", "2026-12-08 10:30", "2026-12-08 10:30", self.user("asst")["id"]))
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'wardmed.prn'")[0][0], "nausea")

    def test_why_must_come_from_the_list(self):
        for bad in ("", "boredom", None):
            self.assertEqual(self.try_prn(self.oid, 30, reason=bad), "Pick why the dose is given, from the list.")

    def test_too_soon_after_another_dose_either_side_is_refused(self):
        self.give_prn(self.oid, 60)                                                         # 11:00
        self.assertEqual(self.try_prn(self.oid, 299), "That is too soon after another dose of this medicine.")          # 14:59
        self.assertEqual(self.try_prn(self.oid, 400, at=stamp(mins(-119))), "That is too soon after another dose of this medicine.")  # 08:01, before it
        self.give_prn(self.oid, 300)                                                        # 15:00, exactly the gap

    def test_no_more_than_the_limit_in_any_24_hours(self):
        for n in (0, 240, 480):
            self.give_prn(self.oid, n)
        self.assertEqual(self.try_prn(self.oid, 720), "That would be more doses in 24 hours than allowed.")
        self.give_prn(self.oid, 24 * 60)                                                      # exactly 24 hours after the first is a new day

    def test_a_dose_written_up_late_cannot_break_the_limit_for_doses_after_it(self):
        for n in (240, 480, 720):
            self.give_prn(self.oid, n)
        self.assertEqual(self.try_prn(self.oid, 900, at=stamp(mins(0))), "That would be more doses in 24 hours than allowed.")

    def test_the_time_rules(self):
        self.assertEqual(self.try_prn(self.oid, 30, at=stamp(mins(31))), "The time cannot be in the future.")
        self.assertEqual(self.try_prn(self.oid, 30, at=stamp(mins(-121))), "The time cannot be before the medicine was put on the round.")
        self.assertEqual(self.try_prn(self.oid, 30, at="10:00"), "Give the time as 2026-12-31 14:30.")

    def test_a_struck_dose_no_longer_counts(self):
        did = self.give_prn(self.oid, 60)
        M.strike(self.conn, self.clinic, self.user("asst"), did, "wrong_person", now=mins(61))
        self.conn.commit()
        self.give_prn(self.oid, 70)

    def test_only_clinical_staff_and_only_on_an_active_prn_round(self):
        self.assertEqual(self.try_prn(self.oid, 30, user="desk"), "Only clinical staff can record a dose.")
        times = self.start(self.item(drug="Ibuprofen"))
        self.assertEqual(self.try_prn(times, 30), "This medicine has set times. Record the dose against its time.")
        self.assertEqual(self.refused(M.record, self.conn, self.clinic, self.user("asst"), self.oid, "2026-12-08 14:00", "given", now=mins(240)),
                         "This medicine is given as needed. Record it with Give a dose.")
        M.stop(self.conn, self.clinic, self.user("dent"), self.oid, "course_done", now=mins(10))
        self.conn.commit()
        self.assertEqual(self.try_prn(self.oid, 30), "That medicine is no longer on the round.")
        self.assertEqual(self.refused(M.give_prn, self.conn, self.other, self.user("mgr2"), self.oid, "pain", now=mins(30)), "That round was not found.")

    def test_a_controlled_medicine_given_as_needed_needs_a_witness(self):
        self.here(pid=4)
        oid = self.prn(pid=4, controlled=True)
        self.assertEqual(self.try_prn(oid, 30), "A controlled medicine needs a second member of the clinical staff to witness it.")
        self.assertEqual(self.try_prn(oid, 30, witness=self.user("asst")["id"]), "The witness must be someone else on the clinical staff.")
        did = self.give_prn(oid, 30, witness=self.user("dent")["id"])
        self.assertEqual(self.sql("SELECT witness_by FROM ward_med_doses WHERE id = ?", did)[0][0], self.user("dent")["id"])


class State(PrnSvc):
    def test_the_chart_says_how_many_in_24_hours_and_when_the_next_may_be_given(self):
        self.here()
        oid = self.prn(max_per_day=2, gap=240)
        p = M.chart(self.conn, self.clinic, 1, now=mins(0))["orders"][0]
        self.assertEqual((p["slots"], p["prn"]["given_24h"], p["prn"]["allowed"], p["prn"]["next_from"]), ([], 0, True, None))
        self.give_prn(oid, 0)
        p = M.chart(self.conn, self.clinic, 1, now=mins(10))["orders"][0]["prn"]
        self.assertEqual((p["given_24h"], p["last_given"], p["allowed"], p["next_from"]), (1, "2026-12-08 10:00", False, "2026-12-08 14:00"))
        self.give_prn(oid, 240)
        p = M.chart(self.conn, self.clinic, 1, now=mins(500))["orders"][0]["prn"]
        self.assertEqual((p["given_24h"], p["allowed"], p["next_from"]), (2, False, "2026-12-09 10:00"))      # the day's limit, not the gap
        p = M.chart(self.conn, self.clinic, 1, now=mins(24 * 60))["orders"][0]["prn"]
        self.assertEqual((p["given_24h"], p["allowed"]), (1, True))

    def test_the_round_list_shows_as_needed_medicines_apart(self):
        ward = W.add_ward(self.conn, self.clinic, 1, "Ward A", "general")
        bed = W.add_bed(self.conn, self.clinic, 1, ward, "A1")
        vid = self.here()
        W.assign(self.conn, self.clinic, 1, vid, bed, now=mins(-100))
        self.conn.commit()
        oid = self.prn()
        self.start(self.item(drug="Ibuprofen"), at=-120)
        self.give_prn(oid, 0)
        r = M.round_list(self.conn, self.clinic, now=mins(5))
        self.assertEqual([(x["medicine"], x["bed"], x["given_24h"], x["allowed"]) for x in r["prn"]], [("Amoxicillin", "A1", 1, False)])
        self.assertEqual({x["medicine"] for x in r["rows"]}, {"Ibuprofen"})


class DatabaseRules(PrnSvc):
    def bad(self, q, *a):
        with self.assertRaises(Exception):
            self.conn.execute(q, a)
        self.conn.rollback()

    def test_the_database_keeps_the_two_kinds_apart(self):
        self.here()
        prn = self.prn()
        times = self.start(self.item(drug="Ibuprofen"))
        did = self.give_prn(prn, 30)
        self.bad("UPDATE ward_med_orders SET times = '08:00' WHERE id = ?", prn)
        self.bad("UPDATE ward_med_orders SET max_per_day = NULL WHERE id = ?", prn)
        self.bad("UPDATE ward_med_orders SET max_per_day = 25 WHERE id = ?", prn)
        self.bad("UPDATE ward_med_orders SET min_gap_minutes = 10 WHERE id = ?", prn)
        self.bad("UPDATE ward_med_orders SET max_per_day = 4 WHERE id = ?", times)
        self.bad("UPDATE ward_med_orders SET schedule = 'often' WHERE id = ?", times)
        self.bad("UPDATE ward_med_doses SET prn_reason = 'boredom' WHERE id = ?", did)
        self.bad("UPDATE ward_med_doses SET outcome = 'held', reason = 'asleep' WHERE id = ?", did)


class Pages(PrnSvc):
    def now(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)

    def arrive(self):
        V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=self.now() - datetime.timedelta(hours=3))
        self.conn.commit()

    def test_a_dentist_starts_an_as_needed_medicine_and_an_assistant_gives_it(self):
        self.arrive()
        item = self.item()
        dent = self.login("dent")
        r = self.post(dent, "/ward-medicines/patient/1/start", {"item": str(item), "schedule": "prn", "times": "", "max_per_day": "4", "gap_hours": "6"},
                      follow_redirects=True)
        self.assertIn("The medicine is on the ward round.", r.get_data(as_text=True))
        oid, sched, gap = self.sql("SELECT id, schedule, min_gap_minutes FROM ward_med_orders")[0]
        self.assertEqual((sched, gap), ("prn", 360))
        asst = self.login("asst")
        self.assertIn("Give a dose", self.page(asst, "/ward-medicines/patient/1"))
        r = self.post(asst, f"/ward-medicines/round/{oid}/give", {"prn_reason": "fever", "witness": "", "at": ""}, follow_redirects=True)
        self.assertIn("The dose is recorded.", r.get_data(as_text=True))
        r = self.post(asst, f"/ward-medicines/round/{oid}/give", {"prn_reason": "fever"}, follow_redirects=True)
        self.assertIn("That is too soon after another dose of this medicine.", r.get_data(as_text=True))
        self.assertEqual(self.count("ward_med_doses"), 1)
        page = self.page(asst, "/ward-medicines")
        self.assertIn("As needed", page)

    def test_every_so_many_hours_from_the_page(self):
        self.arrive()
        item = self.item()
        dent = self.login("dent")
        self.post(dent, "/ward-medicines/patient/1/start", {"item": str(item), "schedule": "times", "times": "", "every": "8", "first": "06:00"})
        self.assertEqual(self.sql("SELECT times FROM ward_med_orders")[0][0], "06:00 14:00 22:00")
        r = self.post(dent, "/ward-medicines/patient/1/start", {"item": str(self.item(drug="Ibuprofen")), "schedule": "times", "every": "5", "first": "06:00"},
                      follow_redirects=True)
        self.assertIn("Pick every 4, 6, 8, 12 or 24 hours.", r.get_data(as_text=True))

    def test_bad_limits_from_the_page_are_refused(self):
        self.arrive()
        item = self.item()
        dent = self.login("dent")
        r = self.post(dent, "/ward-medicines/patient/1/start", {"item": str(item), "schedule": "prn", "max_per_day": "x", "gap_hours": "6"}, follow_redirects=True)
        self.assertIn("Give the most doses in 24 hours as a whole number from 1 to 24.", r.get_data(as_text=True))
        r = self.post(dent, "/ward-medicines/patient/1/start", {"item": str(item), "schedule": "prn", "max_per_day": "4", "gap_hours": "25"}, follow_redirects=True)
        self.assertIn("Give the least time between doses, from 15 minutes to 24 hours.", r.get_data(as_text=True))
        self.assertEqual(self.count("ward_med_orders"), 0)

    def test_front_desk_and_another_clinic_cannot_give(self):
        self.arrive()
        oid = M.start(self.conn, self.clinic, self.user("dent"), 1, self.item(), None, now=self.now(), schedule="prn", max_per_day=4, min_gap_minutes=60)
        self.conn.commit()
        self.assertEqual(self.post(self.login("desk"), f"/ward-medicines/round/{oid}/give", {"prn_reason": "pain"}).status_code, 403)
        self.assertEqual(self.post(self.login("mgr2"), f"/ward-medicines/round/{oid}/give", {"prn_reason": "pain"}).status_code, 404)
        self.assertEqual(self.count("ward_med_doses"), 0)


if __name__ == "__main__":
    unittest.main()
