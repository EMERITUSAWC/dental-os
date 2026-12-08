"""v0.80: visit types. An outpatient visit, a day case, an inpatient stay and an emergency visit, each with its own rules.
The rules are tested on their own (service level) and then through the pages."""
import datetime
import unittest

from tests.test_v04 import Base
from dental_os.services import audit, merge, privacy, visits as V

NOW = datetime.datetime(2026, 12, 8, 10, 0)
TODAY = "2026-12-08"


def at(hhmm, day=TODAY):
    return f"{day} {hhmm}"


class Service(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def row(self, vid):
        return self.conn.execute("SELECT * FROM visits WHERE id = ?", (vid,)).fetchone()

    def count(self, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM visits WHERE {where}").fetchone()[0]

    def plan(self, pid=1, kind="outpatient", when=None, **kw):
        return V.plan(self.conn, self.clinic, 1, pid, kind, when if when is not None else at("14:00"), now=NOW, **kw)

    def arrive(self, pid=1, kind="outpatient", **kw):
        return V.arrive(self.conn, self.clinic, 1, pid, kind, now=NOW, **kw)

    def finish(self, vid, disposition="home", **kw):
        return V.finish(self.conn, self.clinic, 1, vid, disposition, now=NOW + datetime.timedelta(hours=kw.pop("hours", 1)), **kw)

    def appointment(self, pid=1, clinic=1):
        return self.conn.execute("INSERT INTO appointments(clinic_id, patient_id, status) VALUES (?, ?, 'unscheduled')", (clinic, pid)).lastrowid

    def refused(self, fn, *a, **kw):
        before = self.count()
        with self.assertRaises(V.VisitError) as cm:
            fn(*a, **kw)
        self.assertEqual(self.count(), before, "a refused request must store nothing")
        return str(cm.exception)


class Planning(Service):
    def test_a_planned_visit_is_stored_with_its_type(self):
        vid = self.plan(kind="day_case", reason="Wisdom tooth removal", location="Theatre 1", provider_id=1)
        r = self.row(vid)
        self.assertEqual((r["visit_type"], r["status"], r["planned_for"], r["reason"], r["location"], r["provider_id"]),
                         ("day_case", "planned", at("14:00"), "Wisdom tooth removal", "Theatre 1", 1))
        self.assertIsNone(r["arrived_at"])

    def test_all_four_types_exist_and_only_those(self):
        self.assertEqual(set(V.TYPES), {"outpatient", "day_case", "inpatient", "emergency"})
        self.refused(self.plan, kind="telehealth")

    def test_an_emergency_cannot_be_planned(self):
        self.assertIn("emergency", self.refused(self.plan, kind="emergency").lower())

    def test_a_planned_time_must_be_a_real_time_and_not_in_a_past_day(self):
        self.refused(self.plan, when="tomorrow")
        self.refused(self.plan, when=at("14:00", "2026-12-07"))
        self.refused(self.plan, when="")
        self.assertTrue(self.plan(when=at("08:00")))        # earlier today is still today

    def test_text_fields_are_kept_short(self):
        self.refused(self.plan, reason="x" * 201)
        self.refused(self.plan, location="x" * 61)

    def test_the_dentist_must_belong_to_this_clinic(self):
        self.refused(self.plan, provider_id=2)
        self.refused(self.plan, provider_id=999)

    def test_the_patient_must_belong_to_this_clinic_and_not_be_archived(self):
        self.refused(self.plan, pid=3)
        self.refused(self.plan, pid=999)
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 1")
        self.assertIn("archived", self.refused(self.plan, pid=1))

    def test_an_appointment_can_be_linked_once(self):
        a = self.appointment()
        first = self.plan(appointment_id=a)
        self.assertEqual(self.row(first)["appointment_id"], a)
        self.assertIn("already", self.refused(self.plan, appointment_id=a))
        V.cancel(self.conn, self.clinic, 1, first, "Patient called to cancel", now=NOW)
        self.assertTrue(self.plan(appointment_id=a))        # free again once the first was cancelled

    def test_an_appointment_of_someone_else_cannot_be_linked(self):
        self.refused(self.plan, pid=1, appointment_id=self.appointment(pid=2))
        self.refused(self.plan, pid=1, appointment_id=self.appointment(pid=3, clinic=2))
        self.refused(self.plan, pid=1, appointment_id=99999)


class Arriving(Service):
    def test_a_walk_in_is_here_now(self):
        vid = self.arrive(kind="outpatient", reason="Toothache")
        r = self.row(vid)
        self.assertEqual((r["status"], r["arrived_at"], r["visit_type"]), ("in", at("10:00"), "outpatient"))

    def test_a_planned_visit_arrives(self):
        vid = self.plan(kind="inpatient")
        self.assertEqual(self.arrive(kind="inpatient", visit_id=vid), vid)
        r = self.row(vid)
        self.assertEqual((r["status"], r["arrived_at"], r["planned_for"]), ("in", at("10:00"), at("14:00")))

    def test_the_planned_visit_must_be_this_patients_and_this_clinics_and_still_planned(self):
        vid = self.plan(pid=1)
        self.refused(self.arrive, pid=2, kind="outpatient", visit_id=vid)
        self.refused(self.arrive, pid=1, kind="inpatient", visit_id=vid)          # the wrong type
        self.refused(self.arrive, pid=1, kind="outpatient", visit_id=99999)
        self.arrive(pid=1, kind="outpatient", visit_id=vid)
        self.refused(self.arrive, pid=1, kind="outpatient", visit_id=vid)          # already here
        gone = self.plan(pid=1, kind="day_case")
        V.cancel(self.conn, self.clinic, 1, gone, "Cancelled by the patient", now=NOW)
        self.refused(self.arrive, pid=1, kind="day_case", visit_id=gone)

    def test_an_emergency_needs_a_triage_level_from_one_to_five(self):
        self.refused(self.arrive, kind="emergency")
        self.refused(self.arrive, kind="emergency", triage_level=0)
        self.refused(self.arrive, kind="emergency", triage_level=6)
        self.refused(self.arrive, kind="emergency", triage_level="urgent")
        vid = self.arrive(kind="emergency", triage_level=2, reason="Facial swelling")
        self.assertEqual(self.row(vid)["triage_level"], 2)
        self.assertEqual(sorted(V.TRIAGE), [1, 2, 3, 4, 5])

    def test_triage_belongs_to_emergencies_only(self):
        self.refused(self.arrive, kind="outpatient", triage_level=3)

    def test_one_open_visit_of_each_type_at_a_time(self):
        self.arrive(kind="inpatient")
        self.assertIn("already", self.refused(self.arrive, kind="inpatient"))
        self.arrive(kind="emergency", triage_level=3)                # a different type is allowed
        self.arrive(kind="outpatient")
        self.arrive(pid=2, kind="inpatient")                         # and so is another person

    def test_a_planned_visit_does_not_block_an_arrival(self):
        self.plan(kind="inpatient")
        self.assertTrue(self.arrive(kind="inpatient"))

    def test_an_arrival_through_a_planned_visit_also_respects_the_one_open_rule(self):
        self.arrive(kind="inpatient")
        later = self.plan(kind="inpatient", when=at("18:00"))
        self.refused(self.arrive, kind="inpatient", visit_id=later)
        self.assertEqual(self.row(later)["status"], "planned")

    def test_an_arrival_may_be_linked_to_an_appointment(self):
        a = self.appointment()
        vid = self.arrive(kind="outpatient", appointment_id=a)
        self.assertEqual(self.row(vid)["appointment_id"], a)

    def test_an_archived_patient_cannot_arrive(self):
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 1")
        self.refused(self.arrive, kind="outpatient")


class Finishing(Service):
    def test_an_outpatient_visit_is_finished_with_a_reason_for_leaving(self):
        vid = self.arrive(kind="outpatient")
        self.finish(vid, "referred", note="To the maxillofacial unit")
        r = self.row(vid)
        self.assertEqual((r["status"], r["disposition"], r["ended_at"], r["note"]), ("finished", "referred", at("11:00"), "To the maxillofacial unit"))

    def test_only_a_visit_that_is_here_can_be_finished(self):
        planned = self.plan()
        self.refused(self.finish, planned)
        done = self.arrive(kind="outpatient")
        self.finish(done)
        self.refused(self.finish, done)                           # not twice
        self.refused(self.finish, 99999)

    def test_each_type_takes_its_own_reasons_for_leaving(self):
        for kind, bad, extra in (("outpatient", "died", {}), ("day_case", "referred", {}), ("inpatient", "left_without_being_seen", {}),
                                 ("emergency", "left_early", {"triage_level": 4})):
            vid = self.arrive(kind=kind, **extra)
            self.refused(self.finish, vid, bad)
            self.refused(self.finish, vid, "")
            self.refused(self.finish, vid, "nonsense")
            self.finish(vid, "home")

    def test_a_person_who_leaves_unseen_is_an_emergency_outcome(self):
        vid = self.arrive(kind="emergency", triage_level=5)
        self.finish(vid, "left_without_being_seen")
        self.assertEqual(self.row(vid)["status"], "finished")

    def test_admitted_comes_only_through_the_admit_step(self):
        vid = self.arrive(kind="emergency", triage_level=1)
        self.refused(self.finish, vid, "admitted")
        self.assertEqual(self.row(vid)["status"], "in")

    def test_a_visit_cannot_end_before_it_began_or_in_the_future(self):
        vid = self.arrive(kind="outpatient")
        self.refused(V.finish, self.conn, self.clinic, 1, vid, "home", at=at("09:00"), now=NOW)
        self.refused(V.finish, self.conn, self.clinic, 1, vid, "home", at=at("11:00"), now=NOW)
        self.refused(V.finish, self.conn, self.clinic, 1, vid, "home", at="soon", now=NOW)
        V.finish(self.conn, self.clinic, 1, vid, "home", at=at("10:00"), now=NOW)       # the same minute is fine
        self.assertEqual(self.row(vid)["ended_at"], at("10:00"))

    def test_a_day_case_goes_home_the_same_day(self):
        vid = self.arrive(kind="day_case")
        self.refused(V.finish, self.conn, self.clinic, 1, vid, "home", now=NOW + datetime.timedelta(days=1))
        self.assertEqual(self.row(vid)["status"], "in")
        self.finish(vid, "home", hours=8)
        self.assertEqual(self.row(vid)["status"], "finished")

    def test_an_inpatient_may_stay_for_days(self):
        vid = self.arrive(kind="inpatient")
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW + datetime.timedelta(days=4))
        self.assertEqual(self.row(vid)["ended_at"], "2026-12-12 10:00")

    def test_leaving_clears_the_way_for_the_next_stay(self):
        vid = self.arrive(kind="inpatient")
        self.finish(vid)
        self.assertTrue(self.arrive(kind="inpatient"))


class AdmittingFromEmergency(Service):
    def test_an_emergency_visit_becomes_an_inpatient_stay(self):
        ed = self.arrive(kind="emergency", triage_level=2, reason="Fractured jaw")
        stay = V.admit_from_emergency(self.conn, self.clinic, 1, ed, location="Ward B", provider_id=1, now=NOW + datetime.timedelta(hours=2))
        e, s = self.row(ed), self.row(stay)
        self.assertEqual((e["status"], e["disposition"], e["ended_at"]), ("finished", "admitted", at("12:00")))
        self.assertEqual((s["visit_type"], s["status"], s["arrived_at"], s["from_visit_id"], s["location"], s["provider_id"], s["patient_id"]),
                         ("inpatient", "in", at("12:00"), ed, "Ward B", 1, 1))
        self.assertEqual(s["reason"], "Fractured jaw")                      # carried over unless a new one is given

    def test_a_new_reason_replaces_the_carried_one(self):
        ed = self.arrive(kind="emergency", triage_level=2, reason="Fractured jaw")
        stay = V.admit_from_emergency(self.conn, self.clinic, 1, ed, reason="Jaw surgery", now=NOW)
        self.assertEqual(self.row(stay)["reason"], "Jaw surgery")

    def test_it_changes_nothing_when_the_patient_already_has_a_stay(self):
        self.arrive(kind="inpatient")
        ed = self.arrive(kind="emergency", triage_level=2)
        before = self.count()
        with self.assertRaises(V.VisitError):
            V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=NOW)
        self.assertEqual(self.count(), before)
        self.assertEqual(self.row(ed)["status"], "in")

    def test_only_an_emergency_that_is_here_can_be_admitted(self):
        out = self.arrive(kind="outpatient")
        with self.assertRaises(V.VisitError):
            V.admit_from_emergency(self.conn, self.clinic, 1, out, now=NOW)
        done = self.arrive(kind="emergency", triage_level=3)
        self.finish(done)
        with self.assertRaises(V.VisitError):
            V.admit_from_emergency(self.conn, self.clinic, 1, done, now=NOW)
        with self.assertRaises(V.VisitError):
            V.admit_from_emergency(self.conn, self.clinic, 1, 99999, now=NOW)


