"""v0.81: wards and beds. A clinic sets up wards and beds; a person who is here as an inpatient, day case or emergency is put in a bed,
moved, and leaves it. A bed holds one person at a time, and a finished visit never keeps a bed.
The rules are tested on their own (service level) and then through the pages."""
import datetime
import unittest

from tests.test_v04 import Base
from dental_os.services import merge, privacy, visits as V, wards as W

NOW = datetime.datetime(2026, 12, 8, 10, 0)
TODAY = "2026-12-08"


def at(hhmm, day=TODAY):
    return f"{day} {hhmm}"


class Service(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def ward(self, name="Ward A", kind="general", clinic=None):
        return W.add_ward(self.conn, clinic or self.clinic, 1, name, kind)

    def bed(self, wid=None, label="B1"):
        return W.add_bed(self.conn, self.clinic, 1, wid or self.ward(), label)

    def stay(self, pid=1, kind="inpatient", **kw):
        """A person who is here, as an inpatient unless said otherwise."""
        extra = {"triage_level": 3} if kind == "emergency" else {}
        return V.arrive(self.conn, self.clinic, 1, pid, kind, now=NOW, **extra, **kw)

    def assign(self, vid, bid, **kw):
        return W.assign(self.conn, self.clinic, 1, vid, bid, now=kw.pop("now", NOW), **kw)

    def stays(self, vid=None):
        sql = "SELECT * FROM bed_stays" + (" WHERE visit_id = ?" if vid else "") + " ORDER BY id"
        return self.conn.execute(sql, (vid,) if vid else ()).fetchall()

    def refused(self, table, fn, *a, **kw):
        before = self.count(table)
        with self.assertRaises(W.WardError) as cm:
            fn(*a, **kw)
        self.assertEqual(self.count(table), before, "a refused request must store nothing")
        return str(cm.exception)


class SettingUp(Service):
    def test_a_ward_is_stored_with_its_kind(self):
        wid = self.ward("Surgical Ward", "surgical")
        r = self.conn.execute("SELECT * FROM wards WHERE id = ?", (wid,)).fetchone()
        self.assertEqual((r["clinic_id"], r["name"], r["kind"], r["active"]), (1, "Surgical Ward", "surgical", 1))

    def test_the_kinds_of_ward_are_fixed(self):
        self.assertEqual(set(W.KINDS), {"general", "surgical", "maternity", "paediatric", "intensive_care", "day_unit", "emergency"})
        self.refused("wards", W.add_ward, self.conn, self.clinic, 1, "Odd Ward", "spa")

    def test_a_ward_needs_a_name_of_sensible_length(self):
        self.refused("wards", W.add_ward, self.conn, self.clinic, 1, "   ", "general")
        self.refused("wards", W.add_ward, self.conn, self.clinic, 1, "x" * 61, "general")
        self.assertTrue(self.ward("x" * 60))

    def test_the_limits_match_the_messages_written_out_in_full(self):
        self.assertEqual((W.MAX_NAME, W.MAX_LABEL, W.MAX_BEDS_AT_ONCE), (60, 20, 100))
        self.assertIn("60", self.refused("wards", W.add_ward, self.conn, self.clinic, 1, "x" * 61, "general"))
        self.assertIn("20", self.refused("beds", W.add_bed, self.conn, self.clinic, 1, self.ward(), "x" * 21))
        self.assertIn("100", self.refused("beds", W.add_beds, self.conn, self.clinic, 1, self.ward("Ward Z"), "B", 101))

    def test_a_ward_name_is_used_once_in_a_clinic_whatever_the_letter_case(self):
        self.ward("Ward A")
        self.refused("wards", W.add_ward, self.conn, self.clinic, 1, "ward a", "general")
        self.refused("wards", W.add_ward, self.conn, self.clinic, 1, "  WARD A ", "surgical")

    def test_two_clinics_may_use_the_same_ward_name(self):
        self.ward("Ward A")
        self.ward("Ward A", clinic=self.other)
        self.assertEqual(self.count("wards", "name = 'Ward A'"), 2)

    def test_a_ward_can_be_renamed_and_its_kind_changed(self):
        wid = self.ward("Ward A")
        W.update_ward(self.conn, self.clinic, 1, wid, "Ward Alpha", "maternity")
        r = self.conn.execute("SELECT name, kind FROM wards WHERE id = ?", (wid,)).fetchone()
        self.assertEqual((r["name"], r["kind"]), ("Ward Alpha", "maternity"))
        other = self.ward("Ward B")
        self.refused("wards", W.update_ward, self.conn, self.clinic, 1, other, "WARD ALPHA", "general")
        W.update_ward(self.conn, self.clinic, 1, wid, "ward alpha", "maternity")   # its own name, in other letters, is fine

    def test_a_bed_belongs_to_a_ward_and_has_a_label(self):
        wid = self.ward()
        bid = W.add_bed(self.conn, self.clinic, 1, wid, " B1 ")
        r = self.conn.execute("SELECT * FROM beds WHERE id = ?", (bid,)).fetchone()
        self.assertEqual((r["clinic_id"], r["ward_id"], r["label"], r["active"]), (1, wid, "B1", 1))

    def test_a_bed_label_is_used_once_in_a_ward_but_may_repeat_in_another(self):
        a, b = self.ward("Ward A"), self.ward("Ward B")
        W.add_bed(self.conn, self.clinic, 1, a, "B1")
        self.refused("beds", W.add_bed, self.conn, self.clinic, 1, a, "b1")
        self.refused("beds", W.add_bed, self.conn, self.clinic, 1, a, "")
        self.refused("beds", W.add_bed, self.conn, self.clinic, 1, a, "x" * 21)
        W.add_bed(self.conn, self.clinic, 1, b, "B1")

    def test_a_bed_cannot_go_into_another_clinics_ward(self):
        theirs = self.ward("Their ward", clinic=self.other)
        self.assertIn("not found", self.refused("beds", W.add_bed, self.conn, self.clinic, 1, theirs, "B1").lower())

    def test_several_beds_are_added_in_one_step(self):
        wid = self.ward()
        ids = W.add_beds(self.conn, self.clinic, 1, wid, "Bed ", 3)
        labels = [r["label"] for r in self.conn.execute("SELECT label FROM beds WHERE ward_id = ? ORDER BY id", (wid,))]
        self.assertEqual((len(ids), labels), (3, ["Bed 1", "Bed 2", "Bed 3"]))

    def test_adding_several_beds_never_half_finishes(self):
        wid = self.ward()
        W.add_beds(self.conn, self.clinic, 1, wid, "B", 2)
        self.refused("beds", W.add_beds, self.conn, self.clinic, 1, wid, "B", 3)       # B1 and B2 exist, so B1..B3 would clash
        self.assertEqual(self.count("beds"), 2)
        for bad in (0, 101, "x", None):
            self.refused("beds", W.add_beds, self.conn, self.clinic, 1, wid, "C", bad)

    def test_a_batch_of_beds_keeps_every_label_within_the_limit(self):
        wid = self.ward()
        W.add_beds(self.conn, self.clinic, 1, wid, "x" * 18, 9)                        # x...x1 to x...x9 is 19 characters: fine
        self.assertEqual(self.count("beds"), 9)
        wid2 = self.ward("Ward Y")
        self.assertIn("20", self.refused("beds", W.add_beds, self.conn, self.clinic, 1, wid2, "z" * 19, 10))  # z...z10 is 21: refused, none added
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM beds WHERE ward_id = ?", (wid2,)).fetchone()[0], 0)

    def test_a_bed_or_ward_is_taken_out_of_use_only_when_empty(self):
        wid = self.ward()
        bid = W.add_bed(self.conn, self.clinic, 1, wid, "B1")
        vid = self.stay()
        self.assign(vid, bid)
        self.refused("beds", W.set_bed_active, self.conn, self.clinic, 1, bid, False)
        self.refused("wards", W.set_ward_active, self.conn, self.clinic, 1, wid, False)
        self.assertEqual(self.conn.execute("SELECT active FROM beds WHERE id = ?", (bid,)).fetchone()[0], 1)
        W.release(self.conn, self.clinic, 1, vid, now=NOW)
        W.set_bed_active(self.conn, self.clinic, 1, bid, False)
        W.set_ward_active(self.conn, self.clinic, 1, wid, False)
        self.assertEqual(self.conn.execute("SELECT active FROM beds WHERE id = ?", (bid,)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT active FROM wards WHERE id = ?", (wid,)).fetchone()[0], 0)
        W.set_ward_active(self.conn, self.clinic, 1, wid, True)
        W.set_bed_active(self.conn, self.clinic, 1, bid, True)
        self.assertEqual(self.conn.execute("SELECT active FROM beds WHERE id = ?", (bid,)).fetchone()[0], 1)

    def test_another_clinics_ward_or_bed_is_not_found(self):
        theirs = self.ward("Theirs", clinic=self.other)
        other_bed = W.add_bed(self.conn, self.other, 5, theirs, "B1")
        for fn in (lambda: W.update_ward(self.conn, self.clinic, 1, theirs, "Mine now", "general"),
                   lambda: W.set_ward_active(self.conn, self.clinic, 1, theirs, False),
                   lambda: W.set_bed_active(self.conn, self.clinic, 1, other_bed, False)):
            with self.assertRaises(W.WardError):
                fn()
        self.assertEqual(self.conn.execute("SELECT name FROM wards WHERE id = ?", (theirs,)).fetchone()[0], "Theirs")
        self.assertIsNone(W.get_ward(self.conn, 1, theirs))
        self.assertIsNone(W.get_bed(self.conn, 1, other_bed))


class Assigning(Service):
    def test_an_inpatient_is_put_in_a_bed(self):
        bid, vid = self.bed(), self.stay()
        sid = self.assign(vid, bid)
        r = self.conn.execute("SELECT * FROM bed_stays WHERE id = ?", (sid,)).fetchone()
        self.assertEqual((r["clinic_id"], r["visit_id"], r["bed_id"], r["started_at"], r["ended_at"]), (1, vid, bid, at("10:00"), None))

    def test_inpatients_day_cases_and_emergencies_may_have_a_bed_but_outpatients_may_not(self):
        wid = self.ward()
        for pid, kind in ((1, "inpatient"), (2, "day_case")):
            self.assign(self.stay(pid, kind), W.add_bed(self.conn, self.clinic, 1, wid, f"B{pid}"))
        ed = self.stay(1, "emergency")
        self.assign(ed, W.add_bed(self.conn, self.clinic, 1, wid, "Bay"))
        out = self.stay(2, "outpatient")
        msg = self.refused("bed_stays", self.assign, out, W.add_bed(self.conn, self.clinic, 1, wid, "B9"))
        self.assertIn("outpatient", msg.lower())

    def test_only_a_person_who_is_here_can_have_a_bed(self):
        bid = self.bed()
        planned = V.plan(self.conn, self.clinic, 1, 1, "inpatient", at("14:00"), now=NOW)
        self.assertIn("here", self.refused("bed_stays", self.assign, planned, bid).lower())
        vid = self.stay(2)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW + datetime.timedelta(hours=1))
        self.refused("bed_stays", self.assign, vid, bid, now=NOW + datetime.timedelta(hours=2))

    def test_a_bed_holds_one_person_at_a_time(self):
        bid = self.bed()
        self.assign(self.stay(1), bid)
        msg = self.refused("bed_stays", self.assign, self.stay(2), bid)
        self.assertIn("taken", msg.lower())

    def test_a_person_has_one_bed_at_a_time(self):
        wid = self.ward()
        first, second = W.add_bed(self.conn, self.clinic, 1, wid, "B1"), W.add_bed(self.conn, self.clinic, 1, wid, "B2")
        vid = self.stay()
        self.assign(vid, first)
        self.assertIn("move", self.refused("bed_stays", self.assign, vid, second).lower())

    def test_a_bed_out_of_use_or_in_a_ward_out_of_use_cannot_be_given(self):
        wid = self.ward()
        bid = W.add_bed(self.conn, self.clinic, 1, wid, "B1")
        W.set_bed_active(self.conn, self.clinic, 1, bid, False)
        vid = self.stay()
        self.refused("bed_stays", self.assign, vid, bid)
        W.set_bed_active(self.conn, self.clinic, 1, bid, True)
        W.set_ward_active(self.conn, self.clinic, 1, wid, False)
        self.refused("bed_stays", self.assign, vid, bid)

    def test_another_clinics_bed_or_visit_is_not_found(self):
        theirs = W.add_bed(self.conn, self.other, 5, self.ward("Theirs", clinic=self.other), "B1")
        vid = self.stay()
        self.refused("bed_stays", self.assign, vid, theirs)
        mine = self.bed()
        foreign = V.arrive(self.conn, self.other, 5, 3, "inpatient", now=NOW)
        self.refused("bed_stays", self.assign, foreign, mine)
        self.assertEqual(self.count("bed_stays"), 0)

    def test_a_visit_or_bed_that_does_not_exist_is_refused_cleanly(self):
        self.refused("bed_stays", self.assign, 999, self.bed())
        self.refused("bed_stays", self.assign, self.stay(), 999)
        self.refused("bed_stays", self.assign, "x", None)


class Moving(Service):
    def test_a_move_ends_the_old_bed_and_starts_the_new_one_at_the_same_minute(self):
        wid = self.ward()
        a, b = W.add_bed(self.conn, self.clinic, 1, wid, "B1"), W.add_bed(self.conn, self.clinic, 1, wid, "B2")
        vid = self.stay()
        self.assign(vid, a)
        later = NOW + datetime.timedelta(hours=3)
        W.move(self.conn, self.clinic, 1, vid, b, now=later)
        rows = self.stays(vid)
        self.assertEqual([(r["bed_id"], r["started_at"], r["ended_at"]) for r in rows], [(a, at("10:00"), at("13:00")), (b, at("13:00"), None)])

    def test_the_old_bed_is_free_again_after_a_move(self):
        wid = self.ward()
        a, b = W.add_bed(self.conn, self.clinic, 1, wid, "B1"), W.add_bed(self.conn, self.clinic, 1, wid, "B2")
        v1 = self.stay(1)
        self.assign(v1, a)
        W.move(self.conn, self.clinic, 1, v1, b, now=NOW + datetime.timedelta(hours=1))
        self.assign(self.stay(2), a, now=NOW + datetime.timedelta(hours=2))
        self.assertEqual(self.count("bed_stays", "ended_at IS NULL"), 2)

    def test_a_refused_move_changes_nothing(self):
        wid = self.ward()
        a, b, c = (W.add_bed(self.conn, self.clinic, 1, wid, n) for n in ("B1", "B2", "B3"))
        v1, v2 = self.stay(1), self.stay(2)
        self.assign(v1, a)
        self.assign(v2, b)
        for target in (b, a, 999):                        # taken by someone else, the bed they are in already, a bed that is not there
            self.refused("bed_stays", W.move, self.conn, self.clinic, 1, v1, target, now=NOW + datetime.timedelta(hours=1))
            self.assertEqual([(r["bed_id"], r["ended_at"]) for r in self.stays(v1)], [(a, None)])
        W.set_bed_active(self.conn, self.clinic, 1, c, False)
        self.refused("bed_stays", W.move, self.conn, self.clinic, 1, v1, c, now=NOW + datetime.timedelta(hours=1))
        self.assertEqual([(r["bed_id"], r["ended_at"]) for r in self.stays(v1)], [(a, None)])

    def test_only_a_person_who_has_a_bed_can_be_moved(self):
        bid = self.bed()
        self.assertIn("no bed", self.refused("bed_stays", W.move, self.conn, self.clinic, 1, self.stay(), bid, now=NOW).lower())

    def test_a_move_cannot_go_back_before_the_stay_began(self):
        wid = self.ward()
        a, b = W.add_bed(self.conn, self.clinic, 1, wid, "B1"), W.add_bed(self.conn, self.clinic, 1, wid, "B2")
        vid = self.stay()
        self.assign(vid, a, now=NOW + datetime.timedelta(hours=2))
        self.refused("bed_stays", W.move, self.conn, self.clinic, 1, vid, b, now=NOW)


class Releasing(Service):
    def test_a_bed_is_released(self):
        bid, vid = self.bed(), self.stay()
        self.assign(vid, bid)
        W.release(self.conn, self.clinic, 1, vid, now=NOW + datetime.timedelta(hours=5))
        self.assertEqual(self.stays(vid)[0]["ended_at"], at("15:00"))
        self.assign(self.stay(2), bid, now=NOW + datetime.timedelta(hours=6))

    def test_a_release_may_be_dated_earlier_but_not_before_the_start_or_in_the_future(self):
        bid, vid = self.bed(), self.stay()
        self.assign(vid, bid, now=NOW + datetime.timedelta(hours=1))
        later = NOW + datetime.timedelta(hours=4)
        self.refused("bed_stays", W.release, self.conn, self.clinic, 1, vid, at=at("10:30"), now=later)     # before the 11:00 start
        self.refused("bed_stays", W.release, self.conn, self.clinic, 1, vid, at=at("18:00"), now=later)     # after now
        self.refused("bed_stays", W.release, self.conn, self.clinic, 1, vid, at="not a time", now=later)
        self.assertIsNone(self.stays(vid)[0]["ended_at"])
        W.release(self.conn, self.clinic, 1, vid, at=at("12:15"), now=later)
        self.assertEqual(self.stays(vid)[0]["ended_at"], at("12:15"))

    def test_only_a_person_who_has_a_bed_can_release_it(self):
        self.assertIn("no bed", self.refused("bed_stays", W.release, self.conn, self.clinic, 1, self.stay(), now=NOW).lower())

    def test_finishing_the_visit_releases_the_bed_at_the_moment_the_person_left(self):
        bid, vid = self.bed(), self.stay()
        self.assign(vid, bid)
        V.finish(self.conn, self.clinic, 1, vid, "home", at=at("13:30"), now=NOW + datetime.timedelta(hours=5))
        self.assertEqual(self.stays(vid)[0]["ended_at"], at("13:30"))
        self.assign(self.stay(2), bid, now=NOW + datetime.timedelta(hours=6))

    def test_admitting_from_the_emergency_department_frees_the_bay_and_leaves_the_new_stay_waiting_for_a_bed(self):
        wid = self.ward("Emergency", "emergency")
        bay = W.add_bed(self.conn, self.clinic, 1, wid, "Bay 1")
        ed = self.stay(1, "emergency")
        self.assign(ed, bay)
        later = NOW + datetime.timedelta(hours=2)
        inpatient = V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=later)
        self.assertEqual(self.stays(ed)[0]["ended_at"], at("12:00"))
        self.assertEqual(self.stays(inpatient), [])
        self.assertEqual([w["visit_id"] for w in W.board(self.conn, self.clinic, now=later)["waiting"]], [inpatient])

    def test_a_bed_is_never_let_go_before_it_was_taken_even_if_the_visit_is_dated_earlier(self):
        bid, vid = self.bed(), self.stay()
        self.assign(vid, bid, now=NOW + datetime.timedelta(hours=4))                       # the bed is given at 14:00
        V.finish(self.conn, self.clinic, 1, vid, "home", at=at("12:00"), now=NOW + datetime.timedelta(hours=5))   # but the visit says they left at 12:00
        self.assertEqual((self.stays(vid)[0]["started_at"], self.stays(vid)[0]["ended_at"]), (at("14:00"), at("14:00")))

    def test_a_visit_without_a_bed_still_finishes_as_before(self):
        vid = self.stay()
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW + datetime.timedelta(hours=1))
        self.assertEqual(self.count("bed_stays"), 0)

    def test_finishing_one_persons_visit_never_touches_another_persons_bed(self):
        wid = self.ward()
        a, b = W.add_bed(self.conn, self.clinic, 1, wid, "B1"), W.add_bed(self.conn, self.clinic, 1, wid, "B2")
        v1, v2 = self.stay(1), self.stay(2)
        self.assign(v1, a)
        self.assign(v2, b)
        V.finish(self.conn, self.clinic, 1, v1, "home", now=NOW + datetime.timedelta(hours=1))
        self.assertIsNone(self.stays(v2)[0]["ended_at"])


