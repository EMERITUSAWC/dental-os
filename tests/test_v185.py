"""v0.185: the theatre team for a case. Clinical staff record who else was in the team and in which role, from when, and when each left; a
person is on a case once, and not on two cases in theatre at once; the report counts cases and minutes for each person. All data here is
made up."""
from tests.test_v87 import Svc as Base, mins, stamp, DAY
from dental_os.services import merge, privacy, theatre as T, theatreteam as TT


class Svc(Base):
    def setUp(self):
        super().setUp()
        for name in ("nurse1", "nurse2"):
            self.conn.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (1, ?, ?, 'assistant', 'x')",
                              (name, "Nurse " + name[-1]))
        self.conn.commit()

    def trefused(self, fn, *a, **kw):
        self.conn.commit()
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM theatre_team ORDER BY id")]
        if fn is not TT.report:
            kw.setdefault("now", mins(300))
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM theatre_team ORDER BY id")], snap)
        return str(cm.exception)

    def in_room(self, pid=1, theatre=None, start=60, surgeon=None):
        cid = self.book(pid=pid, theatre=theatre, start=start, surgeon=surgeon)
        self.here(pid, at=start - 20)
        self.step("bring_in", cid, start - 10)
        self.conn.commit()
        return cid

    def join(self, cid, who="nurse1", role="scrub", at=55, now=300):
        n = TT.add(self.conn, self.clinic, self.user("asst"), cid, self.user(who)["id"], role, stamp(mins(at)), now=mins(now))
        self.conn.commit()
        return n


class Team(Svc):
    def test_joining(self):
        cid = self.in_room()
        a, n1 = self.user("asst"), self.user("nurse1")["id"]
        self.assertIn("clinical staff", self.trefused(TT.add, self.user("desk"), cid, n1, "scrub"))
        self.assertIn("not found", self.trefused(TT.add, a, 9999, n1, "scrub"))
        self.assertIn("not found", self.trefused(TT.add, a, True, n1, "scrub"))
        self.assertIn("role", self.trefused(TT.add, a, cid, n1, "cleaner"))
        for bad in (self.user("desk")["id"], self.user("mgr2")["id"], 9999, "1", True):
            self.assertIn("clinical staff", self.trefused(TT.add, a, cid, bad, "scrub"))
        self.assertIn("before the person was brought in", self.trefused(TT.add, a, cid, n1, "scrub", stamp(mins(49))))
        self.assertIn("future", self.trefused(TT.add, a, cid, n1, "scrub", stamp(mins(301))))
        self.assertNotEqual(self.trefused(TT.add, a, cid, n1, "scrub", "soon"), "")
        m = self.join(cid, at=50)
        row = TT.for_case(self.conn, 1, cid)[0]
        self.assertEqual((row["id"], row["role"], row["joined_at"], row["left_at"], row["display_name"]), (m, "scrub", stamp(mins(50)), None, "Nurse 1"))
        self.assertIn("already on this case", self.trefused(TT.add, a, cid, n1, "circulating"))
        self.join(cid, "nurse2", "circulating")
        self.join(cid, "mgr", "observer")
        self.assertEqual([r["role"] for r in TT.for_case(self.conn, 1, cid)], ["scrub", "circulating", "observer"])
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.team_add' ORDER BY id")],
                         ["scrub", "circulating", "observer"])
        when = TT.add(self.conn, self.clinic, a, cid, self.user("dent")["id"], "assistant", None, now=mins(200))
        self.assertEqual(self.conn.execute("SELECT joined_at FROM theatre_team WHERE id = ?", (when,)).fetchone()[0], stamp(mins(200)))

    def test_only_while_in_theatre(self):
        booked = self.book(start=300)
        self.conn.commit()
        self.assertIn("in theatre", self.trefused(TT.add, self.user("asst"), booked, self.user("nurse1")["id"], "scrub"))
        cid = self.in_room(pid=2, theatre=self.t2)
        self.run_to(cid, "patient_out", base=60, skip=1)
        self.conn.commit()
        self.assertIn("in theatre", self.trefused(TT.add, self.user("asst"), cid, self.user("nurse1")["id"], "scrub"))

    def test_not_in_two_cases_at_once(self):
        a = self.in_room()
        b = self.in_room(pid=2, theatre=self.t2, start=70, surgeon=self.second)
        m = self.join(a)
        self.assertIn("another case", self.trefused(TT.add, self.user("asst"), b, self.user("nurse1")["id"], "scrub"))
        TT.leave(self.conn, self.clinic, self.user("asst"), m, stamp(mins(100)), now=mins(300))
        self.conn.commit()
        self.join(b, at=101)
        self.join(a, "nurse2")
        self.run_to(a, "patient_out", base=60, skip=1)
        self.conn.commit()
        self.join(b, "nurse2", "circulating", at=140)        # still not marked as left on the first case, but that case is over

    def test_leaving(self):
        cid = self.in_room()
        m = self.join(cid, at=55)
        a = self.user("asst")
        self.assertIn("clinical staff", self.trefused(TT.leave, self.user("desk"), m))
        self.assertIn("not found", self.trefused(TT.leave, a, m + 50))
        self.assertIn("not found", self.trefused(TT.leave, a, True))
        with self.assertRaises(T.TheatreError):
            TT.leave(self.conn, self.other, self.user("mgr2"), m, now=mins(300))
        self.conn.rollback()
        self.assertIn("before they joined", self.trefused(TT.leave, a, m, stamp(mins(54))))
        self.assertIn("future", self.trefused(TT.leave, a, m, stamp(mins(301))))
        TT.leave(self.conn, self.clinic, a, m, stamp(mins(55)), now=mins(300))
        self.conn.commit()
        self.assertEqual(TT.for_case(self.conn, 1, cid)[0]["left_at"], stamp(mins(55)))
        self.assertIn("already left", self.trefused(TT.leave, a, m))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.team_leave'").fetchone()[0], "scrub")
        self.assertEqual(TT.for_case(self.conn, 2, cid), [])


