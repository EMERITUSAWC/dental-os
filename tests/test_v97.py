"""v0.97: specialty clinic sessions. A manager adds sessions by weekday over a stretch of days; each session is split into slots; a referral
booked into a slot holds it, and the database refuses a second booking in the same slot; a slot whose visit was cancelled or missed is
free again; cancelling a session cancels its planned visits so the referrals can be booked again. Names here are made up."""
import datetime

from tests.test_v96 import Svc as Base96, day, stamp, NOW
from dental_os.services import specialty as S, visits as V

MON = "2026-12-14"          # NOW is Tuesday 8 December 2026, 10:00


class Svc(Base96):
    def add(self, first=MON, last="2026-12-27", weekdays=("0", "2"), start="09:00", end="10:00", step="20", provider=None, sc=None, at=NOW):
        return S.add_sessions(self.conn, self.clinic, 1, sc or self.eye, first, last, list(weekdays), start, end, step, provider, now=at)

    def accepted_ref(self, pid=1, sc=None):
        rid = S.refer(self.conn, self.clinic, self.user("asst"), pid, sc or self.eye, "routine", "Blurred vision", now=NOW)
        S.accept(self.conn, self.clinic, self.user(), rid, now=NOW)
        return rid


class Sessions(Svc):
    def test_sessions_are_made_on_the_weekdays_and_split_into_slots(self):
        ids = self.add(provider=1)
        rows = S.sessions(self.conn, self.clinic, self.eye, MON, 14, now=NOW)
        self.assertEqual([(r["day"], r["start_time"]) for r in rows], [("2026-12-14", "09:00"), ("2026-12-16", "09:00"), ("2026-12-21", "09:00"), ("2026-12-23", "09:00")])
        self.assertEqual(len(ids), 4)
        self.assertEqual([x["time"] for x in rows[0]["slots"]], ["09:00", "09:20", "09:40"])
        self.assertEqual((rows[0]["capacity"], rows[0]["booked"], rows[0]["provider_name"]), (3, 0, "Dr 1"))
        self.assertEqual(S.slot_times({"start_time": "09:00", "end_time": "09:50", "slot_minutes": 20}), ["09:00", "09:20"])     # a part slot is not given
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'specialty.sessions.add'").fetchone()[0], "4 sessions")

    def test_bad_sessions_are_refused_and_nothing_is_half_done(self):
        bad = [dict(first="2026-12-01"), dict(first="2026-12-20", last="2026-12-14"), dict(last="2027-03-31"), dict(weekdays=()), dict(weekdays=("7",)),
               dict(weekdays=("0", "x")), dict(start="9:00"), dict(start="24:00"), dict(start="23:00", end="24:00"), dict(start="０９:００"), dict(end="08:00"), dict(start="09:00", end="09:10"),
               dict(step="4"), dict(step="241"), dict(step="x"), dict(provider=2), dict(sc=999), dict(first="2026-12-15", last="2026-12-15", weekdays=("0",))]
        for kw in bad:
            self.refused("specialty_sessions", self.add, **kw)
        self.add(first=MON, last=MON, weekdays=("0",))
        msg = self.refused("specialty_sessions", self.add, start="09:30", end="11:00")                   # overlaps Monday 14th
        self.assertEqual(msg, "The clinic already has a session at that time on one of those days. Nothing was added.")
        self.add(start="10:00", end="11:00")                                                               # back to back is fine
        self.add(sc=self.ent)                                                                              # another clinic is fine
        self.assertEqual(self.refused("specialty_sessions", self.add, first="2026-12-20", last="2026-12-14"), "The first date comes after the last.")
        busy = S.save_clinic(self.conn, self.clinic, 1, None, "BUSY", "Busy clinic", "other", "10", "5")
        self.assertEqual(len(S.add_sessions(self.conn, self.clinic, 1, busy, "2026-12-09", "2027-03-10", list("0123456"), "09:00", "10:00", "20", now=NOW)), 92)
        S.save_clinic(self.conn, self.clinic, 1, self.ent, "ENT", "ENT clinic", "ent", "28", "7", active=False)
        self.refused("specialty_sessions", self.add, sc=self.ent, first="2026-12-28", last="2026-12-28", weekdays=("0",))


