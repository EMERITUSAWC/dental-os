"""v0.145: after a death. No message is queued, refreshed or sent to a person with a standing death record, by any channel (the send list,
WhatsApp, SMS, email, the appointment and recall links); a death can be followed by cancelling the visits still to come, switching off check-up
recalls and skipping waiting messages; and the record shows the death. All data here is made up."""
import json
from datetime import timedelta

from tests.test_v07 import Comms as _Comms, now
from tests.test_v11 import Fake, KEY, SECRET as WA_SECRET, TOKEN
from tests.test_v31 import FakeServer, FORM, SECRET as MAIL_SECRET
from tests.test_v33 import Company, SECRET as SMS_SECRET
from dental_os.services import deaths as D, mailer as ML, messaging, outbox, sms as SM, whatsapp as WA



class Comms(_Comms):
    def db(self):
        """Each connection a test opens is closed before the test's own clean-up, so none is left in a transaction that would hold up the
        removal of the PostgreSQL test schema when the run ends."""
        conn = super().db()
        self.__dict__.setdefault("_opened", []).append(conn)
        return conn

    def tearDown(self):
        for conn in self.__dict__.pop("_opened", []):
            try:
                conn.close()
            except Exception:
                pass
        super().tearDown()


def record_death(conn, pid=1, at=None, void=""):
    at = at or (now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    conn.execute("""INSERT INTO deaths(clinic_id, patient_id, died_at, place, cause_a, manner, surgery, autopsy, certified_by, void_reason, voided_at)
                    VALUES (1, ?, ?, 'here', 'Made-up cause', 'disease', 'no', 'no', 1, ?, ?)""", (pid, at, void, now().date().isoformat() if void else None))
    conn.commit()
    return conn.execute("SELECT MAX(id) FROM deaths").fetchone()[0]


class Messages(Comms):
    def test_nothing_is_queued_for_a_person_who_died(self):
        self.consent(1)
        self.consent(2)
        self.appt(days=1, pid=1)
        self.appt(days=1, pid=2)
        conn = self.db()
        record_death(conn, 1)
        self.build()
        self.assertEqual([r["patient_id"] for r in self.queued("reminder")], [2])
        self.assertIsNone(D.died(conn, 1, 2))
        self.assertEqual(D.died(conn, 2, 1), None)                 # another clinic sees no death

    def test_build_alone_queues_nothing(self):
        self.consent(1)
        self.appt(days=1, pid=1)
        conn = self.db()
        record_death(conn, 1)
        outbox.build(conn, self.clinic())
        conn.commit()
        self.assertEqual(self.queued("reminder"), [])

    def test_a_struck_death_stops_nothing(self):
        self.consent(1)
        self.appt(days=1, pid=1)
        record_death(self.db(), 1, void="wrong_person")
        self.build()
        self.assertEqual(len(self.queued("reminder")), 1)

    def test_waiting_messages_are_skipped_and_sending_is_refused(self):
        self.consent(1)
        self.appt(days=1, pid=1)
        self.build()
        oid = self.queued("reminder")[0]["id"]
        conn = self.db()
        record_death(conn, 1)
        with self.assertRaises(outbox.MessageError) as cm:
            outbox.send(conn, self.clinic(), 1, oid)
        self.assertEqual(str(cm.exception), D.DIED_MESSAGE)
        conn.rollback()
        outbox.refresh(conn, self.clinic())
        conn.commit()
        self.assertEqual(tuple(self.one("SELECT status, skip_reason FROM outbox WHERE id = ?", oid)), ("skipped", "The person has died"))

    def test_the_message_links_are_refused(self):
        self.consent(1)
        aid = self.appt(days=1, pid=1)
        conn = self.db()
        record_death(conn, 1)
        p = conn.execute("SELECT * FROM patients WHERE id = 1").fetchone()
        a = conn.execute("SELECT * FROM appointments WHERE id = ?", (aid,)).fetchone()
        for fn in (lambda: messaging.prepare(conn, self.clinic(), 1, p, a, "reminder"), lambda: messaging.prepare_recall(conn, self.clinic(), 1, p, None)):
            with self.assertRaises(PermissionError) as cm:
                fn()
            self.assertEqual(str(cm.exception), D.DIED_MESSAGE)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)

    def test_whatsapp_refuses(self):
        conn = self.db()
        WA.save_account(conn, self.clinic(), None, KEY, True, "1234567890", TOKEN, WA_SECRET, "v22.0", False)
        WA.save_mapping(conn, self.clinic(), None, "reminder", "en", "visit_reminder", "", "first_name,clinic,dentist,day,time")
        conn.commit()
        self.consent(1)
        self.appt(days=1, pid=1)
        self.build()
        oid = self.queued("reminder")[0]["id"]
        conn = self.db()
        record_death(conn, 1)
        fake = Fake()
        with self.assertRaises(outbox.MessageError) as cm:
            WA.deliver_outbox(conn, self.clinic(), 1, KEY, oid, fake)
        self.assertIn("has died", str(cm.exception))
        self.assertEqual(fake.calls, [])

    def test_email_and_sms_refuse(self):
        conn = self.db()
        conn.execute("UPDATE patients SET email = 'ama@example.com' WHERE id = 1")
        ML.save_account(conn, dict(self.clinic()), 1, MAIL_SECRET, FORM)
        SM.save_account(conn, dict(self.clinic()), 1, SMS_SECRET, {"provider": "hubtel", "sender": "SmileDent", "api_user": "hubid",
                                                                   "api_secret": "hubsecret", "enabled": "1"})
        conn.execute("INSERT INTO outbox(clinic_id, patient_id, kind, purpose, dedupe_key, due_on) VALUES (1, 1, 'birthday', 'care', 'x1', date('now'))")
        conn.commit()
        oid = conn.execute("SELECT MAX(id) FROM outbox").fetchone()[0]
        record_death(conn, 1)
        mail, company = FakeServer(), Company()
        for fn in (lambda: ML.deliver_outbox(conn, dict(self.clinic()), 1, MAIL_SECRET, oid, mail),
                   lambda: SM.deliver_outbox(conn, dict(self.clinic()), 1, SMS_SECRET, oid, company)):
            with self.assertRaises(outbox.MessageError) as cm:
                fn()
            self.assertEqual(str(cm.exception), D.DIED_MESSAGE)
        self.assertEqual((mail.sent, company.calls), ([], []))


