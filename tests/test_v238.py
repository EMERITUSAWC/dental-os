"""v0.238: HL7 visit messages say how the person left and who is responsible. The discharge (ADT A03) carries the way the visit ended in PV1-36
(HL7 table 0112) and every visit message carries the doctor in PV1-7. Only the doctor's name from the clinic's own list goes out, never
anything typed on the visit. All data here is made up."""
import datetime
import json

from tests import test_v77
from tests.test_v81 import Service, NOW
from dental_os.services import hl7outbound as OUT, hl7v2 as H, visits as V, wards as W, webhooks as WH

Receiver = test_v77.Receiver
LATER = NOW + datetime.timedelta(hours=2)


class Builder(Service):
    P = {"id": 7, "first_name": "Kofi", "last_name": "Test", "dob": "1980-01-01", "gender": "Male", "phone": None, "email": None, "address": None}
    C = {"id": 1, "name": "Demo Clinic"}
    V = {"id": 3, "visit_type": "inpatient", "at": "2026-12-08 11:30", "arrived_at": "2026-12-08 09:00", "ended_at": "2026-12-09 10:15",
         "ward": "Ward A", "bed": "B1", "disposition": "home", "provider": "Dr Ama Test"}

    def msg(self, event, **over):
        return H.parse(H.adt_visit(self.P, self.C, "X1", event, dict(self.V, **over), NOW))

    def test_each_way_of_leaving_has_its_table_0112_code(self):
        want = {"home": "01", "referred": "05", "transferred": "02", "admitted": "09", "left_against_advice": "07", "died": "20",
                "left_without_being_seen": "", "left_early": ""}
        got = {k: self.msg("A03", disposition=k).first("PV1").get(36) for k in want}
        self.assertEqual(got, want)

    def test_an_unknown_or_missing_way_of_leaving_is_left_empty(self):
        self.assertEqual(self.msg("A03", disposition="a made up word").first("PV1").get(36), "")
        self.assertEqual(self.msg("A03", disposition=None).first("PV1").get(36), "")
        self.assertEqual(self.msg("A03", disposition="").first("PV1").get(36), "")

    def test_the_way_of_leaving_goes_only_on_a_discharge(self):
        for event in ("A01", "A02", "A04"):
            self.assertEqual(self.msg(event).first("PV1").get(36), "", event)

    def test_the_doctor_goes_on_every_visit_message(self):
        for event in ("A01", "A02", "A03", "A04"):
            self.assertIn("Dr Ama Test", self.msg(event).first("PV1").raw(7), event)

    def test_no_doctor_leaves_the_field_empty(self):
        self.assertEqual(self.msg("A01", provider="").first("PV1").raw(7), "")
        self.assertEqual(self.msg("A01", provider=None).first("PV1").raw(7), "")

    def test_the_doctor_is_written_like_the_doctor_in_an_appointment_message(self):
        self.assertEqual(self.msg("A01").first("PV1").raw(7), "^Dr Ama Test")

    def test_the_fixed_fields_of_a_visit_message(self):
        pv1 = self.msg("A02", ward="", bed="", prior_ward="Ward B", prior_bed="B2").first("PV1")
        self.assertEqual((pv1.raw(1), pv1.raw(3), pv1.raw(19)), ("1", "", "3"))                           # no bed named: the field is empty, not ^^
        self.assertEqual(pv1.raw(44), "202612080900")                                                     # arrival, not the time of this move
        self.assertEqual(self.msg("A02", at="2026-12-08 12:00").first("EVN").get(6), "20261208120000")

    def test_a_hostile_doctor_name_adds_nothing(self):
        m = self.msg("A01", provider="Dr|X\rPID|9^Evil")
        self.assertEqual([s.name for s in m.segments], ["MSH", "EVN", "PID", "PV1"])
        self.assertEqual(m.first("PID").get(3), "7")


