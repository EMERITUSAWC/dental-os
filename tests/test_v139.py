"""v0.139: malaria supplies from stock. A manager links the RDT kit, each antimalarial and SP for IPTp to stock items; a case or an SP dose takes
them, soonest expiry first; a struck-out record puts them back unless they were used; the batch page lists who was given them. All data here is
made up."""
from tests.test_v138 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import iptp as IP, malaria as MAL, privacy, stock


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.mgr = self.user("mgr")
        self.rdt = stock.save_item(self.conn, self.clinic, self.mgr["id"], None, "Malaria RDT kits", unit="each")
        self.act = stock.save_item(self.conn, self.clinic, self.mgr["id"], None, "Artemether-lumefantrine packs", unit="pack")
        self.sp = stock.save_item(self.conn, self.clinic, self.mgr["id"], None, "SP tablets", unit="tablet")
        self.conn.commit()

    def receive(self, item, qty, batch, expires="2028-01-01"):
        m = stock.move(self.conn, self.clinic, self.mgr["id"], item, "receive", qty, expires_on=expires, batch_no=batch)
        self.conn.commit()
        return m

    def left(self, item):
        return {b["batch_no"]: b["qty"] for b in stock.batches(self.conn, 1, item)}

    def links(self):
        MAL.link_stock(self.conn, self.clinic, self.mgr, "rdt", self.rdt)
        MAL.link_stock(self.conn, self.clinic, self.mgr, "act", self.act)
        MAL.link_stock(self.conn, self.clinic, self.mgr, "sp", self.sp, 3)
        self.conn.commit()

    def mcase(self, pid=1, **kw):
        a = dict(test="rdt", result="positive", treatment="act", severity="uncomplicated")
        a.update(kw)
        c = MAL.record(self.conn, self.clinic, self.user(), pid, a.pop("test"), a.pop("result"), a.pop("treatment"), now=day(), **a)
        self.conn.commit()
        return c


class Links(Svc):
    def test_link_rules(self):
        for args, words in (((self.user("dent"), "rdt", self.rdt), "Only a manager"), ((self.mgr, "net", self.rdt), "the supply"),
                            ((self.mgr, "rdt", 9999), "in use"), ((self.mgr, "rdt", self.rdt, 0), "1 to 100"), ((self.mgr, "rdt", self.rdt, 101), "1 to 100"),
                            ((self.mgr, "rdt", self.rdt, True), "1 to 100"), ((self.mgr, "rdt", self.rdt, "2"), "1 to 100")):
            with self.assertRaises(MAL.MalariaError) as cm:
                MAL.link_stock(self.conn, self.clinic, *args)
            self.assertIn(words, str(cm.exception))
            self.conn.rollback()
        self.conn.execute("UPDATE stock_items SET active = 0 WHERE id = ?", (self.act,))
        with self.assertRaises(MAL.MalariaError):
            MAL.link_stock(self.conn, self.clinic, self.mgr, "act", self.act)
        self.conn.rollback()
        MAL.link_stock(self.conn, self.clinic, self.mgr, "rdt", self.rdt, 100)
        MAL.link_stock(self.conn, self.clinic, self.mgr, "rdt", self.sp, 2)                  # relinked
        self.assertEqual({k: (v["stock_item_id"], v["quantity"]) for k, v in MAL.stock_links(self.conn, 1).items()}, {"rdt": (self.sp, 2)})
        MAL.link_stock(self.conn, self.clinic, self.mgr, "rdt", None)
        self.assertEqual(MAL.stock_links(self.conn, 1), {})
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'malaria.stock_link' ORDER BY id")],
                         ["rdt linked", "rdt linked", "rdt unlinked"])
        self.assertEqual(MAL.stock_links(self.conn, 2), {})


class Cases(Svc):
    def test_a_case_takes_the_kit_and_the_treatment(self):
        self.receive(self.rdt, 5, "R-LATE", "2028-01-01")
        self.receive(self.rdt, 5, "R-SOON", "2027-06-01")
        self.receive(self.act, 2, "A1")
        self.links()
        c = self.mcase()
        self.assertEqual((self.left(self.rdt), self.left(self.act)), ({"R-LATE": 5, "R-SOON": 4}, {"A1": 1}))
        self.assertEqual(sorted(r[0] for r in self.conn.execute("SELECT kind FROM malaria_case_moves WHERE case_id = ?", (c,))), ["act", "rdt"])
        self.mcase(pid=2, test="microscopy", result="negative", severity="", treatment="none")      # nothing linked is used
        self.mcase(pid=1, test="none", result="not_done", severity="uncomplicated", treatment="other_antimalarial", seen_on=iso(-1))
        self.assertEqual((self.left(self.rdt), self.left(self.act)), ({"R-LATE": 5, "R-SOON": 4}, {"A1": 1}))

    def test_short_stock_refuses_the_case(self):
        self.receive(self.act, 1, "A1")
        self.links()
        with self.assertRaises(MAL.MalariaError) as cm:
            self.mcase()                                              # no RDT kits at all
        self.assertIn("RDT kit (one test)", str(cm.exception))
        self.conn.rollback()
        self.assertEqual((self.conn.execute("SELECT COUNT(*) FROM malaria_cases").fetchone()[0], self.left(self.act)), (0, {"A1": 1}))

    def test_strike_puts_back_unless_used(self):
        self.receive(self.rdt, 5, "R1")
        self.receive(self.act, 5, "A1")
        self.links()
        a = self.mcase(pid=1)
        b = self.mcase(pid=2)
        MAL.strike(self.conn, self.clinic, self.user(), a, "duplicate", now=day())
        MAL.strike(self.conn, self.clinic, self.user(), b, "wrong_person", now=day(), put_back=False)
        self.conn.commit()
        self.assertEqual((self.left(self.rdt), self.left(self.act)), ({"R1": 4}, {"A1": 4}))
        self.mcase(pid=1)
        with self.assertRaises(MAL.MalariaError) as cm:
            MAL.strike(self.conn, self.clinic, self.user(), self.conn.execute("SELECT MAX(id) FROM malaria_cases").fetchone()[0], "duplicate", now=day(), put_back=1)
        self.assertIn("back into stock", str(cm.exception))
        self.conn.rollback()


