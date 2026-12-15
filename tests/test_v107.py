"""v0.107: medicine batches. A delivery can carry the supplier's batch number. A move can be taken from one batch and counts against that batch only.
Dispensing hands medicine over only from batches that are in date and not recalled, soonest expiry first, and keeps which batches it came from. A manager
can write a batch off or recall it, and the recall list shows who received it. Taking a dispense back puts each part back in its own batch.
Stock rules first, then dispensing, then the pages."""
import datetime
import unittest

from tests.test_v04 import Base
from dental_os.services import pharmacy as PH, prescriptions as RX, privacy, stock as ST
from dental_os.services.timeutil import now_local


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.conn.execute("UPDATE clinics SET address = '12 Oxford Street, Osu, Accra' WHERE id = 1")
        self.conn.execute("UPDATE providers SET reg_body = 'MDC', reg_number = 'D1234', qualifications = 'BDS' WHERE id = 1")
        self.conn.commit()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        RX.add_starter_drugs(self.conn, self.clinic, 1)
        self.drug = {r["name"]: r["id"] for r in self.conn.execute("SELECT id, name FROM drugs WHERE clinic_id = 1")}
        self.item = ST.save_item(self.conn, self.clinic, 1, None, "Amoxicillin 500 mg", unit="capsule")
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], self.item, "2")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def today(self, days=0):
        return (now_local(self.clinic["timezone"]).date() + datetime.timedelta(days=days)).isoformat()

    def user(self, name="mgr"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def receive(self, qty, expires=400, batch="LOT-A"):
        mid = ST.move(self.conn, self.clinic, 1, self.item, "receive", qty, unit_cost_p=10, expires_on=self.today(expires) if expires is not None else None,
                      batch_no=batch)
        self.conn.commit()
        return mid

    def expired_batch(self, qty, batch="OLD-1"):
        """A delivery that has since expired (the service refuses to receive stock already out of date, so it is written in directly)."""
        mid = self.conn.execute("""INSERT INTO stock_moves(clinic_id, item_id, qty, kind, unit_cost_p, expires_on, moved_on, batch_no)
                                   VALUES (1, ?, ?, 'receive', 10, ?, ?, ?)""", (self.item, qty, self.today(-1), self.today(-90), batch)).lastrowid
        self.conn.commit()
        return mid

    def left(self):
        return [(b["batch_no"], b["qty"]) for b in ST.batches(self.conn, 1, self.item)]

    def rx(self, pid=1):
        rx_id = RX.create(self.conn, self.clinic, self.user("dent"), pid, 1, [{"drug_id": self.drug["Amoxicillin"], "dose": "1 capsule three times daily"}])
        self.conn.commit()
        return RX.items(self.conn, rx_id)[0]["id"]

    def dispense(self, qty, user="dent", pid=1):
        did = PH.dispense(self.conn, self.clinic, self.user(user), self.rx(pid), qty)
        self.conn.commit()
        return did

    def refused(self, exc, fn, *a, **kw):
        tables = ("stock_moves", "dispenses", "dispense_batches", "procedures")
        before = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()] for t in tables}
        with self.assertRaises(exc) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()] for t in tables}, before,
                         "a refused request must store and change nothing")
        return str(cm.exception)


class BatchNumbers(Svc):
    def test_a_delivery_keeps_its_batch_number_in_capitals(self):
        mid = self.receive(10, batch=" lot-2026/07.a ")
        self.assertEqual(self.sql("SELECT batch_no FROM stock_moves WHERE id = ?", mid)[0][0], "LOT-2026/07.A")
        self.assertEqual(self.left(), [("LOT-2026/07.A", 10)])

    def test_a_batch_number_is_optional_and_odd_ones_are_refused(self):
        self.receive(5, batch=None)
        self.receive(5, batch="  ")
        self.assertEqual(self.left(), [(None, 5), (None, 5)])
        for bad in ("A" * 41, "LOT<1>", "LÖT1", 7):
            self.assertEqual(self.refused(ST.StockError, ST.move, self.conn, self.clinic, 1, self.item, "receive", 1, batch_no=bad),
                             "A batch number has letters, digits, dashes, dots or slashes, up to 40 characters.", bad)

    def test_a_batch_number_only_goes_with_stock_coming_in(self):
        self.receive(5)
        self.assertEqual(self.refused(ST.StockError, ST.move, self.conn, self.clinic, 1, self.item, "use", 1, batch_no="X1"),
                         "A batch number goes with stock coming in.")


