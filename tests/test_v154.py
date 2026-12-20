"""v0.154: sickle cell register: test results confirmed when two tests on different days agree, a conflict when they disagree; reviews with
penicillin, hydroxyurea and TCD speed; what is due for HbSS (penicillin to 5 at 125 or 250 mg, yearly TCD from 2 to 16, hydroxyurea offered from
9 months: NHLBI Expert Panel 2014); board, cover, report, privacy, merge and pages. All data here is made up."""
from datetime import date

from tests.test_v153 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import maternity as M, merge, privacy, sickle as SC


class Svc(Base):
    def tst(self, pid, result, on=0, method="electrophoresis", who="asst", ref=""):
        t = SC.add_test(self.conn, self.clinic, self.user(who), pid, method, result, iso(on), ref, now=day())
        self.conn.commit()
        return t

    def review(self, pid, pen="taking", hu="not_offered", tcd=None, on=0, note=""):
        r = SC.add_review(self.conn, self.clinic, self.user("asst"), pid, pen, hu, tcd, iso(on), note, now=day())
        self.conn.commit()
        return r

    def srefused(self, fn, *a, **kw):
        tabs = ("sickle_tests", "sickle_reviews")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(M.MaternityError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)

    def dues(self, pid):
        return SC.for_patient(self.conn, self.clinic, pid, now=day())["due"]


