"""v0.83: pharmacy dispensing. A medicine on the clinic's drug list is linked to a stock item and given a price per unit. A pharmacist
dispenses one prescription item: the stock goes down, the price goes onto the person's account, and the same item cannot be dispensed
twice. A manager can take a dispense back: the stock comes back and the charge is voided.
The rules are tested on their own (service level) and then through the pages."""
import unittest

from tests.test_v04 import Base
from dental_os.services import billing, money, pharmacy as PH, prescriptions as RX, stock as ST, treatment


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.conn.execute("UPDATE clinics SET address = '12 Oxford Street, Osu, Accra', phone = '+233302000000' WHERE id = 1")
        self.conn.execute("UPDATE providers SET reg_body = 'MDC', reg_number = 'D1234', qualifications = 'BDS' WHERE id = 1")
        self.conn.commit()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        RX.add_starter_drugs(self.conn, self.clinic, 1)
        self.drug = {r["name"]: r["id"] for r in self.conn.execute("SELECT id, name FROM drugs WHERE clinic_id = 1")}
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def price(self, text):
        return money.parse_money(text, self.clinic["currency"])

    def balance(self, pid=1):
        return billing.totals(self.conn, 1, pid)["balance"]

    def stock_item(self, name="Amoxicillin 500 mg", have=100, clinic=None):
        clinic = clinic or self.clinic
        item = ST.save_item(self.conn, clinic, 1, None, name, unit="capsule")
        if have:
            ST.move(self.conn, clinic, 1, item, "receive", have, unit_cost_p=10)
        return item

    def linked(self, drug="Amoxicillin", price="2", have=100):
        item = self.stock_item(have=have)
        PH.link(self.conn, self.clinic, 1, self.drug[drug], item, price)
        return item

    def rx(self, *drugs, pid=1):
        rx_id = RX.create(self.conn, self.clinic, self.user("dent"), pid, 1,
                          [{"drug_id": self.drug[d], "dose": "1 tablet twice daily"} for d in drugs])
        return rx_id, [i["id"] for i in RX.items(self.conn, rx_id)]

    def refused(self, fn, *a, tables=("dispenses", "stock_moves", "procedures"), **kw):
        before = {t: self.count(t) for t in tables}
        with self.assertRaises(PH.PharmacyError) as cm:
            fn(*a, **kw)
        self.assertEqual({t: self.count(t) for t in tables}, before, "a refused request must store nothing")
        return str(cm.exception)


class Linking(Svc):
    def test_a_link_keeps_the_stock_item_and_the_price_in_minor_units(self):
        item = self.stock_item()
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], item, "2.50")
        row = PH.get_link(self.conn, 1, self.drug["Amoxicillin"])
        self.assertEqual((row["item_id"], row["unit_price_p"]), (item, self.price("2.50")))

    def test_relinking_a_medicine_keeps_one_row(self):
        item, other = self.stock_item(), self.stock_item("Amoxicillin 250 mg")
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], item, "2")
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], other, "3")
        self.assertEqual(self.count("drug_stock"), 1)
        row = PH.get_link(self.conn, 1, self.drug["Amoxicillin"])
        self.assertEqual((row["item_id"], row["unit_price_p"]), (other, self.price("3")))

    def test_a_price_of_zero_means_no_charge(self):
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], self.stock_item(), "0")
        self.assertEqual(PH.get_link(self.conn, 1, self.drug["Amoxicillin"])["unit_price_p"], 0)

    def test_a_price_that_is_not_an_amount_is_refused(self):
        item = self.stock_item()
        for bad in ("", "abc", "-1", None):
            self.refused(PH.link, self.conn, self.clinic, 1, self.drug["Amoxicillin"], item, bad, tables=("drug_stock",))

    def test_a_medicine_or_stock_item_of_another_clinic_cannot_be_linked(self):
        mine, theirs = self.stock_item(), self.stock_item("Other clinic item", clinic=self.other)
        self.assertEqual(self.refused(PH.link, self.conn, self.clinic, 1, 99999, mine, "1", tables=("drug_stock",)),
                         "Pick a medicine from the clinic's list.")
        self.assertEqual(self.refused(PH.link, self.conn, self.clinic, 1, self.drug["Amoxicillin"], theirs, "1", tables=("drug_stock",)),
                         "Pick a stock item.")
        self.assertEqual(self.refused(PH.link, self.conn, self.other, 1, self.drug["Amoxicillin"], theirs, "1", tables=("drug_stock",)),
                         "Pick a medicine from the clinic's list.")

    def test_a_switched_off_stock_item_cannot_be_linked(self):
        item = self.stock_item()
        ST.save_item(self.conn, self.clinic, 1, item, "Amoxicillin 500 mg", unit="capsule", active=False)
        self.assertEqual(self.refused(PH.link, self.conn, self.clinic, 1, self.drug["Amoxicillin"], item, "1", tables=("drug_stock",)),
                         "Pick a stock item.")