class OneBatch(Svc):
    def test_a_move_from_one_batch_counts_against_that_batch_only(self):
        soon = self.receive(10, expires=30, batch="SOON")
        later = self.receive(10, expires=300, batch="LATER")
        ST.move(self.conn, self.clinic, 1, self.item, "use", 4, from_move_id=later)
        self.assertEqual(self.left(), [("SOON", 10), ("LATER", 6)])
        ST.move(self.conn, self.clinic, 1, self.item, "use", 3)                     # not from a batch: soonest expiry first, as before
        self.assertEqual(self.left(), [("SOON", 7), ("LATER", 6)])
        self.assertTrue(soon)

    def test_a_batch_cannot_go_below_zero_or_take_back_more_than_left_it(self):
        a = self.receive(5, batch="A")
        self.receive(10, batch="B")
        self.assertEqual(self.refused(ST.StockError, ST.move, self.conn, self.clinic, 1, self.item, "use", 6, from_move_id=a),
                         "There is not that much left in that batch.")
        ST.move(self.conn, self.clinic, 1, self.item, "use", 2, from_move_id=a)
        self.conn.commit()
        self.assertEqual(self.refused(ST.StockError, ST.move, self.conn, self.clinic, 1, self.item, "adjust", 3, note="Back", from_move_id=a),
                         "That is more than was taken out of that batch.")
        ST.move(self.conn, self.clinic, 1, self.item, "adjust", 2, note="Back", from_move_id=a)
        self.assertEqual(self.left(), [("A", 5), ("B", 10)])

    def test_the_batch_must_be_a_delivery_of_this_item(self):
        a = self.receive(5)
        use = ST.move(self.conn, self.clinic, 1, self.item, "use", 1, from_move_id=a)
        other = ST.save_item(self.conn, self.clinic, 1, None, "Gloves", unit="box")
        theirs = ST.move(self.conn, self.clinic, 1, other, "receive", 5)
        self.conn.commit()
        for bad in (use, theirs, 99999, "1", True):
            self.assertEqual(self.refused(ST.StockError, ST.move, self.conn, self.clinic, 1, self.item, "use", 1, from_move_id=bad),
                             "Pick a batch of this item.", bad)

    def test_only_use_waste_or_correction_can_name_a_batch(self):
        a = self.receive(5)
        for kind in ("receive", "count"):
            self.assertEqual(self.refused(ST.StockError, ST.move, self.conn, self.clinic, 1, self.item, kind, 1, from_move_id=a),
                             "Only stock used, wasted or corrected can be taken from one batch.")


class Taking(Svc):
    def test_take_skips_expired_and_recalled_stock_and_uses_the_soonest_good_batch(self):
        self.expired_batch(10)
        bad = self.receive(10, expires=20, batch="BAD")
        self.receive(10, expires=200, batch="LATE")
        self.receive(10, expires=60, batch="MID")
        ST.recall(self.conn, self.clinic, self.user(), self.item, bad)
        taken = ST.take(self.conn, self.clinic, 1, self.item, 12)
        self.assertEqual([(b["batch_no"], n) for _m, b, n in taken], [("MID", 10), ("LATE", 2)])
        self.assertEqual(self.left(), [("OLD-1", 10), ("BAD", 10), ("LATE", 8)])

    def test_take_refuses_when_only_expired_stock_would_cover_it(self):
        self.expired_batch(10)
        self.receive(3)
        self.assertEqual(self.refused(ST.StockError, ST.take, self.conn, self.clinic, 1, self.item, 5),
                         "There is not enough stock in date. Expired or recalled stock cannot be handed over.")
        self.assertEqual(self.refused(ST.StockError, ST.take, self.conn, self.clinic, 1, self.item, 20), "Only 13 capsule in stock. That would take it below zero.")
        self.assertEqual(self.refused(ST.StockError, ST.take, self.conn, self.clinic, 1, self.item, 0), "Enter how many were used.")

    def test_stock_with_no_expiry_date_counts_as_in_date(self):
        self.receive(4, expires=None, batch=None)
        self.assertEqual(len(ST.take(self.conn, self.clinic, 1, self.item, 4)), 1)

    def test_stock_expiring_today_is_still_in_date(self):
        self.receive(4, expires=0)
        self.assertEqual(len(ST.take(self.conn, self.clinic, 1, self.item, 4)), 1)


