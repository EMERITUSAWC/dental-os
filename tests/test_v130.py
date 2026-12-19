"""v0.130: emergency department depth, step two. A clinic can set its own targets for waiting to be seen at each triage level, a clinician can record a
senior review and the request for a bed, and a stay of more than four hours can be given a reason from a fixed list. The board, the person's emergency
page and the waiting time report show them. The rules are tested on their own (service level), then the database rules, then the pages."""
import datetime
import unittest

from tests.test_v86 import Svc, NOW, TODAY, mins, stamp
from dental_os.services import audit, merge, privacy, emergency as E


class Targets(Svc):
    def setvals(self, clinic=None, user="mgr", **kw):
        values = {1: 0, 2: 10, 3: 30, 4: 90, 5: 180}
        values.update({int(k[1:]): v for k, v in kw.items()})
        return E.set_targets(self.conn, clinic or self.clinic, self.user(user), values)

    def test_a_clinic_with_no_targets_set_uses_the_manchester_ones(self):
        self.assertEqual(E.targets(self.conn, 1), {1: 0, 2: 10, 3: 60, 4: 120, 5: 240})
        self.assertEqual(E.targets(self.conn, 1), E.TARGET_MINUTES)

    def test_setting_the_targets_keeps_them_for_this_clinic_only(self):
        self.setvals()
        self.assertEqual(E.targets(self.conn, 1), {1: 0, 2: 10, 3: 30, 4: 90, 5: 180})
        self.assertEqual(E.targets(self.conn, 2), E.TARGET_MINUTES)
        self.assertEqual(self.count("ed_targets"), 5)

    def test_setting_them_again_replaces_the_values_without_adding_rows(self):
        self.setvals()
        self.setvals(t3=45)
        self.assertEqual(E.targets(self.conn, 1)[3], 45)
        self.assertEqual(self.count("ed_targets"), 5)

    def test_typed_whole_numbers_are_taken(self):
        E.set_targets(self.conn, self.clinic, self.user("mgr"), {1: "0", 2: " 15 ", 3: "30", 4: "60", 5: "120"})
        self.assertEqual(E.targets(self.conn, 1), {1: 0, 2: 15, 3: 30, 4: 60, 5: 120})

    def test_two_levels_can_share_a_target(self):
        self.setvals(t2=30, t3=30)
        self.assertEqual(E.targets(self.conn, 1)[2], 30)

    def test_the_audit_line_gives_the_numbers_and_no_typed_words(self):
        self.setvals()
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'ed.targets'").fetchone()
        self.assertEqual(row["detail"], "0,10,30,90,180")

    def refuses_targets(self, values, message):
        before = [tuple(r) for r in self.conn.execute("SELECT * FROM ed_targets ORDER BY clinic_id, level")]
        audits = self.count("audit_log", "action = 'ed.targets'")
        with self.assertRaises(E.EmergencyError) as cm:
            E.set_targets(self.conn, self.clinic, self.user("mgr"), values)
        self.assertEqual(str(cm.exception), message)
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM ed_targets ORDER BY clinic_id, level")], before)
        self.assertEqual(self.count("audit_log", "action = 'ed.targets'"), audits)

    def test_every_level_needs_a_target(self):
        self.refuses_targets({1: 0, 2: 10, 3: 30, 4: 90}, "Give a target in minutes for every triage level.")
        self.refuses_targets({1: 0, 2: 10, 3: "", 4: 90, 5: 180}, "Give a target in minutes for every triage level.")

    def test_a_target_is_a_whole_number_of_minutes(self):
        message = "A target is a whole number of minutes, from 0 to 1440."
        for bad in ("abc", "1.5", "-5", None, True, 1.5, 1441, "1441"):
            self.refuses_targets({1: 0, 2: 10, 3: bad, 4: 90, 5: 180}, message)

    def test_the_limits_are_included(self):
        E.set_targets(self.conn, self.clinic, self.user("mgr"), {1: 0, 2: 0, 3: 0, 4: 0, 5: 1440})
        self.assertEqual(E.targets(self.conn, 1)[5], 1440)

    def test_a_less_urgent_level_cannot_wait_less_than_a_more_urgent_one(self):
        self.refuses_targets({1: 0, 2: 30, 3: 20, 4: 90, 5: 180}, "A less urgent level cannot have a shorter target than a more urgent one.")
        self.refuses_targets({1: 5, 2: 4, 3: 20, 4: 90, 5: 180}, "A less urgent level cannot have a shorter target than a more urgent one.")

    def test_resetting_goes_back_to_the_manchester_targets(self):
        self.setvals()
        E.reset_targets(self.conn, self.clinic, self.user("mgr"))
        self.assertEqual(E.targets(self.conn, 1), E.TARGET_MINUTES)
        self.assertEqual(self.count("ed_targets", "clinic_id = 1"), 0)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'ed.targets_reset'").fetchone()["detail"], "Manchester targets")

    def test_resetting_one_clinic_leaves_the_other_alone(self):
        self.setvals()
        self.setvals(clinic=self.other, t3=15)
        E.reset_targets(self.conn, self.clinic, self.user("mgr"))
        self.assertEqual(E.targets(self.conn, 2)[3], 15)

    def test_the_board_judges_a_wait_against_the_clinics_own_target(self):
        a = self.reg(level=3, at=0)
        now = mins(45)
        row = E.board(self.conn, self.clinic, now=now)["waiting"][0]
        self.assertEqual((row["target_min"], row["over_target"]), (60, False))
        self.setvals()
        row = E.board(self.conn, self.clinic, now=now)["waiting"][0]
        self.assertEqual((row["id"], row["target_min"], row["over_target"]), (a, 30, True))

    def test_the_board_does_not_use_another_clinics_targets(self):
        self.reg(level=3, at=0)
        self.setvals(clinic=self.other, t2=0, t3=1)
        row = E.board(self.conn, self.clinic, now=mins(45))["waiting"][0]
        self.assertEqual((row["target_min"], row["over_target"]), (60, False))

    def test_the_report_judges_the_wait_against_the_clinics_targets_and_shows_them(self):
        a = self.reg(level=3, at=0)
        self.see(a, at=45)
        self.assertEqual(E.report(self.conn, self.clinic, TODAY, TODAY)["seen_in_target_pct"], 100.0)
        self.setvals()
        r = E.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(r["seen_in_target_pct"], 0.0)
        self.assertEqual(r["targets"], {1: 0, 2: 10, 3: 30, 4: 90, 5: 180})

    def test_a_wait_exactly_at_the_target_is_in_target_and_not_over(self):
        self.setvals()
        a = self.reg(level=3, at=0)
        self.assertFalse(E.board(self.conn, self.clinic, now=mins(30))["waiting"][0]["over_target"])
        self.see(a, at=30)
        self.assertEqual(E.report(self.conn, self.clinic, TODAY, TODAY)["seen_in_target_pct"], 100.0)


