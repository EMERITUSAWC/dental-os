"""v0.94: hospital billing by tariff group (for example the NHIS G-DRG list). A clinic keeps or imports its groups, a finished visit or a
finished theatre case is charged with one group, the payer's attendance code goes on the batch CSV, and the clinic sees what is left to
charge. The groups, codes and prices here are made up: no real tariff is copied into the tests or the code."""
import io
import re

from tests import test_v87 as T87
from tests.test_v91 import xlsx
from dental_os.services import billing, ghclaims as GC, hospitalbill as HB, insurance as INS, periodlock, privacy, visits as V
from dental_os.services import theatre as T, wards as W

NOW = T87.NOW
mins, stamp = T87.mins, T87.stamp

LIST = ("code,name,applies to,price\n"
        "OPD-T1,Test outpatient group,outpatient,40\n"
        "IPD-T1,Test inpatient group,Inpatient,900.50\n"
        "DAY-T1,Test day case group,day case,300\n"
        "EM-T1,Test emergency group,A&E,120\n"
        "THR-T1,Test theatre group,theatre,1500\n")


class Svc(T87.Svc):
    def setUp(self):
        super().setUp()
        HB.import_list(self.conn, self.clinic, 1, "list.csv", LIST.encode(), keep=True)
        self.g = {r["code"]: r["code_id"] for r in HB.groups(self.conn, 1)}

    def finished(self, kind="outpatient", pid=1, at=0, left=30):
        extra = {"triage_level": 3} if kind == "emergency" else {}
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at), **extra)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(at + left))
        self.conn.commit()
        return vid

    def done_case(self, pid=1):
        vid = self.here(pid)
        cid = self.book(pid)
        self.run_to(cid, "patient_out")
        self.conn.commit()
        return cid, vid

    def balance(self, pid=1):
        return billing.totals(self.conn, 1, pid)["balance"]

    def refused(self, fn, *a, tables=("procedures", "visit_charges", "theatre_case_charges"), **kw):
        self.conn.commit()
        before = [self.count(t) for t in tables]
        with self.assertRaises(HB.HospitalBillError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([self.count(t) for t in tables], before, "a refused request must store nothing")
        return str(cm.exception)


class Groups(Svc):
    def test_the_import_makes_hidden_treatment_codes_with_what_each_applies_to(self):
        rows = {r["code"]: r for r in HB.groups(self.conn, 1)}
        self.assertEqual(set(rows), {"OPD-T1", "IPD-T1", "DAY-T1", "EM-T1", "THR-T1"})
        self.assertEqual({k: r["applies_to"] for k, r in rows.items()},
                         {"OPD-T1": "outpatient", "IPD-T1": "inpatient", "DAY-T1": "day_case", "EM-T1": "emergency", "THR-T1": "theatre"})
        self.assertEqual(rows["IPD-T1"]["fee_p"], 90050)
        code = self.conn.execute("SELECT * FROM procedure_codes WHERE code = 'OPD-T1'").fetchone()
        self.assertEqual((code["category"], code["active"]), ("Tariff group", 0))           # kept out of the dental treatment picker
        self.assertEqual([r["code"] for r in HB.groups(self.conn, 1, "theatre")], ["THR-T1"])
        self.assertEqual(HB.groups(self.conn, 2), [])

    def test_saving_one_group_adds_or_changes_it(self):
        cid = HB.save_group(self.conn, self.clinic, 1, "new-1", "  A   new group ", "day_case", "75")
        g = HB.get_group(self.conn, 1, cid)
        self.assertEqual((g["code"], g["name"], g["applies_to"], g["fee_p"]), ("NEW-1", "A new group", "day_case", 7500))
        same = HB.save_group(self.conn, self.clinic, 1, "NEW-1", "Renamed", "inpatient", "80")
        self.assertEqual(same, cid)
        g = HB.get_group(self.conn, 1, cid)
        self.assertEqual((g["name"], g["applies_to"], g["fee_p"]), ("Renamed", "inpatient", 8000))
        self.assertEqual(self.count("tariff_groups", "code_id = %d" % cid), 1)

    def test_a_payer_price_goes_in_the_payers_price_list(self):
        payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        HB.save_group(self.conn, self.clinic, 1, "OPD-T1", "Test outpatient group", "outpatient", "35", payer_id=payer)
        row = next(r for r in HB.groups(self.conn, 1, payer_id=payer) if r["code"] == "OPD-T1")
        self.assertEqual((row["fee_p"], row["payer_fee_p"]), (4000, 3500))                    # the clinic price is not touched
        self.assertEqual(INS.allowed_fee(self.conn, 1, payer, self.g["OPD-T1"], 4000), 3500)
        with self.assertRaises(HB.HospitalBillError):
            HB.save_group(self.conn, self.clinic, 1, "X1", "X", "outpatient", "1", payer_id=999)

    def test_bad_groups_are_refused(self):
        dental = self.conn.execute("SELECT code FROM procedure_codes WHERE clinic_id = 1 AND category != 'Tariff group' LIMIT 1").fetchone()[0]
        cases = [(dental, "Clash", "outpatient", "10"), ("", "No code", "outpatient", "10"), ("A B", "Space", "outpatient", "10"),
                 ("X" * 21, "Long", "outpatient", "10"), ("OK1", "", "outpatient", "10"), ("OK1", "N" * 121, "outpatient", "10"),
                 ("OK1", "Name", "maternity", "10"), ("OK1", "Name", "outpatient", "-5"), ("OK1", "Name", "outpatient", "abc"),
                 ("OK1", "Name", None, "10"), (None, "Name", "outpatient", "10")]
        for c in cases:
            self.refused(HB.save_group, self.conn, self.clinic, 1, *c, tables=("procedure_codes", "tariff_groups", "payer_fees"))

    def test_a_zero_price_is_allowed_for_a_free_group(self):
        cid = HB.save_group(self.conn, self.clinic, 1, "FREE", "Free group", "outpatient", "0")
        self.assertEqual(HB.get_group(self.conn, 1, cid)["fee_p"], 0)


class Import(Svc):
    def test_a_preview_keeps_nothing_and_counts_every_row(self):
        text = LIST.replace("OPD-T1,Test outpatient group,outpatient,40", "OPD-T1,Test outpatient group,outpatient,45")
        text += "BAD 1,Bad code,outpatient,10\nNOPRICE,No price,outpatient,\nWHO,Who knows,maternity,10\nOPD-T1,Twice,outpatient,50\n,,,\n"
        before = self.count("procedure_codes")
        res = HB.import_list(self.conn, self.clinic, 1, "list.csv", text.encode())
        self.assertEqual((res["rows"], res["new"], res["changed"], len(res["problems"])), (9, 0, 5, 4))
        self.assertEqual([p["line"] for p in res["problems"]], [7, 8, 9, 10])
        self.assertIn("twice", res["problems"][3]["text"])
        self.assertEqual(self.count("procedure_codes"), before)
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], 4000)        # the preview changed nothing
        HB.import_list(self.conn, self.clinic, 1, "list.csv", text.encode(), keep=True)
        self.assertEqual(HB.get_group(self.conn, 1, self.g["OPD-T1"])["fee_p"], 4500)
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tariff.import' ORDER BY id DESC").fetchone()[0]
        self.assertEqual(log, "0 new, 5 changed, 4 not read")

    def test_an_excel_list_and_payer_prices(self):
        payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        book = {"Tariffs": [["G-DRG", "Description", "Type", "Tariff"], ["OPD-T1", "Test outpatient group", "OPD", ("n", 33)],
                            ["NEW-X", "New theatre group", "surgery", ("n", 2000.25)]]}
        res = HB.import_list(self.conn, self.clinic, 1, "nhis.xlsx", xlsx(book), payer_id=payer, keep=True)
        self.assertEqual((res["new"], res["changed"], res["problems"]), (1, 1, []))
        rows = {r["code"]: r for r in HB.groups(self.conn, 1, payer_id=payer)}
        self.assertEqual((rows["OPD-T1"]["fee_p"], rows["OPD-T1"]["payer_fee_p"]), (4000, 3300))
        self.assertEqual((rows["NEW-X"]["fee_p"], rows["NEW-X"]["payer_fee_p"], rows["NEW-X"]["applies_to"]), (0, 200025, "theatre"))

    def test_files_without_the_four_columns_or_too_big_are_refused(self):
        for data in (b"code,name\nA,B\n", b"PK\x03\x04broken"):
            with self.assertRaises(HB.HospitalBillError):
                HB.import_list(self.conn, self.clinic, 1, "x.csv", data)
        big = "code,name,applies to,price\n" + "".join(f"C{i},N,outpatient,1\n" for i in range(5001))
        with self.assertRaises(HB.HospitalBillError):
            HB.import_list(self.conn, self.clinic, 1, "x.csv", big.encode())

    def test_the_export_reads_back_in_unchanged(self):
        out = HB.export_csv(self.conn, self.clinic)
        self.assertTrue(out.startswith("code,name,applies to,price"))
        self.assertIn("IPD-T1,Test inpatient group,inpatient,900.50", out)
        res = HB.import_list(self.conn, self.clinic, 1, "back.csv", out.encode())
        self.assertEqual((res["new"], res["changed"], res["problems"]), (0, 5, []))
        HB.save_group(self.conn, self.clinic, 1, "SUM1", "=HYPERLINK(1)", "outpatient", "1")
        self.assertIn("SUM1,'=HYPERLINK(1)", HB.export_csv(self.conn, self.clinic))


