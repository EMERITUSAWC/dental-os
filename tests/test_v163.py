"""v0.163: pressure ulcer prevention and care for adults admitted: risk assessment and reassessment (judgement, or a scale with its score; skin
assessment), changes of position at least every 6 hours (at risk) or 4 hours (high risk), ulcers by category, present on admission or acquired,
healed; board and report (NICE CG179; international classification 2019). All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import merge, pressure as PR, privacy, visits as V


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1950-01-01' WHERE id IN (1, 2)")
        self.conn.commit()

    def person(self, dob="1940-01-01"):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Esi', 'Test', ?, '0200000000')",
                                (dob,)).lastrowid
        self.conn.commit()
        return pid

    def stay(self, pid=1, at=0, kind="inpatient"):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at))
        self.conn.commit()
        return vid

    def ass(self, vid, risk="high", scale="braden", score=11, skin=True, at=30):
        a = PR.assess(self.conn, self.clinic, self.user("dent"), vid, risk, scale, score, skin, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return a

    def turn(self, vid, at):
        PR.turn(self.conn, self.clinic, self.user("asst"), vid, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()

    def ulcer(self, vid, cat="2", adm=False, at=40, site="Left heel", device=False):
        u = PR.add_ulcer(self.conn, self.clinic, self.user("asst"), vid, site, cat, adm, device, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return u

    def prefused(self, fn, *a, **kw):
        tabs = ("pressure_assessments", "pressure_turns", "pressure_ulcers")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", mins(3000))
        with self.assertRaises(PR.PressureError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Assess(Svc):
    def test_assess(self):
        vid = self.stay()
        d = self.user("dent")
        self.assertIn("clinical staff", self.prefused(PR.assess, self.user("desk"), vid, "high"))
        out = self.reg(pid=2, at=0)
        self.conn.commit()
        for v, words in ((9999, "going on"), (True, "going on"), (str(vid), "going on"), (out, "going on")):
            self.assertIn(words, self.prefused(PR.assess, d, v, "high"))
        for args, words in ((("severe",), "risk, from the list"), ((None,), "risk, from the list"), (("high", "other", 5), "scale used"),
                            (("high", "judgement", 12), "not with clinical judgement"), (("high", "braden", None), "score on the scale"),
                            (("high", "braden", "12"), "score on the scale"), (("high", "waterlow", 100), "score on the scale"),
                            (("high", "norton", -1), "score on the scale"), (("high", "braden", True), "score on the scale")):
            self.assertIn(words, self.prefused(PR.assess, d, vid, *args))
        self.assertIn("before the stay began", self.prefused(PR.assess, d, vid, "high", at=stamp(mins(-1))))
        self.assertIn("future", self.prefused(PR.assess, d, vid, "high", at=stamp(mins(3001))))
        self.assertIn("2026-12-31 14:30", self.prefused(PR.assess, d, vid, "high", at="now"))
        self.conn.execute("UPDATE patients SET dob = '2008-12-09' WHERE id = 1")
        self.assertIn("18 or over", self.prefused(PR.assess, d, vid, "high", at=stamp(mins(5))))
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 1")
        self.assertIn("date of birth", self.prefused(PR.assess, d, vid, "high"))
        self.conn.execute("UPDATE patients SET dob = '2008-12-08' WHERE id = 1")
        self.conn.commit()
        a = self.ass(vid, "at_risk", "judgement", None, "yes", at=30)
        r = self.conn.execute("SELECT * FROM pressure_assessments WHERE id = ?", (a,)).fetchone()
        self.assertEqual((r["kind"], r["risk"], r["scale"], r["score"], r["skin_checked"], r["assessed_at"], r["patient_id"]),
                         ("admission", "at_risk", "judgement", None, 0, stamp(mins(30)), 1))
        self.assertIn("last assessment", self.prefused(PR.assess, d, vid, "high", at=stamp(mins(29))))
        b = self.ass(vid, "high", "waterlow", 0, True, at=31)
        self.assertEqual(self.conn.execute("SELECT kind, score, skin_checked FROM pressure_assessments WHERE id = ?", (b,)).fetchone()[:], ("review", 0, 1))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'pressure.assess' ORDER BY id")], ["at_risk", "high"])
        day = self.stay(pid=2, at=1, kind="day_case")
        self.ass(day, "none", "norton", 99, False, at=2)
        with self.assertRaises(PR.PressureError):
            PR.assess(self.conn, self.other, self.user("mgr2"), vid, "high", now=mins(50))
        self.conn.rollback()

    def test_turns_and_due(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("Assess the pressure ulcer risk first", self.prefused(PR.turn, a, vid))
        self.assertIn("clinical staff", self.prefused(PR.turn, self.user("desk"), vid))
        self.ass(vid, "at_risk", at=10)
        self.assertEqual(PR.due(self.conn, 1, vid, mins(10 + 360))["overdue"], False)
        d = PR.due(self.conn, 1, vid, mins(10 + 361))
        self.assertEqual((d["since"], d["hours"], d["overdue"]), (stamp(mins(10)), 6, True))
        self.assertIn("before the last one", self.prefused(PR.turn, a, vid, at=stamp(mins(9))))
        self.assertIn("future", self.prefused(PR.turn, a, vid, at=stamp(mins(3001))))
        self.turn(vid, 100)
        self.assertIn("already recorded at that minute", self.prefused(PR.turn, a, vid, at=stamp(mins(100))))
        self.assertIn("before the last one", self.prefused(PR.turn, a, vid, at=stamp(mins(99))))
        self.assertEqual(PR.due(self.conn, 1, vid, mins(100 + 361))["since"], stamp(mins(100)))
        self.ass(vid, "high", at=200)
        self.assertEqual(PR.due(self.conn, 1, vid, mins(200 + 240))["overdue"], False)
        self.assertEqual(PR.due(self.conn, 1, vid, mins(200 + 241))["overdue"], True)
        self.ass(vid, "none", "judgement", None, at=300)
        d = PR.due(self.conn, 1, vid, mins(3000))
        self.assertEqual((d["latest"]["risk"], d["since"], d["hours"], d["overdue"]), ("none", None, None, False))
        self.assertEqual(PR.due(self.conn, 1, self.stay(pid=2, at=0), mins(5))["latest"], None)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'pressure.turn'").fetchone()[0], "")

    def test_ulcers(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("clinical staff", self.prefused(PR.add_ulcer, self.user("desk"), vid, "Heel", "2", False))
        for args, words in ((("", "2", False), "Say where"), (("H", "2", False), "Say where"), ((None, "2", False), "Say where"),
                            (("x" * 41, "2", False), "40 characters"), (("Heel", "5", False), "category"), (("Heel", 2, False), "category"),
                            (("Heel", "2", None), "on admission"), (("Heel", "2", "no"), "on admission"), (("Heel", "2", 0), "on admission")):
            self.assertIn(words, self.prefused(PR.add_ulcer, a, vid, *args))
        self.assertIn("before the stay began", self.prefused(PR.add_ulcer, a, vid, "Heel", "2", False, at=stamp(mins(-1))))
        u = self.ulcer(vid, "deep_tissue", True, at=20, site="  Left   heel ", device="yes")
        r = self.conn.execute("SELECT * FROM pressure_ulcers WHERE id = ?", (u,)).fetchone()
        self.assertEqual((r["site"], r["category"], r["on_admission"], r["device_related"], r["found_at"]), ("Left heel", "deep_tissue", 1, 0, stamp(mins(20))))
        self.ulcer(vid, "mucosal", False, at=21, device=True)
        self.assertEqual(self.conn.execute("SELECT device_related FROM pressure_ulcers ORDER BY id DESC").fetchone()[0], 1)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'pressure.ulcer' ORDER BY id")], ["deep_tissue", "mucosal"])
        self.assertIn("not found", self.prefused(PR.heal, a, 9999))
        self.assertIn("not found", self.prefused(PR.heal, a, True))
        self.assertIn("before it was found", self.prefused(PR.heal, a, u, at=stamp(mins(19))))
        PR.heal(self.conn, self.clinic, a, u, now=mins(500))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT healed_at, healed_by FROM pressure_ulcers WHERE id = ?", (u,)).fetchone()[:], (stamp(mins(500)), a["id"]))
        self.assertIn("already marked healed", self.prefused(PR.heal, a, u))
        with self.assertRaises(PR.PressureError):
            PR.heal(self.conn, self.other, self.user("mgr2"), u + 1, now=mins(500))
        self.conn.rollback()


class Board(Svc):
    def test_board(self):
        a = self.stay(pid=1, at=0)
        b = self.stay(pid=2, at=5)
        c = self.stay(pid=self.person(), at=6)
        self.stay(pid=self.person("2015-01-01"), at=0)
        self.stay(pid=self.person(None), at=0)
        x = PR.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual(([v["id"] for v in x["unassessed"]], x["no_skin"], x["turn_due"]), ([a, b, c], [], []))
        self.ass(a, "high", skin=False, at=10)
        self.ass(b, "at_risk", "judgement", None, False, at=10)
        self.ass(c, "high", skin=True, at=10)
        x = PR.board(self.conn, self.clinic, now=mins(10 + 241))
        self.assertEqual(([v["id"] for v in x["unassessed"]], [v["id"] for v in x["no_skin"]], [(v["id"], v["hours"]) for v in x["turn_due"]]),
                         ([], [a], [(a, 4), (c, 4)]))
        self.ass(a, "high", skin=True, at=250)
        self.turn(c, 250)
        x = PR.board(self.conn, self.clinic, now=mins(10 + 361))
        self.assertEqual((x["no_skin"], [v["id"] for v in x["turn_due"]]), ([], [b]))
        self.assertEqual(PR.board(self.conn, self.other, now=mins(60)), {"unassessed": [], "no_skin": [], "turn_due": []})
        f = PR.for_visit(self.conn, 1, c, mins(300))
        self.assertEqual((len(f["assessments"]), [t["turned_at"] for t in f["turns"]], f["ulcers"], f["due"]["since"]), (1, [stamp(mins(250))], [], stamp(mins(250))))


class Report(Svc):
    def test_report(self):
        empty = PR.report(self.conn, self.clinic, TODAY, TODAY)
        zero = {k: 0 for k in PR.CATEGORIES}
        self.assertEqual(empty, {"stays": 0, "assessed": None, "at_risk": 0, "high": 0, "skin_checked": None, "ulcers": {"on_admission": zero, "acquired": zero}})
        s1 = self.stay(pid=1, at=0)
        self.ass(s1, "at_risk", "judgement", None, False, at=5)
        self.ass(s1, "high", skin=False, at=6)
        s2 = self.stay(pid=2, at=0)
        self.ass(s2, "high", skin=False, at=5)
        self.ass(s2, "high", skin=True, at=6)
        s3 = self.stay(pid=self.person(), at=1)
        self.ass(s3, "at_risk", "judgement", None, False, at=5)
        self.stay(pid=self.person(), at=2)
        young = self.stay(pid=self.person("2015-01-01"), at=2)
        self.ulcer(s1, "2", True, at=7)
        self.ulcer(s1, "3", False, at=8)
        self.ulcer(s3, "3", False, at=9)
        self.ulcer(young, "1", False, at=9)
        r = PR.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((r["stays"], r["assessed"], r["at_risk"], r["high"], r["skin_checked"]), (4, 75, 1, 2, 50))
        self.assertEqual((r["ulcers"]["on_admission"]["2"], r["ulcers"]["acquired"]["3"], r["ulcers"]["acquired"]["1"], sum(r["ulcers"]["acquired"].values())),
                         (1, 2, 0, 2))
        self.assertEqual(PR.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["stays"], 0)
        self.assertEqual(PR.report(self.conn, self.other, TODAY, TODAY)["stays"], 0)
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(PR.PressureError) as cm:
                PR.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(PR.report(self.conn, self.clinic, "2025-12-07", TODAY)["stays"], 4)


class Database(Svc):
    def test_checks_privacy_merge(self):
        vid = self.stay(pid=2)
        self.ass(vid, at=10)
        self.turn(vid, 20)
        u = self.ulcer(vid, at=30)
        for sql in ("UPDATE pressure_assessments SET score = NULL", "UPDATE pressure_assessments SET scale = 'judgement'",
                    "UPDATE pressure_assessments SET risk = 'severe'", "UPDATE pressure_assessments SET score = 100",
                    "UPDATE pressure_assessments SET kind = 'x'", "UPDATE pressure_ulcers SET category = '5'",
                    "UPDATE pressure_ulcers SET site = ''", "UPDATE pressure_ulcers SET healed_at = '2026-12-08 10:20', healed_by = 1",
                    "UPDATE pressure_ulcers SET healed_at = '2026-12-08 11:00'", "UPDATE pressure_ulcers SET on_admission = 2"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        for sql, args in (("""INSERT INTO pressure_assessments(clinic_id, patient_id, visit_id, kind, risk, scale, assessed_at, assessed_by)
                              VALUES (1, 2, ?, 'admission', 'none', 'judgement', '2026-12-08 10:40', 1)""", (vid,)),
                          ("INSERT INTO pressure_turns(clinic_id, patient_id, visit_id, turned_at, turned_by) VALUES (1, 2, ?, '2026-12-08 10:20', 1)", (vid,))):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        for t in ("pressure_assessments", "pressure_turns", "pressure_ulcers"):
            self.assertIn(t, privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(40))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual({r[0] for t in ("pressure_assessments", "pressure_turns", "pressure_ulcers")
                          for r in self.conn.execute(f"SELECT patient_id FROM {t}")}, {1})
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT site FROM pressure_ulcers WHERE id = ?", (u,)).fetchone()[0], "(removed)")


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        dent = self.login("dent")
        self.assertIn("/pressure", self.page(dent, "/wards"))
        self.assertIn(f"/pressure/visit/{vid}", self.page(dent, "/pressure"))
        page = self.page(dent, f"/pressure/visit/{vid}")
        self.assertIn("Record the assessment", page)
        self.assertNotIn("Position changed", page)
        bad = self.post(dent, f"/pressure/visit/{vid}/assess", {"risk": "high", "scale": "braden", "score": ""}, follow_redirects=True)
        self.assertIn("score on the scale", bad.get_data(as_text=True))
        self.post(dent, f"/pressure/visit/{vid}/assess", {"risk": "high", "scale": "braden", "score": "10", "skin_checked": "1"})
        self.assertEqual(self.conn.execute("SELECT risk, score, skin_checked FROM pressure_assessments").fetchone()[:], ("high", 10, 1))
        self.post(dent, f"/pressure/visit/{vid}/assess", {"risk": "high", "scale": "judgement", "score": ""})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pressure_assessments").fetchone()[0], 2)
        self.assertIn("Position changed", self.page(dent, f"/pressure/visit/{vid}"))
        self.post(dent, f"/pressure/visit/{vid}/turn", {})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pressure_turns").fetchone()[0], 1)
        bad = self.post(dent, f"/pressure/visit/{vid}/ulcer", {"site": "Sacrum", "category": "2"}, follow_redirects=True)
        self.assertIn("on admission", bad.get_data(as_text=True))
        self.post(dent, f"/pressure/visit/{vid}/ulcer", {"site": "<b>Sacrum</b>", "category": "2", "on_admission": "no", "device": "1"})
        u = self.conn.execute("SELECT id, on_admission, device_related FROM pressure_ulcers").fetchone()
        self.assertEqual(tuple(u)[1:], (0, 1))
        self.assertIn("&lt;b&gt;Sacrum&lt;/b&gt;", self.page(dent, f"/pressure/visit/{vid}"))
        self.post(dent, f"/pressure/ulcer/{u[0]}/heal", {})
        self.assertIsNotNone(self.conn.execute("SELECT healed_at FROM pressure_ulcers").fetchone()[0])
        for url in ("/pressure/visit/9999/assess", "/pressure/visit/9999/turn", "/pressure/visit/9999/ulcer", "/pressure/ulcer/9999/heal"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertEqual(dent.get("/pressure/visit/9999").status_code, 404)
        self.assertIn("one year or less", self.page(dent, "/pressure?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/pressure").status_code, 200)


class Gaps(Svc):
    def test_edges(self):
        d = self.user("dent")
        done = self.stay(pid=2, at=0)
        V.finish(self.conn, self.clinic, 1, done, "home", now=mins(5))
        self.conn.commit()
        self.assertIn("going on", self.prefused(PR.assess, d, done, "high"))
        vid = self.stay(pid=1, at=0)
        self.assertIn("scale used", self.prefused(PR.assess, d, vid, "high", None, 5))
        self.ass(vid, "high", at=100)
        self.assertEqual(PR.due(self.conn, 1, vid, mins(30))["hours"], 0)
        self.turn(vid, 110)
        self.turn(vid, 120)
        self.assertEqual([t["turned_at"] for t in PR.for_visit(self.conn, 1, vid, mins(130))["turns"]], [stamp(mins(120)), stamp(mins(110))])
        late = self.stay(pid=self.person(), at=24 * 60)
        self.assertEqual(PR.report(self.conn, self.clinic, TODAY, TODAY)["stays"], 2)
        self.assertNotIn(done, [v["id"] for v in PR.board(self.conn, self.clinic, now=mins(130))["unassessed"]])
        self.assertTrue(late)

    def test_rounding(self):
        for i in range(3):
            vid = self.stay(pid=self.person(), at=i)
            if i < 2:
                self.ass(vid, "high", skin=(i == 0), at=10 + i)
        self.ass(self.stay(pid=1, at=5), "high", skin=True, at=20)
        r = PR.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((r["stays"], r["assessed"], r["high"], r["skin_checked"]), (4, 75, 3, 67))
        self.ass(self.stay(pid=2, at=6), "none", "judgement", None, False, at=21)
        self.assertEqual(PR.report(self.conn, self.clinic, TODAY, TODAY)["assessed"], 80)
        self.conn.execute("UPDATE patients SET dob = '1950-01-01'")
        for i in range(1):
            self.stay(pid=self.person(), at=30)
        self.assertEqual(PR.report(self.conn, self.clinic, TODAY, TODAY)["assessed"], 67)

    def test_pages_skin_and_healed(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        dent = self.login("dent")
        self.post(dent, f"/pressure/visit/{vid}/assess", {"risk": "high", "scale": "braden", "score": "10"})
        self.assertEqual(self.conn.execute("SELECT skin_checked FROM pressure_assessments").fetchone()[0], 0)
        self.post(dent, f"/pressure/visit/{vid}/ulcer", {"site": "Sacrum", "category": "2", "on_admission": "yes"})
        u = self.conn.execute("SELECT id FROM pressure_ulcers").fetchone()[0]
        self.assertIn(f"/pressure/ulcer/{u}/heal", self.page(dent, f"/pressure/visit/{vid}"))
        self.post(dent, f"/pressure/ulcer/{u}/heal", {})
        self.assertNotIn(f"/pressure/ulcer/{u}/heal", self.page(dent, f"/pressure/visit/{vid}"))
