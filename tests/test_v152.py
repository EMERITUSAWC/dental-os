"""v0.152: treatment for wasting and nutritional oedema in children of 6 to 59 months: severe and moderate from MUAC, any z-score and oedema; visits
with the therapeutic food given; recovery only after two visits in a row with MUAC 125 mm or more, no oedema and any z-score -2 or more (WHO, 2023);
other outcomes; board and report. All data here is made up."""
from tests.test_v151 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import maternity as M, merge, privacy, wasting as WS


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '2025-06-08', gender = 'Male' WHERE id = 2")      # 18 months on the test day
        self.conn.commit()

    def opened(self, muac=110, whz=None, oedema="none", on=-14, care="outpatient", rutf=14):
        c = WS.open_case(self.conn, self.clinic, self.user("asst"), 2, muac, whz, oedema, 8000, care, rutf, iso(on), now=day())
        self.conn.commit()
        return c

    def visit(self, c, muac, on, whz=None, oedema="none", rutf=14):
        v = WS.add_visit(self.conn, self.clinic, self.user("asst"), c, muac, whz, oedema, 8200, rutf, iso(on), now=day())
        self.conn.commit()
        return v

    def wrefused(self, fn, *a, **kw):
        tabs = ("wasting_cases", "wasting_visits")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(M.MaternityError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Classify(Svc):
    def test_classify(self):
        cases = ((114, None, "none"), (115, None, "none"), (124, None, "none"), (125, None, "none"), (130, -3.1, "none"), (130, -3.0, "none"),
                 (130, -2.1, "none"), (130, -2.0, "none"), (140, None, "+"))
        self.assertEqual([WS.classify(*c) for c in cases], ["severe", "moderate", "moderate", None, "severe", "moderate", "moderate", None, "severe"])
        self.assertEqual([WS.well(v) for v in ({"muac_mm": 125, "oedema": "none", "whz": None}, {"muac_mm": 124, "oedema": "none", "whz": None},
                                                 {"muac_mm": 130, "oedema": "+", "whz": None}, {"muac_mm": 130, "oedema": "none", "whz": -2.0},
                                                 {"muac_mm": 130, "oedema": "none", "whz": -2.1})], [True, False, False, True, False])


class Cases(Svc):
    def test_open(self):
        c = self.opened(whz="-3.24")
        row = self.conn.execute("SELECT patient_id, opened_on, category, care, recorded_by FROM wasting_cases WHERE id = ?", (c,)).fetchone()
        self.assertEqual(tuple(row), (2, iso(-14), "severe", "outpatient", self.user("asst")["id"]))
        self.assertEqual(self.conn.execute("SELECT seen_on, muac_mm, whz, oedema, weight_g, rutf_sachets FROM wasting_visits").fetchone()[:],
                         (iso(-14), 110, -3.2, "none", 8000, 14))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'wasting.open'").fetchone()[0], "severe")
        self.assertIn("already has a case", self.wrefused(WS.open_case, self.user("asst"), 2, 110, None, "none", 8000, "outpatient"))

    def test_open_rules(self):
        a = self.user("asst")
        for args, kw, words in (((a, 2, 130, None, "none", 8000, "outpatient"), {}, "do not show wasting"),
                                ((a, 2, 49, None, "none", 8000, "outpatient"), {}, "millimetres"), ((a, 2, 251, None, "none", 8000, "outpatient"), {}, "millimetres"),
                                ((a, 2, 110, "low", "none", 8000, "outpatient"), {}, "z-score"), ((a, 2, 110, "6.1", "none", 8000, "outpatient"), {}, "z-score"),
                                ((a, 2, 110, None, "big", 8000, "outpatient"), {}, "oedema"), ((a, 2, 110, None, "none", 999, "outpatient"), {}, "grams"),
                                ((a, 2, 110, None, "none", 40001, "outpatient"), {}, "grams"), ((a, 2, 110, None, "none", 8000, "outpatient", 401), {}, "sachets"),
                                ((a, 2, 110, None, "none", 8000, "home"), {}, "outpatient or inpatient"), ((a, 2, 110, None, "none", 8000, "outpatient", 0, iso(1)), {}, "future"),
                                ((a, 1, 110, None, "none", 8000, "outpatient"), {}, "6 to 59 months"), ((a, 3, 110, None, "none", 8000, "outpatient"), {}, "not found"),
                                ((self.user("desk"), 2, 110, None, "none", 8000, "outpatient"), {}, "clinical staff")):
            self.assertIn(words, self.wrefused(WS.open_case, *args, **kw), (args[2:], kw))
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-179),))        # under 6 months (180 days)
        self.conn.commit()
        self.assertIn("6 to 59 months", self.wrefused(WS.open_case, a, 2, 110, None, "none", 8000, "outpatient"))
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-180),))
        self.conn.commit()
        self.opened(on=0)

    def test_oldest_age(self):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-1799),))       # 1799 days: the last day of 59 months
        self.conn.commit()
        self.opened(on=0)
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-1800),))
        self.conn.commit()
        self.assertIn("6 to 59 months", self.wrefused(WS.open_case, self.user("asst"), 2, 110, None, "none", 8000, "outpatient"))


