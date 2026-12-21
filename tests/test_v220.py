"""v0.220: HL7 messages out for a stay in hospital. A person who is admitted (ADT^A01), moved to a bed or a ward (ADT^A02) or sent home
(ADT^A03) is reported to another system, as the registration messages (A04, A08) already were. Outpatient visits send nothing.
Only names, places and times go out: never the reason for the visit, the note, the place typed by staff, or the triage level.
All names here are made up."""
import datetime
import json
import unittest

from dental_os.services import hl7outbound as OUT, hl7v2 as H, stayhl7 as SH, visits as V, wards as W, webhooks as WH
from tests.test_v81 import Service as Base81, NOW, at

CLINIC = {"id": 1, "name": "KnightSmile Dental Centre"}
PATIENT = {"id": 41, "first_name": "Ama", "last_name": "Mensah", "dob": "1990-03-04", "gender": "Female", "phone": None, "email": None, "address": None}
LATER = datetime.datetime(2026, 12, 8, 14, 30)


def visit(**kw):
    base = {"visit_id": 7, "patient_id": 41, "visit_type": "inpatient", "ward": "Ward A", "bed": "B1", "prior_ward": "", "prior_bed": "",
            "arrived_at": "2026-12-08 10:00", "at": "2026-12-08 10:00", "ended_at": "", "disposition": "", "provider": "Dr Kofi Test"}
    base.update(kw)
    return base


