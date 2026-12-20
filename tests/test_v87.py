"""0.86: the controlled drugs register: balance and witnesses, weekly checks, discrepancies, destruction, access and the export."""
import sqlite3

from dental_os.services import cdregister as CD, pharm as PH, pharmrecall as RC, prescriptions as RX, stock as ST

from tests.test_v17 import Care


class Vault(Care):
    """Clinic 1 with a controlled drug (diazepam) linked to a stock item holding 50 tablets."""

    def setUp(self):
        super().setUp()
        self.cl = self.clinic()
        self.mgr, self.dent, self.asst = self.user("mgr"), self.user("dent"), self.user("asst")
        self.drug = RX.save_drug(self.conn, self.cl, 1, None, "Diazepam", "5 mg", "tablet", "1 tablet at night", 3, "6 tablets", "other", True, None)
        self.item = ST.save_item(self.conn, self.cl, 1, None, "Diazepam 5 mg tablets", "DZP", "tablets", "Medicines", None, 10, 100, 0, None)
        RC.receive(self.conn, self.cl, 1, self.item, 50, "DZP-1", expires_on="2028-01-31")
        PH.link(self.conn, self.cl, 1, self.drug, self.item)
        self.conn.commit()

    def dispense(self, qty=2, witness=None, patient=1):
        rx = RX.create(self.conn, self.cl, self.dent, patient, 1, [{"drug_id": self.drug}])
        return PH.dispense(self.conn, self.cl, self.asst, RX.items(self.conn, rx)[0]["id"], qty, witness_id=witness or self.dent["id"])


class Register(Vault):
    def test_a_controlled_drug_appears_and_an_ordinary_one_does_not(self):
        ordinary = ST.save_item(self.conn, self.cl, 1, None, "Gauze", None, "each", "General", None, 0, 0, 0, None)
        self.assertEqual([r["item"]["id"] for r in CD.items(self.conn, self.cl)], [self.item])
        with self.assertRaises(CD.CdError):
            CD.check(self.conn, self.cl, self.dent, ordinary, 0, self.asst["id"])

    def test_the_register_has_a_running_balance_the_patient_and_the_witness(self):
        self.dispense(2)
        rows = CD.register(self.conn, 1, self.item)
        self.assertEqual([r["balance"] for r in rows], [50, 48])
        self.assertEqual(rows[1]["witness"], self.dent["display_name"])
        self.assertTrue(rows[1]["patient"])
        self.assertFalse(rows[1]["flag"])

    def test_stock_waste_made_outside_the_register_is_shown_and_flagged(self):
        ST.move(self.conn, self.cl, self.asst["id"], self.item, "waste", 3, note="Dropped")
        row = CD.register(self.conn, 1, self.item)[-1]
        self.assertEqual(row["balance"], 47)
        self.assertTrue(row["flag"])
        self.assertEqual(CD.items(self.conn, self.cl)[0]["unwitnessed"], 1)


