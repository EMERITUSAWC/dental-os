"""v0.149: cervical cancer screening register: HPV DNA, VIA or cytology; first screen from 30 (25 on the HIV register); routine intervals
(HPV 5 years, 3 for a woman living with HIV, VIA or cytology 3); treatment after a positive screen, retest 12 months after treatment, 24 months
after a negative triage (12 on the HIV register); stop after 50 with two negatives in a row (WHO, 2021). Board, report, merge, pages. All data
here is made up."""
from tests.test_v148 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import cervical as CV, hiv as H, merge


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1990-06-01', gender = 'Female' WHERE id = 1")      # 36 on the test day
        self.conn.commit()

    def scr(self, result="negative", on=0, method="hpv_dna", pid=1, triage=""):
        s = CV.add_screen(self.conn, self.clinic, self.user("asst"), pid, method, result, iso(on), triage, now=day())
        self.conn.commit()
        return s

    def nxt(self, pid=1):
        c = CV.for_patient(self.conn, self.clinic, pid, now=day())
        return c["next"], c["next_on"].isoformat() if c["next_on"] else None

    def crefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM cervical_screens ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(CV.CervicalError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM cervical_screens ORDER BY id")], snap)
        return str(cm.exception)


class Schedule(Svc):
    def test_first_screen(self):
        self.assertEqual(self.nxt(), ("first", "2020-06-01"))
        self.conn.execute("UPDATE patients SET dob = '2001-06-01' WHERE id = 1")
        self.conn.commit()
        self.assertEqual(self.nxt(), ("first", "2031-06-01"))
        H.open_case(self.conn, self.clinic, self.user("asst"), 1, iso(-30), None, "", now=day())
        self.conn.commit()
        self.assertEqual(self.nxt(), ("first", "2026-06-01"))
        self.assertTrue(CV.for_patient(self.conn, self.clinic, 1, now=day())["now"])
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 1")
        self.conn.commit()
        self.assertEqual(self.nxt(), (None, None))

    def test_routine_intervals(self):
        s = self.scr("negative", -10, "hpv_dna")
        self.assertEqual(self.nxt(), ("routine", "2031-11-28"))
        self.assertFalse(CV.for_patient(self.conn, self.clinic, 1, now=day())["now"])
        self.scr("negative", -5, "via")
        self.assertEqual(self.nxt(), ("routine", "2029-12-03"))
        self.scr("negative", -1, "cytology")
        self.assertEqual(self.nxt(), ("routine", "2029-12-07"))
        H.open_case(self.conn, self.clinic, self.user("asst"), 1, iso(-30), None, "", now=day())
        self.conn.commit()
        self.scr("negative", 0, "hpv_dna")
        self.assertEqual(self.nxt(), ("routine", "2029-12-08"))
        self.assertTrue(s)

    def test_positive_treatment_and_retest(self):
        s = self.scr("positive", -20, "via")
        self.assertEqual(self.nxt(), ("treat", iso(-20)))
        CV.treat(self.conn, self.clinic, self.user("asst"), s, "thermal_ablation", iso(-20), now=day())
        self.conn.commit()
        self.assertEqual(self.nxt(), ("retest_treated", "2027-11-18"))
        s2 = self.scr("suspected_cancer", -2, "via")
        self.assertEqual(self.nxt(), ("refer", iso(-2)))
        CV.treat(self.conn, self.clinic, self.user("asst"), s2, "referred", iso(0), now=day())
        self.conn.commit()
        self.assertEqual(self.nxt(), ("retest_treated", "2027-12-08"))

    def test_triage(self):
        self.scr("positive", -10, "hpv_dna", triage="negative")
        self.assertEqual(self.nxt(), ("retest_triage", "2028-11-28"))
        H.open_case(self.conn, self.clinic, self.user("asst"), 1, iso(-30), None, "", now=day())
        self.conn.commit()
        self.assertEqual(self.nxt(), ("retest_triage", "2027-11-28"))
        self.scr("positive", -1, "hpv_dna", triage="positive")
        self.assertEqual(self.nxt(), ("treat", iso(-1)))
        self.scr("positive", 0, "hpv_dna")
        self.assertEqual(self.nxt(), ("treat", iso(0)))

    def test_stop_after_fifty(self):
        self.conn.execute("UPDATE patients SET dob = '1975-01-01' WHERE id = 1")       # 51
        self.conn.commit()
        self.scr("negative", -400, "via")
        self.assertEqual(self.nxt()[0], "routine")
        self.scr("negative", -10, "via")
        self.assertEqual(self.nxt(), (None, None))
        self.conn.execute("UPDATE patients SET dob = '1976-12-08' WHERE id = 1")       # exactly 50
        self.conn.commit()
        self.assertEqual(self.nxt()[0], "routine")
        self.conn.execute("UPDATE patients SET dob = '1975-01-01' WHERE id = 1")
        self.conn.commit()
        s = self.scr("positive", -5, "via")
        CV.treat(self.conn, self.clinic, self.user("asst"), s, "cryotherapy", iso(-5), now=day())
        self.scr("negative", 0, "via")
        self.assertEqual(self.nxt()[0], "routine")                       # the one before the last was treated, not negative
        self.conn.execute("UPDATE cervical_screens SET void_reason = 'duplicate', voided_at = '2026-12-08' WHERE id = ?", (s,))
        self.conn.commit()
        self.assertEqual(self.nxt(), (None, None))                        # struck screens are left out

    def test_struck_and_triage_negative_before(self):
        self.conn.execute("UPDATE patients SET dob = '1975-01-01' WHERE id = 1")
        self.conn.commit()
        self.scr("positive", -30, "hpv_dna", triage="negative")
        self.scr("negative", -1, "hpv_dna")
        self.assertEqual(self.nxt(), ("routine", "2031-12-07"))


class Checks(Svc):
    def test_screen_checks(self):
        asst = self.user("asst")
        self.assertIn("clinical staff", self.crefused(CV.add_screen, self.user("desk"), 1, "via", "negative", iso(0)))
        for args, words in (((9999, "via", "negative", iso(0)), "not found"), ((3, "via", "negative", iso(0)), "not found"),
                            ((2, "via", "negative", iso(0)), "for women"), ((1, "pap", "negative", iso(0)), "screening test"),
                            ((1, "via", "unclear", iso(0)), "the result"), ((1, "via", "negative", iso(1)), "future"),
                            ((1, "via", "negative", "8 Dec"), "2026-12-31"), ((1, "via", "negative", "1990-05-31"), "before the date of birth"),
                            ((1, "via", "positive", iso(0), "negative"), "triage"), ((1, "hpv_dna", "negative", iso(0), "negative"), "triage"),
                            ((1, "hpv_dna", "positive", iso(0), "maybe"), "triage"), ((1, "hpv_dna", "suspected_cancer", iso(0)), "positive or negative")):
            self.assertIn(words, self.crefused(CV.add_screen, asst, *args))
        self.scr(on=0)
        self.assertIn("already a screen", self.crefused(CV.add_screen, asst, 1, "via", "negative", iso(0)))
        CV.add_screen(self.conn, self.clinic, asst, 1, "via", "negative", None, None, now=day() - __import__("datetime").timedelta(days=1))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT screened_on, triage FROM cervical_screens ORDER BY id DESC").fetchone()[:], (iso(-1), ""))
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.assertIn("anonymised", self.crefused(CV.add_screen, asst, 1, "via", "negative", iso(-3)))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'cervical.screen' ORDER BY id DESC").fetchone()[0], "via")

    def test_treat_and_strike_checks(self):
        asst, dent = self.user("asst"), self.user("dent")
        neg = self.scr("negative", -10)
        tri = self.scr("positive", -9, triage="negative")
        pos = self.scr("positive", -5, "via")
        self.assertIn("clinical staff", self.crefused(CV.treat, self.user("desk"), pos, "cryotherapy", iso(0)))
        for sid, args, words in ((neg, ("cryotherapy", iso(0)), "positive screen"), (tri, ("cryotherapy", iso(0)), "positive screen"),
                                 (pos, ("burn", iso(0)), "from the list"), (pos, ("cryotherapy", iso(-6)), "before the screen"),
                                 (pos, ("cryotherapy", iso(1)), "future"), (9999, ("cryotherapy", iso(0)), "not found")):
            self.assertIn(words, self.crefused(CV.treat, asst, sid, *args))
        CV.treat(self.conn, self.clinic, asst, pos, "leep", None, now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT treatment, treated_on FROM cervical_screens WHERE id = ?", (pos,)).fetchone()[:], ("leep", iso(0)))
        self.assertIn("already recorded", self.crefused(CV.treat, asst, pos, "leep", iso(0)))
        self.assertIn("dentist or a manager", self.crefused(CV.strike, asst, pos, "duplicate"))
        self.assertIn("from the list", self.crefused(CV.strike, dent, pos, "oops"))
        self.assertIn("not found", self.crefused(CV.strike, dent, 9999, "duplicate"))
        CV.strike(self.conn, self.clinic, dent, pos, "duplicate", now=day())
        self.conn.commit()
        self.assertIn("not found", self.crefused(CV.strike, dent, pos, "duplicate"))
        self.assertIn("not found", self.crefused(CV.treat, asst, pos, "leep", iso(0)))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action IN ('cervical.treat', 'cervical.strike') ORDER BY id")],
                         ["leep", "duplicate"])


class Register(Svc):
    def test_board_and_report(self):
        e = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob, gender) VALUES (1,'Esi','Four','+233201112299','1985-01-01','Female')").lastrowid
        f = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1,'Afua','Five','+233201112298','2010-01-01')").lastrowid
        self.conn.commit()
        b = CV.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["id"], r["due"]) for r in b["rows"]], [(e, "first"), (1, "first")])
        self.assertEqual((b["aged"], b["covered"]), (2, 0))
        s = self.scr("positive", -3, "via", pid=e)
        self.scr("negative", -2, "via")
        b = CV.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["id"], r["due"], r["days"]) for r in b["rows"]], [(e, "treat", 3)])
        self.assertEqual((b["aged"], b["covered"]), (2, 2))
        self.conn.execute("UPDATE cervical_screens SET screened_on = '2021-12-08' WHERE patient_id = 1")
        self.conn.commit()
        b = CV.board(self.conn, self.clinic, now=day())
        self.assertEqual(b["covered"], 1)
        self.assertEqual([r["id"] for r in b["rows"]], [e, 1])
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = ?", (e,))
        self.assertEqual([r["id"] for r in CV.board(self.conn, self.clinic, now=day())["rows"]], [1])
        self.conn.rollback()
        self.assertEqual(CV.board(self.conn, self.other, now=day()), {"rows": [], "aged": 0, "covered": 0})
        CV.treat(self.conn, self.clinic, self.user("asst"), s, "thermal_ablation", iso(-3), now=day())
        self.scr("positive", -1, "hpv_dna", pid=e, triage="negative")
        self.conn.commit()
        r = CV.report(self.conn, self.clinic, iso(-10), iso(0))
        self.assertEqual((r["screens"], r["methods"]["via"], r["methods"]["hpv_dna"], r["results"]["positive"], r["needing"], r["treated"], r["same_day"],
                          r["treatments"]["thermal_ablation"]), (2, 1, 1, 2, 1, 1, 1, 1))
        self.assertEqual(CV.report(self.conn, self.clinic, "2021-12-08", "2021-12-08")["screens"], 1)
        for s_, e_, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(CV.CervicalError) as cm:
                CV.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertTrue(f)