class Report(Svc):
    def test_report(self):
        a = self.in_room()
        m1 = self.join(a, at=50)
        self.join(a, "nurse2", "circulating", at=60)
        self.join(a, "dent", "assistant", at=60)
        TT.leave(self.conn, self.clinic, self.user("asst"), m1, stamp(mins(80)), now=mins(300))
        self.run_to(a, "patient_out", base=60, skip=1)          # out at 120
        b = self.in_room(pid=2, theatre=self.t2, start=200)
        self.join(b, at=195)
        self.conn.commit()
        r = TT.report(self.conn, self.clinic, DAY, DAY)
        by = {p["name"]: p for p in r}
        self.assertEqual([p["name"] for p in r], ["Dent", "Nurse 1", "Nurse 2"])
        self.assertEqual((by["Nurse 1"]["cases"], by["Nurse 1"]["minutes"], by["Nurse 1"]["roles"]["scrub"]), (2, 30, 2))
        self.assertEqual((by["Nurse 2"]["cases"], by["Nurse 2"]["minutes"], by["Nurse 2"]["roles"]["circulating"]), (1, 60, 1))
        self.assertEqual(TT.report(self.conn, self.other, DAY, DAY), [])
        self.assertEqual(TT.report(self.conn, self.clinic, "2026-12-09", "2026-12-09"), [])
        self.assertEqual(TT.report(self.conn, self.clinic, "2026-12-07", "2026-12-07"), [])
        self.assertIn("comes after", self.trefused(TT.report, "2026-12-09", DAY))
        self.assertIn("one year", self.trefused(TT.report, "2025-01-01", DAY))


class Rules(Svc):
    def test_database_and_privacy(self):
        cid = self.in_room()
        m = self.join(cid)
        bad = [("UPDATE theatre_team SET role = 'cleaner' WHERE id = ?", (m,)),
               ("UPDATE theatre_team SET left_at = '2026-12-08 09:00' WHERE id = ?", (m,)),
               ("INSERT INTO theatre_team(clinic_id, case_id, user_id, role, joined_at, recorded_by) SELECT clinic_id, case_id, user_id, 'observer', joined_at, recorded_by FROM theatre_team WHERE id = ?", (m,))]
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        self.assertEqual(privacy.CHILD["theatre_team"], ("case_id", "theatre_cases"))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services import visits as V
        from dental_os.services.timeutil import now_local
        import datetime
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = (now - datetime.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
        cid = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Hip replacement", "elective", self.surgeon, start, 60, now=now - datetime.timedelta(minutes=60))
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=now - datetime.timedelta(minutes=50))
        T.bring_in(self.conn, self.clinic, self.user(), cid, now=now - datetime.timedelta(minutes=10))
        self.conn.commit()
        asst, desk = self.login("asst"), self.login("desk")
        self.assertIn(f"/theatre/case/{cid}/team", self.page(asst, "/theatre?date=" + start[:10]))
        self.assertIn(f"/theatre/case/{cid}/team", self.page(asst, "/theatre/patient/1"))
        self.assertIn("Add to the team", self.page(asst, f"/theatre/case/{cid}/team"))
        self.assertNotEqual(desk.get(f"/theatre/case/{cid}/team").status_code, 200)
        out = self.post(asst, f"/theatre/case/{cid}/team", {"user_id": str(self.user("nurse1")["id"]), "role": "cleaner"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("role from the list", out)
        self.post(asst, f"/theatre/case/{cid}/team", {"user_id": str(self.user("nurse1")["id"]), "role": "scrub", "at": ""})
        page = self.page(asst, f"/theatre/case/{cid}/team")
        self.assertIn("Scrub practitioner", page)
        self.assertIn("Record that they left", page)
        mid = self.conn.execute("SELECT id FROM theatre_team").fetchone()[0]
        self.post(asst, f"/theatre/case/{cid}/team/{mid}/leave", {"at": ""})
        self.assertNotIn("Record that they left</button>", self.page(asst, f"/theatre/case/{cid}/team"))
        self.assertEqual(self.post(asst, f"/theatre/case/{cid}/team/9999/leave", {}).status_code, 404)
        self.assertIn("Nurse 1", self.page(asst, f"/theatre/report?start={start[:10]}&end={start[:10]}"))
        booked = T.book(self.conn, self.clinic, self.user(), 2, self.t2, "Hernia repair", "elective", self.second, "2027-06-01 10:00", 30)
        self.conn.commit()
        self.assertNotIn("Add to the team", self.page(asst, f"/theatre/case/{booked}/team"))
