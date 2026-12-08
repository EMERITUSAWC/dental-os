"""v0.78: HL7 v2 messages coming in about things other than patients: results (ORU), orders (ORM) and appointments (SIU).
The reading is tested on its own (no database); the doors are tested through POST /api/hl7/v2."""
import datetime
import unittest

from tests.test_v04 import Base
from dental_os.services import apikeys, hl7v2 as H
from dental_os.services.timeutil import now_local

NOW = datetime.datetime(2026, 12, 7, 9, 30, 0)


def _monday():
    """A Monday at least two weeks away, so the booking tests never run into 'that time has already passed'."""
    d = datetime.date.today() + datetime.timedelta(days=14)
    return d + datetime.timedelta(days=(7 - d.weekday()) % 7)


MON = _monday()


def hl(day, hhmm):
    return day.strftime("%Y%m%d") + hhmm + "00"


def iso(day, hhmm):
    return day.strftime("%Y-%m-%d") + " " + hhmm[:2] + ":" + hhmm[2:]


def seg(name, fields):
    """A segment from {position: text}, so the tests never miscount pipes."""
    top = max(fields)
    return "|".join([name] + [fields.get(i, "") for i in range(1, top + 1)])


def msg(*segments):
    return "\r".join(segments) + "\r"


def head(app, fac, mtype, cid, ts="20261207100000"):
    return "MSH|^~\\&|%s|%s|DENTALOS|KS|%s||%s|%s|P|2.5.1" % (app, fac, ts, mtype, cid)


PID = seg("PID", {1: "1", 3: "GH12345^^^CITYHOSP^MR", 5: "Mensah^Ama^K", 7: "19900304", 8: "F"})
ADT = msg(head("REGSYS", "CITYHOSP", "ADT^A04^ADT_A01", "ADT1"), "EVN|A04|20261207083000",
          seg("PID", {1: "1", 3: "GH12345^^^CITYHOSP^MR", 5: "Mensah^Ama^K", 7: "19900304", 8: "F", 13: "0244123456^PRN^PH"}), "PV1|1|O")


def oru(cid="ORU1", obx=None, pid=PID, app="LABSYS", fac="CITYLAB"):
    obx = obx or [
        seg("OBX", {1: "1", 2: "NM", 3: "718-7^Haemoglobin^LN", 5: "11.2", 6: "g/dL", 7: "12.0-15.5", 8: "L", 11: "F", 14: "20261207091500"}),
        seg("NTE", {1: "1", 3: "Sample slightly haemolysed"}),
        seg("OBX", {1: "2", 2: "NM", 3: "6690-2^White cell count^LN", 5: "6.1", 6: "10*9/L", 7: "4.0-11.0", 8: "N", 11: "F", 14: "20261207091500"}),
    ]
    return msg(head(app, fac, "ORU^R01^ORU_R01", cid), pid, seg("OBR", {1: "1", 2: "PL555", 3: "FL777", 4: "CBC^Full blood count^L", 7: "20261207080000"}), *obx)


def orm(control="NW", cid="ORM1", placer="PO100", service="PANO^Panoramic X-ray^L", priority="A", pid=PID, reason="Check the wisdom teeth", app="REGSYS", fac="CITYHOSP"):
    return msg(head(app, fac, "ORM^O01^ORM_O01", cid), pid,
               seg("ORC", {1: control, 2: placer, 7: "^^^^^" + priority, 9: "20261207100500", 12: "555^Boateng^Kofi"}),
               seg("OBR", {1: "1", 2: placer, 4: service, 31: reason}),
               seg("NTE", {1: "1", 3: "Patient is nervous"}))


def siu(event="S12", cid="SIU1", appt="APPT-9001", start=None, provider="^Dr 1", chair="Surgery 1", duration="30", reason="Consultation",
        pid=PID, with_chair=True, app="REGSYS", fac="CITYHOSP"):
    start = start if start is not None else hl(MON, "1000")
    parts = [head(app, fac, "SIU^%s^SIU_S12" % event, cid),
             seg("SCH", {1: appt, 7: reason, 9: duration, 10: "MIN", 11: "^^^" + start}), pid,
             seg("AIP", {1: "1", 2: "A", 3: provider, 6: start, 9: duration, 10: "MIN"})]
    if with_chair:
        parts.insert(3, seg("AIL", {1: "1", 2: "A", 3: chair, 6: start}))
    return msg(*parts)


