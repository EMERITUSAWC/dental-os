"""v0.114: the waiting list for surgery. A clinician puts a person on the list for a procedure with an FSSA priority (P1a to P4), optionally a surgeon
and a note. The list is sorted by the priority's target, counted from the day the priority was set. Booking a theatre case takes the person off the list;
cancelling that case puts them back. An entry can be removed with a reason. Service rules first, then the database, privacy and the pages."""
import datetime

from tests.test_v87 import Svc as TheatreSvc, NOW, mins, stamp
from dental_os.services import privacy, surgerylist as SL, theatre as T

TODAY = datetime.date(2026, 12, 8)


def day(n):
    return datetime.datetime.combine(TODAY + datetime.timedelta(days=n), datetime.time(10, 0))


class Svc(TheatreSvc):
    def add(self, pid=1, procedure="Hernia repair", priority="p3", surgeon=None, note="", at=0, user="dent"):
        eid = SL.add(self.conn, self.clinic, self.user(user), pid, procedure, priority, surgeon_id=surgeon, note=note, now=day(at))
        self.conn.commit()
        return eid

    def row(self, eid):
        return self.conn.execute("SELECT * FROM surgery_waiting WHERE id = ?", (eid,)).fetchone()

    def wrefused(self, fn, *a, **kw):
        before = [tuple(r) for r in self.conn.execute("SELECT * FROM surgery_waiting ORDER BY id")]
        cases = self.count("theatre_cases")
        with self.assertRaises(SL.WaitingError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM surgery_waiting ORDER BY id")], before)
        self.assertEqual(self.count("theatre_cases"), cases)
        return str(cm.exception)

    def wbook(self, eid, start=60, surgeon=None, theatre=None, at=0):
        cid = SL.book(self.conn, self.clinic, self.user(), eid, theatre or self.t1, stamp(mins(start, day(at))), 60, surgeon_id=surgeon, now=day(at))
        self.conn.commit()
        return cid


class Adding(Svc):
    def test_a_person_is_put_on_the_list(self):
        eid = self.add(priority="p2", surgeon=self.surgeon, note="Prefers mornings.")
        r = self.row(eid)
        self.assertEqual((r["clinic_id"], r["patient_id"], r["procedure_name"], r["priority"], r["priority_set_on"], r["listed_on"], r["surgeon_provider_id"],
                          r["note"], r["status"]), (1, 1, "Hernia repair", "p2", "2026-12-08", "2026-12-08", self.surgeon, "Prefers mornings.", "waiting"))
        a = self.conn.execute("SELECT action, object_type, object_id, detail FROM audit_log WHERE action LIKE 'theatre.waiting.%'").fetchall()
        self.assertEqual([tuple(x) for x in a], [("theatre.waiting.add", "surgery_waiting", eid, "p2")])

    def test_bad_input_is_refused(self):
        add = lambda **kw: SL.add(self.conn, self.clinic, self.user(), kw.pop("pid", 1), kw.pop("procedure", "Hernia repair"), kw.pop("priority", "p3"), now=day(0), **kw)
        self.assertEqual(self.wrefused(add, pid=999), "That person was not found.")
        self.assertEqual(self.wrefused(add, procedure=" "), "Give the procedure.")
        self.assertEqual(self.wrefused(add, procedure="x" * 121), "Keep the procedure to 120 characters or fewer.")
        self.assertEqual(self.wrefused(add, priority="p5"), "Pick the priority, from the list.")
        self.assertEqual(self.wrefused(add, priority=None), "Pick the priority, from the list.")
        self.assertEqual(self.wrefused(add, surgeon_id=self.foreign_doc), "That surgeon was not found in this clinic.")
        self.assertEqual(self.wrefused(add, note="x" * 301), "Keep the note to 300 characters or fewer.")
        self.add(note="x" * 300, procedure="x" * 120)

    def test_an_anonymised_person_is_refused(self):
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.conn.commit()
        self.assertEqual(self.wrefused(SL.add, self.conn, self.clinic, self.user(), 1, "Hernia repair", "p3", now=day(0)), "That person has been anonymised.")

    def test_one_live_entry_per_person_and_procedure_whatever_the_case(self):
        eid = self.add()
        self.assertEqual(self.wrefused(SL.add, self.conn, self.clinic, self.user(), 1, "HERNIA REPAIR ", "p2", now=day(0)),
                         "This person is already on the list for that procedure.")
        booked = self.add(procedure="Cataract", surgeon=self.surgeon)
        self.wbook(booked)
        self.assertEqual(self.wrefused(SL.add, self.conn, self.clinic, self.user(), 1, "Cataract", "p2", now=day(0)),
                         "This person is already on the list for that procedure.")
        self.add(pid=2)
        SL.remove(self.conn, self.clinic, self.user(), eid, "declined", now=day(1))
        self.add(at=2)


class Priorities(Svc):
    def test_the_target_follows_the_priority(self):
        for prio, due in (("p1a", "2026-12-09"), ("p1b", "2026-12-11"), ("p2", "2027-01-07"), ("p3", "2027-03-08"), ("p4", None)):
            eid = self.add(procedure=f"Op {prio}", priority=prio)
            rows = {r["id"]: r for r in SL.waiting_list(self.conn, self.clinic, now=day(0))["rows"]}
            self.assertEqual(rows[eid]["due_on"], due, prio)

    def test_days_waited_and_days_past_the_target(self):
        eid = self.add(priority="p1b")
        w = {r["id"]: r for r in SL.waiting_list(self.conn, self.clinic, now=day(1))["rows"]}[eid]
        self.assertEqual((w["days_waited"], w["days_over"]), (1, 0))
        w = {r["id"]: r for r in SL.waiting_list(self.conn, self.clinic, now=day(3))["rows"]}[eid]
        self.assertEqual((w["days_waited"], w["days_over"]), (3, 0))
        w = {r["id"]: r for r in SL.waiting_list(self.conn, self.clinic, now=day(5))["rows"]}[eid]
        self.assertEqual((w["days_waited"], w["days_over"]), (5, 2))
        self.assertEqual(SL.waiting_list(self.conn, self.clinic, now=day(5))["over"], 1)

    def test_a_changed_priority_starts_its_own_clock_and_keeps_the_listing_day(self):
        eid = self.add(priority="p3")
        SL.reprioritise(self.conn, self.clinic, self.user(), eid, "p2", now=day(10))
        self.conn.commit()
        r = self.row(eid)
        self.assertEqual((r["priority"], r["priority_set_on"], r["listed_on"]), ("p2", "2026-12-18", "2026-12-08"))
        w = {x["id"]: x for x in SL.waiting_list(self.conn, self.clinic, now=day(10))["rows"]}[eid]
        self.assertEqual((w["due_on"], w["days_waited"]), ("2027-01-17", 10))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.waiting.priority'").fetchone()[0], "p3:p2")

    def test_changing_the_priority_is_refused_when_it_is_the_same_or_not_waiting(self):
        eid = self.add()
        self.assertEqual(self.wrefused(SL.reprioritise, self.conn, self.clinic, self.user(), eid, "p3", now=day(1)), "That is already the priority.")
        self.assertEqual(self.wrefused(SL.reprioritise, self.conn, self.clinic, self.user(), eid, "p9", now=day(1)), "Pick the priority, from the list.")
        self.assertEqual(self.wrefused(SL.reprioritise, self.conn, self.clinic, self.user(), 9999, "p2", now=day(1)), "That waiting list entry was not found.")
        self.wbook(eid, surgeon=self.surgeon)
        self.assertEqual(self.wrefused(SL.reprioritise, self.conn, self.clinic, self.user(), eid, "p2", now=day(1)),
                         "Only a person who is waiting can have their priority changed.")

    def test_the_list_is_soonest_target_first_with_p4_last_and_counts(self):
        p4_old = self.add(procedure="A", priority="p4", at=-50)
        p3 = self.add(procedure="B", priority="p3", at=-40)               # target 2026-12-19... day(-40)+90
        p2 = self.add(procedure="C", priority="p2", at=0)                 # target 2027-01-07
        p4_new = self.add(procedure="D", priority="p4", at=-10)
        p1b = self.add(pid=2, priority="p1b", at=0)
        w = SL.waiting_list(self.conn, self.clinic, now=day(0))
        self.assertEqual([r["id"] for r in w["rows"]], [p1b, p2, p3, p4_old, p4_new])
        self.assertEqual((w["counts"], w["waiting"]), ({"p1a": 0, "p1b": 1, "p2": 1, "p3": 1, "p4": 2}, 5))
        self.assertEqual([r["id"] for r in SL.waiting_list(self.conn, self.clinic, "p4", now=day(0))["rows"]], [p4_old, p4_new])
        with self.assertRaises(SL.WaitingError):
            SL.waiting_list(self.conn, self.clinic, "p9", now=day(0))


class Booking(Svc):
    def test_booking_makes_a_theatre_case_and_takes_the_person_off_the_list(self):
        eid = self.add(priority="p1b", surgeon=self.surgeon)
        cid = self.wbook(eid)
        case = T.get(self.conn, 1, cid)
        self.assertEqual((case["patient_id"], case["procedure_name"], case["priority"], case["surgeon_provider_id"]), (1, "Hernia repair", "urgent", self.surgeon))
        r = self.row(eid)
        self.assertEqual((r["status"], r["case_id"]), ("booked", cid))
        self.assertTrue(r["booked_at"])
        self.assertEqual(SL.waiting_list(self.conn, self.clinic, now=day(0))["rows"], [])
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.waiting.book'").fetchone()[0], str(cid))

    def test_the_theatre_priority_follows_the_list_priority(self):
        wants = {"p1a": "emergency", "p1b": "urgent", "p2": "urgent", "p3": "elective", "p4": "elective"}
        for n, (prio, want) in enumerate(wants.items()):
            eid = self.add(procedure=f"Op {n}", priority=prio, surgeon=self.surgeon)
            cid = self.wbook(eid, start=60 + n * 120)
            self.assertEqual(T.get(self.conn, 1, cid)["priority"], want, prio)

    def test_another_surgeon_can_be_given_and_one_is_needed(self):
        eid = self.add()
        self.assertEqual(self.wrefused(SL.book, self.conn, self.clinic, self.user(), eid, self.t1, stamp(mins(60)), 60, now=day(0)), "Pick the surgeon.")
        cid = self.wbook(eid, surgeon=self.second)
        self.assertEqual(T.get(self.conn, 1, cid)["surgeon_provider_id"], self.second)
        own = self.add(pid=2, surgeon=self.surgeon)
        cid = self.wbook(own, surgeon=self.anaes, start=300)                          # the surgeon given wins over the entry's own
        self.assertEqual(T.get(self.conn, 1, cid)["surgeon_provider_id"], self.anaes)

    def test_a_theatre_refusal_stores_nothing(self):
        eid = self.add(surgeon=self.surgeon)
        self.assertEqual(self.wrefused(SL.book, self.conn, self.clinic, self.user(), eid, self.t1, "soon", 60, now=day(0)), "Give the time as 2026-12-31 14:30.")
        self.assertEqual(self.wrefused(SL.book, self.conn, self.clinic, self.user(), eid, 9999, stamp(mins(60)), 60, now=day(0)), "That theatre was not found.")

    def test_only_a_waiting_entry_can_be_booked(self):
        eid = self.add(surgeon=self.surgeon)
        self.wbook(eid)
        self.assertEqual(self.wrefused(SL.book, self.conn, self.clinic, self.user(), eid, self.t2, stamp(mins(300)), 60, now=day(0)),
                         "That person is not waiting for this procedure any more.")

    def test_cancelling_the_case_puts_the_person_back_with_their_place(self):
        eid = self.add(priority="p2", surgeon=self.surgeon, at=-5)
        cid = self.wbook(eid)
        T.cancel(self.conn, self.clinic, self.user(), cid, "no_bed", now=day(0))
        self.conn.commit()
        r = self.row(eid)
        self.assertEqual((r["status"], r["case_id"], r["booked_at"], r["listed_on"], r["priority"]), ("waiting", None, None, "2026-12-03", "p2"))
        self.wbook(eid, start=600)

    def test_cancelling_one_booked_case_leaves_other_bookings_alone(self):
        a = self.add(surgeon=self.surgeon)
        b = self.add(pid=2, surgeon=self.second)
        ca = self.wbook(a)
        self.wbook(b, start=300)
        T.cancel(self.conn, self.clinic, self.user(), ca, "no_bed", now=day(0))
        self.conn.commit()
        self.assertEqual((self.row(a)["status"], self.row(b)["status"]), ("waiting", "booked"))

    def test_cancelling_a_case_not_from_the_list_touches_no_entry(self):
        eid = self.add(surgeon=self.surgeon)
        other = self.book(pid=2)
        T.cancel(self.conn, self.clinic, self.user(), other, "no_bed", now=NOW)
        self.conn.commit()
        self.assertEqual(self.row(eid)["status"], "waiting")


class Removing(Svc):
    def test_an_entry_is_removed_with_a_reason(self):
        eid = self.add()
        SL.remove(self.conn, self.clinic, self.user(), eid, "elsewhere", now=day(4))
        self.conn.commit()
        r = self.row(eid)
        self.assertEqual((r["status"], r["removed_reason"], r["removed_at"], r["removed_by"]), ("removed", "elsewhere", "2026-12-12", self.user()["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.waiting.remove'").fetchone()[0], "elsewhere")

    def test_removing_is_refused_without_a_reason_or_when_booked_or_twice(self):
        eid = self.add(surgeon=self.surgeon)
        self.assertEqual(self.wrefused(SL.remove, self.conn, self.clinic, self.user(), eid, "bored", now=day(1)),
                         "Pick why the person is taken off the list, from the list.")
        self.wbook(eid)
        self.assertEqual(self.wrefused(SL.remove, self.conn, self.clinic, self.user(), eid, "declined", now=day(1)),
                         "Only a person who is waiting can be taken off the list. Cancel the theatre case first.")

    def test_another_clinics_entry_is_not_found(self):
        eid = self.add()
        self.assertEqual(self.wrefused(SL.remove, self.conn, self.other, self.user("mgr2"), eid, "declined", now=day(1)), "That waiting list entry was not found.")
        self.assertEqual(SL.waiting_list(self.conn, self.other, now=day(0))["rows"], [])


class DatabaseAndPrivacy(Svc):
    def ins(self, **over):
        v = dict(clinic_id=1, patient_id=1, procedure_name="X", priority="p3", priority_set_on="2026-12-08", listed_on="2026-12-08")
        v.update(over)
        self.conn.execute(f"INSERT INTO surgery_waiting({','.join(v)}) VALUES ({','.join('?' for _ in v)})", tuple(v.values()))

    def test_the_database_refuses_bad_rows(self):
        self.ins()
        self.conn.commit()
        for over in (dict(priority="p5"), dict(procedure_name=""), dict(priority_set_on="2026-12-07"), dict(status="booked"),
                     dict(status="removed"), dict(status="removed", removed_reason="declined"), dict(removed_reason="declined"),
                     dict(status="waiting", booked_at="2026-12-08")):
            with self.subTest(over=over):
                with self.assertRaises(Exception):
                    self.ins(**over)
                self.conn.rollback()
        self.ins(status="removed", removed_reason="declined", removed_at="2026-12-08")

    def test_privacy(self):
        self.assertIn("surgery_waiting", privacy.DIRECT)
        eid = self.add(note="Her husband Kojo drives her.")
        self.add(pid=2)
        self.assertEqual([r["id"] for r in privacy.record_data(self.conn, 1, 1)["surgery_waiting"]], [eid])


class Pages(Svc):
    def today(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"])

    def test_a_clinician_puts_a_person_on_the_list_and_sees_it(self):
        dent = self.login("dent")
        self.post(dent, "/theatre/patient/1/waiting", {"procedure": "Cataract", "priority": "p2", "surgeon_id": str(self.surgeon), "note": ""})
        r = self.conn.execute("SELECT * FROM surgery_waiting").fetchone()
        self.assertEqual((r["procedure_name"], r["priority"], r["surgeon_provider_id"]), ("Cataract", "p2", self.surgeon))
        for page in (self.page(dent, "/theatre/patient/1"), self.page(dent, "/theatre/waiting-list")):
            self.assertIn("Cataract", page)
            self.assertIn("P2: within a month", page)
        self.assertIn("/theatre/waiting-list", self.page(dent, "/theatre"))

    def test_a_bad_priority_shows_the_reason(self):
        r = self.post(self.login("dent"), "/theatre/patient/1/waiting", {"procedure": "Cataract", "priority": "soon"}, follow_redirects=True)
        self.assertIn("Pick the priority, from the list.", r.get_data(as_text=True))
        self.assertEqual(self.count("surgery_waiting"), 0)

    def test_book_change_and_remove_from_the_pages(self):
        a = SL.add(self.conn, self.clinic, self.user(), 1, "Cataract", "p3", surgeon_id=self.surgeon)
        b = SL.add(self.conn, self.clinic, self.user(), 2, "Hernia repair", "p3")
        self.conn.commit()
        dent = self.login("dent")
        start = (self.today() + datetime.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        self.post(dent, f"/theatre/waiting/{a}/book", {"theatre_id": str(self.t1), "start": start, "minutes": "60", "surgeon_id": "", "anaesthetist_id": "",
                                                       "back": "/theatre/waiting-list"})
        self.assertEqual(self.row(a)["status"], "booked")
        self.post(dent, f"/theatre/waiting/{b}/priority", {"priority": "p1b"})
        self.assertEqual(self.row(b)["priority"], "p1b")
        self.post(dent, f"/theatre/waiting/{b}/remove", {"reason": "declined"})
        self.assertEqual(self.row(b)["status"], "removed")

    def test_front_desk_and_other_clinics_are_kept_out(self):
        eid = self.add()
        self.assertNotEqual(self.login("front").get("/theatre/waiting-list").status_code, 200)
        self.conn.execute("UPDATE surgery_waiting SET clinic_id = 2 WHERE id = ?", (eid,))
        self.conn.commit()
        r = self.post(self.login("dent"), f"/theatre/waiting/{eid}/remove", {"reason": "declined"})
        self.assertEqual(r.status_code, 404)
