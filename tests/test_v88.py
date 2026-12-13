"""v0.88: safety checks at dispensing. When a medicine is handed over, the system checks it again against the person's allergies and
medicines as they are now, because an allergy can be recorded after the prescription was written. A stop warning blocks the dispense
unless a dentist or a manager writes why it is right to go ahead. The warnings show on the pharmacy queue before anyone dispenses.
The rules are tested on their own (service level) and then through the pages."""
import unittest

from dental_os.services import audit, pharmacy as PH, privacy, stock as ST
from tests.test_v83 import Svc as V83

REASON = "Patient tolerated it last year"


class Svc(V83):
    def allergy(self, text="Penicillin", pid=1, cid=1):
        self.conn.execute("INSERT INTO patient_alerts(clinic_id, patient_id, kind, severity, text) VALUES (?,?,?,?,?)",
                          (cid, pid, "allergy", "critical", text))

    def history(self, **cols):
        keys = ", ".join(cols)
        marks = ", ".join("?" for _ in cols)
        self.conn.execute(f"INSERT INTO medical_history(clinic_id, patient_id, {keys}) VALUES (1, 1, {marks})", tuple(cols.values()))

    def ready(self, drug="Amoxicillin", price="2"):
        """A linked medicine on a prescription written while no allergy was on record."""
        item = self.linked(drug, price=price)
        _rx, items = self.rx(drug)
        return item, items[0]

    def last_audit(self, action):
        return self.conn.execute("SELECT * FROM audit_log WHERE action = ? ORDER BY id DESC LIMIT 1", (action,)).fetchone()


class AtDispensing(Svc):
    def test_an_allergy_recorded_after_the_prescription_stops_the_dispense(self):
        item, it = self.ready()
        self.allergy("Penicillin, anaphylaxis")
        msg = self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), it, 10)
        self.assertIn("safety warning", msg)
        self.assertEqual(ST.level(self.conn, 1, item), 100)

    def test_the_allergy_in_the_medical_history_counts_too(self):
        _item, it = self.ready()
        self.history(allergies="amoxicillin rash")
        self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), it, 10)

    def test_a_dentist_can_go_ahead_with_a_reason_and_it_is_kept_on_the_dispense(self):
        item, it = self.ready()
        self.allergy()
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), it, 10, reason=REASON)
        row = PH.get_dispense(self.conn, 1, did)
        self.assertEqual((row["safety_stops"], row["safety_reason"]), (1, REASON))
        self.assertEqual(ST.level(self.conn, 1, item), 90)
        self.assertEqual(self.balance(), self.price("20"))

    def test_a_manager_can_go_ahead_with_a_reason(self):
        _item, it = self.ready()
        self.allergy()
        did = PH.dispense(self.conn, self.clinic, self.user("mgr"), it, 10, reason=REASON)
        self.assertEqual(PH.get_dispense(self.conn, 1, did)["safety_stops"], 1)

    def test_an_assistant_cannot_go_ahead_past_a_stop_even_with_a_reason(self):
        _item, it = self.ready()
        self.allergy()
        msg = self.refused(PH.dispense, self.conn, self.clinic, self.user("asst"), it, 10, reason=REASON)
        self.assertIn("dentist or a manager", msg)

    def test_an_assistant_still_dispenses_when_there_is_no_warning(self):
        _item, it = self.ready()
        did = PH.dispense(self.conn, self.clinic, self.user("asst"), it, 10)
        self.assertEqual(PH.get_dispense(self.conn, 1, did)["safety_stops"], 0)

    def test_a_reason_that_is_too_short_or_blank_is_refused(self):
        _item, it = self.ready()
        self.allergy()
        for bad in ("", "  ", "ok", None, 12):
            self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), it, 10, reason=bad)

    def test_a_very_long_reason_is_cut_to_300_characters(self):
        _item, it = self.ready()
        self.allergy()
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), it, 10, reason="x" * 500)
        self.assertEqual(len(PH.get_dispense(self.conn, 1, did)["safety_reason"]), 300)

    def test_with_no_warning_a_reason_given_is_not_stored(self):
        _item, it = self.ready()
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), it, 10, reason=REASON)
        row = PH.get_dispense(self.conn, 1, did)
        self.assertEqual((row["safety_stops"], row["safety_reason"]), (0, None))

    def test_a_warfarin_interaction_stops_metronidazole(self):
        _item, it = self.ready("Metronidazole")
        self.history(medications="Warfarin 5 mg daily")
        msg = self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), it, 10)
        self.assertIn("safety warning", msg)

    def test_a_take_care_warning_does_not_block(self):
        _item, it = self.ready("Ibuprofen")
        self.history(blood_thinners=1, pregnant="yes")
        did = PH.dispense(self.conn, self.clinic, self.user("asst"), it, 10)
        self.assertEqual(PH.get_dispense(self.conn, 1, did)["safety_stops"], 0)

    def test_a_resolved_allergy_alert_no_longer_stops_it(self):
        _item, it = self.ready()
        self.allergy()
        self.conn.execute("UPDATE patient_alerts SET active = 0")
        PH.dispense(self.conn, self.clinic, self.user("asst"), it, 10)

    def test_an_allergy_of_another_person_does_not_count(self):
        _item, it = self.ready()
        self.allergy(pid=2)
        PH.dispense(self.conn, self.clinic, self.user("asst"), it, 10)

    def test_the_audit_says_a_warning_was_overridden_but_never_the_reason(self):
        _item, it = self.ready()
        self.allergy()
        PH.dispense(self.conn, self.clinic, self.user("dent"), it, 10, reason=REASON)
        row = self.last_audit("pharmacy.dispense")
        self.assertIn("warning overridden", row["detail"])
        self.assertNotIn("tolerated", row["detail"])

    def test_a_dispense_with_no_warning_has_a_plain_audit(self):
        _item, it = self.ready()
        PH.dispense(self.conn, self.clinic, self.user("dent"), it, 10)
        self.assertNotIn("overridden", self.last_audit("pharmacy.dispense")["detail"])

    def test_the_other_rules_still_come_first(self):
        _item, it = self.ready()
        self.allergy()
        self.assertIn("how many", self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), it, 0, reason=REASON))


