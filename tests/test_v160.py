"""v0.160: HIV care and treatment register: one case going on per person; the start of ART is due until recorded; viral loads due at 6 and 12
months after the start and every 12 months after; over 1,000 copies a millilitre, counselling is due and a repeat after 3 months; two high
results at least three months apart with counselling between are treatment failure (WHO/HIV/2017.22). Board, report, privacy, merge, pages.
All data here is made up."""
from datetime import timedelta

from tests.test_v159 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import hiv as H, merge, privacy


class Svc(Base):
    def case(self, pid=1, diag=-400, art=-380, regimen="TLD"):
        c = H.open_case(self.conn, self.clinic, self.user("asst"), pid, iso(diag), None if art is None else iso(art), regimen, now=day())
        self.conn.commit()
        return c

    def vl(self, c, copies, on):
        v = H.add_viral_load(self.conn, self.clinic, self.user("asst"), c, copies, iso(on), now=day())
        self.conn.commit()
        return v

    def eac(self, c, on, note=""):
        s = H.add_counselling(self.conn, self.clinic, self.user("asst"), c, iso(on), note, now=day())
        self.conn.commit()
        return s

    def show(self, pid=1, now=None):
        return H.for_patient(self.conn, self.clinic, pid, now=now or day())["open"]

    def hrefused(self, fn, *a, **kw):
        tabs = ("hiv_cases", "hiv_viral_loads", "hiv_counselling")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(H.HivError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Schedule(Svc):
    def test_start_art_is_due(self):
        c = self.case(art=None, regimen="")
        self.assertEqual((self.show()["due"], self.show()["next_vl"]), (["start_art"], None))
        H.start_art(self.conn, self.clinic, self.user("asst"), c, iso(-10), "TLD", now=day())
        self.conn.commit()
        s = self.show()
        self.assertEqual((s["art_started_on"], s["regimen"], s["due"], s["next_vl"].isoformat()), (iso(-10), "TLD", [], iso(172)))

    def test_routine_schedule(self):
        c = self.case(art=-181)
        self.assertEqual(self.show()["due"], [])
        self.assertEqual(self.show()["next_vl"].isoformat(), iso(1))
        c2 = self.case(pid=2, art=-182, diag=-200)
        self.assertEqual(self.show(2)["due"], ["viral_load"])
        self.vl(c2, 40, -1)                                          # the 6-month test
        self.assertEqual((self.show(2)["due"], self.show(2)["next_vl"].isoformat()), ([], iso(-182 + 365)))
        self.vl(c, 0, -2)
        self.vl(c, 0, -1)
        self.assertEqual(self.show()["next_vl"].isoformat(), iso(364))  # two tests: then a year after the last

    def test_late_first_test_counts_as_the_year_test(self):
        c = self.case(art=-380)
        self.vl(c, 0, -60)                                           # 320 days after the start: within 60 days of the 12-month mark
        self.assertEqual(self.show()["next_vl"].isoformat(), iso(305))
        c2 = self.case(pid=2, art=-380, diag=-390)
        self.vl(c2, 0, -76)                                          # 304 days after the start: still the 6-month test, done late
        self.assertEqual(self.show(2)["next_vl"].isoformat(), iso(-380 + 365))
        self.assertEqual(self.show(2)["due"], ["viral_load"])

    def test_high_viral_load_and_failure(self):
        c = self.case(art=-400)
        self.vl(c, 1000, -300)
        self.assertEqual(self.show()["due"], ["viral_load"])          # 1,000 is suppressed; a year after it is due
        self.vl(c, 1001, -100)
        s = self.show()
        self.assertEqual((s["due"], s["next_vl"].isoformat(), s["overdue"]), (["counselling", "repeat_vl"], iso(-9), False))
        self.assertEqual(self.show(now=day() - timedelta(days=12))["due"], ["counselling"])
        self.eac(c, -95)
        self.assertEqual(self.show()["due"], ["repeat_vl"])
        self.vl(c, 5000, -15)                                         # 85 days later: too soon to call it failure
        self.assertEqual(self.show()["due"], ["counselling"])
        H.strike_viral_load(self.conn, self.clinic, self.user("dent"), self.conn.execute("SELECT id FROM hiv_viral_loads ORDER BY id DESC").fetchone()[0], "wrong_value", now=day())
        self.conn.commit()
        self.vl(c, 5000, -5)                                          # 95 days later, counselling between: failure
        self.assertEqual(self.show()["due"], ["review_switch", "counselling"])
        self.eac(c, 0)
        self.assertEqual(self.show()["due"], ["review_switch"])
        self.vl(c, 0, 0)
        self.assertEqual(self.show()["due"], [])

    def test_failure_needs_counselling_between(self):
        c = self.case(art=-400)
        self.vl(c, 2000, -200)
        self.eac(c, -201)
        self.vl(c, 3000, -50)
        self.assertNotIn("review_switch", self.show()["due"])
        c2 = self.case(pid=2, art=-400, diag=-410)
        self.vl(c2, 2000, -200)
        self.eac(c2, -200)
        self.vl(c2, 3000, -110)
        self.assertIn("review_switch", self.show(2)["due"])

    def test_overdue_repeat(self):
        c = self.case(art=-400)
        self.vl(c, 5000, -182)
        self.assertFalse(self.show()["overdue"])
        c2 = self.case(pid=2, art=-400, diag=-410)
        self.vl(c2, 5000, -183)
        self.assertTrue(self.show(2)["overdue"])
        self.assertEqual(H.suppressed(1000), True)
        self.assertEqual(H.suppressed(1001), False)

    def test_closed_cases_owe_nothing(self):
        c = self.case(art=None)
        H.close(self.conn, self.clinic, self.user("asst"), c, "transferred_out", iso(0), now=day())
        self.conn.commit()
        h = H.for_patient(self.conn, self.clinic, 1, now=day())
        self.assertEqual((h["open"], h["cases"][0]["due"]), (None, []))


class Checks(Svc):
    def test_open_checks(self):
        asst = self.user("asst")
        self.assertIn("clinical staff", self.hrefused(H.open_case, self.user("desk"), 1, iso(0)))
        for args, words in (((9999, iso(0)), "not found"), ((3, iso(0)), "not found"), ((1, "x"), "2026-12-31"), ((1, iso(1)), "future"),
                            ((1, iso(-50 * 366 - 1)), "too long ago"), ((1, iso(-5), iso(-6)), "before the diagnosis"),
                            ((1, iso(-5), iso(1)), "future"), ((1, iso(-5), None, "x" * 61), "60 characters")):
            self.assertIn(words, self.hrefused(H.open_case, asst, *args))
        c = self.case(regimen="  TLD  ")
        self.assertEqual(self.conn.execute("SELECT regimen FROM hiv_cases").fetchone()[0], "TLD")
        self.assertIn("already on the register", self.hrefused(H.open_case, asst, 1, iso(0)))
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 2")
        self.assertIn("anonymised", self.hrefused(H.open_case, asst, 2, iso(0)))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'hiv.open'").fetchone()[0], "")
        self.assertTrue(c)

    def test_art_and_regimen_checks(self):
        asst = self.user("asst")
        c = self.case(art=None, regimen="")
        self.assertIn("clinical staff", self.hrefused(H.start_art, self.user("desk"), c, iso(0)))
        self.assertIn("before the diagnosis", self.hrefused(H.start_art, asst, c, iso(-401)))
        self.assertIn("not found", self.hrefused(H.start_art, asst, 9999, iso(0)))
        self.assertIn("start of ART first", self.hrefused(H.set_regimen, asst, c, "TLD"))
        self.assertIn("start of ART first", self.hrefused(H.add_viral_load, asst, c, 10, iso(0)))
        H.start_art(self.conn, self.clinic, asst, c, None, "", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT art_started_on FROM hiv_cases").fetchone()[0], iso(0))
        self.assertIn("already started", self.hrefused(H.start_art, asst, c, iso(0)))
        self.assertIn("Give the regimen", self.hrefused(H.set_regimen, asst, c, "  "))
        self.assertIn("60 characters", self.hrefused(H.set_regimen, asst, c, "x" * 61))
        self.assertIn("clinical staff", self.hrefused(H.set_regimen, self.user("desk"), c, "TLD"))
        H.set_regimen(self.conn, self.clinic, asst, c, "TLD", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT regimen FROM hiv_cases").fetchone()[0], "TLD")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action IN ('hiv.art_start', 'hiv.regimen') AND detail = ''").fetchone()[0], 2)

    def test_viral_load_and_counselling_checks(self):
        asst = self.user("asst")
        c = self.case(art=-100)
        self.assertIn("clinical staff", self.hrefused(H.add_viral_load, self.user("desk"), c, 10, iso(0)))
        for args, words in (((c, -1, iso(0)), "whole number"), ((c, 10_000_001, iso(0)), "whole number"), ((c, "10", iso(0)), "whole number"),
                            ((c, 10, iso(-101)), "before the start of ART"), ((c, 10, iso(1)), "future"), ((9999, 10, iso(0)), "not found")):
            self.assertIn(words, self.hrefused(H.add_viral_load, asst, *args))
        self.vl(c, 0, 0)
        self.vl(c, 10_000_000, -100)
        self.assertIn("already a viral load", self.hrefused(H.add_viral_load, asst, c, 10, iso(0)))
        self.assertIn("clinical staff", self.hrefused(H.add_counselling, self.user("desk"), c, iso(0)))
        self.assertIn("300 characters", self.hrefused(H.add_counselling, asst, c, iso(0), "x" * 301))
        self.assertIn("future", self.hrefused(H.add_counselling, asst, c, iso(1)))
        self.eac(c, 0, "  Spoke about doses  ")
        self.assertEqual(self.conn.execute("SELECT note FROM hiv_counselling").fetchone()[0], "Spoke about doses")
        self.assertIn("already a counselling", self.hrefused(H.add_counselling, asst, c, iso(0)))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action IN ('hiv.viral_load', 'hiv.counselling') AND detail = ''").fetchone()[0], 3)

    def test_close_and_strike(self):
        asst, dent = self.user("asst"), self.user("dent")
        c = self.case()
        v = self.vl(c, 50, -10)
        s = self.eac(c, -5)
        self.assertIn("clinical staff", self.hrefused(H.close, self.user("desk"), c, "died", iso(0)))
        self.assertIn("from the list", self.hrefused(H.close, asst, c, "cured", iso(0)))
        self.assertIn("before the diagnosis", self.hrefused(H.close, asst, c, "died", iso(-401)))
        for fn, rid in ((H.strike_viral_load, v), (H.strike_counselling, s)):
            self.assertIn("dentist or a manager", self.hrefused(fn, asst, rid, "duplicate"))
            self.assertIn("not found", self.hrefused(fn, dent, 9999, "duplicate"))
            self.assertIn("from the list", self.hrefused(fn, dent, rid, "oops"))
            fn(self.conn, self.clinic, dent, rid, "duplicate", now=day())
            self.conn.commit()
            self.assertIn("not found", self.hrefused(fn, dent, rid, "duplicate"))
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_at FROM hiv_viral_loads").fetchone()[:], ("duplicate", iso(0)))
        H.close(self.conn, self.clinic, asst, c, "lost", None, now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT outcome, closed_on FROM hiv_cases").fetchone()[:], ("lost", iso(0)))
        for fn, a in ((H.close, ("died", iso(0))), (H.add_viral_load, (10, iso(0))), (H.add_counselling, (iso(0),)), (H.start_art, (iso(0),))):
            self.assertIn("closed", self.hrefused(fn, asst, c, *a))
        self.assertIn("dentist or a manager", self.hrefused(H.strike_case, asst, c, "duplicate"))
        H.strike_case(self.conn, self.clinic, dent, c, "wrong_person", now=day())
        self.conn.commit()
        self.assertIn("not found", self.hrefused(H.strike_case, dent, c, "duplicate"))
        self.assertIn("not found", self.hrefused(H.add_counselling, asst, c, iso(0)))
        self.case()                                                   # a struck case leaves room for a new one
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'hiv.close'").fetchone()[0], "lost")


class Register(Svc):
    def test_board_and_report(self):
        c1 = self.case(pid=1, art=-400)
        self.vl(c1, 20, -30)
        c2 = self.case(pid=2, art=None, diag=-10)
        b = H.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["id"], r["name"], r["due"]) for r in b["rows"]], [(c2, "Kofi Young", ["start_art"]), (c1, "Ama Mensah", [])])
        self.assertEqual(b["measures"], {"open": 2, "on_art": 1, "tested": 1, "suppressed": 1})
        self.vl(c1, 4000, 0)
        b = H.board(self.conn, self.clinic, now=day())
        self.assertEqual([r["id"] for r in b["rows"]], [c1, c2])
        self.assertEqual(b["measures"]["suppressed"], 0)
        self.conn.execute("UPDATE hiv_viral_loads SET sampled_on = ? WHERE copies = 4000", (iso(-366),))
        self.conn.execute("UPDATE hiv_viral_loads SET sampled_on = ? WHERE copies = 20", (iso(-367),))
        self.conn.commit()
        self.assertEqual(H.board(self.conn, self.clinic, now=day())["measures"]["tested"], 0)
        H.close(self.conn, self.clinic, self.user("asst"), c2, "died", iso(0), now=day())
        self.conn.commit()
        self.assertEqual([r["id"] for r in H.board(self.conn, self.clinic, now=day())["rows"]], [c1])
        self.assertEqual(H.board(self.conn, self.other, now=day()), {"rows": [], "measures": {"open": 0, "on_art": 0, "tested": 0, "suppressed": 0}})
        r = H.report(self.conn, self.clinic, iso(-400), iso(0))
        self.assertEqual((r["diagnosed"], r["started"], r["loads"], r["suppressed"], r["closed"], r["outcomes"]["died"]), (2, 1, 2, 1, 1, 1))
        self.assertEqual(H.report(self.conn, self.clinic, iso(-9), iso(0))["diagnosed"], 0)
        self.assertEqual(H.report(self.conn, self.clinic, iso(-10), iso(-10))["diagnosed"], 1)
        H.strike_case(self.conn, self.clinic, self.user("dent"), c1, "duplicate", now=day())
        self.conn.commit()
        r = H.report(self.conn, self.clinic, iso(-400), iso(0))
        self.assertEqual((r["diagnosed"], r["started"], r["loads"]), (1, 0, 0))
        for s_, e_, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(H.HivError) as cm:
                H.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))


