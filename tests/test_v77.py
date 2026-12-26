"""v0.77: sending HL7 v2. A webhook address can be set to HL7: patient events go out as ADT, appointment events as SIU, the receiver's HL7
reply is read, and a reply that says "rejected" is never counted as delivered."""
import datetime
import http.server
import json
import threading
import unittest

from dental_os import db as dbmod
from dental_os.services import hl7outbound as OUT, hl7v2 as H, patients as P, serialize, webhooks as WH
from tests import dbmeta
from tests.test_all import clean_gh
from tests.test_v04 import Base

# "now" for the sender: a few minutes ahead of the real clock, because queued messages are due from the real time they were made
def _fresh_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None, microsecond=0) + datetime.timedelta(minutes=5)


# Five minutes ahead of the clock. Sending tests take it again in setUp, because a whole-suite run can reach this module long after it
# was imported, and a time taken at import would then be earlier than the deliveries queued during the test.
NOW = _fresh_now()
CLINIC = {"id": 1, "name": "KnightSmile Dental Centre"}
HOOK = "https://interface.example.com/hl7"


def ack(code="AA", text="", control="DOS1", version="2.5"):
    """What a receiver sends back."""
    segs = [f"MSH|^~\\&|ENGINE|CITYHOSP|DENTALOS|KS|20261208093001||ACK^A04^ACK|R1|P|{version}", f"MSA|{code}|{control}|{text}"]
    if code in ("AE", "AR") and text:
        segs.append(f"ERR|||207^Application internal error^HL70357|E||||{text}")
    return "\r".join(segs) + "\r"


class Receiver:
    """A stand-in for the other system. Records what it was sent and answers from a list of (status, body)."""

    def __init__(self, replies=None):
        self.calls, self.replies = [], list(replies or [])

    def __call__(self, url, body, headers, allow_private=False, want_body=False):
        self.calls.append((url, body, headers))
        status, reply = self.replies.pop(0) if self.replies else (200, ack())
        return (status, reply.encode() if isinstance(reply, str) else reply) if want_body else status


class Builders(unittest.TestCase):
    P = {"id": 41, "first_name": "Ama", "last_name": "Mensah", "dob": "1990-03-04", "gender": "Female", "phone": "+233244123456",
         "email": "ama@example.com", "address": "12 Ring Rd, Accra"}

    def test_updated_patient_is_an_a08(self):
        m = H.parse(H.adt_a04(self.P, CLINIC, "X1", NOW, event="A08"))
        self.assertEqual((m.type, m.event, m.first("EVN").get(1)), ("ADT", "A08", "A08"))
        with self.assertRaises(ValueError):
            H.adt_a04(self.P, CLINIC, "X1", NOW, event="A99")

    def test_a_test_message_says_it_is_a_test(self):
        m = H.parse(H.adt_a04(self.P, CLINIC, "X2", NOW, processing="T"))
        self.assertEqual(m.msh.get(11), "T")
        self.assertEqual(H.parse(H.adt_a04(self.P, CLINIC, "X2", NOW)).msh.get(11), "P")

    def test_text_is_declared_utf8_and_accents_survive(self):
        text = H.adt_a04(dict(self.P, last_name="Ouédraogo", first_name="Aïcha"), CLINIC, "X3", NOW)
        m = H.parse(text.encode("utf-8"))
        self.assertEqual(m.msh.get(18), "UNICODE UTF-8")
        self.assertEqual((m.first("PID").get(5, 1), m.first("PID").get(5, 2)), ("Ouédraogo", "Aïcha"))

    def test_filler_status_and_event_for_each_kind_of_appointment(self):
        self.assertEqual(H.siu_status("scheduled"), ("Booked", None))
        self.assertEqual(H.siu_status("complete"), ("Complete", None))
        self.assertEqual(H.siu_status("broken", "cancelled"), ("Cancelled", "S15"))
        self.assertEqual(H.siu_status("broken", "missed"), ("Noshow", "S26"))
        self.assertEqual(H.siu_status("asap"), ("Waitlist", None))
        self.assertEqual(H.siu_status(None), ("Pending", None))
        self.assertEqual(H.siu_status("something new"), ("Pending", None))

    def test_every_appointment_event_can_be_built_and_read(self):
        appt = {"id": 9, "start_at": "2026-12-09 14:30", "duration_min": 30, "category": "Check-up", "status": "broken", "break_reason": "cancelled"}
        for ev in ("S12", "S14", "S15", "S26"):
            m = H.parse(H.siu_s12(appt, self.P, CLINIC, "Dr Osei", "X4", NOW, event=ev))
            self.assertEqual((m.type, m.event, m.first("SCH").get(25)), ("SIU", ev, "Cancelled"))
        with self.assertRaises(ValueError):
            H.siu_s12(appt, self.P, CLINIC, "Dr Osei", "X4", NOW, event="S99")