class Boards(Service):
    def test_each_ward_shows_its_beds_who_is_in_them_and_the_counts(self):
        wid = self.ward("Ward A")
        a, b, c = (W.add_bed(self.conn, self.clinic, 1, wid, n) for n in ("B1", "B2", "B3"))
        W.set_bed_active(self.conn, self.clinic, 1, c, False)
        self.assign(self.stay(1), a)
        board = W.board(self.conn, self.clinic, now=NOW + datetime.timedelta(days=2))
        ward = board["wards"][0]
        self.assertEqual((ward["name"], ward["total"], ward["occupied"], ward["free"]), ("Ward A", 2, 1, 1))
        beds = {x["label"]: x for x in ward["beds"]}
        self.assertEqual(beds["B1"]["occupant"]["name"], "Ama Mensah")
        self.assertEqual(beds["B1"]["occupant"]["days"], 2)
        self.assertIsNone(beds["B2"]["occupant"])
        self.assertEqual(beds["B3"]["active"], 0)

    def test_wards_are_listed_by_name_and_only_this_clinics_are_shown(self):
        self.ward("Ward B")
        self.ward("Ward A")
        self.ward("Theirs", clinic=self.other)
        self.assertEqual([w["name"] for w in W.board(self.conn, self.clinic, now=NOW)["wards"]], ["Ward A", "Ward B"])

    def test_wards_are_listed_by_name_without_regard_to_letter_case(self):
        for name in ("Zulu", "bravo", "Alpha", "charlie"):
            self.ward(name)
        self.assertEqual([w["name"] for w in W.board(self.conn, self.clinic, now=NOW)["wards"]], ["Alpha", "bravo", "charlie", "Zulu"])

    def test_the_waiting_list_is_inpatients_without_a_bed_longest_first(self):
        bid = self.bed()
        first = self.stay(1)
        second = V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=NOW - datetime.timedelta(hours=3))
        self.assign(first, bid)
        W.release(self.conn, self.clinic, 1, first, now=NOW)
        waiting = W.board(self.conn, self.clinic, now=NOW + datetime.timedelta(hours=1))["waiting"]
        self.assertEqual([w["visit_id"] for w in waiting], [second, first])
        self.assertEqual(waiting[0]["name"], "Kofi Young")

    def test_the_waiting_list_leaves_out_people_with_beds_outpatients_and_those_who_have_gone(self):
        bid = self.bed()
        with_bed = self.stay(1)
        self.assign(with_bed, bid)
        self.stay(2, "outpatient")
        gone = V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=NOW)
        V.finish(self.conn, self.clinic, 1, gone, "home", now=NOW + datetime.timedelta(hours=1))
        self.assertEqual(W.board(self.conn, self.clinic, now=NOW + datetime.timedelta(hours=2))["waiting"], [])

    def test_day_cases_and_emergencies_without_a_bed_are_listed_apart_from_the_inpatient_waiting_list(self):
        day, ed = self.stay(1, "day_case"), self.stay(2, "emergency")
        self.stay(1, "outpatient")
        board = W.board(self.conn, self.clinic, now=NOW + datetime.timedelta(minutes=30))
        self.assertEqual(board["waiting"], [])
        self.assertEqual(sorted((o["visit_id"], o["visit_type"]) for o in board["others"]), sorted([(day, "day_case"), (ed, "emergency")]))
        self.assign(ed, self.bed(), now=NOW + datetime.timedelta(minutes=10))
        self.assertEqual([o["visit_id"] for o in W.board(self.conn, self.clinic, now=NOW + datetime.timedelta(minutes=30))["others"]], [day])

    def test_another_clinics_people_never_appear(self):
        V.arrive(self.conn, self.other, 5, 3, "inpatient", now=NOW)
        self.assertEqual(W.board(self.conn, self.clinic, now=NOW)["waiting"], [])

    def test_the_history_of_a_stay_lists_every_bed_in_order(self):
        wid = self.ward("Ward A")
        a, b = W.add_bed(self.conn, self.clinic, 1, wid, "B1"), W.add_bed(self.conn, self.clinic, 1, wid, "B2")
        vid = self.stay()
        self.assign(vid, a)
        W.move(self.conn, self.clinic, 1, vid, b, now=NOW + datetime.timedelta(hours=2))
        history = W.history(self.conn, 1, vid)
        self.assertEqual([(h["ward_name"], h["bed_label"], h["ended_at"]) for h in history], [("Ward A", "B1", at("12:00")), ("Ward A", "B2", None)])
        self.assertEqual(W.history(self.conn, 2, vid), [])

    def test_the_current_bed_of_a_person_is_found(self):
        bid, vid = self.bed(), self.stay()
        self.assertIsNone(W.current(self.conn, 1, vid))
        self.assign(vid, bid)
        cur = W.current(self.conn, 1, vid)
        self.assertEqual((cur["ward_name"], cur["bed_label"]), ("Ward A", "B1"))


