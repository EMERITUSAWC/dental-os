"""v0.129: the malaria test-and-treat register: suspected cases with the test, result, severity, treatment and referral; WHO-based checks; the
cases of the last week and the report. All data here is made up."""
from tests.test_v115 import Svc as Base, day, iso
from dental_os.services import malaria as MAL, merge, privacy


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-1000),))      # about 2 years 9 months
        self.conn.execute("UPDATE patients SET dob = '1990-08-08' WHERE id = 1")
        self.conn.commit()

    def case(self, pid=1, test="rdt", result="positive", treatment="act", severity="uncomplicated", on=None, user="dent", **kw):
        c = MAL.record(self.conn, self.clinic, self.user(user), pid, test, result, treatment, severity=severity, seen_on=on, now=day(), **kw)
        self.conn.commit()
        return c

    def refused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM malaria_cases ORDER BY id")]
        with self.assertRaises(MAL.MalariaError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM malaria_cases ORDER BY id")], snap)
        return str(cm.exception)

    def bad(self, **kw):
        a = dict(pid=1, test="rdt", result="positive", treatment="act", severity="uncomplicated")
        a.update(kw)
        return self.refused(MAL.record, self.conn, self.clinic, self.user(), a.pop("pid"), a.pop("test"), a.pop("result"), a.pop("treatment"), now=day(), **a)


class Record(Svc):
    def test_a_case_is_stored(self):
        c = self.case(on=iso(-1), pregnant=True, referred=True, note=" Fever. ")
        r = self.conn.execute("SELECT * FROM malaria_cases WHERE id = ?", (c,)).fetchone()
        self.assertEqual((r["seen_on"], r["age_years"], r["pregnant"], r["test"], r["result"], r["severity"], r["treatment"], r["referred"], r["note"]),
                         (iso(-1), 36, 1, "rdt", "positive", "uncomplicated", "act", 1, "Fever."))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'malaria.case'").fetchone()[0], "positive")
        n = self.case(pid=2, test="microscopy", result="negative", treatment="none", severity="")
        self.assertEqual(self.conn.execute("SELECT age_years, severity FROM malaria_cases WHERE id = ?", (n,)).fetchone()[:], (2, ""))
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 1")
        self.conn.commit()
        u = self.case(test="none", result="not_done", severity="severe", treatment="rectal_artesunate", referred=True)
        self.assertIsNone(self.conn.execute("SELECT age_years FROM malaria_cases WHERE id = ?", (u,)).fetchone()[0])

    def test_the_age_on_the_birthday(self):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", ("2021-12-08",))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT age_years FROM malaria_cases WHERE id = ?", (self.case(pid=2),)).fetchone()[0], 5)
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", ("2021-12-09",))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT age_years FROM malaria_cases WHERE id = ?", (self.case(pid=2, on=iso(-1)),)).fetchone()[0], 4)

    def test_bad_cases_are_refused(self):
        for kw, words in (({"pid": 9999}, "not found"), ({"pid": 3}, "not found"), ({"seen_on": iso(1)}, "future"), ({"test": "smell"}, "the test"),
                          ({"result": "maybe"}, "the result"), ({"test": "none"}, "Not tested"), ({"result": "not_done"}, "Not tested"),
                          ({"result": "negative", "severity": "severe"}, "no severity"), ({"severity": ""}, "uncomplicated or severe"),
                          ({"severity": "mild"}, "uncomplicated or severe"), ({"treatment": "herbs"}, "the treatment"), ({"referred": 1}, "referral"),
                          ({"pregnant": "yes"}, "pregnancy"), ({"note": "x" * 301}, "300"), ({"seen_on": "soon"}, "2026-12-31"),
                          ({"pid": 2, "seen_on": iso(-1001)}, "before the birth")):
            self.assertIn(words, self.bad(**kw))
        self.case(note="x" * 300)
        self.assertIn("already recorded", self.bad())
        self.case(on=iso(-1))
        self.case(pid=2, result="negative", severity=None, treatment="none", on=iso(-1000))
        self.conn.execute("UPDATE patients SET anonymised_on = ? WHERE id = 2", (iso(0),))
        self.assertIn("anonymised", self.bad(pid=2))

    def test_strike(self):
        c = self.case(user="asst")
        self.assertIn("Only the person", self.refused(MAL.strike, self.conn, self.clinic, self.user("desk"), c, "duplicate", now=day()))
        self.assertIn("Pick why", self.refused(MAL.strike, self.conn, self.clinic, self.user("asst"), c, "bored", now=day()))
        MAL.strike(self.conn, self.clinic, self.user("asst"), c, "duplicate", now=day())
        self.conn.commit()
        r = self.conn.execute("SELECT void_reason, voided_at, voided_by FROM malaria_cases WHERE id = ?", (c,)).fetchone()
        self.assertEqual(tuple(r), ("duplicate", iso(0), self.user("asst")["id"]))
        self.assertIn("not found", self.refused(MAL.strike, self.conn, self.clinic, self.user(), c, "duplicate", now=day()))
        self.assertIn("not found", self.refused(MAL.strike, self.conn, self.clinic, self.user(), 9999, "duplicate", now=day()))
        self.case()                                                   # the day is free again
        MAL.strike(self.conn, self.clinic, self.user("mgr"), self.conn.execute("SELECT MAX(id) FROM malaria_cases").fetchone()[0], "other", now=day())


