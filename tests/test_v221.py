"""v0.221: visit events for other systems. A visit beginning, a bed given or changed and a visit ending are queued for web addresses that
ask for them. An HL7 address receives ADT A01 (an inpatient or day case begins), A04 (an emergency or outpatient visit begins), A02 (a bed
given or changed, with the bed before) and A03 (the visit ended). Nothing typed about the visit goes out. All data here is made up."""
import json

from tests import test_v77
from tests.test_v81 import Service, NOW
from dental_os.services import hl7v2 as H, visits as V, wards as W, webhooks as WH

Receiver = test_v77.Receiver
SEND_AT = test_v77._fresh_now


class Events(Service):
    def setUp(self):
        super().setUp()
        self.wid = self.ward("Ward A")
        self.b1, self.b2 = self.bed(self.wid, "B1"), self.bed(self.wid, "B2")
        self.conn.commit()

    def hook(self, fmt="hl7v2", events=None, clinic=None):
        ep, _ = WH.add_endpoint(self.conn, clinic or self.clinic, 1, "https://interface.example.com/hl7", events or [], fmt=fmt)
        self.conn.commit()
        return ep

    def queued(self):
        return [(r["event"], json.loads(r["payload"])["data"]) for r in self.conn.execute("SELECT * FROM webhook_deliveries ORDER BY id")]

    def sent(self):
        rx = Receiver()
        WH.deliver_due(self.conn, post=rx, now=SEND_AT())
        self.conn.commit()
        return [H.parse(c[1]) for c in rx.calls]

    def test_the_whole_stay_goes_out_as_adt(self):
        self.hook()
        vid = self.stay(reason="private reason words", location="private place words")
        self.assign(vid, self.b1)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW)
        self.conn.commit()
        events = [e for e, _ in self.queued()]
        self.assertEqual(events, ["visit.started", "visit.moved", "visit.moved", "visit.finished"])
        msgs = self.sent()
        self.assertEqual([(m.type, m.event) for m in msgs], [("ADT", "A01"), ("ADT", "A02"), ("ADT", "A02"), ("ADT", "A03")])
        pv1 = [m.first("PV1") for m in msgs]
        self.assertEqual([p.get(2) for p in pv1], ["I"] * 4)
        self.assertEqual([p.get(19) for p in pv1], [str(vid)] * 4)
        loc = lambda p, n: (p.get(n, 1), p.get(n, 3))
        self.assertEqual(loc(pv1[0], 3), ("", ""))                                                       # admitted before a bed
        self.assertEqual((loc(pv1[1], 3), loc(pv1[1], 6)), (("Ward A", "B1"), ("", "")))                 # a first bed: none before
        self.assertEqual((loc(pv1[2], 3), loc(pv1[2], 6)), (("Ward A", "B2"), ("Ward A", "B1")))
        self.assertEqual((loc(pv1[3], 3), loc(pv1[3], 6)), (("Ward A", "B2"), ("", "")))                 # where they were last
        self.assertEqual(pv1[3].get(45), "202612081000")
        self.assertEqual(pv1[0].get(44), "202612081000")
        for i in range(4):
            self.assertNotIn("private", self.raw(i))
        self.assertEqual(msgs[0].first("PID").get(3), "1")

    def raw(self, n):
        rows = self.conn.execute("SELECT * FROM webhook_deliveries ORDER BY id").fetchall()
        from dental_os.services import hl7outbound
        return hl7outbound.render(self.conn, rows[n], self.clinic, now=NOW)

    def test_an_emergency_registers_and_its_admission_admits(self):
        self.hook()
        ed = self.stay(kind="emergency")
        stay = V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=NOW)
        self.conn.commit()
        self.assertEqual([(e, d["id"]) for e, d in self.queued()], [("visit.started", ed), ("visit.finished", ed), ("visit.started", stay)])
        msgs = self.sent()
        self.assertEqual([m.event for m in msgs], ["A04", "A03", "A01"])
        self.assertEqual([m.first("PV1").get(2) for m in msgs], ["E", "E", "I"])
        self.assertEqual(self.queued()[1][1]["disposition"], "admitted")

    def test_classes_for_each_kind(self):
        self.hook()
        for pid, kind in ((1, "outpatient"), (2, "day_case")):
            self.stay(pid=pid, kind=kind)
        self.conn.commit()
        msgs = self.sent()
        self.assertEqual([(m.event, m.first("PV1").get(2)) for m in msgs], [("A04", "O"), ("A01", "I")])

    def test_a_json_address_gets_the_facts_and_nothing_typed(self):
        self.hook(fmt="json")
        vid = self.stay(reason="private reason words", location="private place words")
        self.assign(vid, self.b1)
        self.conn.commit()
        (_e1, d1), (_e2, d2) = self.queued()
        self.assertEqual((d2["ward"], d2["bed"], d2["prior_ward"], d2["visit_type"], d2["patient_id"]), ("Ward A", "B1", None, "inpatient", 1))
        self.assertIsNone(d1["disposition"])
        self.assertNotIn("private", json.dumps([d1, d2]))
        self.assertEqual(set(d1), {"id", "patient_id", "visit_type", "status", "at", "arrived_at", "ended_at", "disposition", "provider_id", "ward", "bed",
                                   "prior_ward", "prior_bed"})

    def test_only_addresses_that_asked_and_only_this_clinic(self):
        self.hook(events=["patient.created"])                                                             # an HL7 address for patients only
        self.hook(fmt="json", events=["payment.received"], clinic=self.clinic)
        self.hook(fmt="json", clinic=self.other)
        self.stay()
        self.conn.commit()
        self.assertEqual(self.queued(), [])
        ep = self.hook(events=["visit.moved"])
        vid = self.stay(pid=2)
        self.assign(vid, self.b1)
        self.conn.commit()
        self.assertEqual([(e, d["id"]) for e, d in self.queued()], [("visit.moved", vid)])
        self.assertEqual(self.conn.execute("SELECT endpoint_id FROM webhook_deliveries").fetchone()[0], ep)

    def test_hl7_with_none_ticked_takes_visit_events_too(self):
        ep = self.hook()
        events = self.conn.execute("SELECT events FROM webhook_endpoints WHERE id = ?", (ep,)).fetchone()[0].split(",")
        self.assertTrue({"visit.started", "visit.moved", "visit.finished"} <= set(events))

    def test_a_released_bed_sends_nothing_and_refusals_send_nothing(self):
        self.hook()
        vid = self.stay()
        self.assign(vid, self.b1)
        self.conn.commit()
        n = len(self.queued())
        W.release(self.conn, self.clinic, 1, vid, now=NOW)
        with self.assertRaises(W.WardError):
            W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        self.conn.rollback()
        with self.assertRaises(V.VisitError):
            V.finish(self.conn, self.clinic, 1, vid, "not a choice", now=NOW)
        self.conn.rollback()
        self.assertEqual(len(self.queued()), n)

    def test_a_visit_for_a_record_no_longer_on_file_is_not_sent(self):
        from dental_os.services import hl7outbound
        self.hook()
        self.stay()
        self.conn.commit()
        row = self.conn.execute("SELECT * FROM webhook_deliveries").fetchone()
        bad = dict(row)
        bad["payload"] = json.dumps({"data": {"id": 5, "patient_id": 99999, "visit_type": "inpatient"}})
        with self.assertRaises(hl7outbound.Unsendable):
            hl7outbound.render(self.conn, bad, self.clinic, now=NOW)
        bad["payload"] = json.dumps({"data": {"patient_id": 1}})
        with self.assertRaises(hl7outbound.Unsendable):
            hl7outbound.render(self.conn, bad, self.clinic, now=NOW)


