"""0.86 web layer for pharmacy lots, recalls and reorder alerts: who can reach them, tenant isolation, forms, and the full flow in a browser."""
from dental_os.services import pharmrecall as RC

from tests.test_v85 import Shelf


class Web(Shelf):
    def setUp(self):
        super().setUp()
        did = self.give(10)
        self.rid = RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "LOT-A", "Supplier notice")
        self.did = did
        self.conn.commit()

    def routes(self):
        r = self.rid
        return [("GET", "/pharmacy/receive"), ("POST", "/pharmacy/receive"), ("GET", "/pharmacy/recalls"), ("POST", "/pharmacy/recalls"),
                ("GET", f"/pharmacy/recalls/{r}"), ("POST", f"/pharmacy/recalls/{r}/action"), ("POST", f"/pharmacy/recalls/{r}/close")]

    def hit(self, c, method, url, csrf=True, **data):
        if method == "GET":
            return c.get(url)
        if csrf:
            data["_csrf"] = self.tok(c)
        return c.post(url, data=data)

    def counts(self):
        q = lambda t: self.conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
        return tuple(q(t) for t in ("pharm_lots", "pharm_recalls", "pharm_recall_actions", "stock_moves"))


class Access(Web):
    def test_signed_out_visitors_are_sent_to_log_in(self):
        c = self.app.test_client()
        for method, url in self.routes():
            r = self.hit(c, method, url, csrf=False)
            self.assertEqual(r.status_code, 302, (method, url))
            self.assertIn("login", r.headers["Location"], (method, url))

    def test_front_desk_can_open_nothing(self):
        c = self.login("desk")
        before = self.counts()
        for method, url in self.routes():
            self.assertEqual(self.hit(c, method, url).status_code, 403, (method, url))
        self.assertEqual(before, self.counts())

    def test_only_a_manager_can_open_or_close_a_recall(self):
        c = self.login("dent")
        before = self.counts()
        r = self.hit(c, "POST", "/pharmacy/recalls", item_id=self.item, lot="LOT-B", reason="x")
        self.assertEqual(r.status_code, 403)
        r = self.hit(c, "POST", f"/pharmacy/recalls/{self.rid}/close", note="done")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(before, self.counts())

    def test_a_manager_from_another_clinic_finds_nothing_by_id(self):
        c = self.login("mgr2")
        before = self.counts()
        for method, url in self.routes():
            if str(self.rid) in url.split("/"):
                self.assertEqual(self.hit(c, method, url).status_code, 404, (method, url))
        self.assertEqual(before, self.counts())

    def test_the_other_clinics_lists_do_not_show_this_recall(self):
        c = self.login("mgr2")
        self.assertNotIn("Amoxicillin", c.get("/pharmacy/recalls").get_data(as_text=True))
        self.assertNotIn("LOT-A", c.get("/pharmacy/receive").get_data(as_text=True))

    def test_posts_without_the_form_token_are_refused_and_change_nothing(self):
        c = self.login("mgr")
        before = self.counts()
        for method, url in self.routes():
            if method == "POST":
                self.assertIn(self.hit(c, method, url, csrf=False).status_code, (400, 403), url)
        self.assertEqual(before, self.counts())


class Flow(Web):
    def test_a_manager_follows_a_recall_from_start_to_close(self):
        c = self.login("mgr")
        page = c.get(f"/pharmacy/recalls/{self.rid}").get_data(as_text=True)
        self.assertIn("LOT-A", page)
        self.assertIn("Supplier notice", page)
        r = self.hit(c, "POST", f"/pharmacy/recalls/{self.rid}/close", note="done")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(RC.get(self.conn, 1, self.rid)["status"], "open")
        self.hit(c, "POST", f"/pharmacy/recalls/{self.rid}/action", dispense_id=self.did, outcome="informed", note="Phoned")
        self.hit(c, "POST", f"/pharmacy/recalls/{self.rid}/close", note="Everyone told, shelf cleared")
        self.assertEqual(RC.get(self.conn, 1, self.rid)["status"], "closed")

    def test_the_assistant_can_record_who_was_told(self):
        c = self.login("asst")
        self.hit(c, "POST", f"/pharmacy/recalls/{self.rid}/action", dispense_id=self.did, outcome="no_answer", note="")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pharm_recall_actions").fetchone()[0], 1)

    def test_receiving_stock_with_a_lot_shows_on_the_shelf_list(self):
        c = self.login("dent")
        self.hit(c, "POST", "/pharmacy/receive", item_id=self.item, qty="20", lot="LOT-C", expires_on="2028-01-31", note="")
        self.assertIn("LOT-C", c.get("/pharmacy/receive").get_data(as_text=True))

    def test_a_delivery_without_a_lot_is_refused_and_changes_nothing(self):
        c = self.login("dent")
        before = self.counts()
        self.hit(c, "POST", "/pharmacy/receive", item_id=self.item, qty="20", lot="", expires_on="2028-01-31", note="")
        self.assertEqual(before, self.counts())

    def test_the_pharmacy_home_counts_open_recalls(self):
        body = self.login("mgr").get("/pharmacy").get_data(as_text=True)
        self.assertIn("Recalls open", body)