class Queue(Svc):
    def test_the_waiting_list_carries_the_warnings_for_each_item(self):
        self.ready()
        self.allergy()
        w = PH.waiting(self.conn, self.clinic)[0]
        self.assertTrue(w["stop"])
        self.assertTrue(any(x["level"] == "stop" and "Amoxicillin" in x["text"] for x in w["warnings"]))

    def test_an_item_with_no_warning_has_none(self):
        self.ready()
        w = PH.waiting(self.conn, self.clinic)[0]
        self.assertEqual((w["warnings"], w["stop"]), ([], False))

    def test_item_checks_return_take_care_warnings_too(self):
        _item, it = self.ready("Ibuprofen")
        self.history(blood_thinners=1)
        warnings = PH.item_checks(self.conn, 1, PH.get_item(self.conn, 1, it))
        self.assertEqual([w["level"] for w in warnings], ["caution"])


class Privacy(Svc):
    def test_anonymising_the_person_clears_the_reason_and_keeps_the_count(self):
        _item, it = self.ready(price="0")
        self.allergy()
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), it, 10, reason=REASON)
        self.conn.execute("UPDATE prescriptions SET status = 'cancelled'")
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        row = PH.get_dispense(self.conn, 1, did)
        self.assertEqual((row["safety_stops"], row["safety_reason"]), (1, ""))


class Pages(Svc):
    def setUp(self):
        super().setUp()
        self.conn.commit()

    def sql(self, q, a=()):
        return self.conn.execute(q, a).fetchall()

    def page(self, c, url):
        r = c.get(url)
        self.assertEqual(r.status_code, 200, url)
        return r.get_data(as_text=True)

    def go(self, drug="Amoxicillin", allergy=True):
        item, it = self.ready(drug)
        if allergy:
            self.allergy()
        self.conn.commit()
        return item, it

    def test_the_queue_shows_the_stop_and_asks_for_a_reason(self):
        _item, _it = self.go()
        page = self.page(self.login("dent"), "/pharmacy")
        self.assertIn("Stop:", page)
        self.assertIn('name="reason"', page)

    def test_the_queue_has_no_reason_box_when_there_is_no_stop(self):
        self.go(allergy=False)
        page = self.page(self.login("asst"), "/pharmacy")
        self.assertNotIn('name="reason"', page)
        self.assertIn('type="submit">Dispense</button>', page)

    def test_dispensing_through_the_page_without_a_reason_is_refused(self):
        item, it = self.go()
        r = self.post(self.login("dent"), f"/pharmacy/dispense/{it}", {"qty": "10"}, follow_redirects=True)
        self.assertIn("safety warning", r.get_data(as_text=True))
        self.assertEqual(ST.level(self.conn, 1, item), 100)

    def test_dispensing_through_the_page_with_a_reason_works_and_shows_in_the_recent_list(self):
        item, it = self.go()
        dent = self.login("dent")
        self.post(dent, f"/pharmacy/dispense/{it}", {"qty": "10", "reason": REASON})
        self.assertEqual(ST.level(self.conn, 1, item), 90)
        page = self.page(dent, "/pharmacy")
        self.assertIn("Warning overridden", page)
        self.assertIn(REASON, page)

    def test_a_reason_typed_with_html_is_shown_as_plain_text(self):
        _item, it = self.go()
        dent = self.login("dent")
        self.post(dent, f"/pharmacy/dispense/{it}", {"qty": "10", "reason": "<b>checked</b> with patient"})
        page = self.page(dent, "/pharmacy")
        self.assertNotIn("<b>checked</b>", page)
        self.assertIn("&lt;b&gt;checked&lt;/b&gt;", page)

    def test_an_assistant_is_told_to_ask_a_dentist(self):
        item, it = self.go()
        asst = self.login("asst")
        page = self.page(asst, "/pharmacy")
        self.assertIn("Ask a dentist or a manager", page)
        self.assertNotIn('name="reason"', page)
        self.assertNotIn('type="submit">Dispense</button>', page)
        r = self.post(asst, f"/pharmacy/dispense/{it}", {"qty": "10", "reason": REASON}, follow_redirects=True)
        self.assertIn("dentist or a manager", r.get_data(as_text=True))
        self.assertEqual(ST.level(self.conn, 1, item), 100)

    def test_the_queue_in_french(self):
        self.go()
        self.conn.execute("UPDATE clinics SET language = 'fr' WHERE id = 1")
        self.conn.commit()
        page = self.page(self.login("dent"), "/pharmacy")
        self.assertIn("Arrêt", page)


if __name__ == "__main__":
    unittest.main()
