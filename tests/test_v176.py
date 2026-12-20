"""v0.176: implants and consumables used in a theatre case. A manager keeps a theatre price list; a clinician records what was used; stock goes
down and the price goes on the account; an implant is one unit from the lot picked, in date and not recalled, with its lot (typed from the
label when the delivery has no batch number), serial, device identifier and site; a manager can take a use back; everyone given an implant
from a lot can be found (UK device regulation response, chapter 11; EU MDR article 27(9)). All data here is made up."""
import datetime

from tests.test_v175 import Svc as Base, mins
from dental_os.services import billing, money, periodlock, privacy, stock as ST, theatre as T, theatreitems as TI


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.hip = ST.save_item(self.conn, self.clinic, 1, None, "Hip stem size 3", unit="each")
        self.gauze = ST.save_item(self.conn, self.clinic, 1, None, "Gauze swab pack", unit="pack")
        self.lot_a = ST.move(self.conn, self.clinic, 1, self.hip, "receive", 3, unit_cost_p=100, batch_no="lot-a1",
                             expires_on=(datetime.date.today() + datetime.timedelta(days=400)).isoformat())
        self.lot_b = ST.move(self.conn, self.clinic, 1, self.hip, "receive", 2, unit_cost_p=100)
        ST.move(self.conn, self.clinic, 1, self.gauze, "receive", 50, unit_cost_p=5, batch_no="G1")
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.hip, "implant", "500")
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.gauze, "consumable", "2")
        self.conn.commit()

    def p(self, text):
        return money.parse_money(text, self.clinic["currency"])

    def balance(self, pid=1):
        return billing.totals(self.conn, 1, pid)["balance"]

    def irefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("theatre_item_uses", "theatre_use_batches", "stock_moves", "procedures", "theatre_item_prices")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class PriceList(Svc):
    def test_price_list(self):
        m = self.user("mgr")
        self.assertIn("Only a manager", self.irefused(TI.set_price, self.user("dent"), self.hip, "implant", "5"))
        for bad in (9999, None, True, str(self.hip)):
            self.assertIn("Pick a stock item", self.irefused(TI.set_price, m, bad, "implant", "5"))
        self.assertIn("implant or a consumable", self.irefused(TI.set_price, m, self.hip, "device", "5"))
        self.assertNotEqual(self.irefused(TI.set_price, m, self.hip, "implant", "five"), "")
        TI.set_price(self.conn, self.clinic, m, self.hip, "implant", "650", active=True)
        TI.set_price(self.conn, self.clinic, m, self.gauze, "consumable", "0", active=False)
        self.conn.commit()
        rows = {r["item_id"]: r for r in TI.price_list(self.conn, 1)}
        self.assertEqual((rows[self.hip]["unit_price_p"], rows[self.gauze]["unit_price_p"], rows[self.gauze]["active"]), (self.p("650"), 0, 0))
        self.assertEqual([r["item_id"] for r in TI.price_list(self.conn, 1, active_only=True)], [self.hip])
        self.assertEqual(TI.price_list(self.conn, 2), [])
        other_item = ST.save_item(self.conn, self.other, 1, None, "Other clinic stem", unit="each")
        off_item = ST.save_item(self.conn, self.clinic, 1, None, "Old stem", unit="each")
        self.conn.execute("UPDATE stock_items SET active = 0 WHERE id = ?", (off_item,))
        self.conn.commit()
        for bad in (other_item, off_item):
            self.assertIn("Pick a stock item", self.irefused(TI.set_price, m, bad, "implant", "5"))
        self.assertEqual(self.count("theatre_item_prices"), 2)


