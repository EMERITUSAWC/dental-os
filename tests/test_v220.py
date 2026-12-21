"""v0.220: a payer's price for a medicine. A manager gives a linked medicine a price per unit for one payer, from a given day. On a claim to
that payer a medicine line (a dispense, or the rest of one handed over later) is allowed at the payer's price on the day it was handed
over, times the quantity; a contracted payer's difference is written off as for any treatment. The person's account is still charged the
clinic's own price. All data here is made up."""
from tests import test_v219
from tests.test_v83 import Svc as Base
from dental_os.services import insurance as INS, owings as OW, pharmacy as PH

_ready = test_v219._ready


def _payers(self):
    _ready(self)
    self.a = INS.save_payer(self.conn, self.clinic, 1, None, "Demo Insurer", "insurer", True, None, None, None)
    self.b = INS.save_payer(self.conn, self.clinic, 1, None, "Demo Scheme", "employer", False, None, None, None)
    self.conn.commit()


class Prices(Base):
    setUp = _payers

    def set(self, payer, n, price, user="mgr"):
        pid = PH.set_payer_price(self.conn, self.clinic, self.user(user), self.amox, payer, self.day(n) if isinstance(n, int) else n, price)
        self.conn.commit()
        return pid

    def no_change(self, *a):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM drug_payer_prices ORDER BY id")]
        with self.assertRaises(PH.PharmacyError) as cm:
            PH.set_payer_price(self.conn, self.clinic, *a)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM drug_payer_prices ORDER BY id")], snap)
        return str(cm.exception)

    def test_a_payers_price_on_a_day(self):
        self.assertIsNone(PH.payer_price_on(self.conn, 1, self.amox, self.a, self.day(0)))
        self.set(self.a, 0, "1.5")
        self.set(self.a, 10, "1.8")
        self.set(self.b, 0, "2.2")
        on = lambda p, n: PH.payer_price_on(self.conn, 1, self.amox, p, self.day(n))
        self.assertEqual([on(self.a, -1), on(self.a, 0), on(self.a, 9), on(self.a, 10)], [None, self.price("1.5"), self.price("1.5"), self.price("1.8")])
        self.assertEqual(on(self.b, 0), self.price("2.2"))
        self.set(self.a, 0, "1.6")                                                                         # same payer and day: changed, not added
        self.assertEqual(on(self.a, 0), self.price("1.6"))
        self.assertEqual(len(PH.payer_prices(self.conn, 1, self.amox)), 3)
        self.assertEqual(PH.payer_prices(self.conn, 2), [])
        self.assertIsNone(PH.payer_price_on(self.conn, 2, self.amox, self.a, self.day(0)))

    def test_refusals_store_nothing(self):
        mgr = self.user("mgr")
        self.assertIn("Only a manager", self.no_change(self.user("dent"), self.amox, self.a, self.day(0), "1"))
        self.assertIn("Only a manager", self.no_change(None, self.amox, self.a, self.day(0), "1"))
        self.assertIn("Link the medicine", self.no_change(mgr, self.drug["Paracetamol"], self.a, self.day(0), "1"))
        first = self.conn.execute("SELECT id FROM payers WHERE id = 1 AND clinic_id = 1 AND active = 1").fetchone()
        for bad in (None, True if first else None, 99999, "1"):
            self.assertIn("Pick a payer", self.no_change(mgr, self.amox, bad, self.day(0), "1"), bad)
        other = INS.save_payer(self.conn, self.other, 1, None, "Other Insurer", "insurer", True, None, None, None)
        self.conn.commit()
        self.assertIn("Pick a payer", self.no_change(mgr, self.amox, other, self.day(0), "1"))
        self.conn.execute("UPDATE payers SET active = 0 WHERE id = ?", (self.b,))
        self.conn.commit()
        self.assertIn("Pick a payer", self.no_change(mgr, self.amox, self.b, self.day(0), "1"))
        for bad in ("", "2026-2-1", "20261231", "1999-12-31", None):
            self.assertIn("2026-12-31", self.no_change(mgr, self.amox, self.a, bad, "1"))
        for bad in ("", "abc", "-1"):
            self.no_change(mgr, self.amox, self.a, self.day(0), bad)

    def test_removing_and_the_audit(self):
        pid = self.set(self.a, 0, "1")
        for user, cl, bad in (("dent", self.clinic, pid), ("mgr", self.other, pid), ("mgr", self.clinic, None), ("mgr", self.clinic, True)):
            with self.assertRaises(PH.PharmacyError):
                PH.remove_payer_price(self.conn, cl, self.user(user), bad)
            self.conn.rollback()
        PH.remove_payer_price(self.conn, self.clinic, self.user("mgr"), pid)
        self.conn.commit()
        self.assertEqual(PH.payer_prices(self.conn, 1), [])
        acts = [(r["action"], r["detail"]) for r in self.conn.execute(
            "SELECT action, detail FROM audit_log WHERE action LIKE 'pharmacy.payer%' ORDER BY id")]
        want = f"payer {self.a} from {self.day(0)}"
        self.assertEqual(acts, [("pharmacy.payer_price", want), ("pharmacy.payer_price_remove", want)])