class Builder(Service):
    def test_the_builder(self):
        p = {"id": 7, "first_name": "Kofi", "last_name": "Test", "dob": "1980-01-01", "gender": "Male", "phone": None, "email": None, "address": None}
        clinic = {"id": 1, "name": "Demo Clinic"}
        v = {"id": 3, "visit_type": "inpatient", "at": "2026-12-08 11:30", "arrived_at": "2026-12-08 09:00", "ended_at": "2026-12-09 10:15",
             "ward": "Ward|A", "bed": "B^1", "prior_ward": "Ward B", "prior_bed": "B2"}
        m = H.parse(H.adt_visit(p, clinic, "X1", "A03", v, NOW))
        self.assertEqual((m.type, m.event, m.first("EVN").get(1), m.first("EVN").get(6)), ("ADT", "A03", "A03", "20261208113000"))
        self.assertEqual(m.first("PV1").get(45), "202612091015")
        self.assertEqual((m.first("PV1").get(3, 1), m.first("PV1").get(3, 3)), ("Ward|A", "B^1"))
        self.assertEqual([x.name for x in m.segments], ["MSH", "EVN", "PID", "PV1"])                              # a hostile ward name adds nothing
        self.assertNotIn("Ward B", H.adt_visit(p, clinic, "X1", "A03", v, NOW))                         # the bed before only on a move
        self.assertIn("Ward B^^B2", H.adt_visit(p, clinic, "X1", "A02", v, NOW))
        self.assertNotIn("202612091015", H.adt_visit(p, clinic, "X1", "A02", v, NOW))                    # a discharge time only on A03
        with self.assertRaises(ValueError):
            H.adt_visit(p, clinic, "X1", "A05", v, NOW)
        self.assertEqual(H.parse(H.adt_visit(p, clinic, "X1", "A04", dict(v, visit_type="x"), NOW)).first("PV1").get(2), "U")


del test_v77
