"""v0.239: taking back the last bed step, and telling other systems (HL7 ADT A12, cancel transfer). A bed given or a move made by mistake can be
undone for an hour. The person goes back to the bed before (or to none), and an HL7 address hears A12 with that bed in PV1-3. Dental OS has no
undo for an arrival or a discharge, so there is no A11 or A13. All data here is made up."""
import datetime
import json
import unittest

from tests import test_v77
from tests.test_v04 import Base
from tests.test_v81 import Service, NOW
from dental_os.services import bedcharges as BC, bedclean as BCL, hl7outbound as OUT, hl7v2 as H, visits as V, wards as W, webhooks as WH

Receiver = test_v77.Receiver
SEND_AT = test_v77._fresh_now
LATER = NOW + datetime.timedelta(minutes=30)


class Builder239(unittest.TestCase):
    CLINIC = {"id": 1, "name": "Test Clinic"}
    PATIENT = {"id": 1, "first_name": "Ama", "last_name": "Test", "dob": "1990-01-01", "gender": "Female", "phone": "", "email": "", "address": ""}

    def build(self, event="A12", **visit):
        data = {"id": 7, "visit_type": "inpatient", "at": "2026-12-08 10:30", "arrived_at": "2026-12-08 10:00", "ward": "Ward A", "bed": "B1"}
        data.update(visit)
        return H.parse(H.adt_visit(self.PATIENT, self.CLINIC, "CTL1", event, data, NOW))

    def test_a12_is_a_visit_event_that_shows_the_bed_the_person_goes_back_to(self):
        msg = self.build()
        self.assertEqual((msg.type, msg.event), ("ADT", "A12"))
        pv1 = msg.first("PV1")
        self.assertEqual((pv1.get(3, 1), pv1.get(3, 3)), ("Ward A", "B1"))
        self.assertEqual(pv1.raw(6), "")                                                                  # no prior place on a cancel
        self.assertEqual(pv1.raw(36), "")                                                                 # not a discharge
        self.assertEqual(pv1.raw(45), "")
        self.assertEqual((pv1.get(2), pv1.get(19), pv1.get(44)), ("I", "7", "202612081000"))

    def test_a12_with_no_bed_to_go_back_to_has_an_empty_place(self):
        pv1 = self.build(ward=None, bed=None).first("PV1")
        self.assertEqual(pv1.raw(3), "")

    def test_a12_is_dated_by_when_it_was_taken_back(self):
        self.assertEqual(self.build().first("EVN").get(6), "20261208103000")

    def test_other_cancels_are_still_not_built(self):
        for event in ("A11", "A13", "A08"):
            with self.assertRaises(ValueError):
                self.build(event=event)


