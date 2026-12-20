"""v0.126: the TB treatment register: cases with site, confirmation, history and HIV status; bacteriological tests; WHO outcomes; the open-case
register and the cohort report. All data here is made up."""
from tests.test_v115 import Svc as Base, day, iso
from dental_os.services import merge, privacy, tb as TB


class Svc(Base):
    def case(self, pid=1, start=None, site="pulmonary", confirmed=True, history="new", hiv="negative", user="dent", **kw):
        c = TB.register(self.conn, self.clinic, self.user(user), pid, start or iso(-200), site, confirmed, history, hiv=hiv, now=day(), **kw)
        self.conn.commit()
        return c

    def lab(self, case, kind="microscopy", result="negative", on=None, user="dent"):
        t = TB.add_test(self.conn, self.clinic, self.user(user), case, kind, result, tested_on=on, now=day())
        self.conn.commit()
        return t

    def close(self, case, outcome, on=None, user="dent"):
        TB.close(self.conn, self.clinic, self.user(user), case, outcome, outcome_on=on, now=day())
        self.conn.commit()

    def refused(self, fn, *a, **kw):
        snap = [[tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("tb_cases", "tb_tests")]
        with self.assertRaises(TB.TBError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([[tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("tb_cases", "tb_tests")], snap)
        return str(cm.exception)

    def reg(self, **kw):
        a = dict(pid=1, started_on=iso(-10), site="pulmonary", confirmed=False, history="new", hiv="unknown")
        a.update(kw)
        pid, start, site, conf, hist = a.pop("pid"), a.pop("started_on"), a.pop("site"), a.pop("confirmed"), a.pop("history")
        return TB.register(self.conn, self.clinic, self.user(), pid, start, site, conf, hist, now=day(), **a)


class Register(Svc):
    def test_a_case_is_stored_and_logged_without_hiv(self):
        c = self.case(start=iso(-30), registered_on=iso(-28), hiv="positive", note=" Lives far. ")
        r = self.conn.execute("SELECT * FROM tb_cases WHERE id = ?", (c,)).fetchone()
        self.assertEqual((r["registered_on"], r["started_on"], r["site"], r["confirmed"], r["history"], r["hiv"], r["note"], r["outcome"]),
                         (iso(-28), iso(-30), "pulmonary", 1, "new", "positive", "Lives far.", ""))
        details = [x[0] for x in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'tb.%'")]
        self.assertEqual(details, ["pulmonary"])
        self.assertEqual(self.case(pid=2, start=iso(0))and self.conn.execute("SELECT registered_on FROM tb_cases WHERE patient_id = 2").fetchone()[0], iso(0))

    def test_bad_cases_are_refused(self):
        cases = (({"started_on": iso(1)}, "future"), ({"registered_on": iso(1)}, "future"), ({"started_on": iso(-5), "registered_on": iso(-6)}, "after the case"),
                 ({"started_on": iso(-1099)}, "three years"), ({"site": "lung"}, "site"), ({"confirmed": 1}, "test confirmed"),
                 ({"history": "old"}, "history"), ({"hiv": "maybe"}, "HIV"), ({"note": "x" * 301}, "300"), ({"pid": 9999}, "was not found"),
                 ({"pid": 3}, "was not found"), ({"started_on": "soon"}, "2026-12-31"))
        for kw, words in cases:
            self.assertIn(words, self.refused(self.reg, **kw))
        self.reg(started_on=iso(-1098), note="x" * 300)
        self.conn.commit()
        self.assertIn("already has a TB case", self.refused(self.reg))
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-5),))
        self.assertIn("before the birth", self.refused(self.reg, pid=2, started_on=iso(-6)))
        self.reg(pid=2, started_on=iso(-5))
        self.conn.commit()
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, anonymised_on) VALUES (1,'Gone','Away','+233201112200','2026-12-01')")
        self.assertIn("anonymised", self.refused(self.reg, pid=4))

    def test_a_new_case_after_an_outcome(self):
        c = self.case(start=iso(-300))
        self.close(c, "died", on=iso(-1))
        self.case(start=iso(-1), history="other_previous")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM tb_cases WHERE patient_id = 1").fetchone()[0], 2)