class Checks(Vault):
    def test_a_matching_check_is_recorded_without_a_note(self):
        CD.check(self.conn, self.cl, self.asst, self.item, 50, self.dent["id"])
        self.assertFalse(CD.items(self.conn, self.cl)[0]["due"])
        self.assertEqual(CD.discrepancies(self.conn, 1), [])

    def test_the_witness_must_be_another_active_clinical_member_of_this_clinic(self):
        for wid in (None, self.asst["id"], self.user("desk")["id"], self.user("mgr2")["id"]):
            with self.assertRaises(CD.CdError):
                CD.check(self.conn, self.cl, self.asst, self.item, 50, wid)

    def test_a_count_that_does_not_match_needs_a_note_and_stays_open_until_a_manager_closes_it(self):
        with self.assertRaises(CD.CdError):
            CD.check(self.conn, self.cl, self.asst, self.item, 48, self.dent["id"])
        cid = CD.check(self.conn, self.cl, self.asst, self.item, 48, self.dent["id"], "Two tablets cannot be found")
        self.assertEqual(len(CD.discrepancies(self.conn, 1)), 1)
        self.assertEqual(CD.attention(self.conn, self.cl)["cd_discrepancies"], 1)
        with self.assertRaises(CD.CdError):
            CD.resolve(self.conn, self.cl, self.dent, cid, "Looked again")
        with self.assertRaises(CD.CdError):
            CD.resolve(self.conn, self.cl, self.mgr, cid, " ")
        CD.resolve(self.conn, self.cl, self.mgr, cid, "Recount done, stock written off", adjust=True)
        self.assertEqual(CD.discrepancies(self.conn, 1), [])
        self.assertEqual(ST.level(self.conn, 1, self.item), 48)
        with self.assertRaises(CD.CdError):
            CD.resolve(self.conn, self.cl, self.mgr, cid, "Again")

    def test_closing_without_correcting_leaves_the_ledger_alone(self):
        cid = CD.check(self.conn, self.cl, self.asst, self.item, 49, self.dent["id"], "Miscounted earlier")
        CD.resolve(self.conn, self.cl, self.mgr, cid, "Recounted, was a slip")
        self.assertEqual(ST.level(self.conn, 1, self.item), 50)

    def test_a_check_is_due_when_never_done(self):
        self.assertTrue(CD.items(self.conn, self.cl)[0]["due"])
        self.assertEqual(CD.attention(self.conn, self.cl)["cd_due"], 1)

    def test_a_check_is_overdue_after_a_week(self):
        CD.check(self.conn, self.cl, self.asst, self.item, 50, self.dent["id"])
        self.conn.execute("UPDATE cd_checks SET checked_at = '2000-01-01 09:00'") if False else None
        from datetime import timedelta
        later = CD._today(self.cl) + timedelta(days=CD.CHECK_EVERY_DAYS)
        self.assertTrue(CD.items(self.conn, self.cl, today=later)[0]["due"])


class Destruction(Vault):
    def test_a_witnessed_destruction_takes_stock_out_and_is_not_flagged(self):
        CD.destroy(self.conn, self.cl, self.asst, self.item, 5, "Expired", self.dent["id"])
        row = CD.register(self.conn, 1, self.item)[-1]
        self.assertEqual((row["balance"], row["witness"], row["flag"]), (45, self.dent["display_name"], False))

    def test_a_destruction_needs_a_reason_a_witness_and_enough_stock(self):
        for args in ((5, "", self.dent["id"]), (5, "Expired", None), (5, "Expired", self.asst["id"]), (500, "Expired", self.dent["id"]), (0, "Expired", self.dent["id"])):
            with self.assertRaises(CD.CdError):
                CD.destroy(self.conn, self.cl, self.asst, self.item, *args)
        self.assertEqual(ST.level(self.conn, 1, self.item), 50)


class Locked(Vault):
    def test_checks_destructions_and_resolutions_cannot_be_changed_or_deleted(self):
        cid = CD.check(self.conn, self.cl, self.asst, self.item, 49, self.dent["id"], "x")
        CD.destroy(self.conn, self.cl, self.asst, self.item, 1, "Broken", self.dent["id"])
        CD.resolve(self.conn, self.cl, self.mgr, cid, "ok")
        for tbl in ("cd_checks", "cd_destructions", "cd_resolutions"):
            for sql in (f"DELETE FROM {tbl}", f"UPDATE {tbl} SET clinic_id = clinic_id"):
                with self.assertRaises(sqlite3.DatabaseError):
                    self.conn.execute(sql)


class Export(Vault):
    def test_spreadsheet_formulas_in_notes_are_made_safe(self):
        ST.move(self.conn, self.cl, self.asst["id"], self.item, "waste", 1, note="=HYPERLINK(\"http://x\")")
        rows = CD.csv_rows(self.conn, 1, self.item)
        self.assertEqual(rows[0][0], "Date")
        self.assertTrue(rows[-1][7].startswith("'="))
        self.assertEqual(rows[-1][2], -1)


