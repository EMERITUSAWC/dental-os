"""v0.212: medicine prices by payer and start day. A medicine had one flat price per unit. Now a manager can give the clinic's price for a
medicine a start day (a rise on the first of the month), and can give a payer such as the NHIA its own price for a medicine from a day.
A dispense is charged at the clinic's price in force on the day it is handed over, and keeps that price for ever. A claim for a dispensed
medicine works from the payer's price in force on the day it was handed over, for the number of units handed over; with no payer price,
the clinic's price is used as before. Before the first dated price the single price from the pharmacy set-up applies. Payers, medicines,
stock and prices here are made up."""
import datetime
import re

from tests import test_v83 as T83
from dental_os.services import drugprices as DP, insurance as INS, pharmacy as PH, privacy

D = datetime.date


class Svc(T83.Svc):
    def setUp(self):
        super().setUp()
        self.payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        self.payer2 = INS.save_payer(self.conn, self.clinic, 1, None, "Other scheme", "insurer", False, None, None, None)
        self.conn.commit()

    def today(self):
        return PH._today(self.clinic)

    def day(self, offset=0):
        return (self.today() + datetime.timedelta(days=offset)).isoformat()

    def refused(self, fn, *a, tables=("drug_price_changes", "payer_drug_prices", "dispenses", "procedures"), **kw):
        before = {t: self.count(t) for t in tables}
        with self.assertRaises((DP.DrugPriceError, PH.PharmacyError)) as cm:
            fn(*a, **kw)
        self.assertEqual({t: self.count(t) for t in tables}, before, "a refused request must store nothing")
        return str(cm.exception)

    def clinic_change(self, drug="Amoxicillin", on=None, amount="3"):
        rid = DP.schedule_clinic_price(self.conn, self.clinic, 1, self.drug[drug], amount, on or self.day())
        self.conn.commit()
        return rid

    def payer_change(self, drug="Amoxicillin", on=None, amount="1", payer=None):
        rid = DP.schedule_payer_price(self.conn, self.clinic, 1, payer or self.payer, self.drug[drug], amount, on or self.day())
        self.conn.commit()
        return rid

    def clinic_on(self, day, drug="Amoxicillin", cid=1):
        return DP.clinic_price_on(self.conn, cid, self.drug[drug], day)

    def payer_on(self, day, drug="Amoxicillin", payer=None):
        return DP.payer_price_on(self.conn, 1, payer or self.payer, self.drug[drug], day)

    def dispensed(self, qty=10, price="2", drug="Amoxicillin"):
        """Link the medicine, prescribe it and hand over qty units. Returns (dispense id, procedure id)."""
        if not PH.get_link(self.conn, 1, self.drug[drug]):
            self.linked(drug, price)
        _rx, items = self.rx(drug)
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], qty)
        self.conn.commit()
        return did, self.conn.execute("SELECT procedure_id FROM dispenses WHERE id = ?", (did,)).fetchone()[0]

    def claim_item(self, proc, payer=None, pct=80, rank_payer=None):
        cover = INS.add_cover(self.conn, self.clinic, 1, 1, payer or self.payer, "TS-0001", "Ama Mensah", pct, None, None, None)
        claim = INS.create_claim(self.conn, self.clinic, 1, 1, cover, [proc])
        self.conn.commit()
        return INS.claim_items(self.conn, 1, claim)[0]