class Tests(Svc):
    def test_tests_and_confirmation(self):
        c = self.case(start=iso(-100), confirmed=False)
        self.lab(c, "molecular", "positive", on=iso(-101))
        r = self.conn.execute("SELECT confirmed FROM tb_cases WHERE id = ?", (c,)).fetchone()[0]
        self.assertEqual(r, 1)
        self.assertEqual([x[0] for x in self.conn.execute("SELECT action FROM audit_log WHERE action LIKE 'tb.%' ORDER BY id")],
                         ["tb.register", "tb.confirm", "tb.test"])
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tb.test'").fetchone()[0], "molecular")
        d = self.case(pid=2, start=iso(-100), confirmed=False)
        self.lab(d, "culture", "negative", on=iso(-101))           # negative: does not confirm
        self.lab(d, "culture", "positive", on=iso(-99))            # after the start: does not confirm
        self.assertEqual(self.conn.execute("SELECT confirmed FROM tb_cases WHERE id = ?", (d,)).fetchone()[0], 0)
        self.lab(d, "culture", "positive", on=iso(-100))           # on the start day: confirms
        self.assertEqual(self.conn.execute("SELECT confirmed FROM tb_cases WHERE id = ?", (d,)).fetchone()[0], 1)

    def test_bad_tests_are_refused(self):
        c = self.case(start=iso(-100), hiv="negative")
        for kw, words in (({"on": iso(1)}, "future"), ({"on": iso(-191)}, "90 days"), ({"kind": "xray"}, "kind of test"), ({"kind": "lf_lam"}, "LF-LAM"),
                          ({"result": "maybe"}, "positive or negative")):
            a = {"kind": "microscopy", "result": "negative", "on": None}
            a.update(kw)
            self.assertIn(words, self.refused(TB.add_test, self.conn, self.clinic, self.user(), c, a["kind"], a["result"], tested_on=a["on"], now=day()))
        self.lab(c, on=iso(-190))
        self.assertIn("not found", self.refused(TB.add_test, self.conn, self.clinic, self.user(), 9999, "microscopy", "negative", now=day()))
        h = self.case(pid=2, start=iso(-10), hiv="positive")
        self.lab(h, "lf_lam", "positive")
        self.close(h, "died")
        self.assertIn("has an outcome", self.refused(TB.add_test, self.conn, self.clinic, self.user(), h, "microscopy", "negative", now=day()))


