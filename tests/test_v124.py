"""v0.124: vaccines and family planning supplies from stock. A dose linked to a stock item takes one unit when it is recorded, from the batch typed
or the batch that expires first, never expired or recalled; a family planning method linked to an item takes the amount given. A struck-out record
can put what was taken back into its batch. The batch page lists who was given a dose or a supply from it. All data here is made up."""
import datetime

from tests.test_v117 import Svc as ImmSvc
from tests.test_v115 import day, iso
from dental_os.services import familyplanning as FP, immunise as I, maternity as M, stock


class Svc(ImmSvc):
    def setUp(self):
        super().setUp()
        self.ids = self.sched()
        self.mgr = self.user("mgr")
        self.vax = stock.save_item(self.conn, self.clinic, self.mgr["id"], None, "BCG vaccine", unit="each")
        self.pill = stock.save_item(self.conn, self.clinic, self.mgr["id"], None, "Combined pill packs", unit="pack")
        self.conn.commit()

    def receive(self, item, qty, batch, expires):
        m = stock.move(self.conn, self.clinic, self.mgr["id"], item, "receive", qty, expires_on=expires, batch_no=batch)
        self.conn.commit()
        return m

    def left(self, item):
        return {b["batch_no"]: b["qty"] for b in stock.batches(self.conn, 1, item)}

    def link(self, dose=("BCG", "dose 1")):
        I.link_stock(self.conn, self.clinic, self.mgr, self.ids[dose], self.vax)
        self.conn.commit()


class Vaccines(Svc):
    def test_a_dose_takes_one_from_the_batch_that_expires_first(self):
        self.receive(self.vax, 5, "LATE", "2028-01-01")
        self.receive(self.vax, 3, "SOON", "2027-03-01")
        self.link()
        i = self.give(self.ids[("BCG", "dose 1")])
        r = self.conn.execute("SELECT batch_no, stock_move_id FROM immunisations WHERE id = ?", (i,)).fetchone()
        self.assertEqual(r["batch_no"], "SOON")
        self.assertIsNotNone(r["stock_move_id"])
        self.assertEqual(self.left(self.vax), {"SOON": 2, "LATE": 5})
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'immunise.stock_link'").fetchone()[0], "linked")

    def test_a_typed_batch_is_used_and_checked(self):
        self.receive(self.vax, 5, "LATE", "2028-01-01")
        self.receive(self.vax, 3, "SOON", "2027-03-01")
        bad = self.receive(self.vax, 2, "BAD", "2028-06-01")
        stock.recall(self.conn, self.clinic, self.mgr, self.vax, bad)
        self.conn.commit()
        self.link()
        self.assertIn("not in stock", self.irefused(self.give, self.ids[("BCG", "dose 1")], batch_no="NOPE"))
        self.assertIn("not in stock", self.irefused(self.give, self.ids[("BCG", "dose 1")], batch_no="BAD"))
        self.give(self.ids[("BCG", "dose 1")], batch_no="late")
        self.assertEqual(self.left(self.vax), {"SOON": 3, "LATE": 4, "BAD": 2})
        self.assertEqual(self.conn.execute("SELECT batch_no FROM immunisations").fetchone()[0], "LATE")

    def test_no_stock_refuses_and_saves_nothing(self):
        self.link()
        self.assertIn("in stock", self.irefused(self.give, self.ids[("BCG", "dose 1")]))
        self.receive(self.vax, 1, "OLD", "2028-01-01")
        self.conn.execute("UPDATE stock_moves SET expires_on = '2026-01-01'")
        self.conn.commit()
        self.assertIn("in date", self.irefused(self.give, self.ids[("BCG", "dose 1")]))

    def test_unlinked_doses_take_nothing(self):
        self.receive(self.vax, 2, "A1", "2028-01-01")
        i = self.give(self.ids[("Polio", "dose 1")], batch_no="whatever")
        self.assertEqual(tuple(self.conn.execute("SELECT batch_no, stock_move_id FROM immunisations WHERE id = ?", (i,)).fetchone()), ("whatever", None))
        self.assertEqual(self.left(self.vax), {"A1": 2})
        self.link()
        I.link_stock(self.conn, self.clinic, self.mgr, self.ids[("BCG", "dose 1")], None)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'immunise.stock_link' ORDER BY id DESC").fetchone()[0], "unlinked")
        self.give(self.ids[("BCG", "dose 1")])
        self.assertEqual(self.left(self.vax), {"A1": 2})

    def test_a_strike_can_put_the_dose_back(self):
        self.receive(self.vax, 2, "A1", "2028-01-01")
        self.link()
        i = self.give(self.ids[("BCG", "dose 1")])
        I.strike(self.conn, self.clinic, self.user(), i, "duplicate", now=day(), put_back=True)
        self.conn.commit()
        self.assertEqual(self.left(self.vax), {"A1": 2})
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'immunise.strike'").fetchone()[0], "duplicate:back")
        j = self.give(self.ids[("BCG", "dose 1")])
        I.strike(self.conn, self.clinic, self.user(), j, "wrong_person", now=day())          # given, just on the wrong record: stays used
        self.conn.commit()
        self.assertEqual(self.left(self.vax), {"A1": 1})
        k = self.give(self.ids[("Polio", "dose 1")])
        self.assertIn("not taken from stock", self.irefused(I.strike, self.conn, self.clinic, self.user(), k, "duplicate", now=day(), put_back=True))
        self.assertIn("Say whether", self.irefused(I.strike, self.conn, self.clinic, self.user(), k, "duplicate", now=day(), put_back=1))

    def test_link_rules(self):
        off = stock.save_item(self.conn, self.clinic, self.mgr["id"], None, "Old vaccine", active=False)
        other = stock.save_item(self.conn, dict(self.other), self.user("mgr2")["id"], None, "Their vaccine")
        self.conn.execute("UPDATE stock_items SET active = 0 WHERE id = ?", (off,))
        self.conn.commit()
        bcg = self.ids[("BCG", "dose 1")]
        for user, dose, item, words in ((self.user(), bcg, self.vax, "Only a manager"), (self.mgr, 9999, self.vax, "was not found"),
                                        (self.mgr, bcg, off, "in use"), (self.mgr, bcg, other, "in use"), (self.mgr, bcg, 9999, "in use"),
                                        (self.mgr, bcg, "1", "in use")):
            with self.subTest(item=item, words=words):
                self.assertIn(words, self.irefused(I.link_stock, self.conn, self.clinic, user, dose, item))