class CancellingAndNoShows(Service):
    def test_a_planned_visit_can_be_cancelled_with_a_reason(self):
        vid = self.plan()
        V.cancel(self.conn, self.clinic, 1, vid, "Patient called to cancel", now=NOW)
        r = self.row(vid)
        self.assertEqual((r["status"], r["note"]), ("cancelled", "Patient called to cancel"))

    def test_a_cancellation_needs_a_reason(self):
        vid = self.plan()
        with self.assertRaises(V.VisitError):
            V.cancel(self.conn, self.clinic, 1, vid, "  ", now=NOW)
        self.assertEqual(self.row(vid)["status"], "planned")

    def test_a_visit_that_is_here_or_over_cannot_be_cancelled_or_marked_missed(self):
        here = self.arrive(kind="outpatient")
        for fn in (lambda v: V.cancel(self.conn, self.clinic, 1, v, "x", now=NOW), lambda v: V.no_show(self.conn, self.clinic, 1, v, now=NOW)):
            with self.assertRaises(V.VisitError):
                fn(here)
        self.assertEqual(self.row(here)["status"], "in")

    def test_a_missed_visit_is_marked_and_cannot_be_reopened(self):
        vid = self.plan()
        V.no_show(self.conn, self.clinic, 1, vid, now=NOW)
        self.assertEqual(self.row(vid)["status"], "no_show")
        with self.assertRaises(V.VisitError):
            self.arrive(kind="outpatient", visit_id=vid)
        with self.assertRaises(V.VisitError):
            V.cancel(self.conn, self.clinic, 1, vid, "x", now=NOW)

    def test_another_clinics_visit_is_not_found(self):
        vid = self.plan()
        other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        for fn in (lambda: V.cancel(self.conn, other, 5, vid, "x", now=NOW), lambda: V.no_show(self.conn, other, 5, vid, now=NOW),
                   lambda: V.finish(self.conn, other, 5, vid, "home", now=NOW), lambda: V.arrive(self.conn, other, 5, 3, "outpatient", visit_id=vid, now=NOW)):
            with self.assertRaises(V.VisitError):
                fn()
        self.assertEqual(self.row(vid)["status"], "planned")
        self.assertIsNone(V.get(self.conn, 2, vid))


