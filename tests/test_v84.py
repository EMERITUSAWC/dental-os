"""v0.84: lab orders and results. A manager keeps a list of tests (name, specimen, unit, optional low and high limits, price). A clinician
orders a test for a person. Taking the specimen puts the price on the account. Someone enters the result, and a number outside the limits
is flagged low or high. A different person checks it before it is final. A manager can correct a result, and the old value is kept.
The rules are tested on their own (service level) and then through the pages."""
import unittest

from tests.test_v04 import Base
from dental_os.services import billing, labtests as LT, money, periodlock


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def price(self, text):
        return money.parse_money(text, self.clinic["currency"])

    def balance(self, pid=1):
        return billing.totals(self.conn, 1, pid)["balance"]

    def mk(self, code="HB", name="Haemoglobin", specimen="blood", unit="g/dL", low="12", high="16", price="20", clinic=None):
        clinic = clinic or self.clinic
        return LT.save_test(self.conn, clinic, 1, None, code, name, specimen, unit, low, high, price)

    def default_test(self):
        row = self.conn.execute("SELECT id FROM lab_tests WHERE clinic_id = 1 AND code = 'HB'").fetchone()
        return row[0] if row else self.mk()

    def order(self, tid=None, pid=1, priority="routine", user="dent"):
        tid = tid or self.default_test()
        return LT.place(self.conn, self.clinic, self.user(user), pid, tid, priority)

    def collected(self, **kw):
        oid = self.order(**kw)
        LT.collect(self.conn, self.clinic, self.user("asst"), oid)
        return oid

    def resulted(self, value="14", **kw):
        oid = self.collected(**kw)
        LT.enter(self.conn, self.clinic, self.user("dent"), oid, value)
        return oid

    def verified(self, value="14", **kw):
        oid = self.resulted(value, **kw)
        LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
        return oid

    def row(self, oid):
        return self.conn.execute("SELECT * FROM lab_orders WHERE id = ?", (oid,)).fetchone()

    def refused(self, fn, *a, tables=("lab_orders", "lab_tests", "lab_result_changes", "procedures"), **kw):
        before = {t: self.count(t) for t in tables}
        snap = self.conn.execute("SELECT * FROM lab_orders ORDER BY id").fetchall()
        snap = [tuple(r) for r in snap]
        with self.assertRaises(LT.LabError) as cm:
            fn(*a, **kw)
        self.assertEqual({t: self.count(t) for t in tables}, before, "a refused request must store nothing")
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM lab_orders ORDER BY id").fetchall()], snap,
                         "a refused request must change nothing")
        return str(cm.exception)


class Catalogue(Svc):
    def test_a_test_is_kept_with_its_code_specimen_limits_and_price(self):
        tid = self.mk(code="  hb ", price="20.5")
        t = LT.get_test(self.conn, 1, tid)
        self.assertEqual((t["code"], t["name"], t["specimen"], t["unit"], t["ref_low"], t["ref_high"], t["price_p"], t["active"]),
                         ("HB", "Haemoglobin", "blood", "g/dL", "12", "16", self.price("20.5"), 1))

    def test_limits_are_optional(self):
        tid = self.mk(code="MPS", name="Malaria film", specimen="blood", unit="", low="", high="", price="0")
        t = LT.get_test(self.conn, 1, tid)
        self.assertEqual((t["ref_low"], t["ref_high"], t["price_p"]), (None, None, 0))

    def test_one_limit_alone_is_allowed(self):
        tid = self.mk(code="CRP", name="C-reactive protein", low="", high="5")
        t = LT.get_test(self.conn, 1, tid)
        self.assertEqual((t["ref_low"], t["ref_high"]), (None, "5"))

    def test_editing_a_test_keeps_one_row_and_changes_it(self):
        tid = self.mk()
        LT.save_test(self.conn, self.clinic, 1, tid, "HB", "Haemoglobin (Hb)", "blood", "g/dL", "11", "15", "25")
        self.assertEqual(self.count("lab_tests"), 1)
        t = LT.get_test(self.conn, 1, tid)
        self.assertEqual((t["name"], t["ref_low"], t["price_p"]), ("Haemoglobin (Hb)", "11", self.price("25")))

    def test_a_code_cannot_be_used_twice_even_in_another_case(self):
        self.mk()
        self.assertEqual(self.refused(LT.save_test, self.conn, self.clinic, 1, None, "hb", "Other", "blood", "", "", "", "0"),
                         "That code is already used.")

    def test_two_clinics_can_use_the_same_code(self):
        self.mk()
        self.mk(clinic=self.other)
        self.assertEqual(self.count("lab_tests"), 2)

    def test_a_bad_test_is_refused_with_its_reason(self):
        for args, msg in (((None, "", "Name", "blood", "", "", "", "0"), "Enter a short code for the test."),
                          ((None, "X" * 21, "Name", "blood", "", "", "", "0"), "Enter a short code for the test."),
                          ((None, "A", "", "blood", "", "", "", "0"), "Enter the test name."),
                          ((None, "A", "N" * 81, "blood", "", "", "", "0"), "Enter the test name."),
                          ((None, "A", "Name", "tooth", "", "", "", "0"), "Pick a specimen type."),
                          ((None, "A", "Name", "blood", "u" * 21, "", "", "0"), "The unit is too long."),
                          ((None, "A", "Name", "blood", "", "abc", "", "0"), "Limits must be numbers, and the low limit cannot be above the high one."),
                          ((None, "A", "Name", "blood", "", "9", "3", "0"), "Limits must be numbers, and the low limit cannot be above the high one."),
                          ((None, "A", "Name", "blood", "", "", "", "-1"), None),
                          ((None, "A", "Name", "blood", "", "", "", "free"), None)):
            got = self.refused(LT.save_test, self.conn, self.clinic, 1, *args)
            if msg:
                self.assertEqual(got, msg, args)

    def test_equal_limits_are_allowed(self):
        tid = self.mk(code="EQ", low="5", high="5")
        self.assertEqual(LT.get_test(self.conn, 1, tid)["ref_low"], "5")

    def test_a_test_of_another_clinic_cannot_be_edited(self):
        theirs = self.mk(clinic=self.other)
        self.assertEqual(self.refused(LT.save_test, self.conn, self.clinic, 1, theirs, "ZZ", "Name", "blood", "", "", "", "0"),
                         "Pick a test from the clinic's list.")

    def test_a_switched_off_test_is_not_offered_but_still_listed_for_the_set_up(self):
        a, b = self.mk(code="A", name="Alpha"), self.mk(code="B", name="Beta")
        LT.save_test(self.conn, self.clinic, 1, b, "B", "Beta", "blood", "", "", "", "0", active=False)
        self.assertEqual([t["id"] for t in LT.tests(self.conn, 1, active_only=True)], [a])
        self.assertEqual([t["id"] for t in LT.tests(self.conn, 1)], [a, b])

    def test_the_list_is_in_name_order_and_never_another_clinics(self):
        self.mk(code="B", name="Beta")
        self.mk(code="A", name="Alpha")
        self.mk(code="Z", name="Zeta", clinic=self.other)
        self.assertEqual([t["name"] for t in LT.tests(self.conn, 1)], ["Alpha", "Beta"])