class Marks(Svc):
    def test_each_mark(self):
        def m(**kw):
            r = {"test": "rdt", "result": "positive", "severity": "uncomplicated", "treatment": "act", "referred": 0}
            r.update(kw)
            return MAL.marks_of(r)
        self.assertEqual(m(), [])
        self.assertEqual(m(test="none", result="not_done", treatment="act"), ["untested"])
        self.assertEqual(m(test="none", result="not_done", treatment="none"), [])
        self.assertEqual(m(result="negative", severity="", treatment="other_antimalarial"), ["negative_treated"])
        self.assertEqual(m(result="negative", severity="", treatment="none"), [])
        self.assertEqual(m(treatment="other_antimalarial"), ["no_act"])
        self.assertEqual(m(treatment="none"), ["no_act"])
        self.assertEqual(m(test="none", result="not_done", treatment="none", severity="uncomplicated"), [])
        self.assertEqual(m(severity="severe", treatment="act"), ["severe_unmanaged"])
        self.assertEqual(m(severity="severe", treatment="artesunate_injection"), [])
        self.assertEqual(m(severity="severe", treatment="artemether_injection"), [])
        self.assertEqual(m(severity="severe", treatment="rectal_artesunate", referred=1), [])
        self.assertEqual(m(severity="severe", treatment="rectal_artesunate"), ["severe_unmanaged"])
        self.assertEqual(m(test="none", result="not_done", severity="severe", treatment="act"), ["untested", "severe_unmanaged"])