class Charging(Svc):
    def test_a_finished_visit_is_charged_once_as_finished_work(self):
        vid = self.finished("outpatient")
        before = self.balance()
        pid = HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"], dx="K04.7")
        work = self.conn.execute("SELECT * FROM procedures WHERE id = ?", (pid,)).fetchone()
        self.assertEqual((work["status"], work["fee_p"], work["done_on"], work["dx_code"], work["patient_id"]), ("done", 4000, "2026-12-08", "K04.7", 1))
        self.assertEqual(self.balance(), before + 4000)
        ch = self.conn.execute("SELECT * FROM visit_charges").fetchone()
        self.assertEqual((ch["visit_id"], ch["amount_p"], ch["code_id"]), (vid, 4000, self.g["OPD-T1"]))
        log = self.conn.execute("SELECT * FROM audit_log WHERE action = 'visit.charge'").fetchone()
        self.assertEqual((log["object_id"], log["detail"]), (vid, None))
        self.assertIn("already charged", self.refused(HB.charge_visit, self.conn, self.clinic, 1, vid, self.g["OPD-T1"]))

    def test_each_visit_type_takes_only_its_own_groups(self):
        for kind, code in (("inpatient", "IPD-T1"), ("day_case", "DAY-T1"), ("emergency", "EM-T1")):
            vid = self.finished(kind)
            self.assertIn("does not apply", self.refused(HB.charge_visit, self.conn, self.clinic, 1, vid, self.g["OPD-T1"]))
            self.assertIn("does not apply", self.refused(HB.charge_visit, self.conn, self.clinic, 1, vid, self.g["THR-T1"]))
            HB.charge_visit(self.conn, self.clinic, 1, vid, self.g[code])

    def test_only_a_finished_visit_with_a_real_group_is_charged(self):
        going = V.arrive(self.conn, self.clinic, 1, 1, "outpatient", now=NOW)
        self.assertIn("finished", self.refused(HB.charge_visit, self.conn, self.clinic, 1, going, self.g["OPD-T1"]))
        V.finish(self.conn, self.clinic, 1, going, "home", now=mins(30))
        dental = self.conn.execute("SELECT id FROM procedure_codes WHERE clinic_id = 1 AND category != 'Tariff group' LIMIT 1").fetchone()[0]
        for bad in (dental, None, "", "abc", 99999, True):
            self.refused(HB.charge_visit, self.conn, self.clinic, 1, going, bad)
        self.refused(HB.charge_visit, self.conn, self.clinic, 1, 99999, self.g["OPD-T1"])
        other = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())
        self.refused(HB.charge_visit, self.conn, other, 1, going, self.g["OPD-T1"])          # another clinic cannot charge it
        self.refused(HB.charge_visit, self.conn, self.clinic, 1, going, self.g["OPD-T1"], dx="Z99.9")   # a diagnosis not on the list

    def test_a_cancelled_visit_and_another_clinics_visit_are_never_charged(self):
        planned = V.plan(self.conn, self.clinic, 1, 1, "outpatient", stamp(mins(60)), now=NOW)
        V.cancel(self.conn, self.clinic, 1, planned, "Person rang to cancel", now=mins(10))
        self.conn.execute("UPDATE visits SET ended_at = ? WHERE id = ?", (stamp(mins(10)), planned))
        self.assertIn("finished", self.refused(HB.charge_visit, self.conn, self.clinic, 1, planned, self.g["OPD-T1"]))
        other = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())
        own = HB.save_group(self.conn, other, 1, "OPD-T1", "Their group", "outpatient", "10")
        vid = self.finished()
        self.assertIn("not found", self.refused(HB.charge_visit, self.conn, other, 1, vid, own))

    def test_an_overnight_visit_is_dated_the_day_it_ended(self):
        vid = self.finished("inpatient", left=60 * 30)
        pid = HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["IPD-T1"])
        self.assertEqual(self.conn.execute("SELECT done_on FROM procedures WHERE id = ?", (pid,)).fetchone()[0], "2026-12-09")

    def test_a_closed_period_refuses_the_charge(self):
        vid = self.finished()
        periodlock.set_lock(self.conn, self.clinic, 1, "2026-12-10", "Closed", today=NOW.date().replace(day=13))
        self.assertIn("closed", self.refused(HB.charge_visit, self.conn, self.clinic, 1, vid, self.g["OPD-T1"]).lower())

    def test_voiding_needs_a_reason_and_lets_the_visit_be_charged_again(self):
        vid = self.finished()
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        before = self.balance()
        cid = self.conn.execute("SELECT id FROM visit_charges").fetchone()[0]
        for reason in ("", "  ", "no", None, 5):
            with self.assertRaises(HB.HospitalBillError):
                HB.void_charge(self.conn, self.clinic, 1, "visit", cid, reason)
        HB.void_charge(self.conn, self.clinic, 1, "visit", cid, "Wrong group")
        self.assertEqual(self.balance(), before - 4000)
        with self.assertRaises(HB.HospitalBillError) as cm:
            HB.void_charge(self.conn, self.clinic, 1, "visit", cid, "Again please")
        self.assertEqual(str(cm.exception), "That charge is already voided.")
        with self.assertRaises(HB.HospitalBillError):
            HB.void_charge(self.conn, self.clinic, 1, "bed", cid, "Wrong kind")
        self.assertEqual(self.conn.execute("SELECT object_id FROM audit_log WHERE action = 'visit.charge_void'").fetchone()[0], vid)
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        self.assertEqual(self.count("visit_charges"), 2)

    def test_a_theatre_case_is_charged_once_the_person_has_left(self):
        vid = self.here()
        cid = self.book()
        self.run_to(cid, "sign_out")
        self.assertIn("left the theatre", self.refused(HB.charge_case, self.conn, self.clinic, 1, cid, self.g["THR-T1"]))
        self.step("patient_out", cid, 130)
        self.assertIn("does not apply", self.refused(HB.charge_case, self.conn, self.clinic, 1, cid, self.g["DAY-T1"]))
        pid = HB.charge_case(self.conn, self.clinic, 1, cid, self.g["THR-T1"])
        work = self.conn.execute("SELECT * FROM procedures WHERE id = ?", (pid,)).fetchone()
        self.assertEqual((work["fee_p"], work["done_on"]), (150000, self.case(cid)["patient_out_at"][:10]))
        self.assertIn("already", self.refused(HB.charge_case, self.conn, self.clinic, 1, cid, self.g["THR-T1"]))
        ch = self.conn.execute("SELECT id FROM theatre_case_charges").fetchone()[0]
        HB.void_charge(self.conn, self.clinic, 1, "case", ch, "Wrong group")
        self.assertEqual(self.conn.execute("SELECT object_id FROM audit_log WHERE action = 'theatre.charge_void'").fetchone()[0], cid)
        HB.charge_case(self.conn, self.clinic, 1, cid, self.g["THR-T1"])
        self.refused(HB.charge_case, self.conn, self.clinic, 1, 99999, self.g["THR-T1"])

    def test_a_price_change_later_does_not_change_a_charge(self):
        vid = self.finished()
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        HB.save_group(self.conn, self.clinic, 1, "OPD-T1", "Test outpatient group", "outpatient", "99")
        self.assertEqual(self.conn.execute("SELECT amount_p FROM visit_charges").fetchone()[0], 4000)
        self.assertEqual(self.conn.execute("SELECT p.fee_p FROM visit_charges c JOIN procedures p ON p.id = c.procedure_id").fetchone()[0], 4000)