class Boards(Service):
    def test_the_emergency_list_puts_the_sickest_first_then_the_longest_wait(self):
        a = V.arrive(self.conn, self.clinic, 1, 1, "emergency", triage_level=4, now=NOW)
        b = V.arrive(self.conn, self.clinic, 1, 2, "emergency", triage_level=2, now=NOW + datetime.timedelta(minutes=30))
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Esi', 'Owusu', '+233201112299')")
        c = V.arrive(self.conn, self.clinic, 1, 4, "emergency", triage_level=2, now=NOW + datetime.timedelta(minutes=10))
        board = V.board(self.conn, self.clinic, now=NOW + datetime.timedelta(hours=1))
        self.assertEqual([r["id"] for r in board["emergency"]], [c, b, a])
        self.assertEqual(board["emergency"][0]["waiting_min"], 50)

    def test_the_stay_list_shows_the_days_so_far(self):
        vid = self.arrive(kind="inpatient", location="Ward A")
        board = V.board(self.conn, self.clinic, now=NOW + datetime.timedelta(days=2, hours=3))
        self.assertEqual([(r["id"], r["days"], r["location"]) for r in board["inpatients"]], [(vid, 2, "Ward A")])
        self.assertEqual(V.days_so_far(self.row(vid), NOW), 0)

    def test_the_lists_show_only_this_clinic_and_only_what_is_open(self):
        self.arrive(kind="inpatient")
        done = self.arrive(pid=2, kind="inpatient")
        self.finish(done)
        other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        V.arrive(self.conn, other, 5, 3, "inpatient", now=NOW)
        board = V.board(self.conn, self.clinic, now=NOW)
        self.assertEqual(len(board["inpatients"]), 1)
        self.assertEqual(len(V.board(self.conn, other, now=NOW)["inpatients"]), 1)

    def test_what_is_planned_for_today_and_later(self):
        today = self.plan(kind="day_case", when=at("15:00"))
        later = self.plan(kind="outpatient", when="2026-12-09 09:00")
        V.cancel(self.conn, self.clinic, 1, self.plan(when=at("16:00")), "No longer needed", now=NOW)
        board = V.board(self.conn, self.clinic, now=NOW)
        self.assertEqual([r["id"] for r in board["today"]], [today])
        self.assertEqual([r["id"] for r in board["later"]], [later])

    def test_the_patient_history_is_newest_first_and_only_theirs(self):
        first = self.arrive(kind="outpatient")
        self.finish(first)
        second = self.plan(kind="inpatient", when="2026-12-20 08:00")
        self.plan(pid=2)
        ids = [r["id"] for r in V.for_patient(self.conn, 1, 1)]
        self.assertEqual(ids, [second, first])