class SeniorReview(Svc):
    def setUp(self):
        super().setUp()
        self.vid = self.reg(at=0)

    def senior(self, vid=None, provider=1, at=20, **kw):
        return E.senior_review(self.conn, self.clinic, self.user("dent"), vid or self.vid, provider, now=mins(at), **kw)

    def m(self, vid=None):
        return E.milestones(self.conn, 1, vid or self.vid)

    def test_a_person_must_have_been_seen_before_a_senior_review(self):
        self.assertEqual(self.refused(self.senior, tables=("ed_milestones", "ed_episodes")), "Record that a clinician has seen the person first.")

    def test_a_senior_review_is_kept_with_who_and_when(self):
        self.see(self.vid, at=10)
        self.senior(at=25)
        m = self.m()
        self.assertEqual((m["senior_review_at"], m["senior_review_provider_id"], m["senior_review_recorded_by"] is not None), (stamp(mins(25)), 1, True))

    def test_a_typed_time_is_taken(self):
        self.see(self.vid, at=10)
        E.senior_review(self.conn, self.clinic, self.user("dent"), self.vid, 1, at=stamp(mins(30)), now=mins(40))
        self.assertEqual(self.m()["senior_review_at"], stamp(mins(30)))

    def test_it_cannot_come_before_the_person_was_seen_or_in_the_future(self):
        self.see(self.vid, at=10)
        self.assertEqual(self.refused(E.senior_review, self.conn, self.clinic, self.user("dent"), self.vid, 1, at=stamp(mins(9)), now=mins(30),
                                      tables=("ed_milestones",)), "The review cannot come before the person was seen.")
        self.assertEqual(self.refused(E.senior_review, self.conn, self.clinic, self.user("dent"), self.vid, 1, at=stamp(mins(31)), now=mins(30),
                                      tables=("ed_milestones",)), "The time cannot be in the future.")
        E.senior_review(self.conn, self.clinic, self.user("dent"), self.vid, 1, at=stamp(mins(10)), now=mins(30))

    def test_a_bad_time_is_refused_with_the_format(self):
        self.see(self.vid, at=10)
        self.assertEqual(self.refused(E.senior_review, self.conn, self.clinic, self.user("dent"), self.vid, 1, at="soon", now=mins(30),
                                      tables=("ed_milestones",)), E.TIME_HELP)

    def test_it_is_recorded_once_and_the_first_is_kept(self):
        self.see(self.vid, at=10)
        self.senior(at=20)
        self.assertEqual(self.refused(self.senior, at=30, tables=("ed_milestones",)), "A senior review has already been recorded for this person.")
        self.assertEqual(self.m()["senior_review_at"], stamp(mins(20)))

    def test_the_clinician_is_needed_and_must_be_in_this_clinic(self):
        self.see(self.vid, at=10)
        self.assertEqual(self.refused(self.senior, provider=None, tables=("ed_milestones",)), "Say which clinician gave the review.")
        self.assertEqual(self.refused(self.senior, provider=999, tables=("ed_milestones",)), "That clinician was not found in this clinic.")
        self.assertEqual(self.refused(self.senior, provider=2, tables=("ed_milestones",)), "That clinician was not found in this clinic.")

    def test_only_an_emergency_visit_that_is_going_on_can_have_one(self):
        self.see(self.vid, at=10)
        self.leave(self.vid, at=60)
        self.assertEqual(self.refused(self.senior, at=70, tables=("ed_milestones",)), "Only an emergency visit that is going on can be changed here.")
        self.assertEqual(self.refused(self.senior, vid=9999, tables=("ed_milestones",)), "That visit was not found.")

    def test_another_clinics_visit_is_never_found(self):
        self.see(self.vid, at=10)
        with self.assertRaises(E.EmergencyError):
            E.senior_review(self.conn, self.other, self.user("dent"), self.vid, 1, now=mins(20))

    def test_the_audit_line_says_what_happened(self):
        self.see(self.vid, at=10)
        self.senior()
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'ed.senior'").fetchone()
        self.assertEqual((row["object_type"], row["object_id"], row["detail"]), ("visit", self.vid, "senior review"))

    def test_the_board_row_carries_the_review_time(self):
        self.see(self.vid, at=10)
        self.senior(at=25)
        row = E.board(self.conn, self.clinic, now=mins(30))["seen"][0]
        self.assertEqual(row["senior_review_at"], stamp(mins(25)))

    def test_a_visit_with_no_milestones_has_none(self):
        self.assertIsNone(self.m())
        self.assertIsNone(E.milestones(self.conn, 1, "x"))


