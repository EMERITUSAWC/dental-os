"""v0.90: nursing. A person who is here (an inpatient, a day case or an emergency) has their observations recorded and scored with the National Early Warning
Score 2 (NEWS2), may have a response recorded when the score is not low, has nursing notes and a nursing care plan, and shows on a ward board that says who is
overdue for observations and who still needs a response. The scoring is tested on its own first, then the recording and the other rules at service level,
then the database rules, privacy, and the pages."""
import datetime
import unittest

from tests.test_v04 import Base
from dental_os.services import audit, merge, nursing as N, privacy, visits as V, wards as W

NOW = datetime.datetime(2026, 12, 8, 10, 0)
DAY = "2026-12-08"


def mins(n, base=NOW):
    return base + datetime.timedelta(minutes=n)


def stamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


TABLES = ("nursing_observations", "nursing_notes", "nursing_care_items", "audit_log")

BAD_FIELD = {
    "resp": "Give the breathing rate as a whole number from 1 to 80 breaths a minute.",
    "spo2": "Give the oxygen level as a whole number from 50 to 100.",
    "systolic": "Give the top blood pressure as a whole number from 40 to 300.",
    "diastolic": "Give the lower blood pressure as a whole number from 20 to 200, below the top number.",
    "pulse": "Give the pulse as a whole number from 20 to 300 beats a minute.",
    "consciousness": "Pick how awake the person is, from the list.",
    "temp_c": "Give the temperature in degrees Celsius with at most one decimal, from 30.0 to 45.0.",
    "pain": "Give the pain score as a whole number from 0 to 10.",
    "on_oxygen": "Say whether the person is on oxygen.",
    "spo2_scale": "Pick oxygen scale 1 or 2.",
}
NOT_HERE = "The person must be here, as an inpatient, a day case or an emergency."


class Scoring(unittest.TestCase):
    """The NEWS2 scoring on its own: no database, no clock."""

    BASE = dict(resp=16, spo2=97, on_oxygen=False, systolic=120, pulse=72, consciousness="alert", temp_tenths=368)

    def total(self, **over):
        v = dict(self.BASE)
        v.update(over)
        return N.news2(**v)[0]

    def edges(self, field, table, **fixed):
        for value, want in table.items():
            self.assertEqual(self.total(**{field: value}, **fixed), want, f"{field}={value}")

    def test_a_person_with_every_reading_normal_scores_nothing(self):
        self.assertEqual(N.news2(**self.BASE), (0, "low", {"resp": 0, "spo2": 0, "oxygen": 0, "systolic": 0, "pulse": 0, "consciousness": 0, "temperature": 0}))

    def test_breathing_rate_scores_at_each_edge(self):
        self.edges("resp", {1: 3, 8: 3, 9: 1, 11: 1, 12: 0, 20: 0, 21: 2, 24: 2, 25: 3, 80: 3})

    def test_oxygen_level_on_scale_one_scores_at_each_edge(self):
        self.edges("spo2", {50: 3, 91: 3, 92: 2, 93: 2, 94: 1, 95: 1, 96: 0, 100: 0})

    def test_being_on_oxygen_adds_two(self):
        self.assertEqual(self.total(on_oxygen=True), 2)
        self.assertEqual(N.news2(**dict(self.BASE, on_oxygen=True))[2]["oxygen"], 2)

    def test_top_blood_pressure_scores_at_each_edge(self):
        self.edges("systolic", {40: 3, 90: 3, 91: 2, 100: 2, 101: 1, 110: 1, 111: 0, 219: 0, 220: 3, 300: 3})

    def test_pulse_scores_at_each_edge(self):
        self.edges("pulse", {20: 3, 40: 3, 41: 1, 50: 1, 51: 0, 90: 0, 91: 1, 110: 1, 111: 2, 130: 2, 131: 3, 300: 3})

    def test_only_alert_scores_nothing_for_how_awake_the_person_is(self):
        self.edges("consciousness", {"alert": 0, "confusion": 3, "voice": 3, "pain": 3, "unresponsive": 3})

    def test_temperature_scores_at_each_edge(self):
        self.edges("temp_tenths", {300: 3, 350: 3, 351: 1, 360: 1, 361: 0, 380: 0, 381: 1, 390: 1, 391: 2, 450: 2})

    def test_oxygen_scale_two_on_air(self):
        self.edges("spo2", {50: 3, 83: 3, 84: 2, 85: 2, 86: 1, 87: 1, 88: 0, 92: 0, 93: 0, 97: 0, 100: 0}, spo2_scale=2)

    def test_oxygen_scale_two_on_oxygen_scores_the_oxygen_too(self):
        self.edges("spo2", {83: 3 + 2, 84: 2 + 2, 86: 1 + 2, 88: 0 + 2, 92: 0 + 2, 93: 1 + 2, 94: 1 + 2, 95: 2 + 2, 96: 2 + 2, 97: 3 + 2, 100: 3 + 2},
                   spo2_scale=2, on_oxygen=True)

    def test_a_single_red_score_is_low_to_medium_risk(self):
        total, level, parts = N.news2(**dict(self.BASE, temp_tenths=340))
        self.assertEqual((total, level, parts["temperature"]), (3, "low_medium", 3))
        self.assertEqual(N.news2(**dict(self.BASE, temp_tenths=340, pulse=95))[:2], (4, "low_medium"))

    def test_a_total_of_four_with_no_red_score_is_still_low(self):
        got = N.news2(**dict(self.BASE, resp=10, pulse=95, systolic=105, temp_tenths=385))
        self.assertEqual(got[:2], (4, "low"))

    def test_a_total_of_one_is_low(self):
        self.assertEqual(N.news2(**dict(self.BASE, pulse=95))[:2], (1, "low"))

    def test_a_total_of_five_or_six_is_medium_even_with_a_red_score_in_it(self):
        self.assertEqual(N.news2(**dict(self.BASE, resp=22, pulse=115, temp_tenths=385))[:2], (5, "medium"))        # 2 + 2 + 1, no red
        self.assertEqual(N.news2(**dict(self.BASE, consciousness="voice", resp=22))[:2], (5, "medium"))           # 3 + 2
        self.assertEqual(N.news2(**dict(self.BASE, consciousness="voice", resp=22, pulse=95))[:2], (6, "medium"))

    def test_a_total_of_seven_or_more_is_high(self):
        self.assertEqual(N.news2(**dict(self.BASE, consciousness="voice", resp=22, pulse=115, temp_tenths=385))[:2], (8, "high"))
        self.assertEqual(N.news2(**dict(self.BASE, consciousness="voice", resp=22, pulse=95, temp_tenths=385))[:2], (7, "high"))

    def test_the_worst_possible_set_scores_twenty(self):
        got = N.news2(resp=30, spo2=80, on_oxygen=True, systolic=80, pulse=140, consciousness="unresponsive", temp_tenths=400)
        self.assertEqual(got[:2], (3 + 3 + 2 + 3 + 3 + 3 + 2, "high"))

    def test_how_long_until_the_next_set_is_due(self):
        for score, level, minutes in ((0, "low", 720), (1, "low", 360), (4, "low", 360), (3, "low_medium", 60), (4, "low_medium", 60),
                                      (5, "medium", 60), (6, "medium", 60), (7, "high", 0), (20, "high", 0)):
            self.assertEqual(N.due_minutes(score, level), minutes, (score, level))


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Esi', 'Boateng', '+233200000011', '1985-03-03')")     # patient 4, adult
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="asst"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def here(self, pid=1, kind="inpatient", at=-120):
        """The person is here (a visit that is going on). Returns the visit id."""
        extra = {"triage_level": 3} if kind == "emergency" else {}
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at), **extra)
        self.conn.commit()
        return vid

    def obs(self, pid=1, at=None, now=0, user="asst", **kw):
        v = dict(resp=16, spo2=97, systolic=120, pulse=72, consciousness="alert", temp_c="36.8")
        v.update(kw)
        oid = N.record_observation(self.conn, self.clinic, self.user(user), pid, now=mins(now), at=None if at is None else stamp(mins(at)), **v)
        self.conn.commit()
        return oid

    def row(self, oid):
        return self.conn.execute("SELECT * FROM nursing_observations WHERE id = ?", (oid,)).fetchone()

    def refused(self, fn, *a, **kw):
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()] for t in TABLES}
        with self.assertRaises(N.NursingError) as cm:
            fn(*a, **kw)
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()] for t in TABLES}, snap,
                         "a refused request must store and change nothing")
        return str(cm.exception)

    def try_obs(self, pid=1, at=None, now=0, user="asst", **kw):
        v = dict(resp=16, spo2=97, systolic=120, pulse=72, consciousness="alert", temp_c="36.8")
        v.update(kw)
        return self.refused(N.record_observation, self.conn, self.clinic, self.user(user), pid, now=mins(now),
                            at=None if at is None else stamp(mins(at)), **v)