class Dispensing(Svc):
    def test_dispensing_takes_the_stock_down_and_charges_the_account(self):
        item = self.linked(price="2")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 15)
        self.assertEqual(ST.level(self.conn, 1, item), 85)
        self.assertEqual(self.balance(), self.price("30"))
        row = self.conn.execute("SELECT * FROM dispenses WHERE id = ?", (did,)).fetchone()
        self.assertEqual((row["qty"], row["unit_price_p"], row["amount_p"], row["status"], row["patient_id"]), (15, self.price("2"), self.price("30"), "dispensed", 1))
        work = self.conn.execute("SELECT * FROM procedures WHERE id = ?", (row["procedure_id"],)).fetchone()
        self.assertEqual((work["status"], work["fee_p"], work["patient_id"]), ("done", self.price("30"), 1))
        move = self.conn.execute("SELECT * FROM stock_moves WHERE id = ?", (row["stock_move_id"],)).fetchone()
        self.assertEqual((move["qty"], move["kind"], move["item_id"]), (-15, "use", item))

    def test_a_medicine_with_no_price_is_dispensed_without_a_charge(self):
        item = self.linked(price="0")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        self.assertEqual(ST.level(self.conn, 1, item), 90)
        self.assertEqual(self.balance(), 0)
        self.assertEqual(self.count("procedures"), 0)
        self.assertIsNone(self.conn.execute("SELECT procedure_id FROM dispenses WHERE id = ?", (did,)).fetchone()[0])

    def test_the_price_is_copied_so_a_later_price_change_changes_nothing(self):
        item = self.linked(price="2")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], item, "9")
        self.assertEqual(self.conn.execute("SELECT amount_p FROM dispenses WHERE id = ?", (did,)).fetchone()[0], self.price("10"))
        self.assertEqual(self.balance(), self.price("10"))

    def test_an_item_cannot_be_dispensed_twice(self):
        item = self.linked()
        _rx, items = self.rx("Amoxicillin")
        PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        msg = self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), items[0], 5)
        self.assertEqual(msg, "That medicine has already been dispensed.")
        self.assertEqual(ST.level(self.conn, 1, item), 95)

    def test_a_medicine_that_is_not_linked_cannot_be_dispensed(self):
        _rx, items = self.rx("Amoxicillin")
        msg = self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), items[0], 5)
        self.assertEqual(msg, "This medicine is not linked to a stock item. Ask a manager to link it first.")

    def test_a_cancelled_prescription_cannot_be_dispensed(self):
        self.linked()
        rx_id, items = self.rx("Amoxicillin")
        RX.cancel(self.conn, self.clinic, self.user("dent"), rx_id, "Wrong patient")
        self.assertEqual(self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), items[0], 5), "That prescription is cancelled.")

    def test_how_many_must_be_a_whole_number_above_zero(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        for bad in (0, -3, "5", None, True, 2.5):
            self.assertEqual(self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), items[0], bad), "Enter how many were handed over.", bad)

    def test_more_than_is_in_stock_is_refused_and_the_stock_is_unchanged(self):
        item = self.linked(have=10)
        _rx, items = self.rx("Amoxicillin")
        msg = self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), items[0], 11)
        self.assertIn("Only 10", msg)
        self.assertEqual(ST.level(self.conn, 1, item), 10)

    def test_another_clinics_prescription_item_is_not_found(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        mgr2 = self.user("mgr2")
        self.assertEqual(self.refused(PH.dispense, self.conn, self.other, mgr2, items[0], 1), "That prescription item was not found.")
        self.assertEqual(self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), 99999, 1), "That prescription item was not found.")

    def test_a_controlled_medicine_needs_a_manager(self):
        self.conn.execute("UPDATE drugs SET controlled = 1 WHERE id = ?", (self.drug["Amoxicillin"],))
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        self.assertEqual(self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), items[0], 5), "Only a manager can dispense a controlled medicine.")
        self.assertTrue(PH.dispense(self.conn, self.clinic, self.user("mgr"), items[0], 5))

    def test_a_closed_period_refuses_the_charge_and_stores_nothing(self):
        item = self.linked()
        _rx, items = self.rx("Amoxicillin")
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to) VALUES (1, '2099-12-31')")
        self.assertIn("books are closed", self.refused(PH.dispense, self.conn, self.clinic, self.user("dent"), items[0], 5))
        self.assertEqual(ST.level(self.conn, 1, item), 100)

    def test_a_closed_period_does_not_stop_an_uncharged_medicine(self):
        item = self.linked(price="0")
        _rx, items = self.rx("Amoxicillin")
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to) VALUES (1, '2099-12-31')")
        PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        self.assertEqual(ST.level(self.conn, 1, item), 95)

    def test_two_items_on_one_prescription_are_dispensed_separately(self):
        a = self.linked("Amoxicillin", "2")
        b_item = self.stock_item("Ibuprofen 400 mg")
        PH.link(self.conn, self.clinic, 1, self.drug["Ibuprofen"], b_item, "1")
        _rx, items = self.rx("Amoxicillin", "Ibuprofen")
        PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        self.assertEqual((ST.level(self.conn, 1, a), ST.level(self.conn, 1, b_item)), (90, 100))
        PH.dispense(self.conn, self.clinic, self.user("dent"), items[1], 4)
        self.assertEqual(ST.level(self.conn, 1, b_item), 96)
        self.assertEqual(self.balance(), self.price("24"))


