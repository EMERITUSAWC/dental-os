"""v0.219: a medicine's price from a given day. A manager adds a dated price for a linked medicine; a dispense on or after that day is charged
at it, a dispense before it keeps the price on the link. The same day again changes that price, and a dated price can be removed. The price
of a dispense already made never changes. All data here is made up."""
import datetime

from tests import test_v83
from tests.test_v83 import Svc as Base
from dental_os.services import pharmacy as PH


def _ready(self):
    Base.setUp(self)
    self.today = PH._today(self.clinic)
    self.day = lambda n: (self.today + datetime.timedelta(days=n)).isoformat()
    self.item = self.linked(price="2")
    self.amox = self.drug["Amoxicillin"]
    self.conn.commit()


class Dated(Base):
    setUp = _ready

    def schedule(self, n, price, user="mgr", drug=None):
        pid = PH.schedule_price(self.conn, self.clinic, self.user(user), drug or self.amox, self.day(n) if isinstance(n, int) else n, price)
        self.conn.commit()
        return pid

    def no_change(self, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM drug_price_changes ORDER BY id")]
        with self.assertRaises(PH.PharmacyError) as cm:
            PH.schedule_price(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM drug_price_changes ORDER BY id")], snap)
        return str(cm.exception)

    def test_the_price_on_a_day(self):
        self.assertEqual(PH.price_on(self.conn, 1, self.amox, self.day(0)), self.price("2"))
        self.schedule(5, "3")
        self.schedule(10, "4")
        on = lambda n: PH.price_on(self.conn, 1, self.amox, self.day(n))
        self.assertEqual([on(4), on(5), on(9), on(10), on(400)], [self.price(p) for p in ("2", "3", "3", "4", "4")])
        self.schedule(5, "3.5")                                                                           # the same day again changes it
        self.assertEqual(on(5), self.price("3.5"))
        self.assertEqual(len(PH.price_changes(self.conn, 1, self.amox)), 2)
        self.assertIsNone(PH.price_on(self.conn, 1, self.drug["Paracetamol"], self.day(0)))               # not linked
        self.assertEqual(PH.price_on(self.conn, 2, self.amox, self.day(5)), None)                         # another clinic sees nothing

    def test_refusals_store_nothing(self):
        mgr = self.user("mgr")
        self.assertIn("Only a manager", self.no_change(self.user("dent"), self.amox, self.day(1), "3"))
        self.assertIn("Only a manager", self.no_change(None, self.amox, self.day(1), "3"))
        self.assertIn("Link the medicine", self.no_change(mgr, self.drug["Paracetamol"], self.day(1), "3"))
        self.assertIn("Link the medicine", self.no_change(mgr, None, self.day(1), "3"))
        first = self.conn.execute("SELECT id, name FROM drugs WHERE id = 1").fetchone()                  # True would read as medicine 1
        if first["id"] != self.amox:
            self.linked(drug=first["name"])
        self.assertIn("Link the medicine", self.no_change(mgr, True, self.day(1), "3"))
        for bad in ("", "2026-13-01", "2026-2-1", "20261231", "1999-12-31", "tomorrow", None, " ", "2026-02-30"):
            self.assertIn("2026-12-31", self.no_change(mgr, self.amox, bad, "3"), bad)
        for bad in ("", "abc", "-1"):
            self.no_change(mgr, self.amox, self.day(1), bad)
        self.schedule(1, "0")                                                                             # free from a day is allowed
        self.assertEqual(PH.price_on(self.conn, 1, self.amox, self.day(1)), 0)

    def test_dispensing_uses_the_price_in_force_today(self):
        self.schedule(1, "5")                                                                             # not yet
        _rx, items = self.rx("Amoxicillin", "Amoxicillin")
        d1 = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        self.schedule(0, "3")                                                                             # from today
        d2 = PH.dispense(self.conn, self.clinic, self.user("dent"), items[1], 10)
        amount = lambda d: self.conn.execute("SELECT unit_price_p, amount_p FROM dispenses WHERE id = ?", (d,)).fetchone()
        self.assertEqual(tuple(amount(d1)), (self.price("2"), self.price("20")))
        self.assertEqual(tuple(amount(d2)), (self.price("3"), self.price("30")))
        self.assertEqual(self.balance(), self.price("50"))
        self.schedule(-30, "9")                                                                           # an older dated price is overtaken by today's
        self.schedule(0, "1")
        self.assertEqual(tuple(amount(d2)), (self.price("3"), self.price("30")))                          # a dispense already made never changes

    def test_the_queue_shows_todays_price(self):
        self.rx("Amoxicillin")
        self.schedule(0, "7")
        row = [r for r in PH.waiting(self.conn, self.clinic) if r["name"] == "Amoxicillin"][0]
        self.assertEqual(row["unit_price_p"], self.price("7"))

    def test_removing_and_the_audit(self):
        pid = self.schedule(0, "6")
        with self.assertRaises(PH.PharmacyError):
            PH.remove_price_change(self.conn, self.clinic, self.user("dent"), pid)
        self.conn.rollback()
        with self.assertRaises(PH.PharmacyError):
            PH.remove_price_change(self.conn, self.other, self.user("mgr"), pid)                         # another clinic cannot find it
        self.conn.rollback()
        for bad in (None, True, "1", 99999):
            with self.assertRaises(PH.PharmacyError):
                PH.remove_price_change(self.conn, self.clinic, self.user("mgr"), bad)
            self.conn.rollback()
        PH.remove_price_change(self.conn, self.clinic, self.user("mgr"), pid)
        self.conn.commit()
        self.assertEqual(PH.price_on(self.conn, 1, self.amox, self.day(0)), self.price("2"))
        acts = [(r["action"], r["detail"]) for r in self.conn.execute(
            "SELECT action, detail FROM audit_log WHERE action LIKE 'pharmacy.price%' ORDER BY id")]
        self.assertEqual(acts, [("pharmacy.price_change", self.day(0)), ("pharmacy.price_change_remove", self.day(0))])


class Pages(Base):
    setUp = _ready
    schedule = Dated.schedule

    def test_the_setup_page(self):
        mgr, dent = self.login("mgr"), self.login("dent")
        page = self.page(mgr, "/pharmacy/setup")
        self.assertIn("Price from a given day", page)
        r = self.post(mgr, "/pharmacy/price", {"drug_id": self.amox, "effective_from": self.day(0), "unit_price": "4"}, follow_redirects=True)
        self.assertIn("The price change is saved.", r.get_data(as_text=True))
        self.assertEqual(PH.price_on(self.conn, 1, self.amox, self.day(0)), self.price("4"))
        page = self.page(mgr, "/pharmacy/setup")
        self.assertIn(self.day(0), page)
        r = self.post(mgr, "/pharmacy/price", {"drug_id": self.amox, "effective_from": "soon", "unit_price": "4"}, follow_redirects=True)
        self.assertIn("2026-12-31", r.get_data(as_text=True))
        self.assertEqual(self.post(dent, "/pharmacy/price", {"drug_id": self.amox, "effective_from": self.day(1), "unit_price": "1"}).status_code, 403)
        pid = self.conn.execute("SELECT id FROM drug_price_changes").fetchone()[0]
        self.assertEqual(self.post(dent, f"/pharmacy/price/{pid}/remove").status_code, 403)
        r = self.post(mgr, f"/pharmacy/price/{pid}/remove", follow_redirects=True)
        self.assertIn("The price change is removed.", r.get_data(as_text=True))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM drug_price_changes").fetchone()[0], 0)

    def test_a_future_price_is_marked_and_the_french_page_works(self):
        self.schedule(3, "8")
        mgr = self.login("mgr")
        page = self.page(mgr, "/pharmacy/setup")
        self.assertIn(self.day(3), page)
        self.assertIn("Not yet", page)
        self.conn.execute("UPDATE users SET language = 'fr' WHERE username = 'mgr'")
        self.conn.commit()
        page = self.page(self.login("mgr"), "/pharmacy/setup")
        self.assertIn("Prix à partir d&#39;une date", page)


del test_v83