class Recording(Svc):
    def test_a_full_set_is_stored_with_its_score_and_the_visit(self):
        vid = self.here()
        oid = self.obs()
        r = self.row(oid)
        self.assertEqual((r["clinic_id"], r["patient_id"], r["visit_id"], r["taken_at"]), (1, 1, vid, "2026-12-08 10:00"))
        self.assertEqual((r["resp_rate"], r["spo2"], r["spo2_scale"], r["on_oxygen"], r["systolic"], r["diastolic"], r["pulse"]), (16, 97, 1, 0, 120, None, 72))
        self.assertEqual((r["consciousness"], r["temp_tenths"], r["pain_score"]), ("alert", 368, None))
        self.assertEqual((r["news_score"], r["news_level"], r["response"], r["responded_at"], r["void_reason"], r["voided_at"]), (0, "low", "", None, "", None))
        self.assertEqual(r["recorded_by"], self.user()["id"])

    def test_the_score_and_level_are_worked_out_and_kept(self):
        self.here()
        oid = self.obs(resp=25, temp_c="39.5", consciousness="voice", on_oxygen=True)
        r = self.row(oid)
        self.assertEqual((r["news_score"], r["news_level"], r["on_oxygen"]), (3 + 2 + 3 + 2, "high", 1))

    def test_oxygen_scale_two_is_used_when_chosen(self):
        self.here()
        oid = self.obs(spo2=89, spo2_scale=2)
        r = self.row(oid)
        self.assertEqual((r["spo2_scale"], r["news_score"]), (2, 0))
        self.assertEqual(self.row(self.obs(spo2=89, now=1))["news_score"], 3)                      # the same reading on scale one is a red score

    def test_the_lower_blood_pressure_and_pain_are_kept_when_given(self):
        self.here()
        r = self.row(self.obs(diastolic=80, pain=4))
        self.assertEqual((r["diastolic"], r["pain_score"]), (80, 4))
        r = self.row(self.obs(diastolic=20, pain=0, now=1))
        self.assertEqual((r["diastolic"], r["pain_score"]), (20, 0))

    def test_temperature_is_kept_in_tenths_of_a_degree(self):
        self.here()
        for given, tenths in (("37.2", 372), (37.2, 372), (37, 370), ("37", 370), (" 36.8 ", 368), ("30.0", 300), ("45.0", 450), ("38", 380)):
            self.assertEqual(self.row(self.obs(temp_c=given))["temp_tenths"], tenths, given)

    def test_the_audit_trail_says_what_happened_and_never_the_numbers(self):
        self.here()
        oid = self.obs(resp=25, spo2=90, systolic=85, pulse=140, temp_c="39.5", diastolic=55, pain=9)
        a = self.sql("SELECT * FROM audit_log WHERE action LIKE 'nursing.%'")
        self.assertEqual([(x["action"], x["object_type"], x["object_id"], x["detail"]) for x in a], [("nursing.observe", "nursing_observation", oid, "high")])

    def test_each_kind_of_visit_that_is_going_on_lets_observations_be_recorded(self):
        for kind in ("inpatient", "day_case", "emergency"):
            with self.subTest(kind=kind):
                for table in ("nursing_observations", "bed_stays", "visits"):
                    self.conn.execute(f"DELETE FROM {table}")
                self.conn.commit()
                self.here(kind=kind)
                self.assertTrue(self.obs())

    def test_an_outpatient_visit_does_not_qualify(self):
        self.here(kind="outpatient")
        self.assertEqual(self.try_obs(), NOT_HERE)

    def test_a_person_who_is_not_here_has_no_observations(self):
        self.assertEqual(self.try_obs(), NOT_HERE)                                                 # no visit at all
        V.plan(self.conn, self.clinic, 1, 1, "inpatient", stamp(mins(60)), now=mins(0))
        self.conn.commit()
        self.assertEqual(self.try_obs(), NOT_HERE)                                                 # only planned

    def test_a_visit_that_has_finished_does_not_qualify(self):
        vid = self.here()
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(-30))
        self.conn.commit()
        self.assertEqual(self.try_obs(), NOT_HERE)

    def test_the_latest_visit_that_is_going_on_is_used(self):
        old = self.here(kind="day_case", at=-180)
        new = self.here(kind="inpatient", at=-30)
        self.assertEqual(self.row(self.obs())["visit_id"], new)
        self.assertNotEqual(old, new)

    def test_a_person_under_sixteen_is_refused_because_the_score_is_for_adults(self):
        self.here(pid=2)
        self.assertEqual(self.try_obs(pid=2), "Early warning scores here are for adults. Observations for people under 16 are not supported yet.")

    def test_sixteen_is_old_enough_and_fifteen_is_not(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Teen', 'Sixteen', '+233200000011', '2010-12-08')")      # 16 today
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Teen', 'Fifteen', '+233200000011', '2010-12-09')")      # 15 until tomorrow
        self.conn.commit()
        sixteen, fifteen = self.conn.execute("SELECT id FROM patients WHERE last_name IN ('Sixteen','Fifteen') ORDER BY last_name").fetchall()[::-1]
        self.here(pid=fifteen[0])
        self.here(pid=sixteen[0])
        self.assertTrue(self.obs(pid=sixteen[0]))
        self.assertIn("under 16", self.try_obs(pid=fifteen[0]))

    def test_a_person_with_no_date_of_birth_is_allowed(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'No', 'Dob', '+233200000010')")
        self.conn.commit()
        pid = self.conn.execute("SELECT id FROM patients WHERE last_name = 'Dob'").fetchone()[0]
        self.here(pid=pid)
        self.assertTrue(self.obs(pid=pid))

    def test_an_anonymised_person_a_stranger_and_another_clinics_person_are_refused(self):
        self.here()
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.conn.commit()
        self.assertEqual(self.try_obs(), "That person has been anonymised.")
        for bad in (999, 3, "1", None, True, 1.0):
            self.assertEqual(self.try_obs(pid=bad), "That person was not found.", bad)

    def test_each_reading_is_checked(self):
        self.here()
        bad = {"resp": (0, 81, "16", 16.0, True, None, -1), "spo2": (49, 101, "97", 97.5, True, None), "systolic": (39, 301, "120", 120.5, True, None),
               "pulse": (19, 301, "72", 72.5, True, None), "consciousness": ("asleep", None, "ALERT", 1, ""),
               "temp_c": ("29.9", "45.1", "abc", "36.85", None, True, "", float("nan"), "inf", "-36.8", "1e1", 36.85, [], "NaN"),
               "diastolic": (19, 201, 120, 130, "70", True, 70.5), "pain": (-1, 11, "5", True, 5.5), "on_oxygen": ("yes", 1, None, 0, "True"),
               "spo2_scale": (3, "1", True, 0, None, 1.0)}
        for field, values in bad.items():
            for value in values:
                if field == "diastolic" and value in (120, 130):
                    self.assertEqual(self.try_obs(**{field: value}), BAD_FIELD[field], (field, value))
                    continue
                self.assertEqual(self.try_obs(**{field: value}), BAD_FIELD[field], (field, value))

    def test_the_edge_values_that_are_allowed_are_stored(self):
        self.here()
        for field, value in (("resp", 1), ("resp", 80), ("spo2", 50), ("spo2", 100), ("systolic", 40), ("systolic", 300), ("pulse", 20), ("pulse", 300),
                             ("pain", 0), ("pain", 10), ("diastolic", 20), ("diastolic", 119)):
            self.assertTrue(self.obs(**{field: value}), (field, value))

    def test_the_lower_pressure_must_be_below_the_top_one(self):
        self.here()
        self.assertEqual(self.try_obs(systolic=100, diastolic=100), BAD_FIELD["diastolic"])
        self.assertEqual(self.try_obs(systolic=100, diastolic=101), BAD_FIELD["diastolic"])
        self.assertTrue(self.obs(systolic=100, diastolic=99))

    def test_the_time_defaults_to_now_and_can_be_typed(self):
        self.here()
        self.assertEqual(self.row(self.obs(at=None))["taken_at"], "2026-12-08 10:00")
        self.assertEqual(self.row(self.obs(at=-30))["taken_at"], "2026-12-08 09:30")
        self.assertEqual(self.row(self.obs(at=0))["taken_at"], "2026-12-08 10:00")
        self.assertEqual(self.row(self.obs(at=-120))["taken_at"], "2026-12-08 08:00")                  # the minute the person arrived

    def test_a_blank_time_means_now_and_a_browser_time_with_a_t_is_accepted(self):
        self.here()
        oid = N.record_observation(self.conn, self.clinic, self.user(), 1, 16, 97, 120, 72, "alert", "36.8", at="", now=mins(0))
        self.assertEqual(self.row(oid)["taken_at"], "2026-12-08 10:00")
        oid = N.record_observation(self.conn, self.clinic, self.user(), 1, 16, 97, 120, 72, "alert", "36.8", at="2026-12-08T09:15", now=mins(0))
        self.assertEqual(self.row(oid)["taken_at"], "2026-12-08 09:15")

    def test_a_time_before_the_person_arrived_or_in_the_future_is_refused(self):
        self.here()
        self.assertEqual(self.try_obs(at=-121), "The time cannot be before the person arrived.")
        self.assertEqual(self.try_obs(at=1), "The time cannot be in the future.")

    def test_a_badly_typed_time_is_refused(self):
        self.here()
        for bad in ("yesterday", "2026-12-08 9:00", "2026-12-08 09:00:00", "08/12/2026 09:00", "2026-13-08 09:00", 5, "2026-12-08  09:00"):
            self.assertEqual(self.refused(N.record_observation, self.conn, self.clinic, self.user(), 1, 16, 97, 120, 72, "alert", "36.8", at=bad, now=mins(0)),
                             "Give the time as 2026-12-31 14:30.", bad)

    def test_the_seconds_of_now_are_left_out(self):
        self.here()
        oid = N.record_observation(self.conn, self.clinic, self.user(), 1, 16, 97, 120, 72, "alert", "36.8", now=NOW.replace(second=45))
        self.assertEqual(self.row(oid)["taken_at"], "2026-12-08 10:00")

    def test_the_user_who_recorded_the_set_is_kept(self):
        self.here()
        self.assertEqual(self.row(self.obs(user="dent"))["recorded_by"], self.user("dent")["id"])

    def test_two_sets_in_the_same_minute_are_both_kept(self):
        self.here()
        a, b = self.obs(), self.obs()
        self.assertNotEqual(a, b)
        self.assertEqual(self.count("nursing_observations"), 2)


class Striking(Svc):
    """A wrong observation or note is struck out with a reason and kept, never deleted."""

    def foreign_obs(self):
        mgr2 = self.user("mgr2")
        V.arrive(self.conn, self.other, mgr2["id"], 3, "inpatient", now=mins(-60))
        oid = N.record_observation(self.conn, self.other, mgr2, 3, 16, 97, 120, 72, "alert", "36.8", now=mins(0))
        self.conn.commit()
        return oid

    def test_the_person_who_recorded_a_set_can_strike_it_out_with_a_reason(self):
        self.here()
        oid = self.obs(pulse=130)
        N.strike_observation(self.conn, self.clinic, self.user(), oid, "wrong_value", now=mins(5))
        r = self.row(oid)
        self.assertEqual((r["void_reason"], r["voided_at"], r["voided_by"]), ("wrong_value", "2026-12-08 10:05", self.user()["id"]))
        self.assertEqual((r["pulse"], r["news_score"]), (130, 2), "the values are kept")
        self.assertEqual(self.count("nursing_observations"), 1)

    def test_an_assistant_cannot_strike_out_someone_elses_set_but_a_dentist_or_manager_can(self):
        self.here()
        oid = self.obs(user="dent")
        self.assertEqual(self.refused(N.strike_observation, self.conn, self.clinic, self.user("asst"), oid, "other", now=mins(1)),
                         "Only the person who recorded it, a dentist or a manager can strike it out.")
        N.strike_observation(self.conn, self.clinic, self.user("mgr"), oid, "other", now=mins(1))
        self.assertEqual(self.row(oid)["void_reason"], "other")
        oid = self.obs(user="asst", now=2)
        N.strike_observation(self.conn, self.clinic, self.user("dent"), oid, "duplicate", now=mins(3))
        self.assertEqual(self.row(oid)["void_reason"], "duplicate")

    def test_every_reason_in_the_list_works_and_others_are_refused(self):
        self.here()
        for code in N.STRIKE_REASONS:
            oid = self.obs()
            N.strike_observation(self.conn, self.clinic, self.user(), oid, code, now=mins(1))
            self.assertEqual(self.row(oid)["void_reason"], code)
        oid = self.obs()
        for bad in ("", None, "bored", 1, "WRONG_VALUE", ["other"]):
            self.assertEqual(self.refused(N.strike_observation, self.conn, self.clinic, self.user(), oid, bad, now=mins(1)), "Pick why it is struck out, from the list.", bad)
        self.assertEqual(list(N.STRIKE_REASONS), ["wrong_person", "wrong_value", "duplicate", "other"])

    def test_a_set_cannot_be_struck_out_twice(self):
        self.here()
        oid = self.obs()
        N.strike_observation(self.conn, self.clinic, self.user(), oid, "other", now=mins(1))
        self.assertEqual(self.refused(N.strike_observation, self.conn, self.clinic, self.user(), oid, "duplicate", now=mins(2)), "That observation is already struck out.")
        self.assertEqual(self.row(oid)["void_reason"], "other")

    def test_a_missing_or_foreign_set_is_not_found(self):
        self.here()
        foreign = self.foreign_obs()
        for bad in (999, foreign, "1", None, True, 1.0):
            self.assertEqual(self.refused(N.strike_observation, self.conn, self.clinic, self.user("mgr"), bad, "other", now=mins(1)), "That observation was not found.", bad)

    def test_the_audit_trail_holds_the_reason_code_only(self):
        self.here()
        oid = self.obs()
        N.strike_observation(self.conn, self.clinic, self.user(), oid, "wrong_person", now=mins(1))
        a = self.sql("SELECT * FROM audit_log WHERE action = 'nursing.strike_observation'")
        self.assertEqual([(x["object_type"], x["object_id"], x["detail"]) for x in a], [("nursing_observation", oid, "wrong_person")])

    def test_a_note_can_be_struck_out_by_its_writer_a_dentist_or_a_manager_only(self):
        self.here()
        nid = N.add_note(self.conn, self.clinic, self.user("dent"), 1, "general", "Rested well.", now=mins(0))
        self.assertEqual(self.refused(N.strike_note, self.conn, self.clinic, self.user("asst"), nid, "other", now=mins(1)),
                         "Only the person who recorded it, a dentist or a manager can strike it out.")
        N.strike_note(self.conn, self.clinic, self.user("dent"), nid, "wrong_person", now=mins(1))
        r = self.sql("SELECT * FROM nursing_notes")[0]
        self.assertEqual((r["void_reason"], r["voided_at"], r["voided_by"], r["body"]), ("wrong_person", "2026-12-08 10:01", self.user("dent")["id"], "Rested well."))
        nid2 = N.add_note(self.conn, self.clinic, self.user("asst"), 1, "general", "Ate lunch.", now=mins(2))
        N.strike_note(self.conn, self.clinic, self.user("mgr"), nid2, "duplicate", now=mins(3))
        self.assertEqual(self.sql("SELECT void_reason FROM nursing_notes WHERE id = ?", nid2)[0][0], "duplicate")

    def test_a_note_cannot_be_struck_out_twice_or_for_no_reason_or_when_missing(self):
        self.here()
        nid = N.add_note(self.conn, self.clinic, self.user(), 1, "general", "Ate lunch.", now=mins(0))
        for bad in ("", None, "bored"):
            self.assertEqual(self.refused(N.strike_note, self.conn, self.clinic, self.user(), nid, bad, now=mins(1)), "Pick why it is struck out, from the list.")
        for bad in (999, "1", None, True):
            self.assertEqual(self.refused(N.strike_note, self.conn, self.clinic, self.user("mgr"), bad, "other", now=mins(1)), "That note was not found.")
        N.strike_note(self.conn, self.clinic, self.user(), nid, "other", now=mins(1))
        self.assertEqual(self.refused(N.strike_note, self.conn, self.clinic, self.user(), nid, "other", now=mins(2)), "That note is already struck out.")
        a = self.sql("SELECT detail FROM audit_log WHERE action = 'nursing.strike_note'")
        self.assertEqual([x[0] for x in a], ["other"])


class Responding(Svc):
    """When the score is not low, the response given is recorded once."""

    def test_a_response_to_a_medium_score_is_recorded_with_its_time_and_user(self):
        self.here()
        oid = self.obs(resp=22, consciousness="voice")
        N.respond(self.conn, self.clinic, self.user("dent"), oid, "doctor", now=mins(7))
        r = self.row(oid)
        self.assertEqual((r["response"], r["responded_at"], r["responded_by"]), ("doctor", "2026-12-08 10:07", self.user("dent")["id"]))

    def test_a_low_to_medium_and_a_high_score_can_have_a_response_too(self):
        self.here()
        red = self.obs(temp_c="34.0")
        high = self.obs(resp=25, consciousness="pain", now=1, pulse=115)
        self.assertEqual((self.row(red)["news_level"], self.row(high)["news_level"]), ("low_medium", "high"))
        N.respond(self.conn, self.clinic, self.user(), red, "nurse_in_charge", now=mins(2))
        N.respond(self.conn, self.clinic, self.user(), high, "emergency_team", now=mins(2))
        self.assertEqual((self.row(red)["response"], self.row(high)["response"]), ("nurse_in_charge", "emergency_team"))

    def test_a_low_score_needs_no_response(self):
        self.here()
        oid = self.obs()
        self.assertEqual(self.refused(N.respond, self.conn, self.clinic, self.user(), oid, "doctor", now=mins(1)), "A low score needs no response.")

    def test_a_response_can_be_given_only_once(self):
        self.here()
        oid = self.obs(resp=22, consciousness="voice")
        N.respond(self.conn, self.clinic, self.user(), oid, "doctor", now=mins(1))
        self.assertEqual(self.refused(N.respond, self.conn, self.clinic, self.user(), oid, "emergency_team", now=mins(2)),
                         "A response is already recorded for that observation.")
        self.assertEqual(self.row(oid)["response"], "doctor")

    def test_every_response_in_the_list_works_and_others_are_refused(self):
        self.here()
        for code in N.RESPONSES:
            oid = self.obs(resp=22, consciousness="voice")
            N.respond(self.conn, self.clinic, self.user(), oid, code, now=mins(1))
            self.assertEqual(self.row(oid)["response"], code)
        oid = self.obs(resp=22, consciousness="voice")
        for bad in ("", None, "shrug", 1, "DOCTOR"):
            self.assertEqual(self.refused(N.respond, self.conn, self.clinic, self.user(), oid, bad, now=mins(1)), "Pick the response, from the list.", bad)
        self.assertEqual(list(N.RESPONSES), ["nurse_in_charge", "doctor", "urgent_review", "emergency_team"])

    def test_a_struck_out_set_needs_no_response(self):
        self.here()
        oid = self.obs(resp=22, consciousness="voice")
        N.strike_observation(self.conn, self.clinic, self.user(), oid, "other", now=mins(1))
        self.assertEqual(self.refused(N.respond, self.conn, self.clinic, self.user(), oid, "doctor", now=mins(2)), "That observation was struck out.")

    def test_a_missing_or_foreign_set_is_not_found(self):
        self.here()
        for bad in (999, "1", None, True, 1.0):
            self.assertEqual(self.refused(N.respond, self.conn, self.clinic, self.user(), bad, "doctor", now=mins(1)), "That observation was not found.", bad)

    def test_the_time_of_the_response_can_be_typed_but_not_before_the_set_or_in_the_future(self):
        self.here()
        oid = self.obs(resp=22, consciousness="voice", at=-30)
        self.assertEqual(self.refused(N.respond, self.conn, self.clinic, self.user(), oid, "doctor", at=stamp(mins(-31)), now=mins(0)),
                         "The time cannot be before the observation.")
        self.assertEqual(self.refused(N.respond, self.conn, self.clinic, self.user(), oid, "doctor", at=stamp(mins(1)), now=mins(0)),
                         "The time cannot be in the future.")
        self.assertEqual(self.refused(N.respond, self.conn, self.clinic, self.user(), oid, "doctor", at="soon", now=mins(0)), "Give the time as 2026-12-31 14:30.")
        N.respond(self.conn, self.clinic, self.user(), oid, "doctor", at=stamp(mins(-30)), now=mins(0))
        self.assertEqual(self.row(oid)["responded_at"], "2026-12-08 09:30")

    def test_the_audit_trail_holds_the_response_code_only(self):
        self.here()
        oid = self.obs(resp=22, consciousness="voice")
        N.respond(self.conn, self.clinic, self.user(), oid, "urgent_review", now=mins(1))
        a = self.sql("SELECT * FROM audit_log WHERE action = 'nursing.respond'")
        self.assertEqual([(x["object_type"], x["object_id"], x["detail"]) for x in a], [("nursing_observation", oid, "urgent_review")])


class Notes(Svc):
    def test_a_note_is_stored_with_its_kind_visit_time_and_writer(self):
        vid = self.here()
        nid = N.add_note(self.conn, self.clinic, self.user(), 1, "handover", "  Needs a drink at 14:00.  ", now=mins(0))
        r = self.sql("SELECT * FROM nursing_notes WHERE id = ?", nid)[0]
        self.assertEqual((r["clinic_id"], r["patient_id"], r["visit_id"], r["kind"], r["body"], r["noted_at"], r["recorded_by"]),
                         (1, 1, vid, "handover", "Needs a drink at 14:00.", "2026-12-08 10:00", self.user()["id"]))
        self.assertEqual((r["void_reason"], r["voided_at"]), ("", None))

    def test_the_words_are_kept_as_typed(self):
        self.here()
        text = "Said <b>hello</b> & waved. Café é\n2nd line"
        nid = N.add_note(self.conn, self.clinic, self.user(), 1, "general", text, now=mins(0))
        self.assertEqual(self.sql("SELECT body FROM nursing_notes WHERE id = ?", nid)[0][0], text)

    def test_every_kind_works_and_other_kinds_are_refused(self):
        self.here()
        for code in N.NOTE_KINDS:
            N.add_note(self.conn, self.clinic, self.user(), 1, code, "x", now=mins(0))
        self.assertEqual(self.count("nursing_notes"), len(N.NOTE_KINDS))
        for bad in ("", None, "diary", 1, "GENERAL"):
            self.assertEqual(self.refused(N.add_note, self.conn, self.clinic, self.user(), 1, bad, "x", now=mins(0)), "Pick the kind of note, from the list.", bad)
        self.assertEqual(list(N.NOTE_KINDS), ["general", "handover", "wound", "medicines", "family"])

    def test_a_note_needs_words_and_a_limit_of_a_thousand_characters(self):
        self.here()
        for bad in ("", "   ", "\n\t", None, 5, ["x"]):
            self.assertEqual(self.refused(N.add_note, self.conn, self.clinic, self.user(), 1, "general", bad, now=mins(0)), "Write the note.", bad)
        N.add_note(self.conn, self.clinic, self.user(), 1, "general", "x" * 1000, now=mins(0))
        self.assertEqual(self.refused(N.add_note, self.conn, self.clinic, self.user(), 1, "general", "x" * 1001, now=mins(0)), "Keep the note to 1000 characters or fewer.")

    def test_the_person_must_be_here_and_must_be_found(self):
        self.assertEqual(self.refused(N.add_note, self.conn, self.clinic, self.user(), 1, "general", "x", now=mins(0)), NOT_HERE)
        self.here()
        for bad in (999, 3, "1", None, True):
            self.assertEqual(self.refused(N.add_note, self.conn, self.clinic, self.user(), bad, "general", "x", now=mins(0)), "That person was not found.", bad)
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.assertEqual(self.refused(N.add_note, self.conn, self.clinic, self.user(), 1, "general", "x", now=mins(0)), "That person has been anonymised.")

    def test_a_child_may_have_notes_though_not_scored_observations(self):
        self.here(pid=2)
        self.assertTrue(N.add_note(self.conn, self.clinic, self.user(), 2, "family", "Mother stayed overnight.", now=mins(0)))

    def test_the_audit_trail_holds_the_kind_and_never_the_words(self):
        self.here()
        nid = N.add_note(self.conn, self.clinic, self.user(), 1, "wound", "Dressing changed, no smell.", now=mins(0))
        a = self.sql("SELECT * FROM audit_log WHERE action = 'nursing.note'")
        self.assertEqual([(x["object_type"], x["object_id"], x["detail"]) for x in a], [("nursing_note", nid, "wound")])


class CarePlan(Svc):
    def test_a_care_item_is_stored_as_active(self):
        vid = self.here()
        iid = N.add_care_item(self.conn, self.clinic, self.user(), 1, "pressure_care", "  Turn every two hours.  ", now=mins(0))
        r = self.sql("SELECT * FROM nursing_care_items WHERE id = ?", iid)[0]
        self.assertEqual((r["clinic_id"], r["patient_id"], r["visit_id"], r["need"], r["instruction"], r["status"], r["started_at"], r["started_by"]),
                         (1, 1, vid, "pressure_care", "Turn every two hours.", "active", "2026-12-08 10:00", self.user()["id"]))
        self.assertEqual((r["stopped_at"], r["stopped_by"]), (None, None))
        a = self.sql("SELECT * FROM audit_log WHERE action = 'nursing.care_add'")
        self.assertEqual([(x["object_id"], x["detail"]) for x in a], [(iid, "pressure_care")])

    def test_every_need_works_and_others_are_refused(self):
        self.here()
        for code in N.NEEDS:
            N.add_care_item(self.conn, self.clinic, self.user(), 1, code, "x", now=mins(0))
        self.assertEqual(self.count("nursing_care_items"), len(N.NEEDS))
        for bad in ("", None, "sleep", 1, "HYGIENE"):
            self.assertEqual(self.refused(N.add_care_item, self.conn, self.clinic, self.user(), 1, bad, "x", now=mins(0)), "Pick the need, from the list.", bad)
        self.assertEqual(list(N.NEEDS), ["hygiene", "mobility", "pressure_care", "falls_risk", "nutrition", "wound_care", "pain", "infection_control", "other"])

    def test_an_instruction_needs_words_and_a_limit_of_three_hundred_characters(self):
        self.here()
        for bad in ("", "  ", None, 5):
            self.assertEqual(self.refused(N.add_care_item, self.conn, self.clinic, self.user(), 1, "other", bad, now=mins(0)), "Write the instruction.", bad)
        N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "x" * 300, now=mins(0))
        self.assertEqual(self.refused(N.add_care_item, self.conn, self.clinic, self.user(), 1, "other", "x" * 301, now=mins(0)), "Keep the instruction to 300 characters or fewer.")

    def test_the_person_must_be_here_and_must_be_found(self):
        self.assertEqual(self.refused(N.add_care_item, self.conn, self.clinic, self.user(), 1, "other", "x", now=mins(0)), NOT_HERE)
        self.assertEqual(self.refused(N.add_care_item, self.conn, self.clinic, self.user(), 3, "other", "x", now=mins(0)), "That person was not found.")

    def test_an_item_can_be_stopped_once(self):
        self.here()
        iid = N.add_care_item(self.conn, self.clinic, self.user(), 1, "mobility", "Walk with a frame.", now=mins(0))
        N.stop_care_item(self.conn, self.clinic, self.user("dent"), iid, now=mins(30))
        r = self.sql("SELECT * FROM nursing_care_items WHERE id = ?", iid)[0]
        self.assertEqual((r["status"], r["stopped_at"], r["stopped_by"], r["instruction"]), ("stopped", "2026-12-08 10:30", self.user("dent")["id"], "Walk with a frame."))
        self.assertEqual(self.refused(N.stop_care_item, self.conn, self.clinic, self.user(), iid, now=mins(31)), "That care item is already stopped.")
        a = self.sql("SELECT * FROM audit_log WHERE action = 'nursing.care_stop'")
        self.assertEqual([(x["object_id"], x["detail"]) for x in a], [(iid, "mobility")])

    def test_an_item_stopped_with_an_earlier_clock_than_its_start_is_stopped_at_its_start(self):
        self.here()
        iid = N.add_care_item(self.conn, self.clinic, self.user(), 1, "mobility", "Walk with a frame.", now=mins(30))
        N.stop_care_item(self.conn, self.clinic, self.user(), iid, now=mins(10))
        r = self.sql("SELECT * FROM nursing_care_items WHERE id = ?", iid)[0]
        self.assertEqual((r["started_at"], r["stopped_at"]), ("2026-12-08 10:30", "2026-12-08 10:30"))

    def test_a_missing_item_is_not_found(self):
        self.here()
        for bad in (999, "1", None, True):
            self.assertEqual(self.refused(N.stop_care_item, self.conn, self.clinic, self.user(), bad, now=mins(0)), "That care item was not found.", bad)

    def test_finishing_the_visit_stops_its_items_at_the_time_the_person_left(self):
        vid = self.here()
        a = N.add_care_item(self.conn, self.clinic, self.user(), 1, "hygiene", "Help to wash.", now=mins(-100))
        b = N.add_care_item(self.conn, self.clinic, self.user(), 1, "nutrition", "Soft food.", now=mins(-90))
        N.stop_care_item(self.conn, self.clinic, self.user(), b, now=mins(-80))
        self.conn.commit()
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(-10))
        self.conn.commit()
        ra, rb = [self.sql("SELECT * FROM nursing_care_items WHERE id = ?", i)[0] for i in (a, b)]
        self.assertEqual((ra["status"], ra["stopped_at"], ra["stopped_by"]), ("stopped", "2026-12-08 09:50", None))
        self.assertEqual((rb["status"], rb["stopped_at"]), ("stopped", "2026-12-08 08:40"), "an item stopped earlier keeps its own time")

    def test_admitting_from_the_emergency_department_stops_the_emergency_visits_items_only(self):
        ed = self.here(kind="emergency", at=-120)
        item = N.add_care_item(self.conn, self.clinic, self.user(), 1, "pain", "Check pain hourly.", now=mins(-100))
        self.conn.commit()
        stay = V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=mins(-30))
        later = N.add_care_item(self.conn, self.clinic, self.user(), 1, "mobility", "Bed rest.", now=mins(-20))
        self.conn.commit()
        self.assertEqual(self.sql("SELECT status, stopped_at FROM nursing_care_items WHERE id = ?", item)[0][:], ("stopped", "2026-12-08 09:30"))
        self.assertEqual(self.sql("SELECT status, visit_id FROM nursing_care_items WHERE id = ?", later)[0][:], ("active", stay))

    def test_finishing_one_visit_leaves_the_items_of_another_visit_going(self):
        day = self.here(kind="day_case", at=-180)
        stay = self.here(kind="inpatient", at=-60)
        a = N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "x", now=mins(-170))
        self.conn.execute("UPDATE nursing_care_items SET visit_id = ? WHERE id = ?", (day, a))
        b = N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "y", now=mins(-50))
        self.conn.commit()
        V.finish(self.conn, self.clinic, 1, day, "home", now=mins(-5))
        self.conn.commit()
        self.assertEqual([r[0] for r in self.sql("SELECT status FROM nursing_care_items ORDER BY id")], ["stopped", "active"])
        self.assertEqual(self.sql("SELECT visit_id FROM nursing_care_items WHERE id = ?", b)[0][0], stay)

    def test_another_clinics_visit_is_never_touched(self):
        self.here()
        mgr2 = self.user("mgr2")
        theirs = V.arrive(self.conn, self.other, mgr2["id"], 3, "inpatient", now=mins(-60))
        item = N.add_care_item(self.conn, self.other, mgr2, 3, "other", "x", now=mins(0))
        self.conn.commit()
        N.end_visit(self.conn, 1, theirs, "2026-12-08 11:00")
        self.assertEqual(self.sql("SELECT status FROM nursing_care_items WHERE id = ?", item)[0][0], "active")