class Rules(Svc):
    def test_ages_and_bands(self):
        born = date(2024, 12, 9)
        self.assertEqual([SC.years(born, d) for d in (date(2026, 12, 8), date(2026, 12, 9))], [1, 2])
        self.assertEqual([SC.months(born, d) for d in (date(2025, 9, 8), date(2025, 9, 9))], [8, 9])
        self.assertEqual([SC.band(v) for v in (None, 169, 170, 199, 200)], [None, "normal", "conditional", "conditional", "elevated"])

    def test_status(self):
        self.assertEqual(SC.for_patient(self.conn, self.clinic, 2, now=day())["status"], {"state": "none", "result": None})
        self.tst(2, "SS", -30, "newborn_screen")
        self.assertEqual(SC.for_patient(self.conn, self.clinic, 2, now=day())["status"], {"state": "single", "result": "SS"})
        self.assertIn("confirm", self.dues(2))
        self.tst(2, "SS", -30, "hplc")
        self.assertEqual(SC.for_patient(self.conn, self.clinic, 2, now=day())["status"]["state"], "single")
        t = self.tst(2, "AS", -1)
        self.assertEqual(SC.for_patient(self.conn, self.clinic, 2, now=day())["status"], {"state": "conflict", "result": None})
        self.assertEqual(self.dues(2), [])
        SC.strike_test(self.conn, self.clinic, self.user("dent"), t, "wrong_value", now=day())
        self.conn.commit()
        self.tst(2, "SS", -1)
        s = SC.for_patient(self.conn, self.clinic, 2, now=day())
        self.assertEqual(s["status"], {"state": "confirmed", "result": "SS"})
        self.assertNotIn("confirm", s["due"])

    def test_dues_for_a_toddler(self):
        # Kofi is 18 months on the test day.
        self.tst(2, "SS", -300, "newborn_screen")
        self.tst(2, "SS", -200)
        s = SC.for_patient(self.conn, self.clinic, 2, now=day())
        self.assertEqual((s["due"], s["dose"], s["age"]), (["penicillin", "hydroxyurea"], 125, 1))
        self.review(2, "taking", "offered", on=-5)
        self.assertEqual(self.dues(2), [])
        self.review(2, "not_taking", "not_offered", on=-1)
        self.assertEqual(self.dues(2), ["penicillin", "hydroxyurea"])
        self.review(2, "stopped", "declined", on=0)
        self.assertEqual(self.dues(2), ["penicillin"])

    def test_dues_by_age(self):
        self.tst(1, "SS", -100)
        self.tst(1, "SS", -90)
        for dob, due, dose in (("2026-04-08", ["penicillin"], 125), ("2026-03-08", ["penicillin", "hydroxyurea"], 125),
                               ("2024-12-09", ["penicillin", "hydroxyurea"], 125), ("2024-12-08", ["penicillin", "tcd", "hydroxyurea"], 125),
                               ("2023-12-08", ["penicillin", "tcd", "hydroxyurea"], 250), ("2021-12-09", ["penicillin", "tcd", "hydroxyurea"], 250),
                               ("2021-12-08", ["tcd", "hydroxyurea"], None), ("2009-12-09", ["tcd", "hydroxyurea"], None),
                               ("2009-12-08", ["hydroxyurea"], None), ("", ["dob"], None)):
            self.conn.execute("UPDATE patients SET dob = ? WHERE id = 1", (dob or None,))
            self.conn.commit()
            s = SC.for_patient(self.conn, self.clinic, 1, now=day())
            self.assertEqual((s["due"], s["dose"]), (due, dose), dob)

    def test_tcd(self):
        self.conn.execute("UPDATE patients SET dob = '2018-01-01' WHERE id = 1")
        self.conn.commit()
        self.tst(1, "SS", -100)
        self.tst(1, "SS", -90)
        self.review(1, "stopped", "taking", 150, on=-365)
        self.assertEqual(self.dues(1), ["tcd"])
        self.review(1, "stopped", "taking", None, on=-10)
        self.assertEqual(self.dues(1), ["tcd"])
        r = self.review(1, "stopped", "taking", 185, on=-364)
        self.assertEqual(self.dues(1), ["tcd_refer"])
        SC.strike_review(self.conn, self.clinic, self.user("dent"), r, "wrong_value", now=day())
        self.conn.commit()
        self.review(1, "stopped", "taking", 205, on=-1)
        s = SC.for_patient(self.conn, self.clinic, 1, now=day())
        self.assertEqual(s["due"], ["tcd_refer"])
        self.assertEqual([r["band"] for r in s["reviews"]], ["normal", "conditional", None, "elevated"])
        self.review(1, "stopped", "taking", 160, on=0)
        self.assertEqual(self.dues(1), [])

    def test_other_disease_and_trait(self):
        self.conn.execute("UPDATE patients SET dob = '2025-06-08' WHERE id = 1")
        self.conn.commit()
        self.tst(1, "SC", -10)
        self.tst(1, "SC", -5)
        self.assertEqual(self.dues(1), [])
        self.review(1, "not_taking", "not_offered", 210, on=0)
        self.assertEqual(self.dues(1), ["tcd_refer"])
        self.tst(2, "AS", -10)
        self.assertEqual(self.dues(2), [])
        self.assertIn("sickle cell disease", self.srefused(SC.add_review, self.user("asst"), 2, "taking", "taking", None, iso(0)))