class Builders(unittest.TestCase):
    def msg(self, event, **kw):
        return H.parse(H.adt_visit(event, PATIENT, CLINIC, visit(**kw), "X1", LATER))

    def test_the_three_events_and_nothing_else(self):
        for event in ("A01", "A02", "A03"):
            m = self.msg(event, ended_at="2026-12-08 16:45" if event == "A03" else "")
            self.assertEqual((m.type, m.event, m.first("EVN").get(1)), ("ADT", event, event))
        for bad in ("A04", "A08", "A99", "", None):
            with self.assertRaises(ValueError, msg=str(bad)):
                H.adt_visit(bad, PATIENT, CLINIC, visit(), "X1", LATER)

    def test_the_person_is_in_the_pid_as_in_the_registration_message(self):
        p = H.patient_from_adt(self.msg("A01"))
        self.assertEqual((p["mrn"], p["family"], p["given"], p["dob"], p["gender"]), ("41", "Mensah", "Ama", "1990-03-04", "Female"))

    def test_an_admission_names_the_class_the_place_the_visit_number_and_the_time(self):
        pv1 = self.msg("A01").first("PV1")
        self.assertEqual(pv1.get(2), "I")
        self.assertEqual([pv1.get(3, i) for i in (1, 3)], ["Ward A", "B1"])
        self.assertEqual(pv1.get(19), "7")
        self.assertEqual((pv1.get(1), pv1.get(44), self.msg("A01").first("EVN").get(6)), ("1", "202612081000", "202612081000"))
        self.assertEqual((pv1.get(36), pv1.get(45)), ("", ""))          # nothing about leaving in an admission

    def test_the_patient_class_follows_the_kind_of_visit(self):
        got = {k: self.msg("A01", visit_type=k).first("PV1").get(2) for k in ("inpatient", "day_case", "emergency")}
        self.assertEqual(got, {"inpatient": "I", "day_case": "I", "emergency": "E"})
        with self.assertRaises(ValueError):
            H.adt_visit("A01", PATIENT, CLINIC, visit(visit_type="outpatient"), "X1", LATER)

    def test_a_person_with_no_bed_yet_has_an_empty_place(self):
        pv1 = self.msg("A01", ward="", bed="").first("PV1")
        self.assertEqual((pv1.get(3, 1), pv1.get(3, 3), pv1.raw(3)), ("", "", ""))

    def test_a_transfer_names_where_they_were_and_when(self):
        m = self.msg("A02", ward="Ward B", bed="B4", prior_ward="Ward A", prior_bed="B1", at="2026-12-08 12:15")
        pv1 = m.first("PV1")
        self.assertEqual([pv1.get(3, 1), pv1.get(3, 3), pv1.get(6, 1), pv1.get(6, 3)], ["Ward B", "B4", "Ward A", "B1"])
        self.assertEqual(m.first("EVN").get(6), "202612081215")
        self.assertEqual(pv1.get(44), "202612081000")          # PV1-44 stays the time they were admitted, not the time of the move

    def test_the_first_bed_is_a_transfer_with_no_place_before(self):
        pv1 = self.msg("A02", prior_ward="", prior_bed="").first("PV1")
        self.assertEqual((pv1.get(6, 1), pv1.get(6, 3)), ("", ""))

    def test_a_discharge_has_the_time_and_the_way_they_left(self):
        m = self.msg("A03", ended_at="2026-12-08 16:45", at="2026-12-08 16:45", disposition="home")
        pv1 = m.first("PV1")
        self.assertEqual((pv1.get(36), pv1.get(45), m.first("EVN").get(6)), ("01", "202612081645", "202612081645"))
        self.assertEqual(pv1.get(44), "202612081000")

    def test_a_discharge_is_dated_by_when_they_left(self):
        m = self.msg("A03", ended_at="2026-12-08 16:45", at="2026-12-08 17:00", disposition="home")
        self.assertEqual((m.first("EVN").get(6), m.first("PV1").get(45)), ("202612081645", "202612081645"))

    def test_an_admission_and_a_discharge_carry_only_what_belongs_to_them(self):
        a01 = self.msg("A01", disposition="home", ended_at="2026-12-08 16:45", prior_ward="Ward Z", prior_bed="Z9").first("PV1")
        self.assertEqual((a01.get(36), a01.get(45), a01.raw(6)), ("", "", ""))
        a03 = self.msg("A03", disposition="home", ended_at="2026-12-08 16:45", prior_ward="Ward Z", prior_bed="Z9").first("PV1")
        self.assertEqual(a03.raw(6), "")
        a02 = self.msg("A02", disposition="home", ended_at="2026-12-08 16:45", prior_ward="Ward Z", prior_bed="Z9").first("PV1")
        self.assertEqual((a02.get(36), a02.get(45), a02.get(6, 1)), ("", "", "Ward Z"))

    def test_how_they_left_in_the_codes_of_hl7_table_0112(self):
        got = {d: self.msg("A03", ended_at="2026-12-08 16:45", disposition=d).first("PV1").get(36) for d in V.DISPOSITIONS}
        self.assertEqual(got, {"home": "01", "referred": "05", "transferred": "02", "admitted": "09", "left_against_advice": "07",
                               "left_without_being_seen": "", "left_early": "", "died": "20"})

    def test_a_discharge_without_a_time_is_refused(self):
        with self.assertRaises(ValueError):
            H.adt_visit("A03", PATIENT, CLINIC, visit(ended_at="", disposition="home"), "X1", LATER)

    def test_the_doctor_is_in_the_pv1(self):
        self.assertIn("Dr Kofi Test", self.msg("A01").first("PV1").raw(7))

    def test_a_test_message_is_flagged_as_a_test(self):
        m = H.parse(H.adt_visit("A01", PATIENT, CLINIC, visit(), "X1", LATER, processing="T"))
        self.assertEqual(m.msh.get(11), "T")

    def test_odd_characters_in_names_are_escaped_and_come_back(self):
        m = self.msg("A01", ward="Ward A|B^C", bed="B&1")
        self.assertEqual([m.first("PV1").get(3, 1), m.first("PV1").get(3, 3)], ["Ward A|B^C", "B&1"])


