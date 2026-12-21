"""v0.200: antibiotic reviews on the ward. An antibiotic on the ward round (a ward medicine whose drug is marked with a WHO AWaRe group) is
reviewed: continue, narrow, change from a drip to tablets, or stop. A manager sets after how many hours a review is due (no number is built
in). The board marks the antibiotics due for review, and the report counts the antibiotics started, reviewed and reviewed in time. All data
here is made up."""
from tests.test_v106 import Svc as Base, mins, stamp
from dental_os.services import abxreview as AR, medrounds as M, merge, privacy


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE drugs SET aware = 'access' WHERE name = 'Amoxicillin'")
        self.conn.execute("UPDATE drugs SET aware = 'watch' WHERE name = 'Metronidazole'")
        self.conn.execute("UPDATE drugs SET aware = 'none' WHERE name = 'Ibuprofen'")
        self.conn.commit()

    def arefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("abx_reviews", "abx_review_settings", "audit_log")
        snap = [tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        if fn is not AR.report:
            kw.setdefault("now", mins(600))
        with self.assertRaises(AR.ReviewError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def abx(self, drug="Amoxicillin", pid=1, now=0):
        return self.start(self.item(drug, pid=pid), pid=pid, now=now)

    def rev(self, oid, decision="continue", at=None, now=600, user="asst"):
        r = AR.review(self.conn, self.clinic, self.user(user), oid, decision, at=None if at is None else stamp(mins(at)), now=mins(now))
        self.conn.commit()
        return r

    def hours(self, n):
        AR.set_hours(self.conn, self.clinic, self.user("mgr"), n, now=mins(0))
        self.conn.commit()


class Reviewing(Svc):
    def test_a_review_of_an_antibiotic_on_the_round(self):
        self.assertEqual(set(AR.DECISIONS), {"continue", "narrow", "iv_to_oral", "stop"})
        self.here()
        oid = self.abx()                                                             # Amoxicillin from 10:00 on 8 December
        self.assertIn("clinical", self.arefused(AR.review, self.user("desk"), oid, "continue"))
        for bad in (9999, "1", True):
            self.assertIn("not found on the ward round", self.arefused(AR.review, self.user(), bad, "continue"))
        for drug in ("Paracetamol", "Ibuprofen"):                                    # not marked, and marked as not an antibiotic
            self.assertIn("not found on the ward round", self.arefused(AR.review, self.user(), self.abx(drug), "continue"))
        self.assertIsNone(AR.antibiotic(self.conn, 2, oid))
        self.assertIn("decision", self.arefused(AR.review, self.user(), oid, "carry on"))
        for bad in ("soon", "2026-12-08 9:00", 5):
            self.assertIn("2026-12-31 14:30", self.arefused(AR.review, self.user(), oid, "continue", at=bad))
        self.assertIn("future", self.arefused(AR.review, self.user(), oid, "continue", at=stamp(mins(601))))
        self.assertIn("before the antibiotic started", self.arefused(AR.review, self.user(), oid, "continue", at=stamp(mins(-1))))
        r = self.rev(oid, "narrow", at=60)
        row = AR.get(self.conn, 1, r)
        self.assertEqual((row["patient_id"], row["order_id"], row["decision"], row["reviewed_at"], row["reviewed_by"], row["void_reason"]),
                         (1, oid, "narrow", "2026-12-08 11:00", self.user("asst")["id"], ""))
        self.assertIsNone(AR.get(self.conn, 2, r))
        self.assertEqual(AR.get(self.conn, 1, self.rev(oid, "stop"))["reviewed_at"], "2026-12-08 20:00")   # no time: now
        blank = AR.review(self.conn, self.clinic, self.user(), oid, "continue", at="  ", now=mins(605))
        self.conn.commit()
        self.assertEqual(AR.get(self.conn, 1, blank)["reviewed_at"], "2026-12-08 20:05")                  # a blank time: now
        M.stop(self.conn, self.clinic, self.user("dent"), oid, "doctor_stopped", now=mins(610))
        self.conn.commit()
        self.assertIn("no longer on the round", self.arefused(AR.review, self.user(), oid, "continue", now=mins(620)))
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'abx.review' ORDER BY id").fetchall()
        self.assertEqual([x["detail"] for x in log], ["narrow", "stop", "continue"])

    def test_a_mistaken_review_is_struck_out(self):
        self.here()
        oid = self.abx()
        r = self.rev(oid)
        self.assertIn("dentist or a manager", self.arefused(AR.strike, self.user("asst"), r, "entered_in_error"))
        for bad in (9999, "1", True):
            self.assertIn("review was not found", self.arefused(AR.strike, self.user("dent"), bad, "entered_in_error"))
        self.assertIn("reason", self.arefused(AR.strike, self.user("dent"), r, "bored"))
        AR.strike(self.conn, self.clinic, self.user("dent"), r, "wrong_medicine", now=mins(700))
        self.conn.commit()
        row = AR.get(self.conn, 1, r)
        self.assertEqual((row["void_reason"], row["voided_at"], row["voided_by"]), ("wrong_medicine", "2026-12-08 21:40", self.user("dent")["id"]))
        self.assertIn("already struck out", self.arefused(AR.strike, self.user("dent"), r, "entered_in_error"))
        again = self.rev(oid, "iv_to_oral", now=710)
        self.assertEqual([(x["id"], x["void_reason"]) for x in AR.reviews(self.conn, 1, oid)], [(r, "wrong_medicine"), (again, "")])
        self.assertEqual(AR.reviews(self.conn, 2, oid), [])
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'abx.strike'").fetchall()
        self.assertEqual([x["detail"] for x in log], ["wrong_medicine"])

    def test_a_manager_sets_when_a_review_is_due(self):
        self.assertIn("manager", self.arefused(AR.set_hours, self.user("dent"), "48"))
        for bad in ("0", "169", "x", "1.5", "4 8", None, 48):
            self.assertIn("1 to 168", self.arefused(AR.set_hours, self.user("mgr"), bad))
        self.hours(" 48 ")
        self.assertEqual(AR.hours(self.conn, 1), 48)
        self.hours("72")
        self.assertEqual((AR.hours(self.conn, 1), AR.hours(self.conn, 2)), (72, None))
        self.hours("")
        self.assertIsNone(AR.hours(self.conn, 1))
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'abx.hours' ORDER BY id").fetchall()
        self.assertEqual([x["detail"] for x in log], ["48", "72", "none"])


class Board(Svc):
    def test_antibiotics_due_for_review(self):
        self.here()
        self.here(pid=2)
        amox = self.abx()
        metro = self.abx("Metronidazole", pid=2, now=30)
        self.abx("Paracetamol")
        rows = AR.board(self.conn, self.clinic, now=mins(48 * 60))
        self.assertEqual([(r["id"], r["aware"], r["hours_on"], r["due"]) for r in rows], [(amox, "access", 48, False), (metro, "watch", 47, False)])
        self.hours("48")
        rows = AR.board(self.conn, self.clinic, now=mins(48 * 60))
        self.assertEqual([(r["id"], r["due"]) for r in rows], [(amox, True), (metro, False)])  # due 48 hours after it started, not before
        self.rev(amox, "narrow", at=10 * 60, now=10 * 60)
        self.rev(amox, "continue", at=47 * 60, now=47 * 60)
        struck = self.rev(metro, "continue", at=60, now=60)
        AR.strike(self.conn, self.clinic, self.user("dent"), struck, "entered_in_error", now=mins(70))
        self.conn.commit()
        rows = {r["id"]: r for r in AR.board(self.conn, self.clinic, now=mins(95 * 60 - 1))}
        self.assertEqual((rows[amox]["last_review"], rows[amox]["last_decision"], rows[amox]["due"]), ("2026-12-10 09:00", "continue", False))
        self.assertEqual((rows[metro]["last_review"], rows[metro]["due"]), (None, True))      # a struck-out review does not count
        self.assertTrue({r["id"]: r for r in AR.board(self.conn, self.clinic, now=mins(95 * 60))}[amox]["due"])
        M.stop(self.conn, self.clinic, self.user("dent"), metro, "course_done", now=mins(96 * 60))
        self.conn.commit()
        self.assertEqual([r["id"] for r in AR.board(self.conn, self.clinic, now=mins(96 * 60))], [amox])
        self.assertEqual(AR.board(self.conn, self.other, now=mins(96 * 60)), [])

    def test_the_report(self):
        self.here()
        self.here(pid=2)
        amox = self.abx()
        metro = self.abx("Metronidazole", pid=2, now=30)
        self.rev(amox, "narrow", at=40 * 60, now=40 * 60)
        self.rev(amox, "continue", at=50 * 60, now=50 * 60)
        self.rev(metro, "stop", at=49 * 60, now=49 * 60)
        struck = self.rev(metro, "continue", at=60, now=60)
        AR.strike(self.conn, self.clinic, self.user("dent"), struck, "entered_in_error", now=mins(70))
        self.conn.commit()
        rep = AR.report(self.conn, self.clinic, "2026-12-01", "2026-12-31")
        self.assertEqual((rep["hours"], rep["started"], rep["reviewed"], rep["in_time"], rep["in_time_share"]), (None, 2, 2, None, None))
        self.assertEqual(rep["decisions"], {"narrow": 1, "continue": 1, "stop": 1})
        self.hours("48")
        rep = AR.report(self.conn, self.clinic, "2026-12-01", "2026-12-31")
        self.assertEqual((rep["hours"], rep["started"], rep["reviewed"], rep["in_time"], rep["in_time_share"]), (48, 2, 2, 1, 50.0))
        self.hours("19")                                                             # 19 hours: the metronidazole review at 49 hours is late
        self.assertEqual(AR.report(self.conn, self.clinic, "2026-12-01", "2026-12-31")["in_time"], 0)
        self.hours("40")
        self.assertEqual(AR.report(self.conn, self.clinic, "2026-12-01", "2026-12-31")["in_time"], 1)   # 40 hours on the dot counts
        later = AR.report(self.conn, self.clinic, "2026-12-10", "2026-12-31")          # all three live reviews fell on 10 December
        self.assertEqual((later["started"], later["decisions"]), (0, {"narrow": 1, "continue": 1, "stop": 1}))
        self.assertEqual(AR.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["decisions"], {})
        self.assertEqual(AR.report(self.conn, self.clinic, "2026-12-11", "2026-12-31")["in_time_share"], None)
        self.assertEqual(AR.report(self.conn, self.other, "2026-12-01", "2026-12-31")["started"], 0)
        for a, b in (("8 Dec", "2026-12-31"), ("2026-12-1", "2026-12-31")):
            self.assertIn("2026-12-31", self.arefused(AR.report, a, b))
        self.assertIn("comes after", self.arefused(AR.report, "2026-12-31", "2026-12-01"))
        self.assertIn("one year", self.arefused(AR.report, "2025-01-01", "2026-12-31"))


class Data(Svc):
    def test_patient_data_and_the_database_keeps_the_rules(self):
        self.assertIn("abx_reviews", privacy.DIRECT)
        self.here()
        self.rev(self.abx())
        for sql in ("UPDATE abx_reviews SET decision = 'later'", "UPDATE abx_reviews SET void_reason = 'bored'",
                    "INSERT INTO abx_review_settings(clinic_id, hours) VALUES (1, 169)"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_reviews_move_with_a_merge(self):
        self.here(pid=2)
        r = self.rev(self.abx(pid=2))
        merge.merge(self.conn, self.clinic, 1, 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(AR.get(self.conn, 1, r)["patient_id"], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        from dental_os.services import visits as V
        V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now.replace(hour=0, minute=0))
        self.conn.commit()
        oid = M.start(self.conn, self.clinic, self.user("dent"), 1, self.item(), "08:00 14:00 20:00", now=now.replace(hour=0, minute=0))
        self.conn.commit()
        mgr, asst, desk = self.login("mgr"), self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/stewardship/ward").status_code, 200)
        page = self.page(asst, "/stewardship/ward")
        self.assertIn("Amoxicillin", page)
        self.assertIn("Not set", page)
        out = self.post(asst, f"/stewardship/ward/{oid}/review", {"decision": "later", "at": ""}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Pick the decision from the list.", out)
        self.post(asst, f"/stewardship/ward/{oid}/review", {"decision": "iv_to_oral", "at": ""})
        r = self.conn.execute("SELECT * FROM abx_reviews").fetchone()
        self.assertEqual((r["order_id"], r["decision"]), (oid, "iv_to_oral"))
        self.assertIn("Change from a drip to tablets", self.page(asst, "/stewardship/ward"))
        self.post(asst, "/stewardship/ward/hours", {"hours": "48"})
        self.assertIsNone(AR.hours(self.conn, 1))
        self.post(mgr, "/stewardship/ward/hours", {"hours": "36"})
        self.assertEqual(AR.hours(self.conn, 1), 36)
        self.assertIn("After 36 hours", self.page(asst, "/stewardship/ward"))
        rep = self.page(asst, f"/stewardship/ward?start={now.date().isoformat()}&end={now.date().isoformat()}")
        self.assertIn("1 antibiotics started on the ward, 1 reviewed.", rep)
        self.post(asst, f"/stewardship/ward/review/{r['id']}/strike", {"reason": "entered_in_error"})
        self.assertEqual(AR.get(self.conn, 1, r["id"])["void_reason"], "")
        self.post(mgr, f"/stewardship/ward/review/{r['id']}/strike", {"reason": "wrong_person"})
        self.assertEqual(AR.get(self.conn, 1, r["id"])["void_reason"], "wrong_person")
        self.assertEqual(asst.post("/stewardship/ward/9999/review", data={"decision": "stop"}).status_code in (400, 404), True)
        self.assertEqual(asst.post("/stewardship/ward/review/9999/strike", data={"reason": "entered_in_error"}).status_code in (400, 404), True)
        self.assertIn('href="/stewardship/ward"', self.page(asst, "/stewardship"))
        self.assertIn('href="/stewardship/ward"', self.page(asst, "/ward-medicines"))