class Slots(Svc):
    def test_booking_a_slot_makes_the_visit_and_holds_the_slot(self):
        sid = self.add(provider=1)[0]
        rid = self.accepted_ref()
        free = S.free_slots(self.conn, self.clinic, self.eye, now=NOW)
        self.assertEqual((free[0]["session_id"], free[0]["day"], free[0]["time"]), (sid, MON, "09:00"))
        vid = S.book_slot(self.conn, self.clinic, self.user("asst"), rid, sid, "09:20", now=NOW)
        v = V.get(self.conn, 1, vid)
        self.assertEqual((v["planned_for"], v["provider_id"]), ("2026-12-14 09:20", 1))
        r = self.row(rid)
        self.assertEqual((r["status"], r["session_id"], r["slot_time"]), ("booked", sid, "09:20"))
        self.assertNotIn((sid, "09:20"), [(x["session_id"], x["time"]) for x in S.free_slots(self.conn, self.clinic, self.eye, now=NOW)])
        other = self.accepted_ref(pid=2)
        self.assertEqual(self.refused("visits", S.book_slot, self.conn, self.clinic, self.user(), other, sid, "09:20", now=NOW), "That slot is already taken. Pick another.")
        self.conn.commit()
        with self.assertRaises(Exception):                                                                 # the database holds the line too
            self.conn.execute("UPDATE clinic_referrals SET session_id = ?, slot_time = '09:20', status = 'booked', visit_id = ? WHERE id = ?", (sid, vid, other))
        self.conn.rollback()

    def test_bad_slots_are_refused(self):
        sid = self.add()[0]
        ent = self.add(sc=self.ent)[0]
        rid = self.accepted_ref()
        for args in ((ent, "09:00"), (sid, "09:10"), (sid, "10:00"), (sid, ""), (9999, "09:00"), (None, "09:00")):
            self.refused("visits", S.book_slot, self.conn, self.clinic, self.user(), rid, *args, now=NOW)
        late = datetime.datetime(2026, 12, 14, 9, 30)
        self.assertEqual(self.refused("visits", S.book_slot, self.conn, self.clinic, self.user(), rid, sid, "09:20", now=late),
                         "That slot has already gone. Pick a later one.")
        waiting = S.refer(self.conn, self.clinic, self.user(), 2, self.eye, "routine", "Not accepted yet", now=NOW)
        self.refused("visits", S.book_slot, self.conn, self.clinic, self.user(), waiting, sid, "09:00", now=NOW)
        self.assertEqual([x["time"] for x in S.free_slots(self.conn, self.clinic, self.eye, now=late)][:2], ["09:40", "09:00"])

    def test_a_cancelled_or_missed_visit_frees_its_slot(self):
        sid = self.add()[0]
        a, b = self.accepted_ref(), self.accepted_ref(pid=2)
        vid = S.book_slot(self.conn, self.clinic, self.user(), a, sid, "09:00", now=NOW)
        V.cancel(self.conn, self.clinic, 1, vid, "The person rang to cancel", now=NOW)
        self.assertIn("09:00", [x["time"] for x in S.free_slots(self.conn, self.clinic, self.eye, now=NOW) if x["session_id"] == sid])
        S.book_slot(self.conn, self.clinic, self.user(), b, sid, "09:00", now=NOW)
        self.assertEqual((self.row(a)["session_id"], self.row(b)["slot_time"]), (None, "09:00"))
        S.book_slot(self.conn, self.clinic, self.user(), a, sid, "09:40", now=NOW)                           # the first person books again
        self.assertEqual((self.row(a)["status"], self.row(a)["slot_time"], self.row(a)["bookings"]), ("booked", "09:40", 2))
        rid, vid2 = self.row(a)["id"], self.row(a)["visit_id"]
        V.no_show(self.conn, self.clinic, 1, vid2, now=day(6))
        S.book(self.conn, self.clinic, self.user(), rid, "2026-12-29 15:00", now=day(6))                     # booked at another time
        self.assertEqual((self.row(a)["session_id"], self.row(a)["slot_time"]), (None, None))

    def test_a_seen_person_keeps_showing_in_the_slot(self):
        sid = self.add()[0]
        rid = self.accepted_ref()
        vid = S.book_slot(self.conn, self.clinic, self.user(), rid, sid, "09:00", now=NOW)
        at = datetime.datetime(2026, 12, 14, 9, 5)
        V.arrive(self.conn, self.clinic, 1, 1, "outpatient", visit_id=vid, now=at)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=at.replace(minute=25))
        S.record_outcome(self.conn, self.clinic, self.user(), rid, "discharged", now=at.replace(minute=30))
        s = S.sessions(self.conn, self.clinic, self.eye, MON, 1, now=NOW)[0]
        self.assertEqual((s["booked"], s["slots"][0]["holder"]["first_name"]), (1, "Ama"))


