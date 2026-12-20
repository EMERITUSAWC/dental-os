"""v0.85: pharmacy lots, recalls and low-stock alerts."""
from dental_os.services import pharm as PH, pharmrecall as RC, prescriptions as RX, stock as ST

from tests.test_v17 import Care


class Shelf(Care):
    """Clinic 1 with one linked medicine and two deliveries of it, lot A (expires first) and lot B."""

    def setUp(self):
        super().setUp()
        cl, mgr = self.clinic(), self.user("mgr")
        self.mgr, self.dent, self.asst = mgr, self.user("dent"), self.user("asst")
        self.drugs_ = self.drugs()
        self.item = ST.save_item(self.conn, cl, 1, None, "Amoxicillin 500 mg capsules", "AMX", "capsules", "Medicines", None, 40, 100, 0, None)
        self.move_a = RC.receive(self.conn, cl, 1, self.item, 30, "LOT-A", expires_on="2027-06-30")
        self.move_b = RC.receive(self.conn, cl, 1, self.item, 30, "LOT-B", expires_on="2027-12-31")
        PH.link(self.conn, cl, 1, self.drugs_["Amoxicillin"], self.item)
        self.conn.commit()

    def rx_item(self, patient=1, drug="Amoxicillin"):
        rx = RX.create(self.conn, self.clinic(), self.dent, patient, 1, [{"drug_id": self.drugs_[drug], "quantity": "60 capsules"}])
        return RX.items(self.conn, rx)[0]["id"]

    def give(self, qty, patient=1):
        return PH.dispense(self.conn, self.clinic(), self.asst, self.rx_item(patient), qty)


class Lots(Shelf):
    def test_a_delivery_needs_a_lot_number(self):
        with self.assertRaises(RC.RecallError):
            RC.receive(self.conn, self.clinic(), 1, self.item, 10, "  ", expires_on="2027-12-31")

    def test_lots_show_what_is_left_of_each(self):
        self.give(10)
        left = {r["lot"]: r["qty"] for r in RC.lots(self.conn, 1, self.item)}
        self.assertEqual(left, {"LOT-A": 20, "LOT-B": 30})

    def test_a_dispense_records_which_lot_it_came_from_earliest_expiry_first(self):
        did = self.give(40)
        draws = {r["lot"]: r["qty"] for r in RC.draws_for(self.conn, 1, did)}
        self.assertEqual(draws, {"LOT-A": 30, "LOT-B": 10})


