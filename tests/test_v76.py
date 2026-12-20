"""v0.76: the laboratory module: test catalogue, orders, specimens, results with reference-range flags, release, corrections."""
from tests.test_v04 import Base
from dental_os.services import lis as L


class LisServiceTests(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone())
        self.clinic2 = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())

    def tearDown(self):
        self.conn.close()

    def hb(self):
        have = self.conn.execute("SELECT id FROM lis_tests WHERE clinic_id = 1 AND code = 'HB'").fetchone()
        if have:
            return have["id"]
        tid = L.save_test(self.conn, self.clinic, 1, "hb", "Haemoglobin", "g/dL", "12", "16", "7", "20")
        self.conn.commit()
        return tid

    def order(self, *tests, patient=1):
        oid = L.place_order(self.conn, self.clinic, 2, patient, list(tests) or [self.hb()])
        self.conn.commit()
        return oid

    def items(self, oid):
        return [dict(r) for r in self.conn.execute("SELECT * FROM lis_order_items WHERE order_id = ? ORDER BY id", (oid,))]

    def resulted(self, value="14"):
        oid = self.order()
        L.collect(self.conn, self.clinic, 3, oid, "Blood, EDTA tube")
        L.record_result(self.conn, self.clinic, 3, self.items(oid)[0]["id"], value)
        self.conn.commit()
        return oid

    # ---- catalogue
    def test_a_test_needs_a_clean_code_and_a_name(self):
        for code, name in (("", "x"), ("bad code!", "x"), ("OK", "")):
            with self.assertRaises(L.LisError):
                L.save_test(self.conn, self.clinic, 1, code, name, "", "", "", "", "")

    def test_codes_are_upper_case_and_unique_in_a_clinic_but_not_across_clinics(self):
        L.save_test(self.conn, self.clinic, 1, "hb", "Haemoglobin", "g/dL", "12", "16", "", "")
        with self.assertRaises(L.LisError):
            L.save_test(self.conn, self.clinic, 1, "HB", "Again", "", "", "", "", "")
        L.save_test(self.conn, self.clinic2, 5, "HB", "Haemoglobin", "g/dL", "12", "16", "", "")
        self.assertEqual(L.tests(self.conn, 1)[0]["code"], "HB")

    def test_a_range_must_make_sense(self):
        for lo, hi, cl, ch in (("16", "12", "", ""), ("x", "12", "", ""), ("12", "16", "13", ""), ("12", "16", "", "15")):
            with self.assertRaises(L.LisError, msg=(lo, hi, cl, ch)):
                L.save_test(self.conn, self.clinic, 1, "T1", "Test", "u", lo, hi, cl, ch)

    def test_clinic_two_cannot_edit_clinic_ones_test(self):
        tid = self.hb()
        with self.assertRaises(L.LisError):
            L.save_test(self.conn, self.clinic2, 5, "HB", "Hijack", "", "", "", "", "", tid=tid)
        self.assertEqual(self.conn.execute("SELECT name FROM lis_tests WHERE id = ?", (tid,)).fetchone()["name"], "Haemoglobin")

    # ---- orders
    def test_an_order_needs_tests_and_a_patient_of_this_clinic(self):
        tid = self.hb()
        with self.assertRaises(L.LisError):
            L.place_order(self.conn, self.clinic, 2, 1, [])
        with self.assertRaises(L.LisError):
            L.place_order(self.conn, self.clinic, 2, 3, [tid])           # patient 3 belongs to clinic two
        with self.assertRaises(L.LisError):
            L.place_order(self.conn, self.clinic, 2, 999, [tid])

    def test_an_order_cannot_use_another_clinics_or_a_switched_off_test(self):
        t2 = L.save_test(self.conn, self.clinic2, 5, "HB", "Haemoglobin", "g/dL", "12", "16", "", "")
        with self.assertRaises(L.LisError):
            L.place_order(self.conn, self.clinic, 2, 1, [t2])
        tid = self.hb()
        L.save_test(self.conn, self.clinic, 1, "HB", "Haemoglobin", "g/dL", "12", "16", "7", "20", tid=tid, active=False)
        with self.assertRaises(L.LisError):
            L.place_order(self.conn, self.clinic, 2, 1, [tid])

    def test_order_numbers_run_per_clinic(self):
        tid = self.hb()
        a, b = self.order(tid), self.order(tid)
        t2 = L.save_test(self.conn, self.clinic2, 5, "HB", "Haemoglobin", "g/dL", "12", "16", "", "")
        c = L.place_order(self.conn, self.clinic2, 5, 3, [t2])
        self.conn.commit()
        no = lambda i: self.conn.execute("SELECT order_no FROM lis_orders WHERE id = ?", (i,)).fetchone()["order_no"]
        self.assertEqual((no(a), no(b), no(c)), ("L-000001", "L-000002", "L-000001"))

    def test_the_same_test_twice_in_one_order_is_one_line(self):
        tid = self.hb()
        oid = self.order(tid, tid)
        self.assertEqual(len(self.items(oid)), 1)

    # ---- specimen and results
    def test_no_result_before_the_specimen_is_collected(self):
        oid = self.order()
        with self.assertRaises(L.LisError):
            L.record_result(self.conn, self.clinic, 3, self.items(oid)[0]["id"], "14")

    def test_collecting_needs_a_specimen_and_happens_once(self):
        oid = self.order()
        with self.assertRaises(L.LisError):
            L.collect(self.conn, self.clinic, 3, oid, "  ")
        L.collect(self.conn, self.clinic, 3, oid, "Blood")
        with self.assertRaises(L.LisError):
            L.collect(self.conn, self.clinic, 3, oid, "Blood")

    def test_flags_follow_the_reference_and_critical_ranges(self):
        cases = [("14", "normal"), ("12", "normal"), ("16", "normal"), ("11.9", "low"), ("16.1", "high"),
                 ("6.9", "critical_low"), ("7", "low"), ("20", "high"), ("20.1", "critical_high")]
        for value, flag in cases:
            oid = self.resulted(value)
            self.assertEqual(self.items(oid)[0]["flag"], flag, value)

    def test_a_decimal_comma_is_read_as_a_decimal(self):
        oid = self.resulted("11,5")
        self.assertEqual(self.items(oid)[0]["flag"], "low")
        self.assertEqual(self.items(oid)[0]["result_value"], "11.5")

    def test_a_numeric_test_refuses_words_and_absurd_numbers(self):
        for bad in ("high", "", "1e999", "nan", "inf", "-5"):
            oid = self.order()
            L.collect(self.conn, self.clinic, 3, oid, "Blood")
            with self.assertRaises(L.LisError, msg=bad):
                L.record_result(self.conn, self.clinic, 3, self.items(oid)[0]["id"], bad)

    def test_a_test_with_no_range_takes_text(self):
        tid = L.save_test(self.conn, self.clinic, 1, "MP", "Malaria parasite", "", "", "", "", "")
        oid = L.place_order(self.conn, self.clinic, 2, 1, [tid])
        L.collect(self.conn, self.clinic, 3, oid, "Blood film")
        L.record_result(self.conn, self.clinic, 3, self.items(oid)[0]["id"], "Not seen")
        self.assertEqual(self.items(oid)[0]["flag"], "text")

    def test_order_becomes_resulted_only_when_every_line_has_a_result(self):
        t1 = self.hb()
        t2 = L.save_test(self.conn, self.clinic, 1, "WBC", "White cells", "x10^9/L", "4", "11", "", "")
        oid = self.order(t1, t2)
        L.collect(self.conn, self.clinic, 3, oid, "Blood")
        i1, i2 = [i["id"] for i in self.items(oid)]
        L.record_result(self.conn, self.clinic, 3, i1, "14")
        self.assertEqual(L.get_order(self.conn, 1, oid)["status"], "collected")
        L.record_result(self.conn, self.clinic, 3, i2, "6")
        self.assertEqual(L.get_order(self.conn, 1, oid)["status"], "resulted")

    def test_a_result_cannot_be_overwritten_before_release_without_the_flag_following(self):
        oid = self.resulted("14")
        L.record_result(self.conn, self.clinic, 3, self.items(oid)[0]["id"], "5")
        self.assertEqual(self.items(oid)[0]["flag"], "critical_low")

    # ---- release
    def test_release_needs_every_result(self):
        oid = self.order()
        L.collect(self.conn, self.clinic, 3, oid, "Blood")
        with self.assertRaises(L.LisError):
            L.release(self.conn, self.clinic, 2, oid)

    def test_released_results_are_locked(self):
        oid = self.resulted("14")
        L.release(self.conn, self.clinic, 2, oid)
        iid = self.items(oid)[0]["id"]
        with self.assertRaises(L.LisError):
            L.record_result(self.conn, self.clinic, 3, iid, "15")
        with self.assertRaises(L.LisError):
            L.cancel(self.conn, self.clinic, 2, oid, "mistake")
        with self.assertRaises(L.LisError):
            L.release(self.conn, self.clinic, 2, oid)
        self.assertEqual(self.items(oid)[0]["result_value"], "14")

    def test_a_correction_keeps_the_original_and_shows_the_new_value(self):
        oid = self.resulted("14")
        L.release(self.conn, self.clinic, 2, oid)
        iid = self.items(oid)[0]["id"]
        with self.assertRaises(L.LisError):
            L.correct_result(self.conn, self.clinic, 2, iid, "9", "")
        L.correct_result(self.conn, self.clinic, 2, iid, "9", "Transcription error")
        self.assertEqual(self.items(oid)[0]["result_value"], "14")
        eff = L.effective(self.conn, 1, oid)[0]
        self.assertEqual((eff["value"], eff["flag"], eff["corrected"]), ("9", "low", True))

    def test_a_correction_before_release_is_refused(self):
        oid = self.resulted("14")
        with self.assertRaises(L.LisError):
            L.correct_result(self.conn, self.clinic, 2, self.items(oid)[0]["id"], "9", "why")

    # ---- cancel
    def test_cancel_needs_a_reason_and_stops_results(self):
        oid = self.order()
        with self.assertRaises(L.LisError):
            L.cancel(self.conn, self.clinic, 2, oid, " ")
        L.cancel(self.conn, self.clinic, 2, oid, "Ordered by mistake")
        with self.assertRaises(L.LisError):
            L.collect(self.conn, self.clinic, 3, oid, "Blood")
        self.assertEqual(L.get_order(self.conn, 1, oid)["status"], "cancelled")

    # ---- clinic separation and the log
    def test_another_clinic_cannot_touch_the_order(self):
        oid = self.resulted("14")
        self.assertIsNone(L.get_order(self.conn, 2, oid))
        for fn in (lambda: L.collect(self.conn, self.clinic2, 5, oid, "x"),
                   lambda: L.release(self.conn, self.clinic2, 5, oid),
                   lambda: L.cancel(self.conn, self.clinic2, 5, oid, "x"),
                   lambda: L.record_result(self.conn, self.clinic2, 5, self.items(oid)[0]["id"], "1")):
            with self.assertRaises(L.LisError):
                fn()

    def test_every_step_is_in_the_activity_log(self):
        oid = self.resulted("14")
        L.release(self.conn, self.clinic, 2, oid)
        self.conn.commit()
        actions = {r["action"] for r in self.conn.execute("SELECT action FROM audit_log WHERE clinic_id = 1")}
        self.assertTrue({"lis.test", "lis.order", "lis.collect", "lis.result", "lis.release"} <= actions, actions)

    def test_critical_results_are_counted_until_released(self):
        oid = self.resulted("5")
        self.assertEqual(L.attention(self.conn, 1)["critical"], 1)
        L.release(self.conn, self.clinic, 2, oid)
        self.assertEqual(L.attention(self.conn, 1)["critical"], 0)


