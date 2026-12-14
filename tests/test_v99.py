"""v0.99: problem list and disease registers. A clinician records ICD-10 problems; a register is everyone with an open problem in its codes;
each register has a review interval the clinic sets; a person is due a review when it has passed. Names and problems here are made up."""
import datetime

from tests.test_v04 import Base
from dental_os.services import privacy, problems as PR

NOW = datetime.datetime(2026, 12, 8, 10, 0)


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def refused(self, table, fn, *a, **kw):
        self.conn.commit()
        before = self.count(table)
        with self.assertRaises(PR.ProblemError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual(self.count(table), before, "a refused request must store nothing")
        return str(cm.exception)

    def add(self, pid=1, code="E11.9", title="Type 2 diabetes", onset="", at=NOW, who="dent"):
        return PR.add(self.conn, self.clinic, self.user(who), pid, code, title, onset, now=at)


class Problems(Svc):
    def test_a_problem_is_recorded_and_resolved(self):
        prid = self.add(onset="2020-03-01")
        rows = PR.for_patient(self.conn, 1, 1)
        self.assertEqual([(r["code"], r["title"], r["onset"], r["status"], r["register"]) for r in rows], [("E11.9", "Type 2 diabetes", "2020-03-01", "active", "diabetes")])
        self.assertEqual(self.refused("patient_problems", self.add), "That problem is already open for this person.")
        PR.resolve(self.conn, self.clinic, self.user(), prid, "2026-12-01", now=NOW)
        r = PR.for_patient(self.conn, 1, 1)[0]
        self.assertEqual((r["status"], r["resolved_on"]), ("resolved", "2026-12-01"))
        self.add()                                                                       # open again after resolving
        self.assertEqual([a for (a,) in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'problem.%' ORDER BY id")], ["E11.9", "E11.9", "E11.9"])

    def test_the_title_comes_from_the_diagnosis_list_when_the_code_is_there(self):
        self.add(code="k02.1", title="")
        self.assertEqual(PR.for_patient(self.conn, 1, 1)[0]["code"], "K02.1")
        self.assertTrue(PR.for_patient(self.conn, 1, 1)[0]["title"])
        self.assertEqual(self.refused("patient_problems", self.add, code="X99", title=""), "That code is not on the clinic's list. Type its title.")
        self.add(code="X99", title="  Something   rare  ")
        self.assertEqual([r["title"] for r in PR.for_patient(self.conn, 1, 1) if r["code"] == "X99"], ["Something rare"])

    def test_bad_problems_are_refused(self):
        for kw in (dict(code=""), dict(code="E1"), dict(code="11.9"), dict(code="E11.999"), dict(code=None), dict(title="x" * 201),
                   dict(onset="2027-01-01"), dict(onset="1/2/2020"), dict(onset="2026-1-5"), dict(pid=3), dict(pid=99), dict(pid="1"), dict(who="desk")):
            self.refused("patient_problems", self.add, **kw)
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 2")
        self.refused("patient_problems", self.add, pid=2)
        prid = self.add(onset="2026-11-01")
        self.refused("audit_log", PR.resolve, self.conn, self.clinic, self.user(), prid, "2026-10-01", now=NOW)        # before it began
        self.refused("audit_log", PR.resolve, self.conn, self.clinic, self.user(), prid, "2026-12-09", now=NOW)        # in the future
        self.refused("audit_log", PR.resolve, self.conn, self.clinic, self.user("desk"), prid, now=NOW)
        self.refused("audit_log", PR.resolve, self.conn, self.other, self.user("mgr2"), prid, now=NOW)
        PR.resolve(self.conn, self.clinic, self.user(), prid, now=NOW)
        self.assertEqual(PR.for_patient(self.conn, 1, 1)[0]["resolved_on"], "2026-12-08")
        self.refused("audit_log", PR.resolve, self.conn, self.clinic, self.user(), prid, now=NOW)
        self.conn.commit()
        with self.assertRaises(Exception):                                               # the database holds one open per code too
            self.conn.execute("INSERT INTO patient_problems(clinic_id, patient_id, code, title, recorded_at) VALUES (1,1,'E11.9','x','2026-12-08 10:00')")
            self.conn.execute("INSERT INTO patient_problems(clinic_id, patient_id, code, title, recorded_at) VALUES (1,1,'E11.9','x','2026-12-08 10:00')")
        self.conn.rollback()

    def test_which_register_a_code_belongs_to(self):
        for code, reg in (("E10", "diabetes"), ("E14.9", "diabetes"), ("E15", None), ("E09", None), ("I10", "hypertension"), ("I13.2", "hypertension"),
                          ("I14", None), ("I15.0", "hypertension"), ("I16", None), ("J45.9", "asthma"), ("J46", "asthma"), ("J47", None),
                          ("J40", None), ("J41.0", "copd"), ("J44.9", "copd"), ("K02.1", None)):
            self.assertEqual(PR.register_of(code), reg, code)


class Registers(Svc):
    def test_registers_list_people_and_who_is_due(self):
        self.add(pid=1, code="E11.9", at=datetime.datetime(2025, 6, 1, 9, 0))
        self.add(pid=1, code="E10.9", title="Type 1 diabetes", at=datetime.datetime(2025, 7, 1, 9, 0))
        self.add(pid=2, code="E14", title="Diabetes, unspecified", at=datetime.datetime(2026, 12, 20, 9, 0) - datetime.timedelta(days=30))
        self.add(pid=1, code="I10", title="Essential hypertension")
        resolved = self.add(pid=2, code="J45.9", title="Asthma")
        PR.resolve(self.conn, self.clinic, self.user(), resolved, now=NOW)
        m = PR.members(self.conn, self.clinic, "diabetes", now=NOW)
        self.assertEqual([(x["patient_id"], x["codes"], x["last_review"], x["due_on"], x["due"]) for x in m],
                         [(1, "E10.9, E11.9", None, "2025-06-01", True), (2, "E14", None, "2026-11-20", True)])
        PR.review(self.conn, self.clinic, self.user("asst"), 1, "diabetes", "2026-06-10", now=NOW)
        m = {x["patient_id"]: x for x in PR.members(self.conn, self.clinic, "diabetes", now=NOW)}
        self.assertEqual((m[1]["last_review"], m[1]["due_on"], m[1]["due"]), ("2026-06-10", "2027-06-10", False))
        s = {x["register"]: (x["people"], x["due"]) for x in PR.summary(self.conn, self.clinic, now=NOW)}
        self.assertEqual(s, {"diabetes": (2, 1), "hypertension": (1, 1), "asthma": (0, 0), "copd": (0, 0)})
        self.assertEqual(PR.members(self.conn, self.other, "diabetes", now=NOW), [])
        PR.review(self.conn, self.clinic, self.user(), 2, "diabetes", "2025-01-02", now=NOW)                        # now due before person 1
        self.assertEqual([x["patient_id"] for x in PR.members(self.conn, self.clinic, "diabetes", now=NOW)], [2, 1])
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 2")
        self.assertEqual([x["patient_id"] for x in PR.members(self.conn, self.clinic, "diabetes", now=NOW)], [1])

    def test_the_interval_is_the_clinics_choice(self):
        self.add()
        PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", "2026-08-31", now=NOW)
        self.assertEqual(PR.members(self.conn, self.clinic, "diabetes", now=NOW)[0]["due_on"], "2027-08-31")
        PR.set_interval(self.conn, self.clinic, self.user("mgr"), "diabetes", "6")
        self.assertEqual(PR.members(self.conn, self.clinic, "diabetes", now=NOW)[0]["due_on"], "2027-02-28")          # month end kept
        self.assertEqual(PR.intervals(self.conn, 1)["diabetes"], 6)
        self.assertEqual(PR.intervals(self.conn, 2)["diabetes"], 12)
        PR.set_interval(self.conn, self.clinic, self.user("mgr"), "diabetes", "1")
        PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", "2026-10-31", now=NOW)
        self.assertEqual(PR.members(self.conn, self.clinic, "diabetes", now=NOW)[0]["due_on"], "2026-11-30")         # 30 days in November
        PR.set_interval(self.conn, self.clinic, self.user("mgr"), "diabetes", "3")
        self.assertEqual(self.count("register_settings"), 1)
        for args in (("dent", "diabetes", "6"), ("mgr", "gout", "6"), ("mgr", "diabetes", "0"), ("mgr", "diabetes", "61"), ("mgr", "diabetes", "x"), ("mgr", "diabetes", None)):
            self.refused("audit_log", PR.set_interval, self.conn, self.clinic, self.user(args[0]), args[1], args[2])

    def test_bad_reviews_are_refused(self):
        self.add()
        for args in ((2, "diabetes", ""), (1, "asthma", ""), (1, "gout", ""), (1, "diabetes", "2027-01-01"), (1, "diabetes", "yesterday")):
            self.refused("register_reviews", PR.review, self.conn, self.clinic, self.user(), *args, now=NOW)
        self.refused("register_reviews", PR.review, self.conn, self.clinic, self.user("desk"), 1, "diabetes", now=NOW)
        PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", now=NOW)
        self.assertEqual(self.refused("register_reviews", PR.review, self.conn, self.clinic, self.user(), 1, "diabetes", "2026-12-08", now=NOW),
                         "A review is already recorded for that day.")
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'register.review'").fetchone()[0], "diabetes")

    def test_privacy_lists_the_new_tables(self):
        self.assertIn("patient_problems", privacy.DIRECT)
        self.assertIn("register_reviews", privacy.DIRECT)
        self.assertIn("register_settings", privacy.NOT_RECORDS)
        self.add(pid=2, code="X99", title="Typed words about the person")
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 2, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.assertEqual([(r["code"], r["title"]) for r in PR.for_patient(self.conn, 1, 2)], [("X99", "(removed)")])


class Pages(Svc):
    def test_add_review_and_see_the_registers_through_the_pages(self):
        dent, mgr = self.login("dent"), self.login("mgr")
        self.post(dent, "/patients/1/problems", {"code": "I10", "title": "Essential <b>hypertension</b>", "onset": ""})
        page = self.page(dent, "/patients/1/problems")
        self.assertIn("Essential &lt;b&gt;hypertension&lt;/b&gt;", page)
        self.assertIn("Record a review", page)
        self.assertIn("Problems", self.page(dent, "/patients/1"))
        self.assertIn(">1<", self.page(dent, "/registers"))
        page = self.page(dent, "/registers?register=hypertension")
        self.assertIn("Ama Mensah", page)
        self.assertIn("Never", page)
        self.post(dent, "/patients/1/registers/hypertension/review", {"back": "/registers?register=hypertension"})
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM register_reviews").fetchone()[0], 1)
        self.assertNotIn("Never", self.page(dent, "/registers?register=hypertension"))
        self.assertEqual(dent.get("/registers?register=gout").status_code, 404)
        self.post(dent, "/registers/intervals", {"register": "hypertension", "months": "6"})
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM register_settings").fetchone()[0], 0)
        self.post(mgr, "/registers/intervals", {"register": "hypertension", "months": "6"})
        self.assertEqual(self.db().execute("SELECT months FROM register_settings").fetchone()[0], 6)
        prid = self.db().execute("SELECT id FROM patient_problems").fetchone()[0]
        self.assertEqual(self.post(self.login("mgr2"), f"/problems/{prid}/resolve", {}).status_code, 404)
        self.post(dent, f"/problems/{prid}/resolve", {})
        self.assertIn("Resolved", self.page(dent, "/patients/1/problems"))
        desk = self.login("desk")
        self.assertEqual(desk.get("/registers").status_code, 403)
        self.assertEqual(desk.get("/patients/1/problems").status_code, 403)


class Tightened99(Svc):
    """0.102: limits at their exact edge, the interval's audit line and its register check."""

    def test_a_title_of_200_characters_is_kept_and_201_is_refused(self):
        self.add(code="E11.9", title="T" * 200)
        self.assertEqual(self.count("patient_problems"), 1)
        self.refused("patient_problems", self.add, code="I10", title="T" * 201)

    def test_a_problem_can_be_resolved_on_the_day_it_began_but_not_before(self):
        began = self.add(code="E11.9", onset="2026-12-01")
        PR.resolve(self.conn, self.clinic, self.user(), began, "2026-12-01", now=NOW)
        self.assertEqual(self.conn.execute("SELECT status, resolved_on FROM patient_problems WHERE id = ?", (began,)).fetchone()[:], ("resolved", "2026-12-01"))
        other = self.add(code="I10", onset="2026-12-01")
        self.refused("audit_log", PR.resolve, self.conn, self.clinic, self.user(), other, "2026-11-30", now=NOW)

    def test_the_interval_is_audited_and_needs_a_real_register(self):
        PR.set_interval(self.conn, self.clinic, self.user("mgr"), "hypertension", "6")
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'register.interval'").fetchone()[0], "hypertension, 6 months")
        msg = self.refused("register_settings", PR.set_interval, self.conn, self.clinic, self.user("mgr"), "gout", "6")
        self.assertEqual(msg, "Pick a register from the list.")

    def test_a_review_for_a_register_that_does_not_exist_says_so(self):
        self.add(code="I10", title="Hypertension")
        msg = self.refused("register_reviews", PR.review, self.conn, self.clinic, self.user(), 1, "gout", now=NOW)
        self.assertEqual(msg, "Pick a register from the list.")


class Tightened99Pages(Svc):
    def test_every_change_route_is_closed_to_front_desk_and_missing_people_are_404(self):
        dent, desk = self.login("dent"), self.login("desk")
        self.post(dent, "/patients/1/problems", {"code": "I10", "title": "Hypertension", "onset": ""})
        prid = self.db().execute("SELECT id FROM patient_problems").fetchone()[0]
        for url, data in (("/patients/1/problems", {"code": "E11.9", "title": "Diabetes", "onset": ""}), (f"/problems/{prid}/resolve", {}),
                          ("/patients/1/registers/hypertension/review", {}), ("/registers/intervals", {"register": "hypertension", "months": "6"}),
                          ("/registers/targets", {"register": "hypertension", "bp_sys": "140", "bp_dia": "90", "hba1c": ""}),
                          ("/registers/hypertension/remind", {})):
            self.assertEqual(self.post(desk, url, data).status_code, 403, url)
        check = self.db()
        self.assertEqual(check.execute("SELECT COUNT(*) FROM patient_problems").fetchone()[0], 1)
        self.assertEqual(check.execute("SELECT status FROM patient_problems").fetchone()[0], "active")
        self.assertEqual(check.execute("SELECT COUNT(*) FROM register_reviews").fetchone()[0], 0)
        self.assertEqual(check.execute("SELECT COUNT(*) FROM register_settings").fetchone()[0], 0)
        self.assertEqual(dent.get("/patients/99999/problems").status_code, 404)
        self.assertEqual(self.post(dent, "/patients/99999/problems", {"code": "I10", "title": "Hypertension", "onset": ""}).status_code, 404)
        self.assertEqual(self.post(dent, "/patients/99999/registers/hypertension/review", {}).status_code, 404)