class ForPatient(Svc):
    def test_a_long_history_shows_the_newest_two_hundred_sets_and_the_latest_is_still_right(self):
        self.here(at=-2000)
        ids = [self.obs(at=-1500 + i, now=0) for i in range(205)]
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(0))
        self.assertEqual(len(d["observations"]), 200)
        self.assertEqual([o["id"] for o in d["observations"]][:2], [ids[-1], ids[-2]])
        self.assertEqual(d["observations"][-1]["id"], ids[5])                                 # the five oldest are left off the list
        self.assertEqual(d["latest"]["id"], ids[-1])

    def test_a_person_who_is_not_here_has_a_page_with_their_history_and_no_due_time(self):
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(0))
        self.assertEqual((d["here"], d["observations"], d["notes"], d["care_items"], d["latest"]), (None, [], [], [], None))
        self.assertEqual(d["due"]["state"], "not_here")

    def test_the_latest_set_is_the_one_taken_last_not_the_one_typed_last(self):
        self.here(at=-120)
        later = self.obs(at=-5, now=0)
        self.obs(at=-20, now=0)                                                               # typed afterwards, but taken earlier
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(0))
        self.assertEqual(d["latest"]["id"], later)
        self.assertEqual(d["due"]["due_at"], "2026-12-08 21:55")

    def test_notes_are_listed_newest_first(self):
        self.here()
        first = N.add_note(self.conn, self.clinic, self.user(), 1, "general", "First.", now=mins(-30))
        second = N.add_note(self.conn, self.clinic, self.user(), 1, "general", "Second.", now=mins(-10))
        self.conn.commit()
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(0))
        self.assertEqual([n["id"] for n in d["notes"]], [second, first])

    def test_the_current_visit_the_lists_and_the_latest_set_are_given(self):
        vid = self.here(at=-30)
        a = self.obs(at=-20, pulse=95)
        b = self.obs(at=-10)
        n = N.add_note(self.conn, self.clinic, self.user(), 1, "general", "Comfortable.", now=mins(0))
        c = N.add_care_item(self.conn, self.clinic, self.user(), 1, "hygiene", "Wash.", now=mins(0))
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(0))
        self.assertEqual(d["here"]["id"], vid)
        self.assertEqual([o["id"] for o in d["observations"]], [b, a], "newest first")
        self.assertEqual(d["latest"]["id"], b)
        self.assertEqual([x["id"] for x in d["notes"]], [n])
        self.assertEqual([x["id"] for x in d["care_items"]], [c])

    def test_the_names_of_who_recorded_things_are_given(self):
        self.here()
        self.obs(user="dent")
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(0))
        self.assertEqual(d["observations"][0]["recorded_name"], "Dent")

    def test_the_temperature_is_shown_in_degrees(self):
        self.here()
        self.obs(temp_c="38.4")
        self.assertEqual(N.for_patient(self.conn, self.clinic, 1, now=mins(0))["observations"][0]["temp_c"], "38.4")
        self.obs(temp_c="37", now=1)
        self.assertEqual(N.for_patient(self.conn, self.clinic, 1, now=mins(1))["observations"][0]["temp_c"], "37.0")

    def test_the_latest_set_is_by_the_time_taken_and_ignores_struck_out_sets(self):
        self.here()
        early = self.obs(at=-50, now=0)
        late = self.obs(at=-10, now=1)
        self.assertEqual(N.for_patient(self.conn, self.clinic, 1, now=mins(2))["latest"]["id"], late)
        N.strike_observation(self.conn, self.clinic, self.user(), late, "wrong_person", now=mins(3))
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(3))
        self.assertEqual(d["latest"]["id"], early)
        self.assertEqual(len(d["observations"]), 2, "a struck out set is still listed")
        self.assertTrue(d["observations"][0]["struck"])
        self.assertFalse(d["observations"][1]["struck"])

    def test_the_next_set_is_due_after_the_time_for_the_level(self):
        self.here(at=-120)
        self.obs(at=-30)
        due = N.for_patient(self.conn, self.clinic, 1, now=mins(0))["due"]
        self.assertEqual((due["state"], due["due_at"], due["minutes_over"], due["first"]), ("ok", "2026-12-08 21:30", 0, False))

    def test_a_set_that_is_late_is_overdue_by_the_minutes_past_its_due_time(self):
        self.here(at=-300)
        self.obs(at=-90, resp=22, consciousness="voice")                                      # medium: hourly, so due at 09:30
        due = N.for_patient(self.conn, self.clinic, 1, now=mins(0))["due"]
        self.assertEqual((due["state"], due["due_at"], due["minutes_over"]), ("overdue", "2026-12-08 09:30", 30))

    def test_exactly_on_the_due_minute_is_not_yet_overdue_and_a_minute_later_is(self):
        self.here(at=-300)
        self.obs(at=-60, resp=22, consciousness="voice")
        self.assertEqual(N.for_patient(self.conn, self.clinic, 1, now=mins(0))["due"]["state"], "ok")
        due = N.for_patient(self.conn, self.clinic, 1, now=mins(1))["due"]
        self.assertEqual((due["state"], due["minutes_over"]), ("overdue", 1))

    def test_before_the_first_set_one_is_due_an_hour_after_arrival(self):
        self.here(at=-30)
        due = N.for_patient(self.conn, self.clinic, 1, now=mins(0))["due"]
        self.assertEqual((due["state"], due["due_at"], due["minutes_over"], due["first"]), ("ok", "2026-12-08 10:30", 0, True))
        due = N.for_patient(self.conn, self.clinic, 1, now=mins(31))["due"]
        self.assertEqual((due["state"], due["minutes_over"], due["first"]), ("overdue", 1, True))

    def test_a_high_score_means_continuous_monitoring_and_is_never_overdue(self):
        self.here(at=-300)
        self.obs(at=-200, resp=25, consciousness="pain", pulse=115)
        due = N.for_patient(self.conn, self.clinic, 1, now=mins(0))["due"]
        self.assertEqual((due["state"], due["minutes_over"]), ("continuous", 0))

    def test_sets_from_an_earlier_visit_do_not_count_for_this_one(self):
        old = self.here(kind="day_case", at=-600)
        self.obs(at=-590)
        V.finish(self.conn, self.clinic, 1, old, "home", now=mins(-500))
        self.here(kind="inpatient", at=-30)
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(0))
        self.assertIsNone(d["latest"])
        self.assertEqual(len(d["observations"]), 1, "the old set is still in the history")
        self.assertTrue(d["due"]["first"])

    def test_history_is_kept_after_the_visit_ends(self):
        vid = self.here()
        self.obs()
        N.add_note(self.conn, self.clinic, self.user(), 1, "general", "x", now=mins(0))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(0))
        self.conn.commit()
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(1))
        self.assertEqual((d["here"], len(d["observations"]), len(d["notes"])), (None, 1, 1))

    def test_care_items_list_the_active_ones_first(self):
        self.here()
        a = N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "a", now=mins(-30))
        b = N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "b", now=mins(-20))
        c = N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "c", now=mins(-10))
        N.stop_care_item(self.conn, self.clinic, self.user(), a, now=mins(-5))
        self.assertEqual([x["id"] for x in N.for_patient(self.conn, self.clinic, 1, now=mins(0))["care_items"]], [b, c, a])

    def test_another_clinics_person_gives_nothing(self):
        self.assertEqual(N.for_patient(self.conn, self.clinic, 3, now=mins(0))["observations"], [])