class WriteOffAndRecall(Svc):
    def test_a_batch_is_written_off_whole(self):
        old = self.expired_batch(7)
        self.receive(5)
        mid = ST.write_off(self.conn, self.clinic, 1, self.item, old)
        self.conn.commit()
        r = self.sql("SELECT qty, kind, from_move_id FROM stock_moves WHERE id = ?", mid)[0]
        self.assertEqual(tuple(r), (-7, "waste", old))
        self.assertEqual(self.left(), [("LOT-A", 5)])
        self.assertEqual(self.refused(ST.StockError, ST.write_off, self.conn, self.clinic, 1, self.item, old), "Nothing is left in that batch.")

    def test_only_a_manager_recalls_and_only_once(self):
        a = self.receive(5)
        self.assertEqual(self.refused(ST.StockError, ST.recall, self.conn, self.clinic, self.user("dent"), self.item, a), "Only a manager can recall a batch.")
        ST.recall(self.conn, self.clinic, self.user(), self.item, a)
        self.conn.commit()
        r = self.sql("SELECT recalled_on, recalled_by FROM stock_moves WHERE id = ?", a)[0]
        self.assertEqual(tuple(r), (self.today(), self.user()["id"]))
        self.assertEqual(self.refused(ST.StockError, ST.recall, self.conn, self.clinic, self.user(), self.item, a), "That batch is already recalled.")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_log WHERE action = 'stock.recall'")[0][0], 1)

    def test_a_recalled_batch_still_counts_in_the_level_until_written_off(self):
        a = self.receive(5)
        ST.recall(self.conn, self.clinic, self.user(), self.item, a)
        self.assertEqual(ST.level(self.conn, 1, self.item), 5)
        ST.write_off(self.conn, self.clinic, 1, self.item, a)
        self.assertEqual(ST.level(self.conn, 1, self.item), 0)


class Dispensing(Svc):
    def test_a_dispense_keeps_which_batches_it_came_from(self):
        self.expired_batch(10)
        soon = self.receive(4, expires=30, batch="SOON")
        later = self.receive(20, expires=300, batch="LATER")
        did = self.dispense(6)
        rows = [tuple(r) for r in self.sql("SELECT batch_move_id, qty, batch_no, expires_on FROM dispense_batches WHERE dispense_id = ? ORDER BY id", did)]
        self.assertEqual(rows, [(soon, 4, "SOON", self.today(30)), (later, 2, "LATER", self.today(300))])
        moves = self.sql("SELECT qty, from_move_id FROM stock_moves WHERE kind = 'use' ORDER BY id")
        self.assertEqual([tuple(m) for m in moves], [(-4, soon), (-2, later)])
        first = self.sql("SELECT stock_move_id FROM dispenses WHERE id = ?", did)[0][0]
        self.assertEqual(self.sql("SELECT from_move_id FROM stock_moves WHERE id = ?", first)[0][0], soon)
        self.assertEqual(self.left(), [("OLD-1", 10), ("LATER", 18)])

    def test_expired_stock_is_never_handed_over(self):
        self.expired_batch(20)
        self.receive(2)
        self.assertEqual(self.refused(PH.PharmacyError, PH.dispense, self.conn, self.clinic, self.user("dent"), self.rx(), 5),
                         "There is not enough stock in date. Expired or recalled stock cannot be handed over.")
        self.assertEqual(self.count("dispenses"), 0)

    def test_taking_a_dispense_back_puts_each_part_back_in_its_batch(self):
        soon = self.receive(4, expires=30, batch="SOON")
        self.receive(20, expires=300, batch="LATER")
        did = self.dispense(6)
        PH.return_dispense(self.conn, self.clinic, self.user(), did, "Wrong strength")
        self.conn.commit()
        self.assertEqual(self.left(), [("SOON", 4), ("LATER", 20)])
        back = self.sql("SELECT qty, kind, from_move_id FROM stock_moves WHERE kind = 'adjust' ORDER BY id")
        self.assertEqual([tuple(b) for b in back][0], (4, "adjust", soon))

    def test_a_dispense_from_before_batches_is_still_taken_back(self):
        self.receive(10)
        did = self.dispense(3)
        self.conn.execute("DELETE FROM dispense_batches")
        self.conn.commit()
        PH.return_dispense(self.conn, self.clinic, self.user(), did, "Old dispense")
        self.conn.commit()
        self.assertEqual(ST.level(self.conn, 1, self.item), 10)

    def test_the_queue_shows_how_much_is_in_date(self):
        self.expired_batch(10)
        self.receive(3)
        self.rx()
        row = PH.waiting(self.conn, self.clinic)[0]
        self.assertEqual((row["in_stock"], row["in_date"]), (13, 3))


