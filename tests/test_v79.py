"""v0.79: a patient's private link shows released lab results the clinic chose to share, and the medicines dispensed to them."""
import re
import sqlite3

from tests.test_v17 import Care
from dental_os.services import lis as L, pharm as P, portalres as PR, prescriptions as RX, stock as ST


class PortalBase(Care):
    def setUp(self):
        super().setUp()
        self.cl = self.clinic()

    def anon(self):
        return self.app.test_client()

    def post(self, c, url, **data):
        data["_csrf"] = self.tok(c)
        return c.post(url, data=data)

    def released(self, patient=1, value="14"):
        have = self.conn.execute("SELECT id FROM lis_tests WHERE clinic_id = 1 AND code = 'HB'").fetchone()
        tid = have["id"] if have else L.save_test(self.conn, self.cl, 1, "hb", "Haemoglobin", "g/dL", "12", "16", "7", "20")
        oid = L.place_order(self.conn, self.cl, 2, patient, [tid])
        L.collect(self.conn, self.cl, 3, oid, "Blood, EDTA")
        item = self.conn.execute("SELECT id FROM lis_order_items WHERE order_id = ?", (oid,)).fetchone()["id"]
        L.record_result(self.conn, self.cl, 3, item, value)
        L.release(self.conn, self.cl, 2, oid)
        self.conn.commit()
        return oid, item

    def link(self, pid=1):
        c = self.login("desk")
        r = self.post(c, f"/patients/{pid}/messages", action="link_create")
        return re.search(r"/p/([A-Za-z0-9_\-]+)", r.get_data(as_text=True)).group(1)


