"""v0.171: surgeon preference cards. A dentist or manager keeps a card of the consumables usually opened for an operation, for one surgeon or
for any surgeon, each marked "open for every case" or "hold, open if needed" (American College of Surgeons, "7 steps to optimize a
preference card"). In theatre, the card fills the quantities and the items are recorded in one go, through the 0.169 item uses. The card page
shows how often each item was used in the last cases of that operation, so a rarely used item can be moved to hold. All data here is made up."""
import datetime

from tests.test_v169 import Svc as Base, mins
from dental_os.services import prefcards as PC, stock as ST, theatre as T, theatreitems as TI


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.suture = ST.save_item(self.conn, self.clinic, 1, None, "Suture 2-0", unit="each")
        self.drape = ST.save_item(self.conn, self.clinic, 1, None, "Drape pack", unit="pack")
        ST.move(self.conn, self.clinic, 1, self.suture, "receive", 40, unit_cost_p=10, batch_no="S1")
        ST.move(self.conn, self.clinic, 1, self.drape, "receive", 20, unit_cost_p=20, batch_no="D1")
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.suture, "consumable", "3")
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.drape, "consumable", "0")
        self.conn.commit()

    def prefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("theatre_pref_cards", "theatre_pref_items", "theatre_item_uses", "theatre_use_batches", "stock_moves", "procedures")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)

    def card(self, name="Appendicectomy", surgeon=None, who="dent"):
        cid = PC.save_card(self.conn, self.clinic, self.user(who), name, surgeon)
        self.conn.commit()
        return cid

    def put(self, card, item, qty, how="open"):
        PC.set_item(self.conn, self.clinic, self.user("dent"), card, item, qty, how)
        self.conn.commit()


