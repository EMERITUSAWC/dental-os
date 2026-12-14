"""v0.86: emergency department depth. Each emergency visit gets an arrival mode, a complaint, a history of re-triage, the time a clinician first
saw the person, and the decision (home, admit, refer, transfer). The board shows who is over the Manchester target for waiting to be seen, and a
report gives waiting times for a range of days. The rules are tested on their own (service level), then the database rules, then the pages."""
import datetime
import unittest

from tests.test_v04 import Base
from dental_os.services import audit, merge, privacy, visits as V, wards as W, emergency as E

NOW = datetime.datetime(2026, 12, 8, 10, 0)
TODAY = "2026-12-08"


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

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def reg(self, pid=1, level=3, mode="walk_in", complaint="Chest pain", at=0, user="dent", **kw):
        return E.register(self.conn, self.clinic, self.user(user), pid, level, mode, complaint, now=mins(at), **kw)

    def see(self, vid, at=10, provider=1, **kw):
        return E.see(self.conn, self.clinic, self.user("dent"), vid, provider, now=mins(at), **kw)

    def decide(self, vid, decision="home", at=30, **kw):
        return E.decide(self.conn, self.clinic, self.user("dent"), vid, decision, now=mins(at), **kw)

    def retriage(self, vid, level=2, reason="worse", at=5, **kw):
        return E.retriage(self.conn, self.clinic, self.user("dent"), vid, level, reason, now=mins(at), **kw)

    def leave(self, vid, disposition="home", at=60):
        return V.finish(self.conn, self.clinic, 1, vid, disposition, now=mins(at))

    def episode(self, vid):
        return self.conn.execute("SELECT * FROM ed_episodes WHERE visit_id = ?", (vid,)).fetchone()

    def visit(self, vid):
        return self.conn.execute("SELECT * FROM visits WHERE id = ?", (vid,)).fetchone()

    def refused(self, fn, *a, tables=("visits", "ed_episodes", "ed_triage_changes"), **kw):
        before = {t: self.count(t) for t in tables}
        snap = [tuple(r) for t in tables for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()]
        with self.assertRaises(E.EmergencyError) as cm:
            fn(*a, **kw)
        self.assertEqual({t: self.count(t) for t in tables}, before, "a refused request must store nothing")
        self.assertEqual([tuple(r) for t in tables for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()], snap,
                         "a refused request must change nothing")
        return str(cm.exception)


class Registering(Svc):
    def test_an_arrival_is_an_emergency_visit_here_now_with_its_level_complaint_and_mode(self):
        vid = self.reg(level=2, mode="ambulance", complaint="Swollen face, cannot swallow")
        v, e = self.visit(vid), self.episode(vid)
        self.assertEqual((v["visit_type"], v["status"], v["triage_level"], v["reason"], v["arrived_at"]),
                         ("emergency", "in", 2, "Swollen face, cannot swallow", stamp(NOW)))
        self.assertEqual((e["arrival_mode"], e["patient_id"], e["clinic_id"], e["seen_at"], e["decision"]), ("ambulance", 1, 1, None, ""))

    def test_the_arrival_modes_are_these_and_unknown_is_not_offered(self):
        self.assertEqual(set(E.ARRIVAL_MODES), {"walk_in", "ambulance", "police", "referred", "other"})

    def test_every_arrival_mode_can_be_used(self):
        for i, mode in enumerate(E.ARRIVAL_MODES):
            self.assertEqual(self.episode(self.reg(pid=1 if i % 2 == 0 else 2, mode=mode, at=i))["arrival_mode"], mode)
            self.leave(self.conn.execute("SELECT id FROM visits ORDER BY id DESC LIMIT 1").fetchone()[0], at=100)

    def test_a_triage_level_from_one_to_five_is_needed(self):
        for bad in (0, 6, None, "", "x", -1, 2.5):
            self.assertIn("triage level", self.refused(self.reg, level=bad).lower())

    def test_the_arrival_mode_must_come_from_the_list(self):
        for bad in ("", None, "unknown", "taxi", "WALK_IN"):
            self.assertIn("arrived", self.refused(self.reg, mode=bad))

    def test_the_complaint_is_trimmed_and_limited_to_200_characters(self):
        vid = self.reg(complaint="   Toothache   ")
        self.assertEqual(self.visit(vid)["reason"], "Toothache")
        self.leave(vid)
        self.assertIn("200", self.refused(self.reg, complaint="x" * 201))
        self.assertEqual(self.visit(self.reg(complaint="y" * 200, at=100))["reason"], "y" * 200)

    def test_a_person_with_an_emergency_visit_open_cannot_arrive_again(self):
        self.reg()
        self.assertIn("already", self.refused(self.reg, at=5).lower())

    def test_an_archived_record_or_another_clinics_person_or_a_missing_one_is_refused(self):
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 2")
        self.assertIn("archived", self.refused(self.reg, pid=2))
        self.assertIn("not found", self.refused(self.reg, pid=3))
        self.assertIn("not found", self.refused(self.reg, pid=999))

    def test_a_clinician_may_be_named_and_must_be_this_clinics(self):
        self.assertEqual(self.visit(self.reg(provider_id=1))["provider_id"], 1)
        self.assertIn("clinician", self.refused(self.reg, pid=2, provider_id=2).lower())

    def test_no_clinician_is_needed_to_register(self):
        self.assertIsNone(self.visit(self.reg())["provider_id"])

    def test_the_audit_trail_says_what_happened_and_not_the_words_typed(self):
        vid = self.reg(level=1, mode="police", complaint="SECRETWORDS about the patient")
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'ed.register'").fetchone()
        self.assertEqual((row["object_type"], row["object_id"], row["user_id"]), ("visit", vid, self.user()["id"]))
        self.assertNotIn("SECRETWORDS", " ".join(str(x) for x in tuple(row)))
        self.assertIn("police", row["detail"])

    def test_nothing_is_left_half_done_when_the_visit_cannot_be_made(self):
        self.refused(self.reg, pid=3)
        self.assertEqual(self.count("ed_episodes"), 0)

    def test_a_clinic_cannot_see_another_clinics_episode(self):
        vid = self.reg()
        self.assertIsNone(E.get(self.conn, 2, vid))
        self.assertIsNotNone(E.get(self.conn, 1, vid))