class Using(Svc):
    def test_an_implant_from_the_lot_picked(self):
        cid = self.in_theatre()
        a = self.user("asst")
        self.assertIn("clinical staff", self.irefused(TI.use, self.user("desk"), cid, self.hip, 1, self.lot_a))
        self.assertIn("price list", self.irefused(TI.use, a, cid, self.gauze + 999, 1, self.lot_a))
        self.assertIn("one implant at a time", self.irefused(TI.use, a, cid, self.hip, 2, self.lot_a))
        for bad in (None, 9999, True, str(self.lot_a)):
            self.assertIn("Pick the lot", self.irefused(TI.use, a, cid, self.hip, 1, bad))
        self.assertIn("type the lot number", self.irefused(TI.use, a, cid, self.hip, 1, self.lot_b).lower())
        self.assertNotEqual(self.irefused(TI.use, a, cid, self.hip, 1, self.lot_b, lot="bad lot!"), "")
        self.assertIn("60 characters", self.irefused(TI.use, a, cid, self.hip, 1, self.lot_a, serial="x" * 61))
        self.assertIn("120 characters", self.irefused(TI.use, a, cid, self.hip, 1, self.lot_a, udi="x" * 121))
        self.assertIn("60 characters", self.irefused(TI.use, a, cid, self.hip, 1, self.lot_a, site="x" * 61))
        uid = TI.use(self.conn, self.clinic, a, cid, self.hip, 1, self.lot_a, serial=" SN-1 ", udi="(01)0123", site="Left  hip", now=mins(80))
        self.conn.commit()
        r = TI.for_case(self.conn, 1, cid)[0]
        self.assertEqual((r["id"], r["kind"], r["qty"], r["lot"], r["serial"], r["udi"], r["site"], r["amount_p"], r["used_by"], r["status"]),
                         (uid, "implant", 1, "LOT-A1", "SN-1", "(01)0123", "Left hip", self.p("500"), a["id"], "used"))
        self.assertEqual(ST.level(self.conn, 1, self.hip), 4)
        self.assertEqual([(b["batch_no"], b["qty"]) for b in ST.batches(self.conn, 1, self.hip) if b["id"] == self.lot_a], [("LOT-A1", 2)])
        self.assertEqual(self.balance(), self.p("500"))
        kept = TI.use(self.conn, self.clinic, a, cid, self.hip, 1, self.lot_a, lot="OTHER-9", now=mins(80))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT lot FROM theatre_item_uses WHERE id = ?", (kept,)).fetchone()[0], "LOT-A1")
        TI.take_back(self.conn, self.clinic, self.user("mgr"), kept, "Recorded twice")
        self.conn.commit()
        typed = TI.use(self.conn, self.clinic, a, cid, self.hip, 1, self.lot_b, lot="xy-77", now=mins(81))
        self.conn.commit()
        left = {b["id"]: b["qty"] for b in ST.batches(self.conn, 1, self.hip)}
        self.assertEqual((left[self.lot_a], left[self.lot_b]), (2, 1))
        self.assertEqual(self.conn.execute("SELECT lot FROM theatre_item_uses WHERE id = ?", (typed,)).fetchone()[0], "XY-77")
        self.assertEqual(self.conn.execute("SELECT batch_move_id, qty FROM theatre_use_batches WHERE use_id = ?", (typed,)).fetchone()[:], (self.lot_b, 1))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.item_use'").fetchone()[0], "implant, 1 units")
        TI.use(self.conn, self.clinic, a, cid, self.gauze, 3, now=mins(82))
        self.conn.commit()
        self.assertEqual([r["lot"] for r in TI.implants_for_patient(self.conn, 1, 1)], ["LOT-A1", "XY-77"])

    def test_an_item_off_the_list_cannot_be_used(self):
        cid = self.in_theatre()
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.gauze, "consumable", "2", active=False)
        self.conn.commit()
        self.assertIn("price list", self.irefused(TI.use, self.user("asst"), cid, self.gauze, 1))
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.gauze, "consumable", "2", active=True)
        self.conn.execute("UPDATE stock_items SET active = 0 WHERE id = ?", (self.gauze,))
        self.conn.commit()
        self.assertIn("price list", self.irefused(TI.use, self.user("asst"), cid, self.gauze, 1))

    def test_a_recalled_or_empty_lot_cannot_be_picked(self):
        cid = self.in_theatre()
        ST.recall(self.conn, self.clinic, self.user("mgr"), self.hip, self.lot_a)
        self.conn.commit()
        self.assertIn("Pick the lot", self.irefused(TI.use, self.user("asst"), cid, self.hip, 1, self.lot_a))

    def test_consumables(self):
        cid = self.in_theatre()
        a = self.user("asst")
        for bad in (0, 1000, None, "3", True):
            self.assertIn("from 1 to 999", self.irefused(TI.use, a, cid, self.gauze, bad))
        self.assertIn("goes with an implant", self.irefused(TI.use, a, cid, self.gauze, 3, lot="G1"))
        self.assertIn("goes with an implant", self.irefused(TI.use, a, cid, self.gauze, 3, serial="S"))
        self.assertIn("goes with an implant", self.irefused(TI.use, a, cid, self.gauze, 3, udi="U"))
        self.assertNotEqual(self.irefused(TI.use, a, cid, self.gauze, 60), "")
        uid = TI.use(self.conn, self.clinic, a, cid, self.gauze, 3, now=mins(80))
        self.conn.commit()
        r = TI.for_case(self.conn, 1, cid)[0]
        self.assertEqual((r["kind"], r["qty"], r["lot"], r["amount_p"]), ("consumable", 3, None, self.p("6")))
        self.assertEqual(ST.level(self.conn, 1, self.gauze), 47)
        self.assertEqual(self.conn.execute("SELECT batch_no, qty FROM theatre_use_batches WHERE use_id = ?", (uid,)).fetchone()[:], ("G1", 3))
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.gauze, "consumable", "0")
        TI.use(self.conn, self.clinic, a, cid, self.gauze, 2, now=mins(81))
        self.conn.commit()
        self.assertIsNone(TI.for_case(self.conn, 1, cid)[1]["procedure_id"])
        self.assertEqual(self.balance(), self.p("6"))

    def test_only_while_in_theatre(self):
        booked = self.book(start=200, minutes=30)
        self.conn.commit()
        self.assertIn("in theatre", self.irefused(TI.use, self.user("asst"), booked, self.gauze, 1))
        self.assertIn("not found", self.irefused(TI.use, self.user("asst"), 9999, self.gauze, 1))
        self.assertIn("not found", self.irefused(TI.use, self.user("asst"), True, self.gauze, 1))
        cid = self.in_theatre()
        self.run_to(cid, "patient_out", skip=1)
        self.conn.commit()
        self.assertIn("in theatre", self.irefused(TI.use, self.user("asst"), cid, self.gauze, 1))

    def test_a_closed_period(self):
        cid = self.in_theatre()
        periodlock.set_lock(self.conn, self.clinic, 1, (datetime.date.today() - datetime.timedelta(days=1)).isoformat(), "Closed")
        self.conn.commit()
        self.assertNotEqual(self.irefused(TI.use, self.user("asst"), cid, self.gauze, 1, now=datetime.datetime.combine(
            datetime.date.today() - datetime.timedelta(days=2), datetime.time(9))), "")