class Claims(Base):
    setUp = _payers
    set = Prices.set

    def cover(self, payer, pct):
        INS.add_cover(self.conn, self.clinic, 1, 1, payer, "M-1", None, pct, 5000000, None, None)
        self.conn.commit()
        return self.conn.execute("SELECT MAX(id) FROM patient_cover").fetchone()[0]

    def dispensed(self, qty=10):
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], qty)
        self.conn.commit()
        return self.conn.execute("SELECT procedure_id FROM dispenses WHERE id = ?", (did,)).fetchone()[0]

    def claim(self, cover, procs):
        cid = INS.create_claim(self.conn, self.clinic, 1, 1, cover, procs)
        self.conn.commit()
        return [tuple(r) for r in self.conn.execute("SELECT fee_p, allowed_p, estimate_p FROM claim_items WHERE claim_id = ? ORDER BY id", (cid,))]

    def test_a_claim_uses_the_payers_price_for_the_medicine(self):
        cover = self.cover(self.a, 80)
        self.set(self.a, 0, "1.5")
        proc = self.dispensed(10)                                                                         # 10 at the clinic's 2: 20 on the account
        self.assertEqual(self.balance(), self.price("20"))
        self.assertEqual(PH.payer_allowed(self.conn, 1, self.a, proc, self.day(0)), self.price("15"))
        self.assertEqual(self.claim(cover, [proc]), [(self.price("20"), self.price("15"), self.price("12"))])
        self.assertEqual(self.balance(), self.price("20"))                                                # the account is unchanged

    def test_the_price_on_the_day_it_was_handed_over_counts(self):
        cover = self.cover(self.a, 100)
        self.set(self.a, -5, "1")
        self.set(self.a, 0, "3")
        proc = self.dispensed(10)
        self.conn.execute("UPDATE procedures SET done_on = ? WHERE id = ?", (self.day(-1), proc))          # handed over yesterday
        self.conn.commit()
        self.assertEqual(self.claim(cover, [proc]), [(self.price("20"), self.price("10"), self.price("10"))])

    def test_no_payer_price_keeps_the_usual_allowed_amount(self):
        cover = self.cover(self.a, 80)
        self.set(self.b, 0, "1")                                                                          # another payer's price does not count
        self.set(self.a, 1, "1")                                                                          # nor one that starts tomorrow
        proc = self.dispensed(10)
        self.assertIsNone(PH.payer_allowed(self.conn, 1, self.a, proc, self.day(0)))
        self.assertEqual(self.claim(cover, [proc]), [(self.price("20"), self.price("20"), self.price("16"))])

    def test_other_work_is_not_touched(self):
        self.assertIsNone(PH.payer_allowed(self.conn, 1, self.a, 99999, self.day(0)))
        proc = self.dispensed(10)
        self.set(self.a, 0, "1")
        self.assertIsNone(PH.payer_allowed(self.conn, 2, self.a, proc, self.day(0)))                      # another clinic's lookup finds nothing

    def test_the_rest_handed_over_later_uses_the_payers_price_too(self):
        cover = self.cover(self.a, 100)
        self.set(self.a, 0, "1")
        _rx, items = self.rx("Amoxicillin")
        did, oid = OW.part_dispense(self.conn, self.clinic, self.user("dent"), items[0], 6, 4)
        OW.supply(self.conn, self.clinic, self.user("dent"), oid)
        self.conn.commit()
        first = self.conn.execute("SELECT procedure_id FROM dispenses WHERE id = ?", (did,)).fetchone()[0]
        rest = self.conn.execute("SELECT procedure_id FROM dispense_owings WHERE id = ?", (oid,)).fetchone()[0]
        self.assertEqual(self.claim(cover, [first, rest]), [(self.price("12"), self.price("6"), self.price("6")),
                                                            (self.price("8"), self.price("4"), self.price("4"))])

    def test_a_second_payer_sees_the_main_payers_medicine_price(self):
        main = self.cover(self.a, 80)
        second = self.cover(self.b, 100)
        self.set(self.a, 0, "1")
        proc = self.dispensed(10)                                                                         # fee 20; main allows 10, pays 8, writes off 10
        self.claim(main, [proc])
        self.conn.execute("UPDATE claims SET status = 'submitted'")
        self.conn.commit()
        self.assertEqual(self.claim(second, [proc]), [(self.price("20"), self.price("20"), self.price("2"))])

    def test_the_second_payer_before_the_main_claim_also_uses_it(self):
        self.cover(self.a, 80)
        second = self.cover(self.b, 100)
        self.set(self.a, 0, "1")
        proc = self.dispensed(10)
        self.assertEqual(self.claim(second, [proc]), [(self.price("20"), self.price("20"), self.price("2"))])