# ------------------------------------------------------------------------------------------------------------- reading
class ReadingResults(unittest.TestCase):
    def test_a_lab_report(self):
        r = H.result_from_oru(H.parse(oru()))
        self.assertEqual((r["patient"]["mrn"], r["patient"]["family"], r["patient"]["given"], r["patient"]["dob"]),
                         ("GH12345", "Mensah", "Ama", "1990-03-04"))
        self.assertEqual(len(r["results"]), 2)
        a, b = r["results"]
        self.assertEqual((a["code"], a["name"], a["value"], a["units"], a["range"], a["flag"], a["status"]),
                         ("718-7", "Haemoglobin", "11.2", "g/dL", "12.0-15.5", "L", "F"))
        self.assertEqual((a["placer"], a["filler"], a["panel_code"], a["panel_name"]), ("PL555", "FL777", "CBC", "Full blood count"))
        self.assertEqual(a["observed_at"], "2026-12-07 09:15")
        self.assertEqual(a["note"], "Sample slightly haemolysed")        # a comment belongs to the result above it
        self.assertEqual(b["note"], "")

    def test_only_oru_r01_is_taken(self):
        for head_ in ("ORM^O01", "ORU^R30", "ADT^A04"):
            with self.assertRaises(H.Hl7Error) as cm:
                H.result_from_oru(H.parse(oru().replace("ORU^R01^ORU_R01", head_)))
            self.assertEqual(cm.exception.code, "AR")

    def test_a_report_with_nothing_in_it_is_an_error(self):
        with self.assertRaises(H.Hl7Error) as cm:
            H.result_from_oru(H.parse(msg(head("L", "C", "ORU^R01", "X1"), PID, seg("OBR", {1: "1", 3: "F1", 4: "CBC"}))))
        self.assertIn("OBX", cm.exception.text)

    def test_each_result_needs_a_code_a_status_and_a_known_status(self):
        for bad in (seg("OBX", {1: "1", 2: "NM", 5: "1", 11: "F"}),                     # no code
                    seg("OBX", {1: "1", 2: "NM", 3: "X^Y", 5: "1"}),                      # no status
                    seg("OBX", {1: "1", 2: "NM", 3: "X^Y", 5: "1", 11: "Q"})):            # not a status
            with self.assertRaises(H.Hl7Error, msg=bad):
                H.result_from_oru(H.parse(oru(obx=[bad])))

    def test_the_status_words(self):
        for code, word in (("F", "final"), ("C", "corrected"), ("P", "preliminary"), ("X", "cancelled"), ("R", "preliminary")):
            r = H.result_from_oru(H.parse(oru(obx=[seg("OBX", {1: "1", 2: "ST", 3: "A^B", 5: "ok", 11: code})])))
            self.assertEqual(r["results"][0]["status_word"], word, code)

    def test_a_coded_value_uses_its_text_and_a_file_is_not_taken(self):
        r = H.result_from_oru(H.parse(oru(obx=[seg("OBX", {1: "1", 2: "CWE", 3: "A^B", 5: "POS^Positive^L", 11: "F"}),
                                              seg("OBX", {1: "2", 2: "ED", 3: "IMG^Scan", 5: "AAAA^BBBB", 11: "F"})])))
        self.assertEqual(r["results"][0]["value"], "Positive")
        self.assertIn("not stored", r["results"][1]["value"])

    def test_two_reports_in_one_message_keep_their_own_numbers(self):
        two = msg(head("L", "C", "ORU^R01", "X2"), PID,
                  seg("OBR", {1: "1", 3: "F1", 4: "CBC^Blood"}), seg("OBX", {1: "1", 2: "NM", 3: "A^Alpha", 5: "1", 11: "F"}),
                  seg("OBR", {1: "2", 3: "F2", 4: "HBA^Sugar"}), seg("OBX", {1: "1", 2: "NM", 3: "A^Alpha", 5: "2", 11: "F"}))
        r = H.result_from_oru(H.parse(two))["results"]
        self.assertEqual([(x["filler"], x["panel_code"], x["value"]) for x in r], [("F1", "CBC", "1"), ("F2", "HBA", "2")])

    def test_long_text_is_cut_and_escapes_undone(self):
        r = H.result_from_oru(H.parse(oru(obx=[seg("OBX", {1: "1", 2: "TX", 3: "A^B", 5: "x" * 5000 + "\\T\\", 11: "F"})])))
        self.assertLessEqual(len(r["results"][0]["value"]), 2000)

    def test_the_patient_needs_a_family_name_to_be_matched(self):
        with self.assertRaises(H.Hl7Error):
            H.result_from_oru(H.parse(oru(pid=seg("PID", {1: "1", 3: "GH12345"}))))
        with self.assertRaises(H.Hl7Error) as cm:
            H.result_from_oru(H.parse(oru(pid=seg("PID", {1: "1", 5: "Mensah^Ama"}))))
        self.assertIn("PID-3", cm.exception.text)


class ReadingOrders(unittest.TestCase):
    def test_a_new_order(self):
        o = H.order_from_orm(H.parse(orm()))
        self.assertEqual((o["control"], o["placer"], o["service_code"], o["service_name"], o["priority"]),
                         ("NW", "PO100", "PANO", "Panoramic X-ray", "high"))
        self.assertEqual((o["ordered_by"], o["reason"], o["note"]), ("Boateng Kofi", "Check the wisdom teeth", "Patient is nervous"))
        self.assertEqual(o["ordered_at"], "2026-12-07 10:05")

    def test_priorities(self):
        for letter, want in (("S", "urgent"), ("A", "high"), ("T", "high"), ("R", "normal"), ("", "normal"), ("P", "normal")):
            self.assertEqual(H.order_from_orm(H.parse(orm(priority=letter)))["priority"], want, letter)

    def test_only_the_controls_we_know(self):
        for ok in ("NW", "CA", "XO", "DC"):
            self.assertEqual(H.order_from_orm(H.parse(orm(control=ok)))["control"], ok)
        with self.assertRaises(H.Hl7Error):
            H.order_from_orm(H.parse(orm(control="ZZ")))

    def test_an_order_needs_a_placer_number_and_a_service(self):
        with self.assertRaises(H.Hl7Error) as cm:
            H.order_from_orm(H.parse(orm(placer="")))
        self.assertIn("ORC-2", cm.exception.text)
        with self.assertRaises(H.Hl7Error):
            H.order_from_orm(H.parse(orm(service="")))
        H.order_from_orm(H.parse(orm(control="CA", service="")))            # a cancellation does not need to say what it was

    def test_only_orm_o01(self):
        with self.assertRaises(H.Hl7Error) as cm:
            H.order_from_orm(H.parse(orm().replace("ORM^O01^ORM_O01", "ORU^R01")))
        self.assertEqual(cm.exception.code, "AR")


