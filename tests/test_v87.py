"""v0.87: theatre. A manager sets up theatres. Clinical staff book a case (a person, a procedure, a theatre, a surgeon, a time and a length). The case then
moves through patient in, sign in, time out, operation start, operation end, sign out and patient out, each in that order and each with its time. A theatre,
a clinician or a person is never in two live cases whose planned times overlap. The rules are tested on their own (service level), then the database rules,
privacy, then the pages."""
import datetime
import unittest

from tests.test_v04 import Base
from dental_os.services import audit, merge, privacy, visits as V, theatre as T

NOW = datetime.datetime(2026, 12, 8, 10, 0)
DAY = "2026-12-08"


def mins(n, base=NOW):
    return base + datetime.timedelta(minutes=n)


def stamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        for name in ("Dr Anaesthetist", "Dr Second"):
            self.conn.execute("INSERT INTO providers(clinic_id, name) VALUES (1, ?)", (name,))
        self.conn.commit()
        self.surgeon, self.anaes, self.second = 1, 3, 4
        self.foreign_doc = 2
        self.t1 = T.add_theatre(self.conn, self.clinic, self.user("mgr"), "Theatre 1")
        self.t2 = T.add_theatre(self.conn, self.clinic, self.user("mgr"), "Theatre 2")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def book(self, pid=1, theatre=None, procedure="Appendicectomy", priority="elective", surgeon=None, start=60, minutes=60, anaes=None, at=0, **kw):
        return T.book(self.conn, self.clinic, self.user(), pid, theatre or self.t1, procedure, priority, surgeon or self.surgeon, stamp(mins(start)), minutes,
                      anaesthetist_id=anaes, now=mins(at), **kw)

    def case(self, cid):
        return self.conn.execute("SELECT * FROM theatre_cases WHERE id = ?", (cid,)).fetchone()

    def here(self, pid=1, kind="day_case", at=0):
        """The person is here as a day case (a visit that is going on), which a case needs to bring them in."""
        return V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at))

    def step(self, name, cid, at, user="dent"):
        return getattr(T, name)(self.conn, self.clinic, self.user(user), cid, now=mins(at), at=stamp(mins(at)))

    def run_to(self, cid, last, base=60, skip=0):
        """Do every step up to and including `last`, ten minutes apart from `base`. `skip` leaves out that many steps already done."""
        for i, name in enumerate(T.STEPS):
            if i < skip:
                continue
            self.step(name, cid, base + 10 * i)
            if name == last:
                break

    def refused(self, fn, *a, tables=("theatre_cases", "theatres"), **kw):
        before = {t: self.count(t) for t in tables}
        snap = [tuple(r) for t in tables for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()]
        with self.assertRaises(T.TheatreError) as cm:
            fn(*a, **kw)
        self.assertEqual({t: self.count(t) for t in tables}, before, "a refused request must store nothing")
        self.assertEqual([tuple(r) for t in tables for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()], snap,
                         "a refused request must change nothing")
        return str(cm.exception)


class SettingUp(Svc):
    def test_a_theatre_is_added_with_a_trimmed_name_and_is_in_use(self):
        tid = T.add_theatre(self.conn, self.clinic, self.user("mgr"), "  Main theatre  ")
        row = T.get_theatre(self.conn, 1, tid)
        self.assertEqual((row["name"], row["active"]), ("Main theatre", 1))

    def test_a_name_is_needed_and_not_too_long(self):
        self.assertEqual(self.refused(T.add_theatre, self.conn, self.clinic, self.user("mgr"), "   "), "Give the theatre name.")
        self.assertEqual(self.refused(T.add_theatre, self.conn, self.clinic, self.user("mgr"), None), "Give the theatre name.")
        self.assertEqual(self.refused(T.add_theatre, self.conn, self.clinic, self.user("mgr"), "x" * 61), "Keep the theatre name to 60 characters or fewer.")
        T.add_theatre(self.conn, self.clinic, self.user("mgr"), "x" * 60)

    def test_a_name_is_used_once_in_a_clinic_whatever_the_letter_case_but_another_clinic_may_use_it(self):
        self.assertEqual(self.refused(T.add_theatre, self.conn, self.clinic, self.user("mgr"), "THEATRE 1"), "This clinic already has a theatre with that name.")
        T.add_theatre(self.conn, self.other, self.user("mgr2"), "Theatre 1")

    def test_a_theatre_can_be_renamed_but_not_to_a_name_in_use(self):
        T.rename_theatre(self.conn, self.clinic, self.user("mgr"), self.t1, "Main")
        self.assertEqual(T.get_theatre(self.conn, 1, self.t1)["name"], "Main")
        self.assertEqual(self.refused(T.rename_theatre, self.conn, self.clinic, self.user("mgr"), self.t1, "theatre 2"), "This clinic already has a theatre with that name.")
        T.rename_theatre(self.conn, self.clinic, self.user("mgr"), self.t1, "MAIN")                # its own name in another case is fine

    def test_another_clinics_theatre_is_never_found(self):
        foreign = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Elsewhere")
        self.assertEqual(self.refused(T.rename_theatre, self.conn, self.clinic, self.user("mgr"), foreign, "Mine"), "That theatre was not found.")
        self.assertEqual(self.refused(T.set_active, self.conn, self.clinic, self.user("mgr"), foreign, False), "That theatre was not found.")
        self.assertIsNone(T.get_theatre(self.conn, 1, foreign))
        self.assertIsNone(T.get_theatre(self.conn, 1, "1"))

    def test_a_theatre_with_live_cases_cannot_be_taken_out_of_use_but_an_empty_one_can(self):
        cid = self.book()
        self.assertEqual(self.refused(T.set_active, self.conn, self.clinic, self.user("mgr"), self.t1, False),
                         "This theatre has cases that are not finished. Finish or cancel them first.")
        T.set_active(self.conn, self.clinic, self.user("mgr"), self.t2, False)
        self.assertEqual(T.get_theatre(self.conn, 1, self.t2)["active"], 0)
        T.cancel(self.conn, self.clinic, self.user(), cid, "other", now=mins(1))
        T.set_active(self.conn, self.clinic, self.user("mgr"), self.t1, False)
        T.set_active(self.conn, self.clinic, self.user("mgr"), self.t1, True)
        self.assertEqual(T.get_theatre(self.conn, 1, self.t1)["active"], 1)

    def test_a_theatre_holding_a_person_stays_in_use_until_they_have_left(self):
        cid = self.book(start=10)
        self.here()
        why = "This theatre has cases that are not finished. Finish or cancel them first."
        for i, name in enumerate(T.STEPS[:-1]):
            self.step(name, cid, 10 + 10 * i)
            self.assertEqual(self.refused(T.set_active, self.conn, self.clinic, self.user("mgr"), self.t1, False), why, name)
        self.step("patient_out", cid, 100)
        T.set_active(self.conn, self.clinic, self.user("mgr"), self.t1, False)

    def test_the_audit_says_what_happened_and_not_the_name_typed(self):
        T.add_theatre(self.conn, self.clinic, self.user("mgr"), "Secret Name Room")
        T.rename_theatre(self.conn, self.clinic, self.user("mgr"), self.t1, "Another Secret")
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'theatre.%' ORDER BY id").fetchall()
        self.assertTrue({"theatre.add", "theatre.rename"} <= {r["action"] for r in rows})
        self.assertNotIn("Secret", " ".join((r["detail"] or "") for r in rows))