class Retriage(Svc):
    def test_the_level_changes_and_the_change_is_kept(self):
        vid = self.reg(level=3)
        cid = self.retriage(vid, 2, "worse", at=5)
        self.assertEqual(self.visit(vid)["triage_level"], 2)
        c = self.conn.execute("SELECT * FROM ed_triage_changes WHERE id = ?", (cid,)).fetchone()
        self.assertEqual((c["visit_id"], c["from_level"], c["to_level"], c["reason_code"], c["changed_by"], c["changed_at"], c["clinic_id"]),
                         (vid, 3, 2, "worse", self.user()["id"], stamp(mins(5)), 1))

    def test_every_change_is_kept_in_order(self):
        vid = self.reg(level=3)
        self.retriage(vid, 2, "worse", at=5)
        self.retriage(vid, 4, "error", at=8)
        self.retriage(vid, 3, "new_information", at=9)
        rows = E.changes(self.conn, 1, vid)
        self.assertEqual([(r["from_level"], r["to_level"], r["reason_code"]) for r in rows], [(3, 2, "worse"), (2, 4, "error"), (4, 3, "new_information")])
        self.assertEqual(self.visit(vid)["triage_level"], 3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(E.changes(self.conn, 2, vid), [], "another clinic must not be shown this visit's changes")

    def test_the_same_level_is_refused(self):
        vid = self.reg(level=3)
        self.assertIn("already", self.refused(self.retriage, vid, 3))

    def test_a_bad_level_is_refused(self):
        vid = self.reg(level=3)
        for bad in (0, 6, None, "", "high", 2.5):
            self.assertIn("triage level", self.refused(self.retriage, vid, bad).lower())

    def test_the_reason_must_come_from_the_list(self):
        vid = self.reg(level=3)
        for bad in ("", None, "mood", "WORSE"):
            self.assertIn("why", self.refused(self.retriage, vid, 2, bad))
        self.assertEqual(set(E.RETRIAGE_REASONS), {"worse", "better", "new_information", "error"})

    def test_only_an_emergency_visit_that_is_going_on_can_be_re_triaged(self):
        vid = self.reg()
        self.leave(vid)
        self.assertIn("going on", self.refused(self.retriage, vid, 2))
        out = V.arrive(self.conn, self.clinic, 1, 2, "outpatient", now=NOW)
        self.assertIn("emergency", self.refused(self.retriage, out, 2))

    def test_another_clinics_visit_and_a_missing_one_are_not_found(self):
        vid = self.reg()
        self.assertIn("not found", self.refused(E.retriage, self.conn, self.other, self.user("mgr2"), vid, 2, "worse"))
        self.assertIn("not found", self.refused(self.retriage, 99999, 2))

    def test_the_audit_says_the_levels_and_the_reason_code(self):
        vid = self.reg(level=3)
        self.retriage(vid, 1, "worse")
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'ed.retriage'").fetchone()
        self.assertEqual((row["object_type"], row["object_id"], row["detail"]), ("visit", vid, "3 to 1, worse"))

    def test_a_person_who_has_been_seen_can_still_be_re_triaged(self):
        vid = self.reg(level=3)
        self.see(vid)
        self.retriage(vid, 2, "worse", at=20)
        self.assertEqual(self.visit(vid)["triage_level"], 2)

    def test_a_legacy_emergency_visit_with_no_episode_can_be_re_triaged(self):
        vid = V.arrive(self.conn, self.clinic, 1, 1, "emergency", triage_level=4, now=NOW)
        self.retriage(vid, 3, "worse")
        self.assertEqual(self.episode(vid)["arrival_mode"], "unknown")


class Seeing(Svc):
    def test_the_first_clinician_contact_is_recorded_with_who_and_when(self):
        vid = self.reg()
        self.see(vid, at=15, provider=1)
        e = self.episode(vid)
        self.assertEqual((e["seen_at"], e["seen_by_provider_id"], e["seen_recorded_by"]), (stamp(mins(15)), 1, self.user()["id"]))

    def test_the_time_can_be_earlier_than_now_but_not_before_arrival_or_in_the_future(self):
        vid = self.reg(at=0)
        E.see(self.conn, self.clinic, self.user(), vid, 1, at=stamp(mins(12)), now=mins(20))
        self.assertEqual(self.episode(vid)["seen_at"], stamp(mins(12)))
        v2 = self.reg(pid=2, at=30)
        self.assertIn("before", self.refused(E.see, self.conn, self.clinic, self.user(), v2, 1, at=stamp(mins(29)), now=mins(40)))
        self.assertIn("future", self.refused(E.see, self.conn, self.clinic, self.user(), v2, 1, at=stamp(mins(41)), now=mins(40)))
        self.assertIn("2026-12-31 14:30", self.refused(E.see, self.conn, self.clinic, self.user(), v2, 1, at="yesterday", now=mins(40)))
        E.see(self.conn, self.clinic, self.user(), v2, 1, at=stamp(mins(30)), now=mins(40))          # the minute of arrival is allowed
        self.assertEqual(self.episode(v2)["seen_at"], stamp(mins(30)))

    def test_it_can_only_be_recorded_once_and_the_first_is_kept(self):
        vid = self.reg()
        self.see(vid, at=10)
        self.assertIn("already", self.refused(self.see, vid, at=20))
        self.assertEqual(self.episode(vid)["seen_at"], stamp(mins(10)))

    def test_the_clinician_must_be_named_or_already_on_the_visit(self):
        vid = self.reg()
        self.assertIn("which clinician", self.refused(self.see, vid, provider=None))
        v2 = self.reg(pid=2, provider_id=1)
        self.see(v2, provider=None)
        self.assertEqual(self.episode(v2)["seen_by_provider_id"], 1)

    def test_the_clinician_must_be_this_clinics(self):
        vid = self.reg()
        self.assertIn("clinician", self.refused(self.see, vid, provider=2).lower())
        self.assertIn("clinician", self.refused(self.see, vid, provider=999).lower())

    def test_it_needs_a_visit_that_is_going_on(self):
        vid = self.reg()
        self.leave(vid)
        self.assertIn("going on", self.refused(self.see, vid))

    def test_the_audit_says_what_happened(self):
        vid = self.reg()
        self.see(vid)
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'ed.seen'").fetchone()
        self.assertEqual((row["object_type"], row["object_id"]), ("visit", vid))

    def test_the_audit_does_not_repeat_the_time_that_was_typed(self):
        vid = self.reg()
        E.see(self.conn, self.clinic, self.user(), vid, 1, at=stamp(mins(12)), now=mins(20))
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'ed.seen'").fetchone()
        self.assertEqual(row["detail"], "first clinician contact")

    def test_a_time_from_a_browser_date_and_time_box_is_accepted(self):
        vid = self.reg(at=0)
        E.see(self.conn, self.clinic, self.user(), vid, 1, at=mins(12).strftime("%Y-%m-%dT%H:%M"), now=mins(20))
        self.assertEqual(self.episode(vid)["seen_at"], stamp(mins(12)))
        E.decide(self.conn, self.clinic, self.user(), vid, "home", at=mins(15).strftime("%Y-%m-%dT%H:%M"), now=mins(20))
        self.assertEqual(self.episode(vid)["decision_at"], stamp(mins(15)))

    def test_a_legacy_visit_gets_its_episode_when_first_seen(self):
        vid = V.arrive(self.conn, self.clinic, 1, 1, "emergency", triage_level=3, now=NOW)
        self.assertIsNone(self.episode(vid))
        self.see(vid)
        self.assertEqual((self.episode(vid)["arrival_mode"], self.episode(vid)["seen_at"]), ("unknown", stamp(mins(10))))
        self.assertEqual(self.count("ed_episodes"), 1)

    def test_a_person_who_was_seen_cannot_then_be_recorded_as_left_without_being_seen(self):
        vid = self.reg()
        self.see(vid)
        with self.assertRaises(V.VisitError) as cm:
            self.leave(vid, "left_without_being_seen")
        self.assertIn("seen", str(cm.exception))
        self.assertEqual(self.visit(vid)["status"], "in")
        self.leave(vid, "left_against_advice")
        self.assertEqual(self.visit(vid)["disposition"], "left_against_advice")

    def test_a_person_never_seen_can_be_recorded_as_left_without_being_seen(self):
        vid = self.reg()
        self.leave(vid, "left_without_being_seen")
        self.assertEqual(self.visit(vid)["disposition"], "left_without_being_seen")

    def test_a_legacy_visit_never_seen_can_still_be_left_without_being_seen(self):
        vid = V.arrive(self.conn, self.clinic, 1, 1, "emergency", triage_level=3, now=NOW)
        self.leave(vid, "left_without_being_seen")
        self.assertEqual(self.visit(vid)["status"], "finished")


class Deciding(Svc):
    def test_the_decision_and_its_time_are_recorded(self):
        vid = self.reg()
        self.see(vid, at=10)
        self.decide(vid, "admit", at=40)
        e = self.episode(vid)
        self.assertEqual((e["decision"], e["decision_at"]), ("admit", stamp(mins(40))))

    def test_the_decisions_are_these(self):
        self.assertEqual(set(E.DECISIONS), {"home", "admit", "refer", "transfer"})

    def test_a_clinician_must_have_seen_the_person_first(self):
        vid = self.reg()
        self.assertIn("seen", self.refused(self.decide, vid))

    def test_the_decision_must_come_from_the_list(self):
        vid = self.reg()
        self.see(vid)
        for bad in ("", None, "died", "ADMIT", "stay"):
            self.assertIn("decision", self.refused(self.decide, vid, bad).lower())

    def test_the_time_cannot_be_before_the_person_was_seen_or_in_the_future(self):
        vid = self.reg()
        self.see(vid, at=10)
        self.assertIn("before", self.refused(E.decide, self.conn, self.clinic, self.user(), vid, "home", at=stamp(mins(9)), now=mins(30)))
        self.assertIn("future", self.refused(E.decide, self.conn, self.clinic, self.user(), vid, "home", at=stamp(mins(31)), now=mins(30)))
        self.assertIn("2026-12-31 14:30", self.refused(E.decide, self.conn, self.clinic, self.user(), vid, "home", at="soon", now=mins(30)))
        E.decide(self.conn, self.clinic, self.user(), vid, "home", at=stamp(mins(10)), now=mins(30))
        self.assertEqual(self.episode(vid)["decision_at"], stamp(mins(10)))

    def test_the_decision_can_be_changed_and_the_latest_is_kept_and_each_is_audited(self):
        vid = self.reg()
        self.see(vid)
        self.decide(vid, "home", at=20)
        self.decide(vid, "admit", at=25)
        e = self.episode(vid)
        self.assertEqual((e["decision"], e["decision_at"]), ("admit", stamp(mins(25))))
        self.assertEqual([r["detail"] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'ed.decide' ORDER BY id")], ["home", "admit"])

    def test_it_needs_a_visit_that_is_going_on(self):
        vid = self.reg()
        self.see(vid)
        self.leave(vid)
        self.assertIn("going on", self.refused(self.decide, vid))

    def test_another_clinics_visit_is_not_found(self):
        vid = self.reg()
        self.see(vid)
        self.assertIn("not found", self.refused(E.decide, self.conn, self.other, self.user("mgr2"), vid, "home"))

    def test_a_decision_to_admit_does_not_admit_by_itself(self):
        vid = self.reg()
        self.see(vid)
        self.decide(vid, "admit")
        self.assertEqual(self.visit(vid)["status"], "in")
        self.assertEqual(self.count("visits", "visit_type = 'inpatient'"), 0)

    def test_the_person_can_still_be_admitted_after_the_decision(self):
        vid = self.reg()
        self.see(vid)
        self.decide(vid, "admit")
        V.admit_from_emergency(self.conn, self.clinic, 1, vid, now=mins(45))
        self.assertEqual(self.visit(vid)["disposition"], "admitted")


class Board(Svc):
    def board(self, at=30):
        return E.board(self.conn, self.clinic, now=mins(at))

    def test_the_targets_for_waiting_to_be_seen_are_the_manchester_ones(self):
        self.assertEqual(E.TARGET_MINUTES, {1: 0, 2: 10, 3: 60, 4: 120, 5: 240})

    def test_those_waiting_come_sickest_first_then_longest_wait(self):
        a = self.reg(pid=1, level=3, at=0)
        b = self.reg(pid=2, level=2, at=10)
        d = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Yaw','Boateng','+233201112229')").lastrowid
        c = self.reg(pid=d, level=3, at=5)
        self.assertEqual([r["id"] for r in self.board()["waiting"]], [b, a, c])

    def test_those_seen_are_listed_apart_and_not_with_the_waiting(self):
        a = self.reg(pid=1, at=0)
        b = self.reg(pid=2, at=5)
        self.see(a, at=10)
        out = self.board()
        self.assertEqual([r["id"] for r in out["waiting"]], [b])
        self.assertEqual([r["id"] for r in out["seen"]], [a])
        self.assertEqual((out["total"], out["waiting_count"], out["seen_count"]), (2, 1, 1))

    def test_waiting_minutes_and_door_to_clinician_minutes_are_worked_out(self):
        a = self.reg(pid=1, at=0)
        b = self.reg(pid=2, at=5)
        self.see(a, at=12)
        out = self.board(at=30)
        self.assertEqual(out["waiting"][0]["waiting_min"], 25)
        self.assertEqual(out["seen"][0]["seen_min"], 12)

    def test_over_target_means_waiting_longer_than_the_target_and_not_yet_seen(self):
        cases = [(3, 60, False), (3, 61, True), (2, 10, False), (2, 11, True), (1, 0, False), (1, 1, True), (4, 120, False), (4, 121, True),
                 (5, 240, False), (5, 241, True)]
        for i, (level, waited, over) in enumerate(cases):
            self.conn.execute("DELETE FROM ed_episodes")
            self.conn.execute("DELETE FROM visits")
            self.reg(level=level, at=0)
            row = E.board(self.conn, self.clinic, now=mins(waited))["waiting"][0]
            self.assertEqual((row["target_min"], row["over_target"]), (E.TARGET_MINUTES[level], over), (level, waited))

    def test_someone_already_seen_is_never_over_target(self):
        a = self.reg(level=2, at=0)
        self.see(a, at=50)
        row = self.board(at=300)["seen"][0]
        self.assertFalse(row["over_target"])

    def test_the_count_over_target_is_given(self):
        self.reg(pid=1, level=2, at=0)
        self.reg(pid=2, level=5, at=0)
        out = self.board(at=30)
        self.assertEqual(out["over_count"], 1)
        self.assertTrue(out["waiting"][0]["over_target"] and not out["waiting"][1]["over_target"])

    def test_the_current_level_after_re_triage_is_the_one_used(self):
        a = self.reg(level=5, at=0)
        self.retriage(a, 2, "worse", at=1)
        row = self.board(at=30)["waiting"][0]
        self.assertEqual((row["triage_level"], row["target_min"], row["over_target"]), (2, 10, True))

    def test_the_arrival_mode_decision_and_complaint_are_shown(self):
        a = self.reg(mode="ambulance", complaint="Jaw injury")
        self.see(a)
        self.decide(a, "refer")
        row = self.board()["seen"][0]
        self.assertEqual((row["arrival_mode"], row["decision"], row["reason"]), ("ambulance", "refer", "Jaw injury"))
        self.assertEqual((row["first_name"], row["last_name"]), ("Ama", "Mensah"))

    def test_a_legacy_visit_shows_as_unknown_arrival(self):
        V.arrive(self.conn, self.clinic, 1, 1, "emergency", triage_level=3, now=NOW)
        self.assertEqual(self.board()["waiting"][0]["arrival_mode"], "unknown")

    def test_a_person_who_moved_bed_is_shown_once_in_the_bed_they_are_in_now(self):
        ward = W.add_ward(self.conn, self.clinic, 1, "Emergency", "emergency")
        first = W.add_bed(self.conn, self.clinic, 1, ward, "Bay 1")
        second = W.add_bed(self.conn, self.clinic, 1, ward, "Bay 2")
        a = self.reg()
        W.assign(self.conn, self.clinic, 1, a, first, now=mins(3))
        W.move(self.conn, self.clinic, 1, a, second, now=mins(6))
        rows = [r for r in self.board()["waiting"] if r["id"] == a]
        self.assertEqual([(r["bed"], r["ward"]) for r in rows], [("Bay 2", "Emergency")])

    def test_the_bed_is_shown_when_the_person_has_one(self):
        ward = W.add_ward(self.conn, self.clinic, 1, "Emergency", "emergency")
        bed = W.add_bed(self.conn, self.clinic, 1, ward, "Bay 1")
        a = self.reg()
        W.assign(self.conn, self.clinic, 1, a, bed, now=mins(3))
        b = self.reg(pid=2, at=1)
        out = {r["id"]: r for r in self.board()["waiting"]}
        self.assertEqual((out[a]["bed"], out[a]["ward"]), ("Bay 1", "Emergency"))
        self.assertIsNone(out[b]["bed"])

    def test_finished_visits_other_kinds_and_other_clinics_are_not_listed(self):
        a = self.reg()
        self.leave(a)
        V.arrive(self.conn, self.clinic, 1, 2, "outpatient", now=NOW)
        c2 = V.arrive(self.conn, self.other, 1, 3, "emergency", triage_level=1, now=NOW)
        out = self.board()
        self.assertEqual((out["total"], out["waiting"], out["seen"]), (0, [], []))
        self.assertEqual(E.board(self.conn, self.other, now=mins(30))["total"], 1)
        self.assertNotIn(c2, [r["id"] for r in out["waiting"]])

    def test_a_person_who_has_been_decided_on_is_marked(self):
        a = self.reg()
        self.see(a)
        self.decide(a, "home")
        self.assertEqual(self.board()["seen"][0]["decision"], "home")


class Report(Svc):
    def rep(self, start=TODAY, end=TODAY, clinic=None):
        return E.report(self.conn, clinic or self.clinic, start, end)

    def test_an_empty_range_gives_zeros_and_no_averages(self):
        r = self.rep()
        self.assertEqual((r["arrivals"], r["seen"], r["finished"], r["left_unseen"], r["admitted"]), (0, 0, 0, 0, 0))
        for key in ("door_to_seen_median", "door_to_seen_p90", "seen_in_target_pct", "stay_median", "within_4h_pct", "left_unseen_pct", "admitted_pct"):
            self.assertIsNone(r[key], key)
        self.assertEqual(r["by_level"], {1: 0, 2: 0, 3: 0, 4: 0, 5: 0})

    def test_arrivals_are_counted_by_level_and_mode(self):
        self.reg(pid=1, level=3, mode="walk_in", at=0)
        self.reg(pid=2, level=3, mode="ambulance", at=1)
        r = self.rep()
        self.assertEqual((r["arrivals"], r["by_level"][3], r["by_level"][1]), (2, 2, 0))
        self.assertEqual(r["by_mode"]["walk_in"], 1)
        self.assertEqual(r["by_mode"]["ambulance"], 1)
        self.assertEqual(r["by_mode"]["police"], 0)

    def test_the_level_counted_is_the_level_at_arrival_not_the_one_after_re_triage(self):
        a = self.reg(level=4, at=0)
        self.retriage(a, 1, "worse", at=1)
        self.retriage(a, 2, "better", at=2)
        r = self.rep()
        self.assertEqual((r["by_level"][4], r["by_level"][1], r["by_level"][2]), (1, 0, 0))

    def test_door_to_clinician_median_and_ninetieth_percentile(self):
        waits = [5, 10, 20, 30, 40, 50, 60, 70, 80, 100]
        patients = [1, 2]
        for i, w in enumerate(waits):
            pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,?,?,?)", (f"P{i}", "Test", f"+23320000{i:04d}")).lastrowid
            vid = self.reg(pid=pid, level=4, at=0)
            self.see(vid, at=w)
        r = self.rep()
        self.assertEqual(r["seen"], 10)
        self.assertEqual(r["door_to_seen_median"], 45)
        self.assertEqual(r["door_to_seen_p90"], 80)

    def test_the_median_of_an_odd_number_is_the_middle_one(self):
        for i, w in enumerate((10, 30, 90)):
            pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,?,?,?)", (f"P{i}", "Test", f"+23320001{i:04d}")).lastrowid
            self.see(self.reg(pid=pid, level=5, at=0), at=w)
        self.assertEqual(self.rep()["door_to_seen_median"], 30)

    def test_percentage_seen_within_the_target_uses_the_level_at_arrival(self):
        a = self.reg(pid=1, level=3, at=0)
        self.see(a, at=60)                                  # exactly on target: counts as in target
        b = self.reg(pid=2, level=3, at=0)
        self.see(b, at=61)                                  # one minute over
        r = self.rep()
        self.assertEqual(r["seen_in_target_pct"], 50.0)

    def test_a_person_re_triaged_up_after_waiting_is_judged_on_the_level_they_arrived_with(self):
        a = self.reg(level=5, at=0)
        self.retriage(a, 1, "worse", at=100)
        self.see(a, at=120)                                 # 120 minutes: level 5 target is 240
        self.assertEqual(self.rep()["seen_in_target_pct"], 100.0)

    def test_length_of_stay_and_the_four_hour_figure(self):
        stays = [30, 120, 240, 241, 300]
        for i, s in enumerate(stays):
            pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,?,?,?)", (f"S{i}", "Test", f"+23320002{i:04d}")).lastrowid
            vid = self.reg(pid=pid, level=4, at=0)
            self.leave(vid, "home", at=s)
        r = self.rep()
        self.assertEqual((r["finished"], r["stay_median"], r["within_4h_pct"]), (5, 240, 60.0))

    def test_left_without_being_seen_and_admitted_are_counted_with_their_percentages(self):
        a = self.reg(pid=1, level=4, at=0)
        self.leave(a, "left_without_being_seen", at=50)
        b = self.reg(pid=2, level=3, at=0)
        self.see(b, at=10)
        V.admit_from_emergency(self.conn, self.clinic, 1, b, now=mins(70))
        r = self.rep()
        self.assertEqual((r["arrivals"], r["left_unseen"], r["left_unseen_pct"], r["finished"], r["admitted"], r["admitted_pct"]),
                         (2, 1, 50.0, 2, 1, 50.0))

    def test_a_transfer_or_a_referral_is_not_counted_as_an_admission(self):
        a = self.reg(pid=1, level=3, at=0)
        self.see(a, at=10)
        self.leave(a, "transferred", at=60)
        b = self.reg(pid=2, level=3, at=0)
        self.see(b, at=10)
        V.admit_from_emergency(self.conn, self.clinic, 1, b, now=mins(70))
        r = self.rep()
        self.assertEqual((r["finished"], r["admitted"], r["admitted_pct"]), (2, 1, 50.0))

    def test_each_share_is_taken_of_the_right_group_when_some_people_are_still_here(self):
        third = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Base','Test','+233200031111')").lastrowid
        a = self.reg(pid=1, level=3, at=0)
        self.see(a, at=10)                                              # waited 10 of 60: in target
        self.leave(a, "home", at=60)                                    # stayed 60: within four hours
        b = self.reg(pid=2, level=3, at=0)
        self.see(b, at=90)                                              # waited 90 of 60: not in target
        V.admit_from_emergency(self.conn, self.clinic, 1, b, now=mins(300))   # stayed 300: not within four hours, and admitted
        self.reg(pid=third, level=4, at=0)                              # still waiting: counts only as an arrival
        r = self.rep()
        self.assertEqual((r["arrivals"], r["seen"], r["finished"]), (3, 2, 2))
        self.assertEqual((r["seen_in_target_pct"], r["within_4h_pct"], r["admitted_pct"], r["left_unseen_pct"]), (50.0, 50.0, 50.0, 0.0))

    def test_percentages_are_rounded_to_one_decimal(self):
        for i in range(3):
            pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,?,?,?)", (f"R{i}", "Test", f"+23320003{i:04d}")).lastrowid
            vid = self.reg(pid=pid, level=4, at=0)
            if i == 0:
                self.leave(vid, "left_without_being_seen", at=20)
        self.assertEqual(self.rep()["left_unseen_pct"], 33.3)

    def test_both_end_days_are_included_and_other_days_and_other_clinics_are_not(self):
        self.reg(pid=1, at=0)                                                                    # 2026-12-08
        V.arrive(self.conn, self.clinic, 1, 2, "emergency", triage_level=3, now=datetime.datetime(2026, 12, 7, 23, 59))
        V.arrive(self.conn, self.other, 1, 3, "emergency", triage_level=3, now=NOW)
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Late','Day','+233209990000')").lastrowid
        V.arrive(self.conn, self.clinic, 1, pid, "emergency", triage_level=3, now=datetime.datetime(2026, 12, 9, 0, 0))
        self.assertEqual(self.rep("2026-12-08", "2026-12-08")["arrivals"], 1)
        self.assertEqual(self.rep("2026-12-07", "2026-12-08")["arrivals"], 2)
        self.assertEqual(self.rep("2026-12-08", "2026-12-09")["arrivals"], 2)
        self.assertEqual(self.rep("2026-12-07", "2026-12-09")["arrivals"], 3)
        self.assertEqual(self.rep(clinic=self.other)["arrivals"], 1)

    def test_legacy_visits_without_an_episode_are_counted_with_unknown_mode(self):
        V.arrive(self.conn, self.clinic, 1, 1, "emergency", triage_level=2, now=NOW)
        r = self.rep()
        self.assertEqual((r["arrivals"], r["by_level"][2], r["by_mode"]["unknown"]), (1, 1, 1))

    def test_a_planned_or_cancelled_emergency_is_not_an_arrival(self):
        self.conn.execute("INSERT INTO visits(clinic_id, patient_id, visit_type, status, planned_for) VALUES (1, 1, 'outpatient', 'planned', '2026-12-08 12:00')")
        self.assertEqual(self.rep()["arrivals"], 0)

    def test_bad_dates_are_refused(self):
        for bad in (("", ""), ("x", TODAY), (TODAY, "2026-13-01"), ("2026-12-08 10:00", TODAY), (None, TODAY), ("2026-02-30", "2026-03-01"),
                    ("2026-12-8", TODAY), (TODAY, "2026-1-5"), ("2026-12-08 ", TODAY)):
            with self.assertRaises(E.EmergencyError, msg=bad) as cm:
                self.rep(*bad)
            self.assertIn("2026-12-31", str(cm.exception))
        with self.assertRaises(E.EmergencyError) as cm:
            self.rep("2026-12-09", "2026-12-08")
        self.assertIn("after", str(cm.exception))

    def test_a_range_longer_than_a_year_is_refused(self):
        with self.assertRaises(E.EmergencyError) as cm:
            self.rep("2025-12-01", "2026-12-08")
        self.assertIn("year", str(cm.exception))
        self.rep("2025-12-08", "2026-12-08")                           # 366 days inclusive is allowed
        with self.assertRaises(E.EmergencyError) as cm:                  # 367 days counted both ends is one too many
            self.rep("2025-12-07", "2026-12-08")
        self.assertIn("year", str(cm.exception))