class TakingBack(Svc):
    def made(self, price="2", qty=10):
        item = self.linked(price=price)
        _rx, items = self.rx("Amoxicillin")
        return item, items[0], PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], qty)

    def test_a_manager_takes_a_dispense_back_stock_returns_and_the_charge_is_voided(self):
        item, _it, did = self.made()
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Patient did not collect")
        self.assertEqual(ST.level(self.conn, 1, item), 100)
        self.assertEqual(self.balance(), 0)
        row = self.conn.execute("SELECT * FROM dispenses WHERE id = ?", (did,)).fetchone()
        self.assertEqual(row["status"], "returned")
        self.assertEqual(self.conn.execute("SELECT status FROM procedures WHERE id = ?", (row["procedure_id"],)).fetchone()[0], "voided")

    def test_only_a_manager_can_take_a_dispense_back(self):
        item, _it, did = self.made()
        self.assertEqual(self.refused(PH.return_dispense, self.conn, self.clinic, self.user("dent"), did, "Not collected"), "Only a manager can take a dispense back.")
        self.assertEqual(ST.level(self.conn, 1, item), 90)

    def test_a_reason_is_needed(self):
        _i, _it, did = self.made()
        for bad in ("", "  ", "x", None):
            self.assertEqual(self.refused(PH.return_dispense, self.conn, self.clinic, self.user("mgr"), did, bad), "Say why it is being taken back.")

    def test_it_cannot_be_taken_back_twice(self):
        item, _it, did = self.made()
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Not collected")
        self.assertEqual(self.refused(PH.return_dispense, self.conn, self.clinic, self.user("mgr"), did, "Again"), "That dispense is already taken back.")
        self.assertEqual(ST.level(self.conn, 1, item), 100)

    def test_an_unknown_or_other_clinics_dispense_is_not_found(self):
        _i, _it, did = self.made()
        self.assertEqual(self.refused(PH.return_dispense, self.conn, self.clinic, self.user("mgr"), 99999, "Because"), "That dispense was not found.")
        self.assertEqual(self.refused(PH.return_dispense, self.conn, self.other, self.user("mgr2"), did, "Because"), "That dispense was not found.")

    def test_after_a_return_the_item_can_be_dispensed_again(self):
        item, it, did = self.made()
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Wrong strength")
        PH.dispense(self.conn, self.clinic, self.user("dent"), it, 7)
        self.assertEqual(ST.level(self.conn, 1, item), 93)
        self.assertEqual(self.balance(), self.price("14"))

    def test_a_dispense_whose_charge_was_voided_elsewhere_can_still_be_taken_back(self):
        item, _it, did = self.made()
        proc = self.conn.execute("SELECT procedure_id FROM dispenses WHERE id = ?", (did,)).fetchone()[0]
        treatment.void(self.conn, 1, 1, proc, "Charged by mistake")
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Not collected")
        self.assertEqual(ST.level(self.conn, 1, item), 100)
        self.assertEqual(self.balance(), 0)

    def test_an_uncharged_dispense_can_be_taken_back(self):
        item, _it, did = self.made(price="0")
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Not collected")
        self.assertEqual(ST.level(self.conn, 1, item), 100)