class ClinicPriceOn(Svc):
    def test_a_medicine_with_no_dated_price_keeps_the_single_price(self):
        self.linked("Amoxicillin", "2")
        self.assertEqual([self.clinic_on(d) for d in ("1999-01-01", self.day(), "2099-01-01")], [200, 200, 200])

    def test_a_medicine_that_is_not_linked_has_no_price(self):
        self.assertIsNone(self.clinic_on(self.day()))

    def test_a_dated_price_starts_on_its_day_and_not_before(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on="2026-12-10", amount="3")
        self.assertEqual([self.clinic_on(d) for d in ("2026-12-09", "2026-12-10", "2027-06-01")], [200, 300, 300])

    def test_the_latest_start_on_or_before_the_day_wins_whatever_order_they_were_saved_in(self):
        self.linked("Amoxicillin", "2")
        for on, amount in (("2026-12-20", "5"), ("2026-12-01", "3"), ("2026-12-10", "4")):
            self.clinic_change(on=on, amount=amount)
        days = ("2026-11-30", "2026-12-01", "2026-12-09", "2026-12-10", "2026-12-19", "2026-12-20")
        self.assertEqual([self.clinic_on(d) for d in days], [200, 300, 300, 400, 400, 500])

    def test_a_dated_price_of_zero_is_a_real_price_and_not_a_missing_one(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on="2026-12-10", amount="0")
        self.assertEqual([self.clinic_on(d) for d in ("2026-12-09", "2026-12-10")], [200, 0])

    def test_one_medicines_price_never_moves_another(self):
        self.linked("Amoxicillin", "2")
        item = self.stock_item("Paracetamol 500 mg")
        PH.link(self.conn, self.clinic, 1, self.drug["Paracetamol"], item, "1")
        self.clinic_change("Amoxicillin", on="2026-12-01", amount="9")
        self.assertEqual(self.clinic_on("2026-12-08", "Paracetamol"), 100)

    def test_another_clinics_price_is_never_used(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on="2026-12-01", amount="9")
        self.assertIsNone(self.clinic_on("2026-12-08", cid=2))

    def test_a_day_with_a_time_after_it_is_read_as_the_day(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on="2026-12-08", amount="3")
        self.assertEqual(self.clinic_on("2026-12-08 23:59"), 300)


class PayerPriceOn(Svc):
    def test_a_payer_with_no_price_has_none(self):
        self.linked("Amoxicillin", "2")
        self.assertIsNone(self.payer_on("2026-12-08"))

    def test_a_payer_price_starts_on_its_day_and_not_before(self):
        self.linked("Amoxicillin", "2")
        self.payer_change(on="2026-12-10", amount="1")
        self.assertEqual([self.payer_on(d) for d in ("2026-12-09", "2026-12-10", "2027-06-01")], [None, 100, 100])

    def test_the_latest_start_wins_whatever_order_they_were_saved_in(self):
        self.linked("Amoxicillin", "2")
        for on, amount in (("2026-12-20", "1.50"), ("2026-12-01", "1"), ("2026-12-10", "1.25")):
            self.payer_change(on=on, amount=amount)
        self.assertEqual([self.payer_on(d) for d in ("2026-11-30", "2026-12-01", "2026-12-10", "2026-12-20")], [None, 100, 125, 150])

    def test_a_payer_price_of_zero_is_a_price_and_not_a_missing_one(self):
        self.linked("Amoxicillin", "2")
        self.payer_change(on="2026-12-01", amount="0")
        self.assertEqual(self.payer_on("2026-12-08"), 0)

    def test_one_payers_price_is_not_another_payers(self):
        self.linked("Amoxicillin", "2")
        self.payer_change(on="2026-12-01", amount="1")
        self.assertIsNone(self.payer_on("2026-12-08", payer=self.payer2))

    def test_one_medicines_payer_price_is_not_another_medicines(self):
        self.linked("Amoxicillin", "2")
        self.payer_change("Amoxicillin", on="2026-12-01", amount="1")
        self.assertIsNone(self.payer_on("2026-12-08", "Paracetamol"))

    def test_a_payer_price_does_not_change_the_clinics_own_price(self):
        self.linked("Amoxicillin", "2")
        self.payer_change(on="2026-12-01", amount="1")
        self.assertEqual(self.clinic_on("2026-12-08"), 200)

    def test_another_clinics_payer_price_is_never_used(self):
        self.linked("Amoxicillin", "2")
        self.payer_change(on="2026-12-01", amount="1")
        self.assertIsNone(DP.payer_price_on(self.conn, 2, self.payer, self.drug["Amoxicillin"], "2026-12-08"))