class Flags(unittest.TestCase):
    def test_a_number_inside_the_limits_is_normal(self):
        self.assertEqual(LT.flag("12", "16", "14"), "N")
        self.assertEqual(LT.flag("12", "16", "12"), "N")
        self.assertEqual(LT.flag("12", "16", "16"), "N")

    def test_below_the_low_limit_is_low_and_above_the_high_limit_is_high(self):
        self.assertEqual(LT.flag("12", "16", "11.9"), "L")
        self.assertEqual(LT.flag("12", "16", "16.1"), "H")

    def test_decimals_compare_as_numbers_not_as_text(self):
        self.assertEqual(LT.flag("12", "16", "9"), "L")
        self.assertEqual(LT.flag("2.5", "10", "10.0"), "N")
        self.assertEqual(LT.flag("2.5", "10", "100"), "H")

    def test_one_limit_alone_only_flags_that_side(self):
        self.assertEqual(LT.flag(None, "5", "6"), "H")
        self.assertEqual(LT.flag(None, "5", "-100"), "N")
        self.assertEqual(LT.flag("5", None, "4"), "L")
        self.assertEqual(LT.flag("5", None, "500"), "N")

    def test_no_limits_means_no_flag(self):
        self.assertIsNone(LT.flag(None, None, "Positive"))

    def test_limits_with_a_value_that_is_not_a_number_is_refused(self):
        for bad in ("high", "1,5", "NaN", "Infinity", "1e5", "--1", ""):
            with self.assertRaises(LT.LabError, msg=bad):
                LT.flag("12", "16", bad)


class Ordering(Svc):
    def test_an_order_starts_at_ordered_with_the_name_priority_and_who_ordered(self):
        tid = self.mk()
        oid = LT.place(self.conn, self.clinic, self.user("dent"), 1, tid, "urgent")
        r = self.row(oid)
        self.assertEqual((r["status"], r["priority"], r["patient_id"], r["test_id"], r["test_name"], r["ordered_by"], r["clinic_id"]),
                         ("ordered", "urgent", 1, tid, "Haemoglobin", self.user("dent")["id"], 1))
        self.assertEqual(self.balance(), 0)

    def test_the_priority_defaults_to_routine_and_only_two_are_allowed(self):
        tid = self.mk()
        self.assertEqual(self.row(LT.place(self.conn, self.clinic, self.user("dent"), 1, tid))["priority"], "routine")
        self.assertEqual(self.refused(LT.place, self.conn, self.clinic, self.user("dent"), 1, tid, "whenever"), "Pick routine or urgent.")

    def test_a_switched_off_or_unknown_test_cannot_be_ordered(self):
        tid = self.mk()
        LT.save_test(self.conn, self.clinic, 1, tid, "HB", "Haemoglobin", "blood", "", "", "", "0", active=False)
        self.assertEqual(self.refused(LT.place, self.conn, self.clinic, self.user("dent"), 1, tid), "Pick a test from the clinic's list.")
        self.assertEqual(self.refused(LT.place, self.conn, self.clinic, self.user("dent"), 1, 99999), "Pick a test from the clinic's list.")
        self.assertEqual(self.refused(LT.place, self.conn, self.clinic, self.user("dent"), 1, None), "Pick a test from the clinic's list.")

    def test_a_test_of_another_clinic_cannot_be_ordered(self):
        theirs = self.mk(clinic=self.other)
        self.assertEqual(self.refused(LT.place, self.conn, self.clinic, self.user("dent"), 1, theirs), "Pick a test from the clinic's list.")

    def test_a_person_of_another_clinic_or_unknown_cannot_have_an_order(self):
        tid = self.mk()
        for pid in (3, 99999, None):
            self.assertEqual(self.refused(LT.place, self.conn, self.clinic, self.user("dent"), pid, tid), "That person was not found.")

    def test_the_same_test_cannot_wait_twice_for_one_person(self):
        tid = self.mk()
        oid = self.order(tid)
        self.assertEqual(self.refused(LT.place, self.conn, self.clinic, self.user("dent"), 1, tid), "That test is already waiting for this person.")
        LT.collect(self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.refused(LT.place, self.conn, self.clinic, self.user("dent"), 1, tid), "That test is already waiting for this person.")

    def test_the_same_test_can_be_ordered_for_someone_else_or_after_the_first_has_a_result(self):
        tid = self.mk()
        self.resulted(tid=tid)
        self.order(tid)                       # first one has a result, so a new one is fine
        self.order(tid, pid=2)                # a different person
        self.assertEqual(self.count("lab_orders"), 3)

    def test_a_cancelled_order_does_not_block_a_new_one(self):
        tid = self.mk()
        oid = self.order(tid)
        LT.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.order(tid)
        self.assertEqual(self.count("lab_orders"), 2)


