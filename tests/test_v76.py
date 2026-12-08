"""v0.76: HL7 v2 messages (the format hospital systems and laboratory machines use). Reading, writing, escapes, ACKs, the inbound
patient message, and the messages Dental OS sends out. Nothing here touches the database."""
import datetime
import random
import unittest

from tests.test_v04 import Base
from dental_os import hl7api
from dental_os.services import apikeys, hl7v2 as H

NOW = datetime.datetime(2026, 12, 7, 9, 30, 0)
CLINIC = {"id": 7, "name": "KnightSmile Dental Centre"}

ADT = ("MSH|^~\\&|REGSYS|CITYHOSP|DENTALOS|KS|20261207083000||ADT^A04^ADT_A01|MSG0001|P|2.5.1\r"
       "EVN|A04|20261207083000\r"
       "PID|1||GH12345^^^CITYHOSP^MR||Mensah^Ama^K||19900304|F|||12 Ring Rd^^Accra^GA^^GH||0244123456^PRN^PH~^NET^Internet^ama@example.com\r"
       "PV1|1|O\r")


def patient(**kw):
    p = {"id": 41, "first_name": "Ama", "last_name": "Mensah", "dob": "1990-03-04", "gender": "Female", "phone": "+233244123456",
         "email": "ama@example.com", "address": "12 Ring Rd, Accra"}
    p.update(kw)
    return p


class Reading(unittest.TestCase):
    def test_a_normal_message(self):
        m = H.parse(ADT)
        self.assertEqual((m.type, m.event, m.control_id, m.version), ("ADT", "A04", "MSG0001", "2.5.1"))
        self.assertEqual(m.msh.get(3), "REGSYS")
        self.assertEqual([s.name for s in m.segments], ["MSH", "EVN", "PID", "PV1"])

    def test_line_endings_and_mllp_framing_are_accepted(self):
        for text in (ADT.replace("\r", "\n"), ADT.replace("\r", "\r\n"), "\x0b" + ADT + "\x1c\r"):
            self.assertEqual(H.parse(text).control_id, "MSG0001")
        self.assertEqual(H.parse(ADT.encode("utf-8")).control_id, "MSG0001")

    def test_the_separators_the_message_declares_are_used(self):
        odd = "MSH#$*!%#A#B#C#D#20261207##ADT$A08#X1#P#2.4\rPID#1##N1$$$H$MR##Doe$Jan\\T\\Co"
        m = H.parse(odd)
        self.assertEqual((m.type, m.event, m.sep.field, m.sep.comp), ("ADT", "A08", "#", "$"))
        self.assertEqual(m.first("PID").get(5, 2), "Jan\\T\\Co")     # \T\ is only an escape where ! is the escape character

    def test_repeats_and_components(self):
        pid = H.parse(ADT).first("PID")
        self.assertEqual(len(pid.reps(13)), 2)
        self.assertEqual(pid.get(5, 1), "Mensah")
        self.assertEqual(pid.get(5, 2), "Ama")
        self.assertEqual(pid.get(5, 9), "")                 # a component that is not there is empty, not an error
        self.assertEqual(pid.get(99), "")

    def test_escapes_are_undone(self):
        m = H.parse("MSH|^~\\&|A|B|C|D|20261207||ORU^R01|ID1|P|2.5\rNTE|1||Smith \\T\\ Sons \\F\\ pipe \\S\\ hat \\E\\ slash\\.br\\next \\X41\\")
        self.assertEqual(m.first("NTE").get(3), "Smith & Sons | pipe ^ hat \\ slash\nnext A")

    def test_an_escape_that_never_closes_is_kept_not_guessed(self):
        self.assertEqual(H.unescape("a\\F\\b", H.Separators()), "a|b")
        self.assertEqual(H.unescape("broken \\F", H.Separators()), "broken \\F")