class Records(Service):
    def test_the_audit_trail_says_what_happened_without_the_words_of_the_visit(self):
        vid = self.plan(kind="inpatient", reason="Secret reason words")
        self.arrive(kind="inpatient", visit_id=vid)
        self.finish(vid, "home", note="Secret note words")
        ed = self.arrive(kind="emergency", triage_level=2, reason="Secret ED words")
        V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=NOW)
        gone = self.plan(kind="outpatient")
        V.cancel(self.conn, self.clinic, 1, gone, "Secret cancel words", now=NOW)
        V.no_show(self.conn, self.clinic, 1, self.plan(kind="outpatient", when=at("17:00")), now=NOW)
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'visit.%' ORDER BY id").fetchall()
        self.assertEqual([r["action"] for r in rows], ["visit.plan", "visit.arrive", "visit.finish", "visit.arrive", "visit.admit", "visit.plan", "visit.cancel",
                                                       "visit.plan", "visit.no_show"])
        for r in rows:
            self.assertNotIn("Secret", r["detail"] or "")

    def test_visits_are_part_of_a_copy_of_the_record(self):
        self.assertIn("visits", privacy.DIRECT)

    def test_anonymising_a_person_removes_the_words_but_keeps_the_counts(self):
        vid = self.arrive(kind="emergency", triage_level=2, reason="Reason words", location="Bay 3")
        self.finish(vid, "home", note="Note words")
        mgr = self.conn.execute("SELECT id FROM users WHERE username = 'mgr'").fetchone()[0]
        privacy.anonymise(self.conn, self.clinic, mgr, 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        r = self.row(vid)
        self.assertEqual((r["reason"], r["location"], r["note"]), ("", "", ""))
        self.assertEqual((r["visit_type"], r["status"], r["triage_level"]), ("emergency", "finished", 2))

    def test_a_person_who_is_here_now_cannot_be_anonymised(self):
        self.arrive(kind="inpatient")
        why = privacy.anonymise_check(self.conn, self.clinic, 1)
        self.assertTrue(any("here now" in w or "visit" in w.lower() for w in why), why)
        self.finish(self.conn.execute("SELECT id FROM visits").fetchone()[0])
        self.assertFalse([w for w in privacy.anonymise_check(self.conn, self.clinic, 1) if "visit" in w.lower()])

    def test_merging_two_records_moves_the_visits(self):
        vid = self.arrive(pid=2, kind="outpatient")
        merge.merge(self.conn, self.clinic, 1, 1, 2, True)
        self.assertEqual(self.row(vid)["patient_id"], 1)

    def test_the_database_itself_refuses_a_broken_visit(self):
        bad = [("emergency", "in", None, None),                      # an emergency with no triage level
               ("outpatient", "in", 3, None),                         # triage on a visit that is not an emergency
               ("outpatient", "in", None, "bogus"), ]
        for kind, status, triage, _x in bad[:2]:
            with self.assertRaises(Exception):
                self.conn.execute("INSERT INTO visits(clinic_id, patient_id, visit_type, status, triage_level, arrived_at) VALUES (1,1,?,?,?,?)",
                                  (kind, status, triage, at("10:00")))
            self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO visits(clinic_id, patient_id, visit_type, status, arrived_at, ended_at, disposition) VALUES (1,1,'outpatient','finished',?,?,'home')",
                              (at("10:00"), at("09:00")))
        self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO visits(clinic_id, patient_id, visit_type, status) VALUES (1,1,'outpatient','finished')")
        self.conn.rollback()