class Collecting(Svc):
    def test_collecting_puts_the_price_on_the_account_as_finished_work(self):
        oid = self.order(self.mk(price="20"))
        LT.collect(self.conn, self.clinic, self.user("asst"), oid)
        r = self.row(oid)
        self.assertEqual((r["status"], r["price_p"], r["collected_by"]), ("collected", self.price("20"), self.user("asst")["id"]))
        self.assertEqual(self.balance(), self.price("20"))
        work = self.conn.execute("SELECT * FROM procedures WHERE id = ?", (r["procedure_id"],)).fetchone()
        self.assertEqual((work["status"], work["fee_p"], work["patient_id"], work["clinic_id"]), ("done", self.price("20"), 1, 1))

    def test_a_free_test_is_collected_without_a_charge(self):
        oid = self.order(self.mk(price="0"))
        LT.collect(self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.balance(), 0)
        self.assertEqual(self.count("procedures"), 0)
        self.assertIsNone(self.row(oid)["procedure_id"])

    def test_the_price_is_copied_so_a_later_price_change_changes_nothing(self):
        tid = self.mk(price="20")
        oid = self.order(tid)
        LT.save_test(self.conn, self.clinic, 1, tid, "HB", "Haemoglobin", "blood", "g/dL", "12", "16", "99")
        LT.collect(self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.balance(), self.price("99"))        # price is taken when the specimen is taken, not when ordered
        oid2 = self.order(self.mk(code="B2", name="Other", price="10"), pid=2)
        LT.collect(self.conn, self.clinic, self.user("asst"), oid2)
        self.conn.execute("UPDATE lab_tests SET price_p = 5000 WHERE code = 'B2'")
        self.assertEqual(self.row(oid2)["price_p"], self.price("10"))
        self.assertEqual(self.balance(2), self.price("10"))

    def test_the_charge_goes_to_the_right_person(self):
        oid = self.order(self.mk(price="20"), pid=2)
        LT.collect(self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.balance(2), self.price("20"))
        self.assertEqual(self.balance(1), 0)

    def test_an_order_can_only_be_collected_once(self):
        oid = self.collected()
        self.assertEqual(self.refused(LT.collect, self.conn, self.clinic, self.user("asst"), oid), "That test has already been collected or is closed.")
        self.assertEqual(self.count("procedures"), 1)

    def test_a_cancelled_order_cannot_be_collected(self):
        oid = self.order()
        LT.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.assertEqual(self.refused(LT.collect, self.conn, self.clinic, self.user("asst"), oid), "That test has already been collected or is closed.")

    def test_an_order_of_another_clinic_or_unknown_is_not_found(self):
        oid = self.order()
        self.assertEqual(self.refused(LT.collect, self.conn, self.other, self.user("mgr2"), oid), "That order was not found.")
        self.assertEqual(self.refused(LT.collect, self.conn, self.clinic, self.user("asst"), 99999), "That order was not found.")
        self.assertEqual(self.refused(LT.collect, self.conn, self.clinic, self.user("asst"), None), "That order was not found.")

    def test_a_closed_accounting_period_refuses_a_priced_collection_and_stores_nothing(self):
        oid = self.order(self.mk(price="20"))
        today = LT._today(self.clinic).isoformat()
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to, created_by) VALUES (1, ?, 1)", (today,))
        msg = self.refused(LT.collect, self.conn, self.clinic, self.user("asst"), oid)
        self.assertIn("books are closed", msg)
        self.assertEqual(self.row(oid)["status"], "ordered")

    def test_a_closed_period_does_not_stop_a_free_test(self):
        oid = self.order(self.mk(price="0"))
        today = LT._today(self.clinic).isoformat()
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to, created_by) VALUES (1, ?, 1)", (today,))
        LT.collect(self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.row(oid)["status"], "collected")

    def test_the_lab_code_is_not_offered_in_the_dental_pick_lists(self):
        self.collected()
        row = self.conn.execute("SELECT active, category FROM procedure_codes WHERE clinic_id = 1 AND code = 'LABTEST'").fetchone()
        self.assertEqual((row["active"], row["category"]), (0, "Laboratory"))


class Results(Svc):
    def test_entering_a_result_flags_it_and_moves_the_order_on(self):
        oid = self.collected()
        LT.enter(self.conn, self.clinic, self.user("dent"), oid, "9")
        r = self.row(oid)
        self.assertEqual((r["status"], r["result_value"], r["flag"], r["result_by"], r["ref_low"], r["ref_high"], r["result_unit"]),
                         ("resulted", "9", "L", self.user("dent")["id"], "12", "16", "g/dL"))

    def test_high_and_normal_results_are_flagged_too(self):
        tid = self.mk()
        a = self.collected(tid=tid)
        LT.enter(self.conn, self.clinic, self.user("dent"), a, "17.5")
        self.assertEqual(self.row(a)["flag"], "H")
        b = self.collected(tid=tid, pid=2)
        LT.enter(self.conn, self.clinic, self.user("dent"), b, "14")
        self.assertEqual(self.row(b)["flag"], "N")

    def test_a_test_with_no_limits_takes_free_text_and_has_no_flag(self):
        oid = self.collected(tid=self.mk(code="MPS", name="Malaria film", unit="", low="", high="", price="0"))
        LT.enter(self.conn, self.clinic, self.user("dent"), oid, "No parasites seen")
        r = self.row(oid)
        self.assertEqual((r["result_value"], r["flag"]), ("No parasites seen", None))

    def test_the_limits_in_force_are_copied_so_a_later_change_does_not_move_the_flag(self):
        tid = self.mk()
        oid = self.collected(tid=tid)
        LT.enter(self.conn, self.clinic, self.user("dent"), oid, "11")
        LT.save_test(self.conn, self.clinic, 1, tid, "HB", "Haemoglobin", "blood", "g/dL", "5", "8", "20")
        r = self.row(oid)
        self.assertEqual((r["flag"], r["ref_low"], r["ref_high"]), ("L", "12", "16"))

    def test_a_result_must_wait_for_the_specimen(self):
        oid = self.order()
        self.assertEqual(self.refused(LT.enter, self.conn, self.clinic, self.user("dent"), oid, "14"),
                         "The specimen must be collected before a result is entered.")

    def test_a_result_cannot_be_entered_twice(self):
        oid = self.resulted()
        self.assertEqual(self.refused(LT.enter, self.conn, self.clinic, self.user("dent"), oid, "15"),
                         "The specimen must be collected before a result is entered.")
        self.assertEqual(self.row(oid)["result_value"], "14")

    def test_a_bad_result_is_refused_and_the_order_stays_collected(self):
        oid = self.collected()
        for value, msg in (("", "Enter the result."), ("   ", "Enter the result."), (None, "Enter the result."),
                           ("x" * 41, "The result is too long."),
                           ("high", "This test has limits, so the result must be a number."),
                           ("1,5", "This test has limits, so the result must be a number.")):
            self.assertEqual(self.refused(LT.enter, self.conn, self.clinic, self.user("dent"), oid, value), msg, value)
        self.assertEqual(self.row(oid)["status"], "collected")

    def test_an_order_of_another_clinic_is_not_found_for_a_result(self):
        oid = self.collected()
        self.assertEqual(self.refused(LT.enter, self.conn, self.other, self.user("mgr2"), oid, "14"), "That order was not found.")


