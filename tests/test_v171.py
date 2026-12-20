"""v0.171: emergency department flow: the senior review (a dentist or a manager, after the first clinician contact), the bed request after a
decision to admit, people waiting for admission with a mark past 12 hours, and the report (NHS England A&E definitions). All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import edflow as EF, merge, privacy, visits as V


class Svc(Base):
    def person(self):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Kofi', 'Test', '1970-01-01', '0200000000')").lastrowid
        self.conn.commit()
        return pid

    def frefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM ed_milestones ORDER BY id")]
        kw.setdefault("now", mins(3000))
        with self.assertRaises(EF.FlowError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM ed_milestones ORDER BY id")], snap)
        return str(cm.exception)


class Marks(Svc):
    def test_senior_review(self):
        vid = self.reg(1, at=0)
        self.conn.commit()
        d = self.user("dent")
        self.assertIn("dentist or a manager", self.frefused(EF.senior_review, self.user("asst"), vid))
        self.assertIn("seen the person first", self.frefused(EF.senior_review, d, vid))
        self.see(vid, at=10)
        self.conn.commit()
        for v, words in ((9999, "not found"), (True, "not found"), (str(vid), "not found")):
            self.assertIn(words, self.frefused(EF.senior_review, d, v))
        stay = V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=mins(0))
        self.conn.commit()
        self.assertIn("emergency visit that is going on", self.frefused(EF.senior_review, d, stay))
        for at, words in (("soon", "2026-12-31 14:30"), (stamp(mins(9)), "before the person was first seen"), (stamp(mins(3001)), "future")):
            self.assertIn(words, self.frefused(EF.senior_review, d, vid, at=at))
        EF.senior_review(self.conn, self.clinic, d, vid, at=stamp(mins(25)), now=mins(40))
        self.conn.commit()
        r = self.conn.execute("SELECT kind, at, recorded_by, patient_id FROM ed_milestones").fetchone()
        self.assertEqual(tuple(r), ("senior_review", stamp(mins(25)), d["id"], 1))
        self.assertIn("already recorded", self.frefused(EF.senior_review, d, vid))
        self.assertEqual(EF.for_visit(self.conn, 1, vid), {"senior_review": stamp(mins(25))})
        self.assertEqual(self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'ed.senior%'").fetchone()[:], ("ed.senior_review", ""))
        with self.assertRaises(EF.FlowError):
            EF.senior_review(self.conn, self.other, self.user("mgr2"), vid, now=mins(50))
        self.conn.rollback()

    def test_bed_request(self):
        vid = self.reg(1, at=0)
        self.see(vid, at=10)
        self.conn.commit()
        a = self.user("asst")
        self.assertIn("clinical staff", self.frefused(EF.bed_request, self.user("desk"), vid))
        self.assertIn("after a decision to admit", self.frefused(EF.bed_request, a, vid))
        self.decide(vid, "home", at=20)
        self.conn.commit()
        self.assertIn("after a decision to admit", self.frefused(EF.bed_request, a, vid))
        self.decide(vid, "admit", at=30)
        self.conn.commit()
        self.assertIn("before the decision to admit", self.frefused(EF.bed_request, a, vid, at=stamp(mins(29))))
        EF.bed_request(self.conn, self.clinic, a, vid, at=stamp(mins(45)), now=mins(60))
        self.conn.commit()
        self.assertEqual(EF.for_visit(self.conn, 1, vid), {"bed_request": stamp(mins(45))})
        self.assertIn("already recorded", self.frefused(EF.bed_request, a, vid))
        self.leave(vid, at=70)
        self.conn.commit()
        self.assertIn("going on", self.frefused(EF.senior_review, self.user("dent"), vid))


class Waiting(Svc):
    def test_waiting_and_report(self):
        a = self.user("asst")
        v1 = self.reg(1, at=0)
        v2 = self.reg(2, at=0)
        v3 = self.reg(self.person(), at=0)
        for v in (v1, v2, v3):
            self.see(v, at=10)
        self.decide(v1, "admit", at=20)
        self.decide(v2, "admit", at=30)
        self.decide(v3, "home", at=30)
        self.conn.commit()
        EF.bed_request(self.conn, self.clinic, a, v2, now=mins(40))
        self.conn.commit()
        w = EF.waiting(self.conn, self.clinic, now=mins(20 + 12 * 60))
        self.assertEqual([(r["id"], r["minutes"], r["over_12"], r["bed_request"]) for r in w], [(v1, 720, False, None), (v2, 710, False, stamp(mins(40)))])
        w = EF.waiting(self.conn, self.clinic, now=mins(21 + 12 * 60))
        self.assertEqual([r["over_12"] for r in w], [True, False])
        self.assertEqual(EF.waiting(self.conn, self.other, now=mins(100)), [])
        V.admit_from_emergency(self.conn, self.clinic, 1, v1, now=mins(20 + 13 * 60))
        V.admit_from_emergency(self.conn, self.clinic, 1, v2, now=mins(30 + 60))
        EF.senior_review(self.conn, self.clinic, self.user("dent"), v3, now=mins(15))
        self.conn.commit()
        self.assertEqual(EF.waiting(self.conn, self.clinic, now=mins(2000)), [])
        r = EF.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(r, {"admits": 2, "bed_requested": 1, "median_to_bed": 10, "admitted": 2, "median_to_admission": (780 + 60) / 2, "over_12": 1,
                             "arrivals": 3, "senior_reviewed": 33, "median_to_review": 15})
        self.assertEqual(EF.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["admits"], 0)
        self.assertEqual(EF.report(self.conn, self.other, TODAY, TODAY)["arrivals"], 0)
        empty = EF.report(self.conn, self.clinic, "2026-11-01", "2026-11-01")
        self.assertEqual((empty["median_to_bed"], empty["median_to_admission"], empty["senior_reviewed"], empty["median_to_review"]), (None, None, None, None))
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(EF.FlowError) as cm:
                EF.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(EF.report(self.conn, self.clinic, "2025-12-07", TODAY)["admits"], 2)

    def test_database_and_merge(self):
        vid = self.reg(2, at=0)
        self.see(vid, at=10)
        self.conn.commit()
        EF.senior_review(self.conn, self.clinic, self.user("dent"), vid, now=mins(20))
        self.conn.commit()
        for sql in ("UPDATE ed_milestones SET kind = 'other'",
                    "INSERT INTO ed_milestones(clinic_id, patient_id, visit_id, kind, at, recorded_by) SELECT clinic_id, patient_id, visit_id, kind, at, recorded_by FROM ed_milestones"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertIn("ed_milestones", privacy.DIRECT)
        self.leave(vid, at=30)
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT patient_id FROM ed_milestones").fetchone()[0], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        from dental_os.services import emergency as E
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = E.register(self.conn, self.clinic, self.user("dent"), 1, 3, "walk_in", "Fall", now=now)
        self.conn.commit()
        dent, asst = self.login("dent"), self.login("asst")
        self.assertIn("/ed/admissions", self.page(dent, "/ed"))
        self.assertIn(f"/ed/{vid}/flow", self.page(dent, "/ed/patient/1"))
        page = self.page(dent, f"/ed/{vid}/flow")
        self.assertNotIn("Record the senior review", page)
        E.see(self.conn, self.clinic, self.user("dent"), vid, 1, now=now)
        E.decide(self.conn, self.clinic, self.user("dent"), vid, "admit", now=now)
        self.conn.commit()
        self.assertIn("Record the senior review", self.page(dent, f"/ed/{vid}/flow"))
        page = self.page(asst, f"/ed/{vid}/flow")
        self.assertNotIn("Record the senior review", page)
        self.assertIn("Record the bed request", page)
        self.assertIn("(Admit)", page)
        self.post(asst, f"/ed/{vid}/bed-request", {})
        self.post(dent, f"/ed/{vid}/senior-review", {})
        page = self.page(dent, f"/ed/{vid}/flow")
        self.assertNotIn("Record the bed request", page)
        self.assertNotIn("Record the senior review", page)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM ed_milestones").fetchone()[0], 2)
        adm = self.page(asst, "/ed/admissions")
        self.assertIn(f"/ed/{vid}/flow", adm)
        self.assertIn("Decisions to admit", adm)
        self.assertIn("dentist or a manager", self.post(asst, f"/ed/{vid}/senior-review", {}, follow_redirects=True).get_data(as_text=True))
        for url in ("/ed/9999/senior-review", "/ed/9999/bed-request"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertEqual(dent.get("/ed/9999/flow").status_code, 404)
        self.assertIn("one year or less", self.page(dent, "/ed/admissions?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/ed/admissions").status_code, 200)


class Gaps(Svc):
    def test_report_edges(self):
        a = self.user("asst")
        v1, v2, v3 = self.reg(1, at=0), self.reg(2, at=0), self.reg(self.person(), at=0)
        for v in (v1, v2, v3):
            self.see(v, at=10)
            self.decide(v, "admit", at=20)
        self.conn.commit()
        EF.bed_request(self.conn, self.clinic, a, v1, now=mins(30))
        EF.bed_request(self.conn, self.clinic, a, v2, now=mins(50))
        EF.senior_review(self.conn, self.clinic, self.user("dent"), v1, now=mins(15))
        EF.senior_review(self.conn, self.clinic, self.user("dent"), v2, now=mins(15))
        V.admit_from_emergency(self.conn, self.clinic, 1, v1, now=mins(20 + 720))
        self.leave(v2, "home", at=30 + 900)
        self.conn.commit()
        r = EF.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((r["median_to_bed"], r["admitted"], r["median_to_admission"], r["over_12"], r["senior_reviewed"]), (20, 1, 720, 0, 67))

    def test_pages_edges(self):
        from dental_os.services.timeutil import now_local
        from dental_os.services import emergency as E
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        stay = V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=now)
        vid = E.register(self.conn, self.clinic, self.user("dent"), 1, 3, "walk_in", "Fall", now=now)
        E.see(self.conn, self.clinic, self.user("dent"), vid, 1, now=now)
        E.decide(self.conn, self.clinic, self.user("dent"), vid, "home", now=now)
        self.conn.commit()
        dent = self.login("dent")
        self.assertEqual(dent.get(f"/ed/{stay}/flow").status_code, 404)
        self.assertNotIn("Record the bed request", self.page(dent, f"/ed/{vid}/flow"))