class Pages(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def visits(self):
        return self.conn.execute("SELECT * FROM visits ORDER BY id").fetchall()

    def today(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.conn.execute("SELECT timezone FROM clinics WHERE id = 1").fetchone()[0]).date().isoformat()

    def test_the_patient_page_lists_visits_and_offers_the_four_types(self):
        c = self.login("dent")
        html = self.page(c, "/patients/1/visits")
        for word in ("Outpatient", "Day case", "Inpatient", "Emergency"):
            self.assertIn(word, html)
        self.assertIn("No visits have been recorded", html)

    def test_front_desk_cannot_open_the_clinical_visit_pages(self):
        c = self.login("desk")
        self.assertEqual(c.get("/patients/1/visits").status_code, 403)
        self.assertEqual(c.get("/visits").status_code, 403)
        r = self.post(c, "/patients/1/visits/arrive", {"visit_type": "outpatient"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.visits(), [])

    def test_front_desk_cannot_change_a_visit_either(self):
        c = self.login("dent")
        self.post(c, "/patients/1/visits/arrive", {"visit_type": "emergency", "triage_level": "3"})
        self.post(c, "/patients/2/visits/plan", {"visit_type": "outpatient", "planned_for": self.today() + "T23:00"})
        ed, planned = [v["id"] for v in self.visits()]
        desk = self.login("desk")
        for url, data in ((f"/visits/{ed}/finish", {"disposition": "home"}), (f"/visits/{ed}/admit", {"location": "Ward A"}),
                          (f"/visits/{planned}/begin", {}), (f"/visits/{planned}/no-show", {}), (f"/visits/{planned}/cancel", {"reason": "x"}),
                          ("/patients/1/visits/plan", {"visit_type": "outpatient", "planned_for": self.today() + "T23:00"})):
            self.assertEqual(self.post(desk, url, data).status_code, 403, url)
        self.assertEqual([(v["status"]) for v in self.visits()], ["in", "planned"])

    def test_a_dentist_registers_an_arrival_and_finishes_it(self):
        c = self.login("dent")
        r = self.post(c, "/patients/1/visits/arrive", {"visit_type": "outpatient", "reason": "Pain in the lower left"}, follow_redirects=True)
        self.assertIn("Pain in the lower left", r.get_data(as_text=True))
        vid = self.visits()[0]["id"]
        self.assertEqual(self.visits()[0]["status"], "in")
        r = self.post(c, f"/visits/{vid}/finish", {"disposition": "home"}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.visits()[0]["status"], "finished")

    def test_an_emergency_without_triage_shows_the_reason_and_stores_nothing(self):
        c = self.login("dent")
        r = self.post(c, "/patients/1/visits/arrive", {"visit_type": "emergency"}, follow_redirects=True)
        self.assertIn("triage", r.get_data(as_text=True).lower())
        self.assertEqual(self.visits(), [])

    def test_planning_and_cancelling_through_the_pages(self):
        c = self.login("mgr")
        when = self.today() + "T16:00"
        self.post(c, "/patients/1/visits/plan", {"visit_type": "day_case", "planned_for": when, "reason": "Extraction"})
        row = self.visits()[0]
        self.assertEqual((row["status"], row["visit_type"], row["planned_for"]), ("planned", "day_case", self.today() + " 16:00"))
        self.post(c, f"/visits/{row['id']}/cancel", {"reason": "Moved to next week"})
        self.assertEqual(self.visits()[0]["status"], "cancelled")

    def test_admitting_from_the_emergency_page(self):
        c = self.login("dent")
        self.post(c, "/patients/1/visits/arrive", {"visit_type": "emergency", "triage_level": "2", "reason": "Swelling"})
        ed = self.visits()[0]["id"]
        self.post(c, f"/visits/{ed}/admit", {"location": "Ward B"})
        rows = self.visits()
        self.assertEqual([(r["visit_type"], r["status"]) for r in rows], [("emergency", "finished"), ("inpatient", "in")])
        self.assertEqual(rows[1]["from_visit_id"], ed)

    def test_the_board_shows_who_is_here(self):
        c = self.login("dent")
        self.post(c, "/patients/1/visits/arrive", {"visit_type": "emergency", "triage_level": "1", "reason": "Airway swelling"})
        self.post(c, "/patients/2/visits/arrive", {"visit_type": "inpatient", "location": "Ward C"})
        html = self.page(c, "/visits")
        for word in ("Ama Mensah", "Immediate", "Airway swelling", "Kofi Young", "Ward C"):
            self.assertIn(word, html)

    def test_another_clinics_patient_is_not_found(self):
        c = self.login("dent")
        self.assertEqual(c.get("/patients/3/visits").status_code, 404)
        self.assertEqual(self.post(c, "/patients/3/visits/arrive", {"visit_type": "outpatient"}).status_code, 404)
        self.assertEqual(self.visits(), [])

    def test_another_clinics_visit_cannot_be_touched(self):
        c2 = self.login("mgr2")
        self.post(c2, "/patients/3/visits/arrive", {"visit_type": "outpatient"})
        vid = self.visits()[0]["id"]
        c = self.login("dent")
        for url, data in ((f"/visits/{vid}/finish", {"disposition": "home"}), (f"/visits/{vid}/cancel", {"reason": "x"}), (f"/visits/{vid}/admit", {})):
            self.assertEqual(self.post(c, url, data).status_code, 404, url)
        self.assertEqual(self.visits()[0]["status"], "in")

    def test_words_typed_into_a_visit_are_shown_as_plain_text(self):
        c = self.login("dent")
        self.post(c, "/patients/1/visits/arrive", {"visit_type": "outpatient", "reason": "<script>alert(1)</script>", "location": "<b>Room</b>"})
        html = self.page(c, "/patients/1/visits") + self.page(c, "/visits")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<b>Room</b>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_the_menu_and_the_patient_tabs_lead_to_visits(self):
        c = self.login("dent")
        self.assertIn('href="/visits"', self.page(c, "/"))
        self.assertIn('href="/patients/1/visits"', self.page(c, "/patients/1"))

    def test_a_form_without_the_security_token_is_refused(self):
        c = self.login("dent")
        r = c.post("/patients/1/visits/arrive", data={"visit_type": "outpatient"})
        self.assertIn(r.status_code, (400, 403))
        self.assertEqual(self.visits(), [])


if __name__ == "__main__":
    unittest.main()