class ForPatient(Svc):
    def test_a_persons_emergency_visits_come_newest_first_with_their_episode_and_change_count(self):
        a = self.reg(at=0)
        self.retriage(a, 2, "worse")
        self.see(a)
        self.decide(a, "home")
        self.leave(a, "home", at=90)
        b = self.reg(at=200)
        rows = E.for_patient(self.conn, 1, 1)
        self.assertEqual([r["id"] for r in rows], [b, a])
        self.assertEqual((rows[1]["changes"], rows[1]["decision"], rows[1]["arrival_mode"]), (1, "home", "walk_in"))
        self.assertEqual(rows[0]["changes"], 0)

    def test_nothing_from_another_clinic_or_person_or_other_kinds(self):
        self.reg(pid=1)
        V.arrive(self.conn, self.clinic, 1, 2, "outpatient", now=NOW)
        self.assertEqual(E.for_patient(self.conn, 1, 2), [])
        self.assertEqual(E.for_patient(self.conn, 2, 1), [])


class DatabaseRules(Svc):
    def refuses(self, sql, *args):
        with self.assertRaises(Exception):
            self.conn.execute(sql, args)
        self.conn.rollback()

    def setUp(self):
        super().setUp()
        self.vid = self.reg()
        self.conn.execute("DELETE FROM ed_episodes")
        self.conn.commit()

    def ins(self, mode="walk_in", seen="NULL", decision="''", decision_at="NULL", vid=None):
        return (f"INSERT INTO ed_episodes(clinic_id, patient_id, visit_id, arrival_mode, seen_at, decision, decision_at) VALUES "
                f"(1, 1, {vid or self.vid}, '{mode}', {seen}, {decision}, {decision_at})")

    def test_the_database_refuses_a_bad_arrival_mode(self):
        self.refuses(self.ins(mode="taxi"))
        self.conn.execute(self.ins(mode="unknown"))

    def test_the_database_refuses_a_second_episode_for_one_visit(self):
        self.conn.execute(self.ins())
        self.conn.commit()
        self.refuses(self.ins())

    def test_the_database_refuses_a_decision_before_the_person_was_seen(self):
        self.refuses(self.ins(decision="'home'", decision_at="'2026-12-08 10:30'"))
        self.conn.execute(self.ins(seen="'2026-12-08 10:10'", decision="'home'", decision_at="'2026-12-08 10:30'"))

    def test_the_database_refuses_a_decision_with_no_time_or_a_time_with_no_decision(self):
        self.refuses(self.ins(seen="'2026-12-08 10:10'", decision="'home'"))
        self.refuses(self.ins(seen="'2026-12-08 10:10'", decision_at="'2026-12-08 10:30'"))

    def test_the_database_refuses_a_decision_before_the_time_seen_and_a_bad_decision(self):
        self.refuses(self.ins(seen="'2026-12-08 10:10'", decision="'home'", decision_at="'2026-12-08 10:09'"))
        self.refuses(self.ins(seen="'2026-12-08 10:10'", decision="'stay'", decision_at="'2026-12-08 10:30'"))

    def test_the_database_refuses_a_bad_triage_change(self):
        base = "INSERT INTO ed_triage_changes(clinic_id, visit_id, from_level, to_level, reason_code, changed_at) VALUES (1, %d, %s, %s, '%s', '2026-12-08 10:05')"
        self.refuses(base % (self.vid, 3, 3, "worse"))
        self.refuses(base % (self.vid, 0, 3, "worse"))
        self.refuses(base % (self.vid, 3, 6, "worse"))
        self.refuses(base % (self.vid, 3, 2, "mood"))
        self.conn.execute(base % (self.vid, 3, 2, "worse"))