class Database(Svc):
    def test_checks_and_merge(self):
        self.scr("negative", 0, "via")
        for sql in ("UPDATE cervical_screens SET triage = 'negative'", "UPDATE cervical_screens SET treatment = 'leep'",
                    "UPDATE cervical_screens SET treatment = 'leep', treated_on = '2026-12-08'", "UPDATE cervical_screens SET method = 'pap'",
                    "INSERT INTO cervical_screens(clinic_id, patient_id, screened_on, method, result, recorded_by) VALUES (1, 1, '2026-12-08', 'via', 'negative', 1)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        e = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob, gender) VALUES (1,'Esi','Four','+233201112299','1985-01-01','Female')").lastrowid
        self.conn.commit()
        self.scr("negative", 0, "via", pid=e)
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, e, confirm=True)
        self.assertIn("cervical screen", str(cm.exception))
        self.conn.rollback()
        self.conn.execute("UPDATE cervical_screens SET screened_on = ? WHERE patient_id = ?", (iso(-1), e))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, e, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM cervical_screens WHERE patient_id = 1").fetchone()[0], 2)


class Pages(Svc):
    def test_pages(self):
        asst = self.login("asst")
        self.assertIn("/cervical/patient/1", self.page(asst, "/patients/1"))
        self.assertNotIn("/cervical/patient/2", self.page(asst, "/patients/2"))
        self.assertIn("/cervical", self.page(asst, "/registers"))
        page = self.page(asst, "/cervical/patient/1")
        self.assertIn("First screen", page)
        bad = self.post(asst, "/cervical/patient/1", {"method": "via", "result": "positive", "screened_on": iso(0), "triage": "negative"}, follow_redirects=True)
        self.assertIn("triage", bad.get_data(as_text=True))
        self.post(asst, "/cervical/patient/1", {"method": "via", "result": "positive", "screened_on": iso(0), "triage": ""})
        s = self.conn.execute("SELECT id FROM cervical_screens").fetchone()[0]
        page = self.page(asst, "/cervical/patient/1")
        for word in ("Treatment after a positive screen", "Record the treatment"):
            self.assertIn(word, page)
        self.assertIn("Ama Mensah", self.page(asst, "/cervical"))
        self.post(asst, f"/cervical/screen/{s}/treat", {"treatment": "thermal_ablation", "treated_on": iso(0)})
        self.assertEqual(self.conn.execute("SELECT treatment FROM cervical_screens").fetchone()[0], "thermal_ablation")
        self.assertIn("Retest 12 months after treatment", self.page(asst, "/cervical/patient/1"))
        self.assertIn("Treated on the day of the screen", self.page(asst, f"/cervical?start={iso(-10)}&end={iso(0)}"))
        self.assertIn("Pick at most two years", self.page(asst, f"/cervical?start={iso(-800)}&end={iso(0)}"))
        self.post(self.login("dent"), f"/cervical/screen/{s}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM cervical_screens").fetchone()[0], "duplicate")
        for url in ("/cervical/patient/3", "/cervical/screen/9999/treat", "/cervical/screen/9999/strike"):
            self.assertEqual(self.post(asst, url, {"reason": "duplicate"}).status_code, 404, url)
        self.assertEqual(asst.get("/cervical/patient/3").status_code, 404)
        self.assertNotEqual(self.login("desk").get("/cervical").status_code, 200)


class Gaps(Svc):
    def test_untreated_positive_before_is_not_a_negative(self):
        self.conn.execute("UPDATE patients SET dob = '1975-01-01' WHERE id = 1")
        self.conn.commit()
        self.scr("positive", -400, "via")
        self.scr("negative", -10, "via")
        self.assertEqual(self.nxt()[0], "routine")

    def test_struck_hiv_case_does_not_count(self):
        self.conn.execute("UPDATE patients SET dob = '2001-06-01' WHERE id = 1")
        self.conn.commit()
        c = H.open_case(self.conn, self.clinic, self.user("asst"), 1, iso(-30), None, "", now=day())
        self.conn.commit()
        self.assertEqual(self.nxt(), ("first", "2026-06-01"))
        H.strike_case(self.conn, self.clinic, self.user("dent"), c, "wrong_person", now=day())
        self.conn.commit()
        self.assertEqual(self.nxt(), ("first", "2031-06-01"))