class Booking(Svc):
    def test_a_booking_keeps_what_was_asked_and_works_out_the_end(self):
        cid = self.book(procedure="  Hernia repair ", priority="urgent", anaes=self.anaes, start=90, minutes=45)
        r = self.case(cid)
        self.assertEqual((r["patient_id"], r["theatre_id"], r["procedure_name"], r["priority"], r["surgeon_provider_id"], r["anaesthetist_provider_id"],
                          r["planned_start"], r["planned_minutes"], r["planned_end"], r["status"], r["created_by"]),
                         (1, self.t1, "Hernia repair", "urgent", self.surgeon, self.anaes, stamp(mins(90)), 45, stamp(mins(135)), "booked", self.user()["id"]))
        self.assertIsNone(r["visit_id"])

    def test_the_audit_says_what_happened_and_not_the_procedure_typed(self):
        cid = self.book(procedure="Words naming Ama Mensah")
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'theatre.book'").fetchone()
        self.assertEqual((row["object_type"], row["object_id"]), ("theatre_case", cid))
        self.assertNotIn("Ama", row["detail"] or "")
        self.assertNotIn("Mensah", row["detail"] or "")

    def test_a_procedure_is_needed_and_not_too_long(self):
        self.assertEqual(self.refused(self.book, procedure="  "), "Give the procedure.")
        self.assertEqual(self.refused(self.book, procedure=None), "Give the procedure.")
        self.assertEqual(self.refused(self.book, procedure="x" * 121), "Keep the procedure to 120 characters or fewer.")
        self.book(procedure="x" * 120)

    def test_the_priority_must_come_from_the_list(self):
        for bad in ("", "routine", None, 1):
            self.assertEqual(self.refused(self.book, priority=bad), "Pick how urgent the case is, from the list.")

    def test_the_length_must_be_a_whole_number_of_minutes_from_5_to_720(self):
        for bad in (4, 721, 0, -5, "30", 30.5, True, None):
            self.assertEqual(self.refused(self.book, minutes=bad), "Give the planned length as a whole number of minutes, from 5 to 720.", bad)
        self.book(minutes=5, start=500)
        self.book(minutes=720, start=700, theatre=self.t2)

    def test_the_time_must_be_given_as_a_time_and_not_before_now(self):
        for bad in ("", "tomorrow", "2026-12-08", "2026-12-08 25:00", "2026-13-08 10:00", "2026-12-08 9:00", "2026-12-8 09:00", None, 5):
            with self.assertRaises(T.TheatreError, msg=repr(bad)):
                T.book(self.conn, self.clinic, self.user(), 1, self.t1, "X", "elective", self.surgeon, bad, 30, now=mins(0))
        self.assertEqual(self.refused(self.book, start=-1), "The case cannot be planned for a time that has already gone.")
        self.book(start=0)                                                      # right now is fine
        T.book(self.conn, self.clinic, self.user(), 2, self.t2, "X", "elective", self.surgeon, "2026-12-08T11:00", 30, now=mins(0))   # the browser's T is accepted

    def test_this_minute_is_fine_even_when_the_clock_has_seconds(self):
        T.book(self.conn, self.clinic, self.user(), 1, self.t1, "X", "elective", self.surgeon, stamp(mins(0)), 30, now=mins(0) + datetime.timedelta(seconds=40))

    def test_a_person_in_theatre_still_holds_the_slot_against_a_new_booking(self):
        a = self.book(start=60, minutes=60)
        self.here()
        self.step("bring_in", a, 70)
        late_now = mins(75)
        for who, kw in (("theatre", dict(pid=2, surgeon=self.second)), ("surgeon", dict(pid=2, theatre=self.t2)), ("person", dict(theatre=self.t2, surgeon=self.second))):
            msg = {"theatre": "That theatre is already booked at that time.", "surgeon": "That surgeon is already in another case at that time.",
                   "person": "That person already has a case at that time."}[who]
            self.assertEqual(self.refused(T.book, self.conn, self.clinic, self.user(), kw.get("pid", 1), kw.get("theatre", self.t1), "X", "elective",
                                          kw.get("surgeon", self.surgeon), stamp(mins(80)), 30, now=late_now), msg, who)

    def test_loose_times_are_refused_with_the_right_reason_and_spaces_around_are_fine(self):
        for bad in ("2027-12-8 09:00", "2027-12-08 9:00", "2027-12-08  09:00", "2027-12-08 09:0", "2027-12-08 09:00:00"):
            self.assertEqual(self.refused(T.book, self.conn, self.clinic, self.user(), 1, self.t1, "X", "elective", self.surgeon, bad, 30, now=mins(0)),
                             "Give the time as 2026-12-31 14:30.", bad)
        T.book(self.conn, self.clinic, self.user(), 1, self.t1, "X", "elective", self.surgeon, "  2027-12-08 09:00  ", 30, now=mins(0))
        self.assertEqual(self.conn.execute("SELECT planned_start FROM theatre_cases").fetchone()[0], "2027-12-08 09:00")

    def test_true_and_zero_are_not_ids(self):
        def book(**kw):
            args = dict(pid=1, theatre=self.t1, surgeon=self.surgeon, anaes=None)
            args.update(kw)
            return self.refused(T.book, self.conn, self.clinic, self.user(), args["pid"], args["theatre"], "X", "elective", args["surgeon"], stamp(mins(60)), 30,
                                anaesthetist_id=args["anaes"], now=mins(0))
        self.assertEqual(book(pid=True), "That person was not found.")
        self.assertEqual(book(theatre=True), "That theatre was not found.")
        self.assertEqual(book(surgeon=True), "That surgeon was not found in this clinic.")
        self.assertEqual(book(anaes=True), "That anaesthetist was not found in this clinic.")
        self.assertEqual(book(anaes=0), "That anaesthetist was not found in this clinic.")
        cid = self.book()
        self.assertIsNone(T.get(self.conn, 1, True if cid == 1 else cid))
        self.assertIsNone(T.get_theatre(self.conn, 1, True if self.t1 == 1 else self.t1))
        self.assertEqual(self.refused(T.cancel, self.conn, self.clinic, self.user(), True if cid == 1 else cid, "other", now=mins(1)), "That case was not found.")

    def test_the_theatre_must_be_in_this_clinic_and_in_use(self):
        foreign = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Elsewhere")
        self.assertEqual(self.refused(self.book, theatre=foreign), "That theatre was not found.")
        self.assertEqual(self.refused(self.book, theatre=9999), "That theatre was not found.")
        T.set_active(self.conn, self.clinic, self.user("mgr"), self.t2, False)
        self.assertEqual(self.refused(self.book, theatre=self.t2), "That theatre is out of use.")

    def test_the_person_must_be_in_this_clinic_and_not_anonymised(self):
        self.assertEqual(self.refused(self.book, pid=3), "That person was not found.")
        self.assertEqual(self.refused(self.book, pid=9999), "That person was not found.")
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 2")
        self.assertEqual(self.refused(self.book, pid=2), "That person has been anonymised.")

    def test_the_clinicians_must_be_in_this_clinic_and_different(self):
        self.assertEqual(self.refused(self.book, surgeon=self.foreign_doc), "That surgeon was not found in this clinic.")
        self.assertEqual(self.refused(self.book, surgeon=9999), "That surgeon was not found in this clinic.")
        self.assertEqual(self.refused(self.book, surgeon="1"), "That surgeon was not found in this clinic.")
        self.assertEqual(self.refused(self.book, anaes=self.foreign_doc), "That anaesthetist was not found in this clinic.")
        self.assertEqual(self.refused(self.book, anaes=self.surgeon), "The surgeon and the anaesthetist must be different people.")

    def test_an_inactive_clinician_cannot_be_booked(self):
        self.conn.execute("UPDATE providers SET active = 0 WHERE id = ?", (self.second,))
        self.assertEqual(self.refused(self.book, surgeon=self.second), "That surgeon was not found in this clinic.")

    def test_two_cases_cannot_overlap_in_one_theatre_but_back_to_back_is_fine(self):
        self.book(start=60, minutes=60)                                         # 11:00 to 12:00
        self.assertEqual(self.refused(self.book, pid=2, surgeon=self.second, start=90, minutes=30), "That theatre is already booked at that time.")
        self.assertEqual(self.refused(self.book, pid=2, surgeon=self.second, start=30, minutes=45), "That theatre is already booked at that time.")
        self.assertEqual(self.refused(self.book, pid=2, surgeon=self.second, start=65, minutes=10), "That theatre is already booked at that time.")
        self.assertEqual(self.refused(self.book, pid=2, surgeon=self.second, start=0, minutes=180), "That theatre is already booked at that time.")
        self.book(pid=2, surgeon=self.second, start=120, minutes=30)           # starts when the first ends
        self.book(pid=2, surgeon=self.second, start=30, minutes=30)            # ends when the first starts

    def test_another_theatre_at_the_same_time_is_fine_for_other_people(self):
        self.book(start=60)
        self.book(pid=2, theatre=self.t2, surgeon=self.second, start=60)

    def test_a_clinician_cannot_be_in_two_cases_at_once_in_either_role(self):
        self.book(start=60, anaes=self.anaes)
        self.assertEqual(self.refused(self.book, pid=2, theatre=self.t2, start=70), "That surgeon is already in another case at that time.")
        self.assertEqual(self.refused(self.book, pid=2, theatre=self.t2, surgeon=self.second, anaes=self.anaes, start=70),
                         "That anaesthetist is already in another case at that time.")
        self.assertEqual(self.refused(self.book, pid=2, theatre=self.t2, surgeon=self.anaes, start=70), "That surgeon is already in another case at that time.")
        self.book(pid=2, theatre=self.t2, surgeon=self.second, start=70)

    def test_a_person_cannot_be_in_two_cases_at_once(self):
        self.book(start=60)
        self.assertEqual(self.refused(self.book, theatre=self.t2, surgeon=self.second, start=90), "That person already has a case at that time.")
        self.book(theatre=self.t2, surgeon=self.second, start=180)

    def test_cancelled_and_done_cases_free_the_time(self):
        a = self.book(start=60)
        T.cancel(self.conn, self.clinic, self.user(), a, "unwell", now=mins(1))
        b = self.book(start=60)
        self.here()
        self.run_to(b, "patient_out", base=60)
        self.assertEqual(self.case(b)["status"], "done")
        self.book(pid=2, surgeon=self.second, start=60)

    def test_another_clinics_cases_never_block(self):
        foreign = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Theatre 1")
        T.book(self.conn, self.other, self.user("mgr2"), 3, foreign, "X", "elective", 2, stamp(mins(60)), 60, now=mins(0))
        self.book(start=60)