class Database(Svc):
    def test_checks_privacy_merge(self):
        c = self.case(regimen="TLD")
        self.vl(c, 10, -5)
        self.eac(c, -5, "Private words")
        for sql in ("UPDATE hiv_cases SET outcome = 'cured'", "UPDATE hiv_cases SET outcome = 'died'", "UPDATE hiv_cases SET art_started_on = '2020-01-01'",
                    "UPDATE hiv_viral_loads SET copies = -1", "UPDATE hiv_counselling SET void_reason = 'duplicate'",
                    "INSERT INTO hiv_cases(clinic_id, patient_id, diagnosed_on, recorded_by) VALUES (1, 1, '2026-12-08', 1)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertIn("hiv_cases", privacy.DIRECT)
        self.assertEqual((privacy.CHILD["hiv_viral_loads"], privacy.CHILD["hiv_counselling"]), (("case_id", "hiv_cases"), ("case_id", "hiv_cases")))
        c2 = self.case(pid=2)
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("HIV case", str(cm.exception))
        self.conn.rollback()
        H.close(self.conn, self.clinic, self.user("asst"), c2, "transferred_out", iso(0), now=day())
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()

    def test_anonymise_clears(self):
        c = self.case(regimen="TLD")
        self.eac(c, -5, "Private words")
        c2 = self.case(pid=2, regimen="Kept")
        self.eac(c2, -5, "Kept too")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT patient_id, regimen FROM hiv_cases ORDER BY patient_id")], [(1, ""), (2, "Kept")])
        self.assertEqual([r[0] for r in self.conn.execute("SELECT note FROM hiv_counselling ORDER BY id")], ["", "Kept too"])


class Pages(Svc):
    def test_pages(self):
        asst = self.login("asst")
        self.assertIn("/hiv/patient/2", self.page(asst, "/patients/2"))
        self.assertIn("/hiv", self.page(asst, "/registers"))
        self.assertIn("Add to the register", self.page(asst, "/hiv/patient/2"))
        bad = self.post(asst, "/hiv/patient/2", {"diagnosed_on": "2099-01-01"}, follow_redirects=True)
        self.assertIn("future", bad.get_data(as_text=True))
        self.post(asst, "/hiv/patient/2", {"diagnosed_on": iso(0), "art_started_on": "", "regimen": ""})
        c = self.conn.execute("SELECT id FROM hiv_cases").fetchone()[0]
        page = self.page(asst, "/hiv/patient/2")
        for word in ("Record the start of ART", "Start ART"):
            self.assertIn(word, page)
        self.post(asst, f"/hiv/case/{c}/art", {"started_on": iso(0), "regimen": "<b>TLD</b>"})
        self.assertIn("&lt;b&gt;TLD&lt;/b&gt;", self.page(asst, "/hiv/patient/2"))
        bad = self.post(asst, f"/hiv/case/{c}/viral-load", {"sampled_on": iso(0), "copies": ""}, follow_redirects=True)
        self.assertIn("whole number", bad.get_data(as_text=True))
        self.post(asst, f"/hiv/case/{c}/viral-load", {"sampled_on": iso(0), "copies": "12,000"})
        self.assertEqual(self.conn.execute("SELECT copies FROM hiv_viral_loads").fetchone()[0], 12000)
        self.post(asst, f"/hiv/case/{c}/counselling", {"held_on": iso(0), "note": "<i>x</i>"})
        self.post(asst, f"/hiv/case/{c}/regimen", {"regimen": "TLD"})
        page = self.page(asst, "/hiv/patient/2")
        for word in ("Not suppressed (over 1,000 copies/ml)", "&lt;i&gt;x&lt;/i&gt;", "Next viral load from"):
            self.assertIn(word, page)
        board = self.page(asst, "/hiv")
        for word in ("Kofi Young", "Over a period", "On ART"):
            self.assertIn(word, board)
        self.assertIn("Pick at most two years", self.page(asst, f"/hiv?start={iso(-800)}&end={iso(0)}"))
        dent = self.login("dent")
        v = self.conn.execute("SELECT id FROM hiv_viral_loads").fetchone()[0]
        s = self.conn.execute("SELECT id FROM hiv_counselling").fetchone()[0]
        self.post(dent, f"/hiv/viral-load/{v}/strike", {"reason": "duplicate"})
        self.post(dent, f"/hiv/counselling/{s}/strike", {"reason": "duplicate"})
        self.post(asst, f"/hiv/case/{c}/close", {"outcome": "transferred_out", "closed_on": iso(0)})
        self.assertEqual(self.conn.execute("SELECT outcome FROM hiv_cases").fetchone()[0], "transferred_out")
        self.post(dent, f"/hiv/case/{c}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM hiv_cases").fetchone()[0], "duplicate")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM hiv_viral_loads WHERE void_reason = ''").fetchone()[0], 0)
        for url in ("/hiv/patient/3", "/hiv/case/9999/art", "/hiv/case/9999/regimen", "/hiv/case/9999/viral-load", "/hiv/case/9999/counselling",
                    "/hiv/case/9999/close", "/hiv/case/9999/strike", "/hiv/viral-load/9999/strike", "/hiv/counselling/9999/strike"):
            self.assertEqual(self.post(asst, url, {"reason": "duplicate"}).status_code, 404, url)
        self.assertEqual(asst.get("/hiv/patient/3").status_code, 404)
        self.assertNotEqual(self.login("desk").get("/hiv").status_code, 200)
        self.assertNotEqual(self.login("desk").get("/hiv/patient/2").status_code, 200)


