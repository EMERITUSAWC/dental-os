"""v0.81: reagent lots and calibration for the lab: expiry and failed calibration hold results, and each result records the lot used."""
import re
import sqlite3
from datetime import timedelta

from tests.test_v17 import Care
from dental_os.services import lis as L, lisreagent as R
from dental_os.services.timeutil import now_local


class Base81(Care):
    def setUp(self):
        super().setUp()
        self.cl = self.clinic()
        self.today = now_local(self.cl["timezone"]).date()
        self.hb = L.save_test(self.conn, self.cl, 1, "hb", "Haemoglobin", "g/dL", "12", "16", "7", "20")
        self.wbc = L.save_test(self.conn, self.cl, 1, "wbc", "White cells", "10^9/L", "4", "11", "2", "30")
        self.conn.commit()

    def day(self, n):
        return (self.today + timedelta(days=n)).isoformat()

    def reagent(self, test=None, lot="LOT1", expires=365, name="Hb reagent"):
        rid = R.add_reagent(self.conn, self.cl, 1, test or self.hb, name, lot, self.day(expires))
        self.conn.commit()
        return rid

    def expired(self, lot="OLD", test=None, days_ago=1, name="Hb reagent"):
        """A lot that has already expired (add_reagent refuses these, so write the row directly)."""
        cur = self.conn.execute("INSERT INTO lis_reagents(clinic_id, test_id, name, lot, expires_on, added_at, added_by) VALUES (1,?,?,?,?,?,1)",
                                (test or self.hb, name, lot, self.day(-days_ago), "2026-01-01 00:00"))
        self.conn.commit()
        return cur.lastrowid

    def item(self, test=None, patient=1):
        oid = L.place_order(self.conn, self.cl, 2, patient, [test or self.hb])
        L.collect(self.conn, self.cl, 3, oid, "Blood, EDTA")
        self.conn.commit()
        return oid, L.items(self.conn, 1, oid)[0]["id"]


class ReagentTests(Base81):
    def test_a_reagent_needs_a_test_lot_and_a_future_or_today_expiry(self):
        for args in ((self.hb, "n", "", self.day(30)), (self.hb, "", "L1", self.day(30)), (999, "n", "L1", self.day(30)),
                     (self.hb, "n", "L1", "not-a-date"), (self.hb, "n", "L1", self.day(-1))):
            with self.assertRaises(R.ReagentError):
                R.add_reagent(self.conn, self.cl, 1, *args)

    def test_the_same_lot_cannot_be_added_twice_for_a_test(self):
        self.reagent(lot="L1")
        with self.assertRaises(R.ReagentError):
            self.reagent(lot="l1")

    def test_a_test_from_another_clinic_is_refused(self):
        clinic2 = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())
        with self.assertRaises(R.ReagentError):
            R.add_reagent(self.conn, clinic2, 5, self.hb, "n", "L1", self.day(30))

    def test_retiring_needs_a_reason_and_happens_once(self):
        rid = self.reagent()
        with self.assertRaises(R.ReagentError):
            R.retire(self.conn, self.cl, 1, rid, "")
        R.retire(self.conn, self.cl, 1, rid, "Contaminated")
        with self.assertRaises(R.ReagentError):
            R.retire(self.conn, self.cl, 1, rid, "again")

    def test_list_shows_state_expired_soon_or_ok(self):
        self.expired(lot="A", days_ago=3)
        self.reagent(lot="B", expires=10)
        self.reagent(lot="C", expires=200)
        states = {r["lot"]: r["state"] for r in R.reagents(self.conn, self.cl)}
        self.assertEqual(states, {"A": "expired", "B": "soon", "C": "ok"})