class Board(Svc):
    def setUp(self):
        super().setUp()
        self.admin = self.user("mgr")
        self.wa = W.add_ward(self.conn, self.clinic, self.admin["id"], "Ward A", "general")
        self.wb = W.add_ward(self.conn, self.clinic, self.admin["id"], "Ward B", "surgical")
        self.a1 = W.add_bed(self.conn, self.clinic, self.admin["id"], self.wa, "A1")
        self.a2 = W.add_bed(self.conn, self.clinic, self.admin["id"], self.wa, "A2")
        self.b1 = W.add_bed(self.conn, self.clinic, self.admin["id"], self.wb, "B1")
        self.conn.commit()

    def bed(self, vid, bed, at=-100):
        W.assign(self.conn, self.clinic, self.admin["id"], vid, bed, now=mins(at))
        self.conn.commit()

    def board(self, ward=None, now=0):
        return N.board(self.conn, self.clinic, ward_id=ward, now=mins(now))

    def test_an_empty_ward_gives_an_empty_board_with_the_ward_list(self):
        b = self.board()
        self.assertEqual((b["rows"], b["counts"]), ([], {"beds": 0, "overdue": 0, "needs_response": 0, "high": 0}))
        self.assertEqual([w["name"] for w in b["wards"]], ["Ward A", "Ward B"])

    def test_a_person_in_a_bed_is_listed_with_their_place_and_visit(self):
        vid = self.here(at=-100)
        self.bed(vid, self.a1)
        row = self.board()["rows"][0]
        self.assertEqual((row["ward"], row["bed"], row["name"], row["patient_id"], row["visit_id"], row["visit_type"]), ("Ward A", "A1", "Ama Mensah", 1, vid, "inpatient"))
        self.assertEqual((row["latest"], row["state"], row["first"]), (None, "overdue", True))

    def test_the_board_and_the_ward_list_are_in_name_order_not_in_the_order_they_were_made(self):
        zed = W.add_ward(self.conn, self.clinic, self.admin["id"], "aaa Ward", "general")
        z9 = W.add_bed(self.conn, self.clinic, self.admin["id"], zed, "Z9")
        a0 = W.add_bed(self.conn, self.clinic, self.admin["id"], self.wa, "a0")             # made after A1 and A2
        self.conn.commit()
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Third', 'Person', '+233200000011', '1970-01-01')")
        self.conn.commit()
        third = self.conn.execute("SELECT id FROM patients WHERE last_name = 'Person'").fetchone()[0]
        self.bed(self.here(pid=1), self.a1)
        self.bed(self.here(pid=4), a0)
        self.bed(self.here(pid=third), z9)
        b = self.board()
        self.assertEqual([(r["ward"], r["bed"]) for r in b["rows"]], [("aaa Ward", "Z9"), ("Ward A", "a0"), ("Ward A", "A1")])
        self.assertEqual([w["name"] for w in b["wards"]], ["aaa Ward", "Ward A", "Ward B"])

    def test_a_finished_visit_is_not_on_the_board_even_if_a_stay_was_left_open(self):
        vid = self.here()
        self.bed(vid, self.a1)
        self.conn.execute("UPDATE visits SET status = 'finished', ended_at = ?, disposition = 'home' WHERE id = ?", (stamp(mins(-5)), vid))
        self.conn.commit()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM bed_stays WHERE ended_at IS NULL")[0][0], 1)
        self.assertEqual(self.board()["rows"], [])

    def test_a_person_who_is_here_without_a_bed_is_not_on_the_board(self):
        self.here()
        self.assertEqual(self.board()["rows"], [])

    def test_a_person_who_has_left_the_bed_or_the_visit_is_not_on_the_board(self):
        vid = self.here()
        self.bed(vid, self.a1)
        W.release(self.conn, self.clinic, 1, vid, now=mins(-10))
        self.conn.commit()
        self.assertEqual(self.board()["rows"], [])

    def test_the_latest_set_its_score_level_and_due_time_are_shown(self):
        vid = self.here()
        self.bed(vid, self.a1)
        self.obs(at=-30, pulse=95)
        row = self.board()["rows"][0]
        self.assertEqual((row["latest"]["news_score"], row["latest"]["news_level"], row["state"], row["due_at"], row["minutes_over"], row["first"]),
                         (1, "low", "ok", "2026-12-08 15:30", 0, False))

    def test_overdue_and_continuous_and_needing_a_response_are_counted(self):
        for pid, bed in ((1, self.a1), (4, self.a2)):
            self.bed(self.here(pid=pid), bed)
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Third', 'Person', '+233200000011', '1970-01-01')")
        self.conn.commit()
        third = self.conn.execute("SELECT id FROM patients WHERE last_name = 'Person'").fetchone()[0]
        self.bed(self.here(pid=third), self.b1)
        self.obs(pid=1, at=-90, resp=22, consciousness="voice")                  # medium, hourly: overdue, needs a response
        self.obs(pid=4, at=-10)                                                  # low: fine
        self.obs(pid=third, at=-5, resp=25, consciousness="pain", pulse=115)                # high: continuous, needs a response
        b = self.board()
        self.assertEqual(b["counts"], {"beds": 3, "overdue": 1, "needs_response": 2, "high": 1})
        by = {r["name"]: r for r in b["rows"]}
        self.assertEqual((by["Ama Mensah"]["state"], by["Ama Mensah"]["minutes_over"], by["Ama Mensah"]["needs_response"]), ("overdue", 30, True))
        self.assertEqual((by["Esi Boateng"]["state"], by["Esi Boateng"]["needs_response"]), ("ok", False))
        self.assertEqual((by["Third Person"]["state"], by["Third Person"]["needs_response"]), ("continuous", True))

    def test_a_response_clears_the_need_for_one(self):
        self.bed(self.here(), self.a1)
        oid = self.obs(at=-5, resp=22, consciousness="voice")
        self.assertTrue(self.board()["rows"][0]["needs_response"])
        N.respond(self.conn, self.clinic, self.user(), oid, "doctor", now=mins(0))
        self.assertFalse(self.board()["rows"][0]["needs_response"])
        self.assertEqual(self.board()["counts"]["needs_response"], 0)

    def test_a_later_low_set_means_no_response_is_needed(self):
        self.bed(self.here(), self.a1)
        self.obs(at=-20, resp=22, consciousness="voice")
        self.obs(at=-5)
        self.assertFalse(self.board()["rows"][0]["needs_response"])

    def test_a_struck_out_latest_set_falls_back_to_the_one_before(self):
        self.bed(self.here(), self.a1)
        first = self.obs(at=-20)
        second = self.obs(at=-5, resp=22, consciousness="voice")
        N.strike_observation(self.conn, self.clinic, self.user(), second, "wrong_value", now=mins(0))
        row = self.board()["rows"][0]
        self.assertEqual((row["latest"]["id"], row["needs_response"]), (first, False))

    def test_active_care_items_and_the_latest_handover_note_are_shown(self):
        self.bed(self.here(), self.a1)
        N.add_care_item(self.conn, self.clinic, self.user(), 1, "falls_risk", "Call bell in reach.", now=mins(-50))
        gone = N.add_care_item(self.conn, self.clinic, self.user(), 1, "hygiene", "Wash.", now=mins(-50))
        N.stop_care_item(self.conn, self.clinic, self.user(), gone, now=mins(-40))
        N.add_note(self.conn, self.clinic, self.user(), 1, "handover", "Old handover.", now=mins(-30))
        N.add_note(self.conn, self.clinic, self.user(), 1, "handover", "New handover.", now=mins(-20))
        N.add_note(self.conn, self.clinic, self.user(), 1, "general", "Not a handover.", now=mins(-10))
        struck = N.add_note(self.conn, self.clinic, self.user(), 1, "handover", "Struck handover.", now=mins(-5))
        N.strike_note(self.conn, self.clinic, self.user(), struck, "other", now=mins(-4))
        row = self.board()["rows"][0]
        self.assertEqual([(i["need"], i["instruction"]) for i in row["care_items"]], [("falls_risk", "Call bell in reach.")])
        self.assertEqual((row["handover"]["body"], row["handover"]["noted_at"]), ("New handover.", "2026-12-08 09:40"))

    def test_with_no_handover_note_there_is_none(self):
        self.bed(self.here(), self.a1)
        N.add_note(self.conn, self.clinic, self.user(), 1, "general", "x", now=mins(-5))
        self.assertIsNone(self.board()["rows"][0]["handover"])

    def test_rows_are_in_ward_then_bed_order(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Third', 'Person', '+233200000011', '1970-01-01')")
        self.conn.commit()
        third = self.conn.execute("SELECT id FROM patients WHERE last_name = 'Person'").fetchone()[0]
        self.bed(self.here(pid=third), self.b1)
        self.bed(self.here(pid=4), self.a2)
        self.bed(self.here(pid=1), self.a1)
        self.assertEqual([(r["ward"], r["bed"]) for r in self.board()["rows"]], [("Ward A", "A1"), ("Ward A", "A2"), ("Ward B", "B1")])

    def test_the_board_can_be_limited_to_one_ward(self):
        self.bed(self.here(pid=1), self.a1)
        self.bed(self.here(pid=4), self.b1)
        b = self.board(ward=self.wb)
        self.assertEqual([r["bed"] for r in b["rows"]], ["B1"])
        self.assertEqual((b["ward"]["name"], b["counts"]["beds"]), ("Ward B", 1))
        self.assertIsNone(self.board()["ward"])

    def test_an_unknown_or_foreign_ward_is_refused(self):
        foreign = W.add_ward(self.conn, self.other, self.user("mgr2")["id"], "Ward X", "general")
        self.conn.commit()
        for bad in (999, foreign, "1", True, 0):
            with self.assertRaises(N.NursingError) as cm:
                self.board(ward=bad)
            self.assertEqual(str(cm.exception), "That ward was not found.", bad)

    def test_another_clinics_beds_never_show(self):
        mgr2 = self.user("mgr2")
        ward = W.add_ward(self.conn, self.other, mgr2["id"], "Ward X", "general")
        bed = W.add_bed(self.conn, self.other, mgr2["id"], ward, "X1")
        vid = V.arrive(self.conn, self.other, mgr2["id"], 3, "inpatient", now=mins(-60))
        W.assign(self.conn, self.other, mgr2["id"], vid, bed, now=mins(-50))
        self.conn.commit()
        self.assertEqual(self.board()["rows"], [])
        self.assertEqual(len(N.board(self.conn, self.other, now=mins(0))["rows"]), 1)


class Report(Svc):
    def test_the_dates_are_checked(self):
        for bad in (("2026-12-31", "2026-12-01"), ("x", "2026-12-01"), ("2026-12-01", "2026-13-01"), (None, "2026-12-01"), ("2026-12-1", "2026-12-08")):
            with self.assertRaises(N.NursingError) as cm:
                N.report(self.conn, self.clinic, *bad)
            self.assertIn(str(cm.exception), ("Give both dates as 2026-12-31.", "The first date comes after the last."), bad)
        with self.assertRaises(N.NursingError) as cm:
            N.report(self.conn, self.clinic, "2025-12-01", "2026-12-31")
        self.assertEqual(str(cm.exception), "Pick a range of one year or less.")
        N.report(self.conn, self.clinic, "2026-01-01", "2026-12-31")                          # exactly 365 days is fine
        N.report(self.conn, self.clinic, "2026-01-01", "2027-01-01")                          # 366 days, both ends counted, is the most allowed
        with self.assertRaises(N.NursingError) as cm:
            N.report(self.conn, self.clinic, "2026-01-01", "2027-01-02")                      # 367 days is one too many
        self.assertEqual(str(cm.exception), "Pick a range of one year or less.")

    def test_an_empty_range_gives_zeros_and_no_averages(self):
        r = N.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["sets"], r["struck"], r["people"], r["notes"], r["care_added"], r["needing_response"], r["responded"]), (0, 0, 0, 0, 0, 0, 0))
        self.assertEqual((r["responded_pct"], r["avg_response_minutes"]), (None, None))
        self.assertEqual(r["by_level"], {"low": 0, "low_medium": 0, "medium": 0, "high": 0})
        self.assertEqual(r["by_response"], {"nurse_in_charge": 0, "doctor": 0, "urgent_review": 0, "emergency_team": 0})

    def test_sets_people_levels_and_responses_are_counted(self):
        self.here(pid=1, at=-600)
        self.here(pid=4, at=-600)
        self.obs(pid=1, at=-300)                                                              # low
        self.obs(pid=1, at=-200, temp_c="34.0")                                               # low to medium
        m1 = self.obs(pid=4, at=-100, resp=22, consciousness="voice")                         # medium
        m2 = self.obs(pid=4, at=-90, resp=22, consciousness="voice")                          # medium
        h = self.obs(pid=1, at=-80, resp=25, consciousness="pain", pulse=115)                            # high
        N.respond(self.conn, self.clinic, self.user(), m1, "doctor", at=stamp(mins(-90)), now=mins(0))          # 10 minutes
        N.respond(self.conn, self.clinic, self.user(), h, "emergency_team", at=stamp(mins(-70)), now=mins(0))   # 10 minutes
        N.respond(self.conn, self.clinic, self.user(), m2, "doctor", at=stamp(mins(-50)), now=mins(0))           # 40 minutes
        r = N.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["sets"], r["people"]), (5, 2))
        self.assertEqual(r["by_level"], {"low": 1, "low_medium": 1, "medium": 2, "high": 1})
        self.assertEqual((r["needing_response"], r["responded"], r["responded_pct"], r["avg_response_minutes"]), (4, 3, 75.0, 20.0))
        self.assertEqual(r["by_response"], {"nurse_in_charge": 0, "doctor": 2, "urgent_review": 0, "emergency_team": 1})

    def test_the_percentage_and_the_average_keep_one_decimal_place(self):
        self.here(pid=4, at=-600)
        a = self.obs(pid=4, at=-100, resp=22, consciousness="voice")
        b = self.obs(pid=4, at=-90, resp=22, consciousness="voice")
        self.obs(pid=4, at=-80, resp=22, consciousness="voice")                               # never answered
        N.respond(self.conn, self.clinic, self.user(), a, "doctor", at=stamp(mins(-90)), now=mins(0))             # 10 minutes
        N.respond(self.conn, self.clinic, self.user(), b, "doctor", at=stamp(mins(-75)), now=mins(0))             # 15 minutes
        r = N.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["needing_response"], r["responded"]), (3, 2))
        self.assertEqual((r["responded_pct"], r["avg_response_minutes"]), (66.7, 12.5))

    def test_struck_out_sets_are_counted_apart_and_not_in_the_figures(self):
        self.here()
        a = self.obs(at=-30, resp=22, consciousness="voice")
        self.obs(at=-20)
        N.strike_observation(self.conn, self.clinic, self.user(), a, "duplicate", now=mins(0))
        r = N.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["sets"], r["struck"], r["needing_response"], r["by_level"]["medium"]), (1, 1, 0, 0))

    def test_notes_and_care_items_are_counted_and_struck_notes_are_not(self):
        self.here()
        N.add_note(self.conn, self.clinic, self.user(), 1, "general", "a", now=mins(-30))
        gone = N.add_note(self.conn, self.clinic, self.user(), 1, "general", "b", now=mins(-20))
        N.strike_note(self.conn, self.clinic, self.user(), gone, "other", now=mins(-10))
        N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "x", now=mins(-30))
        r = N.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["notes"], r["care_added"]), (1, 1))

    def test_the_range_includes_both_days_and_leaves_others_out(self):
        self.here()
        for day in ("2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07"):
            self.conn.execute("""INSERT INTO nursing_observations(clinic_id, patient_id, visit_id, taken_at, resp_rate, spo2, systolic, pulse, consciousness,
                                 temp_tenths, news_score, news_level) VALUES (1, 1, 1, ?, 16, 97, 120, 72, 'alert', 368, 0, 'low')""", (day + " 12:00",))
        self.conn.commit()
        self.assertEqual(N.report(self.conn, self.clinic, "2026-12-05", "2026-12-06")["sets"], 2)
        self.assertEqual(N.report(self.conn, self.clinic, "2026-12-04", "2026-12-07")["sets"], 4)
        self.assertEqual(N.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["sets"], 0)

    def test_another_clinics_figures_are_not_counted(self):
        self.here()
        self.obs()
        self.assertEqual(N.report(self.conn, self.other, DAY, DAY)["sets"], 0)