class TakingBack(Svc):
    def test_take_back(self):
        cid = self.in_theatre()
        a, m = self.user("asst"), self.user("mgr")
        uid = TI.use(self.conn, self.clinic, a, cid, self.hip, 1, self.lot_a, serial="SN-1", now=mins(80))
        cons = TI.use(self.conn, self.clinic, a, cid, self.gauze, 4, now=mins(80))
        self.conn.commit()
        self.assertIn("Only a manager", self.irefused(TI.take_back, self.user("dent"), uid, "Dropped"))
        self.assertIn("not found", self.irefused(TI.take_back, m, 9999, "Dropped"))
        self.assertIn("Say why", self.irefused(TI.take_back, m, uid, "no"))
        self.assertIn("200 characters", self.irefused(TI.take_back, m, uid, "x" * 201))
        TI.take_back(self.conn, self.clinic, m, uid, "Wrong  size opened")
        TI.take_back(self.conn, self.clinic, m, cons, "Not opened")
        self.conn.commit()
        r = TI.for_case(self.conn, 1, cid)[0]
        self.assertEqual((r["status"], r["return_reason"], r["returned_by"]), ("returned", "Wrong size opened", m["id"]))
        self.assertEqual((ST.level(self.conn, 1, self.hip), ST.level(self.conn, 1, self.gauze)), (5, 50))
        self.assertEqual(self.balance(), 0)
        self.assertIn("already taken back", self.irefused(TI.take_back, m, uid, "Again"))
        self.assertEqual(TI.implants_for_patient(self.conn, 1, 1), [])
        self.assertEqual(TI.by_lot(self.conn, 1, "LOT-A1"), [])
        self.assertNotIn("size", " ".join(r[0] or "" for r in self.conn.execute("SELECT detail FROM audit_log")))


