"""v0.151: blood charges. A manager sets a price for each blood product; a unit given, in full or stopped after the start, puts its price on the
person's account as finished work, once; a unit not used is not charged; a closed accounting period refuses the charge. All data here is made up."""
from tests.test_v149 import Svc as Base, at, hm
from tests.test_v115 import day, iso
from dental_os.services import bloodbank as BB, periodlock, transfusion as TR


class Svc(Base):
    def price(self, product="red_cells", text="250.00", user="mgr"):
        BB.set_price(self.conn, self.clinic, self.user(user), product, text)
        self.conn.commit()


class Prices(Svc):
    def test_set_prices(self):
        self.assertEqual(BB.prices(self.conn, 1), {p: 0 for p in BB.PRODUCTS})
        self.price()
        self.price("plasma", "80")
        self.price("red_cells", "300")
        self.assertEqual((BB.prices(self.conn, 1)["red_cells"], BB.prices(self.conn, 1)["plasma"], BB.prices(self.conn, 2)["red_cells"]), (30000, 8000, 0))
        self.assertEqual(self.conn.execute("SELECT updated_by FROM blood_prices WHERE product = 'red_cells'").fetchone()[0], self.user("mgr")["id"])
        self.conn.execute("UPDATE blood_prices SET updated_by = NULL")
        self.conn.commit()
        self.price("red_cells", "300")
        self.assertEqual(self.conn.execute("SELECT updated_by FROM blood_prices WHERE product = 'red_cells'").fetchone()[0], self.user("mgr")["id"])
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'blood_price.set' ORDER BY id").fetchone()[0], "red_cells")
        for args, words in ((("dent", "red_cells", "10"), "manager"), (("mgr", "blood", "10"), "product"), (("mgr", "red_cells", "abc"), "numbers"),
                            (("mgr", "red_cells", "-5"), "more than zero")):
            with self.assertRaises(BB.BloodError) as cm:
                BB.set_price(self.conn, self.clinic, self.user(args[0]), args[1], args[2])
            self.conn.rollback()
            self.assertIn(words, str(cm.exception), args)
        self.price("red_cells", "0")
        self.assertEqual(BB.prices(self.conn, 1)["red_cells"], 0)


class Charging(Svc):
    def test_given_is_charged_once(self):
        self.price()
        t, u = self.running()
        TR.finish(self.conn, self.clinic, self.user("asst"), t, "given", ended_at=hm(130), now=at(130 + 24 * 60))      # recorded the next day
        self.conn.commit()
        row = self.conn.execute("SELECT procedure_id, amount_p FROM transfusions WHERE id = ?", (t,)).fetchone()
        p = self.conn.execute("SELECT patient_id, status, fee_p, done_on, code_id, created_by FROM procedures WHERE id = ?", (row["procedure_id"],)).fetchone()
        self.assertEqual(p["created_by"], self.user("asst")["id"])
        code = self.conn.execute("SELECT code, name FROM procedure_codes WHERE id = ?", (p["code_id"],)).fetchone()
        self.assertEqual((row["amount_p"], tuple(p)[:4], tuple(code)), (25000, (1, "done", 25000, iso(0)), ("BLOOD", "Blood unit")))
        t2, u2 = self.issued(number="U-2", minute=150)
        self.check(t2, 152, number="U-2")
        self.obs(t2, 153)
        TR.start(self.conn, self.clinic, self.user("asst"), t2, hm(155), now=at(155))
        TR.finish(self.conn, self.clinic, self.user("asst"), t2, "stopped_reaction", ["fever"], hm(160), now=at(160))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM procedures WHERE code_id = ?", (p["code_id"],)).fetchone()[0], 2)

    def test_not_used_and_free_units(self):
        self.price("plasma", "80")
        t, u = self.running()                                           # red cells, no price set
        TR.finish(self.conn, self.clinic, self.user("asst"), t, "given", ended_at=hm(60), now=at(60))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT procedure_id, amount_p FROM transfusions WHERE id = ?", (t,)).fetchone()[:], (None, 0))
        self.price()
        t2, u2 = self.issued(number="U-2", minute=70)
        TR.not_used(self.conn, self.clinic, self.user("asst"), t2, now=at(80))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT procedure_id, amount_p FROM transfusions WHERE id = ?", (t2,)).fetchone()[:], (None, 0))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM procedures").fetchone()[0], 0)

    def test_closed_period(self):
        self.price()
        t, u = self.running()
        periodlock.set_lock(self.conn, self.clinic, self.user("mgr")["id"], iso(0), today=day(1).date())
        self.conn.commit()
        words = self.trefused(TR.finish, self.user("asst"), t, "given", ended_at=hm(60), now=at(60))
        self.assertTrue(words)
        self.assertEqual(self.conn.execute("SELECT outcome FROM transfusions WHERE id = ?", (t,)).fetchone()[0], "")


class Pages(Svc):
    def test_pages(self):
        mgr = self.login("mgr")
        self.post(mgr, "/blood/prices", {"product": "red_cells", "price": "250"})
        self.assertEqual(BB.prices(self.conn, 1)["red_cells"], 25000)
        page = self.page(mgr, "/blood")
        self.assertIn("Save the price", page)
        self.assertNotIn("Save the price", self.page(self.login("dent"), "/blood"))
        bad = self.post(self.login("dent"), "/blood/prices", {"product": "red_cells", "price": "1"}, follow_redirects=True)
        self.assertIn("Only a manager can set blood prices.", bad.get_data(as_text=True))
        t, u = self.running()
        TR.finish(self.conn, self.clinic, self.user("asst"), t, "given", ended_at=hm(60), now=at(60))
        self.conn.commit()
        self.assertIn("Charged", self.page(mgr, "/blood/patient/1"))