class Checks(Svc):
    def test_add_test_checks(self):
        u, asst = self.user("desk"), self.user("asst")
        self.assertIn("clinical staff", self.srefused(SC.add_test, u, 2, "hplc", "SS", iso(0)))
        for args, words in (((9999, "hplc", "SS", iso(0)), "not found"), ((3, "hplc", "SS", iso(0)), "not found"),
                            ((2, "blood", "SS", iso(0)), "how it was tested"), ((2, "hplc", "SZ", iso(0)), "the result"),
                            ((2, "hplc", "SS", "8 Dec"), "2026-12-31"), ((2, "hplc", "SS", iso(1)), "future"),
                            ((2, "hplc", "SS", "2025-06-07"), "before the date of birth"), ((2, "hplc", "SS", iso(0), "x" * 41), "40 characters")):
            self.assertIn(words, self.srefused(SC.add_test, asst, *args))
        self.tst(2, "SS", 0, "hplc", ref="  S-1  ")
        self.assertEqual(self.conn.execute("SELECT sample_ref, recorded_by FROM sickle_tests").fetchone()[0], "S-1")
        self.assertIn("already a test", self.srefused(SC.add_test, asst, 2, "hplc", "SS", iso(0)))
        self.tst(2, "SS", 0, "electrophoresis")
        SC.add_test(self.conn, self.clinic, asst, 2, "point_of_care", "SS", None, now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT tested_on FROM sickle_tests ORDER BY id DESC").fetchone()[0], iso(0))
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.assertIn("anonymised", self.srefused(SC.add_test, asst, 1, "hplc", "SS", iso(0)))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'sickle.test' ORDER BY id DESC").fetchone()[0], "point_of_care")

    def test_review_and_strike_checks(self):
        asst = self.user("asst")
        t = self.tst(2, "SS", -5)
        self.assertIn("clinical staff", self.srefused(SC.add_review, self.user("desk"), 2, "taking", "taking", None, iso(0)))
        for args, words in (((9999, "taking", "taking", None, iso(0)), "not found"), ((2, "yes", "taking", None, iso(0)), "penicillin"),
                            ((2, "taking", "yes", None, iso(0)), "hydroxyurea"), ((2, "taking", "taking", 0, iso(0)), "cm a second"),
                            ((2, "taking", "taking", 401, iso(0)), "cm a second"), ((2, "taking", "taking", -1, iso(0)), "cm a second"),
                            ((2, "taking", "taking", "150", iso(0)), "cm a second"), ((2, "taking", "taking", None, iso(1)), "future"),
                            ((2, "taking", "taking", None, iso(0), "x" * 301), "300 characters")):
            self.assertIn(words, self.srefused(SC.add_review, asst, *args))
        r = self.review(2, tcd="", note="  Well  ")
        row = self.conn.execute("SELECT tcd_cm_s, note FROM sickle_reviews").fetchone()
        self.assertEqual((row[0], row[1]), (None, "Well"))
        self.assertIn("already a review", self.srefused(SC.add_review, asst, 2, "taking", "taking", 1, iso(0)))
        self.review(2, tcd=400, on=-1)
        for fn, rid in ((SC.strike_test, t), (SC.strike_review, r)):
            self.assertIn("dentist or a manager", self.srefused(fn, asst, rid, "duplicate"))
            self.assertIn("not found", self.srefused(fn, self.user("dent"), 9999, "duplicate"))
            self.assertIn("not found", self.srefused(fn, self.user("dent"), "1", "duplicate"))
            self.assertIn("why", self.srefused(fn, self.user("dent"), rid, "mistake"))
            fn(self.conn, self.clinic, self.user("dent"), rid, "duplicate", now=day())
            self.conn.commit()
            self.assertIn("not found", self.srefused(fn, self.user("dent"), rid, "duplicate"))
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_at FROM sickle_reviews WHERE id = ?", (r,)).fetchone()[:], ("duplicate", iso(0)))
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_at FROM sickle_tests WHERE id = ?", (t,)).fetchone()[:], ("duplicate", iso(0)))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action IN ('sickle.review', 'sickle.review_strike', 'sickle.test_strike')").fetchone()[0], 4)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'sickle.review' ORDER BY id DESC").fetchone()[0], "")
        self.assertIn("not found", self.srefused(SC.strike_test, self.user("mgr2"), t + 1, "duplicate"))