class Listing(Svc):
    def test_waiting_lists_undispensed_items_of_issued_prescriptions(self):
        self.linked()
        rx_id, items = self.rx("Amoxicillin")
        rows = PH.waiting(self.conn, self.clinic)
        self.assertEqual([(r["item_id"], r["rx_id"], r["patient_id"], r["linked"]) for r in rows], [(items[0], rx_id, 1, True)])
        self.assertEqual(rows[0]["unit_price_p"], self.price("2"))
        self.assertEqual(rows[0]["in_stock"], 100)

    def test_an_unlinked_medicine_is_listed_but_marked_unlinked(self):
        self.rx("Amoxicillin")
        rows = PH.waiting(self.conn, self.clinic)
        self.assertEqual((len(rows), rows[0]["linked"], rows[0]["unit_price_p"]), (1, False, None))

    def test_a_dispensed_item_leaves_the_list_and_returns_when_taken_back(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        self.assertEqual(PH.waiting(self.conn, self.clinic), [])
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Not collected")
        self.assertEqual(len(PH.waiting(self.conn, self.clinic)), 1)

    def test_cancelled_old_and_other_clinic_prescriptions_are_not_listed(self):
        self.linked()
        rx_id, _items = self.rx("Amoxicillin")
        RX.cancel(self.conn, self.clinic, self.user("dent"), rx_id, "Wrong patient")
        old, _ = self.rx("Amoxicillin")
        self.conn.execute("UPDATE prescriptions SET issued_on = '2000-01-01' WHERE id = ?", (old,))
        self.assertEqual(PH.waiting(self.conn, self.clinic), [])
        self.assertEqual(PH.waiting(self.conn, self.other), [])

    def test_a_prescription_30_days_old_is_listed_and_one_31_days_old_is_not(self):
        import datetime
        self.linked()
        edge, edge_items = self.rx("Amoxicillin")
        gone, _ = self.rx("Amoxicillin")
        today = PH._today(self.clinic)
        self.conn.execute("UPDATE prescriptions SET issued_on = ? WHERE id = ?", ((today - datetime.timedelta(days=30)).isoformat(), edge))
        self.conn.execute("UPDATE prescriptions SET issued_on = ? WHERE id = ?", ((today - datetime.timedelta(days=31)).isoformat(), gone))
        self.assertEqual([r["rx_id"] for r in PH.waiting(self.conn, self.clinic)], [edge])

    def test_waiting_is_oldest_first(self):
        import datetime
        self.linked()
        newer, _ = self.rx("Amoxicillin")
        older, _ = self.rx("Amoxicillin")
        today = PH._today(self.clinic)
        self.conn.execute("UPDATE prescriptions SET issued_on = ? WHERE id = ?", ((today - datetime.timedelta(days=5)).isoformat(), older))
        self.assertEqual([r["rx_id"] for r in PH.waiting(self.conn, self.clinic)], [older, newer])

    def test_recent_is_newest_first(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin", "Amoxicillin")
        first = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 1)
        second = PH.dispense(self.conn, self.clinic, self.user("dent"), items[1], 1)
        self.assertEqual([r["id"] for r in PH.recent(self.conn, self.clinic)], [second, first])

    def test_the_medicine_code_is_not_offered_in_the_dental_pick_lists(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 2)
        row = self.conn.execute("SELECT active, category FROM procedure_codes WHERE clinic_id = 1 AND code = 'MEDICINE'").fetchone()
        self.assertEqual((row["active"], row["category"]), (0, "Pharmacy"))

    def test_recent_lists_what_was_dispensed_with_its_state_and_never_another_clinics(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        rows = PH.recent(self.conn, self.clinic)
        self.assertEqual([(r["id"], r["status"], r["qty"], r["name"]) for r in rows], [(did, "dispensed", 5, "Amoxicillin")])
        self.assertEqual(list(PH.recent(self.conn, self.other)), [])


class Records(Svc):
    def test_the_audit_trail_says_what_happened_and_never_the_typed_words(self):
        _item = self.linked()
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "SECRETWORDS about the patient")
        text = " ".join(f"{r['action']} {r['detail'] or ''}" for r in self.conn.execute("SELECT * FROM audit_log WHERE action LIKE 'pharmacy.%'"))
        for action in ("pharmacy.link", "pharmacy.dispense", "pharmacy.return"):
            self.assertIn(action, text)
        self.assertNotIn("SECRETWORDS", text)

    def test_patient_tables_are_known_to_the_privacy_map(self):
        from dental_os.services import privacy
        self.assertIn("dispenses", privacy.DIRECT)
        self.assertIn("drug_stock", privacy.NOT_RECORDS)


class DatabaseRules(Svc):
    """The database refuses a bad row even if the code is bypassed. Each statement is wrong in one way only."""

    def insert(self, item_id, stock_item, qty, price, amount, status="dispensed"):
        return ("INSERT INTO dispenses(clinic_id, prescription_item_id, patient_id, item_id, qty, unit_price_p, amount_p, status) "
                "VALUES (1, %d, 1, %d, %d, %d, %d, '%s')" % (item_id, stock_item, qty, price, amount, status))

    def refuses(self, sql):
        with self.assertRaises(Exception):
            self.conn.execute(sql)
        self.conn.rollback()

    def test_the_database_refuses_a_dispense_that_breaks_a_rule(self):
        stock_item = self.linked(price="2")
        _rx, items = self.rx("Amoxicillin", "Amoxicillin")
        PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        self.conn.commit()
        before = self.count("dispenses")
        self.refuses(self.insert(items[1], stock_item, 3, 200, 999))
        self.refuses(self.insert(items[1], stock_item, 0, 0, 0))
        self.refuses(self.insert(items[1], stock_item, 1, -5, -5))
        self.refuses(self.insert(items[0], stock_item, 1, 200, 200))
        self.assertEqual(self.count("dispenses"), before)

    def test_a_taken_back_dispense_does_not_block_a_new_live_one(self):
        stock_item = self.linked(price="2")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Not collected")
        self.conn.execute(self.insert(items[0], stock_item, 1, 200, 200))
        self.assertEqual(self.count("dispenses", "status = 'dispensed'"), 1)
        self.assertEqual(self.count("dispenses"), 2)

    def test_the_database_refuses_a_negative_price_on_a_link(self):
        item = self.stock_item()
        self.refuses("INSERT INTO drug_stock(clinic_id, drug_id, item_id, unit_price_p) VALUES (1, %d, %d, -1)" % (self.drug["Amoxicillin"], item))


class Pages(Svc):
    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def stock_item(self, *a, **kw):
        out = super().stock_item(*a, **kw)
        self.conn.commit()                       # the pages use their own connection, so what was set up must be saved first
        return out

    def linked(self, *a, **kw):
        out = super().linked(*a, **kw)
        self.conn.commit()
        return out

    def rx(self, *a, **kw):
        out = super().rx(*a, **kw)
        self.conn.commit()
        return out

    def test_a_manager_links_a_medicine_through_the_page_and_the_setup_page_shows_it(self):
        item = self.stock_item()
        mgr = self.login("mgr")
        self.post(mgr, "/pharmacy/link", {"drug_id": self.drug["Amoxicillin"], "item_id": item, "unit_price": "2.5"})
        self.assertEqual(self.sql("SELECT unit_price_p FROM drug_stock")[0]["unit_price_p"], 250)
        self.assertIn('value="2.50"', self.page(mgr, "/pharmacy/setup"))

    def test_a_bad_link_shows_its_reason_and_stores_nothing(self):
        mgr = self.login("mgr")
        r = self.post(mgr, "/pharmacy/link", {"drug_id": self.drug["Amoxicillin"], "item_id": "99999", "unit_price": "2"}, follow_redirects=True)
        self.assertIn("Pick a stock item.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM drug_stock")[0]["n"], 0)

    def test_only_a_manager_can_open_the_setup_page_or_link(self):
        for user in ("dent", "asst", "desk"):
            c = self.login(user)
            self.assertEqual(c.get("/pharmacy/setup").status_code, 403, user)
            self.assertEqual(self.post(c, "/pharmacy/link", {}).status_code, 403, user)

    def test_the_queue_shows_what_is_waiting_and_a_dentist_dispenses_it(self):
        item = self.linked(price="2")
        _rx, items = self.rx("Amoxicillin")
        dent = self.login("dent")
        page = self.page(dent, "/pharmacy")
        self.assertIn("Amoxicillin", page)
        self.assertIn("Ama Mensah", page)
        self.assertIn(f"/pharmacy/dispense/{items[0]}", page)
        self.post(dent, f"/pharmacy/dispense/{items[0]}", {"qty": "10"})
        self.assertEqual(ST.level(self.conn, 1, item), 90)
        self.assertEqual(self.balance(), self.price("20"))
        self.assertNotIn(f"/pharmacy/dispense/{items[0]}", self.page(dent, "/pharmacy"))

    def test_an_unlinked_medicine_shows_a_note_and_no_dispense_button(self):
        _rx, items = self.rx("Amoxicillin")
        page = self.page(self.login("dent"), "/pharmacy")
        self.assertIn("Amoxicillin", page)
        self.assertIn("not linked to a stock item", page)
        self.assertNotIn(f"/pharmacy/dispense/{items[0]}", page)

    def test_only_a_manager_is_shown_the_link_to_the_set_up_page(self):
        self.rx("Amoxicillin")
        self.assertNotIn("/pharmacy/setup", self.page(self.login("dent"), "/pharmacy"))
        self.assertIn("/pharmacy/setup", self.page(self.login("mgr"), "/pharmacy"))

    def test_a_refused_dispense_shows_its_reason_and_changes_nothing(self):
        _rx, items = self.rx("Amoxicillin")
        r = self.post(self.login("dent"), f"/pharmacy/dispense/{items[0]}", {"qty": "10"}, follow_redirects=True)
        self.assertIn("not linked to a stock item", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM dispenses")[0]["n"], 0)

    def test_a_quantity_that_is_not_a_number_is_refused(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        r = self.post(self.login("dent"), f"/pharmacy/dispense/{items[0]}", {"qty": "lots"}, follow_redirects=True)
        self.assertIn("Enter how many were handed over.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM dispenses")[0]["n"], 0)

    def test_a_manager_takes_a_dispense_back_through_the_page(self):
        item = self.linked()
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        self.conn.commit()
        mgr = self.login("mgr")
        self.assertIn(f"/pharmacy/return/{did}", self.page(mgr, "/pharmacy"))
        self.post(mgr, f"/pharmacy/return/{did}", {"reason": "Not collected"})
        self.assertEqual(ST.level(self.conn, 1, item), 100)
        self.assertEqual(self.sql("SELECT status FROM dispenses")[0]["status"], "returned")

    def test_taking_back_when_the_stock_item_is_switched_off_is_refused_and_the_charge_stays(self):
        item = self.linked(price="2")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        self.conn.execute("UPDATE stock_items SET active = 0 WHERE id = ?", (item,))
        self.conn.commit()
        self.post(self.login("mgr"), f"/pharmacy/return/{did}", {"reason": "Not collected"})
        self.assertEqual(self.sql("SELECT status FROM dispenses")[0]["status"], "dispensed")
        self.assertEqual(self.balance(), self.price("20"))
        self.assertEqual(self.sql("SELECT status FROM procedures WHERE code_id = (SELECT id FROM procedure_codes WHERE code = 'MEDICINE')")[0]["status"], "done")

    def test_a_dentist_does_not_get_a_return_button_or_the_return_route(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        self.conn.commit()
        dent = self.login("dent")
        self.assertNotIn(f"/pharmacy/return/{did}", self.page(dent, "/pharmacy"))
        self.assertEqual(self.post(dent, f"/pharmacy/return/{did}", {"reason": "Not collected"}).status_code, 403)

    def test_front_desk_cannot_open_or_use_the_pharmacy(self):
        self.linked()
        _rx, items = self.rx("Amoxicillin")
        desk = self.login("desk")
        self.assertEqual(desk.get("/pharmacy").status_code, 403)
        self.assertEqual(self.post(desk, f"/pharmacy/dispense/{items[0]}", {"qty": "1"}).status_code, 403)

    def test_an_unknown_item_or_dispense_is_a_404(self):
        self.assertEqual(self.post(self.login("dent"), "/pharmacy/dispense/99999", {"qty": "1"}).status_code, 404)
        self.assertEqual(self.post(self.login("mgr"), "/pharmacy/return/99999", {"reason": "nope nope"}).status_code, 404)

    def test_the_pharmacy_link_shows_in_the_menu_for_clinical_staff_only(self):
        self.assertIn("/pharmacy", self.page(self.login("dent"), "/"))
        self.assertNotIn('href="/pharmacy"', self.page(self.login("desk"), "/"))


if __name__ == "__main__":
    unittest.main()