class Checking(Svc):
    def test_a_different_person_checks_the_result_and_it_becomes_final(self):
        oid = self.resulted()
        LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
        r = self.row(oid)
        self.assertEqual((r["status"], r["verified_by"]), ("verified", self.user("mgr")["id"]))
        self.assertTrue(r["verified_at"])

    def test_the_person_who_entered_the_result_cannot_check_it(self):
        oid = self.resulted()
        self.assertEqual(self.refused(LT.verify, self.conn, self.clinic, self.user("dent"), oid), "A different person must check the result.")
        self.assertEqual(self.row(oid)["status"], "resulted")

    def test_a_manager_who_entered_the_result_cannot_check_it_either(self):
        oid = self.collected()
        LT.enter(self.conn, self.clinic, self.user("mgr"), oid, "14")
        self.assertEqual(self.refused(LT.verify, self.conn, self.clinic, self.user("mgr"), oid), "A different person must check the result.")

    def test_there_must_be_a_result_to_check_and_it_is_checked_once(self):
        oid = self.collected()
        self.assertEqual(self.refused(LT.verify, self.conn, self.clinic, self.user("mgr"), oid), "There is no result waiting to be checked.")
        LT.enter(self.conn, self.clinic, self.user("dent"), oid, "14")
        LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
        self.assertEqual(self.refused(LT.verify, self.conn, self.clinic, self.user("asst"), oid), "There is no result waiting to be checked.")
        self.assertEqual(self.row(oid)["verified_by"], self.user("mgr")["id"])

    def test_an_order_of_another_clinic_is_not_found_for_a_check(self):
        oid = self.resulted()
        self.assertEqual(self.refused(LT.verify, self.conn, self.other, self.user("mgr2"), oid), "That order was not found.")


class Correcting(Svc):
    def test_a_manager_corrects_a_checked_result_and_the_old_value_is_kept(self):
        oid = self.verified("14")
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "9", "Wrong patient tube")
        r = self.row(oid)
        self.assertEqual((r["status"], r["result_value"], r["flag"]), ("verified", "9", "L"))
        ch = LT.changes(self.conn, 1, oid)
        self.assertEqual([(c["old_value"], c["old_flag"], c["new_value"], c["new_flag"], c["reason"], c["changed_by"]) for c in ch],
                         [("14", "N", "9", "L", "Wrong patient tube", self.user("mgr")["id"])])

    def test_every_correction_keeps_its_own_row_oldest_first(self):
        oid = self.verified("14")
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "9", "First slip")
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "18", "Second slip")
        self.assertEqual([(c["old_value"], c["new_value"]) for c in LT.changes(self.conn, 1, oid)], [("14", "9"), ("9", "18")])
        self.assertEqual(self.row(oid)["flag"], "H")

    def test_a_result_not_yet_checked_can_be_corrected_and_stays_waiting_for_its_check(self):
        oid = self.resulted("14")
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "13", "Typed wrongly")
        self.assertEqual(self.row(oid)["status"], "resulted")
        self.assertEqual(self.row(oid)["result_value"], "13")

    def test_a_correction_uses_the_limits_copied_at_the_time(self):
        tid = self.mk()
        oid = self.verified("14", tid=tid)
        LT.save_test(self.conn, self.clinic, 1, tid, "HB", "Haemoglobin", "blood", "g/dL", "1", "2", "20")
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "13", "Typed wrongly")
        self.assertEqual(self.row(oid)["flag"], "N")

    def test_only_a_manager_can_correct(self):
        oid = self.verified()
        for who in ("dent", "asst"):
            self.assertEqual(self.refused(LT.correct, self.conn, self.clinic, self.user(who), oid, "9", "Because"), "Only a manager can correct a result.")
        self.assertEqual(self.row(oid)["result_value"], "14")

    def test_a_correction_needs_a_reason_and_a_valid_value(self):
        oid = self.verified()
        self.assertEqual(self.refused(LT.correct, self.conn, self.clinic, self.user("mgr"), oid, "9", " a "), "Say why it is being corrected.")
        self.assertEqual(self.refused(LT.correct, self.conn, self.clinic, self.user("mgr"), oid, "9", None), "Say why it is being corrected.")
        self.assertEqual(self.refused(LT.correct, self.conn, self.clinic, self.user("mgr"), oid, "", "Because"), "Enter the result.")
        self.assertEqual(self.refused(LT.correct, self.conn, self.clinic, self.user("mgr"), oid, "low", "Because"),
                         "This test has limits, so the result must be a number.")
        self.assertEqual(self.refused(LT.correct, self.conn, self.clinic, self.user("mgr"), oid, "9", "r" * 201), "The reason is too long.")

    def test_only_a_result_that_exists_can_be_corrected(self):
        for oid in (self.order(), self.collected(pid=2)):
            self.assertEqual(self.refused(LT.correct, self.conn, self.clinic, self.user("mgr"), oid, "9", "Because"),
                             "Only a result that has been entered can be corrected.")

    def test_a_cancelled_order_cannot_be_corrected(self):
        oid = self.order()
        LT.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.assertEqual(self.refused(LT.correct, self.conn, self.clinic, self.user("mgr"), oid, "9", "Because"),
                         "Only a result that has been entered can be corrected.")

    def test_an_order_of_another_clinic_is_not_found_for_a_correction(self):
        oid = self.verified()
        self.assertEqual(self.refused(LT.correct, self.conn, self.other, self.user("mgr2"), oid, "9", "Because"), "That order was not found.")

    def test_changes_never_show_another_clinics_rows(self):
        oid = self.verified()
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "9", "Because")
        self.assertEqual(list(LT.changes(self.conn, 2, oid)), [])