class Lots(Svc):
    def test_find_by_lot_and_records(self):
        cid = self.in_theatre()
        TI.use(self.conn, self.clinic, self.user("asst"), cid, self.hip, 1, self.lot_a, serial="SN-1", site="Left hip", now=mins(80))
        self.conn.commit()
        rows = TI.by_lot(self.conn, 1, " lot-a1 ")
        self.assertEqual([(r["patient_id"], r["serial"], r["first_name"]) for r in rows], [(1, "SN-1", "Ama")])
        self.assertEqual(TI.by_lot(self.conn, 2, "LOT-A1"), [])
        self.assertEqual(TI.by_lot(self.conn, 1, ""), [])
        with self.assertRaises(T.TheatreError):
            TI.by_lot(self.conn, 1, "bad lot!")
        self.assertIn("theatre_item_uses", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["theatre_use_batches"], ("use_id", "theatre_item_uses"))

    def test_anonymising_removes_the_reason(self):
        cid = self.in_theatre()
        uid = TI.use(self.conn, self.clinic, self.user("asst"), cid, self.gauze, 2, now=mins(80))
        TI.take_back(self.conn, self.clinic, self.user("mgr"), uid, "Opened for Mrs Mensah by mistake")
        self.run_to(cid, "patient_out", skip=1)
        self.conn.execute("UPDATE visits SET status = 'finished', ended_at = '2026-12-08 18:00', disposition = 'home'")
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.conn.commit()
        self.assertEqual(TI.for_case(self.conn, 1, cid)[0]["return_reason"], "[removed]")

    def test_database_rules(self):
        cid = self.in_theatre()
        imp = TI.use(self.conn, self.clinic, self.user("asst"), cid, self.hip, 1, self.lot_a, now=mins(80))
        con = TI.use(self.conn, self.clinic, self.user("asst"), cid, self.gauze, 2, now=mins(80))
        self.conn.commit()
        bad = [("UPDATE theatre_item_uses SET qty = 2, amount_p = 2 * unit_price_p WHERE id = ?", (imp,)),
               ("UPDATE theatre_item_uses SET lot = NULL WHERE id = ?", (imp,)),
               ("UPDATE theatre_item_uses SET lot = '' WHERE id = ?", (imp,)),
               ("UPDATE theatre_item_uses SET lot = 'X' WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET serial = 'X' WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET udi = 'X' WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET amount_p = amount_p + 1 WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET qty = 0, amount_p = 0 WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET qty = 1000, amount_p = 1000 * unit_price_p WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET kind = 'other' WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET status = 'returned' WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET status = 'gone' WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET status = 'returned', returned_at = '2026-01-01' WHERE id = ?", (con,)),
               ("UPDATE theatre_item_uses SET unit_price_p = -1, amount_p = -2 WHERE id = ?", (con,)),
               ("UPDATE theatre_item_prices SET kind = 'device' WHERE item_id = ?", (self.hip,)),
               ("UPDATE theatre_item_prices SET unit_price_p = -1 WHERE item_id = ?", (self.hip,)),
               ("UPDATE theatre_item_prices SET active = 2 WHERE item_id = ?", (self.hip,)),
               ("INSERT INTO theatre_item_prices(clinic_id, item_id, kind, unit_price_p) VALUES (1, ?, 'implant', 1)", (self.hip,)),
               ("INSERT INTO theatre_use_batches(clinic_id, use_id, batch_move_id, use_move_id, qty) SELECT clinic_id, use_id, batch_move_id, use_move_id, qty FROM theatre_use_batches WHERE use_id = ?", (imp,)),
               ("UPDATE theatre_use_batches SET qty = 0 WHERE use_id = ?", (imp,))]
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        from dental_os.services import visits as V
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = (now - datetime.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
        cid = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Hip replacement", "elective", self.surgeon, start, 60, now=now - datetime.timedelta(minutes=60))
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=now - datetime.timedelta(minutes=50))
        T.bring_in(self.conn, self.clinic, self.user(), cid, now=now - datetime.timedelta(minutes=10))
        self.conn.commit()
        asst, mgr = self.login("asst"), self.login("mgr")
        self.assertIn(f"/theatre/case/{cid}/items", self.page(asst, "/theatre/patient/1"))
        day = self.page(mgr, "/theatre?date=" + start[:10])
        self.assertIn(f"/theatre/case/{cid}/items", day)
        self.assertIn("/theatre/item-prices", day)
        self.assertIn("/theatre/implants", day)
        page = self.page(asst, f"/theatre/case/{cid}/items")
        self.assertIn("Record the item", page)
        self.assertIn("LOT-A1", page)
        self.assertIn("Pick the lot", self.post(asst, f"/theatre/case/{cid}/items", {"item_id": str(self.hip), "qty": "1"},
                                                follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/theatre/case/{cid}/items", {"item_id": str(self.hip), "qty": "1", "batch_id": str(self.lot_a), "serial": "<b>SN</b>", "site": "Left hip"})
        self.post(asst, f"/theatre/case/{cid}/items", {"item_id": str(self.gauze), "qty": "", "batch_id": ""})
        self.assertEqual(self.count("theatre_item_uses"), 2)
        page = self.page(mgr, f"/theatre/case/{cid}/items")
        self.assertIn("&lt;b&gt;SN&lt;/b&gt;", page)
        self.assertIn("Take back", page)
        self.assertNotIn("Take back</button>", self.page(asst, f"/theatre/case/{cid}/items"))
        self.assertIn("Left hip", self.page(asst, "/theatre/patient/1"))
        self.assertIn("Ama", self.page(asst, "/theatre/implants?lot=lot-a1"))
        self.assertIn("No implant from this lot", self.page(asst, "/theatre/implants?lot=NONE"))
        uid = self.conn.execute("SELECT id FROM theatre_item_uses WHERE kind = 'implant'").fetchone()[0]
        self.assertEqual(self.post(asst, f"/theatre/case/{cid}/items/{uid}/back", {"reason": "Dropped"}).status_code, 403)
        self.post(mgr, f"/theatre/case/{cid}/items/{uid}/back", {"reason": "Dropped"})
        self.assertEqual(self.conn.execute("SELECT status FROM theatre_item_uses WHERE id = ?", (uid,)).fetchone()[0], "returned")
        self.assertEqual(asst.get("/theatre/item-prices").status_code, 403)
        page = self.page(mgr, "/theatre/item-prices")
        self.assertIn("Hip stem size 3", page)
        self.post(mgr, "/theatre/item-prices", {"item_id": str(self.gauze), "kind": "consumable", "price": "3", "active": "1"})
        self.assertEqual(self.conn.execute("SELECT unit_price_p FROM theatre_item_prices WHERE item_id = ?", (self.gauze,)).fetchone()[0], self.p("3"))
        later = (now + datetime.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        c2 = T.book(self.conn, self.clinic, self.user(), 2, self.t1, "Hernia repair", "elective", self.surgeon, later, 60, now=now)
        self.conn.commit()
        self.assertNotIn("Record the item", self.page(asst, f"/theatre/case/{c2}/items"))
        self.assertEqual(asst.get("/theatre/case/9999/items").status_code, 404)
        self.assertEqual(self.login("mgr2").get(f"/theatre/case/{cid}/items").status_code, 404)