class LisScreenTests(Base):
    def setUp(self):
        super().setUp()
        self.mgr = self.login("mgr")

    def post(self, c, url, **data):
        data["_csrf"] = self.tok(c)
        return c.post(url, data=data, follow_redirects=True)

    def test_whole_flow_through_the_screens(self):
        r = self.post(self.mgr, "/lis/catalogue", code="hb", name="Haemoglobin", unit="g/dL", ref_low="12", ref_high="16",
                      crit_low="7", crit_high="20")
        self.assertIn("Haemoglobin", r.get_data(as_text=True))
        r = self.mgr.get("/lis/orders/new?pid=1")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Haemoglobin", r.get_data(as_text=True))
        r = self.post(self.mgr, "/lis/orders/new", pid="1", test_id="1")
        page = r.get_data(as_text=True)
        self.assertIn("L-000001", page)
        r = self.post(self.mgr, "/lis/orders/1/collect", specimen="Blood, EDTA")
        self.assertIn("Blood, EDTA", r.get_data(as_text=True))
        r = self.post(self.mgr, "/lis/items/1/result", value="5")
        page = r.get_data(as_text=True)
        self.assertIn("critical", page.lower())
        r = self.post(self.mgr, "/lis/orders/1/release")
        self.assertIn("Released", r.get_data(as_text=True))
        self.assertEqual(self.mgr.get("/lis").status_code, 200)
        self.assertIn("L-000001", self.mgr.get("/patients/1/lab-results").get_data(as_text=True))

    def test_front_desk_cannot_see_lab_pages_and_other_clinic_gets_404(self):
        desk = self.login("desk")
        for url in ("/lis", "/lis/catalogue", "/lis/orders/new?pid=1", "/patients/1/lab-results"):
            self.assertEqual(desk.get(url).status_code, 403, url)
        self.post(self.mgr, "/lis/catalogue", code="hb", name="Haemoglobin", unit="g/dL", ref_low="12", ref_high="16")
        self.post(self.mgr, "/lis/orders/new", pid="1", test_id="1")
        m2 = self.login("mgr2")
        self.assertEqual(m2.get("/lis/orders/1").status_code, 404)
        self.assertEqual(m2.get("/patients/1/lab-results").status_code, 404)

    def test_assistants_can_record_but_only_dentists_and_managers_release(self):
        self.post(self.mgr, "/lis/catalogue", code="hb", name="Haemoglobin", unit="g/dL", ref_low="12", ref_high="16")
        self.post(self.mgr, "/lis/orders/new", pid="1", test_id="1")
        asst = self.login("asst")
        self.post(asst, "/lis/orders/1/collect", specimen="Blood")
        self.post(asst, "/lis/items/1/result", value="14")
        self.assertEqual(asst.post("/lis/orders/1/release", data={"_csrf": self.tok(asst)}).status_code, 403)
        dent = self.login("dent")
        self.assertIn("Released", self.post(dent, "/lis/orders/1/release").get_data(as_text=True))

    def test_only_managers_edit_the_catalogue(self):
        dent = self.login("dent")
        self.assertEqual(dent.post("/lis/catalogue", data={"_csrf": self.tok(dent), "code": "X", "name": "X"}).status_code, 403)

    def test_a_form_without_the_token_is_refused(self):
        r = self.mgr.post("/lis/catalogue", data={"code": "hb", "name": "x"})
        self.assertIn(r.status_code, (400, 403))


class LisLockTests(Base):
    def test_the_database_itself_refuses_to_change_a_released_result(self):
        import sqlite3
        db = self.db()
        clinic = dict(db.execute("SELECT * FROM clinics WHERE id = 1").fetchone())
        tid = L.save_test(db, clinic, 1, "HB", "Haemoglobin", "g/dL", "12", "16", "7", "20")
        oid = L.place_order(db, clinic, 2, 1, [tid])
        L.collect(db, clinic, 3, oid, "Blood")
        iid = db.execute("SELECT id FROM lis_order_items WHERE order_id = ?", (oid,)).fetchone()["id"]
        L.record_result(db, clinic, 3, iid, "14")
        L.release(db, clinic, 2, oid)
        db.commit()
        for sql in ("UPDATE lis_order_items SET result_value = '99' WHERE id = %d" % iid, "DELETE FROM lis_order_items WHERE id = %d" % iid):
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute(sql)
        L.correct_result(db, clinic, 2, iid, "9", "Typing error")
        db.commit()
        for sql in ("UPDATE lis_corrections SET value = '1'", "DELETE FROM lis_corrections"):
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute(sql)