class Recall(Svc):
    def test_the_recall_list_shows_who_received_a_batch(self):
        a = self.receive(10, batch="BAD")
        b = self.receive(10, expires=500, batch="GOOD")
        d1 = self.dispense(4, pid=1)
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Esi', 'Boateng', '+233200000011')")  # 4
        self.conn.commit()
        self.dispense(8, pid=4)                                          # 6 from BAD, 2 from GOOD
        PH.return_dispense(self.conn, self.clinic, self.user(), d1, "Not needed")
        self.conn.commit()
        rows = ST.received_by(self.conn, 1, a)
        self.assertEqual([(r["first_name"], r["qty"], r["status"]) for r in rows], [("Ama", 4, "returned"), ("Esi", 6, "dispensed")])
        self.assertEqual([(r["first_name"], r["qty"]) for r in ST.received_by(self.conn, 1, b)], [("Esi", 2)])
        self.assertEqual(ST.received_by(self.conn, 2, a), [])

    def test_the_batch_rows_go_with_the_record_copy(self):
        self.receive(10)
        self.dispense(2)
        data = privacy.record_data(self.conn, 1, 1)
        self.assertEqual(len(data["dispense_batches"]), 1)


class Pages(Svc):
    def test_a_delivery_with_a_batch_number_from_the_stock_page(self):
        asst = self.login("asst")
        self.post(asst, f"/stock/item/{self.item}/move", {"kind": "receive", "qty": "12", "moved_on": self.today(), "expires_on": self.today(100),
                                                          "batch_no": "ab-123", "unit_cost": "", "note": ""})
        self.assertEqual(self.left(), [("AB-123", 12)])
        page = self.page(asst, f"/stock/item/{self.item}")
        self.assertIn("AB-123", page)
        self.assertIn("Who received it", page)

    def test_a_manager_recalls_and_writes_off_from_the_page_and_others_cannot(self):
        a = self.receive(5)
        asst = self.login("asst")
        self.assertEqual(self.post(asst, f"/stock/item/{self.item}/batch/{a}/recall").status_code, 403)
        self.assertEqual(self.post(asst, f"/stock/item/{self.item}/batch/{a}/write-off").status_code, 403)
        mgr = self.login("mgr")
        r = self.post(mgr, f"/stock/item/{self.item}/batch/{a}/recall", follow_redirects=True)
        self.assertIn("The batch is recalled. It will not be handed over again.", r.get_data(as_text=True))
        self.assertIn("recalled", self.page(mgr, f"/stock/item/{self.item}"))
        r = self.post(mgr, f"/stock/item/{self.item}/batch/{a}/recall", follow_redirects=True)
        self.assertIn("That batch is already recalled.", r.get_data(as_text=True))
        r = self.post(mgr, f"/stock/item/{self.item}/batch/{a}/write-off", follow_redirects=True)
        self.assertIn("The batch is written off.", r.get_data(as_text=True))
        self.assertEqual(ST.level(self.conn, 1, self.item), 0)

    def test_the_recall_page_lists_who_received_the_batch(self):
        a = self.receive(10, batch="BAD-9")
        self.dispense(4)
        dent = self.login("dent")
        page = self.page(dent, f"/stock/item/{self.item}/batch/{a}")
        for word in ("BAD-9", "Ama Mensah", "Handed over"):
            self.assertIn(word, page)
        self.assertEqual(dent.get(f"/stock/item/{self.item}/batch/99999").status_code, 404)
        mgr2 = self.login("mgr2")
        self.assertEqual(mgr2.get(f"/stock/item/{self.item}/batch/{a}").status_code, 404)
        self.assertEqual(self.post(mgr2, f"/stock/item/{self.item}/batch/{a}/recall").status_code, 404)
        desk = self.login("desk")
        self.assertEqual(desk.get(f"/stock/item/{self.item}/batch/{a}").status_code, 403)

    def test_the_pharmacy_queue_warns_when_stock_is_out_of_date(self):
        self.expired_batch(10)
        self.receive(3)
        self.rx()
        page = self.page(self.login("dent"), "/pharmacy")
        self.assertIn("3 in date", page)


if __name__ == "__main__":
    unittest.main()