class Pages(Base):
    setUp = _payers

    def test_the_setup_page(self):
        mgr, dent = self.login("mgr"), self.login("dent")
        page = self.page(mgr, "/pharmacy/setup")
        self.assertIn("Payer prices", page)
        self.assertIn("Demo Insurer", page)
        r = self.post(mgr, "/pharmacy/payer-price", {"drug_id": self.amox, "payer_id": self.a, "effective_from": self.day(0), "unit_price": "1.25"},
                      follow_redirects=True)
        self.assertIn("The payer&#39;s price is saved.", r.get_data(as_text=True))
        self.assertEqual(PH.payer_price_on(self.conn, 1, self.amox, self.a, self.day(0)), self.price("1.25"))
        r = self.post(mgr, "/pharmacy/payer-price", {"drug_id": self.amox, "payer_id": "x", "effective_from": self.day(0), "unit_price": "1"},
                      follow_redirects=True)
        self.assertIn("Pick a payer from the list.", r.get_data(as_text=True))
        self.assertEqual(self.post(dent, "/pharmacy/payer-price", {"drug_id": self.amox, "payer_id": self.a, "effective_from": self.day(0),
                                                                  "unit_price": "1"}).status_code, 403)
        pid = self.conn.execute("SELECT id FROM drug_payer_prices").fetchone()[0]
        self.assertEqual(self.post(dent, f"/pharmacy/payer-price/{pid}/remove").status_code, 403)
        r = self.post(mgr, f"/pharmacy/payer-price/{pid}/remove", follow_redirects=True)
        self.assertIn("The payer&#39;s price is removed.", r.get_data(as_text=True))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM drug_payer_prices").fetchone()[0], 0)

    def test_no_payers_no_form_and_french(self):
        self.conn.execute("UPDATE payers SET active = 0")
        self.conn.execute("UPDATE users SET language = 'fr' WHERE username = 'mgr'")
        self.conn.commit()
        page = self.page(self.login("mgr"), "/pharmacy/setup")
        self.assertNotIn("/pharmacy/payer-price", page)
        self.conn.execute("UPDATE payers SET active = 1")
        self.conn.commit()
        self.assertIn("Prix par organisme payeur", self.page(self.login("mgr"), "/pharmacy/setup"))


del test_v219
