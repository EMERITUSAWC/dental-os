"""v0.229: the controlled drugs register. A manager puts a stock item on the register; every stock move of it is a line with the running
balance; a second member of the clinical staff witnesses each line, never the person who made it; a stock check is confirmed by a second
person; a clinic can set how often each item is checked. All data here is made up."""
import datetime

from tests.test_v83 import Svc as Base
from dental_os.services import cdregister as CD, pharmacy as PH, stock as ST

NOW = datetime.datetime(2026, 12, 8, 10, 0)


def _ready(self):
    Base.setUp(self)
    self.item = self.stock_item("Morphine 10 mg ampoule", have=20)                                     # received by the manager (user 1)
    self.conn.commit()


class Register(Base):
    setUp = _ready

    def no(self, fn, *a, **kw):
        tabs = ("cd_items", "cd_witnesses", "cd_checks", "cd_settings", "audit_log")
        self.conn.commit()
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY 1")]
        with self.assertRaises(CD.CDError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY 1")], snap)
        return str(cm.exception)

    def add(self, item=None):
        CD.add_item(self.conn, self.clinic, self.user("mgr"), item or self.item, now=NOW)
        self.conn.commit()

    def use(self, qty, who="dent"):
        mid = ST.move(self.conn, self.clinic, self.user(who)["id"], self.item, "use", qty)
        self.conn.commit()
        return mid

    def test_putting_an_item_on_the_register(self):
        self.assertIn("Only a manager", self.no(CD.add_item, self.user("dent"), self.item, now=NOW))
        for bad in (None, True, 99999, "1"):
            self.assertIn("not found", self.no(CD.add_item, self.user("mgr"), bad, now=NOW))
        theirs = ST.save_item(self.conn, self.other, 1, None, "Their morphine", unit="ampoule")
        self.assertIn("not found", self.no(CD.add_item, self.user("mgr"), theirs, now=NOW))
        off = self.stock_item("Pethidine 50 mg", have=0)
        self.conn.execute("UPDATE stock_items SET active = 0 WHERE id = ?", (off,))
        self.assertIn("switched off", self.no(CD.add_item, self.user("mgr"), off, now=NOW))
        self.add()
        self.assertIn("already on the register", self.no(CD.add_item, self.user("mgr"), self.item, now=NOW))
        self.assertEqual([i["id"] for i in CD.items(self.conn, self.clinic, now=NOW)], [self.item])
        self.assertEqual(CD.items(self.conn, self.other, now=NOW), [])
        self.assertNotIn(self.item, [r["id"] for r in CD.other_items(self.conn, 1)])
        self.assertEqual(self.conn.execute("SELECT action, detail FROM audit_log WHERE action = 'cd.add'").fetchone()[1], "")

    def test_an_item_linked_to_a_controlled_medicine_should_be_on_it(self):
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], self.item, "2")
        self.conn.commit()
        self.assertEqual(CD.should_be_on(self.conn, 1), [])
        self.conn.execute("UPDATE drugs SET controlled = 1 WHERE id = ?", (self.drug["Amoxicillin"],))
        self.conn.commit()
        self.assertEqual([r["id"] for r in CD.should_be_on(self.conn, 1)], [self.item])
        self.assertEqual(CD.should_be_on(self.conn, 2), [])
        self.add()
        self.assertEqual(CD.should_be_on(self.conn, 1), [])

    def test_lines_and_the_running_balance(self):
        with self.assertRaises(CD.CDError) as cm:
            CD.lines(self.conn, 1, self.item)
        self.assertIn("not on the controlled drugs register", str(cm.exception))
        self.add()
        self.use(3)
        self.use(2, who="asst")
        rows = CD.lines(self.conn, 1, self.item)
        self.assertEqual([(r["kind"], r["qty"], r["balance"]) for r in rows], [("receive", 20, 20), ("use", -3, 17), ("use", -2, 15)])
        self.assertEqual([r["made_name"] for r in rows], ["Mgr", "Dent", "Asst"])
        self.assertEqual([r["before_register"] for r in rows], [True, False, False])                   # the delivery came before
        self.assertEqual(len(CD.unwitnessed(self.conn, 1)), 2)
        self.assertEqual(CD.unwitnessed(self.conn, 2), [])
        with self.assertRaises(CD.CDError):
            CD.lines(self.conn, 2, self.item)
        self.assertEqual(CD.items(self.conn, self.clinic, now=NOW)[0]["balance"], 15)

    def test_a_dispense_of_a_controlled_medicine_is_a_line(self):
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], self.item, "2")
        self.conn.execute("UPDATE drugs SET controlled = 1 WHERE id = ?", (self.drug["Amoxicillin"],))
        self.add()
        _rx, items = self.rx("Amoxicillin")
        PH.dispense(self.conn, self.clinic, self.user("mgr"), items[0], 5)
        self.conn.commit()
        rows = CD.lines(self.conn, 1, self.item)
        self.assertEqual(rows[-1]["balance"], 15)
        name = self.conn.execute("SELECT first_name || ' ' || last_name FROM patients WHERE id = 1").fetchone()[0]
        self.assertEqual([(r["source"], r["patient_id"], r["patient_name"]) for r in rows], [(None, None, ""), ("dispense", 1, name)])
        page = self.page(self.login("dent"), f"/cd/item/{self.item}")
        self.assertIn(name, page)
        self.assertIn("/patients/1", page)

    def test_witnessing(self):
        self.add()
        first = self.conn.execute("SELECT id FROM stock_moves WHERE item_id = ?", (self.item,)).fetchone()[0]
        used = self.use(3)
        self.assertIn("cannot witness it", self.no(CD.witness, self.user("dent"), used, now=NOW))
        self.assertIn("Only clinical staff", self.no(CD.witness, self.user("desk"), used, now=NOW))
        for bad in (None, True, 99999, str(used)):
            self.assertIn("not found", self.no(CD.witness, self.user("asst"), bad, now=NOW))
        with self.assertRaises(CD.CDError):
            CD.witness(self.conn, self.other, self.user("asst"), used, now=NOW)                         # another clinic
        self.conn.rollback()
        plain = self.stock_item("Gloves", have=5)
        self.conn.commit()
        glove = self.conn.execute("SELECT id FROM stock_moves WHERE item_id = ?", (plain,)).fetchone()[0]
        self.assertIn("not found", self.no(CD.witness, self.user("asst"), glove, now=NOW))           # not on the register
        self.assertIn("before the item was on the register", self.no(CD.witness, self.user("dent"), first, now=NOW))
        later = self.use(1, who="asst")
        CD.witness(self.conn, self.clinic, self.user("asst"), used, now=NOW)
        CD.witness(self.conn, self.clinic, self.user("dent"), later, now=NOW)
        self.conn.commit()
        self.assertIn("already witnessed", self.no(CD.witness, self.user("mgr"), used, now=NOW))
        rows = CD.lines(self.conn, 1, self.item)
        self.assertEqual([(r["witness_name"], r["witnessed_at"]) for r in rows], [(None, None), ("Asst", "2026-12-08 10:00"), ("Dent", "2026-12-08 10:00")])
        self.assertEqual(CD.unwitnessed(self.conn, 1), [])
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'cd.witness' ORDER BY id")], ["use", "use"])

    def test_a_stock_check(self):
        self.add()
        self.use(3)
        for bad in (None, True, -1, 1000000, "17", 1.5):
            self.assertIn("whole number", self.no(CD.check, self.user("dent"), self.item, bad, now=NOW))
        self.assertIn("Only clinical staff", self.no(CD.check, self.user("desk"), self.item, 17, now=NOW))
        self.assertIn("not on the controlled drugs register", self.no(CD.check, self.user("dent"), 99999, 17, now=NOW))
        with self.assertRaises(CD.CDError):
            CD.check(self.conn, self.other, self.user("dent"), self.item, 17, now=NOW)
        self.conn.rollback()
        k = CD.check(self.conn, self.clinic, self.user("dent"), self.item, 17, now=NOW)
        self.conn.commit()
        self.assertIn("waiting to be confirmed", self.no(CD.check, self.user("asst"), self.item, 17, now=NOW))
        self.assertIn("not the person who counted", self.no(CD.confirm, self.user("dent"), k, now=NOW))
        self.assertIn("Only clinical staff", self.no(CD.confirm, self.user("desk"), k, now=NOW))
        for bad in (None, True, 99999):
            self.assertIn("not found", self.no(CD.confirm, self.user("asst"), bad, now=NOW))
        with self.assertRaises(CD.CDError):
            CD.confirm(self.conn, self.other, self.user("asst"), k, now=NOW)
        self.conn.rollback()
        self.assertIsNone(CD.last_check(self.conn, 1, self.item))                                       # not counted until confirmed
        CD.confirm(self.conn, self.clinic, self.user("asst"), k, now=NOW - datetime.timedelta(hours=1))  # never before the count
        self.conn.commit()
        self.assertIn("already confirmed", self.no(CD.confirm, self.user("mgr"), k, now=NOW))
        last = CD.last_check(self.conn, 1, self.item)
        self.assertEqual((last["book_qty"], last["counted_qty"], last["confirmed_at"]), (17, 17, "2026-12-08 10:00"))
        k2 = CD.check(self.conn, self.clinic, self.user("asst"), self.item, 16, now=NOW + datetime.timedelta(days=1))
        CD.confirm(self.conn, self.clinic, self.user("mgr"), k2, now=NOW + datetime.timedelta(days=1))
        self.conn.commit()
        row = CD.checks(self.conn, 1, self.item)[0]
        self.assertEqual((row["book_qty"], row["counted_qty"], row["checked_name"], row["confirmed_name"]), (17, 16, "Asst", "Mgr"))
        self.assertEqual(ST.level(self.conn, 1, self.item), 17)                                          # a check never changes the stock
        acts = [tuple(r) for r in self.conn.execute("SELECT action, detail FROM audit_log WHERE action IN ('cd.check', 'cd.confirm') ORDER BY id")]
        self.assertEqual(acts, [("cd.check", "match"), ("cd.confirm", "match"), ("cd.check", "differs"), ("cd.confirm", "differs")])

    def test_the_database_keeps_the_rules(self):
        self.add()
        k = CD.check(self.conn, self.clinic, self.user("dent"), self.item, 20, now=NOW)
        self.conn.commit()
        for sql, args in (("UPDATE cd_checks SET confirmed_by = checked_by, confirmed_at = '2026-12-08 10:00' WHERE id = ?", (k,)),
                          ("UPDATE cd_checks SET confirmed_by = 3 WHERE id = ?", (k,)),
                          ("INSERT INTO cd_checks(clinic_id, item_id, book_qty, counted_qty, checked_by, checked_at) VALUES (1, ?, 1, 1, 3, 'x')", (self.item,)),
                          ("INSERT INTO cd_items(clinic_id, item_id, added_by, added_at) VALUES (1, ?, 1, 'x')", (self.item,)),
                          ("INSERT INTO cd_settings(clinic_id, check_every_days) VALUES (2, 32)", ())):
            with self.assertRaises(Exception):
                self.conn.execute(sql, args)
            self.conn.rollback()

    def test_how_often_and_when_a_check_is_due(self):
        self.add()
        self.assertFalse(CD.items(self.conn, self.clinic, now=NOW)[0]["check_due"])                    # no interval: never due
        self.assertIn("Only a manager", self.no(CD.set_interval, self.user("dent"), "7"))
        for bad in ("0", "32", "seven", "7.5", None, "-1"):
            self.assertIn("1 to 31", self.no(CD.set_interval, self.user("mgr"), bad))
        CD.set_interval(self.conn, self.clinic, self.user("mgr"), " 7 ")
        self.conn.commit()
        self.assertEqual((CD.interval(self.conn, 1), CD.interval(self.conn, 2)), (7, None))
        self.assertTrue(CD.items(self.conn, self.clinic, now=NOW)[0]["check_due"])                     # never checked
        k = CD.check(self.conn, self.clinic, self.user("dent"), self.item, 20, now=NOW)
        CD.confirm(self.conn, self.clinic, self.user("asst"), k, now=NOW)
        self.conn.commit()
        due = lambda d, m=0: CD.items(self.conn, self.clinic, now=NOW + datetime.timedelta(days=d, minutes=m))[0]["check_due"]
        self.assertEqual((due(0), due(6), due(7, -1), due(7)), (False, False, False, True))
        CD.set_interval(self.conn, self.clinic, self.user("mgr"), "")
        self.conn.commit()
        self.assertIsNone(CD.interval(self.conn, 1))
        self.assertFalse(due(30))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'cd.interval' ORDER BY id")], ["set", "off"])


