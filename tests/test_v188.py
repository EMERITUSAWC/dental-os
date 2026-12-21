"""v0.188: making room for an urgent operation. For a booked case with NCEPOD category 1 (Immediate) or 2 (Urgent), a dentist or a manager
moves a less urgent booked case to a later time and gives the urgent case that case's theatre and start, in one step. Every move is kept,
the theatre list marks a case that was moved, and the report counts the moves. All data here is made up."""
from tests.test_v187 import Svc as Base
from tests.test_v87 import mins, stamp, DAY
from dental_os.services import merge, privacy, makeroom as MR, surgeryurgency as U, theatre as T


class Svc(Base):
    def mrefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("theatre_bumps", "theatre_cases")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        if fn is not MR.report:
            kw.setdefault("now", mins(30))
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)

    def pair(self):
        """An elective case in theatre 1 at 60 for an hour, and an urgent case for another person in theatre 2 at 240."""
        elective = self.book(start=60, procedure="Hernia repair")
        urgent = self.book(pid=2, theatre=self.t2, start=240, minutes=45, surgeon=self.second, procedure="Laparotomy")
        self.conn.commit()
        self.decide(urgent, "urgent", at=10, now=20)
        return elective, urgent

    def room(self, urgent, moved, new_start=200, now=30, who="dent"):
        MR.make_room(self.conn, self.clinic, self.user(who), urgent, moved, stamp(mins(new_start)), now=mins(now))
        self.conn.commit()


class MakeRoom(Svc):
    def test_make_room(self):
        elective, urgent = self.pair()
        self.room(urgent, elective, new_start=200)
        e, u = self.case(elective), self.case(urgent)
        self.assertEqual((e["theatre_id"], e["planned_start"], e["planned_minutes"], e["status"]), (self.t1, stamp(mins(200)), 60, "booked"))
        self.assertEqual((u["theatre_id"], u["planned_start"], u["planned_minutes"], u["planned_end"]), (self.t1, stamp(mins(60)), 45, stamp(mins(105))))
        b = MR.for_case(self.conn, 1, elective)
        self.assertEqual([(x["for_case_id"], x["old_start"], x["new_start"], x["category"], x["done_by"]) for x in b],
                         [(urgent, stamp(mins(60)), stamp(mins(200)), "urgent", self.user("dent")["id"])])
        self.assertEqual(MR.for_case(self.conn, 2, elective), [])
        self.assertEqual(MR.moved_ids(self.conn, 1, [elective, urgent]), {elective})
        self.assertEqual(MR.moved_ids(self.conn, 1, [urgent]), set())
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.make_room' ORDER BY id")], ["urgent"])

    def test_slot_already_started(self):
        elective, urgent = self.pair()
        self.decide(urgent, "immediate", at=None, now=70)
        self.room(urgent, elective, new_start=200, now=70)
        self.assertEqual(self.case(urgent)["planned_start"], stamp(mins(70)))     # the slot's start has gone, so the case starts now

    def test_who_and_what(self):
        elective, urgent = self.pair()
        d = self.user("dent")
        self.assertIn("dentist or a manager", self.mrefused(MR.make_room, self.user("asst"), urgent, elective, stamp(mins(200))))
        self.assertIn("not found", self.mrefused(MR.make_room, d, 9999, elective, stamp(mins(200))))
        self.assertIn("not found", self.mrefused(MR.make_room, d, urgent, 9999, stamp(mins(200))))
        self.assertIn("not found", self.mrefused(MR.make_room, d, True, elective, stamp(mins(200))))
        self.assertIn("two different cases", self.mrefused(MR.make_room, d, urgent, urgent, stamp(mins(400))))
        plain = self.book(pid=self.p3, start=300)
        self.conn.commit()
        self.assertIn("immediate or urgent", self.mrefused(MR.make_room, d, plain, elective, stamp(mins(400))))
        self.decide(plain, "expedited")
        self.assertIn("immediate or urgent", self.mrefused(MR.make_room, d, plain, elective, stamp(mins(400))))
        self.decide(plain, "urgent")
        self.assertIn("as urgent", self.mrefused(MR.make_room, d, urgent, plain, stamp(mins(400))))
        self.decide(plain, "immediate")
        self.assertIn("as urgent", self.mrefused(MR.make_room, d, urgent, plain, stamp(mins(400))))
        self.assertIn("already gone", self.mrefused(MR.make_room, d, urgent, elective, stamp(mins(29))))
        self.assertNotEqual(self.mrefused(MR.make_room, d, urgent, elective, "later"), "")
        self.assertIn("already booked", self.mrefused(MR.make_room, d, urgent, elective, stamp(mins(80))))   # it would still sit in its own slot
        self.assertEqual(self.count("theatre_bumps"), 0)

    def test_only_booked_cases(self):
        elective, urgent = self.pair()
        self.here(1, at=40)
        self.step("bring_in", elective, 50)
        self.conn.commit()
        self.assertIn("must still be booked", self.mrefused(MR.make_room, self.user("dent"), urgent, elective, stamp(mins(200)), now=mins(55)))
        other = self.book(pid=self.p3, start=300)
        T.cancel(self.conn, self.clinic, self.user(), other, "unwell", now=mins(20))
        self.conn.commit()
        self.assertIn("must still be booked", self.mrefused(MR.make_room, self.user("dent"), urgent, other, stamp(mins(400))))

    def test_movable_list_and_foreign_cases(self):
        from tests.test_v87 import NOW
        import unittest.mock as mock
        elective, urgent = self.pair()
        exp = self.book(pid=self.p3, start=400)
        gone = self.book(pid=self.p3, start=600)
        self.conn.commit()
        self.decide(exp, "expedited")
        self.decide(gone, "immediate")
        T.cancel(self.conn, self.clinic, self.user(), gone, "unwell", now=mins(20))
        self.conn.commit()
        with mock.patch("dental_os.services.makeroom._now", lambda clinic, now: now or NOW):
            u = MR._case(self.conn, 1, urgent)
            self.assertEqual([r["id"] for r in MR.movable(self.conn, self.clinic, u)], [elective, exp])
            self.assertEqual([r["id"] for r in MR.movable(self.conn, self.clinic, MR._case(self.conn, 1, exp))], [])
            self.decide(exp, "immediate")
            self.assertEqual([r["id"] for r in MR.movable(self.conn, self.clinic, MR._case(self.conn, 1, exp))], [elective, urgent])
            self.assertEqual([r["id"] for r in MR.movable(self.conn, self.clinic, MR._case(self.conn, 1, urgent))], [elective])
            self.here(2, at=20)
            self.step("bring_in", urgent, 25)
            self.conn.commit()
            self.assertEqual(MR.movable(self.conn, self.clinic, MR._case(self.conn, 1, urgent)), [])
            self.assertEqual([r["id"] for r in MR.movable(self.conn, self.clinic, MR._case(self.conn, 1, exp))], [elective])
        self.assertIn("must still be booked", self.mrefused(MR.make_room, self.user("dent"), urgent, elective, stamp(mins(200))))
        from dental_os.services import theatre as TT
        foreign_t = TT.add_theatre(self.conn, self.other, self.user("mgr2"), "Elsewhere")
        foreign = TT.book(self.conn, self.other, self.user("mgr2"), 3, foreign_t, "Theirs", "elective", 2, stamp(mins(300)), 30, now=mins(0))
        self.conn.commit()
        self.assertIn("not found", self.mrefused(MR.make_room, self.user("dent"), exp, foreign, stamp(mins(500))))
        self.assertEqual(MR.moved_ids(self.conn, 1, [elective]), set())

    def test_expedited_can_be_moved_for_urgent(self):
        elective, urgent = self.pair()
        self.decide(elective, "expedited")
        self.room(urgent, elective)
        self.assertEqual(MR.for_case(self.conn, 1, elective)[0]["category"], "urgent")


