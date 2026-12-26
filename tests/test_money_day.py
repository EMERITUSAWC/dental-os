"""One made-up clinic day, with every figure worked out by hand first.

The pilot passes only if takings, appointments and new patients match the old system. This builds a day with charges,
a discount, payments by every method, a voided payment, a refund and a double-click, then checks the takings report, the
patient balances and the side-by-side page against sums done on paper. All amounts are in pesewas (100 = GH₵1).

The day, by hand:

  Ama    work done 350.00 + 150.00 = 500.00. Paid cash 200.00 and mobile money 300.00.          Balance 0.
  Kofi   work done 1,200.00, birthday discount 120.00. Paid card 600.00 and bank transfer 480.00. Balance 0.
  Esi    work done 400.00. Paid cash 400.00, then the payment was voided (typed twice by mistake). Balance 400.00.
  Yaw    paid a cash deposit of 300.00, treatment cancelled, 100.00 refunded in cash.            Balance -200.00 (credit).
  Abena  insurance paid 250.00 towards 250.00 of work done.                                      Balance 0.
  Kwame  paid cash 999.00 YESTERDAY. Must not appear in today's takings.

  Cash         200 + 300 - 100 refund      = 400.00   (Esi's voided 400.00 is left out, Kwame's is yesterday)
  Mobile money 300.00
  Card         600.00
  Bank         480.00
  Insurance    250.00
  Takings      400 + 300 + 600 + 480 + 250 = 2,030.00 and 100.00 was refunded.
"""
import datetime
import tempfile
import unittest
from pathlib import Path

from dental_os import create_app, db as dbmod
from dental_os.services import billing, pilot, refunds
from dental_os.services import treatment as TR
from dental_os.services.timeutil import now_local

P = 100                                     # pesewas in a cedi


