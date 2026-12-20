"""v0.173: part supply and owings. A clinician dispenses part of a prescription item and owes the rest; the rest is handed over later as the
same dispense, with its own charge at the first part's unit price, the checks run again, and a manager for a controlled medicine. An owing can
be closed as not needed, closes when the dispense is taken back, and runs out after 28 days for a controlled medicine or six months for others
(UK rules as the default). All data here is made up."""
from datetime import datetime, time, timedelta

from tests.test_v83 import Svc as V83
from tests.test_v144 import record_death
from dental_os.services import owings as OW, pharmacy as PH, prescriptions as RX, privacy, stock as ST
from dental_os.services.timeutil import parse_date


class Svc(V83):
    def owe(self, drug="Amoxicillin", qty=10, owed=5, price="2", have=100, who="dent", **kw):
        item = self.linked(drug, price=price, have=have)
        rx_id, items = self.rx(drug)
        self.t0 = parse_date(RX.get(self.conn, 1, rx_id)["issued_on"])
        did, oid = OW.part_dispense(self.conn, self.clinic, self.user(who), items[0], qty, owed, **kw)
        self.conn.commit()
        return item, did, oid

    def on(self, days):
        return datetime.combine(self.t0 + timedelta(days=days), time(10, 0))

    def orefused(self, fn, *a, **kw):
        self.conn.commit()
        tables = ("dispense_owings", "dispenses", "dispense_batches", "owing_batches", "stock_moves", "procedures")
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in tables}
        with self.assertRaises(OW.OwingError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in tables}, snap)
        return str(cm.exception)