class Cancelling(Svc):
    def test_cancelling_a_session_cancels_its_visits_so_people_book_again(self):
        sid = self.add()[0]
        a, b = self.accepted_ref(), self.accepted_ref(pid=2)
        va = S.book_slot(self.conn, self.clinic, self.user(), a, sid, "09:00", now=NOW)
        vb = S.book_slot(self.conn, self.clinic, self.user(), b, sid, "09:40", now=NOW)
        for who in ("dent", "asst"):
            self.refused("audit_log", S.cancel_session, self.conn, self.clinic, self.user(who), sid, "clinician_away", now=NOW)
        self.refused("audit_log", S.cancel_session, self.conn, self.clinic, self.user("mgr"), sid, "bored", now=NOW)
        self.refused("audit_log", S.cancel_session, self.conn, self.other, self.user("mgr2"), sid, "clinician_away", now=NOW)
        self.assertEqual(S.cancel_session(self.conn, self.clinic, self.user("mgr"), sid, "clinician_away", now=NOW), 2)
        self.assertEqual((V.get(self.conn, 1, va)["status"], V.get(self.conn, 1, vb)["status"]), ("cancelled", "cancelled"))
        rows = {r["id"]: r for r in S.waiting_list(self.conn, self.clinic, now=NOW)}
        self.assertTrue(rows[a]["can_book"] and rows[b]["can_book"])
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'specialty.session.cancel'").fetchone()[0], "clinician_away, 2 visits cancelled")
        self.assertNotIn(sid, [x["session_id"] for x in S.free_slots(self.conn, self.clinic, self.eye, now=NOW)])
        self.refused("visits", S.book_slot, self.conn, self.clinic, self.user(), a, sid, "09:20", now=NOW)
        self.refused("audit_log", S.cancel_session, self.conn, self.clinic, self.user("mgr"), sid, "other", now=NOW)

    def test_a_session_with_someone_already_here_cannot_be_cancelled(self):
        sid = self.add()[0]
        rid = self.accepted_ref()
        vid = S.book_slot(self.conn, self.clinic, self.user(), rid, sid, "09:00", now=NOW)
        V.arrive(self.conn, self.clinic, 1, 1, "outpatient", visit_id=vid, now=datetime.datetime(2026, 12, 14, 9, 0))
        self.refused("audit_log", S.cancel_session, self.conn, self.clinic, self.user("mgr"), sid, "other", now=datetime.datetime(2026, 12, 14, 9, 5))
        self.conn.commit()
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE specialty_sessions SET status = 'cancelled' WHERE id = ?", (sid,))      # a reason is needed
        self.conn.rollback()


class Pages(Svc):
    def test_add_sessions_book_a_slot_and_cancel_through_the_pages(self):
        mgr, dent = self.login("mgr"), self.login("dent")
        first = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        wd = str(datetime.date.fromisoformat(first).weekday())
        self.post(mgr, "/specialty/sessions", {"clinic_id": str(self.eye), "first_day": first, "last_day": first, "weekday": [wd],
                                                "start_time": "09:00", "end_time": "10:00", "slot_minutes": "30", "provider_id": "1"})
        page = self.page(dent, f"/specialty/sessions?clinic={self.eye}")
        self.assertIn("0 / 2", page)
        self.assertNotIn("Add the sessions", page)
        self.assertIn("Add the sessions", self.page(mgr, "/specialty/sessions"))
        rid = S.refer(self.conn, self.clinic, self.user(), 1, self.eye, "routine", "Itchy eyes")
        S.accept(self.conn, self.clinic, self.user(), rid)
        self.conn.commit()
        page = self.page(dent, "/specialty/patient/1")
        self.assertIn("Pick a free slot", page)
        sid = self.db().execute("SELECT id FROM specialty_sessions").fetchone()[0]
        self.post(dent, f"/specialty/{rid}/book-slot", {"slot": f"{sid}|09:30"})
        self.assertEqual(self.db().execute("SELECT slot_time FROM clinic_referrals").fetchone()[0], "09:30")
        self.assertIn("1 / 2", self.page(dent, "/specialty/sessions"))
        self.post(dent, f"/specialty/{rid}/book-slot", {"slot": "junk"})
        self.assertEqual(self.post(dent, f"/specialty/sessions/{sid}/cancel", {"why": "other"}).status_code, 403)
        self.assertEqual(self.post(self.login("mgr2"), f"/specialty/sessions/{sid}/cancel", {"why": "other"}).status_code, 404)
        self.post(mgr, f"/specialty/sessions/{sid}/cancel", {"why": "public_holiday"})
        self.assertIn("Public holiday", self.page(mgr, "/specialty/sessions"))
        self.assertIn("Book again", self.page(dent, "/specialty/patient/1"))
        self.page(dent, "/specialty/sessions?start=nonsense")
        self.assertEqual(self.login("desk").get("/specialty/sessions").status_code, 403)


