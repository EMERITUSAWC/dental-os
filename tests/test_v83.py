"""0.83 web-layer security: who can reach the lab, pharmacy and patient-link screens, and that one clinic never sees another's."""
from tests.test_v79 import PortalBase
from dental_os.services import portalres as PR

WRITE_ONLY_SIGNERS = ("release", "share", "withdraw")
MANAGER_ONLY_GET = ("/lis/catalogue", "/lis/reagents")


class Base(PortalBase):
    def setUp(self):
        super().setUp()
        self.oid, self.item = self.released()
        PR.share(self.conn, self.cl, 2, self.oid)
        self.conn.commit()

    def routes(self):
        o, i = self.oid, self.item
        return [("GET", "/lis"), ("GET", "/lis/catalogue"), ("GET", "/lis/import"), ("GET", "/lis/reagents"), ("GET", "/lis/qc"),
                ("GET", "/lis/scan"), ("GET", "/lis/orders/new"), ("GET", f"/lis/orders/{o}"), ("GET", f"/lis/orders/{o}/label"),
                ("POST", f"/lis/orders/{o}/release"), ("POST", f"/lis/orders/{o}/share"), ("POST", f"/lis/orders/{o}/withdraw"),
                ("POST", f"/lis/orders/{o}/cancel"), ("POST", f"/lis/orders/{o}/collect"), ("POST", f"/lis/items/{i}/result"),
                ("POST", f"/lis/items/{i}/correct"), ("POST", "/lis/calibrations"), ("POST", "/lis/qc/run"), ("POST", "/lis/qc/targets"),
                ("POST", "/lis/reagents/1/retire"), ("GET", "/pharmacy"), ("GET", "/pharmacy/links"), ("GET", "/pharmacy/rx/1"),
                ("POST", "/pharmacy/dispenses/1/return"), ("POST", "/pharmacy/items/1/dispense")]

    def hit(self, c, method, url, csrf=True):
        if method == "GET":
            return c.get(url)
        data = {"_csrf": self.tok(c)} if csrf else {}
        return c.post(url, data=data)

    def snapshot(self):
        q = lambda t: self.conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
        return tuple(q(t) for t in ("lis_orders", "lis_order_items", "lis_shares", "lis_corrections", "pharm_dispenses"))


class Access(Base):
    def test_signed_out_visitors_are_sent_to_log_in(self):
        c = self.anon()
        for method, url in self.routes():
            r = self.hit(c, method, url, csrf=False)
            self.assertEqual(r.status_code, 302, (method, url))
            self.assertIn("login", r.headers["Location"], (method, url))

    def test_front_desk_can_open_nothing_in_lab_or_pharmacy(self):
        c = self.login("desk")
        for method, url in self.routes():
            self.assertEqual(self.hit(c, method, url).status_code, 403, (method, url))

    def test_assistant_cannot_sign_share_correct_or_set_up(self):
        c = self.login("asst")
        before = self.snapshot()
        for method, url in self.routes():
            if any(url.endswith("/" + w) for w in WRITE_ONLY_SIGNERS) or url.endswith("/correct") or url in ("/lis/calibrations", "/lis/qc/targets") \
                    or "/retire" in url or url in MANAGER_ONLY_GET:
                self.assertEqual(self.hit(c, method, url).status_code, 403, (method, url))
        self.assertEqual(before, self.snapshot())

    def test_a_dentist_cannot_open_the_manager_only_screens(self):
        c = self.login("dent")
        for url in MANAGER_ONLY_GET:
            self.assertEqual(c.get(url).status_code, 403, url)


class OtherClinic(Base):
    def test_a_manager_from_another_clinic_finds_nothing_by_id(self):
        c = self.login("mgr2")
        before = self.snapshot()
        for method, url in self.routes():
            if str(self.oid) in url.split("/") or "/items/" in url:
                r = self.hit(c, method, url)
                self.assertEqual(r.status_code, 404, (method, url))
        self.assertEqual(before, self.snapshot())

    def test_the_other_clinics_lists_do_not_show_these_results(self):
        c = self.login("mgr2")
        for url in ("/lis", "/lis/qc", "/pharmacy"):
            body = c.get(url).get_data(as_text=True)
            self.assertNotIn("Haemoglobin", body, url)


class Forms(Base):
    def test_posts_without_the_form_token_are_refused_and_change_nothing(self):
        c = self.login("dent")
        before = self.snapshot()
        for method, url in self.routes():
            if method == "POST":
                self.assertIn(self.hit(c, method, url, csrf=False).status_code, (400, 403), url)
        self.assertEqual(before, self.snapshot())


class PatientLink(Base):
    def test_an_unknown_link_shows_nothing(self):
        self.assertEqual(self.anon().get("/p/not-a-real-token/results").status_code, 404)

    def test_a_link_shows_only_its_own_patients_shared_results(self):
        tok1 = self.link(1)
        tok2 = self.link(2)
        self.assertNotEqual(tok1, tok2)
        own = self.anon().get(f"/p/{tok1}/results").get_data(as_text=True)
        other = self.anon().get(f"/p/{tok2}/results").get_data(as_text=True)
        self.assertIn("Haemoglobin", own)
        self.assertNotIn("Haemoglobin", other)

    def test_a_withdrawn_result_disappears_from_the_link(self):
        tok = self.link(1)
        PR.withdraw(self.conn, self.cl, 2, self.oid, "Shared by mistake")
        self.conn.commit()
        self.assertNotIn("Haemoglobin", self.anon().get(f"/p/{tok}/results").get_data(as_text=True))

    def test_the_results_page_is_not_cached_and_not_indexed(self):
        tok = self.link(1)
        r = self.anon().get(f"/p/{tok}/results")
        self.assertIn("no-store", r.headers.get("Cache-Control", ""))
        self.assertIn("noindex", (r.headers.get("X-Robots-Tag", "") + r.get_data(as_text=True)).lower())