class ShareTests(PortalBase):
    def test_only_a_released_order_can_be_shared(self):
        oid = L.place_order(self.conn, self.cl, 2, 1, [L.save_test(self.conn, self.cl, 1, "hb", "Haemoglobin", "g/dL", "12", "16", "7", "20")])
        with self.assertRaises(PR.PortalError):
            PR.share(self.conn, self.cl, 2, oid)

    def test_sharing_twice_is_refused_and_withdrawing_needs_a_reason(self):
        oid, _ = self.released()
        PR.share(self.conn, self.cl, 2, oid)
        with self.assertRaises(PR.PortalError):
            PR.share(self.conn, self.cl, 2, oid)
        with self.assertRaises(PR.PortalError):
            PR.withdraw(self.conn, self.cl, 2, oid, "")
        PR.withdraw(self.conn, self.cl, 2, oid, "Shared by mistake")
        with self.assertRaises(PR.PortalError):
            PR.withdraw(self.conn, self.cl, 2, oid, "again")
        PR.share(self.conn, self.cl, 2, oid)  # sharing again after a withdrawal is allowed

    def test_another_clinics_order_is_not_found(self):
        oid, _ = self.released()
        clinic2 = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())
        with self.assertRaises(PR.PortalError):
            PR.share(self.conn, clinic2, 1, oid)

    def test_only_shared_results_reach_the_patient_with_corrections_applied(self):
        a, item = self.released(value="14")
        b, _ = self.released(value="13")
        PR.share(self.conn, self.cl, 2, a)
        L.correct_result(self.conn, self.cl, 2, item, "15", "Typing error")
        self.conn.commit()
        got = PR.shared_orders(self.conn, 1, 1)
        self.assertEqual([o["order"]["id"] for o in got], [a])
        self.assertEqual(got[0]["lines"][0]["value"], "15")
        self.assertTrue(got[0]["lines"][0]["corrected"])

    def test_withdrawn_results_disappear(self):
        oid, _ = self.released()
        PR.share(self.conn, self.cl, 2, oid)
        PR.withdraw(self.conn, self.cl, 2, oid, "Wrong patient")
        self.assertEqual(PR.shared_orders(self.conn, 1, 1), [])

    def test_a_share_is_never_edited_except_to_withdraw_and_never_deleted(self):
        oid, _ = self.released()
        PR.share(self.conn, self.cl, 2, oid)
        self.conn.commit()
        for sql in ("UPDATE lis_shares SET shared_at = '2000-01-01 00:00'", "UPDATE lis_shares SET order_id = 999", "DELETE FROM lis_shares"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        PR.withdraw(self.conn, self.cl, 2, oid, "Test")
        self.conn.commit()
        with self.assertRaises(sqlite3.DatabaseError):
            self.conn.execute("UPDATE lis_shares SET withdrawn_at = NULL")


class MedicineTests(PortalBase):
    def dispensed(self, patient=1, qty=10):
        drugs = self.drugs()
        stock = ST.save_item(self.conn, self.cl, 1, None, "Amoxicillin 500 mg capsules", unit="each")
        ST.move(self.conn, self.cl, 1, stock, "receive", 100, expires_on="2099-01-01")
        P.link(self.conn, self.cl, 1, drugs["Amoxicillin"], stock)
        dentist = self.user("dent")
        rid = RX.create(self.conn, self.cl, dentist, patient, 1, [{"drug_id": drugs["Amoxicillin"]}])
        did = P.dispense(self.conn, self.cl, dentist, RX.items(self.conn, rid)[0]["id"], qty)
        self.conn.commit()
        return did, dentist

    def test_dispensed_medicines_are_listed_and_returned_ones_are_not(self):
        did, dentist = self.dispensed()
        got = PR.medicines(self.conn, 1, 1)
        self.assertEqual(len(got), 1)
        self.assertIn("Amoxicillin", got[0]["name"])
        self.assertEqual(got[0]["qty"], 10)
        P.return_dispense(self.conn, self.cl, dentist, did, "Wrong strength", False)
        self.conn.commit()
        self.assertEqual(PR.medicines(self.conn, 1, 1), [])

    def test_other_patients_and_clinics_see_nothing(self):
        self.dispensed()
        self.assertEqual(PR.medicines(self.conn, 1, 2), [])
        self.assertEqual(PR.medicines(self.conn, 2, 1), [])


class PortalPageTests(PortalBase):
    def test_the_page_shows_shared_results_only_for_this_patient(self):
        a, _ = self.released(patient=1, value="14")
        self.released(patient=1, value="9")               # released but not shared
        k, _ = self.released(patient=2, value="13")       # another patient, shared
        PR.share(self.conn, self.cl, 2, a)
        PR.share(self.conn, self.cl, 2, k)
        self.conn.commit()
        token = self.link(1)
        r = self.anon().get(f"/p/{token}/results")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Haemoglobin", html)
        self.assertEqual(html.count("Haemoglobin"), 1)
        self.assertIn(">14<", html.replace(" ", ""))
        self.assertNotIn("Log out", html)
        self.assertEqual(r.headers["Referrer-Policy"], "no-referrer")
        self.assertIn("noindex", r.headers["X-Robots-Tag"])

    def test_a_bad_token_looks_like_any_other_bad_link(self):
        self.assertEqual(self.anon().get("/p/not-a-token/results").status_code, 404)

    def test_the_main_portal_page_links_to_results_only_when_there_is_something(self):
        token = self.link(1)
        self.assertNotIn(f"/p/{token}/results", self.anon().get(f"/p/{token}").get_data(as_text=True))
        oid, _ = self.released()
        PR.share(self.conn, self.cl, 2, oid)
        self.conn.commit()
        self.assertIn(f"/p/{token}/results", self.anon().get(f"/p/{token}").get_data(as_text=True))


class StaffScreenTests(PortalBase):
    def test_a_dentist_can_share_and_withdraw_and_an_assistant_cannot(self):
        oid, _ = self.released()
        dent, asst = self.login("dent"), self.login("asst")
        self.assertEqual(self.post(asst, f"/lis/orders/{oid}/share").status_code, 403)
        self.assertEqual(self.post(dent, f"/lis/orders/{oid}/share").status_code, 302)
        self.assertEqual(len(PR.shared_orders(self.conn, 1, 1)), 1)
        self.assertEqual(self.post(asst, f"/lis/orders/{oid}/withdraw", reason="x").status_code, 403)
        self.assertEqual(self.post(dent, f"/lis/orders/{oid}/withdraw", reason="Wrong patient").status_code, 302)
        self.assertEqual(PR.shared_orders(self.conn, 1, 1), [])

    def test_other_clinics_get_404(self):
        oid, _ = self.released()
        self.assertEqual(self.post(self.login("mgr2"), f"/lis/orders/{oid}/share").status_code, 404)
