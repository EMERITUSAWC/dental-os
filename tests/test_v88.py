"""0.87: pharmacy purchase orders: suggestions, drafts, sending, receiving with lots, locks, access."""
import sqlite3

from dental_os.services import pharm as PH, pharmrecall as RC, prescriptions as RX, purchase as PO, stock as ST

from tests.test_v17 import Care


class Shop(Care):
    """Clinic 1 with a supplier, a linked medicine that is low, and a plain item that is low."""

    def setUp(self):
        super().setUp()
        self.cl = self.clinic()
        self.mgr, self.dent, self.asst = self.user("mgr"), self.user("dent"), self.user("asst")
        self.sup = ST.save_supplier(self.conn, self.cl, 1, None, "MedSupply Ltd", "0200000000")
        self.other_sup = ST.save_supplier(self.conn, self.cl, 1, None, "Other Co")
        self.drug = RX.save_drug(self.conn, self.cl, 1, None, "Amoxicillin", "500 mg", "capsule", "1 capsule", 5, "15 capsules", "other", False, None)
        self.med = ST.save_item(self.conn, self.cl, 1, None, "Amoxicillin 500 mg", "AMX", "capsules", "Medicines", self.sup, 20, 100, 50, None)
        self.gauze = ST.save_item(self.conn, self.cl, 1, None, "Gauze", "GZ", "each", "General", self.sup, 10, 0, 20, None)
        self.alien = ST.save_item(self.conn, self.cl, 1, None, "Elsewhere item", None, "each", "General", self.other_sup, 5, 0, 10, None)
        PH.link(self.conn, self.cl, 1, self.drug, self.med)
        self.conn.commit()

    def order(self, qty=40):
        oid = PO.create(self.conn, self.cl, self.mgr, self.sup)
        PO.add_line(self.conn, self.cl, self.mgr, oid, self.med, qty)
        return oid

    def sent(self, qty=40):
        oid = self.order(qty)
        PO.send(self.conn, self.cl, self.mgr, oid)
        return oid, PO.lines(self.conn, 1, oid)[0]["id"]


class Making(Shop):
    def test_suggestions_group_low_items_by_supplier_and_skip_ones_already_ordered(self):
        names = lambda: sorted(l["item"]["name"] for g in PO.suggestions(self.conn, self.cl) for l in g["lines"])
        self.assertEqual(names(), ["Amoxicillin 500 mg", "Elsewhere item", "Gauze"])
        self.assertIn("Amoxicillin 500 mg", names())
        oid = PO.create(self.conn, self.cl, self.mgr, self.sup, from_suggestion=True)
        lines = PO.lines(self.conn, 1, oid)
        self.assertEqual(sorted(l["item_name"] for l in lines), ["Amoxicillin 500 mg", "Gauze"])
        self.assertNotIn("Amoxicillin 500 mg", names())         # already on a draft
        self.assertEqual([l["qty"] for l in lines if l["item_name"] == "Amoxicillin 500 mg"], [100])   # usual order size

    def test_only_a_manager_can_make_or_change_an_order(self):
        for user in (self.dent, self.asst):
            with self.assertRaises(PO.PurchaseError):
                PO.create(self.conn, self.cl, user, self.sup)
        oid = self.order()
        with self.assertRaises(PO.PurchaseError):
            PO.send(self.conn, self.cl, self.dent, oid)

    def test_a_line_must_be_a_whole_number_above_zero_for_an_item_of_that_supplier_once(self):
        oid = PO.create(self.conn, self.cl, self.mgr, self.sup)
        for bad in (0, -3, None, True, "5"):
            with self.assertRaises(PO.PurchaseError):
                PO.add_line(self.conn, self.cl, self.mgr, oid, self.med, bad)
        with self.assertRaises(PO.PurchaseError):
            PO.add_line(self.conn, self.cl, self.mgr, oid, self.alien, 3)
        PO.add_line(self.conn, self.cl, self.mgr, oid, self.med, 3)
        with self.assertRaises(PO.PurchaseError):
            PO.add_line(self.conn, self.cl, self.mgr, oid, self.med, 3)

    def test_a_draft_can_be_changed_and_a_sent_order_cannot(self):
        oid = self.order(10)
        lid = PO.lines(self.conn, 1, oid)[0]["id"]
        PO.set_qty(self.conn, self.cl, self.mgr, oid, lid, 25)
        self.assertEqual(PO.lines(self.conn, 1, oid)[0]["qty"], 25)
        PO.send(self.conn, self.cl, self.mgr, oid)
        for call in (lambda: PO.set_qty(self.conn, self.cl, self.mgr, oid, lid, 5), lambda: PO.remove_line(self.conn, self.cl, self.mgr, oid, lid),
                     lambda: PO.add_line(self.conn, self.cl, self.mgr, oid, self.gauze, 1), lambda: PO.send(self.conn, self.cl, self.mgr, oid)):
            with self.assertRaises(PO.PurchaseError):
                call()

    def test_an_empty_order_cannot_be_sent(self):
        oid = PO.create(self.conn, self.cl, self.mgr, self.sup)
        with self.assertRaises(PO.PurchaseError):
            PO.send(self.conn, self.cl, self.mgr, oid)

    def test_the_order_can_be_shown_as_plain_text(self):
        text = PO.as_text(self.conn, self.cl, self.order(12))
        self.assertIn("12 x Amoxicillin 500 mg", text)
        self.assertIn("MedSupply Ltd", text)

    def test_another_clinics_supplier_or_order_is_refused(self):
        with self.assertRaises(PO.PurchaseError):
            PO.create(self.conn, self.cl, self.mgr, 9999)
        self.assertIsNone(PO.get(self.conn, 2, self.order()))