class AttendanceCodes(Svc):
    def test_the_code_is_kept_checked_and_goes_on_the_batch_csv(self):
        vid = self.finished()
        for bad in ("ab", "x" * 41, "<script>", "a;b"):
            with self.assertRaises(HB.HospitalBillError):
                HB.set_payer_ref(self.conn, self.clinic, 1, vid, bad)
        HB.set_payer_ref(self.conn, self.clinic, 1, vid, "  OTAC-1234  ")
        self.assertEqual(V.get(self.conn, 1, vid)["payer_ref"], "OTAC-1234")
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'visit.payer_ref'").fetchone()[0], "set")
        with self.assertRaises(HB.HospitalBillError):
            HB.set_payer_ref(self.conn, self.clinic, 1, 99999, "OTAC-1")
        payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        cover = INS.add_cover(self.conn, self.clinic, 1, 1, payer, "TS-0001", "Ama Mensah", 100, None, None, None)
        proc = HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"], dx="K04.7")
        INS.create_claim(self.conn, self.clinic, 1, 1, cover, [proc])
        bid = GC.make_batch(self.conn, self.clinic, 1, payer, "2026-12")
        lines = GC.batch_csv(self.conn, self.clinic, bid).splitlines()
        self.assertTrue(lines[0].endswith(",Attendance code"))
        self.assertTrue(lines[1].endswith(",OTAC-1234"))
        self.assertIn("OPD-T1", lines[1])
        HB.set_payer_ref(self.conn, self.clinic, 1, vid, "")
        self.assertEqual(V.get(self.conn, 1, vid)["payer_ref"], "")

    def test_anonymising_clears_the_code(self):
        vid = self.finished()
        HB.set_payer_ref(self.conn, self.clinic, 1, vid, "OTAC-9999")
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.assertEqual(V.get(self.conn, 1, vid)["payer_ref"], "")