class DatabaseRules(Svc):
    def setUp(self):
        super().setUp()
        self.vid = self.here()

    def refuses(self, sql, args):
        """The database itself must say no, with a constraint error (not a mistake in the test's own call)."""
        with self.assertRaises(Exception) as cm:
            self.conn.execute(sql, args)
        self.conn.rollback()
        self.assertTrue(any(w in str(cm.exception).lower() for w in ("constraint", "violates", "unique")), str(cm.exception))

    def ins(self, **over):
        v = {"patient_id": 1, "visit_id": self.vid, "taken_at": "2026-12-08 09:00", "resp_rate": 16, "spo2": 97, "systolic": 120, "pulse": 72,
             "consciousness": "alert", "temp_tenths": 368, "news_score": 0, "news_level": "low"}
        v.update(over)
        return f"INSERT INTO nursing_observations(clinic_id, {', '.join(v)}) VALUES (1, {', '.join('?' for _ in v)})", tuple(v.values())

    def test_a_good_row_is_accepted(self):
        self.conn.execute(*self.ins())
        self.conn.execute(*self.ins(diastolic=80, pain_score=3, on_oxygen=1, spo2_scale=2))

    def test_each_reading_has_its_range(self):
        for bad in ({"resp_rate": 0}, {"resp_rate": 81}, {"spo2": 49}, {"spo2": 101}, {"systolic": 39}, {"systolic": 301}, {"diastolic": 19}, {"diastolic": 201},
                    {"diastolic": 120}, {"pulse": 19}, {"pulse": 301}, {"temp_tenths": 299}, {"temp_tenths": 451}, {"pain_score": -1}, {"pain_score": 11},
                    {"news_score": -1}, {"news_score": 21}):
            self.refuses(*self.ins(**bad))
        for good in ({"resp_rate": 1}, {"resp_rate": 80}, {"spo2": 50}, {"spo2": 100}, {"systolic": 40}, {"systolic": 300}, {"diastolic": 20}, {"diastolic": 119},
                     {"pulse": 20}, {"pulse": 300}, {"temp_tenths": 300}, {"temp_tenths": 450}, {"pain_score": 0}, {"pain_score": 10}):
            self.conn.execute(*self.ins(**good))

    def test_the_words_for_how_awake_the_person_is_the_scale_and_the_oxygen_flag_are_limited(self):
        for bad in ({"consciousness": "asleep"}, {"consciousness": ""}, {"spo2_scale": 3}, {"spo2_scale": 0}, {"on_oxygen": 2}, {"on_oxygen": -1}, {"news_level": "red"}):
            self.refuses(*self.ins(**bad))
        for c in N.CONSCIOUSNESS:
            self.conn.execute(*self.ins(consciousness=c))

    def test_the_level_must_match_the_score(self):
        for score, level in ((7, "medium"), (4, "high"), (5, "low"), (5, "low_medium"), (6, "low_medium"), (7, "low"), (8, "medium"), (0, "medium"), (0, "high"), (4, "medium")):
            self.refuses(*self.ins(news_score=score, news_level=level))
        for score, level in ((0, "low"), (4, "low"), (3, "low_medium"), (4, "low_medium"), (5, "medium"), (6, "medium"), (7, "high"), (20, "high")):
            self.conn.execute(*self.ins(news_score=score, news_level=level))

    def test_a_struck_out_row_needs_both_a_reason_and_a_time(self):
        self.refuses(*self.ins(void_reason="other"))
        self.refuses(*self.ins(voided_at="2026-12-08 09:30"))
        self.refuses(*self.ins(void_reason="because", voided_at="2026-12-08 09:30"))
        self.conn.execute(*self.ins(void_reason="other", voided_at="2026-12-08 09:30"))

    def test_a_response_needs_both_a_code_and_a_time_and_a_score_that_is_not_low(self):
        medium = dict(news_score=5, news_level="medium")
        self.refuses(*self.ins(response="doctor", **medium))
        self.refuses(*self.ins(responded_at="2026-12-08 09:10", **medium))
        self.refuses(*self.ins(response="shrug", responded_at="2026-12-08 09:10", **medium))
        self.refuses(*self.ins(response="doctor", responded_at="2026-12-08 09:10"))                    # a low score has no response
        self.refuses(*self.ins(response="doctor", responded_at="2026-12-08 08:59", **medium))          # before the set was taken
        self.conn.execute(*self.ins(response="doctor", responded_at="2026-12-08 09:00", **medium))

    def note(self, **over):
        v = {"patient_id": 1, "visit_id": self.vid, "kind": "general", "body": "x", "noted_at": "2026-12-08 09:00"}
        v.update(over)
        return f"INSERT INTO nursing_notes(clinic_id, {', '.join(v)}) VALUES (1, {', '.join('?' for _ in v)})", tuple(v.values())

    def test_a_note_has_a_known_kind_and_a_consistent_strike(self):
        self.conn.execute(*self.note())
        self.refuses(*self.note(kind="diary"))
        self.refuses(*self.note(void_reason="other"))
        self.refuses(*self.note(voided_at="2026-12-08 09:30"))
        self.refuses(*self.note(void_reason="because", voided_at="2026-12-08 09:30"))
        self.conn.execute(*self.note(void_reason="other", voided_at="2026-12-08 09:30"))
        self.conn.execute(*self.note(body=""))                                                         # a cleared note (after anonymising) is allowed

    def item(self, **over):
        v = {"patient_id": 1, "visit_id": self.vid, "need": "other", "instruction": "x", "status": "active", "started_at": "2026-12-08 09:00"}
        v.update(over)
        return f"INSERT INTO nursing_care_items(clinic_id, {', '.join(v)}) VALUES (1, {', '.join('?' for _ in v)})", tuple(v.values())

    def test_a_care_item_has_a_known_need_and_status_and_a_consistent_stop(self):
        self.conn.execute(*self.item())
        self.refuses(*self.item(need="sleep"))
        self.refuses(*self.item(status="paused"))
        self.refuses(*self.item(status="stopped"))                                                     # stopped but no stop time
        self.refuses(*self.item(stopped_at="2026-12-08 09:30"))                                        # a stop time but still active
        self.refuses(*self.item(status="stopped", stopped_at="2026-12-08 08:59"))                      # stopped before it started
        self.conn.execute(*self.item(status="stopped", stopped_at="2026-12-08 09:00"))
        self.conn.execute(*self.item(instruction=""))                                                  # cleared after anonymising