class Replies(unittest.TestCase):
    def test_accepted(self):
        self.assertEqual(OUT.read_ack(ack("AA"))[0], "ok")
        self.assertEqual(OUT.read_ack(ack("CA"))[0], "ok")
        self.assertEqual(OUT.read_ack(ack("AA").encode())[0], "ok")

    def test_error_may_pass_so_it_is_retried(self):
        self.assertEqual(OUT.read_ack(ack("AE", "Database busy")), ("retry", "Database busy"))

    def test_refusal_is_final_and_gives_the_reason(self):
        self.assertEqual(OUT.read_ack(ack("AR", "Unknown patient class")), ("reject", "Unknown patient class"))
        self.assertEqual(OUT.read_ack(ack("CR"))[0], "reject")

    def test_the_reason_is_kept_short_and_on_one_line(self):
        verdict, text = OUT.read_ack(ack("AR", "line one   line\ttwo " + "x" * 500))
        self.assertEqual(verdict, "reject")
        self.assertLessEqual(len(text), OUT.SENDER_NOTE_LIMIT)
        self.assertNotIn("\n", text)
        self.assertTrue(text.startswith("line one line two"))

    def test_no_hl7_reply_leaves_it_to_the_http_status(self):
        for body in (b"", None, b"OK", b'{"status":"received"}', b"This is not HL7", b"MSH|", ack("AA").replace("MSA", "XXX")):
            self.assertEqual(OUT.read_ack(body)[0], "none", body)

    def test_a_refusal_in_a_version_we_cannot_read_still_counts(self):
        # HL7 2.9 is newer than we parse in full, but "rejected" must never be taken for "delivered"
        verdict, text = OUT.read_ack(ack("AR", "Not accepted", version="2.9"))
        self.assertEqual(verdict, "reject")
        self.assertIn("Not accepted", text)
        self.assertEqual(OUT.read_ack(ack("AE", version="2.9"))[0], "retry")
        self.assertEqual(OUT.read_ack(ack("AA", version="2.9"))[0], "ok")

    def test_garbage_never_raises(self):
        import random
        rng = random.Random(77)
        for _ in range(2000):
            blob = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 80)))
            self.assertIn(OUT.read_ack(blob)[0], ("ok", "retry", "reject", "none"))