class Refusals(unittest.TestCase):
    def bad(self, data, code="AE"):
        with self.assertRaises(H.Hl7Error) as cm:
            H.parse(data)
        self.assertEqual(cm.exception.code, code)

    def test_not_a_message(self):
        for data in ("", "   ", "hello", "PID|1||x", "MSH", "MSH|"):
            self.bad(data)

    def test_missing_pieces(self):
        self.bad("MSH|^~\\&|A|B|C|D|20261207||ADT^A04|ID1|P|2.5\rPID|1\r".replace("ADT^A04", ""))      # no message type
        self.bad("MSH|^~\\&|A|B|C|D|20261207||ADT^A04||P|2.5")                                          # no control id

    def test_encoding_characters_must_be_four_different_ones(self):
        self.bad("MSH|^^\\&|A|B|C|D|20261207||ADT^A04|ID1|P|2.5")
        self.bad("MSH|^~\\|A|B|C|D|20261207||ADT^A04|ID1|P|2.5")

    def test_unknown_version_is_rejected_not_guessed(self):
        self.bad("MSH|^~\\&|A|B|C|D|20261207||ADT^A04|ID1|P|9.9", "AR")

    def test_size_limits(self):
        self.bad("MSH|^~\\&|A|B|C|D|20261207||ADT^A04|ID1|P|2.5\r" + "NTE|1||" + "x" * H.MAX_BYTES, "AR")
        self.bad("MSH|^~\\&|A|B|C|D|20261207||ADT^A04|ID1|P|2.5\r" + "NTE|1\r" * (H.MAX_SEGMENTS + 5), "AR")

    def test_a_segment_with_a_bad_name(self):
        self.bad("MSH|^~\\&|A|B|C|D|20261207||ADT^A04|ID1|P|2.5\r1bad|x")

    def test_garbage_only_ever_raises_hl7_error(self):
        rnd = random.Random(76)
        alphabet = "MSH|^~\\&PID\r\n\x0b\x1c abc123éß"
        for _ in range(3000):
            text = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 80)))
            if rnd.random() < 0.5:
                text = "MSH|^~\\&|" + text
            try:
                H.parse(text)
            except H.Hl7Error:
                pass


class Replies(unittest.TestCase):
    def test_ack_echoes_the_control_id_and_swaps_the_parties(self):
        m = H.parse(ADT)
        a = H.parse(H.ack(m, "AA", now=NOW))
        self.assertEqual(a.type, "ACK")
        self.assertEqual(a.first("MSA").get(1), "AA")
        self.assertEqual(a.first("MSA").get(2), "MSG0001")
        self.assertEqual((a.msh.get(5), a.msh.get(6)), ("REGSYS", "CITYHOSP"))
        self.assertEqual(a.msh.get(7), "20261207093000")

    def test_ack_codes_and_text(self):
        m = H.parse(ADT)
        e = H.parse(H.ack(m, "AE", "The patient's names are both needed."))
        self.assertEqual((e.first("MSA").get(1), e.first("MSA").get(3)), ("AE", "The patient's names are both needed."))
        with self.assertRaises(ValueError):
            H.ack(m, "OK")

    def test_the_whole_explanation_travels_in_err_not_cut_at_80_characters(self):
        long = ("phone: " + "That number does not look right. " * 6).rstrip()
        a = H.parse(H.ack(H.parse(ADT), "AE", long))
        self.assertEqual(len(a.first("MSA").get(3)), 80)
        self.assertEqual(a.first("ERR").get(7), long)
        self.assertEqual((a.first("ERR").get(3, 1), a.first("ERR").get(4)), ("207", "E"))
        self.assertIsNone(H.parse(H.ack(H.parse(ADT), "AA", "ok")).first("ERR"))
        self.assertEqual(H.parse(H.ack(H.parse(ADT), "AR", "no")).first("ERR").get(3, 1), "200")

    def test_nack_for_a_message_we_could_not_read(self):
        n = H.parse(H.nack("Not an HL7 message.", "AE", now=NOW))
        self.assertEqual(n.first("MSA").get(1), "AE")


class InboundPatient(unittest.TestCase):
    def test_a_registered_patient(self):
        p = H.patient_from_adt(H.parse(ADT))
        self.assertEqual((p["mrn"], p["family"], p["given"], p["dob"], p["gender"]), ("GH12345", "Mensah", "Ama", "1990-03-04", "Female"))
        self.assertEqual(p["phone"], "0244123456")
        self.assertEqual(p["email"], "ama@example.com")
        self.assertEqual(p["address"], "12 Ring Rd, Accra, GA")

    def test_other_message_types_and_events_are_rejected(self):
        for head in ("ORU^R01", "ADT^A03", "SIU^S12"):
            m = H.parse(ADT.replace("ADT^A04^ADT_A01", head))
            with self.assertRaises(H.Hl7Error) as cm:
                H.patient_from_adt(m)
            self.assertEqual(cm.exception.code, "AR")

    def test_names_are_needed(self):
        with self.assertRaises(H.Hl7Error):
            H.patient_from_adt(H.parse(ADT.replace("Mensah^Ama^K", "^Ama")))
        with self.assertRaises(H.Hl7Error):
            H.patient_from_adt(H.parse(ADT.replace("Mensah^Ama^K", "Mensah")))

    def test_no_pid(self):
        with self.assertRaises(H.Hl7Error):
            H.patient_from_adt(H.parse("MSH|^~\\&|A|B|C|D|20261207||ADT^A04|ID1|P|2.5\rEVN|A04"))

    def test_dates(self):
        self.assertEqual(H.to_iso_date("19900304"), "1990-03-04")
        self.assertEqual(H.to_iso_date("19900304120000+0000"), "1990-03-04")
        self.assertIsNone(H.to_iso_date(""))
        for bad in ("1990", "199003", "19900230", "abcdefgh", "1990-03-04"):
            with self.assertRaises(H.Hl7Error, msg=bad):
                H.to_iso_date(bad)

    def test_unknown_sex_is_left_blank(self):
        self.assertEqual(H.patient_from_adt(H.parse(ADT.replace("|F|", "|U|")))["gender"], "")

    def test_the_second_phone_is_used_when_the_first_is_blank(self):
        m = H.parse(ADT.replace("0244123456^PRN^PH~", "~0200000000^PRN^PH~"))
        self.assertEqual(H.patient_from_adt(m)["phone"], "0200000000")


