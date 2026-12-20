"""v0.165: nutrition screening for adults admitted with 'MUST' (body mass index, unplanned weight loss, acute disease effect; low, medium, high;
judged risk when nothing can be measured), referral to a dietitian for high risk, screens due weekly; board and report (NICE CG32; BAPEN
'MUST'). All data here is made up."""
from decimal import Decimal

from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import merge, nutrition as NU, privacy, visits as V


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1950-01-01' WHERE id IN (1, 2)")
        self.conn.commit()

    def person(self, dob="1960-01-01"):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Esi', 'Test', ?, '0200000000')",
                                (dob,)).lastrowid
        self.conn.commit()
        return pid

    def stay(self, pid=1, at=0, kind="inpatient"):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at))
        self.conn.commit()
        return vid

    def scr(self, vid, weight="70", height=170, usual=None, acute=False, judged=None, at=30):
        s = NU.screen(self.conn, self.clinic, self.user("asst"), vid, weight, height, usual, acute, judged, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return self.conn.execute("SELECT * FROM nutrition_screens WHERE id = ?", (s,)).fetchone()

    def nrefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM nutrition_screens ORDER BY id")]
        kw.setdefault("now", mins(3000))
        with self.assertRaises(NU.NutritionError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM nutrition_screens ORDER BY id")], snap)
        return str(cm.exception)


class Scores(Svc):
    def test_bands(self):
        h = 170
        for w, b, s in (("58", "20.1", 0), ("57.9", "20.0", 1), ("53.4", "18.5", 1), ("53.3", "18.4", 2)):
            value = NU.bmi(Decimal(w), h)
            self.assertEqual((str(value), NU.bmi_score(value)), (b, s), w)
        for now_, p, s in (("76.1", "4.9", 0), ("76", "5.0", 1), ("72", "10.0", 1), ("71.9", "10.1", 2), ("81", "-1.3", 0)):
            pct = NU.loss_percent(Decimal(now_), Decimal("80"))
            self.assertEqual((str(pct), NU.loss_score(pct)), (p, s), now_)
        self.assertEqual([NU.risk_of(t) for t in (0, 1, 2, 4, 6)], ["low", "medium", "high", "high", "high"])

    def test_screen(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("clinical staff", self.nrefused(NU.screen, self.user("desk"), vid, "70", 170))
        out = self.reg(pid=2, at=0)
        self.conn.commit()
        for v in (9999, True, str(vid), out):
            self.assertIn("going on", self.nrefused(NU.screen, a, v, "70", 170))
        for args, words in ((("1.5", 170), "weight in kg"), (("401", 170), "weight in kg"), (("70.25", 170), "weight in kg"), (("x", 170), "weight in kg"),
                            ((70.5, 170), "weight in kg"), ((True, 170), "weight in kg"), (("NaN", 170), "weight in kg"), (("70", 49), "whole centimetres"),
                            (("70", 251), "whole centimetres"), (("70", "170"), "whole centimetres"), (("70", True), "whole centimetres"),
                            (("70", 170, "1"), "usual weight"), ((None, None, "80"), "today's weight"), (("70", 170, None, "yes"), "acutely ill"),
                            ((None, None), "pick the risk judged"), ((None, None, None, False, "severe"), "pick the risk judged"),
                            (("70", 170, None, False, "low"), "leave the judged risk empty"), (("70", None), "pick the risk judged")):
            self.assertIn(words, self.nrefused(NU.screen, a, vid, *args))
        for at, words in (("soon", "2026-12-31 14:30"), (stamp(mins(-5)), "before the stay"), (stamp(mins(3001)), "future")):
            self.assertIn(words, self.nrefused(NU.screen, a, vid, "70", 170, at=at))
        r = self.scr(vid, "53.3", 170, "60", at=30)
        self.assertEqual((r["kind"], r["weight_kg"], r["bmi"], r["usual_weight_kg"], r["loss_percent"], r["total"], r["risk"], r["method"], r["acute"],
                          r["screened_at"], r["patient_id"]), ("admission", "53.3", "18.4", "60.0", "11.2", 4, "high", "measured", 0, stamp(mins(30)), 1))
        self.assertIn("before the stay began or the last", self.nrefused(NU.screen, a, vid, "70", 170, at=stamp(mins(20))))
        r = self.scr(vid, "70", None, "71", at=40)
        self.assertEqual((r["kind"], r["bmi"], r["loss_percent"], r["total"], r["risk"]), ("review", None, "1.4", 0, "low"))
        r = self.scr(vid, "70", 170, None, True, at=50)
        self.assertEqual((r["total"], r["risk"]), (2, "high"))
        r = self.scr(vid, None, None, None, True, "medium", at=60)
        self.assertEqual((r["method"], r["total"], r["risk"], r["weight_kg"]), ("judged", None, "medium", None))
        self.assertEqual([x[0] for x in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'nutrition.screen'")], ["high", "low", "high", "medium"])

    def test_age(self):
        child = self.stay(self.person("2010-01-01"))
        self.assertIn("18 or over", self.nrefused(NU.screen, self.user("asst"), child, "50", 160))
        self.assertIn("date of birth", self.nrefused(NU.screen, self.user("asst"), self.stay(self.person(None)), "50", 160))
        eighteen = self.stay(self.person("2008-12-08"))
        self.assertEqual(self.scr(eighteen)["risk"], "low")
        self.assertIn("18 or over", self.nrefused(NU.screen, self.user("asst"), self.stay(self.person("2008-12-11")), "50", 160))


class Refer(Svc):
    def test_refer(self):
        vid = self.stay()
        low = self.scr(vid, at=30)
        high = self.scr(vid, "50", 170, at=40)
        a = self.user("asst")
        self.assertIn("clinical staff", self.nrefused(NU.refer, self.user("desk"), high["id"]))
        for s in (9999, True, str(high["id"])):
            self.assertIn("not found", self.nrefused(NU.refer, a, s))
        with self.assertRaises(NU.NutritionError):
            NU.refer(self.conn, self.other, self.user("mgr2"), high["id"], now=mins(50))
        self.conn.rollback()
        self.assertIn("high risk", self.nrefused(NU.refer, a, low["id"]))
        self.assertIn("before the screen", self.nrefused(NU.refer, a, high["id"], at=stamp(mins(39))))
        NU.refer(self.conn, self.clinic, a, high["id"], at=stamp(mins(45)), now=mins(60))
        self.conn.commit()
        r = self.conn.execute("SELECT referred_at, referred_by FROM nutrition_screens WHERE id = ?", (high["id"],)).fetchone()
        self.assertEqual(tuple(r), (stamp(mins(45)), a["id"]))
        self.assertIn("already recorded", self.nrefused(NU.refer, a, high["id"]))


class Board(Svc):
    def test_board_and_page(self):
        new = self.stay(1)
        high = self.stay(2)
        self.stay(self.person("2010-01-01"))
        s = self.scr(high, "50", 170, at=30)
        b = NU.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual(([v["id"] for v in b["unscreened"]], b["due"], [(v["id"], v["screen_id"]) for v in b["not_referred"]]), ([new], [], [(high, s["id"])]))
        later = self.scr(high, "70", 170, at=40)
        b = NU.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual(b["not_referred"], [])
        week = mins(40 + 7 * 24 * 60)
        self.assertEqual(NU.board(self.conn, self.clinic, now=week)["due"], [])
        due = NU.board(self.conn, self.clinic, now=week + (mins(1) - mins(0)))["due"]
        self.assertEqual([(v["id"], v["last"]) for v in due], [(high, later["screened_at"])])
        V.finish(self.conn, self.clinic, 1, new, "home", now=mins(70))
        self.conn.commit()
        self.assertEqual(NU.board(self.conn, self.clinic, now=mins(80))["unscreened"], [])
        self.assertEqual(NU.board(self.conn, self.other, now=mins(80)), {"unscreened": [], "due": [], "not_referred": []})
        self.assertEqual([x["id"] for x in NU.for_visit(self.conn, 1, high)], [s["id"], later["id"]])


class Report(Svc):
    def test_report(self):
        empty = NU.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(empty, {"stays": 0, "screened": None, "risks": {"low": 0, "medium": 0, "high": 0}, "referred": None})
        s1, s2, s3 = self.stay(1), self.stay(2), self.stay(self.person())
        self.stay(self.person("2010-01-01"))
        a = self.scr(s1, "50", 170, at=30)
        self.scr(s2, "50", 170, at=30)
        self.scr(s2, "70", 170, at=31)
        b = self.scr(s3, "50", 170, at=30)
        NU.refer(self.conn, self.clinic, self.user("asst"), a["id"], now=mins(40))
        self.conn.commit()
        self.assertTrue(b)
        r = NU.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(r, {"stays": 3, "screened": 100, "risks": {"low": 1, "medium": 0, "high": 2}, "referred": 50})
        self.stay(self.person(), at=24 * 60)
        self.assertEqual(NU.report(self.conn, self.clinic, TODAY, TODAY)["stays"], 3)
        self.assertEqual(NU.report(self.conn, self.clinic, "2026-12-09", "2026-12-09"), {"stays": 1, "screened": 0, "risks": {"low": 0, "medium": 0, "high": 0}, "referred": None})
        self.stay(self.person(), at=1)
        self.stay(self.person(), at=2)
        self.assertEqual(NU.report(self.conn, self.clinic, TODAY, TODAY)["screened"], 60)
        self.assertEqual(NU.report(self.conn, self.other, TODAY, TODAY)["stays"], 0)
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(NU.NutritionError) as cm:
                NU.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(NU.report(self.conn, self.clinic, "2025-12-07", TODAY)["stays"], 5)


class Database(Svc):
    def test_checks_privacy_merge(self):
        vid = self.stay(2)
        self.scr(vid, "50", 170, at=10)
        for sql in ("UPDATE nutrition_screens SET risk = 'low'", "UPDATE nutrition_screens SET total = NULL", "UPDATE nutrition_screens SET method = 'judged'",
                    "UPDATE nutrition_screens SET bmi = NULL, loss_percent = NULL", "UPDATE nutrition_screens SET height_cm = NULL",
                    "UPDATE nutrition_screens SET loss_percent = '5.0'", "UPDATE nutrition_screens SET acute = 2", "UPDATE nutrition_screens SET kind = 'other'",
                    "UPDATE nutrition_screens SET referred_at = '2026-12-08 10:30'", "UPDATE nutrition_screens SET referred_at = '2026-12-08 10:05', referred_by = 1",
                    "UPDATE nutrition_screens SET total = 7, risk = 'high'", "UPDATE nutrition_screens SET height_cm = 300",
                    "UPDATE nutrition_screens SET method = 'judged', total = NULL", "UPDATE nutrition_screens SET risk = 'none'"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.conn.execute("UPDATE nutrition_screens SET total = 1, risk = 'medium'")
        self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO nutrition_screens(clinic_id, patient_id, visit_id, kind, acute, method, risk, screened_at, screened_by) "
                              "SELECT clinic_id, patient_id, visit_id, 'admission', 0, 'judged', 'low', screened_at, screened_by FROM nutrition_screens")
        self.conn.rollback()
        self.assertIn("nutrition_screens", privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(80))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT patient_id FROM nutrition_screens").fetchone()[0], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("/nutrition", self.page(asst, "/wards"))
        self.assertIn(f"/nutrition/visit/{vid}", self.page(asst, "/nutrition"))
        self.assertIn("Record the screen", self.page(asst, f"/nutrition/visit/{vid}"))
        for form, words in (({"weight": "70", "height": "1.7"}, "whole centimetres"), ({}, "pick the risk judged")):
            self.assertIn(words, self.post(asst, f"/nutrition/visit/{vid}/screen", form, follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/nutrition/visit/{vid}/screen", {"weight": " 50.0 ", "height": "170", "usual_weight": "", "acute": "1"})
        r = self.conn.execute("SELECT id, weight_kg, bmi, total, risk, acute FROM nutrition_screens").fetchone()
        self.assertEqual(tuple(r)[1:], ("50.0", "17.3", 4, "high", 1))
        page = self.page(asst, f"/nutrition/visit/{vid}")
        for word in ("17.3", "High risk", "Refer to a dietitian or the nutrition support team", f"/nutrition/screen/{r[0]}/refer"):
            self.assertIn(word, page)
        self.post(asst, f"/nutrition/screen/{r[0]}/refer", {})
        self.assertIsNotNone(self.conn.execute("SELECT referred_at FROM nutrition_screens").fetchone()[0])
        self.assertNotIn(f"/nutrition/screen/{r[0]}/refer", self.page(asst, f"/nutrition/visit/{vid}"))
        self.post(asst, f"/nutrition/visit/{vid}/screen", {"judged": "medium"})
        self.assertEqual(self.conn.execute("SELECT method FROM nutrition_screens ORDER BY id DESC").fetchone()[0], "judged")
        for url in ("/nutrition/visit/9999/screen", "/nutrition/screen/9999/refer"):
            self.assertEqual(self.post(asst, url, {}).status_code, 404, url)
        self.assertEqual(asst.get("/nutrition/visit/9999").status_code, 404)
        self.assertIn("one year or less", self.page(asst, "/nutrition?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/nutrition").status_code, 200)


class Gaps(Svc):
    def test_edges(self):
        a = self.user("asst")
        done = self.stay(2)
        V.finish(self.conn, self.clinic, 1, done, "home", now=mins(5))
        self.conn.commit()
        self.assertIn("going on", self.nrefused(NU.screen, a, done, "70", 170))
        vid = self.stay(1)
        for w in ("Infinity", "-Infinity", "sNaN"):
            self.assertIn("weight in kg", self.nrefused(NU.screen, a, vid, w, 170))
        high = self.scr(vid, "50", 170, at=30)
        NU.refer(self.conn, self.clinic, a, high["id"], now=mins(40))
        self.conn.commit()
        self.assertEqual(NU.board(self.conn, self.clinic, now=mins(50))["not_referred"], [])

    def test_shares_pages_and_database(self):
        s = [self.stay(1), self.stay(2), self.stay(self.person())]
        for vid in s[:2]:
            self.scr(vid, "50", 170, at=30)
        self.assertEqual(NU.report(self.conn, self.clinic, TODAY, TODAY)["screened"], 67)
        self.scr(s[2], "50", 170, at=30)
        for row in self.conn.execute("SELECT id FROM nutrition_screens ORDER BY id LIMIT 2").fetchall():
            NU.refer(self.conn, self.clinic, self.user("asst"), row[0], now=mins(40))
        self.conn.commit()
        self.assertEqual(NU.report(self.conn, self.clinic, TODAY, TODAY)["referred"], 67)
        low = self.scr(s[0], "70", 170, at=50)
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE nutrition_screens SET referred_at = '2026-12-08 11:00', referred_by = 1 WHERE id = ?", (low["id"],))
        self.conn.rollback()
        judged = self.scr(s[1], None, None, None, False, "low", at=50)
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE nutrition_screens SET risk = 'none' WHERE id = ?", (judged["id"],))
        self.conn.rollback()

    def test_page_inputs(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("whole centimetres", self.post(asst, f"/nutrition/visit/{vid}/screen", {"weight": "70", "height": "170.5"},
                                                     follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/nutrition/visit/{vid}/screen", {"weight": "70", "height": "170", "judged": " "})
        r = self.conn.execute("SELECT id, risk FROM nutrition_screens").fetchone()
        self.assertEqual(r[1], "low")
        self.assertNotIn(f"/nutrition/screen/{r[0]}/refer", self.page(asst, f"/nutrition/visit/{vid}"))
