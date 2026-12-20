"""v0.80: import analyser result files (CSV): preview first, apply only what is safe, never overwrite, never guess."""
import re

from tests.test_v17 import Care
from dental_os.services import instrument as IM, lis as L, lisqc as Q


class ImportBase(Care):
    def setUp(self):
        super().setUp()
        self.cl = self.clinic()
        self.hb = L.save_test(self.conn, self.cl, 1, "hb", "Haemoglobin", "g/dL", "12", "16", "7", "20")
        self.wbc = L.save_test(self.conn, self.cl, 1, "wbc", "White cells", "10^9/L", "4", "11", "2", "30")
        self.conn.commit()

    def order(self, patient=1, tests=None, collect=True):
        oid = L.place_order(self.conn, self.cl, 2, patient, tests or [self.hb, self.wbc])
        if collect:
            L.collect(self.conn, self.cl, 3, oid, "Blood, EDTA")
        self.conn.commit()
        return oid, L.get_order(self.conn, 1, oid)["order_no"]

    def csv(self, *rows, header="sample_id,test_code,value"):
        return header + "\n" + "\n".join(rows) + "\n"

    def values(self, oid):
        return {r["name"]: r["result_value"] for r in L.items(self.conn, 1, oid)}


class ParseAndPreviewTests(ImportBase):
    def test_a_good_file_previews_every_row_as_ready(self):
        oid, no = self.order()
        pv = IM.preview(self.conn, self.cl, self.csv(f"{no},HB,13.5", f"{no},WBC,7"))
        self.assertEqual([r["state"] for r in pv["rows"]], ["ready", "ready"])
        self.assertEqual(pv["ready"], 2)
        self.assertEqual(self.values(oid), {"Haemoglobin": None, "White cells": None})   # a preview changes nothing

    def test_header_names_and_case_are_forgiving(self):
        oid, no = self.order()
        pv = IM.preview(self.conn, self.cl, "Barcode;Test;Result\n" + f"{no.lower()};hb;13\n")
        self.assertEqual(pv["rows"][0]["state"], "ready")

    def test_a_file_without_the_needed_columns_is_refused(self):
        with self.assertRaises(IM.ImportError_):
            IM.preview(self.conn, self.cl, "a,b\n1,2\n")

    def test_an_empty_or_huge_file_is_refused(self):
        with self.assertRaises(IM.ImportError_):
            IM.preview(self.conn, self.cl, "")
        with self.assertRaises(IM.ImportError_):
            IM.preview(self.conn, self.cl, "sample_id,test_code,value\n" + "x,HB,1\n" * 6000)

    def test_each_unsafe_row_is_skipped_with_its_reason(self):
        oid, no = self.order(tests=[self.hb])
        other, no2 = self.order(collect=False)
        pv = IM.preview(self.conn, self.cl, self.csv(f"NOPE,HB,13", f"{no},ZZZ,5", f"{no},WBC,7", f"{no},HB,abc", f"{no2},HB,13"))
        states = [r["state"] for r in pv["rows"]]
        self.assertEqual(states, ["unknown_sample", "unknown_test", "not_on_order", "bad_value", "not_collected"])
        self.assertEqual(pv["ready"], 0)

    def test_a_value_already_on_file_is_never_overwritten(self):
        oid, no = self.order(tests=[self.hb])
        item = L.items(self.conn, 1, oid)[0]["id"]
        L.record_result(self.conn, self.cl, 3, item, "12.5")
        self.conn.commit()
        pv = IM.preview(self.conn, self.cl, self.csv(f"{no},HB,14"))
        self.assertEqual(pv["rows"][0]["state"], "already_resulted")

    def test_the_same_test_twice_in_one_file_is_flagged(self):
        oid, no = self.order(tests=[self.hb])
        pv = IM.preview(self.conn, self.cl, self.csv(f"{no},HB,13", f"{no},HB,14"))
        self.assertEqual([r["state"] for r in pv["rows"]], ["ready", "duplicate"])

    def test_another_clinics_orders_are_unknown(self):
        oid, no = self.order()
        clinic2 = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())
        pv = IM.preview(self.conn, clinic2, self.csv(f"{no},HB,13"))
        self.assertEqual(pv["rows"][0]["state"], "unknown_sample")

    def test_a_failed_qc_holds_the_row(self):
        oid, no = self.order(tests=[self.hb])
        tid = Q.save_target(self.conn, self.cl, 1, self.hb, "normal", "L1", "13", "0.5")
        Q.record_run(self.conn, self.cl, 3, tid, "15")   # four SD away: rejected
        self.conn.commit()
        pv = IM.preview(self.conn, self.cl, self.csv(f"{no},HB,13"))
        self.assertEqual(pv["rows"][0]["state"], "qc_held")

    def test_formula_text_in_a_cell_is_just_text(self):
        pv = IM.preview(self.conn, self.cl, self.csv("=CMD(),HB,13"))
        self.assertEqual(pv["rows"][0]["state"], "unknown_sample")


