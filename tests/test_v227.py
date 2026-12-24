"""v0.227: an anaesthetic drug can be taken from stock. The clinician picks a consumable on the theatre price list and how many; the use is
recorded as any theatre item (stock down from the soonest-expiring batch, any price on the account) and the drug line keeps it. All data here
is made up."""
from tests.test_v162 import Svc as Base
from tests.test_v87 import mins, stamp
from dental_os.services import anaesthesia as AN, billing, money, stock as ST, theatreitems as TI


def _ready(self):
    Base.setUp(self)
    self.propofol = ST.save_item(self.conn, self.clinic, 1, None, "Propofol 200 mg ampoule", unit="ampoule")
    self.hip = ST.save_item(self.conn, self.clinic, 1, None, "Hip stem size 3", unit="each")
    ST.move(self.conn, self.clinic, 1, self.propofol, "receive", 10, unit_cost_p=50, batch_no="P1")
    TI.set_price(self.conn, self.clinic, self.user("mgr"), self.propofol, "consumable", "4")
    TI.set_price(self.conn, self.clinic, self.user("mgr"), self.hip, "implant", "500")
    self.conn.commit()


class Stock(Base):
    setUp = _ready

    def p(self, text):
        return money.parse_money(text, self.clinic["currency"])

    def test_a_drug_from_stock(self):
        cid = self.started()
        a = self.user("asst")
        did = AN.add_drug(self.conn, self.clinic, a, cid, "Propofol", "150 mg", at=stamp(mins(58)), now=mins(59), item_id=self.propofol, qty=2)
        self.conn.commit()
        use = self.conn.execute("SELECT u.* FROM theatre_item_uses u JOIN anaesthetic_drugs d ON d.theatre_use_id = u.id WHERE d.id = ?", (did,)).fetchone()
        self.assertEqual((use["item_id"], use["qty"], use["case_id"], use["status"]), (self.propofol, 2, cid, "used"))
        self.assertEqual(ST.level(self.conn, 1, self.propofol), 8)
        self.assertEqual(billing.totals(self.conn, 1, 1)["balance"], self.p("8"))
        d = AN.for_case(self.conn, self.clinic, cid)["drugs"][0]
        self.assertEqual((d["drug"], d["stock_qty"], d["stock_item"], d["stock_status"]), ("Propofol", 2, "Propofol 200 mg ampoule", "used"))
        TI.take_back(self.conn, self.clinic, self.user("mgr"), use["id"], "Recorded twice")
        self.conn.commit()
        self.assertEqual(ST.level(self.conn, 1, self.propofol), 10)
        self.assertEqual(AN.for_case(self.conn, self.clinic, cid)["drugs"][0]["stock_status"], "returned")

    def test_without_stock_as_before(self):
        cid = self.started()
        AN.add_drug(self.conn, self.clinic, self.user("asst"), cid, "Fentanyl", "100 mcg", at=stamp(mins(58)), now=mins(59))
        self.conn.commit()
        d = AN.for_case(self.conn, self.clinic, cid)["drugs"][0]
        self.assertEqual((d["theatre_use_id"], d["stock_item"]), (None, None))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM theatre_item_uses").fetchone()[0], 0)

    def test_refusals_store_nothing(self):
        cid = self.started()
        a = self.user("asst")
        tabs = ("anaesthetic_drugs", "theatre_item_uses", "stock_moves", "procedures")

        def no(**kw):
            snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
            with self.assertRaises(AN.TheatreError) as cm:
                AN.add_drug(self.conn, self.clinic, a, cid, "Propofol", "150 mg", at=stamp(mins(58)), now=mins(59), **kw)
            self.conn.rollback()
            self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
            return str(cm.exception)

        for bad in (self.hip, 99999, True, -1):
            self.assertIn("Pick a consumable", no(item_id=bad, qty=1))
        for bad in (None, 0, 1000, "2"):
            self.assertIn("how many", no(item_id=self.propofol, qty=bad))
        self.assertNotEqual(no(item_id=self.propofol, qty=11), "")                                       # more than in stock
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.propofol, "consumable", "4", active=False)
        self.conn.commit()
        self.assertIn("Pick a consumable", no(item_id=self.propofol, qty=1))


class Pages(Base):
    setUp = _ready

    def test_the_page(self):
        cid = self.started()
        asst = self.login("asst")
        page = self.page(asst, f"/theatre/case/{cid}/anaesthesia")
        self.assertIn("Taken from stock", page)
        self.assertIn("Propofol 200 mg ampoule", page)
        self.assertNotIn(">Hip stem size 3<", page)
        self.post(asst, f"/theatre/case/{cid}/anaesthesia/drug", {"drug": "Propofol", "dose": "150 mg", "item_id": str(self.propofol), "qty": "1"})
        self.assertEqual(ST.level(self.conn, 1, self.propofol), 9)
        self.assertIn("1 of Propofol 200 mg ampoule from stock", self.page(asst, f"/theatre/case/{cid}/anaesthesia"))
        self.post(asst, f"/theatre/case/{cid}/anaesthesia/drug", {"drug": "Fentanyl", "dose": "100 mcg", "item_id": "", "qty": "1"})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM anaesthetic_drugs").fetchone()[0], 2)
        self.assertEqual(ST.level(self.conn, 1, self.propofol), 9)
