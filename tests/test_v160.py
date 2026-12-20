"""v0.160: delirium screening with the 4AT for adults on a stay (alertness, AMT4, months backwards, acute change; 0 unlikely, 1 to 3 possible
cognitive impairment, 4 or more possible delirium; a reason when a test could not be tried), the clinical assessment after a screen of 4 or
more by a dentist or a manager; board and report (NICE CG103; the 4AT user guide). All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import delirium as DE, merge, privacy, visits as V

CLEAR = ("normal", "none", "seven_plus", "no")


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1950-01-01' WHERE id IN (1, 2)")
        self.conn.commit()

    def person(self, dob="1945-01-01"):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Esi', 'Test', ?, '0200000000')",
                                (dob,)).lastrowid
        self.conn.commit()
        return pid

    def stay(self, pid=1, at=0, kind="inpatient"):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at))
        self.conn.commit()
        return vid

    def scr(self, vid, items=CLEAR, reason="", at=30):
        s = DE.screen(self.conn, self.clinic, self.user("asst"), vid, *items, reason, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return self.conn.execute("SELECT * FROM delirium_screens WHERE id = ?", (s,)).fetchone()

    def drefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM delirium_screens ORDER BY id")]
        kw.setdefault("now", mins(3000))
        with self.assertRaises(DE.DeliriumError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM delirium_screens ORDER BY id")], snap)
        return str(cm.exception)


class Screen(Svc):
    def test_scores(self):
        vid = self.stay()
        cases = ((CLEAR, 0, "unlikely"), (("normal", "one", "seven_plus", "no"), 1, "impairment"), (("normal", "two_plus", "fewer", "no"), 3, "impairment"),
                 (("abnormal", "none", "seven_plus", "no"), 4, "delirium"), (("normal", "none", "seven_plus", "yes"), 4, "delirium"),
                 (("abnormal", "untestable", "untestable", "yes"), 12, "delirium"))
        for n, (items, total, band) in enumerate(cases):
            r = self.scr(vid, items, "Too drowsy" if "untestable" in items else "", at=30 + n)
            self.assertEqual((r["total"], r["band"]), (total, band), items)
        self.assertEqual([DE.band(t) for t in (0, 1, 3, 4, 12)], ["unlikely", "impairment", "impairment", "delirium", "delirium"])
        self.assertEqual([x[0] for x in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'delirium.screen'")], ["0", "1", "3", "4", "4", "12"])

    def test_refusals(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("clinical staff", self.drefused(DE.screen, self.user("desk"), vid, *CLEAR))
        out = self.reg(pid=2, at=0)
        self.conn.commit()
        for v in (9999, True, str(vid), out):
            self.assertIn("going on", self.drefused(DE.screen, a, v, *CLEAR))
        for items, words in ((("odd", "none", "seven_plus", "no"), "alertness"), (("normal", "two", "seven_plus", "no"), "AMT4"),
                             (("normal", "none", None, "no"), "months backwards"), (("normal", "none", "seven_plus", True), "acute change")):
            self.assertIn(words, self.drefused(DE.screen, a, vid, *items))
        for items, reason, words in ((("normal", "untestable", "seven_plus", "no"), "", "why the test"), (("normal", "none", "untestable", "no"), " ab ", "why the test"),
                                     (CLEAR, "Drowsy", "only when a test could not"), (("normal", "untestable", "seven_plus", "no"), "x" * 81, "80 characters")):
            self.assertIn(words, self.drefused(DE.screen, a, vid, *items, reason))
        for at, words in (("soon", "2026-12-31 14:30"), (stamp(mins(-5)), "before the stay"), (stamp(mins(3001)), "future")):
            self.assertIn(words, self.drefused(DE.screen, a, vid, *CLEAR, at=at))
        r = self.scr(vid, ("normal", "untestable", "fewer", "no"), "  Hard   of hearing ", at=30)
        self.assertEqual((r["reason"], r["total"], r["screened_at"], r["patient_id"]), ("Hard of hearing", 3, stamp(mins(30)), 1))
        self.assertIn("before the stay began or the last", self.drefused(DE.screen, a, vid, *CLEAR, at=stamp(mins(20))))
        child = self.stay(self.person("2010-01-01"))
        self.assertIn("18 or over", self.drefused(DE.screen, a, child, *CLEAR))
        self.assertIn("date of birth", self.drefused(DE.screen, a, self.stay(self.person(None)), *CLEAR))
        self.assertEqual(self.scr(self.stay(self.person("2008-12-08")))["band"], "unlikely")
        self.assertIn("18 or over", self.drefused(DE.screen, a, self.stay(self.person("2008-12-11")), *CLEAR))
        done = self.stay(self.person())
        V.finish(self.conn, self.clinic, 1, done, "home", now=mins(5))
        self.conn.commit()
        self.assertIn("going on", self.drefused(DE.screen, a, done, *CLEAR))


class Assess(Svc):
    def test_assess(self):
        vid = self.stay()
        low = self.scr(vid, at=30)
        pos = self.scr(vid, ("abnormal", "one", "fewer", "yes"), at=40)
        d = self.user("dent")
        self.assertIn("dentist or a manager", self.drefused(DE.assess, self.user("asst"), pos["id"], "delirium"))
        for s in (9999, True, str(pos["id"])):
            self.assertIn("not found", self.drefused(DE.assess, d, s, "delirium"))
        with self.assertRaises(DE.DeliriumError):
            DE.assess(self.conn, self.other, self.user("mgr2"), pos["id"], "delirium", now=mins(50))
        self.conn.rollback()
        self.assertIn("4 or more", self.drefused(DE.assess, d, low["id"], "delirium"))
        for o in ("maybe", None):
            self.assertIn("outcome", self.drefused(DE.assess, d, pos["id"], o))
        self.assertIn("before the screen", self.drefused(DE.assess, d, pos["id"], "delirium", at=stamp(mins(39))))
        DE.assess(self.conn, self.clinic, d, pos["id"], "delirium", at=stamp(mins(45)), now=mins(60))
        self.conn.commit()
        r = self.conn.execute("SELECT outcome, assessed_at, assessed_by FROM delirium_screens WHERE id = ?", (pos["id"],)).fetchone()
        self.assertEqual(tuple(r), ("delirium", stamp(mins(45)), d["id"]))
        self.assertIn("already recorded", self.drefused(DE.assess, d, pos["id"], "no_delirium"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'delirium.assess'").fetchone()[0], "delirium")


class Board(Svc):
    def test_board_and_report(self):
        new = self.stay(1)
        pos_stay = self.stay(2)
        young = self.stay(self.person("1980-01-01"))
        s = self.scr(pos_stay, ("normal", "none", "seven_plus", "yes"), at=30)
        b = DE.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual(([v["id"] for v in b["unscreened"]], [(v["id"], v["screen_id"], v["total"]) for v in b["waiting"]], b["delirium"]),
                         ([new], [(pos_stay, s["id"], 4)], []))
        self.assertNotIn(young, [v["id"] for v in b["unscreened"]])
        s2 = self.scr(pos_stay, ("abnormal", "none", "seven_plus", "yes"), at=40)
        self.assertEqual([v["screen_id"] for v in DE.board(self.conn, self.clinic, now=mins(60))["waiting"]], [s["id"], s2["id"]])
        DE.assess(self.conn, self.clinic, self.user("dent"), s["id"], "no_delirium", now=mins(50))
        DE.assess(self.conn, self.clinic, self.user("dent"), s2["id"], "delirium", now=mins(50))
        self.conn.commit()
        b = DE.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual((b["waiting"], [v["id"] for v in b["delirium"]]), ([], [pos_stay]))
        V.finish(self.conn, self.clinic, 1, new, "home", now=mins(70))
        self.conn.commit()
        self.assertEqual(DE.board(self.conn, self.clinic, now=mins(80))["unscreened"], [])
        self.assertEqual(DE.board(self.conn, self.other, now=mins(80)), {"unscreened": [], "waiting": [], "delirium": []})
        self.assertEqual([x["id"] for x in DE.for_visit(self.conn, 1, pos_stay)], [s["id"], s2["id"]])
        self.scr(self.stay(self.person()), ("normal", "one", "seven_plus", "no"), at=30)
        self.scr(young, at=30)
        r = DE.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(r, {"stays": 3, "screened": 67, "bands": {"unlikely": 0, "impairment": 1, "delirium": 2}, "assessed": 2, "delirium": 1})
        self.stay(self.person(), at=24 * 60)
        self.assertEqual(DE.report(self.conn, self.clinic, TODAY, TODAY)["stays"], 3)
        self.assertEqual(DE.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["stays"], 1)
        self.assertEqual(DE.report(self.conn, self.other, TODAY, TODAY)["stays"], 0)
        empty = DE.report(self.conn, self.clinic, "2026-11-01", "2026-11-01")
        self.assertEqual((empty["stays"], empty["screened"]), (0, None))
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(DE.DeliriumError) as cm:
                DE.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(DE.report(self.conn, self.clinic, "2025-12-07", TODAY)["stays"], 3)


class Database(Svc):
    def test_checks_privacy_merge(self):
        vid = self.stay(2)
        self.scr(vid, ("normal", "untestable", "seven_plus", "yes"), "Too drowsy", at=10)
        for sql in ("UPDATE delirium_screens SET total = 5", "UPDATE delirium_screens SET band = 'impairment'", "UPDATE delirium_screens SET reason = ''",
                    "UPDATE delirium_screens SET amt4 = 'none', total = 4", "UPDATE delirium_screens SET alertness = 'odd'", "UPDATE delirium_screens SET change = 'maybe'",
                    "UPDATE delirium_screens SET months = 'all'", "UPDATE delirium_screens SET amt4 = 'two'",
                    "UPDATE delirium_screens SET outcome = 'delirium'", "UPDATE delirium_screens SET outcome = 'delirium', assessed_at = '2026-12-08 10:30'",
                    "UPDATE delirium_screens SET outcome = 'delirium', assessed_at = '2026-12-08 10:05', assessed_by = 1",
                    "UPDATE delirium_screens SET outcome = 'odd', assessed_at = '2026-12-08 10:30', assessed_by = 1",
                    "UPDATE delirium_screens SET assessed_at = '2026-12-08 10:30', assessed_by = 1",
                    "UPDATE delirium_screens SET outcome = 'delirium', assessed_by = 1"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        low = self.scr(vid, at=20)
        for sql in ("UPDATE delirium_screens SET outcome = 'delirium', assessed_at = '2026-12-08 10:30', assessed_by = 1 WHERE id = ?",
                    "UPDATE delirium_screens SET reason = 'x' WHERE id = ?"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, (low["id"],))
            self.conn.rollback()
        self.conn.execute("UPDATE delirium_screens SET amt4 = 'two_plus', reason = '' WHERE amt4 = 'untestable'")
        self.conn.rollback()
        self.assertIn("delirium_screens", privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(80))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT patient_id FROM delirium_screens")}, {1})
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(sorted(r[0] for r in self.conn.execute("SELECT reason FROM delirium_screens")), ["", "(removed)"])
        self.assertNotIn("drowsy", " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log")).lower())


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("/delirium", self.page(asst, "/wards"))
        board = self.page(asst, "/delirium")
        self.assertIn(f"/delirium/visit/{vid}", board)
        self.assertIn("CC BY 4.0", board)
        self.assertIn("Record the screen", self.page(asst, f"/delirium/visit/{vid}"))
        self.assertIn("Pick the alertness", self.post(asst, f"/delirium/visit/{vid}/screen", {}, follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/delirium/visit/{vid}/screen", {"alertness": "abnormal", "amt4": "untestable", "months": "fewer", "change": "no", "reason": "<b>Asleep</b>"})
        r = self.conn.execute("SELECT id, total, band FROM delirium_screens").fetchone()
        self.assertEqual(tuple(r)[1:], (7, "delirium"))
        page = self.page(asst, f"/delirium/visit/{vid}")
        self.assertIn("&lt;b&gt;Asleep&lt;/b&gt;", page)
        self.assertNotIn(f"/delirium/screen/{r[0]}/assess", page)
        self.assertIn("Waiting for a dentist or a manager", page)
        dent = self.login("dent")
        self.assertIn(f"/delirium/screen/{r[0]}/assess", self.page(dent, f"/delirium/visit/{vid}"))
        self.post(dent, f"/delirium/screen/{r[0]}/assess", {"outcome": "delirium"})
        self.assertEqual(self.conn.execute("SELECT outcome FROM delirium_screens").fetchone()[0], "delirium")
        self.post(dent, f"/delirium/visit/{vid}/screen", dict(zip(("alertness", "amt4", "months", "change"), CLEAR)))
        low = self.conn.execute("SELECT id FROM delirium_screens ORDER BY id DESC").fetchone()[0]
        self.assertNotIn(f"/delirium/screen/{low}/assess", self.page(dent, f"/delirium/visit/{vid}"))
        for url in ("/delirium/visit/9999/screen", "/delirium/screen/9999/assess"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertEqual(dent.get("/delirium/visit/9999").status_code, 404)
        self.assertIn("one year or less", self.page(dent, "/delirium?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/delirium").status_code, 200)


class Gaps(Svc):
    def test_edges(self):
        a, d = self.user("asst"), self.user("dent")
        vid = self.stay(1)
        self.assertIn("alertness", self.drefused(DE.screen, a, vid, ["normal"], "none", "seven_plus", "no"))
        low = self.scr(vid, ("normal", "one", "seven_plus", "no"), at=30)
        pos = self.scr(vid, ("abnormal", "none", "seven_plus", "no"), at=40)
        DE.assess(self.conn, self.clinic, d, pos["id"], "no_delirium", now=mins(50))
        self.conn.commit()
        b = DE.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual((b["waiting"], b["delirium"]), ([], []))
        self.assertEqual(DE.report(self.conn, self.clinic, TODAY, TODAY)["delirium"], 0)
        for sql in ("UPDATE delirium_screens SET amt4 = 'two', total = 2 WHERE id = ?", "UPDATE delirium_screens SET months = 'all', total = 3 WHERE id = ?",
                    "UPDATE delirium_screens SET change = 'maybe' WHERE id = ?"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, (low["id"],))
            self.conn.rollback()