class Gaps(Svc):
    def test_struck_counselling_does_not_count(self):
        c = self.case(art=-400)
        self.vl(c, 5000, -10)
        s = self.eac(c, -5)
        self.assertEqual(self.show()["due"], [])
        H.strike_counselling(self.conn, self.clinic, self.user("dent"), s, "wrong_value", now=day())
        self.conn.commit()
        self.assertEqual(self.show()["due"], ["counselling"])

    def test_same_day_counselling_counts(self):
        c = self.case(art=-400)
        self.vl(c, 5000, -10)
        self.eac(c, -10)
        self.assertEqual(self.show()["due"], [])

    def test_suppressed_before_is_no_failure(self):
        c = self.case(art=-400)
        self.vl(c, 500, -200)
        self.eac(c, -150)
        self.vl(c, 5000, -50)
        self.assertEqual(self.show()["due"], ["counselling"])

    def test_repeat_due_on_the_day(self):
        c = self.case(art=-400)
        self.vl(c, 5000, -91)
        self.eac(c, -90)
        self.assertEqual(self.show()["due"], ["repeat_vl"])
        c2 = self.case(pid=2, art=-400, diag=-410)
        self.vl(c2, 5000, -90)
        self.eac(c2, -90)
        self.assertEqual(self.show(2)["due"], [])

    def test_first_test_on_the_early_line(self):
        c = self.case(art=-400)
        self.vl(c, 0, -400 + 305)                                     # exactly 60 days before the 12-month mark: counts as the year test
        self.assertEqual(self.show()["next_vl"].isoformat(), iso(-400 + 305 + 365))