class ApplyTests(ImportBase):
    def test_apply_records_only_the_ready_rows_and_logs_the_import(self):
        oid, no = self.order()
        text = self.csv(f"{no},HB,13.5", f"{no},WBC,7", "NOPE,HB,1")
        res = IM.apply(self.conn, self.cl, 3, "run1.csv", text)
        self.conn.commit()
        self.assertEqual((res["applied"], res["skipped"]), (2, 1))
        self.assertEqual(self.values(oid), {"Haemoglobin": "13.5", "White cells": "7"})
        self.assertEqual(L.get_order(self.conn, 1, oid)["status"], "resulted")
        row = IM.recent(self.conn, 1)[0]
        self.assertEqual((row["filename"], row["applied"], row["skipped"]), ("run1.csv", 2, 1))

    def test_applying_the_same_file_twice_changes_nothing_the_second_time(self):
        oid, no = self.order(tests=[self.hb])
        text = self.csv(f"{no},HB,13")
        IM.apply(self.conn, self.cl, 3, "a.csv", text)
        again = IM.apply(self.conn, self.cl, 3, "a.csv", text)
        self.assertEqual(again["applied"], 0)
        self.assertEqual(self.values(oid), {"Haemoglobin": "13"})

    def test_the_import_log_cannot_be_edited_or_deleted(self):
        import sqlite3
        oid, no = self.order(tests=[self.hb])
        IM.apply(self.conn, self.cl, 3, "a.csv", self.csv(f"{no},HB,13"))
        self.conn.commit()
        for sql in ("UPDATE lis_imports SET applied = 99", "DELETE FROM lis_imports"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.conn.execute(sql)
            self.conn.rollback()


class ScreenTests(ImportBase):
    def tok(self, c):
        return re.search(r'name="_csrf" value="([^"]+)"', c.get("/lis/import").get_data(as_text=True)).group(1)

    def test_manager_sees_preview_then_applies(self):
        oid, no = self.order(tests=[self.hb])
        c = self.login("dent")
        r = c.post("/lis/import", data={"_csrf": self.tok(c), "action": "preview", "filename": "x.csv", "text": self.csv(f"{no},HB,13")})
        self.assertEqual(r.status_code, 200)
        self.assertIn("ready", r.get_data(as_text=True).lower())
        self.assertEqual(self.values(oid), {"Haemoglobin": None})
        r = c.post("/lis/import", data={"_csrf": self.tok(c), "action": "apply", "filename": "x.csv", "text": self.csv(f"{no},HB,13")})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.values(oid), {"Haemoglobin": "13"})

    def test_an_assistant_cannot_import_and_a_visitor_is_sent_to_login(self):
        c = self.login("asst")
        self.assertEqual(c.get("/lis/import").status_code, 403)
        self.assertIn(self.app.test_client().get("/lis/import").status_code, (302, 401))

    def test_a_csv_upload_file_is_read(self):
        import io
        oid, no = self.order(tests=[self.hb])
        c = self.login("dent")
        data = {"_csrf": self.tok(c), "action": "preview", "file": (io.BytesIO(self.csv(f"{no},HB,13").encode()), "up.csv")}
        r = c.post("/lis/import", data=data, content_type="multipart/form-data")
        self.assertIn("up.csv", r.get_data(as_text=True))