class Iptp(Svc):
    def test_sp_from_stock(self):
        self.receive(self.sp, 4, "S1")
        self.links()
        g = self.book(weeks=20, at=-120)
        d = self.give(g, on="2026-10-08")
        self.assertEqual(self.left(self.sp), {"S1": 1})
        with self.assertRaises(MAL.MalariaError):
            IP.give(self.conn, self.clinic, self.user(), g, given_on="2026-11-08", now=day())
        self.conn.rollback()
        IP.strike(self.conn, self.clinic, self.user(), d, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(self.left(self.sp), {"S1": 4})
        e = self.give(g, on="2026-11-08")
        IP.strike(self.conn, self.clinic, self.user(), e, "duplicate", now=day(), put_back=False)
        self.conn.commit()
        self.assertEqual(self.left(self.sp), {"S1": 1})
        self.receive(self.sp, 3, "S2")
        f = self.give(g, on="2026-09-08")
        with self.assertRaises(M_ERR) as cm:
            IP.strike(self.conn, self.clinic, self.user(), f, "duplicate", now=day(), put_back="no")
        self.assertIn("back into stock", str(cm.exception))
        self.conn.rollback()


from dental_os.services.maternity import MaternityError as M_ERR  # noqa: E402


class BatchAndPrivacy(Svc):
    def test_the_batch_page_and_the_record_copy(self):
        b = self.receive(self.rdt, 5, "R1")
        s = self.receive(self.sp, 9, "S1")
        self.receive(self.act, 5, "A1")
        self.links()
        self.mcase(pid=2)
        g = self.book(weeks=20, at=-120)
        self.give(g, on="2026-10-08")
        self.assertEqual([(r["patient_id"], r["kind"], r["what"], r["qty"]) for r in stock.supplied_from(self.conn, 1, b)], [(2, "malaria", "rdt", 1)])
        self.assertEqual([(r["patient_id"], r["kind"], r["what"], r["qty"]) for r in stock.supplied_from(self.conn, 1, s)], [(1, "iptp", "sp", 3)])
        page = self.page(self.login("dent"), f"/stock/item/{self.sp}/batch/{s}")
        for word in ("Vaccines, family planning and malaria supplies given from it", "SP for IPTp (one dose)", "Ama Mensah"):
            self.assertIn(word, page)
        self.assertEqual((stock.supplied_from(self.conn, 2, b), stock.supplied_from(self.conn, 2, s)), ([], []))
        self.assertEqual((privacy.CHILD["malaria_case_moves"], privacy.CHILD["iptp_dose_moves"]), (("case_id", "malaria_cases"), ("dose_id", "iptp_doses")))


class Pages(Svc):
    def test_the_stock_page(self):
        self.receive(self.rdt, 5, "R1")
        mgr = self.login("mgr")
        self.assertIn("Malaria supplies from stock", self.page(mgr, "/malaria/stock"))
        self.assertIn("/malaria/stock", self.page(mgr, "/malaria"))
        self.post(mgr, "/malaria/stock", {"kind": "rdt", "item_id": str(self.rdt), "quantity": "1"})
        self.assertEqual(MAL.stock_links(self.conn, 1)["rdt"]["stock_item_id"], self.rdt)
        r = self.post(mgr, "/malaria/stock", {"kind": "rdt", "item_id": str(self.rdt), "quantity": "x"}, follow_redirects=True)
        self.assertIn("Give the units one use takes as a whole number from 1 to 100.", r.get_data(as_text=True))
        r = self.post(self.login("dent"), "/malaria/stock", {"kind": "rdt", "item_id": ""}, follow_redirects=True)
        self.assertIn("Only a manager can link supplies to stock.", r.get_data(as_text=True))
        self.post(mgr, "/malaria/stock", {"kind": "rdt", "item_id": ""})
        self.assertEqual(MAL.stock_links(self.conn, 1), {})
        MAL.link_stock(self.conn, self.clinic, self.mgr, "rdt", self.rdt)
        self.conn.commit()
        dent = self.login("dent")
        self.post(dent, "/malaria/patient/1/case", {"test": "rdt", "result": "negative", "treatment": "none"})
        c = self.conn.execute("SELECT id FROM malaria_cases").fetchone()[0]
        self.assertEqual(self.left(self.rdt), {"R1": 4})
        self.post(dent, f"/malaria/case/{c}/strike", {"reason": "duplicate", "used": "1"})
        self.assertEqual(self.left(self.rdt), {"R1": 4})
