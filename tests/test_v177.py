"""v0.177: emergency department flow: people with a decision to admit still in the department, with a mark past 12 hours, and the report of
the waits from the decision to the bed request and to admission (NHS England A&E definitions). At the merge into main, this step's own senior
review and bed request were folded into 0.130's, which records both in ed_milestones; that recording is tested in tests.test_v130.
All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import edflow as EF, emergency as E, visits as V


class Svc(Base):
    def person(self):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Kofi', 'Test', '1970-01-01', '0200000000')").lastrowid
        self.conn.commit()
        return pid

    def bed(self, vid, at):
        E.request_bed(self.conn, self.clinic, self.user("asst"), vid, now=mins(at))

    def senior(self, vid, at):
        E.senior_review(self.conn, self.clinic, self.user("dent"), vid, 1, now=mins(at))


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
        self.bed(v2, 40)
        self.conn.commit()
        w = EF.waiting(self.conn, self.clinic, now=mins(20 + 12 * 60))
        self.assertEqual([(r["id"], r["minutes"], r["over_12"], r["bed_request"]) for r in w], [(v1, 720, False, None), (v2, 710, False, stamp(mins(40)))])
        w = EF.waiting(self.conn, self.clinic, now=mins(21 + 12 * 60))
        self.assertEqual([r["over_12"] for r in w], [True, False])
        self.assertEqual(EF.waiting(self.conn, self.other, now=mins(100)), [])
        V.admit_from_emergency(self.conn, self.clinic, 1, v1, now=mins(20 + 13 * 60))
        V.admit_from_emergency(self.conn, self.clinic, 1, v2, now=mins(30 + 60))
        self.senior(v3, 15)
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


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = E.register(self.conn, self.clinic, self.user("dent"), 1, 3, "walk_in", "Fall", now=now)
        E.see(self.conn, self.clinic, self.user("dent"), vid, 1, now=now)
        E.decide(self.conn, self.clinic, self.user("dent"), vid, "admit", now=now)
        self.conn.commit()
        dent, asst = self.login("dent"), self.login("asst")
        self.assertIn("/ed/admissions", self.page(dent, "/ed"))
        adm = self.page(asst, "/ed/admissions")
        self.assertIn("/ed/patient/1", adm)
        self.assertIn("Decisions to admit", adm)
        self.assertIn("one year or less", self.page(dent, "/ed/admissions?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/ed/admissions").status_code, 200)
        self.assertEqual(dent.get(f"/ed/{vid}/flow").status_code, 404)


class Gaps(Svc):
    def test_report_edges(self):
        a = self.user("asst")
        v1, v2, v3 = self.reg(1, at=0), self.reg(2, at=0), self.reg(self.person(), at=0)
        for v in (v1, v2, v3):
            self.see(v, at=10)
            self.decide(v, "admit", at=20)
        self.conn.commit()
        self.bed(v1, 30)
        self.bed(v2, 50)
        self.senior(v1, 15)
        self.senior(v2, 15)
        V.admit_from_emergency(self.conn, self.clinic, 1, v1, now=mins(20 + 720))
        self.leave(v2, "home", at=30 + 900)
        self.conn.commit()
        r = EF.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((r["median_to_bed"], r["admitted"], r["median_to_admission"], r["over_12"], r["senior_reviewed"]), (20, 1, 720, 0, 67))