class Web(Vault):
    def setUp(self):
        super().setUp()
        self.did = self.dispense(2)
        self.chk = CD.check(self.conn, self.cl, self.asst, self.item, 47, self.dent["id"], "One is missing")
        self.conn.commit()

    def routes(self):
        i = self.item
        return [("GET", "/pharmacy/controlled"), ("GET", f"/pharmacy/controlled/{i}"), ("GET", f"/pharmacy/controlled/{i}.csv"),
                ("POST", f"/pharmacy/controlled/{i}/check"), ("POST", f"/pharmacy/controlled/{i}/destroy"),
                ("POST", f"/pharmacy/controlled/{i}/resolve/{self.chk}")]

    def hit(self, c, method, url, csrf=True, **data):
        if method == "GET":
            return c.get(url)
        if csrf:
            data["_csrf"] = self.tok(c)
        return c.post(url, data=data)

    def counts(self):
        q = lambda t: self.conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
        return tuple(q(t) for t in ("cd_checks", "cd_destructions", "cd_resolutions", "stock_moves"))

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

    def test_only_a_manager_can_close_a_discrepancy(self):
        c = self.login("dent")
        self.assertEqual(self.hit(c, "POST", f"/pharmacy/controlled/{self.item}/resolve/{self.chk}", note="ok").status_code, 403)
        self.assertEqual(len(CD.discrepancies(self.conn, 1)), 1)

    def test_another_clinic_finds_nothing(self):
        c = self.login("mgr2")
        before = self.counts()
        for method, url in self.routes():
            if str(self.item) in url:
                self.assertEqual(self.hit(c, method, url).status_code, 404, url)
        self.assertEqual(before, self.counts())
        self.assertNotIn("Diazepam", c.get("/pharmacy/controlled").get_data(as_text=True))

    def test_a_drug_that_is_not_controlled_is_not_found(self):
        ordinary = ST.save_item(self.conn, self.cl, 1, None, "Gauze", None, "each", "General", None, 0, 0, 0, None)
        self.conn.commit()
        self.assertEqual(self.login("mgr").get(f"/pharmacy/controlled/{ordinary}").status_code, 404)

    def test_posts_without_the_form_token_change_nothing(self):
        c = self.login("mgr")
        before = self.counts()
        for method, url in self.routes():
            if method == "POST":
                self.assertIn(self.hit(c, method, url, csrf=False).status_code, (400, 403), url)
        self.assertEqual(before, self.counts())

    def test_the_register_page_and_export_show_the_entries(self):
        c = self.login("mgr")
        page = c.get(f"/pharmacy/controlled/{self.item}").get_data(as_text=True)
        self.assertIn("One is missing", page)
        self.assertIn("Open discrepancy", page)
        r = c.get(f"/pharmacy/controlled/{self.item}.csv")
        self.assertEqual(r.mimetype, "text/csv")
        self.assertIn("no-store", r.headers["Cache-Control"])

    def test_a_manager_checks_and_closes_through_the_screens(self):
        c = self.login("mgr")
        self.hit(c, "POST", f"/pharmacy/controlled/{self.item}/check", counted="48", witness_id=str(self.dent["id"]), note="")
        self.assertEqual(self.counts()[0], 2)
        self.hit(c, "POST", f"/pharmacy/controlled/{self.item}/resolve/{self.chk}", note="Written off", adjust="1")
        self.assertEqual(CD.discrepancies(self.conn, 1), [])
        self.assertEqual(ST.level(self.conn, 1, self.item), 47)

    def test_the_pharmacy_home_shows_controlled_attention(self):
        self.assertIn("Controlled drug discrepancies open", self.login("mgr").get("/pharmacy").get_data(as_text=True))