class Cancelling(Svc):
    def test_anyone_clinical_can_cancel_an_order_before_the_specimen_is_taken(self):
        oid = self.order()
        LT.cancel(self.conn, self.clinic, self.user("asst"), oid)
        r = self.row(oid)
        self.assertEqual((r["status"], r["cancelled_by"]), ("cancelled", self.user("asst")["id"]))
        self.assertEqual(self.count("procedures"), 0)

    def test_cancelling_after_collection_voids_the_charge_and_needs_a_manager_and_a_reason(self):
        oid = self.collected(tid=self.mk(price="20"))
        self.assertEqual(self.balance(), self.price("20"))
        self.assertEqual(self.refused(LT.cancel, self.conn, self.clinic, self.user("dent"), oid, "Specimen spilled"),
                         "Only a manager can cancel a test after the specimen is collected.")
        self.assertEqual(self.refused(LT.cancel, self.conn, self.clinic, self.user("mgr"), oid, " x "), "Say why it is being cancelled.")
        self.assertEqual(self.refused(LT.cancel, self.conn, self.clinic, self.user("mgr"), oid, ""), "Say why it is being cancelled.")
        LT.cancel(self.conn, self.clinic, self.user("mgr"), oid, "Specimen spilled")
        self.assertEqual(self.row(oid)["status"], "cancelled")
        self.assertEqual(self.balance(), 0)
        self.assertEqual(self.conn.execute("SELECT status FROM procedures WHERE id = ?", (self.row(oid)["procedure_id"],)).fetchone()[0], "voided")

    def test_cancelling_a_free_collected_test_needs_no_void(self):
        oid = self.collected(tid=self.mk(price="0"))
        LT.cancel(self.conn, self.clinic, self.user("mgr"), oid, "Specimen spilled")
        self.assertEqual(self.row(oid)["status"], "cancelled")

    def test_a_test_with_a_result_cannot_be_cancelled(self):
        for oid in (self.resulted(), self.verified(pid=2)):
            self.assertEqual(self.refused(LT.cancel, self.conn, self.clinic, self.user("mgr"), oid, "Because"),
                             "A test with a result cannot be cancelled. Correct the result instead.")

    def test_a_cancelled_order_cannot_be_cancelled_again(self):
        oid = self.order()
        LT.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.assertEqual(self.refused(LT.cancel, self.conn, self.clinic, self.user("mgr"), oid, "Because"), "That test is already cancelled.")

    def test_cancelling_after_the_charge_was_already_voided_elsewhere_does_not_void_it_twice(self):
        from dental_os.services import treatment
        oid = self.collected(tid=self.mk(price="20"))
        treatment.void(self.conn, 1, 1, self.row(oid)["procedure_id"], "Charged by mistake")
        LT.cancel(self.conn, self.clinic, self.user("mgr"), oid, "Specimen spilled")
        self.assertEqual(self.row(oid)["status"], "cancelled")
        self.assertEqual(self.balance(), 0)

    def test_a_cancel_that_cannot_void_stores_nothing(self):
        oid = self.collected(tid=self.mk(price="20"))
        today = LT._today(self.clinic).isoformat()
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to, created_by) VALUES (1, ?, 1)", (today,))
        self.refused(LT.cancel, self.conn, self.clinic, self.user("mgr"), oid, "Specimen spilled")
        self.assertEqual(self.row(oid)["status"], "collected")
        self.assertEqual(self.balance(), self.price("20"))

    def test_an_order_of_another_clinic_is_not_found_for_a_cancel(self):
        oid = self.order()
        self.assertEqual(self.refused(LT.cancel, self.conn, self.other, self.user("mgr2"), oid), "That order was not found.")


class Listing(Svc):
    def test_the_worklist_shows_open_orders_urgent_first_then_oldest(self):
        a = self.order(self.mk(code="A", name="Alpha"))
        b = self.order(self.mk(code="B", name="Beta"), priority="urgent")
        c = self.order(self.mk(code="C", name="Gamma"), pid=2)
        self.assertEqual([r["id"] for r in LT.worklist(self.conn, self.clinic)], [b, a, c])

    def test_the_worklist_leaves_out_checked_and_cancelled_orders_and_keeps_waiting_checks(self):
        waiting = self.resulted(tid=self.mk(code="A", name="Alpha"))
        self.verified(tid=self.mk(code="B", name="Beta"))
        gone = self.order(self.mk(code="C", name="Gamma"))
        LT.cancel(self.conn, self.clinic, self.user("dent"), gone)
        rows = LT.worklist(self.conn, self.clinic)
        self.assertEqual([(r["id"], r["status"]) for r in rows], [(waiting, "resulted")])

    def test_the_worklist_carries_the_names_the_flag_and_the_charge(self):
        oid = self.resulted("9")
        r = LT.worklist(self.conn, self.clinic)[0]
        self.assertEqual((r["id"], r["patient"], r["test_name"], r["result_value"], r["flag"], r["price_p"], r["patient_id"]),
                         (oid, "Ama Mensah", "Haemoglobin", "9", "L", self.price("20"), 1))

    def test_the_worklist_never_shows_another_clinics_orders(self):
        self.order()
        self.assertEqual(list(LT.worklist(self.conn, self.other)), [])

    def test_a_persons_orders_are_newest_first_with_every_state_and_only_theirs(self):
        first = self.verified(tid=self.mk(code="A", name="Alpha"))
        second = self.order(self.mk(code="B", name="Beta"))
        other = self.order(self.mk(code="C", name="Gamma"), pid=2)
        rows = LT.for_patient(self.conn, 1, 1)
        self.assertEqual([r["id"] for r in rows], [second, first])
        self.assertNotIn(other, [r["id"] for r in rows])
        self.assertEqual(list(LT.for_patient(self.conn, 2, 1)), [])

    def test_a_persons_orders_say_whether_a_result_was_corrected(self):
        oid = self.verified()
        self.assertEqual(LT.for_patient(self.conn, 1, 1)[0]["corrections"], 0)
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "9", "Because")
        self.assertEqual(LT.for_patient(self.conn, 1, 1)[0]["corrections"], 1)