class Rescheduling(Svc):
    def test_a_booked_case_can_move_to_another_theatre_and_time(self):
        cid = self.book(start=60, minutes=30)
        T.reschedule(self.conn, self.clinic, self.user(), cid, self.t2, stamp(mins(200)), 90, now=mins(1))
        r = self.case(cid)
        self.assertEqual((r["theatre_id"], r["planned_start"], r["planned_minutes"], r["planned_end"]), (self.t2, stamp(mins(200)), 90, stamp(mins(290))))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.reschedule'").fetchone()[0], "")      # no typed time or words

    def test_a_case_cannot_move_into_a_theatre_that_is_out_of_use(self):
        cid = self.book(start=60)
        T.set_active(self.conn, self.clinic, self.user("mgr"), self.t2, False)
        self.assertEqual(self.refused(T.reschedule, self.conn, self.clinic, self.user(), cid, self.t2, stamp(mins(200)), 30, now=mins(1)), "That theatre is out of use.")

    def test_a_case_can_move_into_its_own_old_slot_overlap(self):
        cid = self.book(start=60, minutes=60)
        T.reschedule(self.conn, self.clinic, self.user(), cid, self.t1, stamp(mins(90)), 60, now=mins(1))
        self.assertEqual(self.case(cid)["planned_start"], stamp(mins(90)))

    def test_a_move_into_another_booking_is_refused_and_changes_nothing(self):
        self.book(start=60, minutes=60)
        cid = self.book(pid=2, surgeon=self.second, start=300)
        self.assertEqual(self.refused(T.reschedule, self.conn, self.clinic, self.user(), cid, self.t1, stamp(mins(90)), 30, now=mins(1)),
                         "That theatre is already booked at that time.")

    def test_only_a_booked_case_can_move(self):
        cid = self.book(start=10)
        self.here()
        self.step("bring_in", cid, 10)
        self.assertEqual(self.refused(T.reschedule, self.conn, self.clinic, self.user(), cid, self.t1, stamp(mins(90)), 30, now=mins(11)),
                         "Only a case that is still booked can be moved.")

    def test_a_move_follows_the_same_checks_as_a_booking(self):
        cid = self.book()
        self.assertEqual(self.refused(T.reschedule, self.conn, self.clinic, self.user(), cid, self.t1, stamp(mins(90)), 3, now=mins(1)),
                         "Give the planned length as a whole number of minutes, from 5 to 720.")
        self.assertEqual(self.refused(T.reschedule, self.conn, self.clinic, self.user(), cid, self.t1, stamp(mins(-30)), 30, now=mins(1)),
                         "The case cannot be planned for a time that has already gone.")
        self.assertEqual(self.refused(T.reschedule, self.conn, self.clinic, self.user(), 9999, self.t1, stamp(mins(90)), 30, now=mins(1)), "That case was not found.")


