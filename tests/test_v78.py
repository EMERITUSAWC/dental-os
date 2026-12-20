"""v0.78: lab barcodes (labels, scan to find, scan to confirm the tube) and quality control (targets, Westgard rules, holds)."""
from tests.test_v04 import Base
from dental_os.services import barcode as BC, lis as L, lisqc as Q


class BarcodeTests(Base):
    def test_known_encoding_and_checksum(self):
        # Code 128 B, "A": start B (104), 'A' (33), check (104 + 33 = 137 mod 103 = 34), stop
        self.assertEqual(BC.encode("A"), "1101001000010100011000100010110001100011101011")

    def test_bad_input_is_refused(self):
        for bad in ("", None, "caf\u00e9", "x" * 41, "tab\there"):
            with self.assertRaises(BC.BarcodeError, msg=repr(bad)):
                BC.encode(bad)

    def test_svg_draws_bars_and_never_includes_the_text(self):
        s = BC.svg("L-000001")
        self.assertTrue(s.startswith("<svg"))
        self.assertIn("<rect", s)
        self.assertNotIn("L-000001", s)

    def test_every_pattern_has_11_modules_and_three_bars(self):
        for p in BC.PATTERNS:
            self.assertEqual(len(p), 11)
            self.assertTrue(p.startswith("1") and p.endswith(("0", "1")))
        self.assertEqual(len(set(BC.PATTERNS)), 106)


class LabBase(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone())
        self.clinic2 = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())

    def tearDown(self):
        self.conn.close()

    def post(self, c, url, **data):
        data["_csrf"] = self.tok(c)
        return c.post(url, data=data)

    def hb(self):
        have = self.conn.execute("SELECT id FROM lis_tests WHERE clinic_id = 1 AND code = 'HB'").fetchone()
        if have:
            return have["id"]
        tid = L.save_test(self.conn, self.clinic, 1, "hb", "Haemoglobin", "g/dL", "12", "16", "7", "20")
        self.conn.commit()
        return tid

    def order(self, patient=1):
        oid = L.place_order(self.conn, self.clinic, 2, patient, [self.hb()])
        self.conn.commit()
        return oid

    def no(self, oid):
        return self.conn.execute("SELECT order_no FROM lis_orders WHERE id = ?", (oid,)).fetchone()["order_no"]

    def item(self, oid):
        return self.conn.execute("SELECT id FROM lis_order_items WHERE order_id = ?", (oid,)).fetchone()["id"]


class ScanTests(LabBase):
    def test_a_barcode_finds_its_order_whatever_the_case_or_spaces(self):
        oid = self.order()
        n = self.no(oid)
        for text in (n, n.lower(), "  " + n + "\n"):
            self.assertEqual(L.find_by_barcode(self.conn, 1, text)["id"], oid)
        self.assertIsNone(L.find_by_barcode(self.conn, 1, "L-999999"))
        self.assertIsNone(L.find_by_barcode(self.conn, 1, ""))
        self.assertIsNone(L.find_by_barcode(self.conn, 1, None))

    def test_a_barcode_never_finds_another_clinics_order(self):
        n = self.no(self.order())
        self.assertIsNone(L.find_by_barcode(self.conn, 2, n))

    def test_collecting_with_the_right_label_works(self):
        oid = self.order()
        L.collect(self.conn, self.clinic, 3, oid, "Blood, EDTA", scanned=self.no(oid).lower())
        self.assertEqual(L.get_order(self.conn, 1, oid)["status"], "collected")

    def test_collecting_with_the_wrong_label_is_refused_and_changes_nothing(self):
        a, b = self.order(), self.order(patient=2)
        with self.assertRaises(L.LisError):
            L.collect(self.conn, self.clinic, 3, a, "Blood, EDTA", scanned=self.no(b))
        self.assertEqual(L.get_order(self.conn, 1, a)["status"], "ordered")

    def test_collecting_without_a_scan_still_works(self):
        oid = self.order()
        L.collect(self.conn, self.clinic, 3, oid, "Blood, EDTA")
        self.assertEqual(L.get_order(self.conn, 1, oid)["status"], "collected")


class QcBase(LabBase):
    def target(self, level="normal", mean="14", sd="1", lot="LOT1"):
        tid = Q.save_target(self.conn, self.clinic, 1, self.hb(), level, lot, mean, sd)
        self.conn.commit()
        return tid

    def qrun(self, tid, value, note=None):
        rid = Q.record_run(self.conn, self.clinic, 3, tid, value, note)
        self.conn.commit()
        return Q.get_run(self.conn, 1, rid)