class OneDayOfMoney(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = create_app({"TESTING": True, "DATABASE": str(Path(cls.tmp.name) / "t.sqlite"), "SECRET_KEY": "test"})
        cls.db = dbmod.connect(cls.app.config["DATABASE"])
        db = cls.db
        db.execute("INSERT INTO clinics(name, whatsapp, country, currency, timezone, payment_methods) VALUES "
                   "('Money Clinic', '+233500000000', 'GH', 'GHS', 'Africa/Accra', 'cash,mobile_money,card,bank_transfer,insurance')")
        db.execute("INSERT INTO providers(clinic_id, name) VALUES (1, 'Dr One')")
        db.execute("INSERT INTO chairs(clinic_id, name) VALUES (1, 'Chair 1')")
        db.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (1, 'manager', 'Manager', 'manager', 'x')")
        cls.clinic = db.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        cls.day = now_local(cls.clinic["timezone"]).date()
        cls.yesterday = cls.day - datetime.timedelta(days=1)
        stamp = f"{cls.day.isoformat()} 12:00:00"
        cls.pid = {}
        for n, name in enumerate(("Ama", "Kofi", "Esi", "Yaw", "Abena", "Kwame")):
            cls.pid[name] = db.execute(
                "INSERT INTO patients(clinic_id, first_name, last_name, phone, created_at) VALUES (1, ?, 'Test', ?, ?)",
                (name, f"+23324000000{n}", stamp)).lastrowid
        # a patient registered yesterday must not count as a new patient today
        db.execute("UPDATE patients SET created_at = ? WHERE id = ?", (f"{cls.yesterday.isoformat()} 12:00:00", cls.pid["Kwame"]))
        for code, fee in (("A1", 350), ("A2", 150), ("B1", 1200), ("E1", 400), ("F1", 250)):
            db.execute("INSERT INTO procedure_codes(clinic_id, code, name, fee_p) VALUES (1, ?, ?, ?)", (code, code, fee * P))
        db.commit()
        cls.codes = {r["code"]: r["id"] for r in db.execute("SELECT id, code FROM procedure_codes")}

        def done(who, code, fee):
            proc = TR.add_planned(db, cls.clinic, 1, cls.pid[who], cls.codes[code], fee_p=fee * P)
            pid = proc if isinstance(proc, int) else proc["id"]
            TR.mark_done(db, cls.clinic, 1, pid)
            db.commit()

        done("Ama", "A1", 350)
        done("Ama", "A2", 150)
        done("Kofi", "B1", 1200)
        done("Esi", "E1", 400)
        done("Abena", "F1", 250)

        def pay(who, amount, method, ref=None):
            pay_id = billing.record_payment(db, cls.clinic, 1, cls.pid[who], amount * P, method, ref, desk=True)
            db.commit()
            return pay_id

        pay("Ama", 200, "cash")
        pay("Ama", 300, "mobile_money", "MM-1001")
        billing.add_adjustment(db, cls.clinic, 1, cls.pid["Kofi"], -120 * P, "birthday_offer")
        pay("Kofi", 600, "card", "CARD-77")
        pay("Kofi", 480, "bank_transfer", "BT-5")
        cls.esi_pay = pay("Esi", 400, "cash")
        billing.void_payment(db, 1, 1, cls.esi_pay, "Typed twice by mistake")
        pay("Yaw", 300, "cash")
        refunds.refund(db, cls.clinic, 1, cls.pid["Yaw"], 100 * P, "cash", "cancelled", today=cls.day)
        pay("Abena", 250, "insurance", "INS-9")
        # recorded yesterday: the database refuses to edit a payment, so it goes in as its own row with yesterday's date
        no = db.execute("SELECT MAX(receipt_no) + 1 FROM payments WHERE clinic_id = 1").fetchone()[0]
        db.execute("INSERT INTO payments(clinic_id, patient_id, amount_p, method, receipt_no, received_on, received_by) "
                   "VALUES (1, ?, ?, 'cash', ?, ?, 1)", (cls.pid["Kwame"], 999 * P, no, cls.yesterday.isoformat()))
        # appointments: three kept today, one missed today, one tomorrow
        for who, when, status, brk in (("Ama", "09:00", "scheduled", None), ("Kofi", "10:00", "complete", None),
                                       ("Abena", "11:00", "scheduled", None), ("Esi", "12:00", "broken", "missed")):
            db.execute("INSERT INTO appointments(clinic_id, patient_id, provider_id, chair_id, start_at, status, break_reason) "
                       "VALUES (1, ?, 1, 1, ?, ?, ?)",
                       (cls.pid[who], f"{cls.day.isoformat()} {when}", status, brk))
        db.execute("INSERT INTO appointments(clinic_id, patient_id, provider_id, chair_id, start_at, status) "
                   "VALUES (1, ?, 1, 1, ?, 'scheduled')",
                   (cls.pid["Yaw"], f"{(cls.day + datetime.timedelta(days=1)).isoformat()} 09:00"))
        db.commit()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp.cleanup()

    def test_takings_by_method_match_the_hand_sums(self):
        t = billing.daily_takings(self.db, 1, self.day.isoformat())
        self.assertEqual(t["by_method"]["cash"], 400 * P)
        self.assertEqual(t["by_method"]["mobile_money"], 300 * P)
        self.assertEqual(t["by_method"]["card"], 600 * P)
        self.assertEqual(t["by_method"]["bank_transfer"], 480 * P)
        self.assertEqual(t["by_method"]["insurance"], 250 * P)
        self.assertEqual(t["total"], 2030 * P)
        self.assertEqual(t["refunded"], 100 * P)

    def test_yesterdays_cash_stays_in_yesterday(self):
        t = billing.daily_takings(self.db, 1, self.yesterday.isoformat())
        self.assertEqual(t["total"], 999 * P)
        self.assertEqual(t["by_method"]["cash"], 999 * P)

    def test_the_voided_payment_is_listed_but_not_counted(self):
        t = billing.daily_takings(self.db, 1, self.day.isoformat())
        voided = [r for r in t["rows"] if r["voided"]]
        self.assertEqual([r["amount_p"] for r in voided], [400 * P])
        self.assertEqual(sum(t["by_method"].values()), t["total"])

    def test_every_patient_balance_matches_the_hand_sums(self):
        want = {"Ama": 0, "Kofi": 0, "Esi": 400 * P, "Yaw": -200 * P, "Abena": 0, "Kwame": -999 * P}
        got = {n: billing.totals(self.db, 1, self.pid[n])["balance"] for n in want}
        self.assertEqual(got, want)

    def test_charges_and_discount_add_up_on_the_account(self):
        k = billing.totals(self.db, 1, self.pid["Kofi"])
        self.assertEqual((k["charges"], k["adjustments"], k["paid"]), (1200 * P, -120 * P, 1080 * P))
        a = billing.totals(self.db, 1, self.pid["Ama"])
        self.assertEqual((a["charges"], a["paid"]), (500 * P, 500 * P))

    def test_money_in_less_money_out_equals_the_cash_in_the_drawer_story(self):
        # Everything every patient paid in (not voided) minus everything paid back, for the whole clinic, equals today's
        # takings plus yesterday's. If this drifts, a payment is being counted twice or lost.
        paid = self.db.execute("SELECT COALESCE(SUM(amount_p), 0) FROM payments WHERE voided = 0").fetchone()[0]
        back = self.db.execute("SELECT COALESCE(SUM(amount_p), 0) FROM refunds WHERE voided = 0").fetchone()[0]
        today = billing.daily_takings(self.db, 1, self.day.isoformat())["total"]
        before = billing.daily_takings(self.db, 1, self.yesterday.isoformat())["total"]
        self.assertEqual(paid - back, today + before)

    def test_a_second_click_does_not_take_the_money_twice(self):
        before = billing.daily_takings(self.db, 1, self.day.isoformat())["total"]
        with self.assertRaises(billing.BillingError):
            billing.record_payment(self.db, self.clinic, 1, self.pid["Ama"], 200 * P, "cash", None, desk=True)
        self.db.rollback()
        with self.assertRaises(billing.BillingError):
            billing.record_payment(self.db, self.clinic, 1, self.pid["Ama"], 300 * P, "mobile_money", "MM-1001", desk=True)
        self.db.rollback()
        self.assertEqual(billing.daily_takings(self.db, 1, self.day.isoformat())["total"], before)

    def test_a_refund_cannot_exceed_money_actually_paid_in(self):
        with self.assertRaises(refunds.RefundError):
            refunds.refund(self.db, self.clinic, 1, self.pid["Kwame"], 1000 * P, "cash", "overpaid", today=self.day)
        self.db.rollback()

    def test_the_side_by_side_page_gives_the_same_three_figures(self):
        ours = pilot.ours(self.db, self.clinic, self.day)
        self.assertEqual(ours, {"takings": 2030 * P, "appointments": 3, "new_patients": 5})

    def test_side_by_side_flags_a_wrong_old_figure_and_passes_a_right_one(self):
        old = {"takings": "2030.00", "appointments": "3", "new_patients": "5"}
        pilot.save_old_figures(self.db, self.clinic, 1, self.day, old, note="Old system agrees")
        self.db.commit()
        row = pilot.side_by_side(self.db, self.clinic)["days"][0]
        self.assertTrue(row["match"], row)
        pilot.save_old_figures(self.db, self.clinic, 1, self.day, {"takings": "2030.01"})
        self.db.commit()
        row = pilot.side_by_side(self.db, self.clinic)["days"][0]
        self.assertFalse(row["match"])
        self.assertEqual([c["same"] for c in row["cells"]], [False, True, True])


if __name__ == "__main__":
    unittest.main()