class Scheduling(Svc):
    def test_a_price_is_kept_with_its_day_and_listed_oldest_first_with_the_medicine(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on="2026-12-20", amount="5")
        self.clinic_change(on="2026-12-01", amount="3")
        rows = DP.clinic_changes(self.conn, 1)
        self.assertEqual([(r["name"], r["effective_from"], r["unit_price_p"]) for r in rows],
                         [("Amoxicillin", "2026-12-01", 300), ("Amoxicillin", "2026-12-20", 500)])

    def test_payer_prices_are_listed_by_payer_name_then_day(self):
        self.linked("Amoxicillin", "2")
        self.payer_change(on="2026-12-20", amount="1.5", payer=self.payer)
        self.payer_change(on="2026-12-01", amount="1", payer=self.payer)
        self.payer_change(on="2026-12-10", amount="2", payer=self.payer2)
        rows = DP.payer_changes(self.conn, 1)
        self.assertEqual([(r["payer"], r["effective_from"], r["unit_price_p"]) for r in rows],
                         [("Other scheme", "2026-12-10", 200), ("Test scheme", "2026-12-01", 100), ("Test scheme", "2026-12-20", 150)])

    def test_the_same_day_again_changes_that_price_and_keeps_one_row(self):
        self.linked("Amoxicillin", "2")
        first = self.clinic_change(on="2026-12-01", amount="3")
        second = self.clinic_change(on="2026-12-01", amount="4")
        self.assertEqual(first, second)
        self.assertEqual((self.count("drug_price_changes"), self.clinic_on("2026-12-08")), (1, 400))

    def test_the_same_day_again_changes_a_payer_price_and_keeps_one_row(self):
        self.linked("Amoxicillin", "2")
        self.payer_change(on="2026-12-01", amount="1")
        self.payer_change(on="2026-12-01", amount="1.20")
        self.assertEqual((self.count("payer_drug_prices"), self.payer_on("2026-12-08")), (1, 120))

    def test_a_medicine_must_be_linked_to_a_stock_item_first(self):
        msg = self.refused(DP.schedule_clinic_price, self.conn, self.clinic, 1, self.drug["Amoxicillin"], "3", "2026-12-01")
        self.assertIn("link", msg.lower())
        msg = self.refused(DP.schedule_payer_price, self.conn, self.clinic, 1, self.payer, self.drug["Amoxicillin"], "1", "2026-12-01")
        self.assertIn("link", msg.lower())

    def test_a_payer_that_is_switched_off_cannot_be_given_a_price(self):
        self.linked("Amoxicillin", "2")
        INS.save_payer(self.conn, self.clinic, 1, self.payer2, "Other scheme", "insurer", False, None, None, None, active=False)
        self.conn.commit()
        msg = self.refused(DP.schedule_payer_price, self.conn, self.clinic, 1, self.payer2, self.drug["Amoxicillin"], "1", "2026-12-01")
        self.assertIn("payer", msg.lower())

    def test_a_medicine_of_another_clinic_or_a_made_up_one_is_refused(self):
        self.linked("Amoxicillin", "2")
        for bad in (99999, "x", None, True):
            self.refused(DP.schedule_clinic_price, self.conn, self.clinic, 1, bad, "3", "2026-12-01")
            self.refused(DP.schedule_payer_price, self.conn, self.clinic, 1, self.payer, bad, "1", "2026-12-01")
        other = self.conn.execute("INSERT INTO drugs(clinic_id, name, strength, form) VALUES (2, 'Other', '1 mg', 'tablet')").lastrowid
        self.refused(DP.schedule_clinic_price, self.conn, self.clinic, 1, other, "3", "2026-12-01")

    def test_a_payer_of_another_clinic_or_a_made_up_one_is_refused(self):
        self.linked("Amoxicillin", "2")
        theirs = INS.save_payer(self.conn, self.other, 1, None, "Their scheme", "insurer", False, None, None, None)
        for bad in (99999, theirs, "x", None, True):
            msg = self.refused(DP.schedule_payer_price, self.conn, self.clinic, 1, bad, self.drug["Amoxicillin"], "1", "2026-12-01")
            self.assertIn("payer", msg.lower())

    def test_a_bad_price_is_refused(self):
        self.linked("Amoxicillin", "2")
        for bad in ("", "abc", "-1", "1e3", None):
            self.refused(DP.schedule_clinic_price, self.conn, self.clinic, 1, self.drug["Amoxicillin"], bad, "2026-12-01")
            self.refused(DP.schedule_payer_price, self.conn, self.clinic, 1, self.payer, self.drug["Amoxicillin"], bad, "2026-12-01")

    def test_a_bad_day_is_refused(self):
        self.linked("Amoxicillin", "2")
        for bad in ("", "tomorrow", "2026-13-01", "2026-02-30", "1999-12-31", "2101-01-01", None, "2026-12-01 10:00"):
            msg = self.refused(DP.schedule_clinic_price, self.conn, self.clinic, 1, self.drug["Amoxicillin"], "3", bad)
            self.assertIn("day", msg.lower())
            self.refused(DP.schedule_payer_price, self.conn, self.clinic, 1, self.payer, self.drug["Amoxicillin"], "1", bad)

    def test_a_price_can_be_removed_and_then_the_older_price_applies_again(self):
        self.linked("Amoxicillin", "2")
        rid = self.clinic_change(on="2026-12-01", amount="3")
        DP.remove_clinic_change(self.conn, self.clinic, 1, rid)
        self.assertEqual((self.count("drug_price_changes"), self.clinic_on("2026-12-08")), (0, 200))
        pid = self.payer_change(on="2026-12-01", amount="1")
        DP.remove_payer_change(self.conn, self.clinic, 1, pid)
        self.assertEqual((self.count("payer_drug_prices"), self.payer_on("2026-12-08")), (0, None))

    def test_removing_a_price_that_is_not_there_or_is_another_clinics_is_refused(self):
        self.linked("Amoxicillin", "2")
        rid = self.clinic_change(on="2026-12-01", amount="3")
        pid = self.payer_change(on="2026-12-01", amount="1")
        for bad in (99999, "x", None, True):
            self.refused(DP.remove_clinic_change, self.conn, self.clinic, 1, bad)
            self.refused(DP.remove_payer_change, self.conn, self.clinic, 1, bad)
        self.refused(DP.remove_clinic_change, self.conn, self.other, 1, rid)
        self.refused(DP.remove_payer_change, self.conn, self.other, 1, pid)
        self.assertEqual((self.count("drug_price_changes"), self.count("payer_drug_prices")), (1, 1))

    def test_the_audit_trail_says_what_happened_and_never_the_price(self):
        self.linked("Amoxicillin", "2")
        rid = self.clinic_change(on="2026-12-01", amount="3.77")
        self.clinic_change(on="2026-12-01", amount="3.78")
        pid = self.payer_change(on="2026-12-01", amount="1.77")
        DP.remove_clinic_change(self.conn, self.clinic, 1, rid)
        DP.remove_payer_change(self.conn, self.clinic, 1, pid)
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'pharmacy.%price%' ORDER BY id").fetchall()
        self.assertEqual([r["action"] for r in rows], ["pharmacy.price_change", "pharmacy.price_change", "pharmacy.payer_price",
                                                       "pharmacy.price_remove", "pharmacy.payer_price_remove"])
        self.assertEqual([r["detail"] for r in rows][:3], ["new", "changed", "new"])
        self.assertFalse(any(re.search(r"\d\.\d\d|377|378|177", " ".join(str(v) for v in r)) for r in rows))

    def test_a_removal_is_logged_against_the_medicine_or_payer_and_not_the_row(self):
        self.linked("Amoxicillin", "2")
        self.linked("Paracetamol", "1")
        for day in ("2026-11-01", "2026-11-05", "2026-11-09"):
            self.clinic_change(drug="Paracetamol", on=day, amount="1")
            self.payer_change(drug="Paracetamol", on=day, amount="1")
        rid = self.clinic_change(on="2026-12-01", amount="3")
        pid = self.payer_change(on="2026-12-01", amount="1")
        self.assertNotIn(rid, (self.drug["Amoxicillin"],))
        DP.remove_clinic_change(self.conn, self.clinic, 1, rid)
        DP.remove_payer_change(self.conn, self.clinic, 1, pid)
        rows = self.conn.execute("SELECT action, object_type, object_id FROM audit_log WHERE action IN ('pharmacy.price_remove', 'pharmacy.payer_price_remove') ORDER BY id").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("pharmacy.price_remove", "drug", self.drug["Amoxicillin"]),
                                                    ("pharmacy.payer_price_remove", "payer", self.payer)])

    def test_the_database_itself_refuses_a_negative_price(self):
        self.linked("Amoxicillin", "2")
        for sql, args in (("INSERT INTO drug_price_changes (clinic_id, drug_id, effective_from, unit_price_p) VALUES (1, ?, '2026-12-01', -1)", (self.drug["Amoxicillin"],)),
                          ("INSERT INTO payer_drug_prices (clinic_id, payer_id, drug_id, effective_from, unit_price_p) VALUES (1, ?, ?, '2026-12-01', -1)", (self.payer, self.drug["Amoxicillin"]))):
            with self.assertRaises(Exception):
                self.conn.execute(sql, args)
            self.conn.rollback()

    def test_the_new_tables_hold_nothing_about_a_patient(self):
        for table in ("drug_price_changes", "payer_drug_prices"):
            self.assertIn(table, privacy.NOT_RECORDS)