class Register(Svc):
    def test_board_and_report(self):
        self.conn.execute("UPDATE patients SET dob = '2018-01-01' WHERE id = 1")
        self.conn.commit()
        self.tst(2, "SS", -40, "newborn_screen")
        self.tst(2, "SS", -30)
        self.tst(1, "AS", -20)
        b = SC.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["id"], r["name"], r["due"]) for r in b["rows"]], [(2, "Kofi Young", ["penicillin", "hydroxyurea"])])
        self.assertEqual((b["traits"], b["cover"]), (1, {"penicillin": [0, 1], "tcd": [0, 0], "hydroxyurea": [0, 1]}))
        self.tst(1, "SS", -10, "hplc")
        b = SC.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["name"], r["status"]["state"]) for r in b["rows"]], [("Kofi Young", "confirmed"), ("Ama Mensah", "conflict")])
        self.assertEqual(b["traits"], 0)
        self.review(2, "taking", "offered", on=-1)
        self.conn.execute("UPDATE sickle_tests SET void_reason = 'duplicate', voided_at = '2026-12-08' WHERE patient_id = 1 AND result = 'AS'")
        self.conn.commit()
        self.tst(1, "SS", -5, "hplc")
        b = SC.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["name"], r["due"]) for r in b["rows"]], [("Ama Mensah", ["tcd", "hydroxyurea"]), ("Kofi Young", [])])
        self.assertEqual(b["cover"], {"penicillin": [1, 1], "tcd": [0, 1], "hydroxyurea": [1, 2]})
        self.assertEqual(SC.board(self.conn, self.other, now=day()), {"rows": [], "traits": 0, "cover": {"penicillin": [0, 0], "tcd": [0, 0], "hydroxyurea": [0, 0]}})
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.assertEqual([r["id"] for r in SC.board(self.conn, self.clinic, now=day())["rows"]], [2])
        self.conn.rollback()
        self.review(1, "stopped", "taking", 210, on=0)
        r = SC.report(self.conn, self.clinic, iso(-40), iso(0))
        self.assertEqual((r["tests"], r["results"]["SS"], r["results"]["AS"], r["methods"]["newborn_screen"], r["methods"]["hplc"], r["reviews"], r["tcd_high"]),
                         (4, 4, 0, 1, 2, 2, 1))
        self.assertEqual(SC.report(self.conn, self.clinic, iso(-40), iso(-40))["tests"], 1)
        self.assertEqual(SC.report(self.conn, self.clinic, iso(-39), iso(-31))["tests"], 0)
        for s_, e_, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(M.MaternityError) as cm:
                SC.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(SC.report(self.conn, self.clinic, iso(-731), iso(0))["tests"], 4)