class Tightened97(Svc):
    """0.102: the edges of sessions and slots, and who may reach the session routes."""

    def test_a_session_may_start_today(self):
        ids = self.add(first="2026-12-08", last="2026-12-08", weekdays=("1",))          # NOW is Tuesday 8 December
        self.assertEqual(len(ids), 1)
        self.refused("specialty_sessions", self.add, first="2026-12-07", last="2026-12-07", weekdays=("0",))

    def test_slot_and_session_lengths_at_their_edges(self):
        five = self.add(first=MON, last=MON, weekdays=("0",), start="09:00", end="09:05", step="5")
        self.assertEqual(len(five), 1)
        longest = self.add(first="2026-12-15", last="2026-12-15", weekdays=("1",), start="08:00", end="12:00", step="240", sc=self.ent)
        self.assertEqual(len(longest), 1)
        one = self.add(first="2026-12-16", last="2026-12-16", weekdays=("2",), start="09:00", end="09:20", step="20")
        self.assertEqual(len(one), 1)
        row = self.conn.execute("SELECT * FROM specialty_sessions WHERE id = ?", (one[0],)).fetchone()
        self.assertEqual(S.slot_times(row), ["09:00"])                                    # exactly one slot long is enough
        self.refused("specialty_sessions", self.add, first="2026-12-17", last="2026-12-17", weekdays=("3",), start="09:00", end="09:19", step="20")

    def test_a_slot_that_starts_this_minute_is_not_free_and_cannot_be_booked(self):
        sid = self.add()[0]                                                                # Monday 14th: 09:00, 09:20, 09:40
        rid = self.accepted_ref()
        at = datetime.datetime(2026, 12, 14, 9, 20)
        free = [(x["day"], x["time"]) for x in S.free_slots(self.conn, self.clinic, self.eye, now=at)]
        self.assertEqual(free[:2], [(MON, "09:40"), ("2026-12-16", "09:00")])
        self.assertNotIn((MON, "09:20"), free)
        self.assertEqual(self.refused("visits", S.book_slot, self.conn, self.clinic, self.user(), rid, sid, "09:20", now=at),
                         "That slot has already gone. Pick a later one.")
        S.book_slot(self.conn, self.clinic, self.user(), rid, sid, "09:40", now=at)
        self.assertEqual(self.row(rid)["slot_time"], "09:40")

    def test_free_slots_stop_at_the_limit(self):
        self.add()                                                                         # four sessions of three slots
        for limit in (1, 2, 3, 5, 11):
            self.assertEqual(len(S.free_slots(self.conn, self.clinic, self.eye, now=NOW, limit=limit)), limit)
        self.assertEqual(len(S.free_slots(self.conn, self.clinic, self.eye, now=NOW, limit=12)), 12)
        self.assertEqual(len(S.free_slots(self.conn, self.clinic, self.eye, now=NOW, limit=50)), 12)

    def test_front_desk_cannot_book_a_slot_and_a_dentist_cannot_add_sessions(self):
        first = datetime.date.today() + datetime.timedelta(days=3)
        wd = str(first.weekday())
        sid = self.add(first=first.isoformat(), last=first.isoformat(), weekdays=(wd,))[0]
        rid = self.accepted_ref()
        self.conn.commit()
        desk, dent = self.login("desk"), self.login("dent")
        self.assertEqual(self.post(desk, f"/specialty/{rid}/book-slot", {"slot": f"{sid}|09:00"}).status_code, 403)
        self.assertIsNone(self.db().execute("SELECT slot_time FROM clinic_referrals WHERE id = ?", (rid,)).fetchone()[0])
        later = first + datetime.timedelta(days=7)
        self.assertEqual(self.post(dent, "/specialty/sessions", {"clinic_id": str(self.eye), "first_day": later.isoformat(), "last_day": later.isoformat(),
                                                                  "weekday": [str(later.weekday())], "start_time": "09:00", "end_time": "10:00",
                                                                  "slot_minutes": "30"}).status_code, 403)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM specialty_sessions").fetchone()[0], 1)