class Outcomes(Svc):
    def test_cured_needs_confirmed_pulmonary_and_a_response(self):
        c = self.case(start=iso(-200))
        self.assertIn("Cured needs", self.refused(TB.close, self.conn, self.clinic, self.user(), c, "cured", now=day()))
        self.lab(c, result="negative", on=iso(-200))               # on the start day: not after it
        self.assertIn("Cured needs", self.refused(TB.close, self.conn, self.clinic, self.user(), c, "cured", now=day()))
        self.lab(c, result="negative", on=iso(-60))
        self.lab(c, result="positive", on=iso(-30))
        self.assertIn("Cured needs", self.refused(TB.close, self.conn, self.clinic, self.user(), c, "cured", now=day()))
        t = self.lab(c, result="negative", on=iso(-30))             # same day, later: the last word is negative
        self.assertEqual(TB.for_patient(self.conn, self.clinic, 1, now=day())["cases"][0]["meets_cured"], True)
        self.assertIn("meets the definition of cured", self.refused(TB.close, self.conn, self.clinic, self.user(), c, "completed", now=day()))
        TB.strike_test(self.conn, self.clinic, self.user(), t, "wrong_value", now=day())
        self.assertEqual(TB.for_patient(self.conn, self.clinic, 1, now=day())["cases"][0]["meets_cured"], False)
        self.lab(c, result="negative", on=iso(-5))
        self.close(c, "cured", on=iso(-1))
        r = self.conn.execute("SELECT outcome, outcome_on, outcome_by FROM tb_cases WHERE id = ?", (c,)).fetchone()
        self.assertEqual((r[0], r[1], r[2]), ("cured", iso(-1), self.user()["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tb.outcome'").fetchone()[0], "cured")

    def test_cured_is_not_for_unconfirmed_or_extrapulmonary(self):
        for pid, kw in ((1, {"confirmed": False}), (2, {"site": "extrapulmonary"})):
            c = self.case(pid=pid, start=iso(-200), **kw)
            self.lab(c, result="negative", on=iso(-10))
            self.assertIn("Cured needs", self.refused(TB.close, self.conn, self.clinic, self.user(), c, "cured", now=day()))
            self.close(c, "completed")

    def test_other_outcome_rules(self):
        c = self.case(start="2026-09-30")
        for kw, words in (({"outcome": "gone"}, "outcome, from"), ({"on": iso(1)}, "future"), ({"on": "2026-09-29"}, "before treatment"),
                          ({"outcome": "lost", "on": "2026-11-29"}, "2 months")):
            a = {"outcome": "died", "on": None}
            a.update(kw)
            self.assertIn(words, self.refused(TB.close, self.conn, self.clinic, self.user(), c, a["outcome"], outcome_on=a["on"], now=day()))
        self.assertEqual(TB.add_months(day().date() if hasattr(day(), "date") else day(), 0).isoformat()[:4], "2026")
        self.assertEqual(TB.add_months(__import__("datetime").date(2026, 10, 31), 2).isoformat(), "2026-12-31")
        self.assertEqual(TB.add_months(__import__("datetime").date(2026, 12, 31), 2).isoformat(), "2027-02-28")
        self.lab(c, on="2026-11-01")
        self.close(c, "lost", on="2026-11-30")
        self.assertIn("already has an outcome", self.refused(TB.close, self.conn, self.clinic, self.user(), c, "died", now=day()))
        self.assertIn("has an outcome", self.refused(TB.strike_test, self.conn, self.clinic, self.user(), 1, "duplicate", now=day()))

    def test_reopen(self):
        c = self.case(start=iso(-100))
        self.close(c, "failed")
        self.assertIn("dentist or a manager", self.refused(TB.reopen, self.conn, self.clinic, self.user("asst"), c))
        d = self.case(start=iso(-5), history="after_failure")
        self.assertIn("another TB case", self.refused(TB.reopen, self.conn, self.clinic, self.user(), c))
        self.assertIn("has no outcome", self.refused(TB.reopen, self.conn, self.clinic, self.user(), d))
        TB.strike_case(self.conn, self.clinic, self.user(), d, "duplicate", now=day())
        TB.reopen(self.conn, self.clinic, self.user("mgr"), c)
        r = self.conn.execute("SELECT outcome, outcome_on, outcome_by FROM tb_cases WHERE id = ?", (c,)).fetchone()
        self.assertEqual(tuple(r), ("", None, None))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tb.reopen'").fetchone()[0], "failed")


class Strike(Svc):
    def test_strike_case_and_test(self):
        c = self.case(start=iso(-100), user="asst")
        t = self.lab(c, user="asst")
        self.assertIn("Only the person", self.refused(TB.strike_test, self.conn, self.clinic, self.user("desk"), t, "duplicate", now=day()))
        self.assertIn("Pick why", self.refused(TB.strike_test, self.conn, self.clinic, self.user("asst"), t, "bored", now=day()))
        TB.strike_test(self.conn, self.clinic, self.user("asst"), t, "duplicate", now=day())
        self.conn.commit()
        self.assertIn("not found", self.refused(TB.strike_test, self.conn, self.clinic, self.user("asst"), t, "duplicate", now=day()))
        self.assertIn("Only the person", self.refused(TB.strike_case, self.conn, self.clinic, self.user("desk"), c, "duplicate", now=day()))
        TB.strike_case(self.conn, self.clinic, self.user("dent"), c, "wrong_person", now=day())
        self.conn.commit()
        r = self.conn.execute("SELECT void_reason, voided_at, voided_by FROM tb_cases WHERE id = ?", (c,)).fetchone()
        self.assertEqual(tuple(r), ("wrong_person", iso(0), self.user("dent")["id"]))
        self.assertIn("not found", self.refused(TB.strike_case, self.conn, self.clinic, self.user(), c, "duplicate", now=day()))
        self.assertIn("not found", self.refused(TB.close, self.conn, self.clinic, self.user(), c, "died", now=day()))
        self.case(start=iso(-1))                                      # a struck case leaves room for a new one


class Show(Svc):
    def test_board_patient_page_and_months(self):
        self.assertEqual([TB.months_on("2026-10-31", __import__("datetime").date(*d)) for d in ((2026, 11, 30), (2026, 12, 1), (2026, 12, 31))], [0, 1, 2])
        a = self.case(pid=1, start=iso(-100))
        self.lab(a, result="positive", on=iso(-90))
        self.lab(a, result="negative", on=iso(-40))
        t = self.lab(a, result="positive", on=iso(-10))
        TB.strike_test(self.conn, self.clinic, self.user(), t, "duplicate", now=day())
        b = self.case(pid=2, start=iso(-200))
        b_rows = TB.board(self.conn, self.clinic, now=day())["rows"]
        self.assertEqual([(r["patient_id"], r["latest"]["tested_on"] if r["latest"] else None) for r in b_rows], [(2, None), (1, iso(-40))])
        self.close(b, "died")
        self.assertEqual([r["patient_id"] for r in TB.board(self.conn, self.clinic, now=day())["rows"]], [1])
        self.conn.execute("UPDATE patients SET anonymised_on = ? WHERE id = 1", (iso(0),))
        self.assertEqual(TB.board(self.conn, self.clinic, now=day())["rows"], [])
        self.assertEqual(TB.board(self.conn, dict(self.other), now=day())["rows"], [])
        f = TB.for_patient(self.conn, self.clinic, 2, now=day())
        self.assertEqual((f["open"], f["cases"][0]["months"], len(f["cases"][0]["tests"])), (None, None, 0))
        f = TB.for_patient(self.conn, self.clinic, 1, now=day())
        self.assertEqual((f["open"]["id"], [x["tested_on"] for x in f["open"]["tests"]]), (a, [iso(-90), iso(-40), iso(-10)]))

    def test_the_cohort(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Esi','Four','+233201112299')")
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Yaw','Five','+233201112298')")
        a = self.case(pid=1, start=iso(-200), registered_on=iso(-200))
        self.lab(a, on=iso(-10))
        self.close(a, "cured")
        b = self.case(pid=2, start=iso(-150), registered_on=iso(-150), confirmed=False, history="relapse", hiv="positive")
        self.close(b, "completed")
        c = self.case(pid=4, start=iso(-100), registered_on=iso(-100), site="extrapulmonary", confirmed=False, history="relapse", hiv="unknown")
        self.case(pid=5, start=iso(-20), registered_on=iso(-20))
        x = self.case(pid=5 if False else 2, start=iso(-5), registered_on=iso(-5))
        TB.strike_case(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.conn.commit()
        r = TB.cohort(self.conn, self.clinic, iso(-365), iso(0))
        self.assertEqual((r["cases"], r["no_outcome"], r["success"], r["success_pct"]), (4, 2, 2, 50))
        self.assertEqual(r["outcomes"], {"cured": 1, "completed": 1, "failed": 0, "died": 0, "lost": 0, "not_evaluated": 0})
        self.assertEqual(r["by_history"], {"new": 2, "relapse": 2, "after_failure": 0, "after_lost": 0, "other_previous": 0})
        self.assertEqual((r["pulmonary_confirmed"], r["pulmonary_unconfirmed"], r["extrapulmonary"], r["hiv_positive"], r["hiv_unknown"]), (2, 1, 1, 1, 1))
        self.assertEqual(TB.cohort(self.conn, self.clinic, iso(-160), iso(-100))["cases"], 2)
        self.assertEqual(TB.cohort(self.conn, self.clinic, iso(-1), iso(0))["success_pct"], None)
        self.assertEqual(TB.cohort(self.conn, dict(self.other), iso(-365), iso(0))["cases"], 0)
        for a_, b_, words in ((iso(0), iso(-1), "end date"), (iso(-732), iso(0), "two years"), ("x", iso(0), "2026-12-31")):
            with self.assertRaises(TB.TBError) as cm:
                TB.cohort(self.conn, self.clinic, a_, b_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(TB.cohort(self.conn, self.clinic, iso(-731), iso(0))["cases"], 4)
        del c


class DatabasePrivacyMerge(Svc):
    def test_the_database_refuses_bad_rows(self):
        base = "INSERT INTO tb_cases(clinic_id, patient_id, registered_on, started_on, site, confirmed, history"
        for sql in (f"{base}) VALUES (1,1,'x','x','lung',0,'new')", f"{base}, outcome) VALUES (1,1,'x','x','pulmonary',0,'new','cured')",
                    f"{base}, outcome, outcome_on) VALUES (1,1,'x','x','pulmonary',0,'new','cured','x')",
                    f"{base}, outcome, outcome_on) VALUES (1,1,'x','x','extrapulmonary',1,'new','cured','x')",
                    f"{base}, hiv) VALUES (1,1,'x','x','pulmonary',0,'new','maybe')", f"{base}, void_reason) VALUES (1,1,'x','x','pulmonary',0,'new','duplicate')",
                    "INSERT INTO tb_tests(clinic_id, case_id, tested_on, kind, result) VALUES (1,1,'x','xray','positive')"):
            with self.subTest(sql=sql[-40:]):
                if "tb_tests" in sql:
                    self.case()
                with self.assertRaises(Exception):
                    self.conn.execute(sql)
                self.conn.rollback()
        self.conn.execute(f"{base}) VALUES (1,2,'x','x','pulmonary',0,'new')")
        with self.assertRaises(Exception):
            self.conn.execute(f"{base}) VALUES (1,2,'x','x','pulmonary',0,'new')")
        self.conn.rollback()

    def test_privacy_and_merge(self):
        self.assertIn("tb_cases", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["tb_tests"], ("case_id", "tb_cases"))
        c = self.case(pid=2, note="Private words")
        self.lab(c)
        self.case(pid=1)
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("TB case", str(cm.exception))
        self.conn.rollback()
        self.close(c, "died")
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM tb_cases WHERE patient_id = 1").fetchone()[0], 2)
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual([r[0] for r in self.conn.execute("SELECT note FROM tb_cases")], ["", ""])


class Pages(Svc):
    def test_register_test_close_and_see(self):
        dent = self.login("dent")
        self.assertIn("/tb/patient/1", self.page(dent, "/patients/1/problems"))
        self.assertIn("Register a TB case", self.page(dent, "/tb/patient/1"))
        self.post(dent, "/tb/patient/1/register", {"started_on": iso(-100), "registered_on": "", "site": "pulmonary", "confirmed": "1", "history": "new",
                                                   "hiv": "negative", "note": "<b>n</b>"})
        r = self.conn.execute("SELECT * FROM tb_cases").fetchone()
        self.assertEqual((r["site"], r["confirmed"], r["history"], r["hiv"]), ("pulmonary", 1, "new", "negative"))
        self.post(dent, f"/tb/case/{r['id']}/test", {"tested_on": iso(-5), "kind": "microscopy", "result": "negative"})
        page = self.page(dent, "/tb/patient/1")
        for word in ("Meets the definition of cured", "&lt;b&gt;n&lt;/b&gt;", "Microscopy"):
            self.assertIn(word, page)
        self.assertIn("Ama Mensah", self.page(dent, "/tb"))
        self.assertIn("/tb", self.page(dent, "/registers"))
        self.post(dent, f"/tb/case/{r['id']}/outcome", {"outcome": "cured", "outcome_on": ""})
        self.assertEqual(self.conn.execute("SELECT outcome FROM tb_cases").fetchone()[0], "cured")
        self.assertIn("Treatment success", self.page(dent, f"/tb/report?start={iso(-365)}&end={iso(0)}"))
        self.post(self.login("mgr"), f"/tb/case/{r['id']}/reopen", {})
        self.assertEqual(self.conn.execute("SELECT outcome FROM tb_cases").fetchone()[0], "")
        t = self.conn.execute("SELECT id FROM tb_tests").fetchone()[0]
        self.post(dent, f"/tb/test/{t}/strike", {"reason": "duplicate"})
        self.post(dent, f"/tb/case/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM tb_cases").fetchone()[0], "duplicate")

    def test_bad_input_and_who_is_kept_out(self):
        r = self.post(self.login("dent"), "/tb/patient/1/register", {"started_on": iso(-1), "site": "x", "history": "new", "hiv": "unknown"},
                      follow_redirects=True)
        self.assertIn("Pick the site of the disease, from the list.", r.get_data(as_text=True))
        self.assertIn("The end date", self.page(self.login("dent"), f"/tb/report?start={iso(0)}&end={iso(-1)}"))
        self.assertNotEqual(self.login("desk").get("/tb").status_code, 200)
        for url in ("/tb/case/9999/test", "/tb/case/9999/outcome", "/tb/case/9999/strike", "/tb/case/9999/reopen", "/tb/test/9999/strike"):
            self.assertEqual(self.post(self.login("dent"), url, {"reason": "duplicate"}).status_code, 404)
        self.assertEqual(self.login("dent").get("/tb/patient/9999").status_code, 404)


class MoreEdges(Svc):
    def test_a_positive_after_a_negative_on_the_same_day(self):
        c = self.case(start=iso(-100))
        self.lab(c, result="negative", on=iso(-20))
        self.lab(c, result="positive", on=iso(-20))
        self.assertEqual(TB.for_patient(self.conn, self.clinic, 1, now=day())["cases"][0]["meets_cured"], False)

    def test_a_struck_case_is_not_open(self):
        c = self.case(start=iso(-100))
        TB.strike_case(self.conn, self.clinic, self.user(), c, "duplicate", now=day())
        self.conn.commit()
        self.assertIsNone(TB.for_patient(self.conn, self.clinic, 1, now=day())["open"])
        self.assertEqual(TB.board(self.conn, self.clinic, now=day())["rows"], [])