class Records(Svc):
    def test_the_audit_trail_says_what_happened_and_never_the_typed_words(self):
        oid = self.collected(tid=self.mk(price="20"))
        LT.enter(self.conn, self.clinic, self.user("dent"), oid, "14")
        LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "9", "SECRETWORDS about the patient")
        other = self.collected(tid=self.mk(code="B", name="Beta", price="5"), pid=2)
        LT.cancel(self.conn, self.clinic, self.user("mgr"), other, "SECRETWORDS again")
        free = self.collected(tid=self.mk(code="MPS", name="Malaria film", unit="", low="", high="", price="0"), pid=2)
        LT.enter(self.conn, self.clinic, self.user("dent"), free, "RESULTSECRET seen")
        rows = self.conn.execute("SELECT * FROM audit_log WHERE action LIKE 'lab.%'").fetchall()
        self.assertEqual({r["action"] for r in rows}, {"lab.test.save", "lab.order", "lab.collect", "lab.result", "lab.verify", "lab.correct", "lab.cancel"})
        text = " ".join(f"{r['action']} {r['detail'] or ''}" for r in rows)
        self.assertNotIn("SECRETWORDS", text)
        self.assertNotIn("RESULTSECRET", text)
        self.assertNotIn("Haemoglobin", text)

    def test_patient_tables_are_known_to_the_privacy_map(self):
        from dental_os.services import privacy
        self.assertIn("lab_orders", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["lab_result_changes"], ("order_id", "lab_orders"))
        self.assertIn("lab_tests", privacy.NOT_RECORDS)

    def test_a_persons_copy_of_their_record_carries_their_orders_and_corrections(self):
        from dental_os.services import privacy
        oid = self.verified()
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "9", "Because")
        data = privacy.record_data(self.conn, 1, 1)
        self.assertEqual([r["id"] for r in data["lab_orders"]], [oid])
        self.assertEqual(len(data["lab_result_changes"]), 1)
        self.assertEqual(privacy.record_data(self.conn, 1, 2)["lab_orders"], [])

    def test_anonymising_a_person_clears_the_words_typed_for_a_correction(self):
        from dental_os.services import privacy
        oid = self.verified(tid=self.mk(price="0"))
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "9", "Mentions Ama Mensah by name")
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.assertEqual(self.conn.execute("SELECT reason FROM lab_result_changes").fetchone()[0], "")
        self.assertEqual(self.row(oid)["result_value"], "9")             # the clinical result is kept, as other clinical history is

    def test_a_person_with_a_lab_test_still_open_cannot_be_anonymised_yet(self):
        from dental_os.services import privacy
        oid = self.order()
        why = privacy.anonymise_check(self.conn, self.clinic, 1)
        self.assertIn("A lab test is still open (not yet resulted and checked). Finish or cancel it first.", why)
        LT.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.assertNotIn("A lab test is still open (not yet resulted and checked). Finish or cancel it first.", privacy.anonymise_check(self.conn, self.clinic, 1))

    def test_a_test_waiting_for_the_specimen_the_result_or_the_check_each_hold_up_anonymising(self):
        from dental_os.services import privacy
        said = "A lab test is still open (not yet resulted and checked). Finish or cancel it first."
        tid = self.mk(price="0")
        oid = self.order(tid)
        self.assertIn(said, privacy.anonymise_check(self.conn, self.clinic, 1))
        LT.collect(self.conn, self.clinic, self.user("asst"), oid)
        self.assertIn(said, privacy.anonymise_check(self.conn, self.clinic, 1))
        LT.enter(self.conn, self.clinic, self.user("dent"), oid, "14")
        self.assertIn(said, privacy.anonymise_check(self.conn, self.clinic, 1))
        LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
        self.assertNotIn(said, privacy.anonymise_check(self.conn, self.clinic, 1))

    def test_another_persons_open_test_does_not_hold_up_anonymising(self):
        from dental_os.services import privacy
        self.order(pid=2)
        self.assertNotIn("A lab test is still open (not yet resulted and checked). Finish or cancel it first.",
                         privacy.anonymise_check(self.conn, self.clinic, 1))

    def test_a_checked_order_does_not_hold_up_anonymising(self):
        from dental_os.services import privacy
        self.verified()
        self.assertNotIn("A lab test is still open (not yet resulted and checked). Finish or cancel it first.", privacy.anonymise_check(self.conn, self.clinic, 1))


class DatabaseRules(Svc):
    """The database refuses a bad row even if the code is bypassed. Each statement is wrong in one way only."""

    def insert_order(self, tid, status="ordered", priority="routine", price=0, extra_cols="", extra_vals=""):
        return ("INSERT INTO lab_orders(clinic_id, patient_id, test_id, test_name, status, priority, price_p, ordered_by%s) "
                "VALUES (1, 1, %d, 'T', '%s', '%s', %d, 1%s)" % (extra_cols, tid, status, priority, price, extra_vals))

    def refuses(self, sql):
        with self.assertRaises(Exception):
            self.conn.execute(sql)
        self.conn.rollback()

    def test_the_database_refuses_a_bad_order(self):
        tid = self.mk()
        self.conn.commit()
        before = self.count("lab_orders")
        self.refuses(self.insert_order(tid, status="lost"))
        self.refuses(self.insert_order(tid, priority="whenever"))
        self.refuses(self.insert_order(tid, price=-1))
        self.assertEqual(self.count("lab_orders"), before)

    def test_the_database_refuses_a_flag_that_is_not_l_h_or_n(self):
        tid = self.mk()
        self.conn.commit()
        self.refuses(self.insert_order(tid, extra_cols=", flag", extra_vals=", 'X'"))

    def test_the_database_allows_only_one_open_order_per_person_and_test(self):
        tid = self.mk()
        self.conn.commit()
        self.conn.execute(self.insert_order(tid))
        self.conn.commit()
        self.refuses(self.insert_order(tid))
        self.refuses(self.insert_order(tid, status="collected"))
        self.conn.execute(self.insert_order(tid, status="verified"))               # a finished one does not block
        self.conn.execute(self.insert_order(tid, status="cancelled"))

    def test_the_database_refuses_a_bad_test(self):
        base = "INSERT INTO lab_tests(clinic_id, code, name, specimen, price_p) VALUES (1, '%s', 'N', '%s', %d)"
        self.mk(code="HB")
        self.conn.commit()
        self.refuses(base % ("HB", "blood", 0))
        self.refuses(base % ("ZZ", "tooth", 0))
        self.refuses(base % ("ZZ", "blood", -5))

    def test_the_database_refuses_a_correction_row_with_nothing_changed_to_say(self):
        oid = self.verified()
        self.conn.commit()
        self.refuses("INSERT INTO lab_result_changes(clinic_id, order_id, old_value, new_value, reason, changed_by) VALUES (1, %d, '14', '', 'x', 1)" % oid)