class FamilyPlanning(Svc):
    def visit(self, qty=None, method="pill_combined", **kw):
        v = FP.record(self.conn, self.clinic, self.user(), 1, "new", method, quantity=qty, now=day(), **kw)
        self.conn.commit()
        return v

    def test_a_linked_method_takes_the_supply(self):
        self.receive(self.pill, 2, "P1", "2027-02-01")
        self.receive(self.pill, 10, "P2", "2027-09-01")
        FP.link_stock(self.conn, self.clinic, self.mgr, "pill_combined", self.pill)
        v = self.visit(3)
        self.assertEqual(self.left(self.pill), {"P2": 9})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM fp_visit_moves WHERE visit_id = ?", (v,)).fetchone()[0], 2)
        self.visit(None)                                                     # no amount: nothing taken
        self.visit(5, method="condom_male")                                  # not linked: nothing taken
        self.assertEqual(self.left(self.pill), {"P2": 9})
        FP.strike(self.conn, self.clinic, self.user(), v, "duplicate", now=day(), put_back=True)
        self.conn.commit()
        self.assertEqual(self.left(self.pill), {"P1": 2, "P2": 10})
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'fp.strike'").fetchone()[0], "duplicate:back")

    def test_not_enough_stock_refuses(self):
        self.receive(self.pill, 2, "P1", "2027-02-01")
        FP.link_stock(self.conn, self.clinic, self.mgr, "pill_combined", self.pill)
        self.conn.commit()
        with self.assertRaises(M.MaternityError):
            self.visit(3)
        self.conn.rollback()
        self.assertEqual((self.count("fp_visits"), self.left(self.pill)), (0, {"P1": 2}))

    def test_link_rules_and_unlink(self):
        for user, method, item in ((self.user(), "pill_combined", self.pill), (self.mgr, "pill", self.pill), (self.mgr, "pill_combined", 9999)):
            with self.assertRaises(M.MaternityError):
                FP.link_stock(self.conn, self.clinic, user, method, item)
        FP.link_stock(self.conn, self.clinic, self.mgr, "pill_combined", self.pill)
        FP.link_stock(self.conn, self.clinic, self.mgr, "pill_combined", self.vax)
        self.assertEqual(FP.method_items(self.conn, 1)["pill_combined"]["stock_item_id"], self.vax)
        FP.link_stock(self.conn, self.clinic, self.mgr, "pill_combined", None)
        self.assertEqual(FP.method_items(self.conn, 1), {})
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'fp.stock_link' ORDER BY id DESC").fetchone()[0], "pill_combined:unlinked")
        v = self.visit(1)
        with self.assertRaises(M.MaternityError) as cm:
            FP.strike(self.conn, self.clinic, self.user(), v, "duplicate", now=day(), put_back=True)
        self.assertIn("not taken from stock", str(cm.exception))
        self.conn.rollback()
        with self.assertRaises(M.MaternityError) as cm:
            FP.strike(self.conn, self.clinic, self.user(), v, "duplicate", now=day(), put_back="yes")
        self.assertIn("Say whether", str(cm.exception))


