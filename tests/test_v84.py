"""v0.84: the pilot demo data set. One command fills a clinic with made-up lab, pharmacy and patient-phone data, so the
five-minute demo in docs/PILOT.md can be run in front of a buyer without typing anything in first."""
from dental_os import demo, demolab
from dental_os.services import lis as L, lisreagent as LR, lisqc as QC, pharm as PH, portalres as PR, stock as ST

from tests.test_v79 import PortalBase


class DemoLab(PortalBase):
    def seed(self):
        out = demo.seed(self.conn, 1)
        self.conn.commit()
        return out

    def count(self, table, clinic=1):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE clinic_id = ?", (clinic,)).fetchone()[0]


class FillsTheClinic(DemoLab):
    def test_the_demo_command_adds_lab_and_pharmacy_data(self):
        out = self.seed()
        self.assertIn("Added", out)
        self.assertIn("lab", out.lower())
        self.assertGreaterEqual(self.count("lis_tests"), 3)
        self.assertGreaterEqual(self.count("lis_orders"), 5)
        self.assertGreaterEqual(self.count("pharm_dispenses"), 1)

    def test_orders_sit_in_every_stage_so_each_queue_has_something(self):
        self.seed()
        stages = {r["status"] for r in self.conn.execute("SELECT status FROM lis_orders WHERE clinic_id = 1")}
        self.assertEqual(stages, {"ordered", "collected", "resulted", "released"})

    def test_one_result_is_critical_and_waiting_for_release(self):
        self.seed()
        row = self.conn.execute("""SELECT o.status, i.flag FROM lis_order_items i JOIN lis_orders o ON o.id = i.order_id
                                   WHERE i.clinic_id = 1 AND i.flag LIKE 'critical%'""").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "resulted")

    def test_quality_control_passed_today_and_reagents_are_in_date(self):
        self.seed()
        clinic = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone())
        for t in L.tests(self.conn, 1, active_only=True):
            self.assertIsNone(QC.hold_reason(self.conn, clinic, t["id"]), t["code"])
            self.assertIsNone(LR.hold_reason(self.conn, clinic, t["id"]), t["code"])

    def test_released_demo_results_name_the_reagent_lot_used(self):
        self.seed()
        oid = self.conn.execute("SELECT id FROM lis_orders WHERE clinic_id = 1 AND status = 'released' ORDER BY id LIMIT 1").fetchone()["id"]
        self.assertTrue(LR.lots_for_order(self.conn, 1, oid))

    def test_stock_shows_one_item_to_reorder_and_one_expiring_soon(self):
        self.seed()
        clinic = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone())
        self.assertTrue(ST.to_order(self.conn, clinic))
        self.assertTrue(ST.expiring(self.conn, clinic, days=60))

    def test_one_prescription_is_dispensed_and_one_waits_in_the_pharmacy_queue(self):
        self.seed()
        self.assertEqual(self.count("pharm_dispenses"), 1)
        self.assertTrue(PH.queue(self.conn, 1))


class PatientPhone(DemoLab):
    def test_the_shared_result_shows_on_the_patients_phone_link(self):
        self.seed()
        shared = self.conn.execute("SELECT order_id FROM lis_shares WHERE clinic_id = 1 AND withdrawn_at IS NULL").fetchall()
        self.assertEqual(len(shared), 1)
        pid = self.conn.execute("SELECT patient_id FROM lis_orders WHERE id = ?", (shared[0]["order_id"],)).fetchone()["patient_id"]
        token = self.link(pid)
        page = self.anon().get(f"/p/{token}/results").get_data(as_text=True)
        self.assertIn("Haemoglobin", page)

    def test_a_result_that_is_not_released_never_reaches_a_phone(self):
        self.seed()
        held = self.conn.execute("""SELECT o.patient_id FROM lis_orders o WHERE o.clinic_id = 1 AND o.status = 'resulted'""").fetchone()["patient_id"]
        token = self.link(held)
        page = self.anon().get(f"/p/{token}/results").get_data(as_text=True)
        self.assertNotIn("Fasting glucose", page)


class SafeToRunTwice(DemoLab):
    def test_running_it_again_adds_nothing(self):
        self.seed()
        before = (self.count("lis_orders"), self.count("pharm_dispenses"), self.count("lis_qc_runs"), self.count("stock_moves"))
        self.assertIn("already", demolab.seed_lab(self.conn, 1))
        after = (self.count("lis_orders"), self.count("pharm_dispenses"), self.count("lis_qc_runs"), self.count("stock_moves"))
        self.assertEqual(before, after)

    def test_it_does_not_touch_another_clinic(self):
        self.seed()
        for table in ("lis_tests", "lis_orders", "lis_qc_runs", "lis_reagents", "stock_items", "pharm_dispenses"):
            self.assertEqual(self.count(table, clinic=2), 0, table)

    def test_without_the_demo_patients_it_says_what_to_do(self):
        self.assertIn("seed-demo", demolab.seed_lab(self.conn, 1))
        self.assertEqual(self.count("lis_orders"), 0)

    def test_an_unknown_clinic_is_refused(self):
        self.assertIn("No clinic", demolab.seed_lab(self.conn, 99))

    def test_a_clinic_with_no_address_still_gets_the_lab_and_is_told_about_pharmacy(self):
        self.conn.execute("UPDATE clinics SET address = '' WHERE id = 1")
        self.conn.commit()
        out = self.seed()
        self.assertGreaterEqual(self.count("lis_orders"), 5)
        self.assertEqual(self.count("pharm_dispenses"), 0)
        self.assertIn("address", out.lower())