class BedRequest(Svc):
    def setUp(self):
        super().setUp()
        self.vid = self.reg(at=0)
        self.see(self.vid, at=10)

    def bed(self, at=40, vid=None, **kw):
        return E.request_bed(self.conn, self.clinic, self.user("dent"), vid or self.vid, now=mins(at), **kw)

    def m(self):
        return E.milestones(self.conn, 1, self.vid)

    def test_a_bed_can_only_be_asked_for_after_a_decision_to_admit(self):
        self.assertEqual(self.refused(self.bed, tables=("ed_milestones",)), "A bed can only be requested after the decision is to admit.")
        self.decide(self.vid, "home", at=30)
        self.assertEqual(self.refused(self.bed, tables=("ed_milestones",)), "A bed can only be requested after the decision is to admit.")
        self.decide(self.vid, "transfer", at=31)
        self.assertEqual(self.refused(self.bed, tables=("ed_milestones",)), "A bed can only be requested after the decision is to admit.")

    def test_the_request_is_kept_with_the_time_and_who(self):
        self.decide(self.vid, "admit", at=30)
        self.bed(at=45)
        m = self.m()
        self.assertEqual((m["bed_requested_at"], m["bed_requested_by"] is not None), (stamp(mins(45)), True))

    def test_the_time_defaults_to_now_and_a_typed_time_is_taken(self):
        self.decide(self.vid, "admit", at=30)
        E.request_bed(self.conn, self.clinic, self.user("dent"), self.vid, at=stamp(mins(35)), now=mins(50))
        self.assertEqual(self.m()["bed_requested_at"], stamp(mins(35)))

    def test_it_cannot_come_before_the_decision_or_in_the_future(self):
        self.decide(self.vid, "admit", at=30)
        self.assertEqual(self.refused(E.request_bed, self.conn, self.clinic, self.user("dent"), self.vid, at=stamp(mins(29)), now=mins(50),
                                      tables=("ed_milestones",)), "The request cannot come before the decision to admit.")
        self.assertEqual(self.refused(E.request_bed, self.conn, self.clinic, self.user("dent"), self.vid, at=stamp(mins(51)), now=mins(50),
                                      tables=("ed_milestones",)), "The time cannot be in the future.")
        E.request_bed(self.conn, self.clinic, self.user("dent"), self.vid, at=stamp(mins(30)), now=mins(50))

    def test_it_is_recorded_once(self):
        self.decide(self.vid, "admit", at=30)
        self.bed(at=40)
        self.assertEqual(self.refused(self.bed, at=50, tables=("ed_milestones",)), "A bed has already been requested for this person.")
        self.assertEqual(self.m()["bed_requested_at"], stamp(mins(40)))

    def test_the_decision_cannot_change_from_admit_once_a_bed_is_requested(self):
        self.decide(self.vid, "admit", at=30)
        self.bed(at=40)
        self.assertEqual(self.refused(self.decide, self.vid, "home", at=50, tables=("ed_episodes", "ed_milestones")),
                         "A bed has been requested, so the decision cannot change from admit.")
        self.assertEqual(self.episode(self.vid)["decision"], "admit")
        self.decide(self.vid, "admit", at=50)

    def test_the_decision_can_still_change_before_a_bed_is_requested(self):
        self.decide(self.vid, "admit", at=30)
        self.decide(self.vid, "home", at=35)
        self.assertEqual(self.episode(self.vid)["decision"], "home")

    def test_only_an_emergency_visit_that_is_going_on(self):
        self.decide(self.vid, "admit", at=30)
        self.leave(self.vid, at=60)
        self.assertEqual(self.refused(self.bed, at=70, tables=("ed_milestones",)), "Only an emergency visit that is going on can be changed here.")

    def test_another_clinics_visit_is_never_found(self):
        self.decide(self.vid, "admit", at=30)
        with self.assertRaises(E.EmergencyError):
            E.request_bed(self.conn, self.other, self.user("dent"), self.vid, now=mins(40))

    def test_the_audit_line_says_what_happened(self):
        self.decide(self.vid, "admit", at=30)
        self.bed()
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'ed.bed'").fetchone()
        self.assertEqual((row["object_type"], row["object_id"], row["detail"]), ("visit", self.vid, "bed requested"))

    def test_a_senior_review_and_a_bed_request_share_one_milestone_row(self):
        E.senior_review(self.conn, self.clinic, self.user("dent"), self.vid, 1, now=mins(20))
        self.decide(self.vid, "admit", at=30)
        self.bed()
        self.assertEqual(self.count("ed_milestones"), 1)
        m = self.m()
        self.assertEqual((m["senior_review_at"], m["bed_requested_at"]), (stamp(mins(20)), stamp(mins(40))))

    def test_the_board_row_carries_the_request_time(self):
        self.decide(self.vid, "admit", at=30)
        self.bed(at=45)
        self.assertEqual(E.board(self.conn, self.clinic, now=mins(50))["seen"][0]["bed_requested_at"], stamp(mins(45)))


