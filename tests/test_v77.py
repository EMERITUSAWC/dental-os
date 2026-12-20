"""v0.77: the pharmacy module: dispensing against issued prescriptions, from stock, with expiry, controlled-drug and lock rules."""
import sqlite3
from datetime import timedelta

from tests.test_v17 import Care
from dental_os.services import pharm as P, prescriptions as RX, stock as ST
from dental_os.services.timeutil import now_local


class PharmBase(Care):
    def setUp(self):
        super().setUp()
        self.c = self.clinic()
        self.today = now_local(self.c["timezone"]).date()
        self.drug = self.drugs()
        self.amox_stock = ST.save_item(self.conn, self.c, 1, None, "Amoxicillin 500 mg capsules", unit="each")
        self.conn.commit()

    def receive(self, qty, days_ahead=365, item=None):
        ST.move(self.conn, self.c, 1, item or self.amox_stock, "receive", qty, expires_on=(self.today + timedelta(days=days_ahead)).isoformat())
        self.conn.commit()

    def link(self):
        P.link(self.conn, self.c, 1, self.drug["Amoxicillin"], self.amox_stock)
        self.conn.commit()

    def rx(self, patient=1, drug="Amoxicillin"):
        rid = RX.create(self.conn, self.c, self.user("dent"), patient, 1, [{"drug_id": self.drug[drug]}])
        self.conn.commit()
        return rid, RX.items(self.conn, rid)[0]["id"]

    def ready(self, stock_qty=30):
        self.link()
        self.receive(stock_qty)
        return self.rx()

    def level(self):
        return ST.level(self.conn, 1, self.amox_stock)


class LinkTests(PharmBase):
    def test_a_medicine_is_linked_to_one_stock_item_of_this_clinic(self):
        self.link()
        self.assertEqual(P.links(self.conn, 1)[0]["stock_item_id"], self.amox_stock)
        other = ST.save_item(self.conn, self.clinic2(), 5, None, "Other", unit="each")
        with self.assertRaises(P.PharmError):
            P.link(self.conn, self.c, 1, self.drug["Amoxicillin"], other)
        with self.assertRaises(P.PharmError):
            P.link(self.conn, self.c, 1, 99999, self.amox_stock)

    def test_linking_again_moves_the_link_and_it_can_be_removed(self):
        self.link()
        second = ST.save_item(self.conn, self.c, 1, None, "Amoxicillin 500 mg (box)", unit="each")
        P.link(self.conn, self.c, 1, self.drug["Amoxicillin"], second)
        self.assertEqual([r["stock_item_id"] for r in P.links(self.conn, 1)], [second])
        P.unlink(self.conn, self.c, 1, self.drug["Amoxicillin"])
        self.assertEqual(P.links(self.conn, 1), [])

    def clinic2(self):
        return dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())