class Visits(Svc):
    def test_visits_and_recovery(self):
        c = self.opened(on=-28)
        a = self.user("asst")
        self.assertIn("Recovery needs", self.wrefused(WS.close, a, c, "recovered"))
        self.visit(c, 118, -21)
        self.visit(c, 126, -14)
        self.assertIn("Recovery needs", self.wrefused(WS.close, a, c, "recovered"))
        self.assertIn("already a visit", self.wrefused(WS.add_visit, a, c, 127, None, "none", 8300, 14, iso(-14)))
        self.assertIn("before the last", self.wrefused(WS.add_visit, a, c, 127, None, "none", 8300, 14, iso(-15)))
        self.assertIn("clinical staff", self.wrefused(WS.add_visit, self.user("desk"), c, 127, None, "none", 8300, 14, iso(-7)))
        v = self.visit(c, 127, -7, whz="-2.1")
        self.assertIn("Recovery needs", self.wrefused(WS.close, a, c, "recovered"))
        WS.strike_visit(self.conn, self.clinic, self.user(), v, "wrong_value", now=day())
        self.conn.commit()
        self.visit(c, 127, -7, whz="-1.5")
        r = WS.for_patient(self.conn, self.clinic, 2, now=day())["open"]
        self.assertEqual((r["ready"], r["rutf"], r["days_since"], [x["well"] for x in r["visits"]]), (True, 56, 7, [False, False, True, False, True]))
        self.assertIn("before its last visit", self.wrefused(WS.close, a, c, "recovered", iso(-8)))
        self.assertIn("outcome", self.wrefused(WS.close, a, c, "cured"))
        WS.close(self.conn, self.clinic, a, c, "recovered", iso(-7), now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT outcome, closed_on FROM wasting_cases").fetchone()[:], ("recovered", iso(-7)))
        self.assertIn("closed", self.wrefused(WS.add_visit, a, c, 130, None, "none", 8300))
        self.assertIn("closed", self.wrefused(WS.close, a, c, "died"))
        self.opened(on=0)                                                 # a new case after a closed one

    def test_oedema_blocks_recovery_and_other_outcomes(self):
        c = self.opened(muac=128, oedema="++", on=-14)
        self.visit(c, 130, -7, oedema="+")
        self.visit(c, 130, 0)
        self.assertIn("Recovery needs", self.wrefused(WS.close, self.user("asst"), c, "recovered"))
        WS.close(self.conn, self.clinic, self.user("asst"), c, "defaulted", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT category, outcome FROM wasting_cases").fetchone()[:], ("severe", "defaulted"))

    def test_strikes(self):
        c = self.opened()
        v = self.conn.execute("SELECT id FROM wasting_visits").fetchone()[0]
        self.assertIn("dentist or a manager", self.wrefused(WS.strike_visit, self.user("asst"), v, "duplicate"))
        self.assertIn("from the list", self.wrefused(WS.strike_visit, self.user(), v, "x"))
        self.assertIn("dentist or a manager", self.wrefused(WS.strike_case, self.user("asst"), c, "duplicate"))
        self.assertIn("from the list", self.wrefused(WS.strike_case, self.user(), c, "x"))
        WS.strike_visit(self.conn, self.clinic, self.user(), v, "duplicate", now=day())
        self.conn.commit()
        self.assertIn("not found", self.wrefused(WS.strike_visit, self.user(), v, "duplicate"))
        WS.strike_case(self.conn, self.clinic, self.user(), c, "wrong_person", now=day())
        self.conn.commit()
        self.assertIn("not found", self.wrefused(WS.strike_case, self.user(), c, "duplicate"))
        self.assertIn("not found", self.wrefused(WS.add_visit, self.user(), c, 110, None, "none", 8000))
        self.assertEqual(WS.for_patient(self.conn, self.clinic, 2, now=day())["open"], None)
        self.opened(on=0)


class Lists(Svc):
    def test_board_and_report(self):
        c = self.opened(on=-20)
        self.visit(c, 120, -10)
        b = WS.board(self.conn, self.clinic, now=day())
        self.assertEqual([(x["id"], x["name"], x["days_since"], x["ready"]) for x in b], [(c, "Kofi Young", 10, False)])
        self.assertEqual(WS.board(self.conn, self.other, now=day()), [])
        r = WS.report(self.conn, self.clinic, iso(-30), iso(0))
        self.assertEqual((r["opened"], r["categories"], r["care"], r["closed"], r["recovered_share"]),
                         (1, {"severe": 1, "moderate": 0}, {"outpatient": 1, "inpatient": 0}, 0, None))
        WS.close(self.conn, self.clinic, self.user(), c, "referred", now=day())
        self.conn.commit()
        c2 = self.opened(muac=120, on=0, care="inpatient")
        r = WS.report(self.conn, self.clinic, iso(-30), iso(0))
        self.assertEqual((r["opened"], r["categories"]["moderate"], r["care"]["inpatient"], r["closed"], r["outcomes"]["referred"], r["recovered_share"]),
                         (2, 1, 1, 1, 1, 0))
        self.assertEqual(WS.report(self.conn, self.clinic, iso(-30), iso(-21))["opened"], 0)
        self.assertEqual(WS.report(self.conn, self.clinic, iso(-20), iso(-20))["opened"], 1)
        for s_, e_, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(M.MaternityError) as cm:
                WS.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertTrue(c2)


class Database(Svc):
    def test_checks_privacy_merge(self):
        c = self.opened()
        for sql in ("UPDATE wasting_cases SET outcome = 'died'", "UPDATE wasting_cases SET category = 'mild'",
                    "UPDATE wasting_visits SET oedema = 'some'", "UPDATE wasting_visits SET muac_mm = 10",
                    "INSERT INTO wasting_cases(clinic_id, patient_id, opened_on, category, care, recorded_by) VALUES (1, 2, '2026-12-08', 'severe', 'outpatient', 1)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertIn("wasting_cases", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["wasting_visits"], ("case_id", "wasting_cases"))
        self.conn.execute("UPDATE patients SET dob = '2025-06-08' WHERE id = 1")
        self.conn.commit()
        WS.open_case(self.conn, self.clinic, self.user(), 1, 110, None, "none", 8000, "outpatient", now=day())
        self.conn.commit()
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("wasting case", str(cm.exception))
        self.conn.rollback()
        WS.close(self.conn, self.clinic, self.user(), c, "defaulted", now=day())
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()


class Pages(Svc):
    def test_pages(self):
        asst = self.login("asst")
        self.assertIn("/child-welfare/wasting/patient/2", self.page(asst, "/child-welfare/patient/2"))
        self.assertIn("/child-welfare/wasting", self.page(asst, "/child-welfare"))
        self.assertIn("Open the case", self.page(asst, "/child-welfare/wasting/patient/2"))
        bad = self.post(asst, "/child-welfare/wasting/patient/2", {"muac_mm": "130", "oedema": "none", "weight_g": "8000", "care": "outpatient", "seen_on": iso(0)},
                        follow_redirects=True)
        self.assertIn("do not show wasting", bad.get_data(as_text=True))
        self.post(asst, "/child-welfare/wasting/patient/2", {"muac_mm": "112", "whz": "", "oedema": "none", "weight_g": "8000", "care": "outpatient", "rutf": "14", "seen_on": iso(0)})
        c = self.conn.execute("SELECT id FROM wasting_cases").fetchone()[0]
        page = self.page(asst, "/child-welfare/wasting/patient/2")
        for word in ("Severe wasting or oedema", "Record the visit", "Close the case"):
            self.assertIn(word, page)
        self.post(asst, f"/child-welfare/wasting/case/{c}/visit", {"muac_mm": "126", "oedema": "none", "weight_g": "8100", "seen_on": iso(1)})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM wasting_visits").fetchone()[0], 2)
        self.assertIn("Kofi Young", self.page(asst, "/child-welfare/wasting"))
        v = self.conn.execute("SELECT id FROM wasting_visits ORDER BY id DESC").fetchone()[0]
        self.post(self.login("dent"), f"/child-welfare/wasting/visit/{v}/strike", {"reason": "duplicate"})
        self.post(asst, f"/child-welfare/wasting/case/{c}/close", {"outcome": "referred", "closed_on": iso(1)})
        self.assertEqual(self.conn.execute("SELECT outcome FROM wasting_cases").fetchone()[0], "referred")
        for url in ("/child-welfare/wasting/patient/3", "/child-welfare/wasting/case/9999/visit", "/child-welfare/wasting/case/9999/close",
                    "/child-welfare/wasting/case/9999/strike", "/child-welfare/wasting/visit/9999/strike"):
            self.assertEqual(self.post(asst, url, {"reason": "duplicate"}).status_code, 404, url)
        self.assertNotEqual(self.login("desk").get("/child-welfare/wasting").status_code, 200)


class Gaps(Svc):
    def test_front_desk_cannot_add_a_visit(self):
        c = self.opened()
        self.assertIn("clinical staff", self.wrefused(WS.add_visit, self.user("desk"), c, 120, None, "none", 8000, 0, iso(0)))
        self.assertIn("clinical staff", self.wrefused(WS.close, self.user("desk"), c, "referred", iso(0)))

    def test_board_order_and_closed_cases(self):
        c = self.opened(on=-20)
        self.conn.execute("UPDATE patients SET dob = '2025-06-08' WHERE id = 1")
        self.conn.commit()
        c1 = WS.open_case(self.conn, self.clinic, self.user("asst"), 1, 110, None, "none", 8000, "outpatient", 0, iso(-9), now=day())
        self.conn.commit()
        self.assertEqual([x["id"] for x in WS.board(self.conn, self.clinic, now=day())], [c, c1])
        WS.close(self.conn, self.clinic, self.user(), c1, "referred", now=day())
        self.conn.commit()
        self.assertEqual([x["id"] for x in WS.board(self.conn, self.clinic, now=day())], [c])

    def test_struck_cases_not_in_the_report(self):
        c = self.opened(on=-5)
        WS.strike_case(self.conn, self.clinic, self.user(), c, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(WS.report(self.conn, self.clinic, iso(-30), iso(0))["opened"], 0)