class Dispensing(Svc):
    def amount(self, did):
        return self.conn.execute("SELECT unit_price_p, amount_p FROM dispenses WHERE id = ?", (did,)).fetchone()

    def test_with_no_dated_price_a_dispense_is_charged_as_before(self):
        did, _p = self.dispensed(10, "2")
        self.assertEqual(tuple(self.amount(did)), (200, 2000))

    def test_a_dated_price_that_has_started_is_used(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on=self.day(-1), amount="3")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        self.assertEqual(tuple(self.amount(did)), (300, 3000))
        self.assertEqual(self.balance(), 3000)

    def test_a_price_that_starts_today_is_used_today(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on=self.day(), amount="3")
        _rx, items = self.rx("Amoxicillin")
        self.assertEqual(self.amount(PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 1))["unit_price_p"], 300)

    def test_a_price_that_starts_tomorrow_is_not_used_yet(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on=self.day(1), amount="9")
        _rx, items = self.rx("Amoxicillin")
        self.assertEqual(self.amount(PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 1))["unit_price_p"], 200)

    def test_a_dispense_keeps_its_price_after_a_later_rise(self):
        did, _p = self.dispensed(10, "2")
        self.clinic_change(on=self.day(), amount="9")
        self.assertEqual(tuple(self.amount(did)), (200, 2000))
        self.assertEqual(self.balance(), 2000)

    def test_a_dated_price_of_zero_means_no_charge_and_no_procedure(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on=self.day(), amount="0")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 5)
        row = self.conn.execute("SELECT amount_p, procedure_id FROM dispenses WHERE id = ?", (did,)).fetchone()
        self.assertEqual((row["amount_p"], row["procedure_id"]), (0, None))

    def test_the_waiting_list_shows_the_price_in_force_today(self):
        self.linked("Amoxicillin", "2")
        self.clinic_change(on=self.day(-1), amount="3")
        self.clinic_change(on=self.day(5), amount="8")
        self.rx("Amoxicillin")
        self.assertEqual(PH.waiting(self.conn, self.clinic)[0]["unit_price_p"], 300)

    def test_a_payer_price_never_changes_what_the_patient_is_charged(self):
        self.linked("Amoxicillin", "2")
        self.payer_change(on=self.day(-1), amount="1")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        self.assertEqual(tuple(self.amount(did)), (200, 2000))