class DispenseTests(PharmBase):
    def test_dispensing_takes_stock_off_the_shelf_and_keeps_a_record(self):
        rid, item = self.ready()
        did = P.dispense(self.conn, self.c, self.user("dent"), item, 15)
        self.conn.commit()
        self.assertEqual(self.level(), 15)
        row = P.get(self.conn, 1, did)
        self.assertEqual((row["qty"], row["status"], row["patient_id"], row["prescription_id"]), (15, "dispensed", 1, rid))
        self.assertIsNotNone(row["move_id"])
        actions = {r["action"] for r in self.conn.execute("SELECT action FROM audit_log WHERE clinic_id = 1")}
        self.assertIn("pharm.dispense", actions)

    def test_a_medicine_with_no_stock_link_cannot_be_dispensed(self):
        self.receive(30)
        _rid, item = self.rx()
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), item, 5)

    def test_it_will_not_dispense_more_than_is_in_stock(self):
        _rid, item = self.ready(stock_qty=10)
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), item, 11)
        self.assertEqual(self.level(), 10)

    def test_it_will_not_dispense_more_than_was_prescribed_in_total(self):
        _rid, item = self.ready()
        P.dispense(self.conn, self.c, self.user("dent"), item, 10)
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), item, 6)        # 15 prescribed, 10 given
        P.dispense(self.conn, self.c, self.user("dent"), item, 5)
        self.assertEqual(P.remaining(self.conn, 1, item), 0)

    def test_quantity_must_be_a_positive_whole_number(self):
        _rid, item = self.ready()
        for bad in (0, -3, 2.5, "5", None):
            with self.assertRaises(P.PharmError, msg=bad):
                P.dispense(self.conn, self.c, self.user("dent"), item, bad)

    def test_a_cancelled_prescription_cannot_be_dispensed(self):
        rid, item = self.ready()
        RX.cancel(self.conn, self.c, self.user("dent"), rid, "Wrong patient")
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), item, 5)

    def test_front_desk_cannot_dispense(self):
        _rid, item = self.ready()
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("desk"), item, 5)

    def test_expired_stock_is_refused_but_a_good_batch_behind_it_is_not(self):
        self.link()
        ST.move(self.conn, self.c, 1, self.amox_stock, "receive", 20, expires_on=(self.today + timedelta(days=3)).isoformat())
        self.conn.commit()
        self.conn.execute("UPDATE stock_moves SET expires_on = ? WHERE item_id = ?", ((self.today - timedelta(days=1)).isoformat(), self.amox_stock))
        self.receive(30)
        _rid, item = self.rx()
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), item, 15)       # the earliest stock is the expired batch
        self.assertEqual(self.level(), 50)

    def test_an_item_of_another_clinics_prescription_is_not_found(self):
        _rid, item = self.ready()
        other = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, other, self.user("mgr2"), item, 5)

    def test_the_label_shows_what_to_take(self):
        _rid, item = self.ready()
        did = P.dispense(self.conn, self.c, self.user("dent"), item, 15)
        text = P.label(self.conn, 1, did)
        for words in ("Ama Mensah", "Amoxicillin", "500 mg", "1 capsule three times daily", "15"):
            self.assertIn(words, text)

    def test_the_allergy_check_runs_again_at_the_counter(self):
        self.link()
        self.receive(30)
        rid, item = self.rx()
        self.conn.execute("INSERT INTO patient_alerts(clinic_id, patient_id, kind, severity, text, active) VALUES (1, 1, 'allergy', 'critical', 'Penicillin allergy', 1)")
        self.conn.commit()
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), item, 5)
        P.dispense(self.conn, self.c, self.user("dent"), item, 5, override_reason="Allergy confirmed to be to latex, not penicillin")
        self.assertEqual(self.level(), 25)


class ControlledTests(PharmBase):
    def setUp(self):
        super().setUp()
        self.cd = RX.save_drug(self.conn, self.c, 1, None, "Codeine", "30 mg", "tablets", "1 tablet every 6 hours", 3, "12 tablets", "other", True, "")
        self.cs = ST.save_item(self.conn, self.c, 1, None, "Codeine 30 mg", unit="each")
        P.link(self.conn, self.c, 1, self.cd, self.cs)
        self.receive(40, item=self.cs)
        self.rid = RX.create(self.conn, self.c, self.user("dent"), 1, 1, [{"drug_id": self.cd}])
        self.item = RX.items(self.conn, self.rid)[0]["id"]
        self.conn.commit()

    def test_a_controlled_drug_needs_a_second_person(self):
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), self.item, 12)
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), self.item, 12, witness_id=self.user("dent")["id"])
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), self.item, 12, witness_id=self.user("mgr2")["id"])   # another clinic
        with self.assertRaises(P.PharmError):
            P.dispense(self.conn, self.c, self.user("dent"), self.item, 12, witness_id=self.user("desk")["id"])   # not clinical staff
        self.assertEqual(ST.level(self.conn, 1, self.cs), 40)
        did = P.dispense(self.conn, self.c, self.user("dent"), self.item, 12, witness_id=self.user("asst")["id"])
        self.assertEqual(P.get(self.conn, 1, did)["witness_id"], self.user("asst")["id"])

    def test_an_ordinary_medicine_needs_no_witness(self):
        self.link()
        self.receive(30)
        _rid, item = self.rx()
        self.assertTrue(P.dispense(self.conn, self.c, self.user("dent"), item, 5))