class PartSupply(Svc):
    def test_part_dispense_records_what_is_owed(self):
        self.linked("Amoxicillin", price="2")
        _rx, items = self.rx("Amoxicillin")
        d = self.user("dent")
        for bad in (0, -1, "5", None, True, 2.5):
            self.assertIn("how many are owed", self.orefused(OW.part_dispense, d, items[0], 10, bad))
        self.assertIn("how many were handed over", self.orefused(OW.part_dispense, d, items[0], 0, 5))
        self.assertIn("not found", self.orefused(OW.part_dispense, d, 9999, 10, 5))
        did, oid = OW.part_dispense(self.conn, self.clinic, d, items[0], 10, 5)
        self.conn.commit()
        o = OW.get(self.conn, 1, oid)
        self.assertEqual((o["dispense_id"], o["owed_qty"], o["unit_price_p"], o["status"], o["patient_id"], o["made_by"]),
                         (did, 5, self.price("2"), "open", 1, d["id"]))
        self.assertEqual(PH.get_dispense(self.conn, 1, did)["qty"], 10)
        self.assertEqual(self.balance(), self.price("20"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'pharmacy.owe'").fetchone()[0], "5 units owed")
        self.assertIn("already been dispensed", self.orefused(OW.part_dispense, d, items[0], 1, 1))
        self.assertIsNone(OW.get(self.conn, 2, oid))
        for v in (True, "1", 0):
            self.assertIsNone(OW.get(self.conn, 1, v))


class Supply(Svc):
    def test_the_rest_is_handed_over_as_the_same_dispense(self):
        item, did, oid = self.owe(qty=10, owed=5, price="2")
        PH.link(self.conn, self.clinic, 1, self.drug["Amoxicillin"], item, "3")      # a later price change does not alter the owing
        self.conn.commit()
        self.assertIn("clinical staff", self.orefused(OW.supply, self.user("desk"), oid, now=self.on(1)))
        self.assertIn("not found", self.orefused(OW.supply, self.user("asst"), 9999, now=self.on(1)))
        OW.supply(self.conn, self.clinic, self.user("asst"), oid, now=self.on(1))
        self.conn.commit()
        dsp = PH.get_dispense(self.conn, 1, did)
        self.assertEqual((dsp["qty"], dsp["amount_p"], dsp["status"]), (15, self.price("30"), "dispensed"))
        self.assertEqual(ST.level(self.conn, 1, item), 85)
        self.assertEqual(self.balance(), self.price("30"))
        self.assertEqual(self.conn.execute("SELECT SUM(qty) FROM dispense_batches WHERE dispense_id = ?", (did,)).fetchone()[0], 10)
        self.assertEqual(self.conn.execute("SELECT SUM(qty) FROM owing_batches WHERE owing_id = ?", (oid,)).fetchone()[0], 5)
        o = OW.get(self.conn, 1, oid)
        self.assertEqual((o["status"], o["closed_by"], o["safety_stops"]), ("supplied", self.user("asst")["id"], 0))
        self.assertIsNotNone(o["procedure_id"])
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'pharmacy.owing_supplied'").fetchone()[0], "5 units")
        self.assertIn("already closed", self.orefused(OW.supply, self.user("asst"), oid, now=self.on(2)))
        self.assertIn("already closed", self.orefused(OW.cancel, self.user("asst"), oid, "Not needed"))

    def test_a_free_medicine_puts_no_charge(self):
        item, did, oid = self.owe(price="0")
        OW.supply(self.conn, self.clinic, self.user("asst"), oid, now=self.on(1))
        self.conn.commit()
        self.assertIsNone(OW.get(self.conn, 1, oid)["procedure_id"])
        self.assertEqual(PH.get_dispense(self.conn, 1, did)["amount_p"], 0)

    def test_a_closed_period_refuses_the_charge(self):
        from dental_os.services import periodlock
        import datetime as _dt
        _item, _did, oid = self.owe()
        periodlock.set_lock(self.conn, self.clinic, 1, (self.t0 - _dt.timedelta(days=1)).isoformat(), "Closed")
        self.conn.commit()
        self.assertNotEqual(self.orefused(OW.supply, self.user("asst"), oid, now=self.on(-2)), "")
        OW.supply(self.conn, self.clinic, self.user("asst"), oid, now=self.on(0))
        self.conn.commit()

    def test_not_enough_stock(self):
        item, did, oid = self.owe(qty=10, owed=5, have=12)
        self.assertNotEqual(self.orefused(OW.supply, self.user("asst"), oid, now=self.on(1)), "")
        ST.move(self.conn, self.clinic, 1, item, "receive", 10, unit_cost_p=10)
        self.conn.commit()
        OW.supply(self.conn, self.clinic, self.user("asst"), oid, now=self.on(1))
        self.conn.commit()
        self.assertEqual(OW.get(self.conn, 1, oid)["status"], "supplied")

    def test_time_limits(self):
        self.assertEqual(OW.last_day("2026-01-01", 1), parse_date("2026-01-28"))
        self.assertEqual(OW.last_day("2026-01-01", 0), parse_date("2026-06-30"))
        self.assertEqual(OW.last_day(parse_date("2026-08-31"), 0), parse_date("2027-02-27"))
        _item, _did, oid = self.owe()
        last = OW.last_day(self.t0, 0)
        late = datetime.combine(last + timedelta(days=1), time(9, 0))
        self.assertIn("time to hand over the rest", self.orefused(OW.supply, self.user("asst"), oid, now=late))
        OW.supply(self.conn, self.clinic, self.user("asst"), oid, now=datetime.combine(last, time(9, 0)))
        self.conn.commit()

    def test_controlled_needs_a_manager_and_28_days(self):
        self.conn.execute("UPDATE drugs SET controlled = 1 WHERE name = 'Amoxicillin'")
        self.conn.commit()
        _item, _did, oid = self.owe(who="mgr")
        self.assertIn("Only a manager", self.orefused(OW.supply, self.user("dent"), oid, now=self.on(1)))
        self.assertIn("time to hand over the rest", self.orefused(OW.supply, self.user("mgr"), oid, now=self.on(28)))
        OW.supply(self.conn, self.clinic, self.user("mgr"), oid, now=self.on(27))
        self.conn.commit()

    def test_checks_run_again(self):
        _item, did, oid = self.owe()
        self.conn.execute("INSERT INTO patient_alerts(clinic_id, patient_id, kind, severity, text) VALUES (1, 1, 'allergy', 'critical', 'Penicillin')")
        self.conn.commit()
        self.assertIn("Ask a dentist or a manager", self.orefused(OW.supply, self.user("asst"), oid, now=self.on(1)))
        for bad in (None, "", "ok", 12):
            self.assertIn("Write why", self.orefused(OW.supply, self.user("dent"), oid, reason=bad, now=self.on(1)))
        OW.supply(self.conn, self.clinic, self.user("dent"), oid, reason="  Checked with the person " + "x" * 400, now=self.on(1))
        self.conn.commit()
        o = OW.get(self.conn, 1, oid)
        self.assertEqual((o["safety_stops"], len(o["safety_reason"])), (1, 300))
        self.assertTrue(o["safety_reason"].startswith("Checked"))
        self.assertIn("overridden", self.conn.execute("SELECT detail FROM audit_log WHERE action = 'pharmacy.owing_supplied'").fetchone()[0])

    def test_nothing_after_a_death_or_when_the_dispense_is_not_live(self):
        _item, did, oid = self.owe()
        record_death(self.conn)
        self.assertIn("has died", self.orefused(OW.supply, self.user("asst"), oid, now=self.on(1)))
        self.conn.execute("DELETE FROM deaths")
        self.conn.execute("UPDATE prescriptions SET status = 'cancelled'")
        self.conn.commit()
        self.assertIn("no longer live", self.orefused(OW.supply, self.user("asst"), oid, now=self.on(1)))


class Closing(Svc):
    def test_close_when_not_needed(self):
        _item, _did, oid = self.owe()
        self.assertIn("clinical staff", self.orefused(OW.cancel, self.user("desk"), oid, "Got it elsewhere"))
        self.assertIn("Say why", self.orefused(OW.cancel, self.user("asst"), oid, "   "))
        self.assertIn("not found", self.orefused(OW.cancel, self.user("asst"), 9999, "Got it elsewhere"))
        OW.cancel(self.conn, self.clinic, self.user("asst"), oid, "Got it   elsewhere")
        self.conn.commit()
        o = OW.get(self.conn, 1, oid)
        self.assertEqual((o["status"], o["close_reason"]), ("cancelled", "Got it elsewhere"))
        self.assertIn("already closed", self.orefused(OW.supply, self.user("asst"), oid, now=self.on(1)))
        self.assertNotIn("elsewhere", " ".join(r[0] or "" for r in self.conn.execute("SELECT detail FROM audit_log")))

    def test_taking_back_returns_all_and_voids_both_charges(self):
        item, did, oid = self.owe(qty=10, owed=5, price="2")
        OW.supply(self.conn, self.clinic, self.user("asst"), oid, now=self.on(1))
        self.conn.commit()
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Wrong person")
        self.conn.commit()
        self.assertEqual(ST.level(self.conn, 1, item), 100)
        self.assertEqual(self.balance(), 0)
        self.assertEqual(OW.get(self.conn, 1, oid)["status"], "supplied")

    def test_taking_back_closes_an_open_owing(self):
        item, did, oid = self.owe()
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Wrong person")
        self.conn.commit()
        o = OW.get(self.conn, 1, oid)
        self.assertEqual((o["status"], o["close_reason"]), ("cancelled", "The dispense was taken back."))
        self.assertEqual(ST.level(self.conn, 1, item), 100)

    def test_a_plain_dispense_can_still_be_taken_back(self):
        item = self.linked("Amoxicillin")
        _rx, items = self.rx("Amoxicillin")
        did = PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 10)
        PH.return_dispense(self.conn, self.clinic, self.user("mgr"), did, "Wrong person")
        self.conn.commit()
        self.assertEqual(ST.level(self.conn, 1, item), 100)


class Listing(Svc):
    def test_open_list(self):
        item, _did, oid = self.owe(qty=10, owed=95, have=100)
        rows = OW.open_list(self.conn, self.clinic, now=self.on(0))
        self.assertEqual(len(rows), 1)
        x = rows[0]
        self.assertEqual((x["o"]["id"], x["in_date"], x["enough"], x["expired"], x["stop"], x["last_day"]),
                         (oid, 90, False, False, False, OW.last_day(self.t0, 0)))
        self.assertEqual(x["days_left"], (OW.last_day(self.t0, 0) - self.t0).days)
        late = datetime.combine(OW.last_day(self.t0, 0) + timedelta(days=1), time(9, 0))
        self.assertTrue(OW.open_list(self.conn, self.clinic, now=late)[0]["expired"])
        on_last = datetime.combine(OW.last_day(self.t0, 0), time(9, 0))
        self.assertFalse(OW.open_list(self.conn, self.clinic, now=on_last)[0]["expired"])
        self.conn.execute("INSERT INTO patient_alerts(clinic_id, patient_id, kind, severity, text) VALUES (1, 1, 'allergy', 'critical', 'Penicillin')")
        self.assertTrue(OW.open_list(self.conn, self.clinic, now=self.on(0))[0]["stop"])
        self.assertEqual(OW.open_list(self.conn, self.other, now=self.on(0)), [])
        OW.cancel(self.conn, self.clinic, self.user("asst"), oid, "Not needed")
        self.assertEqual(OW.open_list(self.conn, self.clinic, now=self.on(0)), [])

    def test_the_soonest_last_day_comes_first(self):
        _item, _did, first = self.owe(qty=5, owed=2)
        self.conn.execute("UPDATE drugs SET controlled = 1 WHERE name = 'Metronidazole'")
        self.conn.commit()
        item2 = self.stock_item(name="Metronidazole 400 mg")
        PH.link(self.conn, self.clinic, 1, self.drug["Metronidazole"], item2, "1")
        _rx, items = self.rx("Metronidazole")
        _d, second = OW.part_dispense(self.conn, self.clinic, self.user("mgr"), items[0], 5, 2)
        self.conn.commit()
        self.assertEqual([x["o"]["id"] for x in OW.open_list(self.conn, self.clinic, now=self.on(0))], [second, first])

    def test_records(self):
        self.assertIn("dispense_owings", privacy.DIRECT)
        _item, did, oid = self.owe(price="0")
        OW.cancel(self.conn, self.clinic, self.user("asst"), oid, "Bought it at Kofi's chemist")
        self.conn.execute("UPDATE dispense_owings SET safety_reason = 'Asked Dr Mensah' WHERE id = ?", (oid,))
        self.conn.execute("UPDATE prescriptions SET status = 'cancelled'")
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.conn.commit()
        o = OW.get(self.conn, 1, oid)
        self.assertEqual((o["close_reason"], o["safety_reason"]), ("[removed]", ""))

    def test_database_rules(self):
        _item, did, oid = self.owe()
        bad = [("UPDATE dispense_owings SET owed_qty = 0 WHERE id = ?", (oid,)),
               ("UPDATE dispense_owings SET unit_price_p = -1 WHERE id = ?", (oid,)),
               ("UPDATE dispense_owings SET status = 'gone' WHERE id = ?", (oid,)),
               ("UPDATE dispense_owings SET status = 'supplied' WHERE id = ?", (oid,)),
               ("UPDATE dispense_owings SET closed_at = '2026-01-01' WHERE id = ?", (oid,)),
               ("UPDATE dispense_owings SET status = 'cancelled', closed_at = '2026-01-01' WHERE id = ?", (oid,)),
               ("UPDATE dispense_owings SET procedure_id = 1 WHERE id = ?", (oid,)),
               ("UPDATE dispense_owings SET safety_stops = -1 WHERE id = ?", (oid,)),
               ("INSERT INTO dispense_owings(clinic_id, dispense_id, patient_id, owed_qty, unit_price_p, made_by) VALUES (1, ?, 1, 1, 0, 1)", (did,))]
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        item = self.linked("Amoxicillin", price="2")
        _rx, items = self.rx("Amoxicillin")
        self.conn.commit()
        asst, mgr = self.login("asst"), self.login("mgr")
        page = self.page(asst, "/pharmacy")
        self.assertIn('name="owed"', page)
        self.assertIn("Nothing is owed.", page)
        self.assertIn("how many are owed", self.post(asst, f"/pharmacy/dispense/{items[0]}", {"qty": "10", "owed": "five"},
                                                     follow_redirects=True).get_data(as_text=True))
        r = self.post(asst, f"/pharmacy/dispense/{items[0]}", {"qty": "10", "owed": "5"})
        self.assertEqual(r.status_code, 302)
        oid = self.conn.execute("SELECT id FROM dispense_owings").fetchone()[0]
        page = self.page(asst, "/pharmacy")
        self.assertIn(f"/pharmacy/owing/{oid}/supply", page)
        self.assertIn("Hand over the rest", page)
        self.assertIn("Say why", self.post(asst, f"/pharmacy/owing/{oid}/close", {"reason": ""}, follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/pharmacy/owing/{oid}/supply", {})
        self.assertEqual(self.conn.execute("SELECT status FROM dispense_owings").fetchone()[0], "supplied")
        self.assertIn("Nothing is owed.", self.page(mgr, "/pharmacy"))
        _rx2, items2 = self.rx("Amoxicillin")
        self.conn.commit()
        self.post(asst, f"/pharmacy/dispense/{items2[0]}", {"qty": "10"})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM dispense_owings").fetchone()[0], 1)
        for url in ("/pharmacy/owing/9999/supply", "/pharmacy/owing/9999/close"):
            self.assertEqual(self.post(asst, url, {}).status_code, 404)
        other = self.login("mgr2")
        self.assertEqual(self.post(other, f"/pharmacy/owing/{oid}/close", {"reason": "x"}).status_code, 404)
