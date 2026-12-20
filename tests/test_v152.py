"""v0.152: kangaroo mother care for babies born before 37 weeks or under 2.5 kg (WHO, 2022): spells of skin-to-skin care with the carer, one open
at a time; the minutes from birth to the first spell and the hours in the last 24 hours; a board and a report. All data here is made up."""
import datetime

from tests.test_v150 import Svc as Base, at, hm
from tests.test_v116 import baby
from tests.test_v115 import day, iso
from dental_os.services import kmc as KMC, maternity as M, privacy


class Svc(Base):
    def small(self, weight=1900, weeks=38):
        self.book(weeks=weeks, at=-1)
        self.deliver(babies=[baby(weight_g=weight), baby(weight_g=3300)], at=iso(0) + " 06:00")
        rows = self.conn.execute("SELECT id FROM births ORDER BY baby_order").fetchall()
        return rows[0][0], rows[1][0]

    def spell(self, b, start, end=None, carer="mother"):
        s = KMC.start(self.conn, self.clinic, self.user("asst"), b, carer, hm(start), now=at(start + 1))
        if end is not None:
            KMC.end(self.conn, self.clinic, self.user("asst"), s, hm(end), now=at(end + 1))
        self.conn.commit()
        return s

    def krefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM kmc_sessions ORDER BY id")]
        kw.setdefault("now", at(600))
        with self.assertRaises(M.MaternityError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM kmc_sessions ORDER BY id")], snap)
        return str(cm.exception)


class Who(Svc):
    def test_qualifies(self):
        self.assertEqual([KMC.qualifies(w, g) for w, g in ((2499, 280), (2500, 280), (2500, 258), (2500, 259))], [True, False, True, False])

    def test_only_babies_born_early_or_small(self):
        small, big = self.small()
        a = self.user("asst")
        self.assertIn("born early or small", self.krefused(KMC.start, a, big, "mother", hm(10)))
        self.assertIn("born early or small", self.krefused(KMC.start, a, 9999, "mother", hm(10)))
        self.conn.execute("UPDATE births SET outcome = 'stillbirth', apgar1 = NULL, apgar5 = NULL WHERE id = ?", (small,))
        self.conn.commit()
        self.assertIn("born early or small", self.krefused(KMC.start, a, small, "mother", hm(10)))

    def test_preterm_of_normal_weight(self):
        self.book(weeks=34, at=-1)
        self.deliver(babies=[baby(weight_g=2600)], at=iso(0) + " 06:00")
        b = self.conn.execute("SELECT id FROM births").fetchone()[0]
        self.spell(b, 5)
        self.assertEqual(KMC.for_baby(self.conn, self.clinic, b, now=at(10))["first_minutes"], 5)


class Spells(Svc):
    def test_start_and_end(self):
        b, _ = self.small()
        a = self.user("asst")
        for args, kw, words in (((a, b, "aunt", hm(5)), {}, "who is giving"), ((a, b, "mother", hm(-1)), {}, "before the birth"),
                                ((a, b, "mother", hm(601)), {}, "future"), ((a, b, "mother", "now"), {}, "2026-12-31"),
                                ((self.user("desk"), b, "mother", hm(5)), {}, "clinical staff")):
            self.assertIn(words, self.krefused(KMC.start, *args, **kw), (args[2:], kw))
        s = self.spell(b, 0)
        self.assertEqual(self.conn.execute("SELECT started_at, ended_at, carer, recorded_by FROM kmc_sessions WHERE id = ?", (s,)).fetchone()[:],
                         (hm(0), None, "mother", a["id"]))
        self.assertIn("already going on", self.krefused(KMC.start, a, b, "father", hm(30)))
        for args, words in (((a, s, hm(0)), "after the start"), ((a, 9999, hm(60)), "not found"), ((self.user("desk"), s, hm(60)), "clinical staff"),
                            ((a, s, hm(601)), "future")):
            self.assertIn(words, self.krefused(KMC.end, *args), args[2:])
        KMC.end(self.conn, self.clinic, a, s, hm(120), now=at(130))
        self.conn.commit()
        self.assertIn("already ended", self.krefused(KMC.end, a, s, hm(140)))
        self.assertIn("overlap", self.krefused(KMC.start, a, b, "father", hm(119)))
        self.spell(b, 120, 180, carer="father")
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'kmc.start' ORDER BY id DESC").fetchone()[0], "father")
        self.assertEqual(self.conn.execute("SELECT carer FROM kmc_sessions ORDER BY id DESC").fetchone()[0], "father")

    def test_strike(self):
        b, _ = self.small()
        s = self.spell(b, 30)
        self.assertIn("dentist or a manager", self.krefused(KMC.strike, self.user("asst"), s, "duplicate"))
        self.assertIn("from the list", self.krefused(KMC.strike, self.user(), s, "x"))
        KMC.strike(self.conn, self.clinic, self.user(), s, "wrong_person", now=at(40))
        self.conn.commit()
        self.assertIn("not found", self.krefused(KMC.strike, self.user(), s, "duplicate"))
        self.assertIn("not found", self.krefused(KMC.end, self.user(), s, hm(50)))
        s2 = self.spell(b, 20, 60)                                  # the struck open spell no longer blocks or overlaps
        c = KMC.for_baby(self.conn, self.clinic, b, now=at(70))
        self.assertEqual((c["first_minutes"], [x["id"] for x in c["sessions"]], c["ongoing"]), (20, [s2, s], None))


class Hours(Svc):
    def test_hours_and_board(self):
        b, big = self.small()
        self.spell(b, 15, 135)                                       # 2 hours
        self.spell(b, 200)                                           # still going
        c = KMC.for_baby(self.conn, self.clinic, b, now=at(260))
        self.assertEqual((c["first_minutes"], c["hours_24"], c["ongoing"]["started_at"], c["age_days"]), (15, 3.0, hm(200), 0))
        later = KMC.for_baby(self.conn, self.clinic, b, now=at(24 * 60 + 75))      # the first spell is half outside the last 24 hours
        self.assertEqual(later["hours_24"], round((60 + 24 * 60 + 75 - 200) / 60, 1))
        rows = KMC.board(self.conn, self.clinic, now=at(260))
        self.assertEqual([(r["id"], r["mother"], r["hours_24"]) for r in rows], [(b, "Ama Mensah", 3.0)])
        self.assertEqual(KMC.board(self.conn, self.clinic, now=at(28 * 24 * 60 - 400))[0]["id"], b)
        self.assertEqual(KMC.board(self.conn, self.clinic, now=at(28 * 24 * 60 + 1)), [])
        self.assertEqual(KMC.board(self.conn, self.other, now=at(260)), [])

    def test_report(self):
        b, big = self.small()
        r = KMC.report(self.conn, self.clinic, iso(0), iso(0))
        self.assertEqual((r["babies"], r["with_care"], r["median_first"]), (1, 0, None))
        self.spell(b, 40, 100)
        self.spell(b, 120, 130)
        self.assertEqual(KMC.report(self.conn, self.clinic, iso(0), iso(0))["median_first"], 40)
        self.conn.execute("UPDATE patients SET gender = 'Female', dob = '1995-01-01' WHERE id = 2")
        self.conn.commit()
        self.book(weeks=33, at=-1, pid=2)
        self.deliver(babies=[baby(weight_g=1500)], at=iso(0) + " 06:00", pid=2)
        b2 = self.conn.execute("SELECT b.id FROM births b WHERE b.patient_id = 2").fetchone()[0]
        self.spell(b2, 10, 20)
        r = KMC.report(self.conn, self.clinic, iso(0), iso(0))
        self.assertEqual((r["babies"], r["with_care"], r["median_first"]), (2, 2, 25))
        self.assertEqual(KMC.report(self.conn, self.clinic, iso(1), iso(1))["babies"], 0)
        for s_, e_, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(M.MaternityError) as cm:
                KMC.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))