class Breach(Svc):
    def setUp(self):
        super().setUp()
        self.vid = self.reg(at=0)
        self.see(self.vid, at=10)

    def breach(self, reason="waiting_bed", vid=None, **kw):
        return E.record_breach(self.conn, self.clinic, self.user("dent"), vid or self.vid, reason, now=mins(400), **kw)

    def m(self, vid=None):
        return E.milestones(self.conn, 1, vid or self.vid)

    def test_the_reasons_are_these(self):
        self.assertEqual(set(E.BREACH_REASONS), {"waiting_bed", "waiting_specialist", "waiting_results", "busy", "patient_delay", "other"})

    def test_a_reason_is_kept_for_a_stay_of_more_than_four_hours(self):
        self.leave(self.vid, at=241)
        self.breach("waiting_bed")
        m = self.m()
        self.assertEqual((m["breach_reason"], m["breach_recorded_by"] is not None), ("waiting_bed", True))
        self.assertIsNotNone(m["breach_recorded_at"])

    def test_a_stay_of_exactly_four_hours_needs_no_reason(self):
        self.leave(self.vid, at=240)
        self.assertEqual(self.refused(self.breach, tables=("ed_milestones",)), "The stay was four hours or less, so no reason is needed.")

    def test_one_minute_over_four_hours_is_a_breach(self):
        self.leave(self.vid, at=241)
        self.breach("busy")
        self.assertEqual(self.m()["breach_reason"], "busy")

    def test_a_visit_still_going_on_cannot_be_given_a_reason(self):
        self.assertEqual(self.refused(self.breach, tables=("ed_milestones",)), "Only a finished emergency visit can be given a reason.")

    def test_the_reason_must_be_from_the_list(self):
        self.leave(self.vid, at=300)
        for bad in ("", "weather", None, 3):
            self.assertEqual(self.refused(self.breach, bad, tables=("ed_milestones",)), "Pick the reason from the list.")

    def test_the_reason_can_be_changed_and_every_change_is_logged(self):
        self.leave(self.vid, at=300)
        self.breach("waiting_bed")
        self.breach("waiting_results")
        self.assertEqual(self.m()["breach_reason"], "waiting_results")
        rows = [r["detail"] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'ed.breach' ORDER BY id")]
        self.assertEqual(rows, ["waiting_bed", "waiting_results"])
        self.assertEqual(self.count("ed_milestones"), 1)

    def test_a_visit_that_is_not_an_emergency_one_cannot_be_given_a_reason(self):
        pid = 2
        vid = self.conn.execute("SELECT id FROM visits WHERE visit_type != 'emergency' LIMIT 1").fetchone()
        if vid is None:
            from dental_os.services import visits as V
            v = V.arrive(self.conn, self.clinic, 1, pid, "outpatient", now=mins(0))
            V.finish(self.conn, self.clinic, 1, v, "home", now=mins(300))
        else:
            v = vid["id"]
        self.assertEqual(self.refused(self.breach, vid=v, tables=("ed_milestones",)), "Only a finished emergency visit can be given a reason.")

    def test_a_visit_made_before_this_version_with_no_episode_can_be_given_a_reason(self):
        old = self.reg(pid=2, at=0)
        self.conn.execute("DELETE FROM ed_episodes WHERE visit_id = ?", (old,))
        self.leave(old, "left_without_being_seen", at=300)
        self.breach("busy", vid=old)
        self.assertEqual(self.m(old)["breach_reason"], "busy")

    def test_another_clinics_visit_is_never_found(self):
        self.leave(self.vid, at=300)
        with self.assertRaises(E.EmergencyError):
            E.record_breach(self.conn, self.other, self.user("dent"), self.vid, "busy", now=mins(400))

    def test_a_missing_visit_is_refused(self):
        self.assertEqual(self.refused(self.breach, vid=9999, tables=("ed_milestones",)), "That visit was not found.")

    def test_the_board_marks_someone_still_here_after_four_hours(self):
        board = E.board(self.conn, self.clinic, now=mins(241))
        self.assertTrue(board["seen"][0]["over_4h"])
        self.assertEqual(board["over_4h_count"], 1)
        board = E.board(self.conn, self.clinic, now=mins(240))
        self.assertFalse(board["seen"][0]["over_4h"])
        self.assertEqual(board["over_4h_count"], 0)

    def test_a_person_still_waiting_to_be_seen_is_also_marked_after_four_hours(self):
        waiting = self.reg(pid=2, level=5, at=0)
        board = E.board(self.conn, self.clinic, now=mins(250))
        row = [r for r in board["waiting"] if r["id"] == waiting][0]
        self.assertTrue(row["over_4h"])


class ReportNew(Svc):
    def rep(self):
        return E.report(self.conn, self.clinic, TODAY, TODAY)

    def person(self):
        n = self.count("patients") + 1
        return self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,?,?,?)",
                                 (f"R{n}", "Test", f"+23320077{n:04d}")).lastrowid

    def stay(self, minutes, reason=None, level=3, seen=10):
        vid = self.reg(pid=self.person(), level=level, at=0)
        self.see(vid, at=seen)
        self.leave(vid, at=minutes)
        if reason:
            E.record_breach(self.conn, self.clinic, self.user("dent"), vid, reason, now=mins(minutes + 5))
        return vid

    def test_an_empty_range_has_no_breaches_and_no_medians(self):
        r = self.rep()
        self.assertEqual((r["breaches"], r["breaches_explained"], r["breaches_unexplained"]), (0, 0, 0))
        self.assertEqual(r["breach_reasons"], {k: 0 for k in E.BREACH_REASONS})
        self.assertEqual((r["senior_reviews"], r["senior_review_median"], r["bed_requests"], r["bed_request_median"]), (0, None, 0, None))

    def test_breaches_are_the_finished_stays_of_more_than_four_hours(self):
        self.stay(241, "waiting_bed")
        self.stay(240)
        self.stay(600)
        r = self.rep()
        self.assertEqual((r["finished"], r["breaches"], r["breaches_explained"], r["breaches_unexplained"]), (3, 2, 1, 1))
        self.assertEqual(r["within_4h_pct"], 33.3)

    def test_the_breaches_are_counted_by_reason(self):
        self.stay(300, "waiting_bed")
        self.stay(300, "waiting_bed")
        self.stay(300, "busy")
        r = self.rep()
        self.assertEqual((r["breach_reasons"]["waiting_bed"], r["breach_reasons"]["busy"], r["breach_reasons"]["other"]), (2, 1, 0))

    def test_a_reason_on_someone_who_is_not_a_breach_in_this_range_is_not_counted(self):
        self.stay(300, "busy")
        r = E.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")
        self.assertEqual((r["breaches"], r["breach_reasons"]["busy"]), (0, 0))

    def test_another_clinics_breaches_are_not_counted(self):
        self.stay(300, "busy")
        r = E.report(self.conn, self.other, TODAY, TODAY)
        self.assertEqual((r["arrivals"], r["breaches"]), (0, 0))

    def test_door_to_senior_review_median(self):
        for wait in (20, 40, 90):
            vid = self.reg(pid=self.person(), at=0)
            self.see(vid, at=10)
            E.senior_review(self.conn, self.clinic, self.user("dent"), vid, 1, now=mins(wait))
        r = self.rep()
        self.assertEqual((r["senior_reviews"], r["senior_review_median"]), (3, 40))

    def test_decision_to_bed_request_median(self):
        for wait in (5, 15):
            vid = self.reg(pid=self.person(), at=0)
            self.see(vid, at=10)
            self.decide(vid, "admit", at=30)
            E.request_bed(self.conn, self.clinic, self.user("dent"), vid, now=mins(30 + wait))
        r = self.rep()
        self.assertEqual((r["bed_requests"], r["bed_request_median"]), (2, 10))

    def test_the_range_still_checks_the_dates(self):
        with self.assertRaises(E.EmergencyError):
            E.report(self.conn, self.clinic, "2026-12-09", "2026-12-08")