class Close(Comms):
    def setUp(self):
        super().setUp()
        self.past = self.appt(days=-2, pid=1, status="complete")
        self.soon = self.appt(days=2, pid=1)
        self.other = self.appt(days=2, pid=2)
        conn = self.db()
        conn.execute("""INSERT INTO appointments(clinic_id, patient_id, duration_min, status) VALUES (1, 1, 30, 'asap')""")
        self.waiting = conn.execute("SELECT MAX(id) FROM appointments").fetchone()[0]
        conn.execute("INSERT INTO outbox(clinic_id, patient_id, kind, purpose, dedupe_key, due_on) VALUES (1, 1, 'birthday', 'care', 'b1', date('now'))")
        conn.execute("INSERT INTO outbox(clinic_id, patient_id, kind, purpose, dedupe_key, due_on) VALUES (1, 2, 'birthday', 'care', 'b2', date('now'))")
        conn.execute("INSERT INTO recall_types(clinic_id, name, interval_months) VALUES (1, 'Made-up check', 6)")
        t = conn.execute("SELECT MAX(id) FROM recall_types").fetchone()[0]
        conn.execute("INSERT INTO recalls(clinic_id, patient_id, type_id, due_on) VALUES (1, 1, ?, date('now'))", (t,))
        conn.execute("INSERT INTO recalls(clinic_id, patient_id, type_id, due_on) VALUES (1, 2, ?, date('now'))", (t,))
        conn.commit()

    def test_close_after_death(self):
        conn = self.db()
        dent = dict(self.user("dent"))
        with self.assertRaises(D.DeathError) as cm:
            D.close_after_death(conn, self.clinic(), dent, 1)
        self.assertIn("No death", str(cm.exception))
        record_death(conn, 1)
        with self.assertRaises(D.DeathError) as cm:
            D.close_after_death(conn, self.clinic(), dict(self.user("asst")), 1)
        self.assertIn("dentist or a manager", str(cm.exception))
        self.assertEqual([a["id"] for a in D.open_visits(conn, 1, 1, now())], [self.soon, self.waiting])
        n = D.close_after_death(conn, self.clinic(), dent, 1)
        conn.commit()
        self.assertEqual(n, {"visits": 2, "recalls": 1, "messages": 1})
        rows = {r["id"]: (r["status"], r["break_reason"]) for r in conn.execute("SELECT * FROM appointments")}
        self.assertEqual((rows[self.soon], rows[self.waiting], rows[self.past], rows[self.other]),
                         (("broken", "cancelled"), ("broken", "cancelled"), ("complete", None), ("scheduled", None)))
        self.assertEqual([tuple(r) for r in conn.execute("SELECT patient_id, status FROM recalls ORDER BY patient_id")], [(1, "disabled"), (2, "due")])
        self.assertEqual([tuple(r) for r in conn.execute("SELECT patient_id, status, skip_reason FROM outbox ORDER BY patient_id")],
                         [(1, "skipped", "The person has died"), (2, "queued", None)])
        self.assertEqual(conn.execute("SELECT detail FROM audit_log WHERE action = 'death.close'").fetchone()[0], "2 visits, 1 recalls, 1 messages")
        self.assertEqual(D.close_after_death(conn, self.clinic(), dent, 1), {"visits": 0, "recalls": 0, "messages": 0})
        with self.assertRaises(D.DeathError):
            D.close_after_death(conn, self.clinic(), dent, "1")

    def test_a_visit_that_has_begun_is_left_alone(self):
        conn = self.db()
        record_death(conn, 1)
        start = D.parse_dt(conn.execute("SELECT start_at FROM appointments WHERE id = ?", (self.soon,)).fetchone()[0])
        self.assertEqual([a["id"] for a in D.open_visits(conn, 1, 1, start)], [self.soon, self.waiting])
        self.assertEqual([a["id"] for a in D.open_visits(conn, 1, 1, start + timedelta(minutes=1))], [self.waiting])

    def test_pages(self):
        conn = self.db()
        c = self.login("dent")
        self.assertNotIn("Died ", self.page(c, "/patients/1"))
        did = record_death(conn, 1)
        page = self.page(c, "/patients/1")
        self.assertIn("/deaths/patient/1", page)
        page = self.page(c, "/deaths/patient/1")
        for word in ("No message is sent to a person who has died.", "Still open: 2 visits to come, 1 check-up recalls, 1 messages waiting."):
            self.assertIn(word, page)
        r = self.post(c, "/deaths/patient/1/close", {}, follow_redirects=True)
        self.assertIn("The visits still to come are cancelled", r.get_data(as_text=True))
        self.assertNotIn("Still open:", self.page(c, "/deaths/patient/1"))
        r = self.post(c, "/deaths/patient/2/close", {}, follow_redirects=True)
        self.assertIn("No death is recorded for this person.", r.get_data(as_text=True))
        self.assertEqual(self.post(c, "/deaths/patient/9999/close", {}).status_code, 404)
        conn.execute("UPDATE deaths SET void_reason = 'duplicate', voided_at = date('now') WHERE id = ?", (did,))
        conn.commit()
        self.assertNotIn("/deaths/patient/1\"", self.page(c, "/patients/1").split("<h1>")[1].split("</h1>")[0])