class ReturnTests(PharmBase):
    def given(self):
        _rid, item = self.ready()
        did = P.dispense(self.conn, self.c, self.user("dent"), item, 10)
        self.conn.commit()
        return did, item

    def test_a_return_needs_a_reason_and_a_signer(self):
        did, _ = self.given()
        with self.assertRaises(P.PharmError):
            P.return_dispense(self.conn, self.c, self.user("dent"), did, " ", False)
        with self.assertRaises(P.PharmError):
            P.return_dispense(self.conn, self.c, self.user("asst"), did, "Sealed box", True)

    def test_a_return_without_restock_leaves_the_shelf_alone(self):
        did, item = self.given()
        P.return_dispense(self.conn, self.c, self.user("dent"), did, "Patient changed treatment", False)
        self.assertEqual(self.level(), 20)
        self.assertEqual(P.get(self.conn, 1, did)["status"], "returned")
        self.assertEqual(P.remaining(self.conn, 1, item), 15)           # the patient may still be given it later

    def test_a_sealed_return_can_go_back_on_the_shelf_once(self):
        did, _ = self.given()
        P.return_dispense(self.conn, self.c, self.user("dent"), did, "Sealed, unopened", True)
        self.assertEqual(self.level(), 30)
        with self.assertRaises(P.PharmError):
            P.return_dispense(self.conn, self.c, self.user("dent"), did, "Again", True)
        self.assertEqual(self.level(), 30)


class LockTests(PharmBase):
    def test_the_database_refuses_to_change_or_delete_a_dispense(self):
        _rid, item = self.ready()
        did = P.dispense(self.conn, self.c, self.user("dent"), item, 5)
        self.conn.commit()
        for sql in (f"UPDATE pharm_dispenses SET qty = 500 WHERE id = {did}", f"UPDATE pharm_dispenses SET dispensed_by = 3 WHERE id = {did}",
                    f"DELETE FROM pharm_dispenses WHERE id = {did}"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.conn.execute(sql)
        P.return_dispense(self.conn, self.c, self.user("dent"), did, "Mistake", False)       # the one allowed change
        self.conn.commit()
        with self.assertRaises(sqlite3.DatabaseError):
            self.conn.execute(f"UPDATE pharm_dispenses SET status = 'dispensed' WHERE id = {did}")


class QueueTests(PharmBase):
    def test_the_queue_lists_issued_prescriptions_with_something_left_to_give(self):
        rid, item = self.ready()
        self.assertEqual([q["prescription_id"] for q in P.queue(self.conn, 1)], [rid])
        P.dispense(self.conn, self.c, self.user("dent"), item, 15)
        self.assertEqual(P.queue(self.conn, 1), [])

    def test_attention_counts_waiting_and_expiring_stock(self):
        self.ready()
        att = P.attention(self.conn, self.c)
        self.assertEqual(att["waiting"], 1)
        self.assertEqual(att["expiring"], 0)
        self.receive(5, days_ahead=10)
        self.assertEqual(P.attention(self.conn, self.c)["expiring"], 1)


class PharmScreenTests(PharmBase):
    def test_screens_flow_and_are_closed_to_front_desk_and_other_clinics(self):
        self.link()
        self.receive(30)
        rid, item = self.rx()
        c = self.login("dent")
        self.assertIn("Ama Mensah", self.page(c, "/pharmacy"))
        self.assertIn("Amoxicillin", self.page(c, f"/pharmacy/rx/{rid}"))
        r = self.post(c, f"/pharmacy/items/{item}/dispense", {"qty": "15"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.level(), 15)
        did = self.conn.execute("SELECT id FROM pharm_dispenses").fetchone()["id"]
        self.assertIn("Amoxicillin", self.page(c, f"/pharmacy/dispenses/{did}/label"))
        for name in ("desk",):
            d = self.login(name)
            for url in ("/pharmacy", f"/pharmacy/rx/{rid}", "/pharmacy/links"):
                self.assertEqual(d.get(url).status_code, 403, url)
        m2 = self.login("mgr2")
        self.assertEqual(m2.get(f"/pharmacy/rx/{rid}").status_code, 404)
        self.assertEqual(m2.get(f"/pharmacy/dispenses/{did}/label").status_code, 404)

    def test_only_managers_link_medicines_to_stock(self):
        c = self.login("dent")
        self.assertEqual(c.get("/pharmacy/links").status_code, 403)
        m = self.login("mgr")
        r = self.post(m, "/pharmacy/links", {"drug_id": str(self.drug["Amoxicillin"]), "stock_item_id": str(self.amox_stock)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(P.links(self.conn, 1)), 1)
