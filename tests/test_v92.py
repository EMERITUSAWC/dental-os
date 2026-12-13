"""v0.92: the National Early Warning Score 2 (NEWS2) on vital signs, for nurses on the ward and in the emergency department.
The scoring bands and the risk levels are the Royal College of Physicians' (NEWS2, 2017). SpO2 scale 2 is not built."""
import datetime
import unittest

from dental_os.services import vitals as V
from tests.test_v04 import Base

NORMAL = {"resp_rate": 16, "spo2": 97, "on_oxygen": 0, "bp_systolic": 120, "pulse": 70, "consciousness": "A", "temperature_c": 36.8}


def score(**changes):
    return V.news2(dict(NORMAL, **changes))


class Bands(unittest.TestCase):
    def test_all_normal_is_zero_and_low(self):
        s = score()
        self.assertEqual((s["score"], s["red"], s["risk"]), (0, False, "low"))

    def test_respiration_rate_bands(self):
        for rr, pts in ((8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)):
            self.assertEqual(score(resp_rate=rr)["parts"]["resp_rate"], pts, rr)

    def test_oxygen_saturation_scale_1_bands(self):
        for o2, pts in ((91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0), (100, 0)):
            self.assertEqual(score(spo2=o2)["parts"]["spo2"], pts, o2)

    def test_air_or_oxygen(self):
        self.assertEqual(score(on_oxygen=1)["parts"]["on_oxygen"], 2)
        self.assertEqual(score(on_oxygen=0)["parts"]["on_oxygen"], 0)

    def test_systolic_bands(self):
        for bp, pts in ((90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)):
            self.assertEqual(score(bp_systolic=bp)["parts"]["bp_systolic"], pts, bp)

    def test_pulse_bands(self):
        for hr, pts in ((40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)):
            self.assertEqual(score(pulse=hr)["parts"]["pulse"], pts, hr)

    def test_consciousness(self):
        self.assertEqual(score(consciousness="A")["parts"]["consciousness"], 0)
        for level in ("C", "V", "P", "U"):
            self.assertEqual(score(consciousness=level)["parts"]["consciousness"], 3, level)

    def test_temperature_is_rounded_to_the_nearest_tenth_before_scoring(self):
        for t, pts in ((38.04, 0), (38.06, 1), (35.04, 3), (35.06, 1)):
            self.assertEqual(score(temperature_c=t)["parts"]["temperature_c"], pts, t)

    def test_temperature_bands(self):
        for t, pts in ((35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)):
            self.assertEqual(score(temperature_c=t)["parts"]["temperature_c"], pts, t)


class OneScoringTable(unittest.TestCase):
    """The vital signs page does not keep its own copy of the NEWS2 bands: it asks nursing, so the two can never disagree."""

    def test_the_page_score_comes_from_nursing(self):
        from unittest import mock
        from dental_os.services import nursing
        with mock.patch.object(nursing, "news2", return_value=(9, "high", {"resp": 3, "spo2": 3, "oxygen": 0, "systolic": 3, "pulse": 0,
                                                                               "consciousness": 0, "temperature": 0})) as fake:
            s = score()
        self.assertTrue(fake.called)
        self.assertEqual((s["score"], s["risk"], s["red"]), (9, "high", True))
        self.assertEqual(s["parts"]["resp_rate"], 3)
        self.assertEqual(s["parts"]["bp_systolic"], 3)

    def test_the_page_and_nursing_agree_on_every_reading(self):
        from dental_os.services import nursing
        for rr in (6, 8, 9, 11, 12, 20, 21, 24, 25, 30):
            for o2 in (88, 91, 92, 93, 94, 95, 96, 99):
                for sbp in (80, 90, 91, 100, 101, 110, 111, 219, 220):
                    for hr in (35, 40, 41, 50, 51, 90, 91, 110, 111, 130, 131):
                        for temp in (34.9, 35.0, 35.1, 36.0, 36.1, 38.0, 38.1, 39.0, 39.1):
                            for ox in (0, 1):
                                for lvl in ("A", "C"):
                                    mine = score(resp_rate=rr, spo2=o2, bp_systolic=sbp, pulse=hr, temperature_c=temp, on_oxygen=ox, consciousness=lvl)
                                    total, level, _parts = nursing.news2(rr, o2, ox, sbp, hr, "alert" if lvl == "A" else "confusion", round(temp * 10))
                                    self.assertEqual(mine["score"], total)
                                    self.assertEqual(mine["risk"], {"low_medium": "red"}.get(level, level))