class ReadingAppointments(unittest.TestCase):
    def test_a_booking(self):
        a = H.appointment_from_siu(H.parse(siu()))
        self.assertEqual((a["event"], a["appt_id"], a["start"], a["duration"], a["provider"], a["chair"], a["category"]),
                         ("S12", "APPT-9001", iso(MON, "1000"), 30, "Dr 1", "Surgery 1", "Consultation"))
        self.assertIsNone(a["utc_offset"])

    def test_all_four_events_and_no_others(self):
        for ev in ("S12", "S14", "S15", "S26"):
            self.assertEqual(H.appointment_from_siu(H.parse(siu(event=ev)))["event"], ev)
        with self.assertRaises(H.Hl7Error) as cm:
            H.appointment_from_siu(H.parse(siu(event="S13")))
        self.assertEqual(cm.exception.code, "AR")

    def test_the_start_can_carry_a_time_zone(self):
        a = H.appointment_from_siu(H.parse(siu(start="20261221100000+0100")))
        self.assertEqual((a["start"], a["utc_offset"]), ("2026-12-21 10:00", 60))

    def test_the_start_can_come_from_the_resource_segment_alone(self):
        text = siu(start="20261221100000").replace(seg("SCH", {1: "APPT-9001", 7: "Consultation", 9: "30", 10: "MIN", 11: "^^^20261221100000"}),
                             seg("SCH", {1: "APPT-9001", 7: "Consultation", 9: "30", 10: "MIN"}))
        self.assertEqual(H.appointment_from_siu(H.parse(text))["start"], "2026-12-21 10:00")

    def test_a_booking_needs_an_id_a_start_a_length_and_a_dentist(self):
        for bad in (siu(appt=""), siu(start=""), siu(duration=""), siu(provider="")):
            with self.assertRaises(H.Hl7Error):
                H.appointment_from_siu(H.parse(bad))

    def test_a_cancellation_needs_only_the_id(self):
        bare = msg(head("R", "F", "SIU^S15", "C1"), seg("SCH", {1: "APPT-9001"}), PID)
        a = H.appointment_from_siu(H.parse(bare))
        self.assertEqual((a["event"], a["appt_id"], a["start"]), ("S15", "APPT-9001", None))

    def test_a_length_that_is_not_in_minutes_is_an_error(self):
        with self.assertRaises(H.Hl7Error):
            H.appointment_from_siu(H.parse(siu(duration="abc")))
        text = siu().replace("30|MIN", "1|HR")
        self.assertEqual(H.appointment_from_siu(H.parse(text))["duration"], 60)       # hours are turned into minutes