class Sending(Base81):
    def hook(self, fmt="hl7v2", events=None, url="https://interface.example.com/hl7", clinic=None):
        ep, _ = WH.add_endpoint(self.conn, clinic or self.clinic, 1, url, events or [], fmt=fmt)
        self.conn.commit()
        return ep

    def queued(self, event=None):
        sql = "SELECT * FROM webhook_deliveries" + (" WHERE event = ?" if event else "") + " ORDER BY id"
        return self.conn.execute(sql, (event,) if event else ()).fetchall()

    def events(self):
        return [r["event"] for r in self.queued()]

    def data(self, row):
        return json.loads(row["payload"])["data"]

    def rendered(self, row):
        return H.parse(OUT.render(self.conn, row, self.clinic, LATER))

    def clear(self):
        self.conn.execute("DELETE FROM webhook_deliveries")

    # ---------------------------------------------------------------- admission
    def test_an_inpatient_who_arrives_is_reported_as_admitted(self):
        self.hook()
        vid = self.stay(1)
        rows = self.queued("visit.admitted")
        self.assertEqual(len(rows), 1)
        d = self.data(rows[0])
        self.assertEqual((d["visit_id"], d["patient_id"], d["visit_type"], d["arrived_at"], d["ward"], d["bed"]), (vid, 1, "inpatient", at("10:00"), "", ""))
        m = self.rendered(rows[0])
        self.assertEqual((m.type, m.event), ("ADT", "A01"))

    def test_a_day_case_and_an_emergency_arrival_are_reported_too(self):
        self.hook()
        self.stay(1, "day_case")
        self.stay(2, "emergency")
        self.assertEqual(self.events(), ["visit.admitted", "visit.admitted"])
        self.assertEqual([self.rendered(r).first("PV1").get(2) for r in self.queued()], ["I", "E"])

    def test_an_outpatient_visit_sends_nothing(self):
        self.hook()
        vid = self.stay(1, "outpatient")
        V.finish(self.conn, self.clinic, 1, vid, "home", now=LATER)
        self.assertEqual(self.queued(), [])

    def test_a_planned_visit_that_begins_is_reported_when_it_begins_not_when_planned(self):
        self.hook()
        vid = V.plan(self.conn, self.clinic, 1, 1, "inpatient", at("09:00"), now=NOW)
        self.assertEqual(self.queued(), [])
        V.arrive(self.conn, self.clinic, 1, 1, "inpatient", visit_id=vid, now=NOW)
        self.assertEqual(self.events(), ["visit.admitted"])

    def test_an_emergency_admitted_to_the_wards_is_a_discharge_of_the_emergency_visit_and_an_admission(self):
        self.hook()
        ed = self.stay(1, "emergency")
        self.clear()
        stay = V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=LATER)
        got = [(r["event"], self.data(r)["visit_id"], self.data(r).get("disposition")) for r in self.queued()]
        self.assertEqual(got, [("visit.discharged", ed, "admitted"), ("visit.admitted", stay, None)])
        a03, a01 = (self.rendered(r) for r in self.queued())
        self.assertEqual((a03.event, a03.first("PV1").get(36), a01.event, a01.first("PV1").get(2)), ("A03", "09", "A01", "I"))

    def test_the_doctor_of_the_visit_is_named_in_the_message(self):
        self.hook()
        V.arrive(self.conn, self.clinic, 1, 1, "inpatient", provider_id=1, now=NOW)
        name = self.conn.execute("SELECT name FROM providers WHERE id = 1").fetchone()[0]
        self.assertIn(name, self.rendered(self.queued()[0]).first("PV1").raw(7))
        self.assertIsNotNone(self.data(self.queued()[0])["provider_id"])

    def test_a_doctor_of_another_clinic_is_never_named(self):
        self.hook()
        self.stay(1)
        theirs = self.conn.execute("INSERT INTO providers(clinic_id, name) VALUES (2, 'Dr Other Clinic')").lastrowid
        row = self.queued()[0]
        self.conn.execute("UPDATE webhook_deliveries SET payload = ? WHERE id = ?",
                          (json.dumps({"event": "visit.admitted", "data": dict(self.data(row), provider_id=theirs)}), row["id"]))
        self.assertNotIn("Other Clinic", OUT.render(self.conn, self.queued()[0], self.clinic, LATER))

    def test_a_visit_with_no_doctor_has_an_empty_doctor_field(self):
        self.hook()
        self.stay(1)
        self.assertEqual(self.rendered(self.queued()[0]).first("PV1").raw(7), "")

    def test_the_discharge_from_the_emergency_department_names_the_bay_they_left(self):
        self.hook()
        ed = self.stay(1, "emergency")
        self.assign(ed, self.bed(self.ward("Emergency", "emergency"), "Bay 3"))
        self.clear()
        V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=LATER)
        a03 = self.rendered(self.queued("visit.discharged")[0])
        self.assertEqual([a03.first("PV1").get(3, 1), a03.first("PV1").get(3, 3), a03.first("PV1").get(2)], ["Emergency", "Bay 3", "E"])
        a01 = self.rendered(self.queued("visit.admitted")[0])
        self.assertEqual((a01.first("PV1").get(2), a01.first("PV1").raw(3)), ("I", ""))          # not in a ward bed yet

    # ---------------------------------------------------------------- beds
    def test_the_first_bed_is_reported_as_a_transfer_from_nowhere(self):
        self.hook()
        vid = self.stay(1)
        self.clear()
        wid = self.ward("Ward A")
        self.assign(vid, self.bed(wid, "B1"), now=NOW)
        rows = self.queued("visit.transferred")
        self.assertEqual(len(rows), 1)
        d = self.data(rows[0])
        self.assertEqual((d["ward"], d["bed"], d["prior_ward"], d["prior_bed"]), ("Ward A", "B1", "", ""))
        m = self.rendered(rows[0])
        self.assertEqual((m.event, m.first("PV1").get(3, 1), m.first("PV1").get(3, 3)), ("A02", "Ward A", "B1"))

    def test_a_move_names_the_bed_it_left_and_the_one_it_went_to(self):
        self.hook()
        vid = self.stay(1)
        a = self.bed(self.ward("Ward A"), "B1")
        b = self.bed(self.ward("Ward B"), "B4")
        self.assign(vid, a)
        self.clear()
        W.move(self.conn, self.clinic, 1, vid, b, now=LATER)
        d = self.data(self.queued("visit.transferred")[0])
        self.assertEqual((d["ward"], d["bed"], d["prior_ward"], d["prior_bed"], d["at"]), ("Ward B", "B4", "Ward A", "B1", at("14:30")))
        self.assertEqual(d["arrived_at"], at("10:00"))          # the time they were admitted, not the time of the move

    def test_a_refused_move_sends_nothing(self):
        self.hook()
        vid = self.stay(1)
        a = self.bed(self.ward("Ward A"), "B1")
        self.assign(vid, a)
        self.clear()
        with self.assertRaises(W.WardError):
            W.move(self.conn, self.clinic, 1, vid, a, now=LATER)
        self.assertEqual(self.queued(), [])

    def test_releasing_a_bed_alone_sends_nothing(self):
        self.hook()
        vid = self.stay(1)
        self.assign(vid, self.bed())
        self.clear()
        W.release(self.conn, self.clinic, 1, vid, now=LATER)
        self.assertEqual(self.queued(), [])

    # ---------------------------------------------------------------- discharge
    def test_finishing_a_stay_reports_a_discharge_with_the_place_they_left_and_how(self):
        self.hook()
        vid = self.stay(1)
        self.assign(vid, self.bed(self.ward("Ward A"), "B1"))
        self.clear()
        V.finish(self.conn, self.clinic, 1, vid, "home", now=LATER)
        d = self.data(self.queued("visit.discharged")[0])
        self.assertEqual((d["ward"], d["bed"], d["ended_at"], d["disposition"], d["at"]), ("Ward A", "B1", at("14:30"), "home", at("14:30")))
        m = self.rendered(self.queued()[0])
        self.assertEqual((m.event, m.first("PV1").get(36), m.first("PV1").get(45), m.first("PV1").get(3, 3)), ("A03", "01", "202612081430", "B1"))

    def test_a_discharge_dated_earlier_uses_that_time(self):
        self.hook()
        vid = self.stay(1)
        self.clear()
        V.finish(self.conn, self.clinic, 1, vid, "left_against_advice", at=at("12:05"), now=LATER)
        d = self.data(self.queued()[0])
        self.assertEqual((d["ended_at"], d["at"]), (at("12:05"), at("12:05")))

    def test_a_refused_finish_sends_nothing(self):
        self.hook()
        vid = self.stay(1)
        self.clear()
        with self.assertRaises(V.VisitError):
            V.finish(self.conn, self.clinic, 1, vid, "admitted", now=LATER)
        self.assertEqual(self.queued(), [])

    # ---------------------------------------------------------------- who gets it and what goes out
    def test_a_message_is_queued_for_an_address_that_asked_for_it_only(self):
        a = self.hook(events=["visit.discharged"])
        b = self.hook(events=["patient.created"], url="https://b.example.com/x")
        vid = self.stay(1)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=LATER)
        self.assertEqual([(r["endpoint_id"], r["event"]) for r in self.queued()], [(a, "visit.discharged")])
        self.assertNotEqual(a, b)

    def test_an_address_set_up_before_this_version_does_not_get_stay_messages(self):
        ep = self.hook(events=["patient.created", "patient.updated", "appointment.booked", "appointment.updated"])
        self.stay(1)
        self.assertEqual(self.queued(), [])
        self.assertIsNotNone(ep)

    def test_an_hl7_address_that_ticks_nothing_gets_all_seven(self):
        ep = self.hook(events=[])
        got = self.conn.execute("SELECT events FROM webhook_endpoints WHERE id = ?", (ep,)).fetchone()[0].split(",")
        self.assertEqual(sorted(got), sorted(OUT.HL7_EVENTS))
        self.assertEqual({"visit.admitted", "visit.transferred", "visit.discharged"} - set(got), set())
        self.assertEqual(len(got), 7)

    def test_a_json_address_that_picks_one_stay_event_gets_only_that(self):
        ep = self.hook(fmt="json", events=["visit.discharged"])
        self.assertEqual(self.conn.execute("SELECT events FROM webhook_endpoints WHERE id = ?", (ep,)).fetchone()[0], "visit.discharged")
        vid = self.stay(1)
        self.assertEqual(self.queued(), [])
        V.finish(self.conn, self.clinic, 1, vid, "home", now=LATER)
        self.assertEqual(self.events(), ["visit.discharged"])

    def test_each_stay_event_can_be_picked_alone_for_a_json_address(self):
        for n, event in enumerate(("visit.admitted", "visit.transferred", "visit.discharged")):
            ep = self.hook(fmt="json", events=[event], url=f"https://j{n}.example.com/x")
            self.assertEqual(self.conn.execute("SELECT events FROM webhook_endpoints WHERE id = ?", (ep,)).fetchone()[0], event)

    def test_a_json_address_asking_for_everything_gets_them_as_json(self):
        self.hook(fmt="json")
        self.stay(1)
        row = self.queued()[0]
        self.assertEqual(row["event"], "visit.admitted")
        self.assertEqual(json.loads(row["payload"])["event"], "visit.admitted")

    def test_another_clinics_address_gets_nothing(self):
        self.hook(clinic=self.other)
        self.stay(1)
        self.assertEqual(self.queued(), [])

    def test_a_switched_off_address_gets_nothing(self):
        ep = self.hook()
        self.conn.execute("UPDATE webhook_endpoints SET active = 0 WHERE id = ?", (ep,))
        self.stay(1)
        self.assertEqual(self.queued(), [])

    def test_the_words_staff_typed_never_go_out(self):
        self.hook()
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", reason="SECRET-REASON chest pain", location="SECRET-PLACE bay 9", now=NOW)
        self.assign(vid, self.bed(self.ward("Ward A"), "B1"))
        V.finish(self.conn, self.clinic, 1, vid, "home", note="SECRET-NOTE went well", now=LATER)
        for row in self.queued():
            self.assertNotIn("SECRET", row["payload"])
            self.assertNotIn("SECRET", OUT.render(self.conn, row, self.clinic, LATER))
        self.assertEqual(len(self.queued()), 3)

    def test_the_triage_level_never_goes_out(self):
        self.hook()
        self.stay(1, "emergency")
        self.assertNotIn("triage", self.queued()[0]["payload"])

    def test_a_stay_of_another_clinic_is_not_reported_to_this_clinic(self):
        vid = self.stay(1)
        self.hook(clinic=self.other)
        self.clear()
        SH.emit(self.conn, 2, "visit.admitted", vid, at("10:00"))
        self.assertEqual(self.queued(), [])

    def test_only_a_stay_event_can_be_queued(self):
        vid = self.stay(1)
        self.hook()
        for bad in ("patient.created", "visit.arrived", "", None):
            with self.assertRaises(ValueError, msg=str(bad)):
                SH.emit(self.conn, 1, bad, vid, at("10:00"))
        self.assertEqual(self.queued(), [])

    def test_the_audit_trail_is_unchanged_by_the_messages(self):
        self.hook()
        before = self.count("audit_log")
        vid = self.stay(1)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=LATER)
        actions = [r[0] for r in self.conn.execute("SELECT action FROM audit_log ORDER BY id").fetchall()][before:]
        self.assertEqual(actions, ["visit.arrive", "visit.finish"])

    # ---------------------------------------------------------------- rendering later
    def test_a_message_for_a_patient_who_is_gone_cannot_be_sent(self):
        self.hook()
        self.stay(1)
        row = self.queued()[0]
        self.conn.execute("UPDATE webhook_deliveries SET payload = ? WHERE id = ?",
                          (json.dumps({"event": "visit.admitted", "data": dict(self.data(row), patient_id=99999)}), row["id"]))
        with self.assertRaises(OUT.Unsendable):
            OUT.render(self.conn, self.queued()[0], self.clinic, LATER)

    def test_a_message_for_a_patient_of_another_clinic_cannot_be_sent(self):
        self.hook()
        self.stay(1)
        theirs = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (2, 'Kojo', 'Testman', '0244000999')").lastrowid
        row = self.queued()[0]
        self.conn.execute("UPDATE webhook_deliveries SET payload = ? WHERE id = ?",
                          (json.dumps({"event": "visit.admitted", "data": dict(self.data(row), patient_id=theirs)}), row["id"]))
        with self.assertRaises(OUT.Unsendable):
            OUT.render(self.conn, self.queued()[0], self.clinic, LATER)

    def test_a_message_whose_content_was_removed_cannot_be_sent(self):
        self.hook()
        self.stay(1)
        self.conn.execute("UPDATE webhook_deliveries SET payload = '{}'")
        with self.assertRaises(OUT.Unsendable):
            OUT.render(self.conn, self.queued()[0], self.clinic, LATER)

    def test_a_discharge_with_no_time_cannot_be_sent(self):
        self.hook()
        vid = self.stay(1)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=LATER)
        row = self.queued("visit.discharged")[0]
        self.conn.execute("UPDATE webhook_deliveries SET payload = ? WHERE id = ?",
                          (json.dumps({"event": "visit.discharged", "data": dict(self.data(row), ended_at="")}), row["id"]))
        with self.assertRaises(OUT.Unsendable):
            OUT.render(self.conn, self.queued("visit.discharged")[0], self.clinic, LATER)

    def test_the_control_id_is_the_delivery_number(self):
        self.hook()
        self.stay(1)
        row = self.queued()[0]
        self.assertEqual(self.rendered(row).control_id, "DOS" + str(row["id"]))


if __name__ == "__main__":
    unittest.main()