class Database(Svc):
    def test_checks_privacy_merge(self):
        self.tst(2, "SS", -5, ref="S-9")
        self.review(2, note="Fine")
        for sql in ("UPDATE sickle_tests SET result = 'SZ'", "UPDATE sickle_tests SET method = 'guess'", "UPDATE sickle_reviews SET penicillin = 'maybe'",
                    "UPDATE sickle_reviews SET tcd_cm_s = 0", "UPDATE sickle_reviews SET void_reason = 'duplicate'",
                    "INSERT INTO sickle_reviews(clinic_id, patient_id, seen_on, penicillin, hydroxyurea, recorded_by) VALUES (1, 2, '2026-12-08', 'taking', 'taking', 1)",
                    "INSERT INTO sickle_tests(clinic_id, patient_id, tested_on, method, result, recorded_by) VALUES (1, 2, '2026-12-03', 'electrophoresis', 'SS', 1)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        for t in ("sickle_tests", "sickle_reviews"):
            self.assertIn(t, privacy.DIRECT)
        self.tst(1, "AS", -3)
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("sickle cell results", str(cm.exception))
        self.conn.rollback()
        self.conn.execute("UPDATE sickle_tests SET void_reason = 'wrong_person', voided_at = '2026-12-08' WHERE patient_id = 1")
        self.tst(1, "SS", -3)
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()

    def test_anonymise_clears(self):
        self.tst(1, "SS", -5, ref="S-9")
        self.review(1, note="Fine")
        self.tst(2, "SS", -5, ref="S-8")
        self.review(2, note="Kept")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT patient_id, sample_ref FROM sickle_tests ORDER BY patient_id")], [(1, ""), (2, "S-8")])
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT patient_id, note FROM sickle_reviews ORDER BY patient_id")], [(1, ""), (2, "Kept")])


class Pages(Svc):
    def test_pages(self):
        asst = self.login("asst")
        self.assertIn("/sickle/patient/2", self.page(asst, "/patients/2"))
        self.assertIn("/sickle", self.page(asst, "/registers"))
        page = self.page(asst, "/sickle/patient/2")
        self.assertIn("Record the test", page)
        self.assertNotIn("Record the review", page)
        bad = self.post(asst, "/sickle/patient/2/test", {"method": "hplc", "result": "SZ", "tested_on": iso(0)}, follow_redirects=True)
        self.assertIn("Pick the result", bad.get_data(as_text=True))
        self.post(asst, "/sickle/patient/2/test", {"method": "newborn_screen", "result": "SS", "tested_on": iso(0), "sample_ref": "<b>S1</b>"})
        page = self.page(asst, "/sickle/patient/2")
        for word in ("HbSS (sickle cell anaemia)", "Record the review", "A second test on another day", "125 mg", "&lt;b&gt;S1&lt;/b&gt;"):
            self.assertIn(word, page)
        self.post(asst, "/sickle/patient/2/review", {"penicillin": "taking", "hydroxyurea": "offered", "tcd": "205", "seen_on": iso(0), "note": "<i>ok</i>"})
        self.assertEqual(self.conn.execute("SELECT tcd_cm_s FROM sickle_reviews").fetchone()[0], 205)
        page = self.page(asst, "/sickle/patient/2")
        self.assertIn("Elevated (200 cm/s or more)", page)
        self.assertIn("&lt;i&gt;ok&lt;/i&gt;", page)
        bad = self.post(asst, "/sickle/patient/2/review", {"penicillin": "taking", "hydroxyurea": "offered", "tcd": "fast", "seen_on": iso(-1)}, follow_redirects=True)
        self.assertIn("cm a second", bad.get_data(as_text=True))
        board = self.page(asst, "/sickle")
        for word in ("Kofi Young", "Refer to a specialist", "Over a period"):
            self.assertIn(word, board)
        t = self.conn.execute("SELECT id FROM sickle_tests").fetchone()[0]
        r = self.conn.execute("SELECT id FROM sickle_reviews").fetchone()[0]
        dent = self.login("dent")
        self.post(dent, f"/sickle/review/{r}/strike", {"reason": "duplicate"})
        self.post(dent, f"/sickle/test/{t}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sickle_tests WHERE void_reason = ''").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sickle_reviews WHERE void_reason = ''").fetchone()[0], 0)
        for url in ("/sickle/patient/3/test", "/sickle/patient/3/review", "/sickle/test/9999/strike", "/sickle/review/9999/strike"):
            self.assertEqual(self.post(asst, url, {"reason": "duplicate"}).status_code, 404, url)
        self.assertEqual(asst.get("/sickle/patient/3").status_code, 404)
        self.assertIn("Pick at most two years", self.page(asst, f"/sickle?start={iso(-800)}&end={iso(0)}"))
        self.assertNotEqual(self.login("desk").get("/sickle").status_code, 200)


class Gaps(Svc):
    def test_struck_tcd_left_out(self):
        self.conn.execute("UPDATE patients SET dob = '2018-01-01' WHERE id = 1")
        self.conn.commit()
        self.tst(1, "SS", -100)
        self.tst(1, "SS", -90)
        self.review(1, "stopped", "taking", 160, on=-10)
        r = self.review(1, "stopped", "taking", 205, on=-1)
        SC.strike_review(self.conn, self.clinic, self.user("dent"), r, "wrong_value", now=day())
        self.conn.commit()
        self.assertEqual(self.dues(1), [])

    def test_report_counts_conditional_tcd(self):
        self.tst(2, "SC", -10)
        self.review(2, "not_taking", "not_offered", 180, on=0)
        self.assertEqual(SC.report(self.conn, self.clinic, iso(-10), iso(0))["tcd_high"], 1)