class Pages(Base):
    setUp = _ready

    def test_the_pages(self):
        CD.add_item(self.conn, self.clinic, self.user("mgr"), self.item)
        self.stock_item("Pethidine 50 mg ampoule", have=0)
        self.conn.commit()
        mgr, dent, asst, desk = self.login("mgr"), self.login("dent"), self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/cd").status_code, 200)
        self.assertIn("/cd", self.page(dent, "/pharmacy"))
        page = self.page(dent, "/cd")
        self.assertIn("Morphine 10 mg ampoule", page)
        self.assertNotIn("Put a stock item on the register", page)
        self.assertIn("Put a stock item on the register", self.page(mgr, "/cd"))
        first = self.conn.execute("SELECT id FROM stock_moves WHERE item_id = ?", (self.item,)).fetchone()[0]
        self.assertIn("Before the register", self.page(dent, f"/cd/item/{self.item}"))
        self.assertNotIn(f"/cd/line/{first}/witness", self.page(dent, f"/cd/item/{self.item}"))
        move = ST.move(self.conn, self.clinic, 1, self.item, "use", 1)
        self.conn.commit()
        self.assertNotIn(f"/cd/line/{move}/witness", self.page(mgr, f"/cd/item/{self.item}"))           # the maker sees no button
        self.assertIn(f"/cd/line/{move}/witness", self.page(dent, f"/cd/item/{self.item}"))
        out = self.post(dent, f"/cd/line/{move}/witness", {"item_id": str(self.item)}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("The line is witnessed.", out)
        out = self.post(dent, f"/cd/item/{self.item}/check", {"counted": "x"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("whole number from 0 to 999999", out)
        self.post(dent, f"/cd/item/{self.item}/check", {"counted": "18"})
        k = self.conn.execute("SELECT id FROM cd_checks").fetchone()[0]
        page = self.page(asst, f"/cd/item/{self.item}")
        self.assertIn("Differs by -1", page)
        self.post(asst, f"/cd/check/{k}/confirm", {"item_id": str(self.item)})
        self.assertIsNotNone(CD.last_check(self.conn, 1, self.item))
        self.post(mgr, "/cd/setting", {"days": "7"})
        self.assertEqual(CD.interval(self.conn, 1), 7)
        self.post(dent, "/cd/setting", {"days": "3"})
        self.assertEqual(CD.interval(self.conn, 1), 7)
        r = dent.get("/cd/item/99999", follow_redirects=True).get_data(as_text=True)
        self.assertIn("not on the controlled drugs register", r)