class Claims(Svc):
    def payer_change(self, drug="Amoxicillin", **kw):
        if not PH.get_link(self.conn, 1, self.drug[drug]):
            self.linked(drug, "2")
            self.conn.commit()
        return super().payer_change(drug, **kw)

    def test_with_no_payer_price_a_claim_is_for_the_clinics_price(self):
        _d, proc = self.dispensed(10, "2")
        item = self.claim_item(proc)
        self.assertEqual((item["fee_p"], item["allowed_p"], item["estimate_p"]), (2000, 2000, 1600))

    def test_a_payer_price_is_used_for_the_number_of_units_handed_over(self):
        self.payer_change(on=self.day(-1), amount="1")
        _d, proc = self.dispensed(10, "2")
        item = self.claim_item(proc)
        self.assertEqual((item["fee_p"], item["allowed_p"], item["estimate_p"]), (2000, 1000, 800))

    def test_a_payer_price_that_starts_after_the_day_it_was_handed_over_is_not_used(self):
        self.payer_change(on=self.day(1), amount="1")
        _d, proc = self.dispensed(10, "2")
        self.assertEqual(self.claim_item(proc)["allowed_p"], 2000)

    def test_a_claim_uses_the_payer_price_on_the_day_the_work_was_done(self):
        self.payer_change(on=self.day(-5), amount="1")
        _d, proc = self.dispensed(10, "2")
        self.conn.execute("UPDATE procedures SET done_on = ? WHERE id = ?", (self.day(-10), proc))
        self.conn.commit()
        self.assertEqual(self.claim_item(proc)["allowed_p"], 2000)

    def test_a_payer_price_of_zero_is_used(self):
        self.payer_change(on=self.day(-1), amount="0")
        _d, proc = self.dispensed(10, "2")
        self.assertEqual(self.claim_item(proc)["allowed_p"], 0)

    def test_the_price_in_force_on_the_day_it_was_handed_over_is_the_one_used_even_if_a_later_one_exists(self):
        self.payer_change(on=self.day(-1), amount="1")
        _d, proc = self.dispensed(10, "2")
        self.payer_change(on=self.day(2), amount="1.50")
        self.assertEqual(self.claim_item(proc)["allowed_p"], 1000)

    def test_another_payers_price_is_not_used(self):
        self.payer_change(on=self.day(-1), amount="1", payer=self.payer2)
        _d, proc = self.dispensed(10, "2")
        self.assertEqual(self.claim_item(proc, payer=self.payer)["allowed_p"], 2000)

    def test_another_medicines_payer_price_is_not_used(self):
        self.linked("Paracetamol", "1")
        self.payer_change("Paracetamol", on=self.day(-1), amount="0.10")
        _d, proc = self.dispensed(10, "2")
        self.assertEqual(self.claim_item(proc)["allowed_p"], 2000)

    def test_ordinary_treatment_is_still_claimed_by_its_procedure_code_price(self):
        self.payer_change(on=self.day(-1), amount="1")
        self.dispensed(10, "2")
        proc = self.conn.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
                                    SELECT 1, 1, id, 'done', 40000, ?, ?, 1 FROM procedure_codes WHERE clinic_id = 1 LIMIT 1""", (self.day(), self.day())).lastrowid
        self.conn.commit()
        self.assertEqual(self.claim_item(proc)["allowed_p"], 40000)

    def test_a_second_payer_pays_what_is_left_after_the_first_payers_own_price(self):
        """The first payer is contracted: it allows 1.00 a unit (10.00), pays 80% of that, and the clinic writes off the rest. The second payer
        (50%) is then asked for no more than what the person still owes: 20.00 - 10.00 written off - 8.00 paid = 2.00."""
        self.payer_change(on=self.day(-1), amount="1")
        _d, proc = self.dispensed(10, "2")
        INS.add_cover(self.conn, self.clinic, 1, 1, self.payer, "TS-0001", "Ama Mensah", 80, None, None, None)
        second = INS.add_cover(self.conn, self.clinic, 1, 1, self.payer2, "TS-0002", "Ama Mensah", 50, None, None, None)
        claim = INS.create_claim(self.conn, self.clinic, 1, 1, second, [proc])
        self.assertEqual(INS.claim_items(self.conn, 1, claim)[0]["estimate_p"], 200)

    def test_a_returned_dispense_cannot_be_claimed(self):
        self.payer_change(on=self.day(-1), amount="1")
        did, proc = self.dispensed(10, "2")
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Not collected")
        self.conn.commit()
        self.assertNotIn(proc, [r["id"] for r in INS.unclaimed(self.conn, 1, 1, "claim")])


    def test_a_returned_dispense_has_no_allowed_amount(self):
        self.payer_change(on=self.day(-1), amount="1")
        did, proc = self.dispensed(10, "2")
        self.assertEqual(DP.dispense_allowed(self.conn, 1, self.payer, proc, self.day()), 1000)
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Not collected")
        self.conn.commit()
        self.assertIsNone(DP.dispense_allowed(self.conn, 1, self.payer, proc, self.day()))

    def test_another_clinic_never_gets_an_allowed_amount_for_this_clinics_dispense(self):
        self.payer_change(on=self.day(-1), amount="1")
        _d, proc = self.dispensed(10, "2")
        drug = self.drug["Amoxicillin"]
        self.conn.execute("INSERT INTO payer_drug_prices (clinic_id, payer_id, drug_id, effective_from, unit_price_p, created_by) VALUES (2, ?, ?, ?, 50, 1)",
                          (self.payer, drug, self.day(-2)))
        self.conn.commit()
        self.assertIsNone(DP.dispense_allowed(self.conn, 2, self.payer, proc, self.day()))

    def test_a_true_or_false_is_not_taken_for_a_medicine_number(self):
        first = [name for name, rid in self.drug.items() if rid == 1][0]      # the medicine whose number is 1 is linked, so only the type check can refuse True
        self.linked(first, "2")
        self.refused(DP.schedule_clinic_price, self.conn, self.clinic, 1, True, "3", "2026-12-01")
        self.refused(DP.schedule_payer_price, self.conn, self.clinic, 1, self.payer, True, "1", "2026-12-01")


class Pages(T83.Pages):
    def setUp(self):
        super().setUp()
        self.payer = INS.save_payer(self.conn, self.clinic, 1, None, "Test scheme", "government", True, None, None, None)
        self.conn.commit()

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def day(self, offset=0):
        return (PH._today(self.clinic) + datetime.timedelta(days=offset)).isoformat()

    def test_a_manager_sets_a_dated_clinic_price_through_the_page_and_the_setup_page_shows_it(self):
        self.linked("Amoxicillin", "2")
        mgr = self.login("mgr")
        r = self.post(mgr, "/pharmacy/prices", {"drug_id": self.drug["Amoxicillin"], "effective_from": "2099-01-01", "unit_price": "3.5"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual([tuple(x) for x in self.sql("SELECT effective_from, unit_price_p FROM drug_price_changes")], [("2099-01-01", 350)])
        html = self.page(mgr, "/pharmacy/setup")
        self.assertIn("2099-01-01", html)
        self.assertIn("3.50", html)

    def test_a_manager_sets_and_removes_a_payer_price_through_the_pages(self):
        self.linked("Amoxicillin", "2")
        mgr = self.login("mgr")
        self.post(mgr, "/pharmacy/payer-prices", {"payer_id": self.payer, "drug_id": self.drug["Amoxicillin"], "effective_from": "2099-01-01", "unit_price": "1.20"})
        rows = self.sql("SELECT id, unit_price_p FROM payer_drug_prices")
        self.assertEqual([r["unit_price_p"] for r in rows], [120])
        html = self.page(mgr, "/pharmacy/setup")
        self.assertRegex(html, r"Test scheme, 2099-01-01: [^<]*1\.20")
        self.post(mgr, f"/pharmacy/payer-prices/{rows[0]['id']}/remove", {})
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM payer_drug_prices")[0]["n"], 0)

    def test_a_refused_price_shows_its_reason_and_stores_nothing(self):
        self.linked("Amoxicillin", "2")
        mgr = self.login("mgr")
        r = self.post(mgr, "/pharmacy/prices", {"drug_id": self.drug["Amoxicillin"], "effective_from": "soon", "unit_price": "3"}, follow_redirects=True)
        self.assertIn("year-month-day", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM drug_price_changes")[0]["n"], 0)

    def test_only_a_manager_can_change_prices(self):
        self.linked("Amoxicillin", "2")
        for user in ("dent", "desk"):
            c = self.login(user)
            for url in ("/pharmacy/prices", "/pharmacy/payer-prices", "/pharmacy/prices/1/remove", "/pharmacy/payer-prices/1/remove"):
                self.assertEqual(self.post(c, url, {}).status_code, 403, (user, url))

    def test_removing_a_price_that_is_not_there_is_a_404(self):
        mgr = self.login("mgr")
        self.assertEqual(self.post(mgr, "/pharmacy/prices/99999/remove", {}).status_code, 404)
        self.assertEqual(self.post(mgr, "/pharmacy/payer-prices/99999/remove", {}).status_code, 404)

    def test_the_setup_page_shows_the_price_for_today_and_a_price_not_yet_started(self):
        self.linked("Amoxicillin", "2")
        mgr = self.login("mgr")
        self.post(mgr, "/pharmacy/prices", {"drug_id": self.drug["Amoxicillin"], "effective_from": self.day(-3), "unit_price": "3"})
        self.post(mgr, "/pharmacy/prices", {"drug_id": self.drug["Amoxicillin"], "effective_from": self.day(30), "unit_price": "4"})
        html = self.page(mgr, "/pharmacy/setup")
        self.assertIn("Not yet", html)
        self.assertRegex(html, r"Price today[^<]*:\s*[^<]*3\.00")

    def test_a_price_that_starts_today_is_not_marked_as_not_yet_started(self):
        self.linked("Amoxicillin", "2")
        mgr = self.login("mgr")
        self.post(mgr, "/pharmacy/prices", {"drug_id": self.drug["Amoxicillin"], "effective_from": self.day(), "unit_price": "3"})
        self.post(mgr, "/pharmacy/payer-prices", {"payer_id": self.payer, "drug_id": self.drug["Amoxicillin"], "effective_from": self.day(), "unit_price": "1"})
        self.assertNotIn("Not yet", self.page(mgr, "/pharmacy/setup"))
        self.post(mgr, "/pharmacy/payer-prices", {"payer_id": self.payer, "drug_id": self.drug["Amoxicillin"], "effective_from": self.day(1), "unit_price": "1"})
        self.assertIn("Not yet", self.page(mgr, "/pharmacy/setup"))

    def test_the_payer_price_form_is_on_the_page_when_there_is_a_payer(self):
        self.linked("Amoxicillin", "2")
        html = self.page(self.login("mgr"), "/pharmacy/setup")
        self.assertIn("Save the payer price", html)

    def test_a_payer_that_is_switched_off_is_not_offered_on_the_page(self):
        self.linked("Amoxicillin", "2")
        mgr = self.login("mgr")
        INS.save_payer(self.conn, self.clinic, 1, None, "Dormant scheme", "insurer", False, None, None, None, active=False)
        self.conn.commit()
        html = self.page(mgr, "/pharmacy/setup")
        self.assertIn("Test scheme", html)
        self.assertNotIn("Dormant scheme", html)

    def test_staff_words_are_shown_as_plain_text(self):
        self.linked("Amoxicillin", "2")
        mgr = self.login("mgr")
        self.conn.execute("UPDATE payers SET name = '<b>Odd</b> scheme' WHERE id = ?", (self.payer,))
        self.conn.commit()
        self.post(mgr, "/pharmacy/payer-prices", {"payer_id": self.payer, "drug_id": self.drug["Amoxicillin"], "effective_from": "2099-01-01", "unit_price": "1"})
        html = self.page(mgr, "/pharmacy/setup")
        self.assertNotIn("<b>Odd</b>", html)
        self.assertIn("&lt;b&gt;Odd&lt;/b&gt; scheme", html)