class ForPatient(Svc):
    def test_a_persons_list_carries_the_new_times_and_the_reason(self):
        vid = self.reg(at=0)
        self.see(vid, at=10)
        E.senior_review(self.conn, self.clinic, self.user("dent"), vid, 1, now=mins(20))
        self.decide(vid, "admit", at=30)
        E.request_bed(self.conn, self.clinic, self.user("dent"), vid, now=mins(40))
        self.leave(vid, at=300)
        E.record_breach(self.conn, self.clinic, self.user("dent"), vid, "waiting_bed", now=mins(310))
        row = E.for_patient(self.conn, 1, 1)[0]
        self.assertEqual((row["senior_review_at"], row["bed_requested_at"], row["breach_reason"], row["stay_min"], row["over_4h"]),
                         (stamp(mins(20)), stamp(mins(40)), "waiting_bed", 300, True))

    def test_exactly_four_hours_is_not_over_four_hours_on_the_persons_page(self):
        vid = self.reg(at=0)
        self.leave(vid, at=240)
        rows = {r["id"]: r for r in E.for_patient(self.conn, 1, 1)}
        self.assertEqual((rows[vid]["stay_min"], rows[vid]["over_4h"]), (240, False))

    def test_a_visit_with_none_of_them_has_empty_values(self):
        vid = self.reg(at=0)
        row = E.for_patient(self.conn, 1, 1)[0]
        self.assertEqual((row["senior_review_at"], row["bed_requested_at"], row["breach_reason"], row["stay_min"], row["over_4h"]), (None, None, "", None, False))
        self.assertEqual(row["id"], vid)