class Report(Svc):
    def test_report(self):
        elective, urgent = self.pair()
        self.room(urgent, elective, new_start=200)
        later = self.book(pid=self.p3, start=400)
        self.conn.commit()
        self.room(urgent, later, new_start=500, now=40)
        self.room(urgent, elective, new_start=600, now=45)
        r = MR.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["moves"], r["cases"], r["people"], r["by_category"]), (3, 2, 2, {"immediate": 0, "urgent": 3}))
        self.assertEqual(MR.report(self.conn, self.other, DAY, DAY)["moves"], 0)
        self.assertEqual(MR.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["moves"], 0)
        self.assertIn("comes after", self.mrefused(MR.report, "2026-12-09", DAY))
        self.assertIn("one year", self.mrefused(MR.report, "2025-01-01", DAY))


class Database(Svc):
    def test_database_and_privacy(self):
        elective, urgent = self.pair()
        self.room(urgent, elective)
        for sql in ("UPDATE theatre_bumps SET for_case_id = case_id", "UPDATE theatre_bumps SET category = 'expedited'",
                    "UPDATE theatre_bumps SET new_start = ''"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertEqual(privacy.CHILD["theatre_bumps"], ("case_id", "theatre_cases"))
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, self.p3, confirm=True)
        self.conn.commit()
        self.assertEqual(len(MR.for_case(self.conn, 1, elective)), 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        import datetime
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        at = lambda m: (now + datetime.timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M")
        elective = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Hernia repair", "elective", self.surgeon, at(60), 60, now=now)
        urgent = T.book(self.conn, self.clinic, self.user(), 2, self.t2, "Laparotomy", "emergency", self.second, at(240), 45, now=now)
        self.conn.commit()
        U.set_urgency(self.conn, self.clinic, self.user("dent"), urgent, "urgent", None, now=now)
        self.conn.commit()
        dent, asst = self.login("dent"), self.login("asst")
        page = self.page(dent, f"/theatre/case/{urgent}/urgency")
        self.assertIn("Make room", page)
        self.assertIn("Hernia repair", page)
        self.assertNotIn("Make room", self.page(asst, f"/theatre/case/{urgent}/urgency"))
        self.assertNotIn("Make room", self.page(dent, f"/theatre/case/{elective}/urgency"))
        out = self.post(asst, f"/theatre/case/{urgent}/make-room", {"case_id": str(elective), "new_start": at(200)}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("dentist or a manager", out)
        out = self.post(dent, f"/theatre/case/{urgent}/make-room", {"case_id": "x", "new_start": at(200)}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("not found", out)
        self.post(dent, f"/theatre/case/{urgent}/make-room", {"case_id": str(elective), "new_start": at(200).replace(" ", "T")})
        self.assertEqual(self.case(urgent)["planned_start"], at(60))
        # The moved case sits at at(200), which is the next day when the test runs late in the evening, so ask for that case's own day.
        day = self.page(asst, "/theatre?date=" + at(200)[:10])
        self.assertIn("Moved for an urgent case", day)
        self.assertIn("Cases moved for urgent surgery", self.page(dent, f"/theatre/report?start={at(0)[:10]}&end={at(0)[:10]}"))