class Database(Svc):
    def test_checks(self):
        b, _ = self.small()
        self.spell(b, 10)
        u = self.user()["id"]
        for sql, args in (("INSERT INTO kmc_sessions(clinic_id, birth_id, started_at, carer, recorded_by) VALUES (1, ?, ?, 'mother', ?)", (b, hm(20), u)),
                          ("INSERT INTO kmc_sessions(clinic_id, birth_id, started_at, ended_at, carer, recorded_by) VALUES (1, ?, ?, ?, 'mother', ?)", (b, hm(30), hm(30), u)),
                          ("UPDATE kmc_sessions SET carer = 'aunt'", ())):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        self.assertEqual(privacy.CHILD["kmc_sessions"], ("birth_id", "births"))


class Pages(Svc):
    def test_pages(self):
        b, big = self.small()
        asst = self.login("asst")
        page = self.page(asst, "/antenatal/patient/1")
        self.assertIn(f"/antenatal/kmc/baby/{b}", page)
        self.assertNotIn(f"/antenatal/kmc/baby/{big}", page)
        self.assertIn("/antenatal/kmc", self.page(asst, "/antenatal"))
        self.assertIn("No kangaroo care yet", self.page(asst, f"/antenatal/kmc/baby/{b}"))
        self.post(asst, f"/antenatal/kmc/baby/{b}/start", {"carer": "father"})
        s = self.conn.execute("SELECT id FROM kmc_sessions").fetchone()[0]
        self.assertIn("Going on since", self.page(asst, f"/antenatal/kmc/baby/{b}"))
        bad = self.post(asst, f"/antenatal/kmc/baby/{b}/start", {"carer": "mother"}, follow_redirects=True)
        self.assertIn("already going on", bad.get_data(as_text=True))
        self.post(self.login("dent"), f"/antenatal/kmc/spell/{s}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM kmc_sessions").fetchone()[0], "duplicate")
        self.assertIn("Babies born early or small", self.page(asst, "/antenatal/kmc"))
        for url in (f"/antenatal/kmc/baby/{big}/start", "/antenatal/kmc/baby/9999/start", "/antenatal/kmc/spell/9999/end", "/antenatal/kmc/spell/9999/strike"):
            self.assertEqual(self.post(asst, url, {"carer": "mother", "reason": "duplicate"}).status_code, 404, url)
        self.assertEqual(asst.get(f"/antenatal/kmc/baby/{big}").status_code, 404)
        self.assertNotEqual(self.login("desk").get("/antenatal/kmc").status_code, 200)