class Privacy(Svc):
    def test_the_tables_are_registered_for_the_record_copy(self):
        for t in ("nursing_observations", "nursing_notes", "nursing_care_items"):
            self.assertIn(t, privacy.DIRECT)

    def test_the_full_record_copy_has_the_persons_rows_and_no_one_elses(self):
        self.here(pid=1)
        self.here(pid=4)
        a = self.obs(pid=1)
        self.obs(pid=4)
        N.add_note(self.conn, self.clinic, self.user(), 1, "general", "x", now=mins(0))
        N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "x", now=mins(0))
        d = privacy.record_data(self.conn, 1, 1)
        self.assertEqual(([r["id"] for r in d["nursing_observations"]], len(d["nursing_notes"]), len(d["nursing_care_items"])), ([a], 1, 1))
        self.assertEqual(len(privacy.record_data(self.conn, 1, 4)["nursing_observations"]), 1)

    def test_anonymising_clears_the_words_and_keeps_the_readings(self):
        vid = self.here()
        oid = self.obs(pulse=88)
        N.add_note(self.conn, self.clinic, self.user(), 1, "family", "Her sister Abena visited.", now=mins(0))
        N.add_care_item(self.conn, self.clinic, self.user(), 1, "other", "Daughter Efua helps with feeding.", now=mins(0))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(0))
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.assertEqual(self.sql("SELECT body, kind FROM nursing_notes")[0][:], ("", "family"))
        self.assertEqual(self.sql("SELECT instruction, need, status FROM nursing_care_items")[0][:], ("", "other", "stopped"))
        self.assertEqual((self.row(oid)["pulse"], self.row(oid)["news_score"]), (88, 0))

    def test_anonymising_one_person_leaves_another_persons_words(self):
        self.here(pid=1)
        self.here(pid=4)
        N.add_note(self.conn, self.clinic, self.user(), 4, "general", "Keep me.", now=mins(0))
        V.finish(self.conn, self.clinic, 1, self.sql("SELECT id FROM visits WHERE patient_id = 1")[0][0], "home", now=mins(0))
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.assertEqual(self.sql("SELECT body FROM nursing_notes WHERE patient_id = 4")[0][0], "Keep me.")

    def test_a_merge_moves_the_rows_to_the_record_kept(self):
        v1, v2 = self.here(pid=1), self.here(pid=4)
        o = self.obs(pid=4)
        n = N.add_note(self.conn, self.clinic, self.user(), 4, "general", "x", now=mins(0))
        c = N.add_care_item(self.conn, self.clinic, self.user(), 4, "other", "x", now=mins(0))
        V.finish(self.conn, self.clinic, 1, v1, "home", now=mins(0))
        V.finish(self.conn, self.clinic, 1, v2, "home", now=mins(0))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, 1, 1, 4, True)
        self.assertEqual(self.row(o)["patient_id"], 1)
        self.assertEqual(self.sql("SELECT patient_id FROM nursing_notes WHERE id = ?", n)[0][0], 1)
        self.assertEqual(self.sql("SELECT patient_id FROM nursing_care_items WHERE id = ?", c)[0][0], 1)