class Outbound(unittest.TestCase):
    def test_patient_message_round_trips(self):
        text = H.adt_a04(patient(), CLINIC, "OUT1", NOW)
        self.assertTrue(text.endswith("\r"))
        p = H.patient_from_adt(H.parse(text))
        self.assertEqual((p["mrn"], p["family"], p["given"], p["dob"], p["gender"]), ("41", "Mensah", "Ama", "1990-03-04", "Female"))
        self.assertEqual((p["phone"], p["email"], p["address"]), ("+233244123456", "ama@example.com", "12 Ring Rd, Accra"))

    def test_a_name_cannot_break_out_of_its_field(self):
        evil = patient(first_name="Ama|X^Y\rDG1|1", last_name="O'Neil & Sons\\", address="a~b\nc")
        m = H.parse(H.adt_a04(evil, CLINIC, "OUT2", NOW))
        self.assertEqual([s.name for s in m.segments], ["MSH", "EVN", "PID", "PV1"])      # no injected DG1 segment
        p = H.patient_from_adt(m)
        self.assertEqual((p["given"], p["family"]), ("Ama|X^Y\nDG1|1", "O'Neil & Sons\\"))
        self.assertEqual(p["address"], "a~b\nc")

    def test_blank_optional_fields(self):
        text = H.adt_a04(patient(dob=None, gender="", phone="", email=None, address=None), CLINIC, "OUT3", NOW)
        p = H.patient_from_adt(H.parse(text))
        self.assertEqual((p["dob"], p["gender"], p["phone"], p["email"], p["address"]), (None, "", "", "", ""))

    def test_appointment_message(self):
        appt = {"id": 905, "start_at": "2026-12-09 14:30", "duration_min": 45, "category": "Root canal", "status": "scheduled"}
        m = H.parse(H.siu_s12(appt, patient(), CLINIC, "Dr Osei Bonsu", "OUT4", NOW))
        self.assertEqual((m.type, m.event), ("SIU", "S12"))
        sch = m.first("SCH")
        self.assertEqual((sch.get(1), sch.get(7), sch.get(9), sch.get(10), sch.get(25)), ("905", "Root canal", "45", "MIN", "Booked"))
        aip = m.first("AIP")
        self.assertEqual((aip.get(6), aip.get(9), aip.get(3, 2)), ("202612091430", "45", "Dr Osei Bonsu"))
        self.assertEqual(m.first("PID").get(5, 1), "Mensah")

    def test_results_message(self):
        obs = [{"code": "718-7", "name": "Haemoglobin", "value": 13.5, "units": "g/dL", "flag": "N", "when": "2026-12-07 08:10"},
               {"code": "COMMENT", "name": "Note", "value": "Slightly lipaemic | repeat?"}]
        m = H.parse(H.oru_r01(patient(), CLINIC, obs, "OUT5", NOW))
        o1, o2 = m.all("OBX")
        self.assertEqual((o1.get(2), o1.get(3, 1), o1.get(3, 2), o1.get(5), o1.get(6), o1.get(8), o1.get(11), o1.get(14)),
                         ("NM", "718-7", "Haemoglobin", "13.5", "g/dL", "N", "F", "20261207081000"))
        self.assertEqual((o2.get(2), o2.get(5)), ("ST", "Slightly lipaemic | repeat?"))
        self.assertEqual([o.get(1) for o in m.all("OBX")], ["1", "2"])

    def test_a_true_value_is_text_not_a_number(self):
        m = H.parse(H.oru_r01(patient(), CLINIC, [{"code": "X", "value": True}], "OUT6", NOW))
        self.assertEqual(m.first("OBX").get(2), "ST")

    def test_every_message_we_build_can_be_read_by_ourselves(self):
        appt = {"id": 1, "start_at": None, "duration_min": 30, "category": None, "status": None}
        for text in (H.adt_a04(patient(), CLINIC, "A", NOW), H.siu_s12(appt, patient(), CLINIC, None, "B", NOW),
                     H.oru_r01(patient(), CLINIC, [], "C", NOW)):
            self.assertEqual(H.parse(text).version, H.OUR_VERSION)