class Gaps(Svc):
    def test_struck_spells_are_left_out(self):
        b, _ = self.small()
        s = self.spell(b, 100, 200)
        KMC.strike(self.conn, self.clinic, self.user(), s, "wrong_value", now=at(210))
        self.conn.commit()
        self.spell(b, 50, 80)                                       # a struck later spell does not block an earlier one
        self.assertEqual(KMC.report(self.conn, self.clinic, iso(0), iso(0))["median_first"], 50)
        s2 = self.spell(b, 90, 95)
        self.assertTrue(s2)

    def test_struck_first_spell_not_in_the_median(self):
        b, _ = self.small()
        s = self.spell(b, 10, 20)
        KMC.strike(self.conn, self.clinic, self.user(), s, "wrong_value", now=at(30))
        self.conn.commit()
        self.spell(b, 40, 50)
        self.assertEqual(KMC.report(self.conn, self.clinic, iso(0), iso(0))["median_first"], 40)

    def test_old_spells_give_no_hours(self):
        b, _ = self.small()
        self.spell(b, 15, 135)
        self.assertEqual(KMC.for_baby(self.conn, self.clinic, b, now=at(3 * 24 * 60))["hours_24"], 0.0)

    def test_stillborn_babies_left_out(self):
        self.book(weeks=33, at=-1)
        self.deliver(babies=[baby(outcome="stillbirth", apgar1=None, apgar5=None, weight_g=1200)], at=iso(0) + " 06:00")
        self.assertEqual(KMC.board(self.conn, self.clinic, now=at(60)), [])
        self.assertEqual(KMC.report(self.conn, self.clinic, iso(0), iso(0))["babies"], 0)