class Risk(unittest.TestCase):
    def test_one_to_four_with_no_red_is_low(self):
        s = score(resp_rate=22, pulse=95)                       # 2 + 1
        self.assertEqual((s["score"], s["red"], s["risk"]), (3, False, "low"))

    def test_a_single_three_is_an_urgent_ward_review(self):
        s = score(consciousness="C")
        self.assertEqual((s["score"], s["red"], s["risk"]), (3, True, "red"))

    def test_five_or_six_is_medium(self):
        self.assertEqual(score(resp_rate=22, spo2=93, pulse=95)["risk"], "medium")        # 2 + 2 + 1
        self.assertEqual(score(resp_rate=22, spo2=93, on_oxygen=1)["risk"], "medium")     # 6

    def test_seven_or_more_is_high(self):
        s = score(resp_rate=25, spo2=91, pulse=95)               # 3 + 3 + 1
        self.assertEqual((s["score"], s["risk"]), (7, "high"))

    def test_medium_or_high_wins_over_a_single_red(self):
        self.assertEqual(score(resp_rate=25, spo2=93)["risk"], "medium")                 # 3 + 2, with a red

    def test_a_missing_reading_gives_no_score(self):
        for key in NORMAL:
            self.assertIsNone(V.news2(dict(NORMAL, **{key: None})), key)