class Records(Service):
    def test_the_audit_trail_says_what_happened_without_the_names_typed(self):
        wid = self.ward("Secret ward words", "surgical")
        a = W.add_bed(self.conn, self.clinic, 1, wid, "Secret bed words")
        b = W.add_bed(self.conn, self.clinic, 1, wid, "B2")
        W.add_beds(self.conn, self.clinic, 1, wid, "Secret prefix ", 2)
        W.update_ward(self.conn, self.clinic, 1, wid, "Secret renamed words", "general")
        vid = self.stay()
        self.assign(vid, a)
        W.move(self.conn, self.clinic, 1, vid, b, now=NOW + datetime.timedelta(hours=1))
        W.release(self.conn, self.clinic, 1, vid, now=NOW + datetime.timedelta(hours=2))
        W.set_bed_active(self.conn, self.clinic, 1, a, False)
        W.set_ward_active(self.conn, self.clinic, 1, wid, False)
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'ward.%' OR action LIKE 'bed.%' ORDER BY id").fetchall()
        self.assertEqual([r["action"] for r in rows], ["ward.add", "bed.add", "bed.add", "bed.add", "ward.update", "bed.assign", "bed.move", "bed.release",
                                                       "bed.active", "ward.active"])
        for r in rows:
            self.assertNotIn("Secret", r["detail"] or "")

    def test_bed_stays_are_part_of_a_copy_of_the_record_through_their_visit(self):
        self.assertEqual(privacy.CHILD.get("bed_stays"), ("visit_id", "visits"))

    def test_merging_two_records_keeps_the_bed_with_the_moved_visit(self):
        bid, vid = self.bed(), self.stay(2)
        self.assign(vid, bid)
        merge.merge(self.conn, self.clinic, 1, 1, 2, True)
        self.assertEqual(self.conn.execute("SELECT patient_id FROM visits WHERE id = ?", (vid,)).fetchone()[0], 1)
        self.assertEqual(self.count("bed_stays", "ended_at IS NULL"), 1)

    def test_the_database_itself_refuses_a_bed_with_two_people_or_a_person_with_two_beds(self):
        wid = self.ward()
        a, b = W.add_bed(self.conn, self.clinic, 1, wid, "B1"), W.add_bed(self.conn, self.clinic, 1, wid, "B2")
        v1, v2 = self.stay(1), self.stay(2)
        ins = "INSERT INTO bed_stays(clinic_id, visit_id, bed_id, started_at) VALUES (1, ?, ?, ?)"
        self.conn.execute(ins, (v1, a, at("10:00")))
        self.conn.commit()                       # keep the set-up: a failed insert is rolled back, and must not take the set-up with it

        def refused_for(sql, params, word):
            with self.assertRaises(Exception) as caught:
                self.conn.execute(sql, params)
            self.conn.rollback()
            self.assertIn(word, str(caught.exception).lower())     # refused for the right reason, not by accident

        refused_for(ins, (v2, a, at("10:05")), "unique")           # a second person in a bed that is taken
        refused_for(ins, (v1, b, at("10:05")), "unique")           # the same person in a second bed
        refused_for("INSERT INTO bed_stays(clinic_id, visit_id, bed_id, started_at, ended_at) VALUES (1, ?, ?, ?, ?)",
                    (v2, b, at("10:00"), at("09:00")), "check")    # a stay that ends before it began
        self.assertEqual(self.count("bed_stays"), 1)

    def test_the_database_refuses_a_second_ward_of_the_same_name_and_a_wrong_kind(self):
        self.ward("Ward A")
        for sql in ("INSERT INTO wards(clinic_id, name, kind) VALUES (1, 'Ward A', 'general')",
                    "INSERT INTO wards(clinic_id, name, kind) VALUES (1, 'Ward Z', 'spa')"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()


class Pages(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def setup_ward(self, c=None, name="Ward A", beds=2):
        c = c or self.login("mgr")
        self.post(c, "/wards/setup/ward", {"name": name, "kind": "general"})
        wid = self.sql("SELECT id FROM wards WHERE name = ?", name)[0]["id"]
        self.post(c, f"/wards/{wid}/beds", {"prefix": "B", "count": str(beds)})
        return wid

    def arrive(self, c, pid=1, kind="inpatient"):
        self.post(c, f"/patients/{pid}/visits/arrive", {"visit_type": kind, "triage_level": "3" if kind == "emergency" else ""})
        return self.sql("SELECT id FROM visits WHERE patient_id = ? AND status = 'in' ORDER BY id DESC", pid)[0]["id"]

    def bed_id(self, label="B1"):
        return self.sql("SELECT id FROM beds WHERE label = ?", label)[0]["id"]

    def test_a_manager_sets_up_a_ward_and_its_beds_through_the_pages(self):
        c = self.login("mgr")
        wid = self.setup_ward(c, "Surgical Ward", 3)
        self.assertEqual([r["label"] for r in self.sql("SELECT label FROM beds WHERE ward_id = ? ORDER BY id", wid)], ["B1", "B2", "B3"])
        self.post(c, f"/wards/{wid}/bed", {"label": "Side room"})
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM beds")[0]["n"], 4)
        self.post(c, f"/wards/{wid}/update", {"name": "Surgical", "kind": "surgical"})
        self.assertEqual(self.sql("SELECT name, kind FROM wards")[0]["kind"], "surgical")
        html = self.page(c, "/wards/setup")
        self.assertIn("Surgical", html)
        self.assertIn("Side room", html)

    def test_only_a_manager_may_set_up_wards_and_beds(self):
        wid = self.setup_ward()
        for user in ("dent", "desk"):
            c = self.login(user)
            self.assertEqual(c.get("/wards/setup").status_code, 403, user)
            for url, data in (("/wards/setup/ward", {"name": "Sneaky", "kind": "general"}), (f"/wards/{wid}/beds", {"prefix": "X", "count": "2"}),
                              (f"/wards/{wid}/bed", {"label": "Y"}), (f"/wards/{wid}/update", {"name": "Z", "kind": "general"}),
                              (f"/wards/{wid}/active", {"active": "0"}), (f"/wards/beds/{self.bed_id()}/active", {"active": "0"})):
                self.assertEqual(self.post(c, url, data).status_code, 403, (user, url))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM wards")[0]["n"], 1)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM beds")[0]["n"], 2)

    def test_front_desk_cannot_open_the_ward_board_or_change_a_bed(self):
        self.setup_ward()
        vid = self.arrive(self.login("dent"))
        desk = self.login("desk")
        self.assertEqual(desk.get("/wards").status_code, 403)
        for url, data in (("/wards/assign", {"visit_id": vid, "bed_id": self.bed_id()}), ("/wards/move", {"visit_id": vid, "bed_id": self.bed_id()}),
                          ("/wards/release", {"visit_id": vid})):
            self.assertEqual(self.post(desk, url, data).status_code, 403, url)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_stays")[0]["n"], 0)

    def test_a_dentist_puts_someone_in_a_bed_moves_them_and_releases_the_bed(self):
        self.setup_ward()
        c = self.login("dent")
        vid = self.arrive(c)
        html = self.page(c, "/wards")
        self.assertIn("Ama Mensah", html)                       # on the waiting list
        self.post(c, "/wards/assign", {"visit_id": vid, "bed_id": self.bed_id("B1")})
        self.assertEqual([(r["bed_id"], r["ended_at"]) for r in self.sql("SELECT * FROM bed_stays")], [(self.bed_id("B1"), None)])
        self.post(c, "/wards/move", {"visit_id": vid, "bed_id": self.bed_id("B2")})
        rows = self.sql("SELECT bed_id, ended_at FROM bed_stays ORDER BY id")
        self.assertEqual((rows[0]["bed_id"], rows[1]["bed_id"], rows[1]["ended_at"]), (self.bed_id("B1"), self.bed_id("B2"), None))
        self.assertIsNotNone(rows[0]["ended_at"])
        self.post(c, "/wards/release", {"visit_id": vid})
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_stays WHERE ended_at IS NULL")[0]["n"], 0)

    def test_a_refused_change_shows_the_reason_and_stores_nothing(self):
        self.setup_ward()
        c = self.login("dent")
        first, second = self.arrive(c, 1), self.arrive(c, 2)
        self.post(c, "/wards/assign", {"visit_id": first, "bed_id": self.bed_id("B1")})
        r = self.post(c, "/wards/assign", {"visit_id": second, "bed_id": self.bed_id("B1")}, follow_redirects=True)
        self.assertIn("taken", r.get_data(as_text=True).lower())
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_stays")[0]["n"], 1)

    def test_the_board_shows_wards_beds_and_who_is_in_them(self):
        self.setup_ward(name="Ward A", beds=2)
        c = self.login("dent")
        self.post(c, "/wards/assign", {"visit_id": self.arrive(c, 2), "bed_id": self.bed_id("B2")})
        html = self.page(c, "/wards")
        for word in ("Ward A", "B1", "B2", "Kofi Young"):
            self.assertIn(word, html)

    def test_another_clinics_visit_or_bed_cannot_be_touched(self):
        self.setup_ward()
        c2 = self.login("mgr2")
        self.post(c2, "/wards/setup/ward", {"name": "Theirs", "kind": "general"})
        theirs_ward = self.sql("SELECT id FROM wards WHERE name = 'Theirs'")[0]["id"]
        self.post(c2, f"/wards/{theirs_ward}/beds", {"prefix": "T", "count": "1"})
        their_bed = self.sql("SELECT id FROM beds WHERE label = 'T1'")[0]["id"]
        their_visit = self.arrive(c2, 3)
        c = self.login("dent")
        mine = self.arrive(c)
        self.assertEqual(self.post(c, "/wards/assign", {"visit_id": their_visit, "bed_id": self.bed_id("B1")}).status_code, 404)
        self.assertEqual(self.post(c, "/wards/assign", {"visit_id": mine, "bed_id": their_bed}).status_code, 404)
        self.assertEqual(self.post(c, "/wards/release", {"visit_id": their_visit}).status_code, 404)
        mgr = self.login("mgr")
        self.assertEqual(self.post(mgr, f"/wards/{theirs_ward}/update", {"name": "Mine", "kind": "general"}).status_code, 404)
        self.assertEqual(self.post(mgr, f"/wards/beds/{their_bed}/active", {"active": "0"}).status_code, 404)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_stays")[0]["n"], 0)

    def test_words_typed_into_a_ward_or_bed_are_shown_as_plain_text(self):
        c = self.login("mgr")
        self.post(c, "/wards/setup/ward", {"name": "<script>alert(1)</script>", "kind": "general"})
        wid = self.sql("SELECT id FROM wards")[0]["id"]
        self.post(c, f"/wards/{wid}/bed", {"label": "<b>Bed</b>"})
        html = self.page(c, "/wards/setup") + self.page(c, "/wards")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<b>Bed</b>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_the_menu_leads_to_the_ward_board_and_managers_see_the_setup_link(self):
        self.assertIn('href="/wards"', self.page(self.login("dent"), "/"))
        self.assertNotIn('href="/wards"', self.page(self.login("desk"), "/"))
        self.assertIn('href="/wards/setup"', self.page(self.login("mgr"), "/wards"))
        self.assertNotIn('href="/wards/setup"', self.page(self.login("dent"), "/wards"))

    def test_a_form_without_the_security_token_is_refused(self):
        c = self.login("mgr")
        r = c.post("/wards/setup/ward", data={"name": "Ward A", "kind": "general"})
        self.assertIn(r.status_code, (400, 403))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM wards")[0]["n"], 0)


if __name__ == "__main__":
    unittest.main()