class Steps(Svc):
    def started(self):
        cid = self.book(start=10)
        self.here()
        return cid

    def test_the_whole_path_stores_each_time_and_who_signed(self):
        cid = self.started()
        self.run_to(cid, "patient_out", base=10)
        r = self.case(cid)
        want = {"patient_in_at": 10, "signed_in_at": 20, "time_out_at": 30, "started_at": 40, "ended_at": 50, "signed_out_at": 60, "patient_out_at": 70}
        self.assertEqual({k: r[k] for k in want}, {k: stamp(mins(v)) for k, v in want.items()})
        self.assertEqual((r["status"], r["signed_in_by"], r["time_out_by"], r["signed_out_by"]), ("done", self.user()["id"], self.user()["id"], self.user()["id"]))
        self.assertEqual(r["visit_id"], self.conn.execute("SELECT id FROM visits").fetchone()[0])

    def test_each_step_sets_the_status_it_leads_to(self):
        cid = self.started()
        seen = []
        for i, name in enumerate(T.STEPS):
            self.step(name, cid, 10 + 10 * i)
            seen.append(self.case(cid)["status"])
        self.assertEqual(seen, ["in_theatre", "in_theatre", "in_theatre", "operating", "finished", "finished", "done"])

    def test_steps_cannot_be_skipped(self):
        cid = self.started()
        self.assertEqual(self.refused(self.step, "sign_in", cid, 12), "Bring the person into the theatre first.")
        self.assertEqual(self.refused(self.step, "time_out", cid, 12), "Bring the person into the theatre first.")
        self.assertEqual(self.refused(self.step, "start", cid, 12), "Bring the person into the theatre first.")
        self.assertEqual(self.refused(self.step, "end", cid, 12), "The operation has not started.")
        self.assertEqual(self.refused(self.step, "sign_out", cid, 12), "The operation has not finished.")
        self.assertEqual(self.refused(self.step, "patient_out", cid, 12), "The operation has not finished.")
        self.step("bring_in", cid, 10)
        self.assertEqual(self.refused(self.step, "time_out", cid, 12), "Do the sign in check first.")
        self.assertEqual(self.refused(self.step, "start", cid, 12), "Do the sign in check and the time out check first.")
        self.step("sign_in", cid, 12)
        self.assertEqual(self.refused(self.step, "start", cid, 13), "Do the sign in check and the time out check first.")
        self.step("time_out", cid, 14)
        self.step("start", cid, 15)
        self.assertEqual(self.refused(self.step, "sign_out", cid, 16), "The operation has not finished.")
        self.step("end", cid, 20)
        self.assertEqual(self.refused(self.step, "patient_out", cid, 21), "Do the sign out check first.")

    def test_a_step_cannot_be_done_twice(self):
        cid = self.started()
        self.run_to(cid, "end", base=10)
        for name in ("bring_in", "sign_in", "time_out", "start", "end"):
            with self.assertRaises(T.TheatreError, msg=name):
                self.step(name, cid, 59)
        self.step("sign_out", cid, 60)
        self.assertEqual(self.refused(self.step, "sign_out", cid, 61), "The sign out check is already done.")
        self.step("patient_out", cid, 62)
        for name in T.STEPS:
            with self.assertRaises(T.TheatreError, msg=name):
                self.step(name, cid, 90)

    def test_each_time_must_be_after_the_one_before_and_not_in_the_future(self):
        cid = self.started()
        self.step("bring_in", cid, 10)
        self.assertEqual(self.refused(T.sign_in, self.conn, self.clinic, self.user(), cid, at=stamp(mins(9)), now=mins(30)),
                         "The time cannot be before the one before it.")
        self.assertEqual(self.refused(T.sign_in, self.conn, self.clinic, self.user(), cid, at=stamp(mins(40)), now=mins(30)), "The time cannot be in the future.")
        self.assertEqual(self.refused(T.sign_in, self.conn, self.clinic, self.user(), cid, at="soon", now=mins(30)), "Give the time as 2026-12-31 14:30.")
        T.sign_in(self.conn, self.clinic, self.user(), cid, at=stamp(mins(10)), now=mins(30))      # the same minute is fine

    def test_a_time_left_out_means_now(self):
        cid = self.started()
        T.bring_in(self.conn, self.clinic, self.user(), cid, now=mins(17))
        self.assertEqual(self.case(cid)["patient_in_at"], stamp(mins(17)))
        T.sign_in(self.conn, self.clinic, self.user(), cid, at="", now=mins(18))
        self.assertEqual(self.case(cid)["signed_in_at"], stamp(mins(18)))

    def test_the_browsers_T_time_is_accepted_and_the_audit_keeps_no_typed_time(self):
        cid = self.started()
        T.bring_in(self.conn, self.clinic, self.user(), cid, at="2026-12-08T10:10", now=mins(20))
        self.assertEqual(self.case(cid)["patient_in_at"], "2026-12-08 10:10")
        row = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.bring_in'").fetchone()
        self.assertNotIn("10:10", row["detail"] or "")

    def test_the_latest_visit_that_is_going_on_is_the_one_linked(self):
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=mins(0))
        latest = V.arrive(self.conn, self.clinic, 1, 1, "emergency", triage_level=3, now=mins(5))
        cid = self.book(start=10)
        self.step("bring_in", cid, 10)
        self.assertEqual(self.case(cid)["visit_id"], latest)

    def test_the_person_must_be_here_as_a_day_case_inpatient_or_emergency_to_come_in(self):
        cid = self.book(start=10)
        self.assertEqual(self.refused(self.step, "bring_in", cid, 10), "The person must be here, as a day case, an inpatient or an emergency, before coming into theatre.")
        v = V.arrive(self.conn, self.clinic, 1, 1, "outpatient", now=mins(0))
        self.assertEqual(self.refused(self.step, "bring_in", cid, 10), "The person must be here, as a day case, an inpatient or an emergency, before coming into theatre.")
        V.finish(self.conn, self.clinic, 1, v, "home", now=mins(5))
        V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=mins(6))
        self.step("bring_in", cid, 10)

    def test_a_planned_visit_that_has_not_begun_does_not_count(self):
        cid = self.book(start=10)
        V.plan(self.conn, self.clinic, 1, 1, "day_case", stamp(mins(30)), now=mins(0))
        self.assertEqual(self.refused(self.step, "bring_in", cid, 10), "The person must be here, as a day case, an inpatient or an emergency, before coming into theatre.")

    def test_an_emergency_visit_counts(self):
        cid = self.book(start=10, priority="emergency")
        V.arrive(self.conn, self.clinic, 1, 1, "emergency", triage_level=1, now=mins(0))
        self.step("bring_in", cid, 10)
        self.assertEqual(self.case(cid)["status"], "in_theatre")

    def test_the_time_in_cannot_be_before_the_person_arrived(self):
        cid = self.book(start=10)
        self.here(at=5)
        self.assertEqual(self.refused(T.bring_in, self.conn, self.clinic, self.user(), cid, at=stamp(mins(4)), now=mins(20)), "The time cannot be before the person arrived.")
        T.bring_in(self.conn, self.clinic, self.user(), cid, at=stamp(mins(5)), now=mins(20))

    def test_one_theatre_holds_one_person_at_a_time(self):
        a = self.book(start=10)
        b = self.book(pid=2, surgeon=self.second, start=70)
        self.here(1)
        self.here(2)
        self.step("bring_in", a, 10)
        self.assertEqual(self.refused(self.step, "bring_in", b, 20), "That theatre is in use by another case. Wait until that person has left.")
        self.run_to(a, "patient_out", base=10, skip=1)
        self.step("bring_in", b, 100)

    def test_the_next_step_follows_the_steps_done_and_stops_when_cancelled_or_done(self):
        cid = self.book(start=10)
        self.here()
        seen = []
        for name in T.STEPS:
            seen.append(T.next_step(self.case(cid)))
            self.step(name, cid, 10 + 10 * len(seen))
        self.assertEqual(seen, list(T.STEPS))
        self.assertIsNone(T.next_step(self.case(cid)))
        other = self.book(pid=2, surgeon=self.second, start=400)
        self.assertEqual(T.next_step(self.case(other)), "bring_in")
        T.cancel(self.conn, self.clinic, self.user(), other, "other", now=mins(1))
        self.assertIsNone(T.next_step(self.case(other)))

    def test_a_person_is_in_one_theatre_at_a_time(self):
        a = self.book(start=10, theatre=self.t1)
        b = self.book(start=300, theatre=self.t2, surgeon=self.second)
        self.here()
        self.step("bring_in", a, 10)
        self.assertEqual(self.refused(self.step, "bring_in", b, 20), "That person is already in a theatre.")

    def test_the_theatre_must_still_be_in_use_to_bring_someone_in(self):
        cid = self.book(start=10)
        self.here()
        self.conn.execute("UPDATE theatres SET active = 0 WHERE id = ?", (self.t1,))
        self.assertEqual(self.refused(self.step, "bring_in", cid, 10), "That theatre is out of use.")

    def test_the_audit_names_each_step_and_never_carries_typed_words(self):
        cid = self.started()
        self.run_to(cid, "patient_out", base=10)
        actions = [r[0] for r in self.conn.execute("SELECT action FROM audit_log WHERE action LIKE 'theatre.%' ORDER BY id").fetchall()]
        for want in ("theatre.book", "theatre.bring_in", "theatre.sign_in", "theatre.time_out", "theatre.start", "theatre.end", "theatre.sign_out", "theatre.patient_out"):
            self.assertIn(want, actions)

    def test_another_clinics_case_is_never_found(self):
        foreign_t = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Elsewhere")
        fc = T.book(self.conn, self.other, self.user("mgr2"), 3, foreign_t, "X", "elective", 2, stamp(mins(10)), 30, now=mins(0))
        for name in T.STEPS:
            self.assertEqual(self.refused(self.step, name, fc, 12), "That case was not found.")
        self.assertEqual(self.refused(T.cancel, self.conn, self.clinic, self.user(), fc, "other", now=mins(1)), "That case was not found.")
        self.assertIsNone(T.get(self.conn, 1, fc))
        self.assertIsNone(T.get(self.conn, 1, "1"))


class Cancelling(Svc):
    def test_a_booked_case_can_be_cancelled_with_a_reason_from_the_list(self):
        cid = self.book()
        T.cancel(self.conn, self.clinic, self.user(), cid, "did_not_come", now=mins(5))
        r = self.case(cid)
        self.assertEqual((r["status"], r["cancel_reason"], r["cancelled_at"], r["cancelled_by"]), ("cancelled", "did_not_come", stamp(mins(5)), self.user()["id"]))

    def test_the_reason_must_come_from_the_list(self):
        cid = self.book()
        for bad in ("", "because", None, 3):
            self.assertEqual(self.refused(T.cancel, self.conn, self.clinic, self.user(), cid, bad, now=mins(5)), "Pick why the case is cancelled, from the list.")

    def test_a_person_in_theatre_who_has_not_been_started_can_be_cancelled_and_frees_the_theatre(self):
        cid = self.book(start=10)
        self.here()
        self.step("bring_in", cid, 10)
        self.step("sign_in", cid, 12)
        T.cancel(self.conn, self.clinic, self.user(), cid, "unwell", now=mins(14))
        self.assertEqual(self.case(cid)["status"], "cancelled")
        nxt = self.book(pid=2, surgeon=self.second, start=20)
        self.here(2)
        self.step("bring_in", nxt, 20)

    def test_a_case_cannot_be_cancelled_once_the_operation_has_started(self):
        cid = self.book(start=10)
        self.here()
        self.run_to(cid, "start", base=10)
        word = "A case cannot be cancelled once the operation has started."
        self.assertEqual(self.refused(T.cancel, self.conn, self.clinic, self.user(), cid, "other", now=mins(60)), word)
        self.step("end", cid, 60)
        self.assertEqual(self.refused(T.cancel, self.conn, self.clinic, self.user(), cid, "other", now=mins(61)), word)
        self.step("sign_out", cid, 62)
        self.step("patient_out", cid, 63)
        self.assertEqual(self.refused(T.cancel, self.conn, self.clinic, self.user(), cid, "other", now=mins(64)), word)

    def test_a_cancelled_case_cannot_be_cancelled_again_or_moved_or_stepped(self):
        cid = self.book()
        T.cancel(self.conn, self.clinic, self.user(), cid, "other", now=mins(5))
        self.assertEqual(self.refused(T.cancel, self.conn, self.clinic, self.user(), cid, "other", now=mins(6)), "That case is already cancelled.")
        self.assertEqual(self.refused(T.reschedule, self.conn, self.clinic, self.user(), cid, self.t1, stamp(mins(90)), 30, now=mins(6)),
                         "Only a case that is still booked can be moved.")
        self.assertEqual(self.refused(self.step, "bring_in", cid, 20), "That case is cancelled.")