class Privacy(Svc):
    def test_the_tables_are_registered_for_the_record_copy_and_checks(self):
        self.assertIn("ed_episodes", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["ed_triage_changes"], ("visit_id", "visits"))

    def test_the_full_record_copy_has_the_persons_episodes_and_changes_and_no_one_elses(self):
        a = self.reg()
        self.retriage(a, 2, "worse")
        data = privacy.record_data(self.conn, 1, 1)
        self.assertEqual([r["visit_id"] for r in data["ed_episodes"]], [a])
        self.assertEqual(len(data["ed_triage_changes"]), 1)
        self.assertEqual(privacy.record_data(self.conn, 1, 2)["ed_episodes"], [])
        self.assertEqual(privacy.record_data(self.conn, 1, 2)["ed_triage_changes"], [])

    def test_a_merge_moves_the_episodes_to_the_record_kept(self):
        a = self.reg(pid=2)
        self.leave(a)
        merge.merge(self.conn, self.clinic, 1, 1, 2, True)
        self.assertEqual(self.episode(a)["patient_id"], 1)

    def test_a_person_in_the_emergency_department_cannot_be_anonymised_yet(self):
        a = self.reg()
        self.assertIn("A visit is still open (planned, or the person is here now). Finish or cancel it first.", privacy.anonymise_check(self.conn, self.clinic, 1))
        self.leave(a)
        self.assertNotIn("A visit is still open (planned, or the person is here now). Finish or cancel it first.", privacy.anonymise_check(self.conn, self.clinic, 1))

    def test_anonymising_clears_the_complaint_and_keeps_the_times_level_and_mode(self):
        a = self.reg(complaint="Private words naming Ama Mensah", mode="ambulance")
        self.see(a)
        self.decide(a, "home")
        self.leave(a)
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        v, e = self.visit(a), self.episode(a)
        self.assertEqual((v["reason"], v["triage_level"]), ("", 3))
        self.assertEqual((e["arrival_mode"], e["seen_at"], e["decision"]), ("ambulance", stamp(mins(10)), "home"))