class QcTargetTests(QcBase):
    def test_target_needs_a_good_level_mean_and_sd(self):
        for level, mean, sd in (("odd", "14", "1"), ("normal", "x", "1"), ("normal", "14", "0"), ("normal", "14", "-1"), ("normal", "", "1"), ("normal", "14", "")):
            with self.assertRaises(Q.QcError, msg=(level, mean, sd)):
                Q.save_target(self.conn, self.clinic, 1, self.hb(), level, "L", mean, sd)

    def test_target_must_be_for_this_clinics_test(self):
        with self.assertRaises(Q.QcError):
            Q.save_target(self.conn, self.clinic2, 1, self.hb(), "normal", "L", "14", "1")

    def test_a_new_lot_replaces_the_old_target_and_starts_fresh(self):
        old = self.target(lot="LOT1")
        self.qrun(old, "14")
        new = self.target(lot="LOT2")
        self.assertNotEqual(old, new)
        active = [t["id"] for t in Q.targets(self.conn, 1)]
        self.assertEqual(active, [new])
        self.assertEqual(Q.runs(self.conn, 1, new), [])


class WestgardTests(QcBase):
    def test_a_value_near_target_passes(self):
        r = self.qrun(self.target(), "14.4")
        self.assertEqual(r["status"], "pass")
        self.assertAlmostEqual(r["z"], 0.4, places=2)

    def test_1_2s_beyond_two_sd_is_a_warning(self):
        r = self.qrun(self.target(), "16.5")
        self.assertEqual(r["status"], "warn")
        self.assertEqual(r["rule"], "1-2s")

    def test_1_3s_beyond_three_sd_fails(self):
        r = self.qrun(self.target(), "17.2")
        self.assertEqual((r["status"], r["rule"]), ("fail", "1-3s"))

    def test_2_2s_two_in_a_row_beyond_two_sd_same_side_fails(self):
        t = self.target()
        self.assertEqual(self.qrun(t, "16.3")["status"], "warn")
        r = self.qrun(t, "16.6")
        self.assertEqual((r["status"], r["rule"]), ("fail", "2-2s"))

    def test_two_warnings_on_opposite_sides_do_not_trigger_2_2s(self):
        t = self.target()
        self.qrun(t, "16.3")
        self.assertEqual(self.qrun(t, "11.7")["status"], "warn")

    def test_4_1s_four_in_a_row_beyond_one_sd_same_side_fails(self):
        t = self.target()
        for v in ("15.2", "15.3", "15.4"):
            self.assertEqual(self.qrun(t, v)["status"], "pass")
        r = self.qrun(t, "15.5")
        self.assertEqual((r["status"], r["rule"]), ("fail", "4-1s"))

    def test_10x_ten_in_a_row_on_one_side_of_the_mean_fails(self):
        t = self.target()
        for i in range(9):
            self.assertEqual(self.qrun(t, "14.3")["status"], "pass")
        r = self.qrun(t, "14.3")
        self.assertEqual((r["status"], r["rule"]), ("fail", "10x"))

    def test_a_good_run_after_a_failure_passes_again(self):
        t = self.target()
        self.qrun(t, "17.5")
        self.assertEqual(self.qrun(t, "14.1")["status"], "pass")

    def test_r_4s_two_levels_in_one_day_split_by_more_than_four_sd_fails(self):
        low = self.target("low", "8", "0.5", "LA")
        norm = self.target("normal", "14", "1", "LB")
        self.assertEqual(self.qrun(low, "9.2")["status"], "warn")  # +2.4 SD
        r = self.qrun(norm, "11.6")  # -2.4 SD, 4.8 SD apart
        self.assertEqual((r["status"], r["rule"]), ("fail", "R-4s"))

    def test_the_run_keeps_the_mean_and_sd_it_was_judged_against(self):
        r = self.qrun(self.target(mean="14", sd="1"), "14")
        self.assertEqual((r["mean"], r["sd"]), (14.0, 1.0))

    def test_value_must_be_a_number(self):
        t = self.target()
        for bad in ("", "abc", None, "1e9"):
            with self.assertRaises(Q.QcError, msg=repr(bad)):
                Q.record_run(self.conn, self.clinic, 3, t, bad)

    def test_a_run_cannot_be_edited_or_deleted(self):
        r = self.qrun(self.target(), "14")
        import sqlite3
        for sql in (f"UPDATE lis_qc_runs SET value = 14.1 WHERE id = {r['id']}", f"UPDATE lis_qc_runs SET status = 'pass' WHERE id = {r['id']}",
                    f"DELETE FROM lis_qc_runs WHERE id = {r['id']}"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_another_clinic_cannot_record_against_this_target(self):
        t = self.target()
        with self.assertRaises(Q.QcError):
            Q.record_run(self.conn, self.clinic2, 1, t, "14")


class HoldTests(QcBase):
    def collected(self):
        oid = self.order()
        L.collect(self.conn, self.clinic, 3, oid, "Blood, EDTA")
        self.conn.commit()
        return oid

    def test_a_test_with_no_qc_set_up_is_never_held(self):
        oid = self.collected()
        L.record_result(self.conn, self.clinic, 3, self.item(oid), "14")

    def test_results_are_held_until_qc_has_been_run_today(self):
        self.target()
        oid = self.collected()
        with self.assertRaises(L.LisError) as cm:
            L.record_result(self.conn, self.clinic, 3, self.item(oid), "14")
        self.assertIn("quality control", str(cm.exception).lower())

    def test_a_passing_run_today_lets_results_through(self):
        t = self.target()
        self.qrun(t, "14.1")
        oid = self.collected()
        L.record_result(self.conn, self.clinic, 3, self.item(oid), "14")

    def test_a_warning_still_lets_results_through(self):
        t = self.target()
        self.qrun(t, "16.4")
        L.record_result(self.conn, self.clinic, 3, self.item(self.collected()), "14")

    def test_a_failed_run_holds_results_until_a_passing_run(self):
        t = self.target()
        self.qrun(t, "17.5")
        oid = self.collected()
        with self.assertRaises(L.LisError):
            L.record_result(self.conn, self.clinic, 3, self.item(oid), "14")
        self.qrun(t, "14.0")
        L.record_result(self.conn, self.clinic, 3, self.item(oid), "14")

    def test_every_active_level_needs_a_run_today(self):
        low, norm = self.target("low", "8", "0.5", "A"), self.target("normal", "14", "1", "B")
        self.qrun(norm, "14")
        with self.assertRaises(L.LisError):
            L.record_result(self.conn, self.clinic, 3, self.item(self.collected()), "14")
        self.qrun(low, "8")
        L.record_result(self.conn, self.clinic, 3, self.item(self.collected()), "14")

    def test_a_qc_run_from_yesterday_does_not_count(self):
        t = self.target()
        r = self.qrun(t, "14")
        self.conn.execute("DROP TRIGGER IF EXISTS lis_qc_run_keep")
        self.conn.execute("UPDATE lis_qc_runs SET run_at = '2000-01-01 08:00' WHERE id = ?", (r["id"],))
        self.conn.commit()
        with self.assertRaises(L.LisError):
            L.record_result(self.conn, self.clinic, 3, self.item(self.collected()), "14")

    def test_attention_counts_failed_and_due_targets(self):
        t1 = self.target("low", "8", "0.5", "A")
        t2 = self.target("normal", "14", "1", "B")
        self.target("high", "20", "1", "C")
        self.qrun(t1, "14.0")  # a long way off the low target: fails
        self.qrun(t2, "14")
        a = Q.attention(self.conn, self.clinic)
        self.assertEqual((a["failed"], a["due"]), (1, 1))


class QcScreenTests(LabBase):
    def test_screens(self):
        hb = self.hb()
        mgr, dent, desk = self.login("mgr"), self.login("dent"), self.login("desk")
        r = self.post(mgr, "/lis/qc/targets", test_id=str(hb), level="normal", lot="L1", mean="14", sd="1")
        self.assertEqual(r.status_code, 302)
        tid = self.conn.execute("SELECT id FROM lis_qc_targets").fetchone()["id"]
        self.assertIn("Haemoglobin", self.page(dent, "/lis/qc"))
        r = self.post(dent, "/lis/qc/run", target_id=str(tid), value="14.2")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM lis_qc_runs").fetchone()[0], 1)
        self.assertIn("<svg", self.page(dent, f"/lis/qc/targets/{tid}"))
        self.assertEqual(self.post(dent, "/lis/qc/targets", test_id=str(hb), level="low", lot="L", mean="8", sd="1").status_code, 403)
        for url in ("/lis/qc", f"/lis/qc/targets/{tid}"):
            self.assertEqual(desk.get(url).status_code, 403, url)
        self.assertEqual(self.login("mgr2").get(f"/lis/qc/targets/{tid}").status_code, 404)

    def test_label_and_scan(self):
        oid = self.order()
        n = self.no(oid)
        dent, desk = self.login("dent"), self.login("desk")
        page = self.page(dent, f"/lis/orders/{oid}/label")
        self.assertIn("<svg", page)
        self.assertIn(n, page)
        r = dent.get(f"/lis/scan?code={n.lower()}")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith(f"/lis/orders/{oid}"))
        self.assertEqual(dent.get("/lis/scan?code=L-999999").status_code, 302)
        self.assertEqual(desk.get(f"/lis/orders/{oid}/label").status_code, 403)
        self.assertEqual(self.login("mgr2").get(f"/lis/orders/{oid}/label").status_code, 404)

    def test_collect_screen_refuses_a_wrong_scan(self):
        a, b = self.order(), self.order(patient=2)
        dent = self.login("dent")
        self.post(dent, f"/lis/orders/{a}/collect", specimen="Blood, EDTA", scanned=self.no(b))
        self.assertEqual(L.get_order(self.conn, 1, a)["status"], "ordered")
        self.post(dent, f"/lis/orders/{a}/collect", specimen="Blood, EDTA", scanned=self.no(a))
        self.assertEqual(L.get_order(self.conn, 1, a)["status"], "collected")