class VisitGuard(Svc):
    def test_a_person_in_theatre_cannot_have_their_visit_finished(self):
        cid = self.book(start=10)
        vid = self.here()
        self.run_to(cid, "start", base=10)
        with self.assertRaises(V.VisitError) as cm:
            V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(45))
        self.assertEqual(str(cm.exception), "This person is in theatre. Finish or cancel the theatre case first.")
        self.assertEqual(self.conn.execute("SELECT status FROM visits WHERE id = ?", (vid,)).fetchone()[0], "in")
        self.step("end", cid, 50)
        self.step("sign_out", cid, 51)
        with self.assertRaises(V.VisitError):
            V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(52))               # out of the operation, still in theatre
        self.step("patient_out", cid, 55)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(120))

    def test_a_cancelled_case_does_not_stop_a_visit_finishing(self):
        cid = self.book(start=10)
        vid = self.here()
        self.step("bring_in", cid, 10)
        T.cancel(self.conn, self.clinic, self.user(), cid, "unwell", now=mins(12))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(15))

    def test_a_booked_case_does_not_stop_a_visit_finishing(self):
        self.book(start=300)
        vid = self.here()
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(15))


class Day(Svc):
    def test_the_day_list_has_each_theatre_with_its_cases_in_time_order(self):
        late = self.book(start=180, procedure="Late one")
        early = self.book(pid=2, surgeon=self.second, start=60, procedure="Early one")
        other_theatre = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=400, procedure="Elsewhere")
        d = T.day(self.conn, self.clinic, DAY, now=mins(0))
        names = {t["theatre"]["name"]: [c["id"] for c in t["cases"]] for t in d["theatres"]}
        self.assertEqual(names, {"Theatre 1": [early, late], "Theatre 2": [other_theatre]})
        self.assertEqual(d["date"], DAY)
        c = d["theatres"][0]["cases"][0]
        self.assertEqual((c["first_name"], c["last_name"], c["surgeon"], c["procedure_name"]), ("Kofi", "Young", "Dr Second", "Early one"))

    def test_other_days_and_other_clinics_are_left_out(self):
        self.book(start=60)
        T.book(self.conn, self.clinic, self.user(), 2, self.t1, "Tomorrow", "elective", self.surgeon, "2026-12-09 09:00", 30, now=mins(0))
        foreign_t = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Elsewhere")
        T.book(self.conn, self.other, self.user("mgr2"), 3, foreign_t, "Theirs", "elective", 2, stamp(mins(60)), 60, now=mins(0))
        d = T.day(self.conn, self.clinic, DAY, now=mins(0))
        self.assertEqual(sum(len(t["cases"]) for t in d["theatres"]), 1)
        self.assertEqual({t["theatre"]["name"] for t in d["theatres"]}, {"Theatre 1", "Theatre 2"})

    def test_a_theatre_out_of_use_with_no_cases_is_not_listed_and_the_date_must_be_exact(self):
        T.set_active(self.conn, self.clinic, self.user("mgr"), self.t2, False)
        self.assertEqual([t["theatre"]["name"] for t in T.day(self.conn, self.clinic, DAY, now=mins(0))["theatres"]], ["Theatre 1"])
        for bad in ("2026-12-8", "tomorrow", " 2026-12-08", "2026-02-30"):
            with self.assertRaises(T.TheatreError, msg=bad):
                T.day(self.conn, self.clinic, bad, now=mins(0))

    def test_a_date_left_out_means_today(self):
        self.book(start=60)
        d = T.day(self.conn, self.clinic, None, now=mins(0))
        self.assertEqual((d["date"], sum(len(t["cases"]) for t in d["theatres"])), (DAY, 1))

    def test_a_booked_case_is_late_when_it_is_over_15_minutes_past_its_time(self):
        cid = self.book(start=60)
        get = lambda n: [c for t in T.day(self.conn, self.clinic, DAY, now=mins(n))["theatres"] for c in t["cases"]][0]["late"]
        self.assertEqual((get(60), get(75), get(76)), (False, False, True))
        T.cancel(self.conn, self.clinic, self.user(), cid, "other", now=mins(77))
        self.assertFalse(get(90))

    def test_the_counts_say_how_many_are_in_each_state(self):
        a = self.book(start=60)
        self.book(pid=2, theatre=self.t2, surgeon=self.second, start=60)
        T.cancel(self.conn, self.clinic, self.user(), a, "other", now=mins(1))
        d = T.day(self.conn, self.clinic, DAY, now=mins(2))
        self.assertEqual((d["counts"]["booked"], d["counts"]["cancelled"], d["counts"]["total"]), (1, 1, 2))

    def test_the_counts_cover_every_state_and_leave_out_other_clinics(self):
        a = self.book(start=60)                                                             # goes all the way to done
        b = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=60)                # only brought in
        c = self.book(start=300)                                                            # stays booked
        d_ = self.book(start=420)                                                           # cancelled
        self.here(1)
        self.here(2)
        self.run_to(a, "patient_out", base=60)
        self.step("bring_in", b, 70)
        T.cancel(self.conn, self.clinic, self.user(), d_, "other", now=mins(80))
        foreign_t = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Elsewhere")
        T.book(self.conn, self.other, self.user("mgr2"), 3, foreign_t, "Theirs", "elective", 2, stamp(mins(500)), 60, now=mins(0))
        counts = T.day(self.conn, self.clinic, DAY, now=mins(130))["counts"]
        self.assertEqual(counts, {"total": 4, "booked": 1, "in_progress": 1, "done": 1, "cancelled": 1})

    def test_the_days_either_side_are_given_for_the_arrows(self):
        d = T.day(self.conn, self.clinic, "2026-12-31", now=mins(0))
        self.assertEqual((d["previous"], d["next"]), ("2026-12-30", "2027-01-01"))
        d = T.day(self.conn, self.clinic, "2026-03-01", now=mins(0))
        self.assertEqual((d["previous"], d["next"]), ("2026-02-28", "2026-03-02"))

    def test_a_theatre_out_of_use_is_still_listed_for_a_day_when_it_has_cases(self):
        a = self.book(start=60, theatre=self.t2)
        T.cancel(self.conn, self.clinic, self.user(), a, "other", now=mins(1))
        T.set_active(self.conn, self.clinic, self.user("mgr"), self.t2, False)
        names = {t["theatre"]["name"]: [c["id"] for c in t["cases"]] for t in T.day(self.conn, self.clinic, DAY, now=mins(2))["theatres"]}
        self.assertEqual(names, {"Theatre 1": [], "Theatre 2": [a]})


class ForPatient(Svc):
    def test_a_persons_cases_come_newest_first_and_only_their_own(self):
        a = self.book(start=60)
        b = self.book(start=300)
        self.book(pid=2, theatre=self.t2, surgeon=self.second, start=60)
        rows = T.for_patient(self.conn, 1, 1)
        self.assertEqual([r["id"] for r in rows], [b, a])
        self.assertEqual((rows[0]["theatre"], rows[0]["surgeon"]), ("Theatre 1", "Dr 1"))
        self.assertEqual(T.for_patient(self.conn, 2, 1), [])