class Pages(Svc):
    """Through the screens. These use the clinic's real clock, so times are made relative to now."""

    def now(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)

    def arrive(self, pid=1, kind="inpatient", minutes=120):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=self.now() - datetime.timedelta(minutes=minutes))
        self.conn.commit()
        return vid

    def form(self, **over):
        f = {"at": "", "resp": "16", "spo2": "97", "spo2_scale": "1", "systolic": "120", "diastolic": "", "pulse": "72", "consciousness": "alert", "temp": "36.8",
             "pain": ""}
        f.update(over)
        return f

    def saved(self, pid=1, **kw):
        oid = N.record_observation(self.conn, self.clinic, self.user(), pid, kw.pop("resp", 16), 97, 120, kw.pop("pulse", 72), kw.pop("consciousness", "alert"), "36.8",
                                   now=self.now(), **kw)
        self.conn.commit()
        return oid

    def test_an_assistant_records_a_set_from_the_persons_page_and_it_is_listed(self):
        self.arrive()
        asst = self.login("asst")
        self.post(asst, "/nursing/patient/1/observe", self.form(temp="38.4", pulse="95"))
        r = self.sql("SELECT * FROM nursing_observations")[0]
        self.assertEqual((r["patient_id"], r["temp_tenths"], r["pulse"], r["news_score"], r["news_level"], r["on_oxygen"]), (1, 384, 95, 2, "low", 0))
        page = self.page(asst, "/nursing/patient/1")
        for word in ("38.4", "Ama Mensah", "Low"):
            self.assertIn(word, page)

    def test_the_oxygen_box_and_the_other_scale_and_the_extra_readings_are_used(self):
        self.arrive()
        asst = self.login("asst")
        self.post(asst, "/nursing/patient/1/observe", self.form(oxygen="1", spo2="90", spo2_scale="2", diastolic="80", pain="6"))
        r = self.sql("SELECT * FROM nursing_observations")[0]
        self.assertEqual((r["on_oxygen"], r["spo2_scale"], r["diastolic"], r["pain_score"], r["news_score"]), (1, 2, 80, 6, 2))

    def test_a_typed_time_is_used(self):
        self.arrive()
        asst = self.login("asst")
        when = (self.now() - datetime.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M")
        self.post(asst, "/nursing/patient/1/observe", self.form(at=when))
        self.assertEqual(self.sql("SELECT taken_at FROM nursing_observations")[0][0], when.replace("T", " "))

    def test_a_refused_set_shows_its_reason_and_stores_nothing(self):
        asst = self.login("asst")
        r = self.post(asst, "/nursing/patient/1/observe", self.form(), follow_redirects=True)
        self.assertIn(NOT_HERE, r.get_data(as_text=True))
        self.arrive()
        r = self.post(asst, "/nursing/patient/1/observe", self.form(resp="0"), follow_redirects=True)
        self.assertIn(BAD_FIELD["resp"], r.get_data(as_text=True))
        r = self.post(asst, "/nursing/patient/1/observe", self.form(temp="hot"), follow_redirects=True)
        self.assertIn(BAD_FIELD["temp_c"], r.get_data(as_text=True))
        self.assertEqual(self.count("nursing_observations"), 0)

    def test_odd_numbers_are_refused_and_never_crash(self):
        self.arrive()
        asst = self.login("asst")
        for odd in ("²", "٣", "9" * 40, "1.5", "-1", " ", "١٢", "1e3", "½"):
            for field in ("resp", "spo2", "systolic", "diastolic", "pulse", "pain", "temp", "spo2_scale"):
                if odd == " " and field in ("diastolic", "pain", "spo2_scale"):
                    continue                                   # a blank optional box means "not given", which is allowed
                r = self.post(asst, "/nursing/patient/1/observe", self.form(**{field: odd}), follow_redirects=True)
                self.assertEqual(r.status_code, 200, (field, odd))
        self.assertEqual(self.count("nursing_observations"), 0)

    def test_a_missing_reading_is_refused(self):
        self.arrive()
        asst = self.login("asst")
        for field in ("resp", "spo2", "systolic", "pulse", "temp"):
            r = self.post(asst, "/nursing/patient/1/observe", self.form(**{field: ""}), follow_redirects=True)
            self.assertEqual(r.status_code, 200)
        self.assertEqual(self.count("nursing_observations"), 0)

    def test_a_response_is_recorded_through_the_page(self):
        self.arrive()
        oid = self.saved(resp=22, consciousness="voice")
        asst = self.login("asst")
        self.post(asst, f"/nursing/observation/{oid}/respond", {"response": "doctor"})
        r = self.row(oid)
        self.assertEqual((r["response"], r["responded_by"]), ("doctor", self.user()["id"]))

    def test_a_refused_response_shows_its_reason(self):
        self.arrive()
        oid = self.saved()
        asst = self.login("asst")
        r = self.post(asst, f"/nursing/observation/{oid}/respond", {"response": "doctor"}, follow_redirects=True)
        self.assertIn("A low score needs no response.", r.get_data(as_text=True))

    def test_a_set_is_struck_out_through_the_page_and_stays_listed(self):
        self.arrive()
        oid = self.saved()
        asst = self.login("asst")
        self.post(asst, f"/nursing/observation/{oid}/strike", {"reason": "wrong_person"})
        self.assertEqual(self.row(oid)["void_reason"], "wrong_person")
        self.assertIn("Struck out", self.page(asst, "/nursing/patient/1"))

    def test_an_assistant_cannot_strike_out_a_dentists_set_through_the_page(self):
        self.arrive()
        oid = N.record_observation(self.conn, self.clinic, self.user("dent"), 1, 16, 97, 120, 72, "alert", "36.8", now=self.now())
        self.conn.commit()
        asst = self.login("asst")
        r = self.post(asst, f"/nursing/observation/{oid}/strike", {"reason": "other"}, follow_redirects=True)
        self.assertIn("Only the person who recorded it, a dentist or a manager can strike it out.", r.get_data(as_text=True))
        self.assertEqual(self.row(oid)["void_reason"], "")

    def test_a_note_is_added_listed_and_struck_out_through_the_pages(self):
        self.arrive()
        asst = self.login("asst")
        self.post(asst, "/nursing/patient/1/note", {"kind": "wound", "body": "Dressing dry."})
        self.assertIn("Dressing dry.", self.page(asst, "/nursing/patient/1"))
        nid = self.sql("SELECT id FROM nursing_notes")[0][0]
        self.post(asst, f"/nursing/note/{nid}/strike", {"reason": "other"})
        self.assertEqual(self.sql("SELECT void_reason FROM nursing_notes")[0][0], "other")
        r = self.post(asst, "/nursing/patient/1/note", {"kind": "wound", "body": " "}, follow_redirects=True)
        self.assertIn("Write the note.", r.get_data(as_text=True))

    def test_words_typed_by_staff_are_shown_as_plain_text(self):
        self.arrive()
        asst = self.login("asst")
        self.post(asst, "/nursing/patient/1/note", {"kind": "general", "body": "<script>alert(1)</script><b>bold</b>"})
        self.post(asst, "/nursing/patient/1/care", {"need": "other", "instruction": "<img src=x onerror=alert(2)>"})
        page = self.page(asst, "/nursing/patient/1")
        for raw in ("<script>alert(1)</script>", "<b>bold</b>", "<img src=x onerror=alert(2)>"):
            self.assertNotIn(raw, page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)

    def test_a_care_item_is_added_listed_and_stopped_through_the_pages(self):
        self.arrive()
        asst = self.login("asst")
        self.post(asst, "/nursing/patient/1/care", {"need": "falls_risk", "instruction": "Call bell in reach."})
        self.assertIn("Call bell in reach.", self.page(asst, "/nursing/patient/1"))
        iid = self.sql("SELECT id FROM nursing_care_items")[0][0]
        self.post(asst, f"/nursing/care/{iid}/stop", {})
        self.assertEqual(self.sql("SELECT status FROM nursing_care_items")[0][0], "stopped")
        r = self.post(asst, "/nursing/patient/1/care", {"need": "sleep", "instruction": "x"}, follow_redirects=True)
        self.assertIn("Pick the need, from the list.", r.get_data(as_text=True))

    def test_the_board_shows_who_is_in_a_bed_and_who_is_overdue(self):
        admin = self.user("mgr")
        ward = W.add_ward(self.conn, self.clinic, admin["id"], "Ward A", "general")
        bed = W.add_bed(self.conn, self.clinic, admin["id"], ward, "A1")
        vid = self.arrive(minutes=300)
        W.assign(self.conn, self.clinic, admin["id"], vid, bed, now=self.now() - datetime.timedelta(minutes=290))
        self.conn.commit()
        asst = self.login("asst")
        page = self.page(asst, "/nursing")
        for word in ("Ward A", "A1", "Ama Mensah", "Overdue"):
            self.assertIn(word, page)
        self.assertIn("Ward A", self.page(asst, f"/nursing?ward={ward}"))

    def test_a_bad_or_unknown_ward_in_the_address_never_crashes(self):
        asst = self.login("asst")
        for odd in ("abc", "999", "-1", "9" * 40, "", "²", "1.5"):
            r = asst.get(f"/nursing?ward={odd}")
            self.assertEqual(r.status_code, 200, odd)

    def test_the_report_page_works_and_bad_dates_never_crash(self):
        self.arrive()
        self.saved()
        asst = self.login("asst")
        today = self.now().strftime("%Y-%m-%d")
        self.assertIn("Sets recorded", self.page(asst, f"/nursing/report?start={today}&end={today}"))
        for bad in ("start=x&end=y", "start=2026-12-31&end=2026-12-01", "start=2020-01-01&end=2026-12-01", "start=&end=", "start=%C2%B2&end=1"):
            self.assertEqual(asst.get("/nursing/report?" + bad).status_code, 200, bad)

    def test_the_menu_and_the_persons_tabs_have_nursing_for_clinical_staff_only(self):
        self.arrive()
        asst = self.login("asst")
        self.assertIn('href="/nursing"', self.page(asst, "/"))
        self.assertIn('href="/nursing/patient/1"', self.page(asst, "/nursing/patient/1"))
        desk = self.login("desk")
        self.assertNotIn('href="/nursing"', self.page(desk, "/"))
        self.assertNotIn('href="/nursing/patient/1"', self.page(desk, "/patients/1"))
        self.assertIn('href="/nursing/patient/1"', self.page(asst, "/patients/1"))

    def test_opening_a_persons_nursing_page_leaves_a_record_view_line_with_no_words_from_the_page(self):
        self.arrive()
        asst = self.login("asst")
        self.assertEqual(asst.get("/nursing/patient/1").status_code, 200)
        rows = self.conn.execute("SELECT detail, object_type, object_id FROM audit_log WHERE action = 'record.view'").fetchall()
        self.assertEqual([(r["detail"], r["object_type"], r["object_id"]) for r in rows], [("nursing.patient", "patient", 1)])

    def test_front_desk_staff_cannot_open_or_use_anything(self):
        self.arrive()
        oid = self.saved()
        desk = self.login("desk")
        for path in ("/nursing", "/nursing/report", "/nursing/patient/1"):
            self.assertEqual(desk.get(path).status_code, 403, path)
        for path, data in (("/nursing/patient/1/observe", self.form()), (f"/nursing/observation/{oid}/strike", {"reason": "other"}),
                           (f"/nursing/observation/{oid}/respond", {"response": "doctor"}), ("/nursing/patient/1/note", {"kind": "general", "body": "x"}),
                           ("/nursing/patient/1/care", {"need": "other", "instruction": "x"}), ("/nursing/note/1/strike", {"reason": "other"}),
                           ("/nursing/care/1/stop", {})):
            self.assertEqual(self.post(desk, path, data).status_code, 403, path)
        self.assertEqual(self.count("nursing_observations"), 1)

    def test_a_missing_or_other_clinics_person_or_item_is_a_404(self):
        asst = self.login("asst")
        for path in ("/nursing/patient/999", "/nursing/patient/3"):
            self.assertEqual(asst.get(path).status_code, 404, path)
        for path, data in (("/nursing/patient/3/observe", self.form()), ("/nursing/patient/3/note", {"kind": "general", "body": "x"}),
                           ("/nursing/patient/3/care", {"need": "other", "instruction": "x"}), ("/nursing/observation/999/strike", {"reason": "other"}),
                           ("/nursing/observation/999/respond", {"response": "doctor"}), ("/nursing/note/999/strike", {"reason": "other"}),
                           ("/nursing/care/999/stop", {})):
            self.assertEqual(self.post(asst, path, data).status_code, 404, path)

    def test_a_set_of_another_clinic_is_a_404_for_strike_and_respond(self):
        mgr2 = self.user("mgr2")
        V.arrive(self.conn, self.other, mgr2["id"], 3, "inpatient", now=self.now() - datetime.timedelta(minutes=60))
        oid = N.record_observation(self.conn, self.other, mgr2, 3, 25, 97, 120, 72, "pain", "36.8", now=self.now())
        self.conn.commit()
        asst = self.login("asst")
        self.assertEqual(self.post(asst, f"/nursing/observation/{oid}/strike", {"reason": "other"}).status_code, 404)
        self.assertEqual(self.post(asst, f"/nursing/observation/{oid}/respond", {"response": "doctor"}).status_code, 404)
        self.assertEqual(self.row(oid)["void_reason"], "")

    def test_back_links_stay_on_this_site(self):
        self.arrive()
        oid = self.saved(resp=22, consciousness="voice")
        asst = self.login("asst")
        r = self.post(asst, f"/nursing/observation/{oid}/respond", {"response": "doctor", "back": "https://evil.example/x"})
        self.assertNotIn("evil.example", r.headers["Location"])
        oid = self.saved(resp=22, consciousness="voice")
        r = self.post(asst, f"/nursing/observation/{oid}/respond", {"response": "doctor", "back": "/nursing"})
        self.assertTrue(r.headers["Location"].endswith("/nursing"))

    def test_the_audit_trail_through_the_pages_never_holds_typed_words(self):
        self.arrive()
        asst = self.login("asst")
        self.post(asst, "/nursing/patient/1/observe", self.form())
        self.post(asst, "/nursing/patient/1/note", {"kind": "general", "body": "Secret words here"})
        self.post(asst, "/nursing/patient/1/care", {"need": "other", "instruction": "Secret instruction"})
        details = " ".join(str(r["detail"]) for r in self.sql("SELECT detail FROM audit_log WHERE action LIKE 'nursing.%'"))
        self.assertNotIn("Secret", details)
        self.assertEqual(sorted(r[0] for r in self.sql("SELECT action FROM audit_log WHERE action LIKE 'nursing.%'")), ["nursing.care_add", "nursing.note", "nursing.observe"])


if __name__ == "__main__":
    unittest.main()