# ------------------------------------------------------------------------------------------------------------- the door
class Door(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        c1 = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        _, self.key = apikeys.create(self.conn, c1, 1, "City Hospital feed", "write")
        _, self.read = apikeys.create(self.conn, c1, 1, "Reader", "read")
        self.conn.execute("INSERT INTO chairs(clinic_id, name) VALUES (1, 'Surgery 1')")
        self.conn.execute("INSERT INTO chairs(clinic_id, name) VALUES (1, 'Surgery 2')")
        self.conn.commit()
        self.clinic = c1
        self.assertEqual(self.ack(self.send(ADT))[0], "AA")           # the patient is registered first, as in real life
        self.pid = self.conn.execute("SELECT id FROM patients WHERE first_name = 'Ama' AND last_name = 'Mensah' AND id > 3").fetchone()["id"]

    def tearDown(self):
        self.conn.close()

    def send(self, text, key=None, **kw):
        headers = {"Authorization": f"Bearer {key or self.key}"}
        return self.app.test_client().post("/api/hl7/v2", data=text, content_type="text/plain", headers=headers, **kw)

    def ack(self, resp):
        self.assertEqual(resp.status_code, 200)
        a = H.parse(resp.get_data(as_text=True))
        self.assertEqual(a.type, "ACK")
        err = a.first("ERR")
        return a.first("MSA").get(1), (err.get(7) if err else a.first("MSA").get(3))

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def results(self):
        return self.conn.execute("SELECT * FROM external_results ORDER BY id").fetchall()

    def orders(self):
        return self.conn.execute("SELECT * FROM external_orders ORDER BY id").fetchall()

    def tasks(self):
        return self.conn.execute("SELECT * FROM tasks ORDER BY id").fetchall()

    def appts(self):
        return self.conn.execute("SELECT * FROM appointments WHERE patient_id = ? ORDER BY id", (self.pid,)).fetchall()

    def link(self):
        return self.conn.execute("SELECT * FROM migration_links WHERE kind = 'hl7:appointment'").fetchall()

    # ------------------------------------------------------------------------------------------------ results
    def test_results_are_stored_against_the_patient(self):
        status, text = self.ack(self.send(oru()))
        self.assertEqual((status, text), ("AA", "Results: 2 new."))
        rows = self.results()
        self.assertEqual(len(rows), 2)
        r = rows[0]
        self.assertEqual((r["clinic_id"], r["patient_id"], r["code"], r["name"], r["value"], r["units"], r["ref_range"], r["flag"], r["status"]),
                         (1, self.pid, "718-7", "Haemoglobin", "11.2", "g/dL", "12.0-15.5", "L", "final"))
        self.assertEqual((r["source"], r["filler_number"], r["panel_name"], r["observed_at"], r["note"]),
                         ("LABSYS|CITYLAB", "FL777", "Full blood count", "2026-12-07 09:15", "Sample slightly haemolysed"))
        a = self.conn.execute("SELECT * FROM audit_log WHERE action = 'hl7.result'").fetchall()
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]["object_id"], a[0]["detail"]), (self.pid, "City Hospital feed: 2 new"))

    def test_the_same_report_sent_again_changes_nothing(self):
        self.send(oru())
        self.assertEqual(self.ack(self.send(oru("ORU2"))), ("AA", "Results: 2 unchanged."))
        self.assertEqual(self.count("external_results"), 2)

    def test_a_corrected_result_replaces_the_final_one_and_keeps_the_old_value(self):
        self.send(oru())
        fixed = oru("ORU3", obx=[seg("OBX", {1: "1", 2: "NM", 3: "718-7^Haemoglobin^LN", 5: "13.0", 6: "g/dL", 7: "12.0-15.5", 8: "N", 11: "C"})])
        self.assertEqual(self.ack(self.send(fixed)), ("AA", "Results: 1 corrected."))
        r = self.conn.execute("SELECT * FROM external_results WHERE code = '718-7'").fetchall()
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["value"], r[0]["status"], r[0]["flag"], r[0]["previous_value"]), ("13.0", "corrected", "N", "11.2"))

    def test_a_preliminary_result_never_overwrites_a_final_one(self):
        self.send(oru())
        late = oru("ORU4", obx=[seg("OBX", {1: "1", 2: "NM", 3: "718-7^Haemoglobin^LN", 5: "9.9", 11: "P"})])
        self.assertEqual(self.ack(self.send(late)), ("AA", "Results: 1 unchanged."))
        self.assertEqual(self.conn.execute("SELECT value, status FROM external_results WHERE code = '718-7'").fetchone()[:], ("11.2", "final"))

    def test_a_preliminary_result_is_finished_by_the_final_one(self):
        self.send(oru(obx=[seg("OBX", {1: "1", 2: "NM", 3: "718-7^Haemoglobin^LN", 5: "11.0", 11: "P"})]))
        self.assertEqual(self.ack(self.send(oru("ORU5")))[0], "AA")
        self.assertEqual(self.conn.execute("SELECT value, status FROM external_results WHERE code = '718-7'").fetchone()[:], ("11.2", "final"))

    def test_a_result_the_lab_withdraws_stays_on_record_as_cancelled(self):
        self.send(oru())
        gone = oru("ORU6", obx=[seg("OBX", {1: "1", 2: "NM", 3: "718-7^Haemoglobin^LN", 5: "", 11: "X"})])
        self.assertEqual(self.ack(self.send(gone)), ("AA", "Results: 1 cancelled."))
        row = self.conn.execute("SELECT value, status, previous_value FROM external_results WHERE code = '718-7'").fetchone()
        self.assertEqual((row[0], row[1], row[2]), ("11.2", "cancelled", "11.2"))      # the value the lab withdrew is not thrown away

    def test_the_same_test_on_another_lab_order_is_a_separate_result(self):
        self.send(oru())
        other = oru("ORU7").replace("FL777", "FL888")
        self.assertEqual(self.ack(self.send(other)), ("AA", "Results: 2 new."))
        self.assertEqual(self.count("external_results"), 4)

    def test_a_patient_nobody_knows_is_an_error_and_nothing_is_stored(self):
        stranger = oru(pid=seg("PID", {1: "1", 3: "NOPE1^^^CITYHOSP", 5: "Mensah^Ama", 7: "19900304"}))
        status, text = self.ack(self.send(stranger))
        self.assertEqual(status, "AE")
        self.assertIn("NOPE1", text)
        self.assertIn("ADT", text)                                # the sender is told what to do
        self.assertEqual(self.count("external_results"), 0)

    def test_the_wrong_name_or_birthday_for_that_id_is_an_error(self):
        for pid in (seg("PID", {1: "1", 3: "GH12345^^^CITYHOSP", 5: "Boateng^Ama", 7: "19900304"}),
                    seg("PID", {1: "1", 3: "GH12345^^^CITYHOSP", 5: "Mensah^Ama", 7: "19900305"})):
            status, text = self.ack(self.send(oru(pid=pid)))
            self.assertEqual(status, "AE")
            self.assertIn("does not match", text)
        self.assertEqual(self.count("external_results"), 0)

    def test_the_name_check_ignores_case_and_a_missing_birthday(self):
        self.assertEqual(self.ack(self.send(oru(pid=seg("PID", {1: "1", 3: "GH12345", 5: "MENSAH^ama"}))))[0], "AA")

    def test_an_id_two_patients_share_is_not_guessed(self):
        self.conn.execute("INSERT INTO migration_links(clinic_id, kind, source_id, new_id) VALUES (1, 'hl7:patient', 'OTHERSYS|X|GH12345', 1)")
        self.conn.commit()
        status, text = self.ack(self.send(oru()))
        self.assertEqual(status, "AE")
        self.assertIn("more than one", text)

    def test_the_sender_that_registered_the_patient_is_trusted_first(self):
        self.conn.execute("INSERT INTO migration_links(clinic_id, kind, source_id, new_id) VALUES (1, 'hl7:patient', 'OTHERSYS|X|GH12345', 1)")
        self.conn.commit()
        self.assertEqual(self.ack(self.send(oru(app="REGSYS", fac="CITYHOSP")))[0], "AA")      # REGSYS|CITYHOSP made this patient

    def test_our_own_number_works_when_a_system_echoes_it_back(self):
        pid = seg("PID", {1: "1", 3: f"{self.pid}^^^CLINIC1", 5: "Mensah^Ama", 7: "19900304"})
        self.assertEqual(self.ack(self.send(oru(pid=pid)))[0], "AA")
        self.assertEqual(self.results()[0]["patient_id"], self.pid)
        wrong = seg("PID", {1: "1", 3: "1^^^CLINIC1", 5: "Mensah^Ama", 7: "19900304"})        # patient 1 is Ama Mensah, born 1990-05-01
        self.assertEqual(self.ack(self.send(oru("ORU9", pid=wrong)))[0], "AE")

    def test_another_clinics_patient_is_never_reached(self):
        other = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (2, 'Ama', 'Mensah', '+12025550148', '1990-03-04')").lastrowid
        self.conn.commit()
        pid = seg("PID", {1: "1", 3: f"{other}^^^CLINIC1", 5: "Mensah^Ama", 7: "19900304"})
        self.assertEqual(self.ack(self.send(oru(pid=pid)))[0], "AE")
        self.assertEqual(self.count("external_results"), 0)

    def test_one_bad_result_stores_none_of_the_message(self):
        bad = oru(obx=[seg("OBX", {1: "1", 2: "NM", 3: "A^B", 5: "1", 11: "F"}), seg("OBX", {1: "2", 2: "NM", 3: "C^D", 5: "2", 11: "Q"})])
        self.assertEqual(self.ack(self.send(bad))[0], "AE")
        self.assertEqual(self.count("external_results"), 0)

    def test_a_critical_result_makes_one_urgent_task_and_only_one(self):
        crit = oru("ORU10", obx=[seg("OBX", {1: "1", 2: "NM", 3: "2823-3^Potassium^LN", 5: "7.1", 6: "mmol/L", 7: "3.5-5.1", 8: "HH", 11: "F"})])
        self.send(crit)
        t = self.tasks()
        self.assertEqual(len(t), 1)
        self.assertEqual((t[0]["priority"], t[0]["patient_id"], t[0]["status"]), ("urgent", self.pid, "open"))
        self.assertIn("Potassium", t[0]["title"])
        self.assertIn("7.1", t[0]["detail"])
        self.send(crit.replace("ORU10", "ORU11"))
        self.assertEqual(len(self.tasks()), 1)                    # sending it again does not shout again

    def test_a_critical_result_finished_after_a_preliminary_one_does_not_shout_twice(self):
        crit = seg("OBX", {1: "1", 2: "NM", 3: "K^Potassium", 5: "7.1", 8: "HH", 11: "P"})
        self.send(oru(obx=[crit]))
        self.send(oru("ORU13", obx=[crit.replace("|P", "|F")]))
        self.assertEqual(self.conn.execute("SELECT status FROM external_results WHERE code = 'K'").fetchone()[0], "final")
        self.assertEqual(len(self.tasks()), 1)                    # the value did not change, so nobody needs telling again

    def test_an_ordinary_abnormal_result_makes_no_task(self):
        self.send(oru())                                          # haemoglobin is flagged L, which is not critical
        self.assertEqual(len(self.tasks()), 0)

    def test_a_correction_to_a_critical_value_asks_again(self):
        self.send(oru(obx=[seg("OBX", {1: "1", 2: "NM", 3: "K^Potassium", 5: "7.1", 8: "HH", 11: "F"})]))
        self.send(oru("ORU12", obx=[seg("OBX", {1: "1", 2: "NM", 3: "K^Potassium", 5: "7.3", 8: "HH", 11: "C"})]))
        self.assertEqual(len(self.tasks()), 2)

    def test_a_hostile_result_is_stored_as_text_and_shown_escaped(self):
        evil = oru(obx=[seg("OBX", {1: "1", 2: "ST", 3: "A^<b>Name</b>", 5: "<script>alert(1)<\\S\\/script>", 11: "F"})])
        self.assertEqual(self.ack(self.send(evil))[0], "AA")
        page = self.login("dent").get(f"/patients/{self.pid}/results").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;alert(1)", page)

    def test_the_results_page(self):
        self.send(oru())
        page = self.page(self.login("dent"), f"/patients/{self.pid}/results")
        for want in ("Haemoglobin", "11.2", "g/dL", "12.0-15.5", "Full blood count", "CITYLAB", "Sample slightly haemolysed"):
            self.assertIn(want, page)
        self.assertIn(f"/patients/{self.pid}/results", self.page(self.login("dent"), f"/patients/{self.pid}"))      # the tab is there

    def test_who_may_see_results(self):
        self.send(oru())
        self.assertEqual(self.login("desk").get(f"/patients/{self.pid}/results").status_code, 403)
        self.assertEqual(self.login("mgr2").get(f"/patients/{self.pid}/results").status_code, 404)
        self.assertEqual(self.app.test_client().get(f"/patients/{self.pid}/results").status_code, 302)

    def test_a_read_only_key_cannot_send_results(self):
        self.assertEqual(self.send(oru(), self.read).status_code, 403)
        self.assertEqual(self.count("external_results"), 0)

    # ------------------------------------------------------------------------------------------------ orders
    def test_a_new_order_is_kept_and_the_front_desk_is_asked_to_act(self):
        self.assertEqual(self.ack(self.send(orm())), ("AA", "Order received."))
        o = self.orders()
        self.assertEqual(len(o), 1)
        self.assertEqual((o[0]["patient_id"], o[0]["placer_number"], o[0]["service_code"], o[0]["service_name"], o[0]["priority"], o[0]["status"]),
                         (self.pid, "PO100", "PANO", "Panoramic X-ray", "high", "open"))
        self.assertEqual((o[0]["source"], o[0]["ordered_by"], o[0]["reason"]), ("REGSYS|CITYHOSP", "Boateng Kofi", "Check the wisdom teeth"))
        t = self.tasks()
        self.assertEqual(len(t), 1)
        self.assertEqual((t[0]["patient_id"], t[0]["priority"], t[0]["status"]), (self.pid, "high", "open"))
        self.assertIn("Panoramic X-ray", t[0]["title"])
        self.assertIn("Check the wisdom teeth", t[0]["detail"])
        self.assertEqual(o[0]["task_id"], t[0]["id"])

    def test_the_same_order_twice_is_one_order_and_one_task(self):
        self.send(orm())
        self.assertEqual(self.ack(self.send(orm(cid="ORM2"))), ("AA", "Order already received."))
        self.assertEqual((len(self.orders()), len(self.tasks())), (1, 1))

    def test_an_urgent_order_makes_an_urgent_task(self):
        self.send(orm(priority="S"))
        self.assertEqual(self.tasks()[0]["priority"], "urgent")

    def test_cancelling_an_order_closes_its_task(self):
        self.send(orm())
        self.assertEqual(self.ack(self.send(orm(control="CA", cid="ORM3"))), ("AA", "Order cancelled."))
        self.assertEqual(self.orders()[0]["status"], "cancelled")
        self.assertEqual(self.tasks()[0]["status"], "cancelled")
        self.assertEqual(self.ack(self.send(orm(control="CA", cid="ORM4"))), ("AA", "Order already cancelled."))

    def test_cancelling_an_order_nobody_sent_is_an_error(self):
        status, text = self.ack(self.send(orm(control="CA", placer="NOSUCH")))
        self.assertEqual(status, "AE")
        self.assertIn("NOSUCH", text)

    def test_a_task_someone_already_finished_is_left_alone_when_the_order_is_cancelled(self):
        self.send(orm())
        self.conn.execute("UPDATE tasks SET status = 'done' WHERE id = ?", (self.tasks()[0]["id"],))
        self.conn.commit()
        self.send(orm(control="CA", cid="ORM5"))
        self.assertEqual((self.orders()[0]["status"], self.tasks()[0]["status"]), ("cancelled", "done"))

    def test_changing_an_order_updates_it(self):
        self.send(orm())
        self.assertEqual(self.ack(self.send(orm(control="XO", cid="ORM6", service="CBCT^Cone beam scan^L", priority="S", reason="Implant planning"))),
                         ("AA", "Order changed."))
        o = self.orders()[0]
        self.assertEqual((o["service_name"], o["priority"], o["reason"]), ("Cone beam scan", "urgent", "Implant planning"))
        t = self.tasks()
        self.assertEqual((len(t), t[0]["priority"]), (1, "urgent"))
        self.assertIn("Cone beam scan", t[0]["title"])

    def test_a_change_to_an_order_nobody_sent_makes_it(self):
        self.assertEqual(self.ack(self.send(orm(control="XO", placer="PO200")))[0], "AA")
        self.assertEqual(len(self.orders()), 1)

    def test_an_order_for_an_unknown_patient_is_an_error(self):
        pid = seg("PID", {1: "1", 3: "NOPE1", 5: "Mensah^Ama"})
        self.assertEqual(self.ack(self.send(orm(pid=pid)))[0], "AE")
        self.assertEqual((len(self.orders()), len(self.tasks())), (0, 0))

    def test_two_senders_may_use_the_same_order_number(self):
        self.send(orm())
        self.assertEqual(self.ack(self.send(orm(app="OTHER", fac="CLINICX", cid="ORM7")))[0], "AA")
        self.assertEqual(len(self.orders()), 2)

    def test_an_order_is_written_to_the_audit_trail(self):
        self.send(orm())
        a = self.conn.execute("SELECT * FROM audit_log WHERE action = 'hl7.order'").fetchone()
        self.assertEqual((a["object_id"], a["detail"]), (self.pid, "City Hospital feed: NW PO100"))

    def test_orders_show_on_the_results_page(self):
        self.send(orm())
        page = self.page(self.login("dent"), f"/patients/{self.pid}/results")
        self.assertIn("Panoramic X-ray", page)
        self.assertIn("REGSYS", page)

    # ------------------------------------------------------------------------------------------------ appointments
    def test_a_booking_lands_in_the_diary(self):
        self.assertEqual(self.ack(self.send(siu())), ("AA", "Appointment booked."))
        a = self.appts()
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]["start_at"], a[0]["duration_min"], a[0]["status"], a[0]["category"]), (iso(MON, "1000"), 30, "scheduled", "Consultation"))
        prov = self.conn.execute("SELECT name FROM providers WHERE id = ?", (a[0]["provider_id"],)).fetchone()[0]
        chair = self.conn.execute("SELECT name FROM chairs WHERE id = ?", (a[0]["chair_id"],)).fetchone()[0]
        self.assertEqual((prov, chair), ("Dr 1", "Surgery 1"))
        l = self.link()
        self.assertEqual((l[0]["source_id"], l[0]["new_id"]), ("REGSYS|CITYHOSP|APPT-9001", a[0]["id"]))
        au = self.conn.execute("SELECT * FROM audit_log WHERE action = 'hl7.appointment'").fetchone()
        self.assertEqual((au["object_id"], au["detail"]), (a[0]["id"], "City Hospital feed: S12 booked"))

    def test_the_same_booking_twice_is_one_appointment(self):
        self.send(siu())
        self.assertEqual(self.ack(self.send(siu(cid="SIU2"))), ("AA", "Appointment unchanged."))
        self.assertEqual(len(self.appts()), 1)

    def test_a_move(self):
        self.send(siu())
        self.assertEqual(self.ack(self.send(siu("S14", cid="SIU3", start=hl(MON + datetime.timedelta(days=1), "1430"), chair="Surgery 2", duration="45"))), ("AA", "Appointment moved."))
        a = self.appts()
        self.assertEqual((len(a), a[0]["start_at"], a[0]["duration_min"]), (1, iso(MON + datetime.timedelta(days=1), "1430"), 45))
        self.assertEqual(self.conn.execute("SELECT name FROM chairs WHERE id = ?", (a[0]["chair_id"],)).fetchone()[0], "Surgery 2")

    def test_a_move_of_an_appointment_we_never_had_books_it(self):
        self.assertEqual(self.ack(self.send(siu("S14", appt="NEW-1")))[0], "AA")
        self.assertEqual(len(self.appts()), 1)

    def test_a_cancellation(self):
        self.send(siu())
        self.assertEqual(self.ack(self.send(siu("S15", cid="SIU4"))), ("AA", "Appointment cancelled."))
        a = self.appts()[0]
        self.assertEqual((a["status"], a["break_reason"]), ("broken", "cancelled"))
        self.assertEqual(self.ack(self.send(siu("S15", cid="SIU5"))), ("AA", "Appointment already closed."))

    def test_a_no_show(self):
        self.send(siu())
        self.assertEqual(self.ack(self.send(siu("S26", cid="SIU6"))), ("AA", "Appointment marked as missed."))
        a = self.appts()[0]
        self.assertEqual((a["status"], a["break_reason"]), ("broken", "missed"))

    def test_cancelling_or_missing_an_appointment_nobody_sent_is_an_error(self):
        for ev in ("S15", "S26"):
            status, text = self.ack(self.send(siu(ev, appt="GHOST")))
            self.assertEqual(status, "AE")
            self.assertIn("GHOST", text)

    def test_a_finished_appointment_is_not_reopened_by_a_move(self):
        self.send(siu())
        self.conn.execute("UPDATE appointments SET status = 'complete' WHERE id = ?", (self.appts()[0]["id"],))
        self.conn.commit()
        status, text = self.ack(self.send(siu("S14", cid="SIU7", start=hl(MON + datetime.timedelta(days=1), "1000"))))
        self.assertEqual(status, "AE")
        self.assertEqual(self.appts()[0]["start_at"], iso(MON, "1000"))

    def test_a_clash_is_refused_with_the_reason(self):
        self.send(siu())
        status, text = self.ack(self.send(siu(appt="APPT-9002", cid="SIU8", pid=seg("PID", {1: "1", 3: "GH12345", 5: "Mensah^Ama"}))))
        self.assertEqual(status, "AE")
        self.assertEqual(len(self.appts()), 1)
        self.assertTrue(text)

    def test_unknown_dentists_and_chairs_are_named_in_the_error(self):
        status, text = self.ack(self.send(siu(provider="^Dr Nobody")))
        self.assertEqual(status, "AE")
        self.assertIn("Dr Nobody", text)
        status, text = self.ack(self.send(siu(chair="Surgery 9")))
        self.assertEqual(status, "AE")
        self.assertIn("Surgery 9", text)
        self.assertEqual(len(self.appts()), 0)

    def test_no_chair_named_uses_the_first_free_one(self):
        self.assertEqual(self.ack(self.send(siu(with_chair=False)))[0], "AA")
        first = self.conn.execute("SELECT MIN(id) FROM chairs WHERE clinic_id = 1 AND active = 1").fetchone()[0]
        self.assertEqual(self.appts()[0]["chair_id"], first)

    def test_a_time_that_has_passed_is_refused(self):
        status, text = self.ack(self.send(siu(start="20200106100000")))
        self.assertEqual(status, "AE")
        self.assertIn("passed", text)

    def test_outside_opening_hours_is_refused(self):
        self.assertEqual(self.ack(self.send(siu(start=hl(MON, "2300"))))[0], "AE")
        self.assertEqual(self.ack(self.send(siu(appt="APPT-9003", start=hl(MON + datetime.timedelta(days=6), "1000"))))[0], "AE")        # a Sunday

    def test_a_length_that_is_not_offered_is_refused(self):
        status, text = self.ack(self.send(siu(duration="33")))
        self.assertEqual(status, "AE")
        self.assertIn("30", text)

    def test_an_unknown_patient_is_refused(self):
        self.assertEqual(self.ack(self.send(siu(pid=seg("PID", {1: "1", 3: "NOPE", 5: "Mensah^Ama"}))))[0], "AE")
        self.assertEqual(len(self.appts()), 0)

    def test_a_time_zone_is_turned_into_the_clinics_own_time(self):
        tz = self.clinic["timezone"]
        self.assertTrue(tz)
        off = datetime.datetime(MON.year, MON.month, MON.day, 10, 0, tzinfo=datetime.timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo(tz)).utcoffset()
        wall = (datetime.datetime(MON.year, MON.month, MON.day, 10, 0) - off).strftime("%Y%m%d%H%M%S")         # the same moment, written in UTC
        self.assertEqual(self.ack(self.send(siu(start=wall + "+0000")))[0], "AA")
        self.assertEqual(self.appts()[0]["start_at"], iso(MON, "1000"))

    def test_a_time_in_another_zone_lands_at_the_clinics_own_hour(self):
        from zoneinfo import ZoneInfo
        want = datetime.datetime(MON.year, MON.month, MON.day, 10, 0, tzinfo=datetime.timezone.utc).astimezone(ZoneInfo(self.clinic["timezone"]))
        self.assertEqual(self.ack(self.send(siu(start=hl(MON, "1100") + "+0100")))[0], "AA")      # 11:00 at UTC+1 is 10:00 UTC
        self.assertEqual(self.appts()[0]["start_at"], want.strftime("%Y-%m-%d %H:%M"))

    def test_a_cancelled_appointment_can_be_booked_again_with_a_new_id(self):
        self.send(siu())
        self.send(siu("S15", cid="SIU9"))
        self.assertEqual(self.ack(self.send(siu(appt="APPT-9100", cid="SIU10")))[0], "AA")
        self.assertEqual(len(self.appts()), 2)

    def test_two_senders_may_use_the_same_appointment_id(self):
        self.send(siu())
        self.assertEqual(self.ack(self.send(siu(app="OTHER", fac="X", start=hl(MON + datetime.timedelta(days=1), "1000"), cid="SIU11")))[0], "AA")
        self.assertEqual(len(self.appts()), 2)

    # ------------------------------------------------------------------------------------------------ the door itself
    def test_other_message_types_are_still_refused(self):
        self.assertEqual(self.ack(self.send(oru().replace("ORU^R01^ORU_R01", "MDM^T02")))[0], "AR")
        self.assertEqual(self.ack(self.send(oru().replace("ORU^R01^ORU_R01", "ADT^A03")))[0], "AR")

    def test_patients_still_work(self):
        self.assertEqual(self.ack(self.send(ADT.replace("ADT1", "ADT2")))[0], "AA")

    def test_a_number_already_used_for_one_patient_is_never_moved_to_another(self):
        second = seg("PID", {1: "1", 3: "GH77777^^^CITYHOSP^MR", 5: "Asare^Kofi", 7: "19850101"})
        reg = msg(head("REGSYS", "CITYHOSP", "ADT^A04^ADT_A01", "ADT9"), "EVN|A04|20261207083000",
                  seg("PID", {1: "1", 3: "GH77777^^^CITYHOSP^MR", 5: "Asare^Kofi", 7: "19850101", 8: "M", 13: "0244999888"}), "PV1|1|O")
        self.assertEqual(self.ack(self.send(reg))[0], "AA")
        self.send(oru())
        self.send(orm())
        self.send(siu())
        for text in (oru("ORU14", pid=second), orm(cid="ORM8", pid=second), siu("S14", cid="SIU12", pid=second, start=hl(MON + datetime.timedelta(days=1), "1000"))):
            status, why = self.ack(self.send(text))
            self.assertEqual(status, "AE")
            self.assertIn("different patient", why)
        self.assertEqual({r["patient_id"] for r in self.results()}, {self.pid})
        self.assertEqual({o["patient_id"] for o in self.orders()}, {self.pid})
        self.assertEqual([a["start_at"] for a in self.appts()], [iso(MON, "1000")])

    def test_an_archived_patient_takes_nothing(self):
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = ?", (self.pid,))
        self.conn.commit()
        for text in (oru(), orm(), siu()):
            status, why = self.ack(self.send(text))
            self.assertEqual(status, "AE")
            self.assertIn("archived", why)
        self.assertEqual((self.count("external_results"), self.count("external_orders"), self.count("tasks"), len(self.appts())), (0, 0, 0, 0))

    def test_nothing_is_stored_when_the_reply_is_an_error(self):
        self.send(siu(provider="^Nobody"))
        self.send(oru(pid=seg("PID", {1: "1", 3: "ZZ", 5: "Mensah^Ama"})))
        self.send(orm(pid=seg("PID", {1: "1", 3: "ZZ", 5: "Mensah^Ama"})))
        self.assertEqual((self.count("external_results"), self.count("external_orders"), self.count("tasks"), len(self.appts()), len(self.link())), (0, 0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