class Report(Svc):
    def done(self, pid, theatre, start, planned, actual, late=0, surgeon=None):
        """A finished case: planned `planned` minutes from `start`, the operation really took `actual`, and began `late` minutes after the planned time."""
        cid = self.book(pid=pid, theatre=theatre, start=start, minutes=planned, surgeon=surgeon)
        self.here(pid, at=start - 5)
        base = start + late
        T.bring_in(self.conn, self.clinic, self.user(), cid, at=stamp(mins(base - 5)), now=mins(base + actual + 30))
        T.sign_in(self.conn, self.clinic, self.user(), cid, at=stamp(mins(base - 4)), now=mins(base + actual + 30))
        T.time_out(self.conn, self.clinic, self.user(), cid, at=stamp(mins(base - 1)), now=mins(base + actual + 30))
        T.start(self.conn, self.clinic, self.user(), cid, at=stamp(mins(base)), now=mins(base + actual + 30))
        T.end(self.conn, self.clinic, self.user(), cid, at=stamp(mins(base + actual)), now=mins(base + actual + 30))
        T.sign_out(self.conn, self.clinic, self.user(), cid, at=stamp(mins(base + actual + 1)), now=mins(base + actual + 30))
        T.patient_out(self.conn, self.clinic, self.user(), cid, at=stamp(mins(base + actual + 2)), now=mins(base + actual + 30))
        V.finish(self.conn, self.clinic, 1, self.conn.execute("SELECT id FROM visits WHERE patient_id = ? AND status = 'in'", (pid,)).fetchone()[0], "home",
                 now=mins(base + actual + 30))
        return cid

    def rep(self, a=DAY, b=DAY):
        return T.report(self.conn, self.clinic, a, b)

    def test_an_empty_range_has_zero_counts_and_no_percentages(self):
        r = self.rep()
        self.assertEqual((r["booked"], r["done"], r["cancelled"], r["open"]), (0, 0, 0, 0))
        self.assertEqual((r["on_time_pct"], r["overrun_pct"], r["operating_minutes"], r["average_minutes"]), (None, None, 0, None))

    def test_counts_by_state_and_reason(self):
        self.done(1, self.t1, 60, 60, 50)
        x = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=300)
        T.cancel(self.conn, self.clinic, self.user(), x, "no_bed", now=mins(1))
        y = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=400)
        T.cancel(self.conn, self.clinic, self.user(), y, "no_bed", now=mins(1))
        z = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=500)
        T.cancel(self.conn, self.clinic, self.user(), z, "unwell", now=mins(1))
        self.book(pid=2, theatre=self.t1, surgeon=self.second, start=700)
        r = self.rep()
        self.assertEqual((r["booked"], r["done"], r["cancelled"], r["open"]), (5, 1, 3, 1))
        self.assertEqual((r["cancel_reasons"]["no_bed"], r["cancel_reasons"]["unwell"], r["cancel_reasons"]["other"]), (2, 1, 0))
        self.assertEqual(set(r["cancel_reasons"]), set(T.CANCEL_REASONS))
        self.assertEqual((r["cancelled_pct"]), 60.0)

    def test_operating_time_averages_and_overruns(self):
        self.done(1, self.t1, 60, 60, 50)               # under the plan
        self.done(2, self.t2, 60, 30, 40, surgeon=self.second)       # over the plan by ten minutes
        r = self.rep()
        self.assertEqual((r["done"], r["operating_minutes"], r["average_minutes"], r["planned_minutes"]), (2, 90, 45, 90))
        self.assertEqual((r["overruns"], r["overrun_pct"]), (1, 50.0))

    def test_taking_exactly_the_planned_time_is_not_an_overrun(self):
        self.done(1, self.t1, 60, 30, 30)
        r = self.rep()
        self.assertEqual((r["done"], r["overruns"], r["overrun_pct"]), (1, 0, 0.0))

    def test_theatres_are_listed_by_name_whichever_has_the_earliest_case(self):
        for first, second in ((self.t1, self.t2), (self.t2, self.t1)):
            self.conn.execute("DELETE FROM theatre_cases")
            self.book(pid=1, theatre=first, start=60)
            self.book(pid=2, theatre=second, surgeon=self.second, start=200)
            self.assertEqual([t["name"] for t in self.rep()["by_theatre"]], ["Theatre 1", "Theatre 2"])

    def test_a_start_within_15_minutes_of_the_plan_is_on_time(self):
        self.done(1, self.t1, 60, 30, 20, late=0)
        self.done(2, self.t2, 60, 30, 20, late=15, surgeon=self.second)
        self.done(1, self.t1, 200, 30, 20, late=16)
        r = self.rep()
        self.assertEqual((r["done"], r["late_starts"], r["on_time_pct"]), (3, 1, round(2 * 100 / 3, 1)))

    def test_each_theatre_has_its_own_count_and_minutes(self):
        self.done(1, self.t1, 60, 60, 50)
        self.done(2, self.t2, 60, 30, 40, surgeon=self.second)
        by = {t["name"]: (t["done"], t["operating_minutes"]) for t in self.rep()["by_theatre"]}
        self.assertEqual(by, {"Theatre 1": (1, 50), "Theatre 2": (1, 40)})

    def test_the_shares_are_of_the_cases_done_and_the_theatres_come_in_name_order(self):
        self.done(2, self.t2, 60, 30, 40, surgeon=self.second, late=20)          # Theatre 2 first in time: late and over its plan
        self.done(1, self.t1, 200, 60, 50)                                       # Theatre 1 later: on time and under its plan
        x = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=600)
        T.cancel(self.conn, self.clinic, self.user(), x, "other", now=mins(1))
        self.book(pid=2, theatre=self.t1, surgeon=self.second, start=700)        # still open
        r = self.rep()
        self.assertEqual((r["booked"], r["done"], r["cancelled"], r["open"]), (4, 2, 1, 1))
        self.assertEqual((r["late_starts"], r["on_time_pct"], r["overruns"], r["overrun_pct"], r["average_minutes"]), (1, 50.0, 1, 50.0, 45.0))
        self.assertEqual([(t["name"], t["booked"], t["done"], t["operating_minutes"]) for t in r["by_theatre"]], [("Theatre 1", 2, 1, 50), ("Theatre 2", 2, 1, 40)])

    def test_by_priority(self):
        self.book(priority="urgent", start=60)
        self.book(pid=2, surgeon=self.second, priority="emergency", start=60, theatre=self.t2)
        self.assertEqual(self.rep()["by_priority"], {"elective": 0, "urgent": 1, "emergency": 1})

    def test_cases_are_counted_by_the_day_they_were_planned_for_and_both_ends_count(self):
        self.book(start=60)
        T.book(self.conn, self.clinic, self.user(), 2, self.t1, "X", "elective", self.surgeon, "2026-12-09 09:00", 30, now=mins(0))
        T.book(self.conn, self.clinic, self.user(), 2, self.t1, "X", "elective", self.surgeon, "2026-12-10 09:00", 30, now=mins(0))
        self.assertEqual(self.rep("2026-12-08", "2026-12-09")["booked"], 2)
        self.assertEqual(self.rep("2026-12-09", "2026-12-09")["booked"], 1)
        self.assertEqual(self.rep("2026-12-11", "2026-12-12")["booked"], 0)

    def test_another_clinic_is_left_out(self):
        foreign_t = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Elsewhere")
        T.book(self.conn, self.other, self.user("mgr2"), 3, foreign_t, "Theirs", "elective", 2, stamp(mins(60)), 60, now=mins(0))
        self.assertEqual(self.rep()["booked"], 0)

    def test_the_dates_must_be_exact_in_order_and_at_most_a_year(self):
        for a, b in (("2026-12-8", DAY), (DAY, "2026-1-5"), (" " + DAY, DAY), ("x", DAY), (None, DAY), ("2026-02-30", DAY)):
            with self.assertRaises(T.TheatreError, msg=(a, b)):
                self.rep(a, b)
        with self.assertRaises(T.TheatreError):
            self.rep("2026-12-09", "2026-12-08")
        with self.assertRaises(T.TheatreError):
            self.rep("2025-12-07", "2026-12-08")                       # 367 days
        self.rep("2025-12-08", "2026-12-08")                           # 366 days


class DatabaseRules(Svc):
    def refuses(self, sql, args):
        """The database itself must say no, with a constraint error (not a mistake in the test's own call)."""
        with self.assertRaises(Exception) as cm:
            self.conn.execute(sql, args)
        self.conn.rollback()
        self.assertTrue(any(w in str(cm.exception).lower() for w in ("constraint", "violates", "unique")), str(cm.exception))

    def ins(self, **over):
        v = {"patient_id": 1, "theatre_id": self.t1, "procedure_name": "X", "priority": "elective", "surgeon_provider_id": 1,
             "planned_start": "2026-12-08 11:00", "planned_minutes": 30, "planned_end": "2026-12-08 11:30", "status": "booked"}
        v.update(over)
        cols = ", ".join(["clinic_id"] + list(v))
        return f"INSERT INTO theatre_cases({cols}) VALUES (1, {', '.join('?' for _ in v)})", tuple(v.values())

    def test_the_database_refuses_a_bad_status_priority_or_length(self):
        for bad in ({"status": "lost"}, {"priority": "whenever"}, {"planned_minutes": 4}, {"planned_minutes": 721}, {"procedure_name": ""}):
            self.refuses(*self.ins(**bad))
        self.conn.execute(*self.ins())

    def test_the_database_refuses_an_end_that_is_not_after_the_start(self):
        self.refuses(*self.ins(planned_end="2026-12-08 11:00"))
        self.refuses(*self.ins(planned_end="2026-12-08 10:00"))

    def test_the_database_refuses_a_bad_cancel_reason_and_a_cancelled_case_without_one(self):
        self.refuses(*self.ins(status="cancelled"))
        self.refuses(*self.ins(status="cancelled", cancel_reason="because", cancelled_at="2026-12-08 10:00"))
        self.refuses(*self.ins(cancel_reason="other"))
        self.conn.execute(*self.ins(status="cancelled", cancel_reason="other", cancelled_at="2026-12-08 10:00"))

    def test_the_database_refuses_a_second_person_in_the_same_theatre_or_the_same_person_in_two(self):
        live = dict(status="in_theatre", patient_in_at="2026-12-08 11:00")
        self.conn.execute(*self.ins(**live))
        self.conn.commit()
        self.refuses(*self.ins(patient_id=2, **live))                         # same theatre
        self.refuses(*self.ins(theatre_id=self.t2, **live))                   # same person, other theatre
        self.conn.execute(*self.ins(patient_id=2, theatre_id=self.t2, **live))

    def test_the_database_refuses_a_step_time_without_the_step_before_it(self):
        self.refuses(*self.ins(started_at="2026-12-08 11:00"))
        self.refuses(*self.ins(status="in_theatre", patient_in_at="2026-12-08 11:00", ended_at="2026-12-08 11:30"))
        self.refuses(*self.ins(status="in_theatre", patient_in_at="2026-12-08 11:00", time_out_at="2026-12-08 11:05"))

    def test_the_database_refuses_a_sign_out_before_the_operation_has_ended(self):
        ops = dict(patient_in_at="2026-12-08 11:00", signed_in_at="2026-12-08 11:01", time_out_at="2026-12-08 11:02", started_at="2026-12-08 11:03")
        self.refuses(*self.ins(status="operating", signed_out_at="2026-12-08 11:20", **ops))
        self.conn.execute(*self.ins(status="operating", **ops))

    def test_a_finished_operation_still_holds_its_theatre_and_its_person(self):
        fin = dict(status="finished", patient_in_at="2026-12-08 11:00", signed_in_at="2026-12-08 11:01", time_out_at="2026-12-08 11:02",
                   started_at="2026-12-08 11:03", ended_at="2026-12-08 11:20")
        self.conn.execute(*self.ins(**fin))
        self.conn.commit()
        self.refuses(*self.ins(patient_id=2, status="in_theatre", patient_in_at="2026-12-08 11:30"))                 # same theatre
        self.refuses(*self.ins(theatre_id=self.t2, status="in_theatre", patient_in_at="2026-12-08 11:30"))           # same person

    def test_a_status_must_match_its_times(self):
        self.refuses(*self.ins(status="in_theatre"))                                          # in theatre but no time in
        self.refuses(*self.ins(status="booked", patient_in_at="2026-12-08 11:00"))             # booked but already in
        self.refuses(*self.ins(status="done", patient_in_at="2026-12-08 11:00"))               # done with no out time