class Undo(Service):
    def setUp(self):
        super().setUp()
        self.wid = self.ward("Ward A")
        self.b1, self.b2, self.b3 = self.bed(self.wid, "B1"), self.bed(self.wid, "B2"), self.bed(self.wid, "B3")
        self.conn.commit()

    def undo(self, vid, now=LATER, clinic=None):
        return W.undo_last(self.conn, clinic or self.clinic, 1, vid, now=now)

    def hook(self, fmt="hl7v2", events=None, clinic=None, url="https://interface.example.com/hl7"):
        ep, _ = WH.add_endpoint(self.conn, clinic or self.clinic, 1, url, events or [], fmt=fmt)
        self.conn.commit()
        return ep

    def queued(self):
        return self.conn.execute("SELECT * FROM webhook_deliveries ORDER BY id").fetchall()

    def data(self, row):
        return json.loads(row["payload"])["data"]

    def rendered(self, row):
        return H.parse(OUT.render(self.conn, row, self.clinic, now=NOW))

    def open_bed(self, vid):
        r = self.conn.execute("SELECT bed_id FROM bed_stays WHERE visit_id = ? AND ended_at IS NULL", (vid,)).fetchone()
        return r["bed_id"] if r else None

    def moved(self):
        vid = self.stay()
        self.assign(vid, self.b1)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        return vid

    def snapshot(self):
        return (self.count("bed_stays"), self.count("webhook_deliveries"), self.count("audit_log"), self.count("bed_cleanings"),
                [tuple(r) for r in self.conn.execute("SELECT id, bed_id, started_at, ended_at FROM bed_stays ORDER BY id")])

    def test_undoing_a_move_puts_the_person_back_in_the_old_bed(self):
        vid = self.moved()
        self.undo(vid)
        self.assertEqual(self.open_bed(vid), self.b1)
        rows = self.stays(vid)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["bed_id"], rows[0]["started_at"], rows[0]["ended_at"]), (self.b1, "2026-12-08 10:00", None))

    def test_undoing_a_first_bed_leaves_the_person_with_no_bed(self):
        vid = self.stay()
        self.assign(vid, self.b1)
        self.undo(vid)
        self.assertEqual(self.stays(vid), [])
        self.assertIsNone(self.open_bed(vid))

    def test_after_a_release_and_a_new_bed_the_undo_does_not_bring_back_the_old_bed(self):
        vid = self.stay()
        self.assign(vid, self.b1)
        W.release(self.conn, self.clinic, 1, vid, at="2026-12-08 10:05", now=NOW + datetime.timedelta(minutes=5))
        self.assign(vid, self.b2, now=NOW + datetime.timedelta(minutes=10))
        self.undo(vid)
        self.assertIsNone(self.open_bed(vid))
        self.assertEqual([(r["bed_id"], r["ended_at"]) for r in self.stays(vid)], [(self.b1, "2026-12-08 10:05")])

    def test_only_the_latest_step_is_taken_back_each_time(self):
        vid = self.moved()
        W.move(self.conn, self.clinic, 1, vid, self.b3, now=NOW + datetime.timedelta(minutes=10))
        self.undo(vid)
        self.assertEqual(self.open_bed(vid), self.b2)
        self.undo(vid)
        self.assertEqual(self.open_bed(vid), self.b1)
        self.undo(vid)
        self.assertIsNone(self.open_bed(vid))
        self.assertEqual(self.stays(vid), [])

    def test_the_person_can_be_moved_again_after_an_undo(self):
        vid = self.moved()
        self.undo(vid)
        W.move(self.conn, self.clinic, 1, vid, self.b3, now=LATER)
        self.assertEqual(self.open_bed(vid), self.b3)

    def test_the_audit_trail_says_what_happened_and_nothing_typed(self):
        vid = self.stay(reason="private reason words", location="private place words")
        self.assign(vid, self.b1)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        self.undo(vid)
        row = self.conn.execute("SELECT * FROM audit_log WHERE action = 'bed.undo'").fetchone()
        self.assertEqual((row["object_type"], row["object_id"], row["detail"]), ("visit", vid, "move"))
        self.assertNotIn("private", " ".join(str(v) for v in dict(row).values()))

    def test_the_audit_trail_tells_a_first_bed_from_a_move(self):
        vid = self.stay()
        self.assign(vid, self.b1)
        self.undo(vid)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'bed.undo'").fetchone()[0], "assign")

    # ---------------------------------------------------------------------------------------------------------- what is refused
    def test_a_person_who_is_not_here_has_nothing_to_take_back(self):
        vid = self.moved()
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW)
        before = self.snapshot()
        self.assertIn("only a person who is here", self.refused("bed_stays", self.undo, vid).lower())
        self.assertEqual(self.snapshot(), before)

    def test_a_released_bed_is_not_taken_back_here(self):
        vid = self.moved()
        W.release(self.conn, self.clinic, 1, vid, now=NOW)
        before = self.snapshot()
        self.assertIn("nothing to take back", self.refused("bed_stays", self.undo, vid).lower())
        self.assertEqual(self.snapshot(), before)

    def test_a_person_with_no_bed_step_has_nothing_to_take_back(self):
        vid = self.stay()
        before = self.snapshot()
        self.assertIn("nothing", self.refused("bed_stays", self.undo, vid).lower())
        self.assertEqual(self.snapshot(), before)

    def test_it_can_be_taken_back_for_an_hour_and_not_after(self):
        vid = self.moved()
        before = self.snapshot()
        self.assertIn("hour", self.refused("bed_stays", self.undo, vid, now=NOW + datetime.timedelta(minutes=61)).lower())
        self.assertEqual(self.snapshot(), before)
        self.undo(vid, now=NOW + datetime.timedelta(minutes=60))
        self.assertEqual(self.open_bed(vid), self.b1)

    def test_the_old_bed_must_still_be_free(self):
        vid = self.moved()
        other = self.stay(pid=2)
        self.assign(other, self.b1)                                                                       # someone else took it
        before = self.snapshot()
        self.assertIn("taken", self.refused("bed_stays", self.undo, vid).lower())
        self.assertEqual(self.snapshot(), before)

    def test_the_old_bed_must_not_have_been_used_by_someone_else_since(self):
        vid = self.moved()
        other = self.stay(pid=2)
        self.assign(other, self.b1)
        W.release(self.conn, self.clinic, 1, other, now=NOW + datetime.timedelta(minutes=5))          # they came and went
        before = self.snapshot()
        self.assertIn("taken", self.refused("bed_stays", self.undo, vid, now=NOW + datetime.timedelta(minutes=10)).lower())
        self.assertEqual(self.snapshot(), before)

    def test_a_bed_waiting_to_be_cleaned_for_another_reason_is_not_reopened(self):
        vid = self.moved()                                                                                # no cleaning step in this clinic
        self.conn.execute("UPDATE beds SET needs_cleaning = 1 WHERE id = ?", (self.b1,))                    # flagged by something other than this move
        before = self.snapshot()
        self.assertIn("waiting to be cleaned", self.refused("bed_stays", self.undo, vid).lower())
        self.assertEqual(self.snapshot(), before)

    def test_the_old_ward_must_still_be_in_use(self):
        vid = self.moved()
        other_ward = self.conn.execute("SELECT ward_id FROM beds WHERE id = ?", (self.b1,)).fetchone()[0]
        self.conn.execute("UPDATE wards SET active = 0 WHERE id = ?", (other_ward,))
        before = self.snapshot()
        self.assertIn("not in use", self.refused("bed_stays", self.undo, vid).lower())
        self.assertEqual(self.snapshot(), before)

    def test_the_old_bed_must_still_be_in_use(self):
        vid = self.moved()
        W.set_bed_active(self.conn, self.clinic, 1, self.b1, False, now=NOW)
        before = self.snapshot()
        self.assertIn("not in use", self.refused("bed_stays", self.undo, vid).lower())
        self.assertEqual(self.snapshot(), before)

    def test_the_old_bed_stay_must_not_have_been_charged(self):
        BC.set_rate(self.conn, self.clinic, 1, self.wid, "100")
        start = datetime.datetime(2026, 12, 1, 10, 0)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=start)
        W.assign(self.conn, self.clinic, 1, vid, self.b1, now=start)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        first = self.stays(vid)[0]["id"]
        BC.charge(self.conn, self.clinic, 1, first)
        before = self.snapshot()
        self.assertIn("charged", self.refused("bed_stays", self.undo, vid).lower())
        self.assertEqual(self.snapshot(), before)

    def test_a_voided_charge_still_stops_it(self):
        BC.set_rate(self.conn, self.clinic, 1, self.wid, "100")
        start = datetime.datetime(2026, 12, 1, 10, 0)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=start)
        W.assign(self.conn, self.clinic, 1, vid, self.b1, now=start)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        first = self.stays(vid)[0]["id"]
        BC.charge(self.conn, self.clinic, 1, first)
        self.conn.execute("UPDATE procedures SET status = 'voided' WHERE id IN (SELECT procedure_id FROM bed_stay_charges)")
        self.assertIn("charged", self.refused("bed_stays", self.undo, vid).lower())

    def test_another_clinics_visit_cannot_be_touched(self):
        vid = self.moved()
        before = self.snapshot()
        self.assertIn("not found", self.refused("bed_stays", self.undo, vid, clinic=self.other).lower())
        self.assertEqual(self.snapshot(), before)

    def test_a_visit_that_does_not_exist_is_not_found(self):
        self.assertIn("not found", self.refused("bed_stays", self.undo, 9999).lower())

    # ---------------------------------------------------------------------------------------------------------- bed cleaning
    def cleaning_on(self):
        user = dict(self.conn.execute("SELECT * FROM users WHERE username = 'mgr'").fetchone())
        BCL.set_on(self.conn, self.clinic, user, True, now=NOW)
        self.conn.commit()

    def dirty(self):
        return sorted(r[0] for r in self.conn.execute("SELECT id FROM beds WHERE needs_cleaning = 1"))

    def test_a_cleaning_started_by_the_move_goes_away_with_it(self):
        self.cleaning_on()
        vid = self.moved()
        self.assertEqual(self.dirty(), [self.b1])
        self.undo(vid)
        self.assertEqual(self.dirty(), [])
        self.assertEqual(self.count("bed_cleanings"), 0)
        self.assertEqual(self.open_bed(vid), self.b1)

    def test_a_bed_already_cleaned_keeps_its_cleaning_record(self):
        self.cleaning_on()
        vid = self.moved()
        BCL.clean(self.conn, self.clinic, dict(self.conn.execute("SELECT * FROM users WHERE username = 'dent'").fetchone()), self.b1, now=NOW)
        self.undo(vid)
        self.assertEqual(self.count("bed_cleanings"), 1)
        self.assertEqual(self.open_bed(vid), self.b1)
        self.assertEqual(self.dirty(), [])

    def test_the_bed_the_person_leaves_by_the_undo_is_not_sent_for_cleaning(self):
        self.cleaning_on()
        vid = self.moved()
        self.undo(vid)
        self.assertNotIn(self.b2, self.dirty())

    # ---------------------------------------------------------------------------------------------------------- telling other systems
    def test_the_cancel_goes_out_as_a12_with_the_bed_the_person_went_back_to(self):
        self.hook()
        vid = self.stay(reason="private reason words", location="private place words")
        self.assign(vid, self.b1)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        self.undo(vid)
        rows = self.queued()
        self.assertEqual([r["event"] for r in rows], ["visit.started", "visit.moved", "visit.moved", "visit.move_cancelled"])
        msg = self.rendered(rows[-1])
        self.assertEqual((msg.type, msg.event), ("ADT", "A12"))
        pv1 = msg.first("PV1")
        self.assertEqual((pv1.get(3, 1), pv1.get(3, 3)), ("Ward A", "B1"))
        self.assertEqual((pv1.get(19), pv1.raw(6)), (str(vid), ""))
        self.assertEqual(msg.first("EVN").get(6), "20261208103000")
        self.assertNotIn("private", OUT.render(self.conn, rows[-1], self.clinic, now=NOW))

    def test_a_first_bed_taken_back_goes_out_with_no_place(self):
        self.hook()
        vid = self.stay()
        self.assign(vid, self.b1)
        self.undo(vid)
        msg = self.rendered(self.queued()[-1])
        self.assertEqual((msg.event, msg.first("PV1").raw(3)), ("A12", ""))

    def test_a_receiver_who_asked_only_for_moves_still_hears_the_cancel(self):
        self.hook(events=["visit.moved"])
        vid = self.moved()
        self.undo(vid)
        self.assertEqual([r["event"] for r in self.queued()], ["visit.moved", "visit.moved", "visit.move_cancelled"])

    def test_a_receiver_who_asked_only_for_the_cancel_gets_only_that(self):
        self.hook(events=["visit.move_cancelled"])
        vid = self.moved()
        self.assertEqual(self.queued(), [])
        self.undo(vid)
        self.assertEqual([r["event"] for r in self.queued()], ["visit.move_cancelled"])

    def test_a_receiver_who_asked_only_for_a_discharge_does_not_get_it(self):
        self.hook(events=["visit.finished"])
        vid = self.moved()
        self.undo(vid)
        self.assertEqual(self.queued(), [])

    def test_the_cancel_is_listed_among_the_events_a_clinic_can_choose(self):
        self.assertIn("visit.move_cancelled", WH.EVENTS)
        self.assertIn("visit.move_cancelled", OUT.HL7_EVENTS)

    def test_a_json_receiver_gets_numbers_and_fixed_facts_only(self):
        self.hook(fmt="json", url="https://example.com/hook")
        vid = self.stay(reason="private reason words", location="private place words")
        self.assign(vid, self.b1)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        self.undo(vid)
        row = self.queued()[-1]
        self.assertEqual(row["event"], "visit.move_cancelled")
        d = self.data(row)
        self.assertEqual((d["id"], d["ward"], d["bed"], d["at"]), (vid, "Ward A", "B1", "2026-12-08 10:30"))
        self.assertNotIn("private", row["payload"])

    def test_a_refused_undo_queues_nothing(self):
        self.hook()
        vid = self.stay()
        before = self.count("webhook_deliveries")
        self.refused("bed_stays", self.undo, vid)
        self.assertEqual(self.count("webhook_deliveries"), before)

    def test_the_cancel_of_another_clinics_visit_is_never_sent_to_this_clinic(self):
        self.hook()
        vid = self.moved()
        before = self.count("webhook_deliveries")
        with self.assertRaises(W.WardError):
            self.undo(vid, clinic=self.other)
        self.assertEqual(self.count("webhook_deliveries"), before)

    def test_the_message_is_acknowledged_the_way_other_visit_messages_are(self):
        self.hook()
        vid = self.moved()
        self.undo(vid)
        self.conn.commit()
        rx = Receiver()
        WH.deliver_due(self.conn, post=rx, now=SEND_AT())
        self.conn.commit()
        self.assertEqual([H.parse(c[1]).event for c in rx.calls][-1], "A12")