class DatabaseRules(Svc):
    def visit_here(self):
        vid = self.reg()
        self.conn.commit()
        return vid

    def refuses(self, sql, *args):
        with self.assertRaises(Exception):
            self.conn.execute(sql, args)
        self.conn.rollback()

    def test_a_target_must_be_a_real_level_and_a_sensible_number_of_minutes(self):
        self.refuses("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (1, 0, 10)")
        self.refuses("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (1, 6, 10)")
        self.refuses("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (1, 3, -1)")
        self.refuses("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (1, 3, 1441)")
        self.conn.execute("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (1, 3, 1440)")
        self.conn.execute("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (1, 1, 0)")

    def test_one_clinic_has_one_target_per_level(self):
        self.conn.execute("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (1, 3, 30)")
        self.conn.commit()
        self.refuses("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (1, 3, 40)")
        self.conn.execute("INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (2, 3, 40)")

    def test_a_breach_reason_must_be_from_the_list(self):
        vid = self.visit_here()
        self.refuses("INSERT INTO ed_milestones(clinic_id, visit_id, breach_reason, breach_recorded_at) VALUES (1, ?, 'weather', '2026-12-08 15:00')", vid)
        self.conn.execute("INSERT INTO ed_milestones(clinic_id, visit_id, breach_reason, breach_recorded_at) VALUES (1, ?, 'busy', '2026-12-08 15:00')", (vid,))

    def test_a_breach_reason_needs_the_time_it_was_recorded(self):
        vid = self.visit_here()
        self.refuses("INSERT INTO ed_milestones(clinic_id, visit_id, breach_reason) VALUES (1, ?, 'busy')", vid)

    def test_one_visit_has_one_milestone_row(self):
        vid = self.visit_here()
        self.conn.execute("INSERT INTO ed_milestones(clinic_id, visit_id) VALUES (1, ?)", (vid,))
        self.conn.commit()
        self.refuses("INSERT INTO ed_milestones(clinic_id, visit_id) VALUES (1, ?)", vid)

    def test_a_senior_review_time_needs_a_clinician(self):
        vid = self.visit_here()
        self.refuses("INSERT INTO ed_milestones(clinic_id, visit_id, senior_review_at) VALUES (1, ?, '2026-12-08 10:20')", vid)
        self.conn.execute("INSERT INTO ed_milestones(clinic_id, visit_id, senior_review_at, senior_review_provider_id) VALUES (1, ?, '2026-12-08 10:20', 1)", (vid,))


class Privacy(Svc):
    def test_the_tables_are_registered(self):
        self.assertEqual(privacy.CHILD["ed_milestones"], ("visit_id", "visits"))
        self.assertIn("ed_targets", privacy.NOT_RECORDS)

    def test_the_full_record_copy_has_the_persons_milestones_and_no_one_elses(self):
        a = self.reg(pid=1, at=0)
        self.see(a, at=10)
        E.senior_review(self.conn, self.clinic, self.user("dent"), a, 1, now=mins(20))
        b = self.reg(pid=2, at=0)
        self.see(b, at=10)
        E.senior_review(self.conn, self.clinic, self.user("dent"), b, 1, now=mins(20))
        data = privacy.record_data(self.conn, 1, 1)
        self.assertEqual([r["visit_id"] for r in data["ed_milestones"]], [a])
        self.assertEqual(len(privacy.record_data(self.conn, 1, 2)["ed_milestones"]), 1)
        self.assertNotIn("ed_targets", data)

    def test_a_merge_keeps_the_milestones_with_the_visit(self):
        a = self.reg(pid=2, at=0)
        self.see(a, at=10)
        E.senior_review(self.conn, self.clinic, self.user("dent"), a, 1, now=mins(20))
        self.leave(a, at=60)
        merge.merge(self.conn, self.clinic, 1, 1, 2, True)
        self.assertEqual(self.episode(a)["patient_id"], 1)
        self.assertEqual(E.milestones(self.conn, 1, a)["senior_review_at"], stamp(mins(20)))