class Pages(Svc):
    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def mk(self, *a, **kw):
        out = super().mk(*a, **kw)
        self.conn.commit()                       # the pages use their own connection, so what was set up must be saved first
        return out

    def order(self, *a, **kw):
        out = super().order(*a, **kw)
        self.conn.commit()
        return out

    def collected(self, *a, **kw):
        out = super().collected(*a, **kw)
        self.conn.commit()
        return out

    def resulted(self, *a, **kw):
        out = super().resulted(*a, **kw)
        self.conn.commit()
        return out

    def verified(self, *a, **kw):
        out = super().verified(*a, **kw)
        self.conn.commit()
        return out

    def test_a_manager_adds_a_test_through_the_set_up_page_and_it_is_listed(self):
        mgr = self.login("mgr")
        self.post(mgr, "/labtests/setup/save", {"code": "hb", "name": "Haemoglobin", "specimen": "blood", "unit": "g/dL", "low": "12", "high": "16",
                                                 "price": "20", "active": "1"})
        self.assertEqual(self.sql("SELECT code, price_p FROM lab_tests")[0]["price_p"], 2000)
        page = self.page(mgr, "/labtests/setup")
        self.assertIn("Haemoglobin", page)
        self.assertIn('value="20.00"', page)

    def test_a_bad_test_shows_its_reason_and_stores_nothing(self):
        r = self.post(self.login("mgr"), "/labtests/setup/save", {"code": "", "name": "N", "specimen": "blood", "price": "1"}, follow_redirects=True)
        self.assertIn("Enter a short code for the test.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM lab_tests")[0]["n"], 0)

    def test_leaving_active_unticked_switches_a_test_off(self):
        tid = self.mk()
        self.post(self.login("mgr"), "/labtests/setup/save", {"test_id": str(tid), "code": "HB", "name": "Haemoglobin", "specimen": "blood", "price": "20"})
        self.assertEqual(self.sql("SELECT active FROM lab_tests")[0]["active"], 0)

    def test_only_a_manager_can_open_the_set_up_page_or_save(self):
        for user in ("dent", "asst", "desk"):
            c = self.login(user)
            self.assertEqual(c.get("/labtests/setup").status_code, 403, user)
            self.assertEqual(self.post(c, "/labtests/setup/save", {}).status_code, 403, user)

    def test_a_dentist_orders_a_test_from_the_persons_page_and_it_is_listed(self):
        tid = self.mk()
        dent = self.login("dent")
        page = self.page(dent, "/labtests/patient/1")
        self.assertIn("Haemoglobin", page)
        self.post(dent, "/labtests/patient/1/order", {"test_id": str(tid), "priority": "urgent"})
        self.assertEqual([(r["status"], r["priority"]) for r in self.sql("SELECT * FROM lab_orders")], [("ordered", "urgent")])
        self.assertIn("Haemoglobin", self.page(dent, "/labtests/patient/1"))

    def test_a_refused_order_shows_its_reason_and_stores_nothing(self):
        r = self.post(self.login("dent"), "/labtests/patient/1/order", {"test_id": "99999", "priority": "routine"}, follow_redirects=True)
        self.assertIn("Pick a test from the clinic", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM lab_orders")[0]["n"], 0)

    def test_a_test_id_that_is_not_a_number_is_refused_cleanly(self):
        r = self.post(self.login("dent"), "/labtests/patient/1/order", {"test_id": "abc", "priority": "routine"}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM lab_orders")[0]["n"], 0)

    def test_the_worklist_walks_an_order_from_order_to_final_result_through_the_pages(self):
        oid = self.order()
        asst, dent, mgr = self.login("asst"), self.login("dent"), self.login("mgr")
        page = self.page(asst, "/labtests")
        self.assertIn("Ama Mensah", page)
        self.assertIn(f"/labtests/{oid}/collect", page)
        self.post(asst, f"/labtests/{oid}/collect", {})
        self.assertEqual(self.balance(), self.price("20"))
        self.assertIn(f"/labtests/{oid}/result", self.page(dent, "/labtests"))
        self.post(dent, f"/labtests/{oid}/result", {"value": "9"})
        page = self.page(mgr, "/labtests")
        self.assertIn(f"/labtests/{oid}/verify", page)
        self.assertIn("Low", page)
        self.post(mgr, f"/labtests/{oid}/verify", {})
        self.assertEqual(self.sql("SELECT status, flag FROM lab_orders")[0]["status"], "verified")
        self.assertNotIn(f"/labtests/{oid}/verify", self.page(mgr, "/labtests"))

    def test_the_person_who_entered_a_result_is_not_offered_the_check(self):
        oid = self.resulted()
        self.assertNotIn(f"/labtests/{oid}/verify", self.page(self.login("dent"), "/labtests"))
        self.assertIn(f"/labtests/{oid}/verify", self.page(self.login("mgr"), "/labtests"))

    def test_checking_your_own_result_through_the_page_is_refused_with_its_reason(self):
        oid = self.resulted()
        r = self.post(self.login("dent"), f"/labtests/{oid}/verify", {}, follow_redirects=True)
        self.assertIn("A different person must check the result.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT status FROM lab_orders")[0]["status"], "resulted")

    def test_a_result_that_is_not_a_number_shows_its_reason(self):
        oid = self.collected()
        r = self.post(self.login("dent"), f"/labtests/{oid}/result", {"value": "lots"}, follow_redirects=True)
        self.assertIn("This test has limits, so the result must be a number.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT status FROM lab_orders")[0]["status"], "collected")

    def test_a_manager_corrects_through_the_page_and_the_old_value_shows_on_the_persons_page(self):
        oid = self.verified("14")
        mgr = self.login("mgr")
        self.assertIn(f"/labtests/{oid}/correct", self.page(mgr, "/labtests/patient/1"))
        self.post(mgr, f"/labtests/{oid}/correct", {"value": "9", "reason": "Wrong tube"})
        page = self.page(mgr, "/labtests/patient/1")
        self.assertIn("Wrong tube", page)
        self.assertIn(">14<", page)
        self.assertEqual(self.sql("SELECT result_value FROM lab_orders")[0]["result_value"], "9")

    def test_a_dentist_gets_no_correct_button_and_the_correct_route_is_closed_to_them(self):
        oid = self.verified()
        dent = self.login("dent")
        self.assertNotIn(f"/labtests/{oid}/correct", self.page(dent, "/labtests/patient/1"))
        self.post(dent, f"/labtests/{oid}/correct", {"value": "9", "reason": "Because"})
        self.assertEqual(self.sql("SELECT result_value FROM lab_orders")[0]["result_value"], "14")

    def test_words_typed_by_staff_are_shown_as_plain_text(self):
        oid = self.verified("14")
        self.post(self.login("mgr"), f"/labtests/{oid}/correct", {"value": "9", "reason": "<b>bold</b> <script>x()</script>"})
        page = self.page(self.login("mgr"), "/labtests/patient/1")
        self.assertNotIn("<script>x()", page)
        self.assertIn("&lt;script&gt;", page)

    def test_a_test_name_with_markup_is_shown_as_plain_text(self):
        self.mk(code="XS", name="<i>Odd</i> name")
        page = self.page(self.login("dent"), "/labtests/patient/1")
        self.assertNotIn("<i>Odd</i>", page)
        self.assertIn("&lt;i&gt;Odd&lt;/i&gt;", page)

    def test_a_cancel_through_the_page_works_and_a_collected_one_needs_a_manager(self):
        oid = self.order()
        self.post(self.login("dent"), f"/labtests/{oid}/cancel", {"reason": ""})
        self.assertEqual(self.sql("SELECT status FROM lab_orders")[0]["status"], "cancelled")
        oid2 = self.collected(tid=self.mk(code="B", name="Beta"), pid=2)
        r = self.post(self.login("dent"), f"/labtests/{oid2}/cancel", {"reason": "Spilled"}, follow_redirects=True)
        self.assertIn("Only a manager can cancel a test after the specimen is collected.", r.get_data(as_text=True))
        self.post(self.login("mgr"), f"/labtests/{oid2}/cancel", {"reason": "Spilled"})
        self.assertEqual(self.sql("SELECT status FROM lab_orders WHERE id = ?", oid2)[0]["status"], "cancelled")

    def test_a_change_goes_back_to_where_it_was_made(self):
        a = self.order(self.mk(code="A", name="Alpha"))
        b = self.order(self.mk(code="B", name="Beta"))
        asst = self.login("asst")
        r = self.post(asst, f"/labtests/{a}/collect", {"from": "patient"})
        self.assertTrue(r.headers["Location"].endswith("/labtests/patient/1"), r.headers["Location"])
        r = self.post(asst, f"/labtests/{b}/collect", {})
        self.assertTrue(r.headers["Location"].endswith("/labtests"), r.headers["Location"])
        r = self.post(asst, "/labtests/patient/1/order", {"test_id": "99999"})
        self.assertTrue(r.headers["Location"].endswith("/labtests/patient/1"), r.headers["Location"])
        r = self.post(self.login("mgr"), "/labtests/setup/save", {"code": "X", "name": "Ex", "specimen": "blood", "price": "1"})
        self.assertTrue(r.headers["Location"].endswith("/labtests/setup"), r.headers["Location"])

    def test_a_test_added_through_the_form_is_in_use_without_ticking_anything(self):
        self.post(self.login("mgr"), "/labtests/setup/save", {"code": "X", "name": "Ex", "specimen": "blood", "price": "1"})
        self.assertEqual(self.sql("SELECT active FROM lab_tests")[0]["active"], 1)

    def test_only_a_manager_is_offered_the_cancel_form_after_the_specimen_is_taken(self):
        oid = self.collected()
        self.assertNotIn(f"/labtests/{oid}/cancel", self.page(self.login("dent"), "/labtests"))
        self.assertNotIn(f"/labtests/{oid}/cancel", self.page(self.login("dent"), "/labtests/patient/1"))
        self.assertIn(f"/labtests/{oid}/cancel", self.page(self.login("mgr"), "/labtests"))

    def test_a_flagged_result_shows_its_word_and_its_limits_on_the_persons_page(self):
        self.resulted("17.5")
        page = self.page(self.login("dent"), "/labtests/patient/1")
        self.assertIn("High", page)
        self.assertIn("12 to 16", page)

    def test_front_desk_cannot_open_or_use_the_lab(self):
        oid = self.order()
        desk = self.login("desk")
        for path in ("/labtests", "/labtests/patient/1"):
            self.assertEqual(desk.get(path).status_code, 403, path)
        for path in ("collect", "result", "verify", "correct", "cancel"):
            self.assertEqual(self.post(desk, f"/labtests/{oid}/{path}", {}).status_code, 403, path)
        self.assertEqual(self.post(desk, "/labtests/patient/1/order", {}).status_code, 403)

    def test_an_unknown_order_or_person_is_a_404_and_another_clinics_is_too(self):
        dent = self.login("dent")
        self.assertEqual(dent.get("/labtests/patient/99999").status_code, 404)
        self.assertEqual(dent.get("/labtests/patient/3").status_code, 404)
        self.assertEqual(self.post(dent, "/labtests/patient/3/order", {"test_id": "1"}).status_code, 404)
        self.assertEqual(self.post(dent, "/labtests/99999/collect", {}).status_code, 404)
        oid = self.order()
        mgr2 = self.login("mgr2")
        self.assertEqual(self.post(mgr2, f"/labtests/{oid}/collect", {}).status_code, 404)

    def test_the_worklist_shows_nothing_from_another_clinic(self):
        self.order()
        self.assertNotIn("Ama Mensah", self.page(self.login("mgr2"), "/labtests"))

    def test_the_lab_links_show_for_clinical_staff_only(self):
        self.assertIn('href="/labtests"', self.page(self.login("dent"), "/"))
        self.assertNotIn('href="/labtests"', self.page(self.login("desk"), "/"))
        self.assertIn("/labtests/patient/1", self.page(self.login("dent"), "/patients/1"))
        self.assertNotIn("/labtests/patient/1", self.page(self.login("desk"), "/patients/1"))

    def test_only_a_manager_is_shown_the_link_to_the_set_up_page(self):
        self.assertNotIn("/labtests/setup", self.page(self.login("dent"), "/labtests"))
        self.assertIn("/labtests/setup", self.page(self.login("mgr"), "/labtests"))


if __name__ == "__main__":
    unittest.main()