class Pages(Svc):
    """Through the screens. These use the clinic's real clock, so times are made relative to now."""

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def now(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)

    def arrived(self, minutes_ago=0, **kw):
        """An emergency visit that began some minutes ago, saved so the pages can see it."""
        vid = E.register(self.conn, self.clinic, self.user("dent"), kw.pop("pid", 1), kw.pop("level", 3), kw.pop("mode", "walk_in"),
                         kw.pop("complaint", "Chest pain"), now=self.now() - datetime.timedelta(minutes=minutes_ago), **kw)
        self.conn.commit()
        return vid

    def test_a_dentist_registers_an_arrival_from_the_persons_page_and_it_shows_on_the_board(self):
        dent = self.login("dent")
        self.post(dent, "/ed/patient/1/register", {"triage_level": "2", "arrival_mode": "ambulance", "complaint": "Swollen face", "provider_id": "1"})
        row = self.sql("SELECT v.*, e.arrival_mode FROM visits v JOIN ed_episodes e ON e.visit_id = v.id")[0]
        self.assertEqual((row["visit_type"], row["status"], row["triage_level"], row["reason"], row["arrival_mode"], row["provider_id"]),
                         ("emergency", "in", 2, "Swollen face", "ambulance", 1))
        board = self.page(dent, "/ed")
        for word in ("Ama Mensah", "Swollen face", "Ambulance", "Very urgent"):
            self.assertIn(word, board)

    def test_a_refused_arrival_shows_its_reason_and_stores_nothing(self):
        r = self.post(self.login("dent"), "/ed/patient/1/register", {"triage_level": "", "arrival_mode": "walk_in"}, follow_redirects=True)
        self.assertIn("Give a triage level from 1 (immediate) to 5 (non-urgent).", r.get_data(as_text=True))
        r = self.post(self.login("dent"), "/ed/patient/1/register", {"triage_level": "3", "arrival_mode": "taxi"}, follow_redirects=True)
        self.assertIn("Pick how the person arrived, from the list.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM visits")[0]["n"], 0)

    def test_the_provider_box_is_optional_and_not_a_number_is_ignored(self):
        self.post(self.login("dent"), "/ed/patient/1/register", {"triage_level": "3", "arrival_mode": "walk_in", "provider_id": "abc"})
        self.assertEqual(self.sql("SELECT provider_id FROM visits")[0]["provider_id"], None)

    def test_odd_or_huge_numbers_in_the_provider_box_are_ignored_and_never_crash(self):
        dent = self.login("dent")
        for odd in ("\u00b2", "\u0663", "9" * 40, "1.5", "-1", " "):
            r = self.post(dent, "/ed/patient/1/register", {"triage_level": "3", "arrival_mode": "walk_in", "provider_id": odd})
            self.assertEqual(r.status_code, 302, repr(odd))
            vid = self.sql("SELECT MAX(id) AS id FROM visits")[0]["id"]
            self.assertIsNone(self.sql("SELECT provider_id FROM visits WHERE id = ?", vid)[0]["provider_id"], repr(odd))
            V.finish(self.conn, self.clinic, 1, vid, "home", now=self.now() + datetime.timedelta(minutes=1))
            self.conn.commit()

    def test_a_back_address_that_leaves_the_site_is_not_followed(self):
        vid = self.arrived()
        dent = self.login("dent")
        r = self.post(dent, f"/ed/{vid}/retriage", {"triage_level": "1", "reason_code": "worse", "back": "https://example.org/phish"})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("example.org", r.headers["Location"])
        r = self.post(dent, f"/ed/{vid}/see", {"provider_id": "1", "back": "//example.org/phish"})
        self.assertNotIn("example.org", r.headers["Location"])
        r = self.post(dent, f"/ed/{vid}/decide", {"decision": "home", "back": "/ed/report"})
        self.assertTrue(r.headers["Location"].endswith("/ed/report"))

    def test_re_triage_through_the_page(self):
        vid = self.arrived()
        dent = self.login("dent")
        self.post(dent, f"/ed/{vid}/retriage", {"triage_level": "1", "reason_code": "worse"})
        self.assertEqual(self.sql("SELECT triage_level FROM visits")[0]["triage_level"], 1)
        r = self.post(dent, f"/ed/{vid}/retriage", {"triage_level": "1", "reason_code": "worse"}, follow_redirects=True)
        self.assertIn("The person already has that triage level.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM ed_triage_changes")[0]["n"], 1)

    def test_seeing_through_the_page_and_a_second_time_is_refused(self):
        vid = self.arrived(minutes_ago=20)
        dent = self.login("dent")
        self.post(dent, f"/ed/{vid}/see", {"provider_id": "1"})
        e = self.sql("SELECT * FROM ed_episodes")[0]
        self.assertEqual((e["seen_by_provider_id"], e["seen_recorded_by"] is not None), (1, True))
        self.assertIsNotNone(e["seen_at"])
        r = self.post(dent, f"/ed/{vid}/see", {"provider_id": "1"}, follow_redirects=True)
        self.assertIn("A clinician has already seen this person.", r.get_data(as_text=True))

    def test_seeing_with_a_typed_time(self):
        vid = self.arrived(minutes_ago=30)
        at = (self.now() - datetime.timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M")
        self.post(self.login("dent"), f"/ed/{vid}/see", {"provider_id": "1", "at": at})
        self.assertEqual(self.sql("SELECT seen_at FROM ed_episodes")[0]["seen_at"], at)

    def test_the_decision_through_the_page(self):
        vid = self.arrived(minutes_ago=30)
        dent = self.login("dent")
        r = self.post(dent, f"/ed/{vid}/decide", {"decision": "home"}, follow_redirects=True)
        self.assertIn("Record that a clinician has seen the person first.", r.get_data(as_text=True))
        self.post(dent, f"/ed/{vid}/see", {"provider_id": "1"})
        self.post(dent, f"/ed/{vid}/decide", {"decision": "admit"})
        self.assertEqual(self.sql("SELECT decision FROM ed_episodes")[0]["decision"], "admit")
        self.assertIn("Admit", self.page(dent, "/ed"))

    def test_a_change_that_is_refused_after_writing_something_is_rolled_back(self):
        from unittest import mock
        vid = self.arrived(minutes_ago=10)
        real = E.see

        def write_then_refuse(db, clinic, user, visit_id, *a, **kw):
            db.execute("UPDATE visits SET reason = 'CHANGED' WHERE id = ?", (visit_id,))
            raise E.EmergencyError("Refused after writing.")
        with mock.patch("dental_os.emergencyviews.E.see", write_then_refuse):
            r = self.post(self.login("dent"), f"/ed/{vid}/see", {"provider_id": "1"}, follow_redirects=True)
        self.assertIn("Refused after writing.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT reason FROM visits WHERE id = ?", vid)[0]["reason"], "Chest pain")
        self.assertIs(E.see, real)

    def test_the_board_marks_someone_over_target_and_counts_them(self):
        self.arrived(minutes_ago=90, level=3)
        board = self.page(self.login("dent"), "/ed")
        self.assertIn("Over target", board)
        self.assertIn("90 min", board)

    def test_the_board_does_not_mark_someone_within_target(self):
        self.arrived(minutes_ago=30, level=3)
        self.assertNotIn("Over target", self.page(self.login("dent"), "/ed"))

    def test_the_board_with_nobody_says_so(self):
        self.assertIn("Nobody is in the emergency department.", self.page(self.login("dent"), "/ed"))

    def test_words_typed_are_shown_as_plain_text(self):
        self.arrived(complaint="<b>bold</b> <script>alert(1)</script>")
        for url in ("/ed", "/ed/patient/1"):
            page = self.page(self.login("dent"), url)
            self.assertNotIn("<script>alert(1)</script>", page, url)
            self.assertIn("&lt;b&gt;bold&lt;/b&gt;", page, url)

    def test_the_persons_page_lists_their_visits_with_decision_and_changes(self):
        vid = self.arrived(minutes_ago=50)
        dent = self.login("dent")
        self.post(dent, f"/ed/{vid}/retriage", {"triage_level": "2", "reason_code": "worse"})
        self.post(dent, f"/ed/{vid}/see", {"provider_id": "1"})
        self.post(dent, f"/ed/{vid}/decide", {"decision": "refer"})
        page = self.page(dent, "/ed/patient/1")
        for word in ("Chest pain", "Refer on", "Got worse", "Walked in"):
            self.assertIn(word, page)

    def test_the_report_page_shows_the_figures(self):
        vid = self.arrived(minutes_ago=40, level=4)
        self.post(self.login("dent"), f"/ed/{vid}/see", {"provider_id": "1", "at": (self.now() - datetime.timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M")})
        today = self.now().strftime("%Y-%m-%d")
        first = (self.now() - datetime.timedelta(minutes=40)).strftime("%Y-%m-%d")     # just after midnight the arrival was yesterday
        page = self.page(self.login("dent"), f"/ed/report?start={first}&end={today}")
        self.assertIn("Arrivals", page)
        self.assertIn("30", page)                                     # door to clinician: 30 minutes

    def test_the_report_page_uses_both_dates_that_were_asked_for(self):
        self.arrived(minutes_ago=24 * 60, pid=1)
        self.arrived(minutes_ago=0, pid=2)
        dent = self.login("dent")
        today = self.now().strftime("%Y-%m-%d")
        yesterday = (self.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        self.assertIn("Arrivals: 1", self.page(dent, f"/ed/report?start={yesterday}&end={yesterday}"))
        self.assertIn("Arrivals: 1", self.page(dent, f"/ed/report?start={today}&end={today}"))
        self.assertIn("Arrivals: 2", self.page(dent, f"/ed/report?start={yesterday}&end={today}"))

    def test_registering_goes_back_to_the_persons_emergency_page(self):
        r = self.post(self.login("dent"), "/ed/patient/1/register", {"triage_level": "3", "arrival_mode": "walk_in"})
        self.assertTrue(r.headers["Location"].endswith("/ed/patient/1"), r.headers["Location"])

    def test_the_report_page_defaults_to_today_and_shows_a_bad_date_as_a_message(self):
        dent = self.login("dent")
        self.assertEqual(dent.get("/ed/report").status_code, 200)
        page = self.page(dent, "/ed/report?start=nonsense&end=2026-01-01")
        self.assertIn("Give both dates as 2026-12-31.", page)

    def test_front_desk_cannot_open_or_use_the_emergency_pages(self):
        vid = self.arrived()
        desk = self.login("desk")
        for path in ("/ed", "/ed/report", "/ed/patient/1"):
            self.assertEqual(desk.get(path).status_code, 403, path)
        for path in (f"/ed/{vid}/retriage", f"/ed/{vid}/see", f"/ed/{vid}/decide", "/ed/patient/1/register"):
            self.assertEqual(self.post(desk, path, {}).status_code, 403, path)

    def test_an_unknown_visit_or_person_is_a_404_and_another_clinics_is_too(self):
        vid = self.arrived()
        dent = self.login("dent")
        self.assertEqual(dent.get("/ed/patient/99999").status_code, 404)
        self.assertEqual(dent.get("/ed/patient/3").status_code, 404)
        self.assertEqual(self.post(dent, "/ed/patient/3/register", {"triage_level": "3", "arrival_mode": "walk_in"}).status_code, 404)
        for action in ("retriage", "see", "decide"):
            self.assertEqual(self.post(dent, f"/ed/99999/{action}", {}).status_code, 404, action)
            self.assertEqual(self.post(self.login("mgr2"), f"/ed/{vid}/{action}", {}).status_code, 404, action)

    def test_the_board_shows_nothing_from_another_clinic(self):
        self.arrived()
        self.assertNotIn("Ama Mensah", self.page(self.login("mgr2"), "/ed"))

    def test_the_links_show_for_clinical_staff_only(self):
        self.assertIn('href="/ed"', self.page(self.login("dent"), "/"))
        self.assertNotIn('href="/ed"', self.page(self.login("desk"), "/"))
        self.assertIn("/ed/patient/1", self.page(self.login("dent"), "/patients/1"))
        self.assertNotIn("/ed/patient/1", self.page(self.login("desk"), "/patients/1"))


if __name__ == "__main__":
    unittest.main()