class Door(Base):
    """POST /api/hl7/v2: who may knock, what happens to the record, and that a message never does more than it should."""

    def setUp(self):
        super().setUp()
        self.conn = self.db()
        c1 = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        c2 = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        _, self.key = apikeys.create(self.conn, c1, 1, "City Hospital feed", "write")
        _, self.read = apikeys.create(self.conn, c1, 1, "Reader", "read")
        _, self.fhir = apikeys.create(self.conn, c1, 1, "FHIR", "fhir")
        _, self.other = apikeys.create(self.conn, c2, 5, "Other clinic feed", "write")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def send(self, text, key=None, **kw):
        headers = {"Authorization": f"Bearer {key or self.key}"} if key != "none" else {}
        return self.app.test_client().post("/api/hl7/v2", data=text, content_type="text/plain", headers=headers, **kw)

    def ack(self, resp):
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "application/hl7-v2")
        a = H.parse(resp.get_data(as_text=True))
        self.assertEqual(a.type, "ACK")
        err = a.first("ERR")
        return a.first("MSA").get(1), (err.get(7) if err else a.first("MSA").get(3))

    def patients(self, cid=1):
        return self.conn.execute("SELECT * FROM patients WHERE clinic_id = ? ORDER BY id", (cid,)).fetchall()

    def test_keys(self):
        self.assertEqual(self.send(ADT, "none").status_code, 401)
        self.assertEqual(self.send(ADT, "dos_wrong").status_code, 401)
        self.assertEqual(self.send(ADT, self.read).status_code, 403)
        self.assertEqual(self.send(ADT, self.fhir).status_code, 403)
        self.assertEqual(len(self.patients()), 2)                          # nothing was added by any of them
        self.conn.execute("UPDATE api_keys SET revoked = 1 WHERE name = 'City Hospital feed'")
        self.conn.commit()
        self.assertEqual(self.send(ADT).status_code, 401)

    def test_a_patient_is_added(self):
        self.assertEqual(self.ack(self.send(ADT)), ("AA", "Patient created."))
        p = self.patients()[-1]
        self.assertEqual((p["first_name"], p["last_name"], p["dob"], p["gender"], p["phone"], p["email"], p["address"]),
                         ("Ama", "Mensah", "1990-03-04", "Female", "+233244123456", "ama@example.com", "12 Ring Rd, Accra, GA"))
        self.assertEqual((p["reminders_ok"], p["offers_ok"]), (0, 0))      # a message from another system is not the patient's consent
        link = self.conn.execute("SELECT * FROM migration_links WHERE kind = 'hl7:patient'").fetchone()
        self.assertEqual((link["clinic_id"], link["source_id"], link["new_id"]), (1, "REGSYS|CITYHOSP|GH12345", p["id"]))
        a = self.conn.execute("SELECT * FROM audit_log WHERE action = 'hl7.patient'").fetchone()
        self.assertEqual((a["object_id"], a["detail"]), (p["id"], "City Hospital feed: A04 created"))

    def test_sending_the_same_message_again_does_not_add_a_second_patient(self):
        self.send(ADT)
        self.assertEqual(self.ack(self.send(ADT)), ("AA", "Patient updated."))
        self.assertEqual(len(self.patients()), 3)

    def test_an_update_changes_what_it_carries_and_keeps_the_rest(self):
        self.send(ADT)
        pid = self.patients()[-1]["id"]
        self.conn.execute("UPDATE patients SET reminders_ok = 1, offers_ok = 1, notes = 'Prefers mornings' WHERE id = ?", (pid,))
        self.conn.commit()
        upd = (ADT.replace("A04^ADT_A01", "A08^ADT_A01").replace("MSG0001", "MSG0002").replace("Mensah^Ama^K", "Mensah-Boateng^Ama")
               .replace("0244123456^PRN^PH~^NET^Internet^ama@example.com", ""))
        self.assertEqual(self.ack(self.send(upd)), ("AA", "Patient updated."))
        p = self.conn.execute("SELECT * FROM patients WHERE id = ?", (pid,)).fetchone()
        self.assertEqual((p["last_name"], p["phone"], p["email"]), ("Mensah-Boateng", "+233244123456", "ama@example.com"))
        self.assertEqual((p["reminders_ok"], p["offers_ok"], p["notes"]), (1, 1, "Prefers mornings"))   # consent and notes untouched

    def test_a_possible_duplicate_is_refused_not_merged(self):
        dup = ADT.replace("19900304", "19900501").replace("GH12345", "GH99999")      # same name and birthday as the clinic's patient 1
        status, text = self.ack(self.send(dup))
        self.assertEqual(status, "AE")
        self.assertIn("may already be at the clinic", text)
        self.assertEqual(len(self.patients()), 2)

    def test_a_missing_phone_is_an_error_the_sender_can_read(self):
        status, text = self.ack(self.send(ADT.replace("0244123456^PRN^PH~^NET^Internet^ama@example.com", "")))
        self.assertEqual(status, "AE")
        self.assertIn("phone", text)
        self.assertEqual(len(self.patients()), 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM migration_links").fetchone()[0], 0)

    def test_no_patient_id_is_an_error(self):
        status, text = self.ack(self.send(ADT.replace("GH12345^^^CITYHOSP^MR", "")))
        self.assertEqual(status, "AE")
        self.assertIn("PID-3", text)

    def test_messages_that_are_not_patient_messages_are_rejected(self):
        self.assertEqual(self.ack(self.send(ADT.replace("ADT^A04^ADT_A01", "MDM^T02")))[0], "AR")           # 0.78 takes ORU, ORM and SIU as well
        self.assertEqual(self.ack(self.send(ADT.replace("ADT^A04^ADT_A01", "ADT^A03^ADT_A03")))[0], "AR")
        self.assertEqual(len(self.patients()), 2)

    def test_garbage_gets_an_error_ack_and_nothing_else(self):
        self.assertEqual(self.ack(self.send("this is not hl7"))[0], "AE")
        self.assertEqual(self.ack(self.send(""))[0], "AE")
        self.assertEqual(self.ack(self.send("MSH|^~\\&|A|B|C|D|2026||ADT^A04|ID|P|9.9"))[0], "AR")

    def test_a_hostile_name_is_stored_as_text(self):
        evil = ADT.replace("Mensah^Ama^K", "<script>alert(1)<\\S\\/script>^Ama")
        self.assertEqual(self.ack(self.send(evil))[0], "AA")
        self.assertEqual(self.patients()[-1]["last_name"], "<script>alert(1)<^/script>")      # kept as plain text; pages escape it on display

    def test_one_clinic_never_touches_another(self):
        self.send(ADT)
        self.assertEqual(self.ack(self.send(ADT.replace("0244123456", "2025550199"), self.other)), ("AA", "Patient created."))
        self.assertEqual(len(self.patients(1)), 3)
        mine, theirs = self.patients(1)[-1], self.patients(2)[-1]
        self.assertNotEqual(mine["id"], theirs["id"])
        self.assertEqual(mine["phone"], "+233244123456")
        self.assertEqual(theirs["phone"], "+12025550199")
        links = {r["clinic_id"]: r["new_id"] for r in self.conn.execute("SELECT * FROM migration_links WHERE kind = 'hl7:patient'")}
        self.assertEqual(links, {1: mine["id"], 2: theirs["id"]})

    def test_two_senders_may_use_the_same_patient_number(self):
        self.send(ADT)
        other = (ADT.replace("REGSYS|CITYHOSP", "LABSYS|TEMALAB").replace("Mensah^Ama^K", "Owusu^Kojo").replace("0244123456", "0277000111")
                 .replace("19900304", "19810707").replace("|F|", "|M|").replace("ama@example.com", "kojo@example.com"))
        self.assertEqual(self.ack(self.send(other))[0], "AA")
        self.assertEqual(len(self.patients()), 4)

    def test_the_rate_limit_counts_refused_messages_too(self):
        old = hl7api.RATE_PER_MINUTE
        hl7api.RATE_PER_MINUTE = 3
        try:
            for _ in range(3):
                self.assertEqual(self.send("junk").status_code, 200)
            r = self.send("junk")
            self.assertEqual((r.status_code, r.headers.get("Retry-After")), (429, "60"))
        finally:
            hl7api.RATE_PER_MINUTE = old

    def test_a_huge_body_is_refused(self):
        self.assertEqual(self.send("MSH|" + "x" * (300 * 1024)).status_code, 413)


if __name__ == "__main__":
    unittest.main()
