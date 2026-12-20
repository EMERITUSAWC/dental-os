"""v0.182: how urgent an operation is. A dentist or a manager records the NCEPOD Classification of Intervention for a booked case
(1 Immediate, 2 Urgent, 3 Expedited, 4 Elective, worded as on ncepod.org.uk/classification.html) and when the decision to operate was made;
a manager may set the clinic's own target in minutes for the first three, since NCEPOD gives only "within minutes", "within hours" and
"within days"; a board shows who is waiting and for how long; the report gives the time from decision to theatre. All data here is made up."""
from tests.test_v180 import Svc as Base
from tests.test_v87 import mins, stamp, DAY
from dental_os.services import merge, privacy, surgeryurgency as U, theatre as T


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Kofi', 'Testcase', '+233200000099')")  # patient 4
        self.conn.commit()
        self.p3 = 4

    def urefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("theatre_urgency", "theatre_urgency_targets")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        if fn is not U.report:
            kw.setdefault("now", mins(300))
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)

    def decide(self, cid, cat="urgent", at=30, now=300, who="dent"):
        U.set_urgency(self.conn, self.clinic, self.user(who), cid, cat, stamp(mins(at)) if at is not None else None, now=mins(now))
        self.conn.commit()


class Urgency(Svc):
    def test_recording(self):
        cid = self.book(start=200)
        self.conn.commit()
        d = self.user("dent")
        self.assertIn("dentist or a manager", self.urefused(U.set_urgency, self.user("asst"), cid, "urgent"))
        self.assertIn("dentist or a manager", self.urefused(U.set_urgency, self.user("desk"), cid, "urgent"))
        self.assertIn("not found", self.urefused(U.set_urgency, d, 9999, "urgent"))
        self.assertIn("not found", self.urefused(U.set_urgency, d, True, "urgent"))
        with self.assertRaises(T.TheatreError):
            U.set_urgency(self.conn, self.other, self.user("mgr2"), cid, "urgent", now=mins(300))
        self.conn.rollback()
        for bad in ("soon", "2", "", None, 2):
            self.assertIn("from the list", self.urefused(U.set_urgency, d, cid, bad))
        self.assertIn("future", self.urefused(U.set_urgency, d, cid, "urgent", stamp(mins(301))))
        self.assertNotEqual(self.urefused(U.set_urgency, d, cid, "urgent", "soon"), "")
        self.decide(cid, "urgent", at=30)
        row = U.for_case(self.conn, 1, cid)
        self.assertEqual((row["category"], row["decided_at"], row["decided_by"]), ("urgent", stamp(mins(30)), d["id"]))
        self.assertIn("already recorded", self.urefused(U.set_urgency, d, cid, "urgent"))
        self.decide(cid, "immediate", at=None, who="mgr")
        row = U.for_case(self.conn, 1, cid)
        self.assertEqual((row["category"], row["decided_at"]), ("immediate", stamp(mins(30))))   # the decision time stays
        self.decide(cid, "immediate", at=40)
        self.assertEqual(U.for_case(self.conn, 1, cid)["decided_at"], stamp(mins(40)))
        self.assertEqual(self.count("theatre_urgency"), 1)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.urgency' ORDER BY id")],
                         ["urgent", "urgent>immediate", "immediate"])
        other = self.book(pid=2, theatre=self.t2, start=200, surgeon=self.second)
        U.set_urgency(self.conn, self.clinic, d, other, "expedited", None, now=mins(250))
        self.assertEqual(U.for_case(self.conn, 1, other)["decided_at"], stamp(mins(250)))
        self.assertIsNone(U.for_case(self.conn, 2, other))

    def test_only_before_theatre(self):
        cid = self.in_room()
        self.assertIn("before the person is brought in", self.urefused(U.set_urgency, self.user("dent"), cid, "urgent"))
        gone = self.book(pid=2, theatre=self.t2, start=200, surgeon=self.second)
        T.cancel(self.conn, self.clinic, self.user(), gone, "unwell", now=mins(10))
        self.conn.commit()
        self.assertIn("cancelled", self.urefused(U.set_urgency, self.user("dent"), gone, "urgent"))

    def test_wording(self):
        self.assertEqual(list(U.CATEGORIES), ["immediate", "urgent", "expedited", "elective"])
        self.assertEqual([U.CATEGORIES[k][0] for k in U.CATEGORIES], ["1", "2", "3", "4"])
        self.assertEqual(U.CATEGORIES["immediate"][2], "Within minutes of decision to operate")
        self.assertEqual(U.CATEGORIES["urgent"][2], "Within hours of decision to operate and normally once resuscitation completed")
        self.assertEqual(U.CATEGORIES["expedited"][2], "Within days of decision to operate")
        self.assertEqual(U.CATEGORIES["elective"][2], "Planned")
        self.assertTrue(U.CATEGORIES["expedited"][1].startswith("Stable patient requiring early intervention"))
        self.assertEqual(set(U.WORDS), {v for k in U.CATEGORIES for v in U.CATEGORIES[k][1:]} | {U.CATEGORIES[k][3] for k in U.CATEGORIES})