class Show(Svc):
    def test_recent_and_the_patient_page(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Esi','Four','+233201112299')")
        self.case(pid=1, on=iso(-6), treatment="other_antimalarial")
        self.case(pid=2, on=iso(-7))                                   # just outside the 7 days
        x = self.case(pid=4, on=iso(-1))
        self.case(pid=4, on=iso(-2), result="negative", severity="", treatment="none")
        MAL.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.conn.commit()
        d = MAL.recent(self.conn, self.clinic, now=day())
        self.assertEqual(([(r["patient_id"], r["seen_on"], r["marks"]) for r in d["rows"]], d["since"]),
                         ([(4, iso(-2), []), (1, iso(-6), ["no_act"])], iso(-6)))
        self.conn.execute("UPDATE patients SET anonymised_on = ? WHERE id = 1", (iso(0),))
        self.assertEqual([r["patient_id"] for r in MAL.recent(self.conn, self.clinic, now=day())["rows"]], [4])
        self.assertEqual(MAL.recent(self.conn, dict(self.other), now=day())["rows"], [])
        rows = MAL.for_patient(self.conn, self.clinic, 4)
        self.assertEqual([(r["seen_on"], r["marks"]) for r in rows], [(iso(-1), []), (iso(-2), [])])
        y = self.case(pid=4, on=iso(-3), treatment="none")
        self.assertEqual([r["marks"] for r in MAL.for_patient(self.conn, self.clinic, 4) if r["id"] == y], [["no_act"]])
        MAL.strike(self.conn, self.clinic, self.user(), y, "duplicate", now=day())
        self.assertEqual([r["marks"] for r in MAL.for_patient(self.conn, self.clinic, 4) if r["id"] == y], [[]])

    def test_the_report(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Esi','Four','+233201112299')")
        self.case(pid=1, on=iso(-5), pregnant=True)                                                     # positive, adult, pregnant
        self.case(pid=2, on=iso(-5), test="microscopy", severity="severe", treatment="act")            # positive under 5, severe unmanaged
        self.case(pid=4, on=iso(-5), result="negative", severity="", treatment="act")                  # negative treated
        self.case(pid=4, on=iso(-4), test="none", result="not_done", severity="uncomplicated", treatment="act", referred=True)  # untested treated
        self.case(pid=1, on=iso(-3), result="negative", severity="", treatment="none")
        x = self.case(pid=2, on=iso(-1))
        MAL.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.conn.commit()
        r = MAL.report(self.conn, self.clinic, iso(-30), iso(0))
        self.assertEqual({k: r[k] for k in ("suspected", "tested", "rdt", "microscopy", "positive", "positive_under_5", "positive_pregnant", "severe",
                                            "referred", "tested_pct", "positivity_pct")},
                         {"suspected": 5, "tested": 4, "rdt": 3, "microscopy": 1, "positive": 2, "positive_under_5": 1, "positive_pregnant": 1,
                          "severe": 1, "referred": 1, "tested_pct": 80, "positivity_pct": 50})
        self.assertEqual(r["marks"], {"untested": 1, "negative_treated": 1, "no_act": 0, "severe_unmanaged": 1})
        self.assertEqual(MAL.report(self.conn, self.clinic, iso(-4), iso(-3))["suspected"], 2)
        e = MAL.report(self.conn, self.clinic, iso(-1), iso(0))
        self.assertEqual((e["suspected"], e["tested_pct"], e["positivity_pct"]), (0, None, None))
        self.assertEqual(MAL.report(self.conn, dict(self.other), iso(-30), iso(0))["suspected"], 0)
        self.assertEqual(MAL.report(self.conn, self.clinic, iso(-731), iso(0))["suspected"], 5)
        for a, b, words in ((iso(0), iso(-1), "end date"), (iso(-732), iso(0), "two years"), ("x", iso(0), "2026-12-31")):
            with self.assertRaises(MAL.MalariaError) as cm:
                MAL.report(self.conn, self.clinic, a, b)
            self.assertIn(words, str(cm.exception))


class DatabasePrivacyMerge(Svc):
    def test_the_database_refuses_bad_rows(self):
        base = "INSERT INTO malaria_cases(clinic_id, patient_id, seen_on, test, result, severity, treatment"
        for sql in (f"{base}) VALUES (1,1,'x','none','positive','severe','act')", f"{base}) VALUES (1,1,'x','rdt','not_done','severe','act')",
                    f"{base}) VALUES (1,1,'x','rdt','negative','severe','act')", f"{base}) VALUES (1,1,'x','rdt','positive','','act')",
                    f"{base}) VALUES (1,1,'x','rdt','positive','severe','herbs')", f"{base}, void_reason) VALUES (1,1,'x','rdt','positive','severe','act','other')"):
            with self.subTest(sql=sql[-50:]):
                with self.assertRaises(Exception):
                    self.conn.execute(sql)
                self.conn.rollback()
        self.conn.execute(f"{base}) VALUES (1,1,'x','rdt','negative','','none')")
        with self.assertRaises(Exception):
            self.conn.execute(f"{base}) VALUES (1,1,'x','rdt','negative','','none')")
        self.conn.rollback()

    def test_privacy_and_merge(self):
        self.assertIn("malaria_cases", privacy.DIRECT)
        self.case(pid=1, on=iso(-2), note="Private words")
        self.case(pid=2, on=iso(-2))
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("malaria case on the same day", str(cm.exception))
        self.conn.rollback()
        MAL.strike(self.conn, self.clinic, self.user(), self.conn.execute("SELECT id FROM malaria_cases WHERE patient_id = 2").fetchone()[0], "duplicate", now=day())
        self.case(pid=2, on=iso(-1))
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM malaria_cases WHERE patient_id = 1").fetchone()[0], 3)
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT note FROM malaria_cases")}, {""})


class Pages(Svc):
    def test_record_and_see(self):
        dent = self.login("dent")
        self.assertIn("/malaria/patient/1", self.page(dent, "/patients/1/problems"))
        self.post(dent, "/malaria/patient/1/case", {"seen_on": "", "test": "rdt", "result": "positive", "severity": "uncomplicated",
                                                    "treatment": "other_antimalarial", "referred": "1", "note": "<b>n</b>"})
        r = self.conn.execute("SELECT * FROM malaria_cases").fetchone()
        self.assertEqual((r["test"], r["result"], r["severity"], r["treatment"], r["referred"], r["pregnant"]),
                         ("rdt", "positive", "uncomplicated", "other_antimalarial", 1, 0))
        page = self.page(dent, "/malaria/patient/1")
        for word in ("Confirmed uncomplicated case without an ACT", "&lt;b&gt;n&lt;/b&gt;"):
            self.assertIn(word, page)
        self.assertIn("Ama Mensah", self.page(dent, "/malaria"))
        self.assertIn("/malaria", self.page(dent, "/registers"))
        self.assertIn("Suspected cases", self.page(dent, "/malaria/report"))
        self.post(dent, f"/malaria/case/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM malaria_cases").fetchone()[0], "duplicate")

    def test_bad_input_and_who_is_kept_out(self):
        dent = self.login("dent")
        r = self.post(dent, "/malaria/patient/1/case", {"test": "rdt", "result": "negative", "severity": "severe", "treatment": "none"}, follow_redirects=True)
        self.assertIn("A negative test has no severity.", r.get_data(as_text=True))
        self.assertIn("The end date", self.page(dent, f"/malaria/report?start={iso(0)}&end={iso(-1)}"))
        self.assertNotEqual(self.login("desk").get("/malaria").status_code, 200)
        self.assertEqual(self.post(dent, "/malaria/case/9999/strike", {"reason": "duplicate"}).status_code, 404)
        self.assertEqual(dent.get("/malaria/patient/9999").status_code, 404)


class Edges(Svc):
    def test_report_edges(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1,'Yaw','Five','+233201112299','2021-12-01')")
        self.case(pid=4, on=iso(-2))                                                            # positive, aged exactly 5
        self.case(pid=1, on=iso(-2), result="negative", severity="", treatment="none", pregnant=True)
        self.case(pid=2, on=iso(-2), test="none", result="not_done", severity="severe", treatment="artesunate_injection")
        r = MAL.report(self.conn, self.clinic, iso(-30), iso(0))
        self.assertEqual((r["positive"], r["positive_under_5"], r["positive_pregnant"], r["severe"]), (1, 0, 0, 1))

    def test_same_day_cases_newest_first(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Esi','Four','+233201112299')")
        a = self.case(pid=4, on=iso(-1))
        b = self.case(pid=1, on=iso(-1))
        self.assertEqual([r["id"] for r in MAL.recent(self.conn, self.clinic, now=day())["rows"]], [b, a])

    def test_recent_goes_by_date_not_by_when_typed(self):
        a = self.case(pid=1, on=iso(-1))
        b = self.case(pid=2, on=iso(-3))
        self.assertEqual([r["id"] for r in MAL.recent(self.conn, self.clinic, now=day())["rows"]], [a, b])