class LeftToCharge(Svc):
    def test_the_clinic_list_shows_visits_cases_and_stays_until_charged(self):
        out = self.finished("outpatient")
        cid, day_visit = self.done_case()
        wid = W.add_ward(self.conn, self.clinic, 1, "Ward A", "general")
        bed = W.add_bed(self.conn, self.clinic, 1, wid, "B1")
        stay_visit = V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=NOW)
        W.assign(self.conn, self.clinic, 1, stay_visit, bed, now=NOW)
        W.release(self.conn, self.clinic, 1, stay_visit, now=mins(600))
        u = HB.unbilled(self.conn, self.clinic)
        self.assertIn(out, [v["id"] for v in u["visits"]])
        self.assertEqual([c["id"] for c in u["cases"]], [cid])
        self.assertEqual(len(u["stays"]), 1)
        HB.charge_visit(self.conn, self.clinic, 1, out, self.g["OPD-T1"])
        HB.charge_case(self.conn, self.clinic, 1, cid, self.g["THR-T1"])
        u = HB.unbilled(self.conn, self.clinic)
        self.assertNotIn(out, [v["id"] for v in u["visits"]])
        self.assertEqual(u["cases"], [])
        self.assertEqual(HB.unbilled(self.conn, dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())),
                         {"visits": [], "cases": [], "stays": []})
        mine = HB.for_patient(self.conn, self.clinic, 1)
        self.assertEqual({m["kind"] for m in mine["made"]}, {"visit", "case"})
        self.assertTrue(all(v["charge_id"] for v in mine["visits"] if v["id"] == out))