class Cards(Svc):
    def test_a_card_for_an_operation(self):
        d = self.user("dent")
        self.assertIn("dentist or a manager", self.prefused(PC.save_card, self.user("asst"), "Appendicectomy"))
        self.assertIn("operation", self.prefused(PC.save_card, d, "  "))
        self.assertIn("operation", self.prefused(PC.save_card, d, "A"))
        self.assertIn("120", self.prefused(PC.save_card, d, "x" * 121))
        self.assertIn("surgeon", self.prefused(PC.save_card, d, "Appendicectomy", 999))
        self.assertIn("surgeon", self.prefused(PC.save_card, d, "Appendicectomy", True))
        self.assertIn("surgeon", self.prefused(PC.save_card, d, "Appendicectomy", "1"))
        anyone = self.card("  Appendicectomy  ")
        mine = self.card("APPENDICECTOMY", self.surgeon, who="mgr")
        row = self.conn.execute("SELECT clinic_id, procedure_name, procedure_key, surgeon_provider_id, active FROM theatre_pref_cards WHERE id = ?",
                                (anyone,)).fetchone()
        self.assertEqual(tuple(row), (1, "Appendicectomy", "appendicectomy", None, 1))
        self.assertEqual(self.conn.execute("SELECT surgeon_provider_id FROM theatre_pref_cards WHERE id = ?", (mine,)).fetchone()[0], self.surgeon)
        self.assertIn("already a card", self.prefused(PC.save_card, d, "appendicectomy"))
        self.assertIn("already a card", self.prefused(PC.save_card, d, "Appendicectomy ", self.surgeon))
        self.assertEqual(self.card("Appendicectomy", self.second), mine + 1)
        self.assertIsNone(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.pref_card' ORDER BY id").fetchall()[0][0])
        self.assertEqual([c["id"] for c in PC.cards(self.conn, 1)], [anyone, mine, mine + 1])
        off = PC.save_card(self.conn, self.clinic, d, "Tonsillectomy", active=False)
        self.conn.commit()
        self.assertEqual(PC.get(self.conn, 1, off)["active"], 0)
        self.assertEqual((PC.key("  Hip   Replacement "), PC.key(None)), ("hip replacement", ""))

    def test_a_card_can_be_changed_and_stopped(self):
        d = self.user("dent")
        c = self.card("Hernia repair")
        other = self.card("Appendicectomy")
        PC.save_card(self.conn, self.clinic, d, "Inguinal hernia repair", self.surgeon, card_id=c, active=False)
        self.conn.commit()
        row = PC.get(self.conn, 1, c)
        self.assertEqual((row["procedure_name"], row["procedure_key"], row["surgeon_provider_id"], row["active"]),
                         ("Inguinal hernia repair", "inguinal hernia repair", self.surgeon, 0))
        self.assertIn("already a card", self.prefused(PC.save_card, d, "appendicectomy", card_id=c))
        self.assertIn("not found", self.prefused(PC.save_card, d, "Other", card_id=other + 50))
        self.assertIn("not found", self.prefused(PC.save_card, d, "Other", card_id="1"))
        self.assertIn("dentist or a manager", self.prefused(PC.save_card, self.user("asst"), "Other", card_id=c))
        self.assertIsNone(PC.get(self.conn, 2, c))
        self.assertIn("surgeon", self.prefused(PC.save_card, d, "Other", self.foreign_doc))


class Items(Svc):
    def test_items_on_a_card(self):
        c = self.card()
        d = self.user("dent")
        self.put(c, self.suture, 2)
        self.put(c, self.drape, 1, "hold")
        self.put(c, self.gauze, 5)
        rows = PC.items(self.conn, 1, c)
        self.assertEqual([(r["name"], r["qty"], r["open_how"], r["unit_price_p"]) for r in rows],
                         [("Drape pack", 1, "hold", 0), ("Gauze swab pack", 5, "open", self.p("2")), ("Suture 2-0", 2, "open", self.p("3"))])
        self.put(c, self.suture, 4, "hold")
        self.assertEqual([(r["qty"], r["open_how"]) for r in PC.items(self.conn, 1, c) if r["item_id"] == self.suture], [(4, "hold")])
        self.put(c, self.gauze, 0)
        self.assertEqual([r["item_id"] for r in PC.items(self.conn, 1, c)], [self.drape, self.suture])
        self.assertIn("dentist or a manager", self.prefused(PC.set_item, self.user("asst"), c, self.gauze, 1, "open"))
        self.assertIn("implant", self.prefused(PC.set_item, d, c, self.hip, 1, "open"))
        self.assertIn("price list", self.prefused(PC.set_item, d, c, self.hip + 999, 1, "open"))
        self.assertIn("opened for every case or held", self.prefused(PC.set_item, d, c, self.gauze, 1, "maybe"))
        for bad in (-1, 1000, "2", True, 2.0, None):
            self.assertIn("0 to 999", self.prefused(PC.set_item, d, c, self.gauze, bad, "open"))
        self.assertIn("not found", self.prefused(PC.set_item, d, c + 50, self.gauze, 1, "open"))
        self.assertIn("not on the card", self.prefused(PC.set_item, d, c, self.gauze, 0, "open"))
        TI.set_price(self.conn, self.clinic, self.user("mgr"), self.gauze, "consumable", "2", active=False)
        self.conn.commit()
        self.assertIn("price list", self.prefused(PC.set_item, d, c, self.gauze, 1, "open"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'theatre.pref_item'").fetchone()[0], 5)


class InTheatre(Svc):
    def test_the_surgeons_own_card_comes_first(self):
        cid = self.in_theatre()
        case = self.case(cid)
        self.assertIsNone(PC.card_for_case(self.conn, 1, case))
        anyone = self.card(" appendicectomy ")
        self.assertEqual(PC.card_for_case(self.conn, 1, case)["id"], anyone)
        other = self.card("Appendicectomy", self.second)
        self.assertEqual(PC.card_for_case(self.conn, 1, case)["id"], anyone)
        mine = self.card("Appendicectomy", self.surgeon)
        self.assertEqual(PC.card_for_case(self.conn, 1, case)["id"], mine)
        PC.save_card(self.conn, self.clinic, self.user("dent"), "Appendicectomy", self.surgeon, card_id=mine, active=False)
        self.conn.commit()
        self.assertEqual(PC.card_for_case(self.conn, 1, case)["id"], anyone)
        PC.save_card(self.conn, self.clinic, self.user("dent"), "Appendicectomy", card_id=anyone, active=False)
        self.conn.commit()
        self.assertIsNone(PC.card_for_case(self.conn, 1, case))
        self.assertNotEqual(other, anyone)

    def test_recording_from_the_card(self):
        c = self.card()
        self.put(c, self.suture, 2)
        self.put(c, self.gauze, 5)
        self.put(c, self.drape, 1, "hold")
        cid = self.in_theatre()
        a = self.user("asst")
        before = self.balance()
        ids = PC.use_card(self.conn, self.clinic, a, cid, c, {self.suture: 3, self.gauze: 5, self.drape: 0}, now=mins(70))
        self.conn.commit()
        rows = TI.for_case(self.conn, 1, cid)
        self.assertEqual([r["id"] for r in rows], ids)
        self.assertEqual(sorted((r["item_id"], r["qty"], r["amount_p"]) for r in rows),
                         sorted([(self.suture, 3, self.p("9")), (self.gauze, 5, self.p("10"))]))
        self.assertEqual(self.balance() - before, self.p("19"))
        self.assertEqual(ST.level(self.conn, 1, self.suture), 37)
        self.assertEqual(ST.level(self.conn, 1, self.drape), 20)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.pref_card_use'").fetchone()[0], "2 items")

    def test_one_refusal_records_nothing(self):
        c = self.card()
        self.put(c, self.suture, 2)
        self.put(c, self.gauze, 5)
        cid = self.in_theatre()
        a = self.user("asst")
        self.assertIn("Only clinical staff", self.prefused(PC.use_card, self.user("desk"), cid, c, {self.suture: 1}))
        self.assertIn("Give at least one", self.prefused(PC.use_card, a, cid, c, {self.suture: 0, self.gauze: 0}))
        self.assertIn("Give at least one", self.prefused(PC.use_card, a, cid, c, {}))
        self.assertIn("Give at least one", self.prefused(PC.use_card, a, cid, c, None))
        self.assertIn("not on the card", self.prefused(PC.use_card, a, cid, c, {self.drape: 1}))
        self.assertEqual(self.prefused(PC.use_card, a, cid, c, {self.suture: 1, self.gauze: 1000}),
                         "Give each quantity as a whole number from 1 to 999, or 0 when it was not opened.")
        theirs = self.card("Appendicectomy", self.second)
        self.put(theirs, self.suture, 1)
        self.assertIn("not for this operation", self.prefused(PC.use_card, a, cid, theirs, {self.suture: 1}))
        self.assertIn("1 to 999", self.prefused(PC.use_card, a, cid, c, {self.suture: "2"}))
        self.assertIn("not found", self.prefused(PC.use_card, a, cid, c + 50, {self.suture: 1}))
        self.assertIn("stock", self.prefused(PC.use_card, a, cid, c, {self.suture: 2, self.gauze: 999}))
        other = self.card("Hernia repair")
        self.put(other, self.suture, 1)
        self.assertIn("not for this operation", self.prefused(PC.use_card, a, cid, other, {self.suture: 1}))
        PC.save_card(self.conn, self.clinic, self.user("dent"), "Appendicectomy", card_id=c, active=False)
        self.conn.commit()
        self.assertIn("no longer in use", self.prefused(PC.use_card, a, cid, c, {self.suture: 1}))
        self.assertEqual(self.count("theatre_item_uses"), 0)

    def test_not_before_or_after_theatre(self):
        c = self.card()
        self.put(c, self.suture, 2)
        booked = self.book(start=300)
        self.conn.commit()
        self.assertIn("in theatre", self.prefused(PC.use_card, self.user("asst"), booked, c, {self.suture: 1}))


class Usage(Svc):
    def test_how_often_each_item_was_used(self):
        c = self.card()
        self.put(c, self.suture, 2)
        self.put(c, self.gauze, 5)
        a = self.user("asst")
        cid = self.in_theatre()
        PC.use_card(self.conn, self.clinic, a, cid, c, {self.suture: 2, self.gauze: 5}, now=mins(70))
        TI.use(self.conn, self.clinic, a, cid, self.suture, 1, now=mins(75))
        self.conn.commit()
        self.run_to(cid, "patient_out", skip=1)
        self.conn.commit()
        self.assertEqual(PC.usage(self.conn, 1, c), {"cases": 1, "used": {self.suture: 1, self.gauze: 1}})
        second = self.book(start=300)
        self.step("bring_in", second, 290)
        TI.use(self.conn, self.clinic, a, second, self.suture, 1, now=mins(300))
        gone = TI.use(self.conn, self.clinic, a, second, self.gauze, 1, now=mins(301))
        TI.take_back(self.conn, self.clinic, self.user("mgr"), gone, "Recorded in error")
        self.conn.commit()
        self.assertEqual(PC.usage(self.conn, 1, c)["cases"], 1)
        self.run_to(second, "patient_out", base=300, skip=1)
        other = self.book(procedure="Hernia repair", start=500)
        self.step("bring_in", other, 490)
        TI.use(self.conn, self.clinic, a, other, self.gauze, 1, now=mins(500))
        self.run_to(other, "patient_out", base=500, skip=1)
        self.conn.commit()
        self.assertEqual(PC.usage(self.conn, 1, c), {"cases": 2, "used": {self.suture: 2, self.gauze: 1}})
        mine = self.card("Appendicectomy", self.second)
        self.assertEqual(PC.usage(self.conn, 1, mine), {"cases": 0, "used": {}})


class DatabaseRules(Svc):
    def test_database_rules(self):
        c = self.card()
        self.put(c, self.suture, 2)
        d = self.user("dent")["id"]
        bad = [("UPDATE theatre_pref_items SET qty = 0 WHERE card_id = ?", (c,)),
               ("UPDATE theatre_pref_items SET qty = 1000 WHERE card_id = ?", (c,)),
               ("UPDATE theatre_pref_items SET open_how = 'maybe' WHERE card_id = ?", (c,)),
               ("INSERT INTO theatre_pref_items(clinic_id, card_id, item_id, qty, open_how) VALUES (1, ?, ?, 1, 'open')", (c, self.suture)),
               ("INSERT INTO theatre_pref_cards(clinic_id, procedure_name, procedure_key, created_by) VALUES (1, 'Appendicectomy', 'appendicectomy', ?)", (d,)),
               ("INSERT INTO theatre_pref_cards(clinic_id, procedure_name, procedure_key, created_by) VALUES (1, 'A', 'a', ?)", (d,)),
               ("INSERT INTO theatre_pref_cards(clinic_id, procedure_name, procedure_key, created_by) VALUES (1, 'Other', '', ?)", (d,)),
               ("UPDATE theatre_pref_cards SET active = 2 WHERE id = ?", (c,))]
        mine = self.card("Appendicectomy", self.surgeon)
        bad.append(("INSERT INTO theatre_pref_cards(clinic_id, procedure_name, procedure_key, surgeon_provider_id, created_by) VALUES (1, 'Appendix', 'appendicectomy', ?, ?)",
                    (self.surgeon, d)))
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        self.assertNotEqual(mine, c)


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
        asst, dent = self.login("asst"), self.login("dent")
        self.assertIn("/theatre/cards", self.page(asst, f"/theatre/case/{cid}/items"))
        self.assertIn("/theatre/cards", self.page(asst, "/theatre?date=" + start[:10]))
        self.assertNotIn("Save the card", self.page(asst, "/theatre/cards"))
        self.post(asst, "/theatre/cards", {"procedure_name": "Hip replacement"})
        self.assertEqual(self.count("theatre_pref_cards"), 0)
        self.post(dent, "/theatre/cards", {"procedure_name": "<b>Hip</b> replacement", "surgeon_id": ""})
        self.post(dent, "/theatre/cards", {"procedure_name": "Hip replacement", "surgeon_id": str(self.surgeon)})
        self.assertEqual(self.count("theatre_pref_cards"), 2)
        mine = self.conn.execute("SELECT id FROM theatre_pref_cards WHERE surgeon_provider_id IS NOT NULL").fetchone()[0]
        self.assertIn("&lt;b&gt;Hip&lt;/b&gt;", self.page(asst, "/theatre/cards"))
        self.post(dent, f"/theatre/cards/{mine}/items", {"item_id": str(self.suture), "qty": "2", "open_how": "open"})
        self.post(dent, f"/theatre/cards/{mine}/items", {"item_id": str(self.drape), "qty": "1", "open_how": "hold"})
        self.post(asst, f"/theatre/cards/{mine}/items", {"item_id": str(self.gauze), "qty": "1", "open_how": "open"})
        self.assertEqual(self.count("theatre_pref_items"), 2)
        self.assertEqual(asst.get("/theatre/cards/9999").status_code, 404)
        self.assertNotIn("Save the item", self.page(asst, f"/theatre/cards/{mine}"))
        page = self.page(dent, f"/theatre/cards/{mine}")
        self.assertIn("Suture 2-0", page)
        self.assertIn("Hold, open if needed", page)
        self.assertIn("Used in 0 of the last 0 cases", page)
        items = self.page(asst, f"/theatre/case/{cid}/items")
        self.assertIn("From the preference card", items)
        self.assertIn(f'name="qty_{self.suture}" inputmode="numeric" maxlength="3" value="2"', items)
        self.assertIn(f'name="qty_{self.drape}" inputmode="numeric" maxlength="3" value="0"', items)
        out = self.post(asst, f"/theatre/case/{cid}/items/card", {"card_id": str(mine), f"qty_{self.suture}": "2", f"qty_{self.drape}": "x"},
                        follow_redirects=True).get_data(as_text=True)
        self.assertIn("1 to 999", out)
        self.assertEqual(self.count("theatre_item_uses"), 0)
        self.post(asst, f"/theatre/case/{cid}/items/card", {"card_id": str(mine), f"qty_{self.suture}": "2", f"qty_{self.drape}": ""})
        self.assertEqual(self.count("theatre_item_uses"), 1)
        self.post(dent, f"/theatre/cards/{mine}", {"procedure_name": "Hip replacement", "surgeon_id": str(self.surgeon), "active": ""})
        self.assertEqual(self.conn.execute("SELECT active FROM theatre_pref_cards WHERE id = ?", (mine,)).fetchone()[0], 0)
        self.assertIn("Stopped", self.page(asst, "/theatre/cards"))