class Pages239(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def ward(self):
        c = self.login("mgr")
        self.post(c, "/wards/setup/ward", {"name": "Ward A", "kind": "general"})
        wid = self.sql("SELECT id FROM wards WHERE name = 'Ward A'")[0]["id"]
        self.post(c, f"/wards/{wid}/beds", {"prefix": "B", "count": "2"})

    def bed_id(self, label):
        return self.sql("SELECT id FROM beds WHERE label = ?", label)[0]["id"]

    def arrive(self, c, pid=1):
        self.post(c, f"/patients/{pid}/visits/arrive", {"visit_type": "inpatient", "triage_level": ""})
        return self.sql("SELECT id FROM visits WHERE patient_id = ? AND status = 'in' ORDER BY id DESC", pid)[0]["id"]

    def test_a_dentist_takes_back_a_move_through_the_page(self):
        self.ward()
        c = self.login("dent")
        vid = self.arrive(c)
        self.post(c, "/wards/assign", {"visit_id": vid, "bed_id": self.bed_id("B1")})
        self.post(c, "/wards/move", {"visit_id": vid, "bed_id": self.bed_id("B2")})
        self.assertIn("Undo the last bed step", self.page(c, "/wards"))
        r = self.post(c, "/wards/undo", {"visit_id": vid}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        open_beds = self.sql("SELECT bed_id FROM bed_stays WHERE visit_id = ? AND ended_at IS NULL", vid)
        self.assertEqual([x["bed_id"] for x in open_beds], [self.bed_id("B1")])

    def test_a_refused_undo_shows_the_reason_and_stores_nothing(self):
        self.ward()
        c = self.login("dent")
        vid = self.arrive(c)
        r = self.post(c, "/wards/undo", {"visit_id": vid}, follow_redirects=True)
        self.assertIn("nothing", r.get_data(as_text=True).lower())
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_stays")[0]["n"], 0)

    def test_front_desk_cannot_take_back_a_bed_step(self):
        self.ward()
        c = self.login("dent")
        vid = self.arrive(c)
        self.post(c, "/wards/assign", {"visit_id": vid, "bed_id": self.bed_id("B1")})
        self.assertEqual(self.post(self.login("desk"), "/wards/undo", {"visit_id": vid}).status_code, 403)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM bed_stays")[0]["n"], 1)

    def test_another_clinics_visit_is_not_found(self):
        self.ward()
        c2 = self.login("mgr2")
        theirs = self.arrive(c2, 3)
        self.assertEqual(self.post(self.login("dent"), "/wards/undo", {"visit_id": theirs}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