class Pages(Svc):
    def csrf(self, c, url):
        return re.search(r'name="_csrf" value="([^"]+)"', self.page(c, url)).group(1)

    def test_manager_imports_and_clinical_staff_charge(self):
        self.conn.commit()
        mgr = self.login("mgr")
        page = self.page(mgr, "/hospital/tariffs")
        self.assertIn("Tariff groups", page)
        self.assertIn("OPD-T1", page)
        tok = self.csrf(mgr, "/hospital/tariffs")
        data = {"_csrf": tok, "file": (io.BytesIO(b"code,name,applies to,price\nNEW-P,Page group,outpatient,10\n"), "l.csv")}
        page = mgr.post("/hospital/tariffs/import", data=data, content_type="multipart/form-data").get_data(as_text=True)
        self.assertIn("Preview: nothing has been saved", page)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM procedure_codes WHERE code = 'NEW-P'").fetchone()[0], 0)
        data = {"_csrf": tok, "keep": "1", "file": (io.BytesIO(b"code,name,applies to,price\nNEW-P,Page group,outpatient,10\n"), "l.csv")}
        mgr.post("/hospital/tariffs/import", data=data, content_type="multipart/form-data")
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM procedure_codes WHERE code = 'NEW-P'").fetchone()[0], 1)
        self.assertIn("NEW-P,Page group,outpatient,10", mgr.get("/hospital/tariffs.csv").get_data(as_text=True))
        self.post(mgr, "/hospital/tariffs", {"code": "SAVE-1", "name": "Saved", "applies_to": "theatre", "price": "12"})
        self.assertIn("SAVE-1", self.page(mgr, "/hospital/tariffs"))
        vid = self.finished()
        dent = self.login("dent")
        page = self.page(dent, "/patients/1/hospital-charges")
        self.assertIn("Finished visits", page)
        self.assertIn("OPD-T1 Test outpatient group", page)
        self.post(dent, f"/visits/{vid}/charge", {"code_id": str(self.g["OPD-T1"]), "dx": ""})
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM visit_charges WHERE visit_id = ?", (vid,)).fetchone()[0], 1)
        self.post(dent, f"/visits/{vid}/payer-ref", {"payer_ref": "OTAC-55"})
        self.assertEqual(self.db().execute("SELECT payer_ref FROM visits WHERE id = ?", (vid,)).fetchone()[0], "OTAC-55")
        ch = conn.execute("SELECT id FROM visit_charges").fetchone()[0]
        self.assertEqual(self.post(dent, f"/hospital/charges/visit/{ch}/void", {"reason": "Wrong"}).status_code, 403)
        self.assertEqual(dent.get("/hospital/tariffs").status_code, 403)
        self.assertEqual(dent.get("/hospital/unbilled").status_code, 403)
        self.post(mgr, f"/hospital/charges/visit/{ch}/void", {"reason": "Wrong group"})
        self.assertEqual(self.db().execute("SELECT p.status FROM visit_charges c JOIN procedures p ON p.id = c.procedure_id").fetchone()[0], "voided")
        self.assertIn("Not yet charged", self.page(mgr, "/hospital/unbilled"))
        mgr2 = self.login("mgr2")
        self.assertEqual(mgr2.get("/patients/1/hospital-charges").status_code, 404)
        self.assertEqual(self.post(mgr2, f"/visits/{vid}/charge", {"code_id": str(self.g["OPD-T1"])}).status_code, 404)
        self.assertEqual(self.post(mgr2, f"/hospital/charges/visit/{ch}/void", {"reason": "Wrong"}).status_code, 404)
        conn.close()

    def test_a_refused_charge_shows_its_reason(self):
        vid = self.finished()
        dent = self.login("dent")
        page = self.post(dent, f"/visits/{vid}/charge", {"code_id": str(self.g["THR-T1"])}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("That group does not apply to this kind of visit or case.", page)


class Tightened(Svc):
    """0.97: gaps found by breaking the 0.94 code on purpose (limits at their exact edge, audit lines, who may use each page, and a refused
    charge that must leave nothing behind). Each test names the break it was written for."""

    def csrf(self, c, url):
        return re.search(r'name="_csrf" value="([^"]+)"', self.page(c, url)).group(1)

    def upload(self, c, url, text=b"code,name,applies to,price\nUP-1,Upload group,outpatient,10\n", keep=False, tok=None):
        data = {"_csrf": tok, "file": (io.BytesIO(text), "l.csv")}
        if keep:
            data["keep"] = "1"
        return c.post(url, data=data, content_type="multipart/form-data")

    def test_a_name_of_exactly_120_characters_is_fine_and_121_is_not(self):
        cid = HB.save_group(self.conn, self.clinic, 1, "LONG1", "N" * 120, "outpatient", "1")
        self.assertEqual(len(HB.get_group(self.conn, 1, cid)["name"]), 120)
        self.assertIn("120", self.refused(HB.save_group, self.conn, self.clinic, 1, "LONG2", "N" * 121, "outpatient", "1",
                                          tables=("procedure_codes", "tariff_groups")))

    def test_a_list_may_hold_exactly_the_most_rows_and_not_one_more(self):
        from unittest import mock
        head = "code,name,applies to,price\n"
        with mock.patch.object(HB, "MAX_ROWS", 3):
            ok = HB.import_list(self.conn, self.clinic, 1, "x.csv", (head + "A1,N,outpatient,1\nA2,N,outpatient,1\nA3,N,outpatient,1\n").encode())
            self.assertEqual((ok["rows"], ok["new"]), (3, 3))
            with self.assertRaises(HB.HospitalBillError):
                HB.import_list(self.conn, self.clinic, 1, "x.csv", (head + "A1,N,outpatient,1\nA2,N,outpatient,1\nA3,N,outpatient,1\nA4,N,outpatient,1\n").encode())

    def test_a_voiding_reason_of_three_letters_is_enough(self):
        vid = self.finished()
        HB.charge_visit(self.conn, self.clinic, 1, vid, self.g["OPD-T1"])
        ch = self.conn.execute("SELECT id FROM visit_charges").fetchone()[0]
        HB.void_charge(self.conn, self.clinic, 1, "visit", ch, " abc ")
        self.assertEqual(self.conn.execute("SELECT p.status FROM visit_charges c JOIN procedures p ON p.id = c.procedure_id").fetchone()[0], "voided")

    def test_saving_a_group_and_charging_a_case_are_written_to_the_audit_trail_in_codes(self):
        cid = HB.save_group(self.conn, self.clinic, 1, "AUD-1", "Audit group", "outpatient", "5")
        HB.save_group(self.conn, self.clinic, 1, "AUD-1", "Audit group", "outpatient", "6")
        rows = self.conn.execute("SELECT object_type, object_id, detail FROM audit_log WHERE action = 'tariff.save' ORDER BY id").fetchall()
        self.assertEqual([(r["object_type"], r["object_id"], r["detail"]) for r in rows], [("procedure_code", cid, "new"), ("procedure_code", cid, "changed")])
        case, _ = self.done_case()
        HB.charge_case(self.conn, self.clinic, 1, case, self.g["THR-T1"])
        row = self.conn.execute("SELECT object_type, object_id, detail FROM audit_log WHERE action = 'theatre.charge'").fetchone()
        self.assertEqual((row["object_type"], row["object_id"], row["detail"]), ("theatre_case", case, None))

    def test_an_unexpected_failure_part_way_through_an_import_keeps_nothing(self):
        from unittest import mock
        real = HB._price
        calls = []

        def boom(text, clinic):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("disk")
            return real(text, clinic)
        before = self.count("procedure_codes")
        with mock.patch.object(HB, "_price", boom), self.assertRaises(RuntimeError):
            HB.import_list(self.conn, self.clinic, 1, "x.csv", b"code,name,applies to,price\nR1,One,outpatient,1\nR2,Two,outpatient,1\n", keep=True)
        self.assertEqual(self.count("procedure_codes"), before)

    def test_only_a_manager_may_change_or_download_the_tariff_list(self):
        self.conn.commit()
        before = self.count("procedure_codes")
        for who in ("dent", "desk"):
            c = self.login(who)
            tok = self.csrf(c, "/")
            self.assertEqual(self.post(c, "/hospital/tariffs", {"code": "NOPE", "name": "No", "applies_to": "outpatient", "price": "1"}).status_code, 403, who)
            self.assertEqual(self.upload(c, "/hospital/tariffs/import", keep=True, tok=tok).status_code, 403, who)
            self.assertEqual(c.get("/hospital/tariffs.csv").status_code, 403, who)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM procedure_codes").fetchone()[0], before)

    def test_front_desk_cannot_open_or_use_the_hospital_charges(self):
        vid = self.finished()
        case, _ = self.done_case()
        self.conn.commit()
        desk = self.login("desk")
        self.assertEqual(desk.get("/patients/1/hospital-charges").status_code, 403)
        self.assertEqual(self.post(desk, f"/visits/{vid}/charge", {"code_id": str(self.g["OPD-T1"])}).status_code, 403)
        self.assertEqual(self.post(desk, f"/visits/{vid}/payer-ref", {"payer_ref": "OTAC-77"}).status_code, 403)
        self.assertEqual(self.post(desk, f"/theatre/cases/{case}/charge", {"code_id": str(self.g["THR-T1"])}).status_code, 403)
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM visit_charges").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM theatre_case_charges").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT payer_ref FROM visits WHERE id = ?", (vid,)).fetchone()[0], "")
        conn.close()

    def test_a_theatre_case_is_charged_from_the_page_and_a_missing_or_foreign_case_is_not_found(self):
        case, _ = self.done_case()
        self.conn.commit()
        dent = self.login("dent")
        r = self.post(dent, f"/theatre/cases/{case}/charge", {"code_id": str(self.g["THR-T1"])})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/patients/1/hospital-charges"))
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM theatre_case_charges WHERE case_id = ?", (case,)).fetchone()[0], 1)
        conn.close()
        self.assertEqual(self.post(dent, "/theatre/cases/99999/charge", {"code_id": str(self.g["THR-T1"])}).status_code, 404)
        self.assertEqual(self.post(self.login("mgr2"), f"/theatre/cases/{case}/charge", {"code_id": str(self.g["THR-T1"])}).status_code, 404)

    def test_an_import_without_a_file_says_so_and_a_preview_does_not_claim_to_have_saved(self):
        self.conn.commit()
        mgr = self.login("mgr")
        tok = self.csrf(mgr, "/hospital/tariffs")
        r = mgr.post("/hospital/tariffs/import", data={"_csrf": tok}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        self.assertIn("Choose a file first.", self.page(mgr, "/hospital/tariffs"))
        preview = self.upload(mgr, "/hospital/tariffs/import", tok=tok).get_data(as_text=True)
        self.assertNotIn("Tariff list imported.", preview)
        kept = self.upload(mgr, "/hospital/tariffs/import", keep=True, tok=tok).get_data(as_text=True)
        self.assertIn("Tariff list imported.", kept)

    def test_a_charge_refused_after_the_work_was_made_leaves_nothing_on_the_account(self):
        vid = self.finished()
        self.conn.commit()
        dent = self.login("dent")
        conn = self.db()
        before = (conn.execute("SELECT COUNT(*) FROM procedures").fetchone()[0], conn.execute("SELECT COUNT(*) FROM visit_charges").fetchone()[0])
        page = self.post(dent, f"/visits/{vid}/charge", {"code_id": str(self.g["OPD-T1"]), "dx": "Z99.9"}, follow_redirects=True).get_data(as_text=True)
        self.assertNotIn("The visit is charged to the account.", page)
        conn2 = self.db()
        self.assertEqual((conn2.execute("SELECT COUNT(*) FROM procedures").fetchone()[0], conn2.execute("SELECT COUNT(*) FROM visit_charges").fetchone()[0]), before)
        conn.close()
        conn2.close()