class Receiving(Shop):
    def test_receiving_puts_stock_in_with_its_lot_and_tracks_what_is_still_to_come(self):
        oid, lid = self.sent(40)
        before = ST.level(self.conn, 1, self.med)
        PO.receive(self.conn, self.cl, self.asst, oid, lid, 15, "LOT-A", "2028-06-30")
        self.assertEqual(ST.level(self.conn, 1, self.med), before + 15)
        self.assertEqual(RC.lots(self.conn, 1, self.med)[0]["lot"], "LOT-A")
        line = PO.lines(self.conn, 1, oid)[0]
        self.assertEqual((line["received"], line["outstanding"]), (15, 25))
        self.assertEqual(PO.on_order(self.conn, 1, self.med), 25)
        order = PO.get(self.conn, 1, oid)
        self.assertEqual(PO.state(order, PO.lines(self.conn, 1, oid)), "partly")
        PO.receive(self.conn, self.cl, self.asst, oid, lid, 25, "LOT-B")
        self.assertEqual(PO.state(order, PO.lines(self.conn, 1, oid)), "received")
        self.assertEqual(PO.on_order(self.conn, 1, self.med), 0)

    def test_more_than_was_ordered_cannot_be_received(self):
        oid, lid = self.sent(10)
        before = ST.level(self.conn, 1, self.med)
        with self.assertRaises(PO.PurchaseError):
            PO.receive(self.conn, self.cl, self.asst, oid, lid, 11, "L1")
        PO.receive(self.conn, self.cl, self.asst, oid, lid, 10, "L1")
        with self.assertRaises(PO.PurchaseError):
            PO.receive(self.conn, self.cl, self.asst, oid, lid, 1, "L2")
        self.assertEqual(ST.level(self.conn, 1, self.med), before + 10)

    def test_a_medicine_cannot_be_received_without_a_lot_but_a_plain_item_can(self):
        oid = PO.create(self.conn, self.cl, self.mgr, self.sup)
        PO.add_line(self.conn, self.cl, self.mgr, oid, self.med, 5)
        PO.add_line(self.conn, self.cl, self.mgr, oid, self.gauze, 5)
        PO.send(self.conn, self.cl, self.mgr, oid)
        by = {l["item_name"]: l["id"] for l in PO.lines(self.conn, 1, oid)}
        moves = self.conn.execute("SELECT COUNT(*) FROM stock_moves").fetchone()[0]
        with self.assertRaises(PO.PurchaseError):
            PO.receive(self.conn, self.cl, self.asst, oid, by["Amoxicillin 500 mg"], 5, "")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM stock_moves").fetchone()[0], moves)
        PO.receive(self.conn, self.cl, self.asst, oid, by["Gauze"], 5)

    def test_a_draft_or_cancelled_order_cannot_be_received_and_front_desk_cannot_receive(self):
        oid = self.order(5)
        lid = PO.lines(self.conn, 1, oid)[0]["id"]
        with self.assertRaises(PO.PurchaseError):
            PO.receive(self.conn, self.cl, self.asst, oid, lid, 1, "L")
        PO.send(self.conn, self.cl, self.mgr, oid)
        with self.assertRaises(PO.PurchaseError):
            PO.receive(self.conn, self.cl, self.user("desk"), oid, lid, 1, "L")
        PO.cancel(self.conn, self.cl, self.mgr, oid)
        with self.assertRaises(PO.PurchaseError):
            PO.receive(self.conn, self.cl, self.asst, oid, lid, 1, "L")

    def test_an_order_with_something_received_cannot_be_cancelled(self):
        oid, lid = self.sent(10)
        PO.receive(self.conn, self.cl, self.asst, oid, lid, 1, "L")
        with self.assertRaises(PO.PurchaseError):
            PO.cancel(self.conn, self.cl, self.mgr, oid)

    def test_a_lot_received_on_an_order_can_be_recalled_like_any_other(self):
        oid, lid = self.sent(10)
        PO.receive(self.conn, self.cl, self.asst, oid, lid, 10, "BAD-1")
        RC.open_recall(self.conn, self.cl, self.mgr, self.med, "BAD-1", "Supplier notice")
        self.assertEqual(len(RC.recalls(self.conn, 1, "open")), 1)

    def test_a_line_from_another_order_is_not_found(self):
        a, _ = self.sent(5)
        b, lid_b = self.sent(5)
        with self.assertRaises(PO.PurchaseError):
            PO.receive(self.conn, self.cl, self.asst, a, lid_b, 1, "L")