class Pages(Svc):
    """Through the screens. These use the clinic's real clock, so times are made relative to now."""

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def now(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)

    def arrived(self, minutes_ago=0, **kw):
        vid = E.register(self.conn, self.clinic, self.user("dent"), kw.pop("pid", 1), kw.pop("level", 3), kw.pop("mode", "walk_in"),
                         kw.pop("complaint", "Chest pain"), now=self.now() - datetime.timedelta(minutes=minutes_ago), **kw)
        self.conn.commit()
        return vid

    def seen(self, minutes_ago=60, ago_seen=None):
        vid = self.arrived(minutes_ago=minutes_ago)
        E.see(self.conn, self.clinic, self.user("dent"), vid, 1, now=self.now() - datetime.timedelta(minutes=minutes_ago - 10))
        self.conn.commit()
        return vid

    def test_only_a_manager_opens_the_targets_page(self):
        self.assertEqual(self.login("dent").get("/ed/targets").status_code, 403)
        self.assertEqual(self.login("desk").get("/ed/targets").status_code, 403)
        self.assertEqual(self.login("mgr").get("/ed/targets").status_code, 200)

    def test_the_targets_page_shows_the_manchester_targets_to_start_with(self):
        page = self.page(self.login("mgr"), "/ed/targets")
        for level, minutes in E.TARGET_MINUTES.items():
            self.assertIn(f'name="t{level}" value="{minutes}"', page)

    def test_a_manager_saves_the_targets(self):
        c = self.login("mgr")
        r = self.post(c, "/ed/targets", {"t1": "0", "t2": "10", "t3": "30", "t4": "90", "t5": "180"}, follow_redirects=True)
        self.assertIn("The targets are saved.", r.get_data(as_text=True))
        self.assertEqual(E.targets(self.conn, 1)[3], 30)
        self.assertIn('name="t3" value="30"', self.page(c, "/ed/targets"))

    def test_a_refused_target_shows_the_reason_and_stores_nothing(self):
        c = self.login("mgr")
        r = self.post(c, "/ed/targets", {"t1": "0", "t2": "50", "t3": "30", "t4": "90", "t5": "180"}, follow_redirects=True)
        self.assertIn("A less urgent level cannot have a shorter target than a more urgent one.", r.get_data(as_text=True))
        self.assertEqual(self.count("ed_targets"), 0)

    def test_a_blank_box_is_refused(self):
        r = self.post(self.login("mgr"), "/ed/targets", {"t1": "0", "t2": "10", "t3": "", "t4": "90", "t5": "180"}, follow_redirects=True)
        self.assertIn("Give a target in minutes for every triage level.", r.get_data(as_text=True))

    def test_a_dentist_cannot_save_or_reset_targets(self):
        c = self.login("dent")
        self.assertEqual(self.post(c, "/ed/targets", {"t1": "0", "t2": "10", "t3": "30", "t4": "90", "t5": "180"}).status_code, 403)
        self.assertEqual(self.post(c, "/ed/targets/reset").status_code, 403)
        self.assertEqual(self.count("ed_targets"), 0)

    def test_a_manager_resets_the_targets(self):
        c = self.login("mgr")
        self.post(c, "/ed/targets", {"t1": "0", "t2": "10", "t3": "30", "t4": "90", "t5": "180"})
        r = self.post(c, "/ed/targets/reset", follow_redirects=True)
        self.assertIn("The targets are back to the Manchester ones.", r.get_data(as_text=True))
        self.assertEqual(self.count("ed_targets"), 0)

    def test_the_board_uses_the_clinics_targets_and_the_report_shows_them(self):
        self.arrived(minutes_ago=45, level=3)
        c = self.login("mgr")
        self.assertNotIn("Over target", self.page(c, "/ed"))
        self.post(c, "/ed/targets", {"t1": "0", "t2": "10", "t3": "30", "t4": "90", "t5": "180"})
        board = self.page(c, "/ed")
        self.assertIn("Over target", board)
        self.assertIn("Target 30 min", board)
        today = self.now().strftime("%Y-%m-%d")
        yesterday = (self.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        report = self.page(c, f"/ed/report?start={yesterday}&end={today}")
        self.assertIn("<td>30</td>", report)

    def test_the_board_links_managers_to_the_targets_page_and_nobody_else(self):
        self.assertIn("/ed/targets", self.page(self.login("mgr"), "/ed"))
        self.assertNotIn("/ed/targets", self.page(self.login("dent"), "/ed"))

    def test_a_dentist_records_a_senior_review_through_the_board(self):
        vid = self.seen()
        c = self.login("dent")
        self.assertIn("Senior review", self.page(c, "/ed"))
        r = self.post(c, f"/ed/{vid}/senior", {"provider_id": "1"}, follow_redirects=True)
        self.assertIn("The senior review is recorded.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT senior_review_provider_id FROM ed_milestones")[0][0], 1)
        r = self.post(c, f"/ed/{vid}/senior", {"provider_id": "1"}, follow_redirects=True)
        self.assertIn("A senior review has already been recorded for this person.", r.get_data(as_text=True))

    def test_the_senior_review_box_is_not_offered_before_the_person_is_seen(self):
        self.arrived(minutes_ago=30)
        self.assertNotIn("Record senior review", self.page(self.login("dent"), "/ed"))

    def test_the_bed_request_is_offered_after_a_decision_to_admit_and_recorded(self):
        vid = self.seen()
        c = self.login("dent")
        self.assertNotIn("Request a bed", self.page(c, "/ed"))
        self.post(c, f"/ed/{vid}/decide", {"decision": "admit"})
        self.assertIn("Request a bed", self.page(c, "/ed"))
        r = self.post(c, f"/ed/{vid}/bed", {}, follow_redirects=True)
        self.assertIn("The bed request is recorded.", r.get_data(as_text=True))
        board = self.page(c, "/ed")
        self.assertNotIn("Request a bed", board)
        self.assertIn("Bed requested", board)

    def test_a_bed_request_with_the_wrong_decision_is_refused_with_its_reason(self):
        vid = self.seen()
        c = self.login("dent")
        self.post(c, f"/ed/{vid}/decide", {"decision": "home"})
        r = self.post(c, f"/ed/{vid}/bed", {}, follow_redirects=True)
        self.assertIn("A bed can only be requested after the decision is to admit.", r.get_data(as_text=True))
        self.assertEqual(self.count("ed_milestones"), 0)

    def test_front_desk_cannot_use_any_new_action(self):
        vid = self.seen()
        desk = self.login("desk")
        for url, data in ((f"/ed/{vid}/senior", {"provider_id": "1"}), (f"/ed/{vid}/bed", {}), (f"/ed/{vid}/breach", {"reason_code": "busy"})):
            self.assertEqual(self.post(desk, url, data).status_code, 403, url)
        self.assertEqual(self.count("ed_milestones"), 0)

    def test_a_missing_visit_is_a_404_for_every_new_action(self):
        c = self.login("dent")
        for url, data in (("/ed/99999/senior", {"provider_id": "1"}), ("/ed/99999/bed", {}), ("/ed/99999/breach", {"reason_code": "busy"})):
            self.assertEqual(self.post(c, url, data).status_code, 404, url)

    def test_a_breach_reason_is_given_from_the_persons_emergency_page(self):
        vid = self.arrived(minutes_ago=300)
        c = self.login("dent")
        self.post(c, f"/ed/{vid}/see", {"provider_id": "1"})
        V = __import__("dental_os.services.visits", fromlist=["x"])
        V.finish(self.conn, self.clinic, 1, vid, "home", now=self.now())
        self.conn.commit()
        page = self.page(c, "/ed/patient/1")
        self.assertIn("Over four hours", page)
        self.assertIn("Reason for the long stay", page)
        r = self.post(c, f"/ed/{vid}/breach", {"reason_code": "waiting_bed"}, follow_redirects=True)
        self.assertIn("The reason is recorded.", r.get_data(as_text=True))
        self.assertIn("Waiting for a bed", self.page(c, "/ed/patient/1"))

    def test_a_breach_reason_for_a_short_stay_is_refused(self):
        vid = self.arrived(minutes_ago=30)
        c = self.login("dent")
        V = __import__("dental_os.services.visits", fromlist=["x"])
        V.finish(self.conn, self.clinic, 1, vid, "home", now=self.now())
        self.conn.commit()
        r = self.post(c, f"/ed/{vid}/breach", {"reason_code": "busy"}, follow_redirects=True)
        self.assertIn("The stay was four hours or less, so no reason is needed.", r.get_data(as_text=True))

    def test_the_report_shows_breaches_and_the_two_new_medians(self):
        vid = self.arrived(minutes_ago=300)
        E.see(self.conn, self.clinic, self.user("dent"), vid, 1, now=self.now() - datetime.timedelta(minutes=290))
        E.senior_review(self.conn, self.clinic, self.user("dent"), vid, 1, now=self.now() - datetime.timedelta(minutes=270))
        V = __import__("dental_os.services.visits", fromlist=["x"])
        V.finish(self.conn, self.clinic, 1, vid, "home", now=self.now())
        E.record_breach(self.conn, self.clinic, self.user("dent"), vid, "waiting_specialist", now=self.now())
        self.conn.commit()
        c = self.login("dent")
        first = (self.now() - datetime.timedelta(minutes=300)).strftime("%Y-%m-%d")
        page = self.page(c, f"/ed/report?start={first}&end={self.now().strftime('%Y-%m-%d')}")
        self.assertIn("Stays of more than four hours", page)
        self.assertIn("Waiting for a specialist review", page)
        self.assertIn("Median time to a senior review (min)", page)


    def test_the_senior_review_form_goes_once_a_review_is_recorded(self):
        vid = self.seen()
        c = self.login("dent")
        self.assertIn("Record senior review", self.page(c, "/ed"))
        r = self.post(c, f"/ed/{vid}/senior", {"provider_id": "1"}, follow_redirects=True)
        self.assertIn("The senior review is recorded.", r.get_data(as_text=True))
        board = self.page(c, "/ed")
        self.assertNotIn("Record senior review", board)
        self.assertIn("Senior review", board)

    def test_the_board_flags_only_a_person_here_for_more_than_four_hours(self):
        c = self.login("dent")
        self.arrived(minutes_ago=30)
        self.assertNotIn("Over four hours", self.page(c, "/ed"))
        self.arrived(minutes_ago=250, pid=2)
        self.assertIn("Over four hours", self.page(c, "/ed"))

    def test_the_persons_page_asks_for_a_reason_only_after_a_long_stay(self):
        c = self.login("dent")
        vid = self.arrived(minutes_ago=100)
        self.post(c, f"/ed/{vid}/see", {"provider_id": "1"})
        V = __import__("dental_os.services.visits", fromlist=["x"])
        V.finish(self.conn, self.clinic, 1, vid, "home", now=self.now())
        self.conn.commit()
        page = self.page(c, "/ed/patient/1")
        self.assertNotIn("Over four hours", page)
        self.assertNotIn("Reason for the long stay", page)

    def test_the_senior_review_median_sits_in_its_own_row_of_the_report(self):
        vid = self.arrived(minutes_ago=100)
        E.see(self.conn, self.clinic, self.user("dent"), vid, 1, now=self.now() - datetime.timedelta(minutes=90))
        E.senior_review(self.conn, self.clinic, self.user("dent"), vid, 1, now=self.now() - datetime.timedelta(minutes=70))
        V = __import__("dental_os.services.visits", fromlist=["x"])
        V.finish(self.conn, self.clinic, 1, vid, "home", now=self.now())
        self.conn.commit()
        first = (self.now() - datetime.timedelta(minutes=100)).strftime("%Y-%m-%d")
        page = self.page(self.login("dent"), f"/ed/report?start={first}&end={self.now().strftime('%Y-%m-%d')}")
        self.assertRegex(page, r"Median time to a senior review \(min\)</td><td>30</td>")
        self.assertNotRegex(page, r"bed request \(min\)</td><td>30</td>")


if __name__ == "__main__":
    unittest.main()