class Recording(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()

    def tearDown(self):
        self.conn.close()

    def form(self, **changes):
        f = {"resp_rate": "16", "spo2": "97", "oxygen": "air", "bp_systolic": "120", "bp_diastolic": "80", "pulse": "70",
             "consciousness": "A", "temperature_c": "36.8"}
        f.update(changes)
        return f

    def last(self):
        return self.conn.execute("SELECT * FROM vitals ORDER BY id DESC LIMIT 1").fetchone()

    def test_a_full_set_stores_the_score(self):
        V.record(self.conn, self.clinic, 1, 1, self.form(resp_rate="25", spo2="91", pulse="95"))
        row = self.last()
        self.assertEqual((row["resp_rate"], row["on_oxygen"], row["consciousness"], row["news2"], row["news2_red"]), (25, 0, "A", 7, 1))

    def test_oxygen_is_stored_as_one(self):
        V.record(self.conn, self.clinic, 1, 1, self.form(oxygen="oxygen"))
        self.assertEqual((self.last()["on_oxygen"], self.last()["news2"]), (1, 2))

    def test_a_partial_set_is_kept_without_a_score(self):
        V.record(self.conn, self.clinic, 1, 1, {"bp_systolic": "120", "bp_diastolic": "80"})
        row = self.last()
        self.assertEqual((row["news2"], row["news2_red"], row["resp_rate"], row["consciousness"]), (None, None, None, None))

    def test_a_breathing_rate_alone_counts_as_a_reading(self):
        V.record(self.conn, self.clinic, 1, 1, {"resp_rate": "18"})
        self.assertEqual(self.last()["resp_rate"], 18)

    def test_a_breathing_rate_outside_what_a_person_can_have_is_refused(self):
        for bad in ("0", "1", "81", "abc"):
            with self.assertRaises(V.VitalsError):
                V.record(self.conn, self.clinic, 1, 1, self.form(resp_rate=bad))

    def test_an_unknown_consciousness_or_oxygen_value_is_refused(self):
        with self.assertRaises(V.VitalsError):
            V.record(self.conn, self.clinic, 1, 1, self.form(consciousness="X"))
        with self.assertRaises(V.VitalsError):
            V.record(self.conn, self.clinic, 1, 1, self.form(oxygen="helium"))

    def test_the_stored_risk_follows_the_stored_score(self):
        cases = ((dict(resp_rate="22", spo2="94", pulse="91"), 4, "low"),
                 (dict(resp_rate="22", spo2="93", pulse="91"), 5, "medium"),
                 (dict(resp_rate="22", spo2="93", oxygen="oxygen"), 6, "medium"),
                 (dict(resp_rate="25", spo2="91", pulse="91"), 7, "high"))
        for changes, total, risk in cases:
            V.record(self.conn, self.clinic, 1, 1, self.form(**changes))
            self.assertEqual((self.last()["news2"], V.risk_of(self.last())), (total, risk), changes)

    def born(self, years, extra_days=0):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        dob = today.replace(year=today.year - years) + datetime.timedelta(days=extra_days) if not (today.month == 2 and today.day == 29) else \
            today.replace(year=today.year - years, day=28) + datetime.timedelta(days=extra_days)
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 1", (dob.isoformat(),))

    def test_nobody_under_16_gets_a_score_but_the_readings_are_kept(self):
        self.born(10)
        V.record(self.conn, self.clinic, 1, 1, self.form(resp_rate="25", spo2="91", pulse="95"))
        row = self.last()
        self.assertEqual((row["news2"], row["news2_red"], row["resp_rate"], row["pulse"]), (None, None, 25, 95))
        self.assertIsNone(V.latest_news2(self.conn, 1, 1))

    def test_the_scoring_starts_on_the_sixteenth_birthday(self):
        self.born(16)                                            # sixteen today
        V.record(self.conn, self.clinic, 1, 1, self.form())
        self.assertEqual(self.last()["news2"], 0)
        self.born(16, extra_days=1)                              # sixteen tomorrow
        V.record(self.conn, self.clinic, 1, 1, self.form())
        self.assertIsNone(self.last()["news2"])

    def test_with_no_usable_date_of_birth_the_clinic_cannot_tell_so_it_scores(self):
        for dob in (None, "", "not a date"):
            self.conn.execute("UPDATE patients SET dob = ? WHERE id = 1", (dob,))
            V.record(self.conn, self.clinic, 1, 1, self.form())
            self.assertEqual(self.last()["news2"], 0, dob)

    def test_latest_news2_gives_the_newest_scored_set(self):
        V.record(self.conn, self.clinic, 1, 1, self.form())
        V.record(self.conn, self.clinic, 1, 1, self.form(pulse="135"))
        V.record(self.conn, self.clinic, 1, 1, {"bp_systolic": "120", "bp_diastolic": "80"})
        latest = V.latest_news2(self.conn, 1, 1)
        self.assertEqual((latest["score"], latest["risk"]), (3, "red"))

    def test_latest_news2_is_none_with_no_scored_set(self):
        self.assertIsNone(V.latest_news2(self.conn, 1, 1))


class Pages(Base):
    def test_the_vitals_page_takes_the_new_readings_and_shows_the_score(self):
        c = self.login("dent")
        r = self.post(c, "/patients/1/vitals", {"resp_rate": "25", "spo2": "91", "oxygen": "air", "bp_systolic": "120", "bp_diastolic": "80",
                                                "pulse": "95", "consciousness": "A", "temperature_c": "36.8"}, follow_redirects=True)
        page = r.get_data(as_text=True)
        self.assertIn("NEWS2", page)
        self.assertIn("High risk", page)
        self.assertIn('name="resp_rate"', page)
        self.assertIn('name="consciousness"', page)

    def test_a_single_red_reading_is_flagged_straight_after_saving(self):
        c = self.login("dent")
        r = self.post(c, "/patients/1/vitals", {"resp_rate": "16", "spo2": "97", "oxygen": "air", "bp_systolic": "120", "bp_diastolic": "80",
                                                "pulse": "70", "consciousness": "C", "temperature_c": "36.8"}, follow_redirects=True)
        self.assertGreaterEqual(r.get_data(as_text=True).count("One reading scores 3: urgent ward review"), 2)   # the message, and the row

    def test_a_medium_score_is_warned_about_straight_after_saving(self):
        c = self.login("dent")
        r = self.post(c, "/patients/1/vitals", {"resp_rate": "22", "spo2": "93", "oxygen": "air", "bp_systolic": "120", "bp_diastolic": "80",
                                                "pulse": "91", "consciousness": "A", "temperature_c": "36.8"}, follow_redirects=True)
        self.assertGreaterEqual(r.get_data(as_text=True).count("Medium risk: urgent response"), 2)   # the message, and the row

    def test_the_history_row_shows_oxygen_and_a_level_that_is_not_alert(self):
        c = self.login("dent")
        r = self.post(c, "/patients/1/vitals", {"resp_rate": "16", "spo2": "97", "oxygen": "oxygen", "bp_systolic": "120", "bp_diastolic": "80",
                                                "pulse": "70", "consciousness": "V", "temperature_c": "36.8"}, follow_redirects=True)
        page = r.get_data(as_text=True)
        self.assertIn('<span class="small">On oxygen</span>', page)
        self.assertIn('<span class="small">V</span>', page)

    def test_the_history_row_says_nothing_extra_for_air_and_alert(self):
        c = self.login("dent")
        r = self.post(c, "/patients/1/vitals", {"resp_rate": "16", "spo2": "97", "oxygen": "air", "bp_systolic": "120", "bp_diastolic": "80",
                                                "pulse": "70", "consciousness": "A", "temperature_c": "36.8"}, follow_redirects=True)
        page = r.get_data(as_text=True)
        self.assertNotIn('<span class="small">On oxygen</span>', page)
        self.assertNotIn('<span class="small">A</span>', page)

    def test_a_child_gets_no_score_no_warning_and_a_plain_reason(self):
        conn = self.db()
        conn.execute("UPDATE patients SET dob = ? WHERE id = 1", ((datetime.date.today() - datetime.timedelta(days=365 * 8)).isoformat(),))
        conn.commit()
        conn.close()
        c = self.login("dent")
        r = self.post(c, "/patients/1/vitals", {"resp_rate": "25", "spo2": "91", "oxygen": "air", "bp_systolic": "120", "bp_diastolic": "80",
                                                "pulse": "95", "consciousness": "A", "temperature_c": "36.8"}, follow_redirects=True)
        page = r.get_data(as_text=True)
        self.assertNotIn("High risk", page)
        self.assertIn("Not scored: under 16", page)
        self.assertIn("NEWS2 is for people aged 16 and over", page)

    def test_an_adult_page_does_not_say_under_16(self):
        page = self.login("dent").get("/patients/1/vitals").get_data(as_text=True)
        self.assertNotIn("NEWS2 is for people aged 16 and over", page)

    def test_the_page_says_when_a_set_is_not_complete(self):
        c = self.login("dent")
        r = self.post(c, "/patients/1/vitals", {"bp_systolic": "120", "bp_diastolic": "80"}, follow_redirects=True)
        self.assertIn("Not all seven readings", r.get_data(as_text=True))

    def test_the_vitals_page_in_french(self):
        conn = self.db()
        conn.execute("UPDATE clinics SET language = 'fr' WHERE id = 1")
        conn.commit()
        r = self.login("dent").get("/patients/1/vitals")
        self.assertIn("Fréquence respiratoire", r.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