class Locks(Shop):
    def test_receipts_and_sent_lines_cannot_be_changed_or_deleted_underneath(self):
        oid, lid = self.sent(10)
        rid = PO.receive(self.conn, self.cl, self.asst, oid, lid, 3, "L")
        self.conn.commit()
        for sql in ("UPDATE purchase_receipts SET qty = 9", "DELETE FROM purchase_receipts", "UPDATE purchase_lines SET qty = 99",
                    "DELETE FROM purchase_lines", "DELETE FROM purchase_orders", "UPDATE purchase_orders SET supplier_id = %d" % self.other_sup,
                    "UPDATE purchase_orders SET status = 'draft'"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertEqual(self.conn.execute("SELECT qty FROM purchase_receipts WHERE id = ?", (rid,)).fetchone()[0], 3)


class Web(Shop):
    def setUp(self):
        super().setUp()
        self.draft = self.order(10)
        self.live, self.live_line = self.sent(10)
        self.conn.commit()

    def routes(self):
        d, l, ll = self.draft, self.live, self.live_line
        dl = PO.lines(self.conn, 1, d)[0]["id"]
        return [("GET", "/pharmacy/orders"), ("POST", "/pharmacy/orders"), ("GET", f"/pharmacy/orders/{d}"), ("GET", f"/pharmacy/orders/{d}/text"),
                ("POST", f"/pharmacy/orders/{d}/line"), ("POST", f"/pharmacy/orders/{d}/line/{dl}/qty"), ("POST", f"/pharmacy/orders/{d}/line/{dl}/remove"),
                ("POST", f"/pharmacy/orders/{d}/send"), ("POST", f"/pharmacy/orders/{l}/cancel"), ("POST", f"/pharmacy/orders/{l}/receive/{ll}")]

    def hit(self, c, method, url, csrf=True, **data):
        if method == "GET":
            return c.get(url)
        if csrf:
            data["_csrf"] = self.tok(c)
        return c.post(url, data=data)

    def counts(self):
        q = lambda t: self.conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
        return tuple(q(t) for t in ("purchase_orders", "purchase_lines", "purchase_receipts", "stock_moves")) + (
            self.conn.execute("SELECT group_concat(status) FROM purchase_orders").fetchone()[0],)

    def test_signed_out_visitors_are_sent_to_log_in(self):
        c = self.app.test_client()
        for method, url in self.routes():
            r = self.hit(c, method, url, csrf=False)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("login", r.headers["Location"], url)

    def test_front_desk_can_open_nothing(self):
        c = self.login("desk")
        before = self.counts()
        for method, url in self.routes():
            self.assertEqual(self.hit(c, method, url).status_code, 403, url)
        self.assertEqual(before, self.counts())

    def test_a_dentist_can_read_and_receive_but_not_make_or_change_orders(self):
        c = self.login("dent")
        before = self.counts()
        for method, url in self.routes():
            if method == "POST" and "/receive/" not in url:
                self.assertEqual(self.hit(c, method, url, supplier_id=self.sup, qty=1).status_code, 403, url)
            elif method == "GET":
                self.assertEqual(self.hit(c, method, url).status_code, 200, url)
        self.assertEqual(before, self.counts())
        r = self.hit(c, "POST", f"/pharmacy/orders/{self.live}/receive/{self.live_line}", qty=4, lot="WEB-1")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(PO.lines(self.conn, 1, self.live)[0]["received"], 4)

    def test_another_clinic_finds_nothing(self):
        c = self.login("mgr2")
        before = self.counts()
        for method, url in self.routes():
            if "/orders/" in url:
                self.assertEqual(self.hit(c, method, url, qty=1).status_code, 404, url)
        self.assertEqual(before, self.counts())
        self.assertNotIn("MedSupply", c.get("/pharmacy/orders").get_data(as_text=True))

    def test_posts_without_the_form_token_change_nothing(self):
        c = self.login("mgr")
        before = self.counts()
        for method, url in self.routes():
            if method == "POST":
                self.assertIn(self.hit(c, method, url, csrf=False).status_code, (400, 403), url)
        self.assertEqual(before, self.counts())

    def test_a_manager_can_make_send_and_cancel_through_the_pages(self):
        c = self.login("mgr")
        r = self.hit(c, "POST", "/pharmacy/orders", supplier_id=self.sup, from_suggestion="1")
        self.assertEqual(r.status_code, 302)
        oid = int(r.headers["Location"].rstrip("/").split("/")[-1])
        self.assertIn("Gauze", c.get(f"/pharmacy/orders/{oid}").get_data(as_text=True))
        self.assertEqual(self.hit(c, "POST", f"/pharmacy/orders/{oid}/send").status_code, 302)
        self.assertEqual(PO.get(self.conn, 1, oid)["status"], "sent")
        self.hit(c, "POST", f"/pharmacy/orders/{oid}/cancel")
        self.assertEqual(PO.get(self.conn, 1, oid)["status"], "cancelled")
        self.assertIn("Cancelled", c.get("/pharmacy/orders").get_data(as_text=True))

    def test_a_bad_quantity_is_refused_with_a_message_and_changes_nothing(self):
        c = self.login("mgr")
        before = self.counts()
        for bad in ("0", "-1", "abc", ""):
            self.assertEqual(self.hit(c, "POST", f"/pharmacy/orders/{self.draft}/line", item_id=self.gauze, qty=bad).status_code, 302)
        self.assertEqual(before, self.counts())

    def test_the_plain_text_page_is_plain_text(self):
        r = self.login("mgr").get(f"/pharmacy/orders/{self.draft}/text")
        self.assertEqual(r.mimetype, "text/plain")
        self.assertIn("Amoxicillin 500 mg", r.get_data(as_text=True))