class Service238(Service):
    def setUp(self):
        super().setUp()
        self.wid = self.ward("Ward A")
        self.b1 = self.bed(self.wid, "B1")
        self.conn.commit()

    def hook(self, fmt="hl7v2"):
        ep, _ = WH.add_endpoint(self.conn, self.clinic, 1, "https://interface.example.com/hl7", [], fmt=fmt)
        self.conn.commit()
        return ep

    def queued(self):
        return self.conn.execute("SELECT * FROM webhook_deliveries ORDER BY id").fetchall()

    def data(self, row):
        return json.loads(row["payload"])["data"]

    def rendered(self, row):
        return H.parse(OUT.render(self.conn, row, self.clinic, now=NOW))

    def doctor(self, name="Dr Ama Test", clinic_id=1):
        return self.conn.execute("INSERT INTO providers(clinic_id, name) VALUES (?, ?)", (clinic_id, name)).lastrowid

    def test_the_doctor_of_the_visit_is_named_on_every_message(self):
        self.hook()
        d = self.doctor()
        vid = self.stay(provider_id=d)
        self.assign(vid, self.b1)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW)
        rows = self.queued()
        self.assertEqual([r["event"] for r in rows], ["visit.started", "visit.moved", "visit.finished"])
        for r in rows:
            self.assertIn("Dr Ama Test", self.rendered(r).first("PV1").raw(7))
            self.assertEqual(self.data(r)["provider_id"], d)

    def test_the_discharge_says_how_the_person_left(self):
        self.hook()
        vid = self.stay()
        V.finish(self.conn, self.clinic, 1, vid, "transferred", now=NOW)
        a03 = self.rendered(self.queued()[-1])
        self.assertEqual((a03.event, a03.first("PV1").get(36)), ("A03", "02"))

    def test_an_emergency_admitted_to_the_wards_leaves_as_admitted(self):
        self.hook()
        ed = self.stay(kind="emergency")
        V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=NOW)
        a03 = self.rendered([r for r in self.queued() if r["event"] == "visit.finished"][0])
        self.assertEqual((a03.first("PV1").get(2), a03.first("PV1").get(36)), ("E", "09"))

    def test_a_visit_with_no_doctor_has_an_empty_doctor_field(self):
        self.hook()
        self.stay()
        self.assertEqual(self.rendered(self.queued()[0]).first("PV1").raw(7), "")

    def test_a_doctor_of_another_clinic_is_never_named(self):
        self.hook()
        self.stay()
        theirs = self.doctor("Dr Other Clinic", clinic_id=2)
        row = self.queued()[0]
        self.conn.execute("UPDATE webhook_deliveries SET payload = ? WHERE id = ?",
                          (json.dumps({"event": "visit.started", "data": dict(self.data(row), provider_id=theirs)}), row["id"]))
        out = OUT.render(self.conn, self.queued()[0], self.clinic, now=NOW)
        self.assertNotIn("Other Clinic", out)
        self.assertEqual(H.parse(out).first("PV1").raw(7), "")

    def test_a_json_address_gets_the_doctor_number_and_never_the_name_or_typed_words(self):
        self.hook(fmt="json")
        d = self.doctor()
        self.stay(provider_id=d, reason="private reason words", location="private place words")
        data = self.data(self.queued()[0])
        self.assertEqual(data["provider_id"], d)
        self.assertNotIn("Ama", json.dumps(data))
        self.assertNotIn("private", json.dumps(data))

    def test_a_visit_without_a_doctor_has_no_doctor_number(self):
        self.hook(fmt="json")
        self.stay()
        self.assertIsNone(self.data(self.queued()[0])["provider_id"])

    def test_the_visit_number_and_the_record_number_are_not_mixed_up(self):
        self.hook()
        vid = self.stay(pid=2)
        self.assertNotEqual(vid, 2)
        msg = self.rendered(self.queued()[0])
        self.assertEqual((msg.first("PID").get(3), msg.first("PV1").get(19)), ("2", str(vid)))
        data = self.data(self.queued()[0])
        self.assertEqual((data["patient_id"], data["id"]), (2, vid))

    def test_a_later_move_keeps_the_arrival_time_and_says_when_it_moved(self):
        self.hook(fmt="json")
        vid = self.stay()
        self.assign(vid, self.b1, now=LATER)
        started, moved = (self.data(r) for r in self.queued())
        self.assertEqual((moved["arrived_at"], moved["at"]), (started["arrived_at"], "2026-12-08 12:00"))
        self.assertNotEqual(moved["at"], moved["arrived_at"])

    def test_a_discharge_is_dated_when_the_person_left_not_when_it_was_written_up(self):
        self.hook(fmt="json")
        vid = self.stay()
        V.finish(self.conn, self.clinic, 1, vid, "home", at="2026-12-08 11:00", now=LATER)
        done = self.data(self.queued()[-1])
        self.assertEqual((done["at"], done["ended_at"]), ("2026-12-08 11:00", "2026-12-08 11:00"))

    def test_a_visit_that_is_not_on_file_or_is_another_clinics_queues_nothing(self):
        from dental_os.services import visitevents
        self.hook()
        WH.add_endpoint(self.conn, self.other, 1, "https://interface.example.com/theirs", [], fmt="json")        # the other clinic asked too
        vid = self.stay()
        self.conn.commit()
        n = len(self.queued())
        visitevents.notify(self.conn, 1, 99999, "visit.started", "2026-12-08 10:00")
        visitevents.notify(self.conn, 2, vid, "visit.started", "2026-12-08 10:00")
        self.assertEqual(len(self.queued()), n)

    def test_an_event_that_is_not_a_visit_event_is_refused(self):
        from dental_os.services import visitevents
        with self.assertRaises(ValueError):
            visitevents.notify(self.conn, 1, self.stay(), "visit.bogus", "2026-12-08 10:00")

    def test_a_doctor_added_after_arrival_shows_on_the_discharge(self):
        self.hook()
        vid = self.stay()
        d = self.doctor("Dr Late Test")
        self.conn.execute("UPDATE visits SET provider_id = ? WHERE id = ?", (d, vid))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW)
        self.assertIn("Dr Late Test", self.rendered(self.queued()[-1]).first("PV1").raw(7))


del test_v77