class Recall(Svc):
    def test_the_batch_lists_who_was_given_from_it(self):
        b = self.receive(self.vax, 5, "R1", "2028-01-01")
        p = self.receive(self.pill, 5, "Q1", "2028-01-01")
        self.link()
        FP.link_stock(self.conn, self.clinic, self.mgr, "pill_combined", self.pill)
        i = self.give(self.ids[("BCG", "dose 1")])
        self.give(self.ids[("BCG", "dose 1")], pid=2, on=iso(-1))           # recorded second, given a day earlier: listed first
        FP.record(self.conn, self.clinic, self.user(), 2, "new", "pill_combined", quantity=2, now=day())
        I.strike(self.conn, self.clinic, self.user(), i, "wrong_person", now=day())
        self.conn.commit()
        rows = stock.supplied_from(self.conn, 1, b)
        self.assertEqual([(r["patient_id"], r["what"], r["qty"], bool(r["void_reason"])) for r in rows], [(2, "BCG", 1, False), (1, "BCG", 1, True)])
        self.assertEqual([(r["patient_id"], r["what"], r["qty"]) for r in stock.supplied_from(self.conn, 1, p)], [(2, "pill_combined", 2)])
        self.assertEqual(stock.supplied_from(self.conn, 2, b), [])
        page = self.page(self.login("dent"), f"/stock/item/{self.vax}/batch/{b}")
        self.assertIn("Vaccines, family planning and malaria supplies given from it", page)
        self.assertIn("Kofi Young", page)
        self.assertIn("Combined pill", self.page(self.login("dent"), f"/stock/item/{self.pill}/batch/{p}"))


class Pages(Svc):
    def test_link_give_and_strike_from_the_pages(self):
        self.receive(self.vax, 3, "W1", "2028-01-01")
        mgr = self.login("mgr")
        self.assertIn(f"/immunisations/schedule/{self.ids[('BCG', 'dose 1')]}/stock", self.page(mgr, "/immunisations/schedule"))
        self.post(mgr, f"/immunisations/schedule/{self.ids[('BCG', 'dose 1')]}/stock", {"item_id": str(self.vax)})
        self.assertEqual(self.conn.execute("SELECT stock_item_id FROM vaccine_doses WHERE id = ?", (self.ids[("BCG", "dose 1")],)).fetchone()[0], self.vax)
        from dental_os.services.timeutil import now_local
        self.set_dob(1, (now_local(self.clinic["timezone"]).date() - datetime.timedelta(days=10)).isoformat())
        dent = self.login("dent")
        self.post(dent, "/immunisations/patient/1/give", {"dose_id": str(self.ids[("BCG", "dose 1")]), "batch_no": ""})
        i = self.conn.execute("SELECT id, batch_no FROM immunisations").fetchone()
        self.assertEqual(i["batch_no"], "W1")
        self.assertIn("Not given: put it back in stock", self.page(dent, "/immunisations/patient/1"))
        self.post(dent, f"/immunisations/record/{i['id']}/strike", {"reason": "duplicate", "put_back": "1"})
        self.assertEqual(self.left(self.vax), {"W1": 3})
        self.post(mgr, "/family-planning/stock", {"method": "pill_combined", "item_id": str(self.pill)})
        self.assertEqual(FP.method_items(self.conn, 1)["pill_combined"]["stock_item_id"], self.pill)
        self.assertIn("Supplies from stock", self.page(mgr, "/family-planning"))
        self.assertNotIn("Supplies from stock", self.page(dent, "/family-planning"))
        self.assertEqual(self.post(dent, f"/immunisations/schedule/{self.ids[('BCG', 'dose 1')]}/stock", {"item_id": ""}).status_code in (302, 403), True)
        self.assertEqual(self.conn.execute("SELECT stock_item_id FROM vaccine_doses WHERE id = ?", (self.ids[("BCG", "dose 1")],)).fetchone()[0], self.vax)