class Privacy(Svc):
    def test_the_tables_are_registered_for_the_record_copy_and_checks(self):
        self.assertIn("theatre_cases", privacy.DIRECT)
        self.assertIn("theatres", privacy.NOT_RECORDS)

    def test_the_full_record_copy_has_the_persons_cases_and_no_one_elses(self):
        a = self.book()
        self.book(pid=2, theatre=self.t2, surgeon=self.second)
        self.assertEqual([r["id"] for r in privacy.record_data(self.conn, 1, 1)["theatre_cases"]], [a])
        self.assertEqual(len(privacy.record_data(self.conn, 1, 2)["theatre_cases"]), 1)

    def test_a_merge_moves_the_cases_to_the_record_kept(self):
        a = self.book(pid=2, surgeon=self.second)
        T.cancel(self.conn, self.clinic, self.user(), a, "other", now=mins(1))
        merge.merge(self.conn, self.clinic, 1, 1, 2, True)
        self.assertEqual(self.case(a)["patient_id"], 1)

    def test_two_records_that_are_both_in_theatre_cannot_be_merged_yet(self):
        a = self.book(pid=1, start=10)
        b = self.book(pid=2, surgeon=self.second, theatre=self.t2, start=10)
        self.here(1)
        self.here(2)
        self.step("bring_in", a, 10)
        self.step("bring_in", b, 10)
        self.conn.commit()
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, 1, 1, 2, True)
        self.assertEqual(str(cm.exception), "Both records have a case in theatre now. Wait until the cases are done, then merge.")
        self.assertEqual((self.case(a)["patient_id"], self.case(b)["patient_id"]), (1, 2))
        self.assertEqual(self.conn.execute("SELECT status FROM patients WHERE id = 2").fetchone()["status"], "active")

    def test_a_person_with_an_open_case_cannot_be_anonymised_yet(self):
        a = self.book()
        why = "A theatre case is still open (not yet done or cancelled). Finish or cancel it first."
        self.assertIn(why, privacy.anonymise_check(self.conn, self.clinic, 1))
        T.cancel(self.conn, self.clinic, self.user(), a, "other", now=mins(1))
        self.assertNotIn(why, privacy.anonymise_check(self.conn, self.clinic, 1))

    def test_anonymising_keeps_the_cases_for_the_record(self):
        a = self.book(procedure="Hernia repair")
        T.cancel(self.conn, self.clinic, self.user(), a, "other", now=mins(1))
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.assertEqual((self.case(a)["procedure_name"], self.case(a)["status"]), ("Hernia repair", "cancelled"))


