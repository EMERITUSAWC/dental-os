"""v0.175: ward safety board: one row per person in a bed with NEWS2, sepsis, VTE, pressure ulcers, falls, nutrition and delirium, missing checks
marked only where due for the person's age, counts of missing checks per ward. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import (delirium as DE, falls as FA, nursing as N, nutrition as NU, pressure as PR, safetyboard as SB, sepsis as SE,
                                visits as V, vte as VT, wards as W)


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.ward = W.add_ward(self.conn, self.clinic, 1, "Ward A", "general")
        self.beds = [W.add_bed(self.conn, self.clinic, 1, self.ward, label) for label in ("A1", "A2", "A3")]
        self.other_ward = W.add_ward(self.conn, self.clinic, 1, "Ward B", "general")
        self.b4 = W.add_bed(self.conn, self.clinic, 1, self.other_ward, "B1")
        self.conn.commit()

    def person(self, dob):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Esi', 'Test', ?, '0200000000')",
                                (dob,)).lastrowid
        self.conn.commit()
        return pid

    def admit(self, pid, bed, at=0):
        vid = V.arrive(self.conn, self.clinic, 1, pid, "inpatient", now=mins(at))
        W.assign(self.conn, self.clinic, 1, vid, bed, now=mins(at))
        self.conn.commit()
        return vid


class Board(Svc):
    def test_missing_by_age(self):
        old = self.admit(self.person("1940-01-01"), self.beds[0])
        mid = self.admit(self.person("1980-01-01"), self.beds[1])
        teen = self.admit(self.person("2009-06-01"), self.beds[2])
        b = SB.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual([w["ward"]["name"] for w in b], ["Ward A", "Ward B"])
        a = b[0]
        self.assertEqual([r["visit_id"] for r in a["rows"]], [old, mid, teen])
        self.assertEqual([r["age"] for r in a["rows"]], [86, 46, 17])
        self.assertEqual(a["missing"], {"news": 3, "sepsis": 0, "vte": 3, "pressure": 2, "falls": 1, "nutrition": 2, "delirium": 1})
        cells = {r["visit_id"]: r["cells"] for r in a["rows"]}
        self.assertEqual((cells[old]["falls"]["word"], cells[old]["falls"]["tone"], cells[old]["falls"]["missing"]), ("Not assessed", "bad", True))
        self.assertEqual((cells[mid]["falls"]["tone"], cells[mid]["falls"]["missing"]), ("none", False))
        self.assertEqual((cells[teen]["pressure"]["missing"], cells[teen]["vte"]["missing"]), (False, True))
        self.assertEqual((cells[old]["sepsis"]["word"], cells[old]["sepsis"]["tone"]), ("No open screen", "none"))
        self.assertEqual(b[1]["rows"], [])
        self.assertEqual([w["ward"]["id"] for w in SB.board(self.conn, self.clinic, self.other_ward, now=mins(60))], [self.other_ward])
        self.assertEqual(SB.board(self.conn, self.other, now=mins(60)), [])

    def test_cells(self):
        pid = self.person("1940-01-01")
        vid = self.admit(pid, self.beds[0])
        a, d = self.user("asst"), self.user("dent")
        N.record_observation(self.conn, self.clinic, a, pid, 22, 95, 105, 95, "alert", "37.0", at=stamp(mins(10)), now=mins(10))
        SE.screen(self.conn, self.clinic, d, vid, 6, at=stamp(mins(11)), now=mins(11))
        VT.assess(self.conn, self.clinic, d, vid, "increased", "not_increased", "drug", True, at=stamp(mins(12)), now=mins(12))
        PR.assess(self.conn, self.clinic, d, vid, "high", "braden", 10, True, at=stamp(mins(13)), now=mins(13))
        FA.assess(self.conn, self.clinic, a, vid, list(FA.PARTS), at=stamp(mins(14)), now=mins(14))
        FA.record_fall(self.conn, self.clinic, a, vid, True, False, None, False, at=stamp(mins(15)), now=mins(15))
        NU.screen(self.conn, self.clinic, a, vid, "55", 170, at=stamp(mins(16)), now=mins(16))
        DE.screen(self.conn, self.clinic, a, vid, "abnormal", "none", "seven_plus", "no", at=stamp(mins(17)), now=mins(17))
        self.conn.commit()
        c = SB.board(self.conn, self.clinic, now=mins(60))[0]
        self.assertEqual(c["missing"], {k: 0 for k in SB.CHECKS})
        cells = c["rows"][0]["cells"]
        score = N.news2(22, 95, False, 105, 95, "alert", 370)
        got = {k: (v["text"], v["word"], v["tone"]) for k, v in cells.items()}
        self.assertEqual(got, {"news": (str(score[0]), SB.NEWS_WORDS[score[1]], "warn"), "sepsis": ("", "Screen open", "bad"), "vte": ("", "Risk increased", "warn"),
                               "pressure": ("", "High risk", "bad"), "falls": ("1", "Assessed", "warn"), "nutrition": ("", "Medium risk", "warn"),
                               "delirium": ("", "4AT 4 or more", "bad")})
        self.assertEqual(cells["delirium"]["at"], stamp(mins(17)))
        sid = self.conn.execute("SELECT id FROM delirium_screens").fetchone()[0]
        DE.assess(self.conn, self.clinic, d, sid, "no_delirium", now=mins(20))
        DE.screen(self.conn, self.clinic, a, vid, "normal", "one", "seven_plus", "no", at=stamp(mins(21)), now=mins(21))
        VT.assess(self.conn, self.clinic, d, vid, "not_increased", "not_increased", "none", at=stamp(mins(22)), now=mins(22))
        PR.assess(self.conn, self.clinic, d, vid, "none", "judgement", None, False, at=stamp(mins(23)), now=mins(23))
        NU.screen(self.conn, self.clinic, a, vid, "70", 170, at=stamp(mins(24)), now=mins(24))
        N.record_observation(self.conn, self.clinic, a, pid, 16, 97, 120, 70, "alert", "37.0", at=stamp(mins(25)), now=mins(25))
        self.conn.commit()
        cells = SB.board(self.conn, self.clinic, now=mins(60))[0]["rows"][0]["cells"]
        got = {k: (v["word"], v["tone"]) for k, v in cells.items() if k != "sepsis"}
        self.assertEqual(got, {"news": ("Low", "ok"), "vte": ("Risk not increased", "ok"), "pressure": ("Not at risk", "ok"), "falls": ("Assessed", "warn"),
                               "nutrition": ("Low risk", "ok"), "delirium": ("4AT 1 to 3", "warn")})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM delirium_screens").fetchone()[0], 2)

    def test_left_out(self):
        gone = self.admit(self.person("1940-01-01"), self.beds[0])
        W.release(self.conn, self.clinic, 1, gone, now=mins(5))
        self.conn.commit()
        self.assertEqual(SB.board(self.conn, self.clinic, now=mins(10))[0]["rows"], [])
        nodob = self.admit(self.person(None), self.beds[1])
        row = SB.board(self.conn, self.clinic, now=mins(10))[0]["rows"][0]
        self.assertEqual((row["visit_id"], row["age"], row["cells"]["news"]["missing"]), (nodob, None, False))
        self.conn.execute("UPDATE wards SET active = 0 WHERE id = ?", (self.other_ward,))
        self.assertEqual([w["ward"]["name"] for w in SB.board(self.conn, self.clinic, now=mins(10))], ["Ward A"])


class Pages(Svc):
    def test_page(self):
        self.admit(self.person("1940-01-01"), self.beds[0])
        asst = self.login("asst")
        self.assertIn("/safety", self.page(asst, "/wards"))
        page = self.page(asst, "/safety")
        for word in ("Ward safety board", "Ward A", "Ward B", "Falls missing: 1", "Nobody is in a bed on this ward.", "Not assessed", "/falls"):
            self.assertIn(word, page)
        one = self.page(asst, f"/safety?ward={self.ward}")
        self.assertIn("Ward A", one)
        self.assertNotIn("Nobody is in a bed on this ward.", one)
        self.assertEqual(asst.get("/safety?ward=9999").status_code, 404)
        self.assertIn("Ward B", self.page(asst, "/safety?ward=abc"))
        self.assertNotEqual(self.login("desk").get("/safety").status_code, 200)


class Gaps(Svc):
    def test_ages_and_tones(self):
        a, d = self.user("asst"), self.user("dent")
        turns = self.admit(self.person("1961-12-08"), self.beds[0])
        not_yet = self.admit(self.person("1961-12-09"), self.beds[1])
        fifty = self.admit(self.person("1971-01-01"), self.beds[2])
        FA.record_fall(self.conn, self.clinic, a, fifty, True, False, None, False, now=mins(10))
        self.conn.commit()
        cells = {r["visit_id"]: r["cells"] for r in SB.board(self.conn, self.clinic, now=mins(60))[0]["rows"]}
        self.assertEqual((cells[turns]["falls"]["missing"], cells[not_yet]["falls"]["missing"], cells[fifty]["falls"]["missing"]), (True, False, False))
        self.assertEqual((cells[fifty]["falls"]["tone"], cells[fifty]["falls"]["text"]), ("bad", "1"))
        pid = self.conn.execute("SELECT patient_id FROM visits WHERE id = ?", (turns,)).fetchone()[0]
        N.record_observation(self.conn, self.clinic, a, pid, 8, 97, 120, 70, "alert", "37.0", at=stamp(mins(10)), now=mins(10))
        wrong = N.record_observation(self.conn, self.clinic, a, pid, 30, 85, 80, 140, "pain", "40.0", at=stamp(mins(20)), now=mins(20))
        N.strike_observation(self.conn, self.clinic, self.user("mgr"), wrong, "wrong_value", now=mins(25))
        sid = SE.screen(self.conn, self.clinic, d, turns, 3, at=stamp(mins(11)), now=mins(11))
        SE.step(self.conn, self.clinic, d, sid, "review", now=mins(29))
        SE.close(self.conn, self.clinic, d, sid, "not_sepsis", now=mins(30))
        DE.screen(self.conn, self.clinic, a, turns, "abnormal", "none", "seven_plus", "no", at=stamp(mins(12)), now=mins(12))
        DE.assess(self.conn, self.clinic, d, self.conn.execute("SELECT MAX(id) FROM delirium_screens").fetchone()[0], "delirium", now=mins(13))
        DE.screen(self.conn, self.clinic, a, not_yet, "abnormal", "none", "seven_plus", "no", at=stamp(mins(12)), now=mins(12))
        DE.assess(self.conn, self.clinic, d, self.conn.execute("SELECT MAX(id) FROM delirium_screens").fetchone()[0], "no_delirium", now=mins(13))
        self.conn.commit()
        cells = {r["visit_id"]: r["cells"] for r in SB.board(self.conn, self.clinic, now=mins(60))[0]["rows"]}
        self.assertEqual((cells[turns]["news"]["word"], cells[turns]["news"]["tone"]), ("Low to medium", "warn"))
        self.assertEqual(cells[turns]["sepsis"]["word"], "No open screen")
        self.assertEqual((cells[turns]["delirium"]["word"], cells[turns]["delirium"]["tone"]), ("Delirium", "bad"))
        self.assertEqual((cells[not_yet]["delirium"]["word"], cells[not_yet]["delirium"]["tone"]), ("Not delirium", "ok"))