class Targets(Svc):
    def test_targets(self):
        m = self.user("mgr")
        self.assertIn("manager", self.urefused(U.set_target, self.user("dent"), "urgent", "120"))
        self.assertIn("immediate, urgent and expedited", self.urefused(U.set_target, m, "elective", "60"))
        for bad in ("0", "20161", "1.5", "two hours", "-5"):
            self.assertIn("whole minutes", self.urefused(U.set_target, m, "urgent", bad))
        self.assertEqual(U.targets(self.conn, 1), {})
        U.set_target(self.conn, self.clinic, m, "urgent", " 120 ")
        U.set_target(self.conn, self.clinic, m, "immediate", "30")
        U.set_target(self.conn, self.clinic, m, "urgent", "240")
        self.conn.commit()
        self.assertEqual(U.targets(self.conn, 1), {"urgent": 240, "immediate": 30})
        self.assertEqual(U.targets(self.conn, 2), {})
        U.set_target(self.conn, self.clinic, m, "immediate", "")
        self.conn.commit()
        self.assertEqual(U.targets(self.conn, 1), {"urgent": 240})
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.urgency_target' ORDER BY id")],
                         ["urgent", "immediate", "urgent", "immediate"])


class Board(Svc):
    def test_waiting_and_report(self):
        m = self.user("mgr")
        U.set_target(self.conn, self.clinic, m, "urgent", "60")
        a = self.book(start=200)
        b = self.book(pid=2, theatre=self.t2, start=200, surgeon=self.second)
        e = self.book(pid=self.p3, start=400)
        self.conn.commit()
        self.decide(a, "urgent", at=20, now=100)
        self.decide(b, "immediate", at=90, now=100)
        self.decide(e, "elective", at=10, now=100)
        rows = U.waiting(self.conn, self.clinic, now=mins(100))
        self.assertEqual([(r["id"], r["category"], r["minutes"], r["target"], r["over"]) for r in rows],
                         [(b, "immediate", 10, None, False), (a, "urgent", 80, 60, True)])
        self.assertEqual(U.waiting(self.conn, self.other, now=mins(100)), [])
        U.set_target(self.conn, self.clinic, m, "immediate", "10")
        self.conn.commit()
        self.assertEqual([r["over"] for r in U.waiting(self.conn, self.clinic, now=mins(100))], [False, True])
        self.assertEqual([r["over"] for r in U.waiting(self.conn, self.clinic, now=mins(101))], [True, True])
        U.set_target(self.conn, self.clinic, m, "immediate", "")
        self.here(1, at=100)
        self.step("bring_in", a, 110)
        self.conn.commit()
        self.assertEqual([r["id"] for r in U.waiting(self.conn, self.clinic, now=mins(120))], [b])
        T.cancel(self.conn, self.clinic, self.user(), b, "other", now=mins(120))
        self.conn.commit()
        self.assertEqual(U.waiting(self.conn, self.clinic, now=mins(130)), [])
        r = U.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual([(x["category"], x["decided"], x["in_theatre"], x["cancelled"], x["waiting"], x["median_minutes"], x["target"], x["within"], x["within_pct"])
                          for x in r], [("immediate", 1, 0, 1, 0, None, None, None, None), ("urgent", 1, 1, 0, 0, 90, 60, 0, 0),
                                        ("expedited", 0, 0, 0, 0, None, None, None, None), ("elective", 1, 0, 0, 1, None, None, None, None)])
        U.set_target(self.conn, self.clinic, m, "urgent", "90")
        self.conn.commit()
        self.assertEqual([(x["within"], x["within_pct"]) for x in U.report(self.conn, self.clinic, DAY, DAY) if x["category"] == "urgent"], [(1, 100)])
        self.assertEqual(sum(x["decided"] for x in U.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")), 0)
        self.assertEqual(sum(x["decided"] for x in U.report(self.conn, self.other, DAY, DAY)), 0)
        self.assertIn("comes after", self.urefused(U.report, "2026-12-09", DAY))
        self.assertIn("one year", self.urefused(U.report, "2025-01-01", DAY))

    def test_median(self):
        cases = []
        for i, (pid, th, sg) in enumerate(((1, self.t1, None), (2, self.t2, self.second), (self.p3, self.t1, None))):
            c = self.book(pid=pid, theatre=th, surgeon=sg, start=100 + 100 * i)
            self.conn.commit()
            self.decide(c, "expedited", at=0, now=20)
            self.here(pid, at=5)
            cases.append(c)
        self.step("bring_in", cases[0], 30)
        self.run_to(cases[0], "patient_out", base=30, skip=1)
        self.step("bring_in", cases[1], 100)
        self.step("bring_in", cases[2], 250)
        self.conn.commit()
        x = [x for x in U.report(self.conn, self.clinic, DAY, DAY) if x["category"] == "expedited"][0]
        self.assertEqual((x["decided"], x["in_theatre"], x["waiting"], x["median_minutes"]), (3, 3, 0, 100))


class Database(Svc):
    def test_database_and_privacy(self):
        cid = self.book(start=200)
        self.conn.commit()
        self.decide(cid, "urgent")
        bad = [("UPDATE theatre_urgency SET category = 'soon'", ()),
               ("INSERT INTO theatre_urgency(clinic_id, case_id, category, decided_at, decided_by) SELECT clinic_id, case_id, 'urgent', decided_at, decided_by FROM theatre_urgency", ()),
               ("INSERT INTO theatre_urgency_targets(clinic_id, category, minutes) VALUES (1, 'elective', 10)", ()),
               ("INSERT INTO theatre_urgency_targets(clinic_id, category, minutes) VALUES (1, 'urgent', 0)", ()),
               ("INSERT INTO theatre_urgency_targets(clinic_id, category, minutes) VALUES (1, 'urgent', 20161)", ())]
        self.conn.execute("INSERT INTO theatre_urgency_targets(clinic_id, category, minutes) VALUES (1, 'immediate', 15)")
        self.conn.commit()
        bad.append(("INSERT INTO theatre_urgency_targets(clinic_id, category, minutes) VALUES (1, 'immediate', 20)", ()))
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        self.assertEqual(privacy.CHILD["theatre_urgency"], ("case_id", "theatre_cases"))
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 2, 1, confirm=True)
        self.conn.commit()
        self.assertEqual(U.for_case(self.conn, 1, cid)["category"], "urgent")


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        import datetime
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = (now + datetime.timedelta(minutes=120)).strftime("%Y-%m-%d %H:%M")
        cid = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Laparotomy", "emergency", self.surgeon, start, 60, now=now)
        self.conn.commit()
        dent, asst, desk, mgr = self.login("dent"), self.login("asst"), self.login("desk"), self.login("mgr")
        day = self.page(asst, "/theatre?date=" + start[:10])
        self.assertIn("/theatre/urgent", day)
        self.assertIn(f"/theatre/case/{cid}/urgency", day)
        self.assertNotEqual(desk.get("/theatre/urgent").status_code, 200)
        self.assertIn("Nobody is waiting", self.page(asst, "/theatre/urgent"))
        page = self.page(asst, f"/theatre/case/{cid}/urgency")
        self.assertIn("Within hours of decision to operate", page)
        self.assertNotIn("Save the urgency", page)
        self.assertIn("Save the urgency", self.page(dent, f"/theatre/case/{cid}/urgency"))
        out = self.post(asst, f"/theatre/case/{cid}/urgency", {"category": "urgent", "decided_at": ""}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("dentist or a manager", out)
        when = (now - datetime.timedelta(minutes=25)).strftime("%Y-%m-%dT%H:%M")
        self.post(dent, f"/theatre/case/{cid}/urgency", {"category": "urgent", "decided_at": when})
        self.assertEqual((U.for_case(self.conn, 1, cid)["category"], U.for_case(self.conn, 1, cid)["decided_at"]), ("urgent", when.replace("T", " ")))
        board = self.page(asst, "/theatre/urgent")
        self.assertIn("Laparotomy", board)
        self.assertNotIn('name="minutes_urgent"', board)
        self.assertIn('name="minutes_urgent"', self.page(mgr, "/theatre/urgent"))
        out = self.post(mgr, "/theatre/urgent/targets", {"minutes_immediate": "", "minutes_urgent": "abc", "minutes_expedited": ""},
                        follow_redirects=True).get_data(as_text=True)
        self.assertIn("whole minutes", out)
        self.post(mgr, "/theatre/urgent/targets", {"minutes_immediate": "30", "minutes_urgent": "240", "minutes_expedited": ""})
        self.assertEqual(U.targets(self.conn, 1), {"immediate": 30, "urgent": 240})
        self.post(mgr, "/theatre/urgent/targets", {"minutes_urgent": "200"})
        self.assertEqual(U.targets(self.conn, 1), {"immediate": 30, "urgent": 200})
        self.post(mgr, "/theatre/urgent/targets", {"minutes_immediate": "", "minutes_urgent": "200"})
        self.assertEqual(U.targets(self.conn, 1), {"urgent": 200})
        out = self.post(dent, "/theatre/urgent/targets", {"minutes_urgent": "10"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("manager", out)
        self.assertIn("Time from decision to theatre", self.page(mgr, f"/theatre/report?start={start[:10]}&end={start[:10]}"))
        self.assertEqual(asst.get("/theatre/case/9999/urgency").status_code, 404)