class Recalls(Shelf):
    def open(self, lot="LOT-A"):
        return RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, lot, "Supplier notice: wrong strength")

    def test_only_a_manager_opens_a_recall_and_it_needs_a_known_lot_and_a_reason(self):
        with self.assertRaises(RC.RecallError):
            RC.open_recall(self.conn, self.clinic(), self.dent, self.item, "LOT-A", "x")
        with self.assertRaises(RC.RecallError):
            RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "NOPE", "x")
        with self.assertRaises(RC.RecallError):
            RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "LOT-A", " ")

    def test_the_same_lot_cannot_be_recalled_twice_while_open(self):
        self.open()
        with self.assertRaises(RC.RecallError):
            self.open()

    def test_it_lists_every_patient_who_received_the_lot(self):
        self.give(10, patient=1)
        self.give(5, patient=2)
        rid = self.open("LOT-A")
        who = {r["patient_id"] for r in RC.affected(self.conn, 1, rid)}
        self.assertEqual(who, {1, 2})

    def test_a_patient_who_got_only_the_other_lot_is_not_listed(self):
        self.give(30, patient=1)              # all of lot A
        self.give(5, patient=2)               # lot B
        rid = self.open("LOT-A")
        self.assertEqual({r["patient_id"] for r in RC.affected(self.conn, 1, rid)}, {1})

    def test_a_dispense_from_before_lots_were_tracked_is_listed_as_lot_unknown(self):
        did = self.give(5, patient=1)
        old = dict(self.conn.execute("SELECT * FROM pharm_dispenses WHERE id = ?", (did,)).fetchone())
        old.pop("id")
        self.conn.execute("INSERT INTO pharm_dispenses(" + ", ".join(old) + ") VALUES (" + ", ".join("?" * len(old)) + ")", list(old.values()))
        rid = self.open("LOT-A")
        rows = RC.affected(self.conn, 1, rid)
        self.assertEqual(sorted(r["lot_known"] for r in rows), [False, True])     # the copy has no lot record, as before this version

    def test_dispensing_stops_while_the_next_stock_is_under_recall(self):
        self.open("LOT-A")
        with self.assertRaises(PH.PharmError) as ctx:
            self.give(5)
        self.assertIn("LOT-A", str(ctx.exception))

    def test_stock_that_is_not_the_recalled_lot_can_still_be_dispensed(self):
        self.open("LOT-B")
        self.give(5)                          # comes from lot A, which is not recalled

    def test_a_recall_cannot_close_until_everyone_is_reached(self):
        d1, d2 = self.give(5, patient=1), self.give(5, patient=2)
        rid = self.open("LOT-A")
        RC.record_action(self.conn, self.clinic(), self.asst, rid, d1, "informed", "Phoned")
        with self.assertRaises(RC.RecallError):
            RC.close(self.conn, self.clinic(), self.mgr, rid, "done")
        RC.record_action(self.conn, self.clinic(), self.asst, rid, d2, "no_answer", None)
        with self.assertRaises(RC.RecallError):
            RC.close(self.conn, self.clinic(), self.mgr, rid, "done")      # no answer is not reached
        RC.record_action(self.conn, self.clinic(), self.asst, rid, d2, "returned", "Brought back")
        RC.close(self.conn, self.clinic(), self.mgr, rid, "All reached")
        self.assertEqual(RC.get(self.conn, 1, rid)["status"], "closed")

    def test_an_action_must_be_on_a_dispense_in_this_recall(self):
        d1 = self.give(5, patient=1)
        other = self.give(30, patient=2)       # this one runs into lot B as well, but we recall lot B below with no link to d1 only
        rid = self.open("LOT-B")
        with self.assertRaises(RC.RecallError):
            RC.record_action(self.conn, self.clinic(), self.asst, rid, d1, "informed", None)
        RC.record_action(self.conn, self.clinic(), self.asst, rid, other, "informed", None)

    def test_a_closed_recall_takes_no_more_actions_and_lets_dispensing_go_on(self):
        d1 = self.give(5, patient=1)
        rid = self.open("LOT-A")
        RC.record_action(self.conn, self.clinic(), self.asst, rid, d1, "informed", None)
        RC.close(self.conn, self.clinic(), self.mgr, rid, "ok")
        with self.assertRaises(RC.RecallError):
            RC.record_action(self.conn, self.clinic(), self.asst, rid, d1, "returned", None)
        self.give(5, patient=2)

    def test_front_desk_cannot_record_an_action(self):
        d1 = self.give(5)
        rid = self.open()
        with self.assertRaises(RC.RecallError):
            RC.record_action(self.conn, self.clinic(), self.user("desk"), rid, d1, "informed", None)

    def test_another_clinic_cannot_see_or_change_it(self):
        rid = self.open()
        self.assertIsNone(RC.get(self.conn, 2, rid))
        self.assertEqual(RC.recalls(self.conn, 2), [])


class ReorderAlerts(Shelf):
    def test_the_pharmacy_screen_counts_linked_medicines_that_are_low(self):
        self.assertEqual(PH.attention(self.conn, self.clinic())["low"], 0)
        self.give(30)
        self.give(5)                          # 60 - 35 = 25, under the level of 40
        att = PH.attention(self.conn, self.clinic())
        self.assertEqual(att["low"], 1)
        self.assertEqual([r["item"]["name"] for r in PH.low_stock(self.conn, self.clinic())], ["Amoxicillin 500 mg capsules"])

    def test_stock_that_is_not_a_linked_medicine_is_not_counted(self):
        ST.save_item(self.conn, self.clinic(), 1, None, "Gloves", "GLV", "boxes", "Supplies", None, 10, 20, 0, None)
        self.assertEqual(PH.attention(self.conn, self.clinic())["low"], 0)


class Locked(Shelf):
    def test_lots_draws_and_actions_cannot_be_changed_or_deleted(self):
        import sqlite3
        did = self.give(5)
        d1 = self.conn.execute("SELECT id FROM pharm_draws").fetchone()["id"]
        for sql in ("UPDATE pharm_lots SET lot = 'X'", "DELETE FROM pharm_lots", "UPDATE pharm_draws SET qty = 1", "DELETE FROM pharm_draws"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.conn.execute(sql)
        rid = RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "LOT-A", "Notice")
        RC.record_action(self.conn, self.clinic(), self.asst, rid, did, "informed", None)
        for sql in ("UPDATE pharm_recall_actions SET outcome = 'returned'", "DELETE FROM pharm_recall_actions", "DELETE FROM pharm_recalls",
                    "UPDATE pharm_recalls SET reason = 'changed'"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.conn.execute(sql)
        self.assertIsNotNone(d1)

    def test_a_closed_recall_cannot_be_reopened(self):
        import sqlite3
        did = self.give(5)
        rid = RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "LOT-A", "Notice")
        RC.record_action(self.conn, self.clinic(), self.asst, rid, did, "informed", None)
        RC.close(self.conn, self.clinic(), self.mgr, rid, "Done")
        with self.assertRaises(sqlite3.DatabaseError):
            self.conn.execute("UPDATE pharm_recalls SET status = 'open' WHERE id = ?", (rid,))
