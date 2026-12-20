"""v0.152: notices to the civil registry. Each live birth, stillbirth and death at this facility is notified to the District Registrar within seven
days (Ghana, Act 1027, s.16 and s.23); the list shows what is still to notify and what is overdue, and a report counts notices on time and late.
All data here is made up."""
from tests.test_v151 import Svc as Base
from tests.test_v116 import baby
from tests.test_v115 import day, iso
from dental_os.services import civilreg as CR, deaths as D, privacy


class Svc(Base):
    def live(self):
        self.book(weeks=38, at=-3)
        self.deliver(at=iso(-3) + " 06:00")
        return self.conn.execute("SELECT id FROM births WHERE outcome = 'live'").fetchone()[0]

    def notice(self, kind, case_id, office="Accra Metro registry", **kw):
        n = CR.record(self.conn, self.clinic, self.user(kw.pop("user", "asst")), kind, case_id, office, now=kw.pop("now", day()), **kw)
        self.conn.commit()
        return n

    def crefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM civil_notices ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(D.DeathError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM civil_notices ORDER BY id")], snap)
        return str(cm.exception)


class Notices(Svc):
    def test_record(self):
        b = self.live()
        n = self.notice("birth", b, notified_on=iso(-1), reference=" BR-0001 ")
        row = self.conn.execute("SELECT * FROM civil_notices WHERE id = ?", (n,)).fetchone()
        self.assertEqual((row["kind"], row["birth_id"], row["death_id"], row["notified_on"], row["office"], row["reference"]),
                         ("birth", b, None, iso(-1), "Accra Metro registry", "BR-0001"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'civil_notice.record'").fetchone()[0], "birth")
        c = CR.for_case(self.conn, self.clinic, "birth", b)
        self.assertEqual((c["standing"]["id"], c["on"].isoformat(), c["due"].isoformat()), (n, iso(-3), iso(4)))
        self.assertIn("already been notified", self.crefused(CR.record, self.user(), "birth", b, "X"))

    def test_the_rules(self):
        b = self.live()
        s = self.stillbirth()
        d = self.die(pid=2, at=iso(-2) + " 08:00")
        away = self.die(pid=1, at=iso(-2) + " 08:00", place="home")
        u = self.user()
        for args, kw, words in (((u, "marriage", b, "X"), {}, "what is being notified"),
                                ((u, "birth", s, "X"), {}, "That birth was not found"),
                                ((u, "foetal_death", b, "X"), {}, "That stillbirth was not found"),
                                ((u, "birth", 9999, "X"), {}, "That birth was not found"),
                                ((u, "death", away, "X"), {}, "death at this facility was not found"),
                                ((u, "death", 9999, "X"), {}, "death at this facility was not found"),
                                ((u, "death", b, " "), {}, "registry office"),
                                ((u, "death", d, "x" * 101), {}, "100 characters"),
                                ((u, "death", d, "X"), {"reference": "x" * 41}, "40 characters"),
                                ((u, "death", d, "X"), {"notified_on": iso(1)}, "future"),
                                ((u, "death", d, "X"), {"notified_on": iso(-3)}, "before the birth or death"),
                                ((u, "birth", b, "X"), {"notified_on": iso(-4)}, "before the birth or death"),
                                ((u, "death", d, "X"), {"notified_on": "soon"}, "2026-12-31")):
            self.assertIn(words, self.crefused(CR.record, *args, **kw), (args[1:], kw))
        self.notice("death", d, notified_on=iso(-2))
        self.notice("foetal_death", s)
        self.notice("birth", b, notified_on=iso(-3))
        D.strike(self.conn, self.clinic, u, d, "wrong_person", now=day())
        self.conn.commit()
        with self.assertRaises(D.DeathError):
            CR.for_case(self.conn, self.clinic, "death", d)
        self.assertEqual([e["kind"] for e in CR.worklist(self.conn, self.clinic, now=day())["waiting"]], [])

    def test_strike(self):
        b = self.live()
        n = self.notice("birth", b)
        u = self.user()
        self.assertIn("dentist or a manager", self.crefused(CR.strike, self.user("asst"), n, "duplicate"))
        self.assertIn("from the list", self.crefused(CR.strike, u, n, "x"))
        self.assertIn("not found", self.crefused(CR.strike, u, 9999, "duplicate"))
        CR.strike(self.conn, self.clinic, u, n, "wrong_value", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_at, voided_by FROM civil_notices WHERE id = ?", (n,)).fetchone()[:],
                         ("wrong_value", iso(0), u["id"]))
        self.assertIn("not found", self.crefused(CR.strike, u, n, "duplicate"))
        self.assertEqual([e["id"] for e in CR.worklist(self.conn, self.clinic, now=day())["waiting"]], [b])
        n2 = self.notice("birth", b)
        self.assertEqual([r["id"] for r in CR.for_case(self.conn, self.clinic, "birth", b)["rows"]], [n2, n])
        d = self.die(pid=2, at=iso(-2) + " 08:00")
        nd = self.notice("death", d)
        self.assertEqual(CR.worklist(self.conn, self.clinic, now=day())["waiting"], [])
        CR.strike(self.conn, self.clinic, u, nd, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual([e["id"] for e in CR.worklist(self.conn, self.clinic, now=day())["waiting"]], [d])     # a struck death notice puts it back
        D.strike(self.conn, self.clinic, u, d, "wrong_person", now=day())
        self.conn.commit()
        self.assertEqual(CR.worklist(self.conn, self.clinic, now=day())["waiting"], [])                         # a struck death is not listed


class Lists(Svc):
    def test_worklist_and_report(self):
        b = self.live()                                                 # born iso(-3) 06:00, due iso(4)
        d = self.die(pid=2, at=iso(-9) + " 08:00")                       # due iso(-2): overdue
        self.die(pid=1, at=iso(-1) + " 08:00", place="other_facility", was_pregnant="yes", pregnancy_timing="within_42_days",
                 pregnancy_contributed="yes")                     # not at this facility: not listed
        w = CR.worklist(self.conn, self.clinic, now=day())
        self.assertEqual([(e["kind"], e["id"], e["due"].isoformat(), e["overdue"]) for e in w["waiting"]],
                         [("death", d, iso(-2), True), ("birth", b, iso(4), False)])
        self.assertEqual((w["overdue"], w["waiting"][1]["name"]), (1, "Ama Mensah"))
        self.assertEqual([e["overdue"] for e in CR.worklist(self.conn, self.clinic, now=day(-2))["waiting"]], [False, False])
        self.assertEqual(CR.worklist(self.conn, self.other, now=day())["waiting"], [])
        self.notice("death", d, notified_on=iso(-1))                    # late
        self.notice("birth", b, notified_on=iso(4), now=day(5))         # on the last day: on time
        self.assertEqual(CR.worklist(self.conn, self.clinic, now=day(5))["waiting"], [])
        r = CR.report(self.conn, self.clinic, iso(-30), iso(0))
        self.assertEqual((r["counts"]["birth"], r["counts"]["death"], r["counts"]["foetal_death"]),
                         ({"events": 1, "on_time": 1, "late": 0, "not_yet": 0}, {"events": 1, "on_time": 0, "late": 1, "not_yet": 0},
                          {"events": 0, "on_time": 0, "late": 0, "not_yet": 0}))
        self.assertEqual([(e["kind"], e["on_time"]) for e in r["notices"]], [("death", False), ("birth", True)])
        self.assertEqual(CR.report(self.conn, self.clinic, iso(-5), iso(0))["counts"]["death"]["events"], 0)
        self.assertEqual(CR.report(self.conn, self.clinic, iso(-3), iso(-3))["counts"]["birth"]["events"], 1)
        s = self.stillbirth()
        self.assertEqual(CR.report(self.conn, self.clinic, iso(-30), iso(0))["counts"]["foetal_death"], {"events": 1, "on_time": 0, "late": 0, "not_yet": 1})
        self.assertEqual(CR.report(self.conn, self.other, iso(-30), iso(0))["counts"]["birth"]["events"], 0)
        for s_, e, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(D.DeathError) as cm:
                CR.report(self.conn, self.clinic, s_, e)
            self.assertIn(words, str(cm.exception))
        self.assertTrue(s)


class Database(Svc):
    def test_checks_and_privacy(self):
        b = self.live()
        d = self.die(pid=2, at=iso(-2) + " 08:00")
        cols = "clinic_id, kind, birth_id, death_id, notified_on, office, recorded_by"
        ok = [1, "birth", b, None, iso(0), "Office", self.user()["id"]]
        self.conn.execute(f"INSERT INTO civil_notices({cols}) VALUES (?,?,?,?,?,?,?)", ok)
        self.conn.commit()
        for i, v in ((1, "death"), (1, "marriage"), (3, d), (2, None), (5, "")):
            row = list(ok)
            row[i] = v
            with self.assertRaises(Exception, msg=row):
                self.conn.execute(f"INSERT INTO civil_notices({cols}) VALUES (?,?,?,?,?,?,?)", row)
            self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute(f"INSERT INTO civil_notices({cols}) VALUES (?,?,?,?,?,?,?)", ok)
        self.conn.rollback()
        self.notice("death", d, reference="DR-7")
        self.assertEqual(privacy.CHILD["civil_notices"], ("death_id", "deaths"))
        self.conn.execute("UPDATE civil_notices SET reference = 'BR-1' WHERE birth_id = ?", (b,))
        self.conn.commit()
        for pid in (2, 1):
            privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], pid, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual({x[0] for x in self.conn.execute("SELECT reference FROM civil_notices")}, {""})


class Pages(Svc):
    def test_pages(self):
        b = self.live()
        d = self.die(pid=2, at=iso(-9) + " 08:00")
        asst = self.login("asst")
        self.assertIn("/registers/civil", self.page(asst, "/registers"))
        page = self.page(asst, "/registers/civil")
        for word in ("Still to notify", "Overdue", "Kofi Young", "Ama Mensah", "Record the notice"):
            self.assertIn(word, page)
        self.post(asst, f"/registers/civil/death/{d}", {"office": "<b>Osu</b>", "notified_on": iso(-1), "reference": "R1"})
        self.assertEqual(self.conn.execute("SELECT office FROM civil_notices").fetchone()[0], "<b>Osu</b>")
        bad = self.post(asst, f"/registers/civil/birth/{b}", {"office": " "}, follow_redirects=True)
        self.assertIn("Say which registry office was notified.", bad.get_data(as_text=True))
        page = self.page(asst, f"/registers/civil?start={iso(-30)}&end={iso(0)}")
        self.assertIn("&lt;b&gt;Osu&lt;/b&gt;", page)
        self.assertIn("Late", page)
        n = self.conn.execute("SELECT id FROM civil_notices").fetchone()[0]
        dent = self.login("dent")
        self.post(dent, f"/registers/civil/notice/{n}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM civil_notices").fetchone()[0], "duplicate")
        for url in ("/registers/civil/birth/9999", "/registers/civil/death/9999", "/registers/civil/foetal_death/" + str(b), "/registers/civil/notice/9999/strike"):
            self.assertEqual(self.post(dent, url, {"office": "X", "reason": "duplicate"}).status_code, 404, url)
        self.assertNotEqual(self.login("desk").get("/registers/civil").status_code, 200)