class Pages(Svc):
    """Through the screens. These use the clinic's real clock, so times are made relative to now."""

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def now(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)

    def future(self, minutes=120):
        return (self.now() + datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")

    def booked(self, minutes=120, **kw):
        cid = T.book(self.conn, self.clinic, self.user(), kw.pop("pid", 1), kw.pop("theatre", self.t1), kw.pop("procedure", "Appendicectomy"), "elective",
                     kw.pop("surgeon", self.surgeon), (self.now() + datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M"), kw.pop("length", 60),
                     now=self.now())
        self.conn.commit()
        return cid

    def form(self, **over):
        f = {"theatre_id": str(self.t1), "procedure": "Appendicectomy", "priority": "elective", "surgeon_id": str(self.surgeon), "anaesthetist_id": "",
             "start": self.future(), "minutes": "60"}
        f.update(over)
        return f

    def test_a_dentist_books_a_case_from_the_persons_page_and_it_shows_on_the_day_list(self):
        dent = self.login("dent")
        self.post(dent, "/theatre/patient/1/book", self.form(procedure="Hernia repair"))
        row = self.sql("SELECT * FROM theatre_cases")[0]
        self.assertEqual((row["procedure_name"], row["theatre_id"], row["status"], row["patient_id"]), ("Hernia repair", self.t1, "booked", 1))
        day = row["planned_start"][:10]
        page = self.page(dent, f"/theatre?date={day}")
        for word in ("Ama Mensah", "Hernia repair", "Theatre 1"):
            self.assertIn(word, page)
        self.assertIn("Hernia repair", self.page(dent, "/theatre/patient/1"))

    def test_a_refused_booking_shows_its_reason_and_stores_nothing(self):
        dent = self.login("dent")
        r = self.post(dent, "/theatre/patient/1/book", self.form(procedure=""), follow_redirects=True)
        self.assertIn("Give the procedure.", r.get_data(as_text=True))
        r = self.post(dent, "/theatre/patient/1/book", self.form(minutes="abc"), follow_redirects=True)
        self.assertIn("Give the planned length as a whole number of minutes, from 5 to 720.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM theatre_cases")[0]["n"], 0)

    def test_odd_or_huge_numbers_are_refused_and_never_crash(self):
        dent = self.login("dent")
        for odd in ("²", "٣", "9" * 40, "1.5", "-1", " ", "١٢"):
            for field in ("minutes", "theatre_id", "surgeon_id", "anaesthetist_id"):
                if odd == " " and field == "anaesthetist_id":
                    continue                                                  # blank means no anaesthetist
                r = self.post(dent, "/theatre/patient/1/book", self.form(**{field: odd}), follow_redirects=True)
                self.assertEqual(r.status_code, 200, (field, odd))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM theatre_cases")[0]["n"], 0)

    def test_the_whole_path_through_the_pages(self):
        dent = self.login("dent")
        cid = self.booked(minutes=0)
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=self.now() - datetime.timedelta(minutes=30))
        self.conn.commit()
        for path in ("bring-in", "sign-in", "time-out", "start", "end", "sign-out", "out"):
            self.post(dent, f"/theatre/case/{cid}/{path}", {})
        self.assertEqual(self.sql("SELECT status FROM theatre_cases")[0]["status"], "done")

    def test_a_refused_step_shows_its_reason(self):
        dent = self.login("dent")
        cid = self.booked()
        r = self.post(dent, f"/theatre/case/{cid}/sign-in", {}, follow_redirects=True)
        self.assertIn("Bring the person into the theatre first.", r.get_data(as_text=True))

    def test_cancel_and_move_through_the_pages(self):
        dent = self.login("dent")
        cid = self.booked()
        self.post(dent, f"/theatre/case/{cid}/move", {"theatre_id": str(self.t2), "start": self.future(300), "minutes": "45"})
        row = self.sql("SELECT * FROM theatre_cases")[0]
        self.assertEqual((row["theatre_id"], row["planned_minutes"]), (self.t2, 45))
        self.post(dent, f"/theatre/case/{cid}/cancel", {"reason": "no_bed"})
        self.assertEqual(self.sql("SELECT status, cancel_reason FROM theatre_cases")[0]["cancel_reason"], "no_bed")

    def test_only_a_manager_sets_up_theatres(self):
        dent = self.login("dent")
        self.assertEqual(dent.get("/theatre/setup").status_code, 403)
        self.assertEqual(self.post(dent, "/theatre/setup/add", {"name": "New"}).status_code, 403)
        mgr = self.login("mgr")
        self.post(mgr, "/theatre/setup/add", {"name": "Theatre 3"})
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM theatres WHERE clinic_id = 1")[0]["n"], 3)
        self.assertIn("Theatre 3", self.page(mgr, "/theatre/setup"))
        self.post(mgr, f"/theatre/setup/{self.t1}/rename", {"name": "Main"})
        self.assertEqual(self.sql("SELECT name FROM theatres WHERE id = ?", self.t1)[0]["name"], "Main")
        self.post(mgr, f"/theatre/setup/{self.t2}/active", {"active": "0"})
        self.assertEqual(self.sql("SELECT active FROM theatres WHERE id = ?", self.t2)[0]["active"], 0)

    def test_the_report_page_shows_figures_and_refuses_bad_dates_politely(self):
        dent = self.login("dent")
        self.assertIn("Theatre report", self.page(dent, f"/theatre/report?start={DAY}&end={DAY}"))
        r = dent.get("/theatre/report?start=2026-12-8&end=2026-12-08", follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Give both dates as 2026-12-31.", r.get_data(as_text=True))
        self.assertEqual(dent.get("/theatre/report").status_code, 200)

    def test_front_desk_cannot_open_or_use_the_theatre_pages(self):
        cid = self.booked()
        desk = self.login("desk")
        for path in ("/theatre", "/theatre/setup", "/theatre/report", "/theatre/patient/1"):
            self.assertEqual(desk.get(path).status_code, 403, path)
        for path in ("/theatre/patient/1/book", f"/theatre/case/{cid}/bring-in", f"/theatre/case/{cid}/cancel", "/theatre/setup/add"):
            self.assertEqual(self.post(desk, path, {}).status_code, 403, path)

    def test_another_clinics_case_and_person_give_a_404(self):
        foreign_t = T.add_theatre(self.conn, self.other, self.user("mgr2"), "Elsewhere")
        fc = T.book(self.conn, self.other, self.user("mgr2"), 3, foreign_t, "X", "elective", 2, (self.now() + datetime.timedelta(minutes=120)).strftime("%Y-%m-%d %H:%M"), 30,
                    now=self.now())
        self.conn.commit()
        dent = self.login("dent")
        self.assertEqual(dent.get("/theatre/patient/3").status_code, 404)
        self.assertEqual(self.post(dent, f"/theatre/case/{fc}/cancel", {"reason": "other"}).status_code, 404)
        self.assertEqual(self.post(dent, f"/theatre/case/{fc}/bring-in", {}).status_code, 404)

    def test_the_menu_and_the_persons_page_link_to_theatre_for_clinical_staff_only(self):
        self.assertIn('href="/theatre"', self.page(self.login("dent"), "/"))
        self.assertNotIn('href="/theatre"', self.page(self.login("desk"), "/"))
        self.assertIn("/theatre/patient/1", self.page(self.login("dent"), "/patients/1"))
        self.assertNotIn("/theatre/patient/1", self.page(self.login("desk"), "/patients/1"))

    def test_the_audit_for_a_cancel_holds_the_reason_code_and_no_typed_words(self):
        cid = self.booked()
        T.cancel(self.conn, self.clinic, self.user(), cid, "no_bed", now=self.now())
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'theatre.cancel'")[0]["detail"], "no_bed")

    def test_the_moving_and_set_up_buttons_are_kept_to_the_right_roles(self):
        cid = self.booked()
        desk, dent = self.login("desk"), self.login("dent")
        self.assertEqual(self.post(desk, f"/theatre/case/{cid}/move", {"theatre_id": str(self.t2), "start": self.future(300), "minutes": "45"}).status_code, 403)
        for path in (f"/theatre/setup/{self.t1}/rename", f"/theatre/setup/{self.t1}/active"):
            self.assertEqual(self.post(dent, path, {"name": "X", "active": "0"}).status_code, 403, path)
            self.assertEqual(self.post(desk, path, {"name": "X", "active": "0"}).status_code, 403, path)
        row = self.sql("SELECT theatre_id, planned_minutes FROM theatre_cases")[0]
        self.assertEqual((row["theatre_id"], row["planned_minutes"]), (self.t1, 60))
        self.assertEqual(self.sql("SELECT name, active FROM theatres WHERE id = ?", self.t1)[0]["active"], 1)

    def test_a_missing_theatre_or_step_gives_a_404(self):
        mgr = self.login("mgr")
        cid = self.booked()
        self.assertEqual(self.post(mgr, "/theatre/setup/99999/rename", {"name": "X"}).status_code, 404)
        self.assertEqual(self.post(mgr, "/theatre/setup/99999/active", {"active": "0"}).status_code, 404)
        self.assertEqual(self.post(self.login("dent"), f"/theatre/case/{cid}/dance", {}).status_code, 404)

    def test_booking_goes_back_to_the_persons_theatre_page(self):
        r = self.post(self.login("dent"), "/theatre/patient/1/book", self.form())
        self.assertTrue(r.headers["Location"].endswith("/theatre/patient/1"), r.headers["Location"])

    def test_back_links_stay_on_this_site(self):
        dent = self.login("dent")
        cid = self.booked()
        r = self.post(dent, f"/theatre/case/{cid}/cancel", {"reason": "other", "back": "https://evil.example/steal"})
        self.assertNotIn("evil.example", r.headers["Location"])
        cid = self.booked(minutes=300)
        r = self.post(dent, f"/theatre/case/{cid}/cancel", {"reason": "other", "back": "/theatre/report"})
        self.assertTrue(r.headers["Location"].endswith("/theatre/report"), r.headers["Location"])

    def test_a_bad_day_in_the_address_shows_today_and_never_crashes(self):
        dent = self.login("dent")
        for odd in ("nonsense", "2026-13-45", "2026-12-8", ""):
            self.assertEqual(dent.get(f"/theatre?date={odd}").status_code, 200, odd)

    def test_the_report_uses_both_dates_typed(self):
        page = self.page(self.login("dent"), "/theatre/report?start=2026-12-01&end=2026-12-31")
        self.assertIn("2026-12-01", page)
        self.assertIn("2026-12-31", page)

    def test_a_move_with_no_length_typed_is_refused_and_changes_nothing(self):
        dent = self.login("dent")
        cid = self.booked()
        r = self.post(dent, f"/theatre/case/{cid}/move", {"theatre_id": str(self.t2), "start": self.future(300), "minutes": ""}, follow_redirects=True)
        self.assertIn("Give the planned length as a whole number of minutes, from 5 to 720.", r.get_data(as_text=True))
        row = self.sql("SELECT theatre_id, planned_minutes FROM theatre_cases")[0]
        self.assertEqual((row["theatre_id"], row["planned_minutes"]), (self.t1, 60))

    def test_a_time_typed_on_a_step_button_is_used(self):
        dent = self.login("dent")
        cid = self.booked(minutes=0)
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=self.now() - datetime.timedelta(minutes=30))
        self.conn.commit()
        typed = (self.now() - datetime.timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M")
        self.post(dent, f"/theatre/case/{cid}/bring-in", {"at": typed})
        self.assertEqual(self.sql("SELECT patient_in_at FROM theatre_cases")[0]["patient_in_at"], typed.replace("T", " "))

    def test_huge_whole_numbers_in_a_form_do_not_crash(self):
        dent = self.login("dent")
        for field in ("minutes", "theatre_id", "surgeon_id", "anaesthetist_id"):
            for big in ("9" * 19, "9" * 25, "9" * 4400):
                r = self.post(dent, "/theatre/patient/1/book", self.form(**{field: big}), follow_redirects=True)
                self.assertEqual(r.status_code, 200, (field, len(big)))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM theatre_cases")[0]["n"], 0)

    def test_words_typed_are_shown_as_plain_text(self):
        dent = self.login("dent")
        cid = self.booked(procedure="<b>Bold</b> repair")
        page = self.page(dent, f"/theatre?date={self.sql('SELECT planned_start FROM theatre_cases')[0]['planned_start'][:10]}")
        self.assertNotIn("<b>Bold</b>", page)
        self.assertIn("&lt;b&gt;Bold&lt;/b&gt; repair", page)


if __name__ == "__main__":
    unittest.main()