class Sending(Base):
    def setUp(self):
        global NOW
        NOW = _fresh_now()
        super().setUp()
        self.conn = self.db()
        self.conn.execute("INSERT INTO chairs(clinic_id, name) VALUES (1, 'Chair 1')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def clinic(self, cid=1):
        return self.conn.execute("SELECT * FROM clinics WHERE id = ?", (cid,)).fetchone()

    def hook(self, fmt="hl7v2", events=None, url=HOOK, clinic=1):
        ep, secret = WH.add_endpoint(self.conn, self.clinic(clinic), 1, url, events or [], fmt=fmt)
        self.conn.commit()
        return ep, secret

    def appt(self, status="scheduled", start="2026-12-10 10:00", reason=None, notes="private note", patient=1):
        cur = self.conn.execute("""INSERT INTO appointments(clinic_id, patient_id, provider_id, chair_id, start_at, duration_min, status, category, notes, break_reason)
                                   VALUES (1, ?, 1, 1, ?, 40, ?, 'Root canal', ?, ?)""", (patient, start, status, notes, reason))
        self.conn.commit()
        return self.conn.execute("SELECT * FROM appointments WHERE id = ?", (cur.lastrowid,)).fetchone()

    def run_due(self, rx, now=None):
        out = WH.deliver_due(self.conn, post=rx, now=now or NOW)
        self.conn.commit()
        return out

    def rows(self):
        return self.conn.execute("SELECT * FROM webhook_deliveries ORDER BY id").fetchall()

    def sent(self, rx, n=0):
        return H.parse(rx.calls[n][1])

    # ---------------------------------------------------------------- setting it up
    def test_an_address_has_a_format(self):
        ep1, _ = self.hook("hl7v2")
        ep2, _ = self.hook("json", url="https://other.example.com/x")
        a, b = (self.conn.execute("SELECT format, events FROM webhook_endpoints WHERE id = ?", (i,)).fetchone() for i in (ep1, ep2))
        self.assertEqual(a["format"], "hl7v2")
        self.assertEqual(sorted(a["events"].split(",")), sorted(OUT.HL7_EVENTS))          # never "*": payments have no HL7 form
        self.assertEqual((b["format"], b["events"]), ("json", "*"))

    def test_hl7_takes_only_events_it_can_write(self):
        ep, _ = self.hook("hl7v2", events=["payment.received", "patient.created", "invoice.issued"])
        self.assertEqual(self.conn.execute("SELECT events FROM webhook_endpoints WHERE id = ?", (ep,)).fetchone()[0], "patient.created")
        ep2, _ = self.hook("hl7v2", events=["payment.received"], url="https://b.example.com/x")        # nothing usable ticked: all of them
        self.assertEqual(len(self.conn.execute("SELECT events FROM webhook_endpoints WHERE id = ?", (ep2,)).fetchone()[0].split(",")), 8)      # 0.221: with the three visit events, 0.239: and the cancel

    def test_an_unknown_format_is_refused(self):
        for bad in ("xml", "HL7", "json;other", "hl7v3"):
            with self.assertRaises(WH.WebhookError, msg=bad):
                WH.add_endpoint(self.conn, self.clinic(), 1, HOOK, [], fmt=bad)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM webhook_endpoints").fetchone()[0], 0)

    def test_the_address_rules_still_apply_to_hl7(self):
        for url in ("http://x.example.com/a", "https://127.0.0.1/a", "https://10.0.0.1/a", "https://localhost/a"):
            with self.assertRaises(WH.WebhookError, msg=url):
                WH.add_endpoint(self.conn, self.clinic(), 1, url, [], fmt="hl7v2")

    @dbmeta.sqlite_only
    def test_an_old_database_gets_the_column_and_keeps_its_addresses(self):
        import sqlite3
        old = sqlite3.connect(":memory:")
        old.execute("CREATE TABLE webhook_endpoints (id INTEGER PRIMARY KEY, clinic_id INTEGER, url TEXT, secret TEXT, events TEXT DEFAULT '*')")
        old.execute("INSERT INTO webhook_endpoints(clinic_id, url, secret) VALUES (1, 'https://old.example.com/x', 's')")
        for table, column, ddl in dbmod.COLUMN_UPGRADES:
            if table == "webhook_endpoints":
                dbmod.ensure_column(old, table, column, ddl)
        self.assertEqual(old.execute("SELECT url, format FROM webhook_endpoints").fetchone(), ("https://old.example.com/x", "json"))

    # ---------------------------------------------------------------- patients
    def test_a_new_patient_goes_out_as_adt_a04_and_is_signed(self):
        _, secret = self.hook()
        data = clean_gh({"first_name": "Yaw", "last_name": "Boateng", "phone": "0244000111", "dob": "1985-02-03", "gender": "Male"})
        pid = P.create(self.conn, 1, None, data, allow_duplicates=True)
        self.conn.commit()
        rx = Receiver()
        self.assertEqual(self.run_due(rx), {"sent": 1, "retry": 0, "dead": 0})
        url, body, headers = rx.calls[0]
        self.assertEqual((url, headers["Content-Type"]), (HOOK, "application/hl7-v2"))
        self.assertTrue(WH.verify(secret, headers["X-DentalOS-Signature"], body, now=NOW.replace(tzinfo=datetime.timezone.utc).timestamp()))
        m = H.parse(body)
        self.assertEqual((m.type, m.event, m.msh.get(11)), ("ADT", "A04", "P"))
        self.assertEqual(m.control_id, "DOS" + str(self.rows()[0]["id"]))
        p = H.patient_from_adt(m)
        self.assertEqual((p["mrn"], p["family"], p["given"], p["dob"], p["gender"]), (str(pid), "Boateng", "Yaw", "1985-02-03", "Male"))
        self.assertEqual(self.rows()[0]["status"], "sent")

    def test_a_changed_patient_goes_out_as_adt_a08(self):
        self.hook()
        row = self.conn.execute("SELECT * FROM patients WHERE id = 1").fetchone()
        WH.emit(self.conn, 1, "patient.updated", serialize.patient(row))
        self.conn.commit()
        rx = Receiver()
        self.run_due(rx)
        self.assertEqual((self.sent(rx).event, H.patient_from_adt(self.sent(rx))["family"]), ("A08", "Mensah"))

    def test_a_hostile_name_cannot_add_segments(self):
        self.hook()
        row = dict(self.conn.execute("SELECT * FROM patients WHERE id = 1").fetchone())
        row["first_name"] = "Ama|X^Y\rDG1|1\x1c\x0b"
        WH.emit(self.conn, 1, "patient.created", serialize.patient(row))
        self.conn.commit()
        rx = Receiver()
        self.run_due(rx)
        self.assertEqual([s.name for s in self.sent(rx).segments], ["MSH", "EVN", "PID", "PV1"])

    # ---------------------------------------------------------------- appointments
    def test_a_booking_goes_out_as_siu_s12_with_the_dentist_and_nothing_private(self):
        self.hook()
        a = self.appt(notes="Patient is afraid of needles; owes money", reason=None)
        WH.emit(self.conn, 1, "appointment.booked", serialize.appointment(a))
        self.conn.commit()
        rx = Receiver()
        self.run_due(rx)
        text = rx.calls[0][1].decode()
        m = H.parse(text)
        self.assertEqual((m.type, m.event), ("SIU", "S12"))
        self.assertEqual((m.first("SCH").get(1), m.first("SCH").get(7), m.first("SCH").get(9), m.first("SCH").get(25)), (str(a["id"]), "Root canal", "40", "Booked"))
        self.assertEqual((m.first("AIP").get(6), m.first("AIP").get(3, 2)), ("202612101000", "Dr 1"))
        self.assertEqual((m.first("PID").get(5, 1), m.first("PID").get(5, 2)), ("Mensah", "Ama"))
        for secret in ("afraid", "needles", "owes"):
            self.assertNotIn(secret, text)

    def test_cancelled_missed_and_completed_appointments(self):
        self.hook()
        cases = [(("broken", "cancelled"), "S15", "Cancelled"), (("broken", "missed"), "S26", "Noshow"), (("complete", None), "S14", "Complete"),
                 (("scheduled", None), "S14", "Booked")]
        for (status, reason), event, filler in cases:
            a = self.appt(status=status, reason=reason)
            WH.emit(self.conn, 1, "appointment.updated", serialize.appointment(a))
        self.conn.commit()
        rx = Receiver()
        self.run_due(rx)
        got = [(self.sent(rx, i).event, self.sent(rx, i).first("SCH").get(25)) for i in range(len(cases))]
        self.assertEqual(got, [(e, f) for _, e, f in cases])

    def test_a_visit_with_no_time_is_not_sent_as_hl7_but_still_goes_to_json(self):
        hl7, _ = self.hook()
        js, _ = self.hook("json", url="https://json.example.com/x")
        a = self.appt(status="unscheduled", start=None)
        WH.emit(self.conn, 1, "appointment.booked", serialize.appointment(a))
        self.conn.commit()
        self.assertEqual([r["endpoint_id"] for r in self.rows()], [js])

    def test_an_appointment_for_a_patient_of_another_clinic_is_refused(self):
        self.hook()
        a = self.appt(patient=3)                                     # patient 3 belongs to clinic two
        WH.emit(self.conn, 1, "appointment.booked", serialize.appointment(a))
        self.conn.commit()
        rx = Receiver()
        self.assertEqual(self.run_due(rx)["dead"], 1)
        self.assertEqual(rx.calls, [])
        self.assertIn("no longer on file", self.rows()[0]["error"])

    def test_other_clinics_events_never_reach_this_address(self):
        self.hook()
        WH.emit(self.conn, 2, "patient.created", {"id": 3, "first_name": "Zed", "last_name": "Other"})
        self.conn.commit()
        self.assertEqual(self.rows(), [])

    # ---------------------------------------------------------------- what the receiver says
    def queue_patient(self):
        row = self.conn.execute("SELECT * FROM patients WHERE id = 1").fetchone()
        WH.emit(self.conn, 1, "patient.created", serialize.patient(row))
        self.conn.commit()

    def test_a_refusal_is_not_delivery_and_is_not_retried(self):
        self.hook()
        self.queue_patient()
        rx = Receiver([(200, ack("AR", "Unknown facility CLINIC1"))])
        self.assertEqual(self.run_due(rx), {"sent": 0, "retry": 0, "dead": 1})
        r = self.rows()[0]
        self.assertEqual((r["status"], r["attempts"], r["response_code"]), ("dead", 1, 200))
        self.assertEqual(r["error"], "The receiver refused the message: Unknown facility CLINIC1")
        self.assertEqual(self.run_due(rx, NOW + datetime.timedelta(days=2)), {"sent": 0, "retry": 0, "dead": 0})       # nothing more happens
        WH.retry(self.conn, self.clinic(), 1, r["id"])                # staff fix the receiver, then press "Try again"
        self.conn.commit()
        self.assertEqual(self.run_due(Receiver(), NOW + datetime.timedelta(days=2))["sent"], 1)

    def test_an_error_reply_is_retried_on_the_usual_schedule(self):
        self.hook()
        self.queue_patient()
        rx = Receiver([(200, ack("AE", "Database busy")), (200, ack("AA"))])
        self.assertEqual(self.run_due(rx), {"sent": 0, "retry": 1, "dead": 0})
        r = self.rows()[0]
        self.assertEqual((r["status"], r["next_try_at"], r["error"]), ("pending", (NOW + datetime.timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S"), "The receiver reported an error: Database busy"))
        self.assertEqual(self.run_due(rx, NOW + datetime.timedelta(minutes=2))["sent"], 1)
        self.assertEqual(len(rx.calls), 2)
        self.assertEqual(H.parse(rx.calls[0][1]).control_id, H.parse(rx.calls[1][1]).control_id)       # the same message number on a retry

    def test_a_plain_200_with_no_hl7_reply_counts_as_delivered(self):
        self.hook()
        self.queue_patient()
        self.assertEqual(self.run_due(Receiver([(200, b"")]))["sent"], 1)

    def test_a_web_error_is_retried_as_for_any_webhook(self):
        self.hook()
        self.queue_patient()
        self.assertEqual(self.run_due(Receiver([(503, "")]))["retry"], 1)
        self.assertEqual(self.rows()[0]["error"], "The receiver answered 503")

    def test_a_refusal_does_not_hide_behind_a_web_error_code_and_vice_versa(self):
        self.hook()
        self.queue_patient()
        self.assertEqual(self.run_due(Receiver([(400, ack("AA"))]))["retry"], 1)        # an HTTP 400 is a failure whatever the body says

    # ---------------------------------------------------------------- test button, empty content, other events
    def test_the_test_button_sends_a_message_marked_as_a_test(self):
        ep, _ = self.hook()
        WH.send_test(self.conn, self.clinic(), 1, ep)
        self.conn.commit()
        rx = Receiver()
        self.run_due(rx)
        m = self.sent(rx)
        self.assertEqual((m.type, m.event, m.msh.get(11)), ("ADT", "A04", "T"))
        self.assertEqual(m.first("PID").get(5, 1), "TEST")

    def test_removed_content_is_never_sent(self):
        self.hook()
        self.queue_patient()
        self.conn.execute("UPDATE webhook_deliveries SET payload = '{}'")
        self.conn.commit()
        rx = Receiver()
        self.assertEqual(self.run_due(rx)["dead"], 1)
        self.assertEqual(rx.calls, [])
        self.assertIn("removed", self.rows()[0]["error"])

    def test_an_event_with_no_hl7_form_is_stopped_not_sent_as_json(self):
        ep, _ = self.hook()
        self.conn.execute("INSERT INTO webhook_deliveries(clinic_id, endpoint_id, event, payload) VALUES (1, ?, 'payment.received', ?)",
                          (ep, json.dumps({"data": {"id": 1, "amount_p": 5000}})))
        self.conn.commit()
        rx = Receiver()
        self.assertEqual(self.run_due(rx)["dead"], 1)
        self.assertEqual(rx.calls, [])
        self.assertIn("no HL7 form", self.rows()[0]["error"])

    def test_a_json_address_is_unchanged(self):
        self.hook("json")
        self.queue_patient()
        calls = []

        def old_style(url, body, headers, allow_private=False):          # a sender written before 0.77 takes no want_body
            calls.append((body, headers))
            return 200
        self.assertEqual(self.run_due(old_style)["sent"], 1)
        body, headers = calls[0]
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(json.loads(body)["event"], "patient.created")

    def test_one_batch_serves_json_and_hl7_addresses_together(self):
        self.hook("hl7v2")
        self.hook("json", url="https://json.example.com/x")
        self.queue_patient()
        rx = Receiver()
        self.assertEqual(self.run_due(rx)["sent"], 2)
        self.assertEqual(sorted(h["Content-Type"] for _, _, h in rx.calls), ["application/hl7-v2", "application/json"])

    # ---------------------------------------------------------------- the real web request
    def test_the_real_sender_hands_back_the_reply_when_asked(self):
        got = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
                got["type"] = self.headers["Content-Type"]
                reply = ack("AR", "No such clinic").encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{srv.server_port}/hl7"
            text = H.adt_a04(Builders.P, CLINIC, "R1", NOW)
            status, reply = WH.https_post(url, text.encode(), {"Content-Type": OUT.MIME}, allow_private=True, want_body=True)
            self.assertEqual(status, 200)
            self.assertEqual(OUT.read_ack(reply), ("reject", "No such clinic"))
            self.assertEqual(got["type"], "application/hl7-v2")
            self.assertEqual(WH.https_post(url, b"x", {}, allow_private=True), 200)              # still just the status by default
        finally:
            srv.shutdown()

    # ---------------------------------------------------------------- the settings screen
    def test_the_manager_can_add_an_hl7_address_and_sees_it_marked(self):
        c = self.login("mgr")
        r = self.post(c, "/integrations", {"action": "hook_add", "url": HOOK, "format": "hl7v2", "events": ["patient.created", "payment.received"]})
        self.assertEqual(r.status_code, 200)                                                  # the page that shows the signing secret once
        self.assertIn("whsec_", r.get_data(as_text=True))
        row = self.conn.execute("SELECT format, events FROM webhook_endpoints").fetchone()
        self.assertEqual((row["format"], row["events"]), ("hl7v2", "patient.created"))
        self.assertIn("HL7 v2", self.page(c, "/integrations"))

    def test_a_bad_format_from_the_form_is_refused_with_a_message(self):
        c = self.login("mgr")
        r = self.post(c, "/integrations", {"action": "hook_add", "url": HOOK, "format": "xml"}, follow_redirects=True)
        self.assertIn("Choose JSON or HL7 v2.", r.get_data(as_text=True))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM webhook_endpoints").fetchone()[0], 0)

    def test_no_format_in_the_form_means_json_as_before(self):
        c = self.login("mgr")
        self.post(c, "/integrations", {"action": "hook_add", "url": HOOK})
        self.assertEqual(self.conn.execute("SELECT format FROM webhook_endpoints").fetchone()[0], "json")


if __name__ == "__main__":
    unittest.main()