class HoldTests(Base81):
    def test_a_test_with_no_reagent_or_calibration_records_is_never_held(self):
        oid, item = self.item()
        L.record_result(self.conn, self.cl, 3, item, "13")

    def test_results_are_held_when_every_lot_is_expired_or_retired(self):
        self.expired()
        oid, item = self.item()
        with self.assertRaises(L.LisError) as ctx:
            L.record_result(self.conn, self.cl, 3, item, "13")
        self.assertIn("reagent", str(ctx.exception).lower())

    def test_one_good_lot_is_enough(self):
        self.expired(lot="OLD")
        self.reagent(lot="NEW", expires=90)
        oid, item = self.item()
        L.record_result(self.conn, self.cl, 3, item, "13")

    def test_the_result_records_the_lot_used_earliest_expiry_first(self):
        self.reagent(lot="LATE", expires=300)
        soon = self.reagent(lot="SOON", expires=20)
        oid, item = self.item()
        L.record_result(self.conn, self.cl, 3, item, "13")
        self.conn.commit()
        used = R.lots_for_order(self.conn, 1, oid)
        self.assertEqual([(u["name"], u["lot"]) for u in used], [("Haemoglobin", "SOON")])
        self.assertEqual(used[0]["reagent_id"], soon)

    def test_a_failed_calibration_holds_until_a_pass(self):
        cid = R.record_calibration(self.conn, self.cl, 3, self.hb, "fail", None, "Drift")
        self.conn.commit()
        oid, item = self.item()
        with self.assertRaises(L.LisError) as ctx:
            L.record_result(self.conn, self.cl, 3, item, "13")
        self.assertIn("calibration", str(ctx.exception).lower())
        R.record_calibration(self.conn, self.cl, 3, self.hb, "pass", None, "Re-run")
        self.conn.commit()
        L.record_result(self.conn, self.cl, 3, item, "13")

    def test_an_overdue_calibration_holds(self):
        with self.assertRaises(R.ReagentError):      # a past due date cannot be entered...
            R.record_calibration(self.conn, self.cl, 3, self.hb, "pass", self.day(-1), "")
        self.conn.execute("INSERT INTO lis_calibrations(clinic_id, test_id, done_at, done_by, outcome, next_due) VALUES (1,?,?,3,'pass',?)",
                          (self.hb, "2026-01-01 00:00", self.day(-1)))      # ...but a due date can pass with time
        self.conn.commit()
        oid, item = self.item()
        with self.assertRaises(L.LisError):
            L.record_result(self.conn, self.cl, 3, item, "13")

    def test_a_future_due_date_does_not_hold(self):
        R.record_calibration(self.conn, self.cl, 3, self.hb, "pass", self.day(30), "")
        self.conn.commit()
        oid, item = self.item()
        L.record_result(self.conn, self.cl, 3, item, "13")

    def test_other_tests_are_not_held_by_this_tests_problem(self):
        R.record_calibration(self.conn, self.cl, 3, self.hb, "fail", None, "")
        self.conn.commit()
        oid, item = self.item(self.wbc)
        L.record_result(self.conn, self.cl, 3, item, "7")

    def test_attention_counts_expired_soon_and_calibration_trouble(self):
        self.expired(lot="A", days_ago=2)
        self.reagent(lot="B", expires=10, name="Other")
        R.record_calibration(self.conn, self.cl, 3, self.wbc, "fail", None, "")
        self.conn.commit()
        att = L.attention(self.conn, 1)
        self.assertEqual((att["reagent_expired"], att["reagent_soon"], att["calibration_bad"]), (1, 1, 1))


class LockTests(Base81):
    def test_records_are_append_only(self):
        rid = self.reagent()
        R.record_calibration(self.conn, self.cl, 3, self.hb, "pass", None, "")
        oid, item = self.item()
        L.record_result(self.conn, self.cl, 3, item, "13")
        self.conn.commit()
        for sql in ("DELETE FROM lis_reagents", "UPDATE lis_reagents SET lot = 'X'", "UPDATE lis_calibrations SET outcome = 'fail'",
                    "DELETE FROM lis_calibrations", "UPDATE lis_result_lots SET reagent_id = 999", "DELETE FROM lis_result_lots"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()


class ScreenTests81(Base81):
    def tok(self, c):
        return re.search(r'name="_csrf" value="([^"]+)"', c.get("/lis/reagents").get_data(as_text=True)).group(1)

    def test_manager_adds_retires_and_records_calibration(self):
        c = self.login("mgr")
        r = c.post("/lis/reagents", data={"_csrf": self.tok(c), "action": "add", "test_id": self.hb, "name": "Hb reagent", "lot": "L9", "expires_on": self.day(60)})
        self.assertEqual(r.status_code, 302)
        page = c.get("/lis/reagents").get_data(as_text=True)
        self.assertIn("L9", page)
        rid = R.reagents(self.conn, self.cl)[0]["id"]
        r = c.post(f"/lis/reagents/{rid}/retire", data={"_csrf": self.tok(c), "reason": "Spilled"})
        self.assertEqual(r.status_code, 302)
        r = c.post("/lis/calibrations", data={"_csrf": self.tok(c), "test_id": self.hb, "outcome": "pass", "next_due": self.day(30), "note": "ok"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("pass", c.get("/lis/reagents").get_data(as_text=True).lower())

    def test_assistants_and_other_clinics(self):
        self.assertEqual(self.login("asst").get("/lis/reagents").status_code, 403)
        c = self.login("mgr2")
        rid = self.reagent()
        self.assertEqual(c.post(f"/lis/reagents/{rid}/retire", data={"_csrf": self.tok(c), "reason": "x"}).status_code, 404)

    def test_order_page_names_the_lot_used(self):
        self.reagent(lot="ZED77")
        oid, item = self.item()
        L.record_result(self.conn, self.cl, 3, item, "13")
        self.conn.commit()
        self.assertIn("ZED77", self.login("dent").get(f"/lis/orders/{oid}").get_data(as_text=True))
