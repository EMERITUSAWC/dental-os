"""v0.161: VTE risk assessment for people admitted aged 16 or over: an admission assessment and reassessments (VTE and bleeding risk, the plan,
information before prophylaxis), the first dose of drug prophylaxis within 14 hours of the decision to admit, the list of stays waiting, and the
report (NICE NG89). All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import merge, privacy, visits as V, vte as VT


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1980-01-01' WHERE id IN (1, 2)")
        self.conn.commit()

    def person(self, dob="1970-01-01"):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Esi', 'Test', ?, '0200000000')",
                                (dob,)).lastrowid
        self.conn.commit()
        return pid

    def stay(self, pid=1, at=0, kind="inpatient"):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at))
        self.conn.commit()
        return vid

    def ass(self, vid, risk="increased", bleed="not_increased", plan="drug", info=True, at=30, who="dent"):
        a = VT.assess(self.conn, self.clinic, self.user(who), vid, risk, bleed, plan, info, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return a

    def dose(self, vid, at=60):
        VT.first_dose(self.conn, self.clinic, self.user("asst"), vid, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()

    def vrefused(self, fn, *a, **kw):
        tabs = ("vte_assessments", "vte_doses")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", mins(2000))
        with self.assertRaises(VT.VteError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Assess(Svc):
    def test_assess(self):
        vid = self.stay()
        d = self.user("dent")
        ok = ("increased", "not_increased", "drug", True)
        self.assertIn("clinical staff", self.vrefused(VT.assess, self.user("desk"), vid, *ok))
        out = self.reg(pid=2, at=0)
        self.conn.commit()
        for v, words in ((9999, "going on"), (True, "going on"), (str(vid), "going on"), (out, "going on")):
            self.assertIn(words, self.vrefused(VT.assess, d, v, *ok))
        for args, words in ((("high", "not_increased", "drug", True), "VTE risk"), ((None, "not_increased", "drug", True), "VTE risk"),
                            (("increased", "", "drug", True), "bleeding risk"), (("increased", "not_increased", "pills", True), "plan"),
                            (("increased", "not_increased", "drug", False), "information"), (("increased", "not_increased", "both", "yes"), "information"),
                            (("not_increased", "not_increased", "mechanical", True), "only when the VTE risk is increased")):
            self.assertIn(words, self.vrefused(VT.assess, d, vid, *args))
        self.assertIn("before the stay began", self.vrefused(VT.assess, d, vid, *ok, at=stamp(mins(-1))))
        self.assertIn("future", self.vrefused(VT.assess, d, vid, *ok, at=stamp(mins(2001))))
        self.assertIn("2026-12-31 14:30", self.vrefused(VT.assess, d, vid, *ok, at="today"))
        self.conn.execute("UPDATE patients SET dob = '2010-12-09' WHERE id = 1")
        self.assertIn("16 or over", self.vrefused(VT.assess, d, vid, *ok, at=stamp(mins(5))))
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 1")
        self.assertIn("date of birth", self.vrefused(VT.assess, d, vid, *ok))
        self.conn.execute("UPDATE patients SET dob = '2010-12-08' WHERE id = 1")
        self.conn.commit()
        a = self.ass(vid, at=30)
        r = self.conn.execute("SELECT * FROM vte_assessments WHERE id = ?", (a,)).fetchone()
        self.assertEqual((r["kind"], r["vte_risk"], r["bleeding_risk"], r["plan"], r["info_given"], r["assessed_at"], r["patient_id"]),
                         ("admission", "increased", "not_increased", "drug", 1, stamp(mins(30)), 1))
        self.assertIn("last assessment", self.vrefused(VT.assess, d, vid, *ok, at=stamp(mins(29))))
        b = self.ass(vid, "not_increased", "increased", "none", False, at=40)
        self.assertEqual(self.conn.execute("SELECT kind, info_given FROM vte_assessments WHERE id = ?", (b,)).fetchone()[:], ("review", 0))
        self.ass(vid, "increased", "increased", "none", False, at=41)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'vte.%' ORDER BY id")],
                         ["increased, bleeding not_increased, drug", "not_increased, bleeding increased, none", "increased, bleeding increased, none"])
        day = self.stay(pid=2, at=5, kind="day_case")
        self.ass(day, "increased", "not_increased", "mechanical", True, at=6)
        with self.assertRaises(VT.VteError):
            VT.assess(self.conn, self.other, self.user("mgr2"), vid, *ok, now=mins(50))
        self.conn.rollback()

    def test_first_dose(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("No drug prophylaxis", self.vrefused(VT.first_dose, a, vid))
        self.ass(vid, plan="mechanical", at=10)
        self.assertIn("No drug prophylaxis", self.vrefused(VT.first_dose, a, vid))
        self.assertIn("clinical staff", self.vrefused(VT.first_dose, self.user("desk"), vid))
        self.assertIn("going on", self.vrefused(VT.first_dose, a, 9999))
        self.ass(vid, plan="both", at=20)
        self.assertIn("before the assessment", self.vrefused(VT.first_dose, a, vid, at=stamp(mins(19))))
        self.assertIn("future", self.vrefused(VT.first_dose, a, vid, at=stamp(mins(2001))))
        self.dose(vid, at=25)
        r = self.conn.execute("SELECT * FROM vte_doses").fetchone()
        self.assertEqual((r["visit_id"], r["patient_id"], r["given_at"], r["given_by"]), (vid, 1, stamp(mins(25)), a["id"]))
        self.assertIn("already recorded", self.vrefused(VT.first_dose, a, vid))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'vte.first_dose'").fetchone()[0], "")

    def test_decision_to_admit(self):
        ed = self.reg(pid=1, at=0)
        self.see(ed, at=10)
        self.decide(ed, "admit", at=20)
        stay = V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=mins(200))
        self.conn.commit()
        v = V.get(self.conn, 1, stay)
        self.assertEqual(VT.admitted_at(self.conn, 1, v), stamp(mins(20)))
        plain = self.stay(pid=2, at=7)
        self.assertEqual(VT.admitted_at(self.conn, 1, V.get(self.conn, 1, plain)), stamp(mins(7)))


class Lists(Svc):
    def test_worklist(self):
        a = self.stay(pid=1, at=0)
        b = self.stay(pid=2, at=10)
        young = self.stay(pid=self.person("2015-01-01"), at=0)
        nodob = self.stay(pid=self.person(None), at=0)
        out = self.reg(pid=self.person(), at=0)
        self.conn.commit()
        w = VT.worklist(self.conn, self.clinic, now=mins(100))
        self.assertEqual([(v["id"], v["hours"]) for v in w["unassessed"]], [(a, 1), (b, 1)])
        self.assertEqual(w["late"], [])
        self.ass(a, plan="drug", at=20)
        self.ass(b, plan="mechanical", at=20)
        w = VT.worklist(self.conn, self.clinic, now=mins(14 * 60))
        self.assertEqual((w["unassessed"], w["late"]), ([], []))
        w = VT.worklist(self.conn, self.clinic, now=mins(14 * 60 + 1))
        self.assertEqual([(v["id"], v["hours"]) for v in w["late"]], [(a, 14)])
        self.dose(a, at=14 * 60 + 1)
        self.assertEqual(VT.worklist(self.conn, self.clinic, now=mins(14 * 60 + 2))["late"], [])
        self.assertEqual(VT.worklist(self.conn, self.clinic, now=mins(-10))["unassessed"], [])
        self.assertEqual(VT.worklist(self.conn, self.other, now=mins(100)), {"unassessed": [], "late": []})
        self.assertTrue(young and nodob and out)
        f = VT.for_visit(self.conn, 1, a)
        self.assertEqual((len(f["assessments"]), f["dose"]["given_at"]), (1, stamp(mins(14 * 60 + 1))))

    def test_report(self):
        empty = VT.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(empty, {"stays": 0, "assessed": None, "assessed_24h": None, "increased": 0, "informed": None, "drug_planned": 0,
                                 "started_14h": None, "median_hours_to_dose": None})
        s1 = self.stay(pid=1, at=0)
        self.ass(s1, plan="drug", at=60)
        self.dose(s1, at=13 * 60)
        s2 = self.stay(pid=2, at=0)
        self.ass(s2, plan="both", at=25 * 60)
        self.dose(s2, at=26 * 60)
        s3 = self.stay(pid=self.person(), at=1)
        self.ass(s3, "not_increased", "not_increased", "none", False, at=2)
        self.ass(s3, "increased", "not_increased", "drug", True, at=3)
        self.stay(pid=self.person(), at=4)
        self.stay(pid=self.person("2015-01-01"), at=4)
        r = VT.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(r, {"stays": 4, "assessed": 75, "assessed_24h": 50, "increased": 2, "informed": 100, "drug_planned": 2, "started_14h": 50,
                             "median_hours_to_dose": 19.5})
        self.assertEqual(VT.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["stays"], 0)
        self.assertEqual(VT.report(self.conn, self.other, TODAY, TODAY)["stays"], 0)
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(VT.VteError) as cm:
                VT.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(VT.report(self.conn, self.clinic, "2025-12-07", TODAY)["stays"], 4)


class Database(Svc):
    def test_checks_privacy_merge(self):
        vid = self.stay(pid=2)
        a = self.ass(vid, at=10)
        for sql in ("UPDATE vte_assessments SET vte_risk = 'not_increased'", "UPDATE vte_assessments SET info_given = 0",
                    "UPDATE vte_assessments SET plan = 'pills'", "UPDATE vte_assessments SET kind = 'other'",
                    "UPDATE vte_assessments SET bleeding_risk = 'high'", "UPDATE vte_assessments SET info_given = 2"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("""INSERT INTO vte_assessments(clinic_id, patient_id, visit_id, kind, vte_risk, bleeding_risk, plan, assessed_at, assessed_by)
                                 VALUES (1, 2, ?, 'admission', 'not_increased', 'not_increased', 'none', '2026-12-08 10:20', 1)""", (vid,))
        self.conn.rollback()
        self.dose(vid, at=20)
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO vte_doses(clinic_id, patient_id, visit_id, given_at, given_by) VALUES (1, 2, ?, '2026-12-08 10:30', 1)", (vid,))
        self.conn.rollback()
        for t in ("vte_assessments", "vte_doses"):
            self.assertIn(t, privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(30))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT patient_id FROM vte_assessments WHERE id = ?", (a,)).fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT patient_id FROM vte_doses").fetchone()[0], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        dent = self.login("dent")
        self.assertIn("/vte", self.page(dent, "/wards"))
        page = self.page(dent, "/vte")
        self.assertIn(f"/vte/visit/{vid}", page)
        self.assertIn("Record the assessment", self.page(dent, f"/vte/visit/{vid}"))
        bad = self.post(dent, f"/vte/visit/{vid}/assess", {"vte_risk": "increased", "bleeding_risk": "not_increased", "plan": "drug"}, follow_redirects=True)
        self.assertIn("information", bad.get_data(as_text=True))
        self.post(dent, f"/vte/visit/{vid}/assess", {"vte_risk": "increased", "bleeding_risk": "not_increased", "plan": "drug", "info_given": "1"})
        self.assertEqual(self.conn.execute("SELECT plan, info_given FROM vte_assessments").fetchone()[:], ("drug", 1))
        self.post(dent, f"/vte/visit/{vid}/dose", {})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM vte_doses").fetchone()[0], 1)
        page = self.page(dent, f"/vte/visit/{vid}")
        self.assertIn("First dose of drug prophylaxis", page)
        self.assertIn("Everyone admitted has an assessment.", self.page(dent, "/vte"))
        for url in (f"/vte/visit/9999/assess", "/vte/visit/9999/dose"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertEqual(dent.get("/vte/visit/9999").status_code, 404)
        self.assertIn("one year or less", self.page(dent, "/vte?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/vte").status_code, 200)


class Gaps(Svc):
    def test_edges(self):
        d = self.user("dent")
        opd = V.arrive(self.conn, self.clinic, 1, 2, "outpatient", now=mins(0))
        self.conn.commit()
        self.assertIn("going on", self.vrefused(VT.assess, d, opd, "increased", "not_increased", "drug", True))
        vid = self.stay(pid=1, at=0)
        for plan in (None, ""):
            self.assertIn("plan", self.vrefused(VT.assess, d, vid, "increased", "not_increased", plan, True))
        a = self.ass(vid, "not_increased", "not_increased", "none", "yes", at=5)
        self.assertEqual(self.conn.execute("SELECT info_given FROM vte_assessments WHERE id = ?", (a,)).fetchone()[0], 0)
        w = VT.worklist(self.conn, self.clinic, now=mins(-10))
        self.assertEqual(w["unassessed"], [])
        fresh = self.stay(pid=self.person(), at=0)
        self.assertEqual([(v["id"], v["hours"]) for v in VT.worklist(self.conn, self.clinic, now=mins(-120))["unassessed"]], [(fresh, 0)])
        done = self.stay(pid=self.person(), at=0)
        V.finish(self.conn, self.clinic, 1, done, "home", now=mins(2))
        self.conn.commit()
        self.assertIn("going on", self.vrefused(VT.assess, d, done, "increased", "not_increased", "drug", True))
        self.assertNotIn(done, [v["id"] for v in VT.worklist(self.conn, self.clinic, now=mins(5))["unassessed"]])
        self.ass(fresh, plan="both", at=1)
        self.assertEqual([v["id"] for v in VT.worklist(self.conn, self.clinic, now=mins(15 * 60))["late"]], [fresh])
        self.stay(pid=self.person(), at=24 * 60)
        self.assertEqual(VT.report(self.conn, self.clinic, TODAY, TODAY)["stays"], 3)

    def test_only_an_admit_decision_counts(self):
        ed = self.reg(pid=1, at=0)
        self.see(ed, at=10)
        self.decide(ed, "admit", at=20)
        stay = V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=mins(200))
        self.conn.execute("UPDATE ed_episodes SET decision = 'transfer' WHERE visit_id = ?", (ed,))
        self.conn.commit()
        self.assertEqual(VT.admitted_at(self.conn, 1, V.get(self.conn, 1, stay)), stamp(mins(200)))

    def test_report_edges(self):
        s1 = self.stay(pid=1, at=0)
        self.ass(s1, plan="drug", at=24 * 60)
        self.dose(s1, at=24 * 60 + 1)
        s2 = self.stay(pid=2, at=0)
        self.ass(s2, plan="drug", at=60)
        self.dose(s2, at=14 * 60)
        s3 = self.stay(pid=self.person(), at=0)
        self.ass(s3, "increased", "increased", "none", False, at=24 * 60 + 1)
        s4 = self.stay(pid=self.person(), at=0)
        self.ass(s4, plan="both", at=10)
        self.dose(s4, at=11)
        r = VT.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((r["stays"], r["assessed"], r["assessed_24h"], r["increased"], r["informed"], r["drug_planned"], r["started_14h"],
                          r["median_hours_to_dose"]), (4, 100, 75, 4, 75, 3, 67, 14.0))

    def test_pages_for_finished_stays_and_doses(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        dent = self.login("dent")
        bad = self.post(dent, f"/vte/visit/{vid}/assess", {"vte_risk": "increased", "bleeding_risk": "not_increased", "plan": "drug"}, follow_redirects=True)
        self.assertIn("spoken and written information before", bad.get_data(as_text=True))
        self.post(dent, f"/vte/visit/{vid}/assess", {"vte_risk": "increased", "bleeding_risk": "not_increased", "plan": "drug", "info_given": "1"})
        self.post(dent, f"/vte/visit/{vid}/dose", {})
        page = self.page(dent, f"/vte/visit/{vid}")
        self.assertIn("Record the assessment", page)
        self.assertNotIn("First dose given", page)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=now)
        self.conn.commit()
        self.assertNotIn("Record the assessment", self.page(dent, f"/vte/visit/{vid}"))
