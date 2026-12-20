"""v0.197: infections linked to lines and catheters. Clinical staff record a bloodstream infection on a central line or PICC line (a CLABSI)
or a urinary tract infection on a urinary catheter (a CAUTI), with the date of the event. The NHSN timing rule is kept: the device had been
in for more than two days in a row on that date (the day it went in is day 1) and was still in on that day or the day before. One record
per device; a dentist or a manager strikes out a mistake. The report gives infections per 1,000 device days. All data here is made up."""
import datetime

from tests.test_v194 import Svc as Base, NOW, t, later
from dental_os.services import deviceinfections as DI, devices as D, merge, privacy, visits as V


def day(n=0):
    return (NOW.date() + datetime.timedelta(days=n)).isoformat()


class Svc(Base):
    def irefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("device_infections", "audit_log")
        snap = [tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        if fn is not DI.report:
            kw.setdefault("now", later(days=5))
        with self.assertRaises(DI.InfectionError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def found(self, did, on=None, user="asst", now=None):
        e = DI.record(self.conn, self.clinic, self.user(user), did, on or day(2), now=now or later(days=5))
        self.conn.commit()
        return e


class Recording(Svc):
    def test_an_infection_on_a_line_from_the_third_day(self):
        self.assertEqual(set(DI.EVENTS), {"clabsi", "cauti"})
        self.assertEqual(DI.DEVICE_EVENT, {"central_line": "clabsi", "picc": "clabsi", "urinary_catheter": "cauti"})
        vid = self.visit()
        line = self.put(vid, "central_line", "Right neck")                         # in at 10:00 on 8 December, day 1
        self.assertIn("clinical", self.irefused(DI.record, self.user("desk"), line, day(2)))
        for bad in (9999, "1", True):
            self.assertIn("device was not found", self.irefused(DI.record, self.user(), bad, day(2)))
        cannula = self.put(vid, "peripheral_cannula")
        self.assertIn("central line, a PICC line or a urinary catheter", self.irefused(DI.record, self.user(), cannula, day(2)))
        for bad in ("10 Dec", "2026-12-1O", "2026-12-9", None, 20261210):
            self.assertIn("2026-12-31", self.irefused(DI.record, self.user(), line, bad))
        self.assertIn("future", self.irefused(DI.record, self.user(), line, day(2), now=later(days=1)))
        self.assertIn("before the device was put in", self.irefused(DI.record, self.user(), line, day(-1)))
        self.assertIn("third day", self.irefused(DI.record, self.user(), line, day(0)))
        self.assertIn("third day", self.irefused(DI.record, self.user(), line, day(1)))
        e = self.found(line, day(2))
        r = DI.get(self.conn, 1, e)
        self.assertEqual((r["patient_id"], r["device_id"], r["event"], r["event_on"], r["recorded_by"], r["recorded_at"], r["void_reason"]),
                         (1, line, "clabsi", day(2), self.user()["id"], "2026-12-13 10:00", ""))
        self.assertIsNone(DI.get(self.conn, 2, e))
        self.assertIn("already recorded", self.irefused(DI.record, self.user(), line, day(3)))
        cath = self.put(vid, "urinary_catheter")
        self.assertEqual(DI.get(self.conn, 1, self.found(cath, day(4)))["event"], "cauti")
        picc = self.put(vid, "picc")
        self.assertEqual(DI.get(self.conn, 1, self.found(picc, day(2)))["event"], "clabsi")
        log = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'dai.%' ORDER BY id").fetchall()
        self.assertEqual([tuple(x) for x in log], [("dai.record", "clabsi"), ("dai.record", "cauti"), ("dai.record", "clabsi")])

    def test_a_device_taken_out_counts_on_that_day_and_the_next_only(self):
        vid = self.visit()
        a, b, c = self.put(vid, "urinary_catheter"), self.put(vid, "urinary_catheter"), self.put(vid, "central_line")
        for d, n in ((a, 2), (b, 2), (c, 1)):
            D.remove(self.conn, self.clinic, self.user(), d, "not_needed", at=t(days=n), now=later(days=3))
        self.conn.commit()
        self.assertIn("still in on that day or the day before", self.irefused(DI.record, self.user(), a, day(4)))
        self.assertEqual(DI.get(self.conn, 1, self.found(a, day(3)))["event_on"], day(3))     # out on day 3, event the day after
        self.assertEqual(DI.get(self.conn, 1, self.found(b, day(2)))["event_on"], day(2))     # out on the day of the event
        self.assertIn("still in on that day or the day before", self.irefused(DI.record, self.user(), c, day(3)))
        self.assertTrue(self.found(c, day(2)))                                                # out on day 2, the event on day 3

    def test_a_struck_out_device_and_another_clinic(self):
        vid = self.visit()
        d = self.put(vid, "central_line")
        D.strike(self.conn, self.clinic, self.user("dent"), d, "entered_in_error", now=NOW)
        self.conn.commit()
        self.assertIn("struck out", self.irefused(DI.record, self.user(), d, day(2)))
        theirs = V.arrive(self.conn, self.other, 5, 3, "inpatient", now=NOW)
        self.conn.commit()
        foreign = D.insert(self.conn, self.other, self.user("mgr2"), theirs, "central_line", "", now=NOW)
        self.conn.commit()
        self.assertIn("device was not found", self.irefused(DI.record, self.user(), foreign, day(2)))


class Striking(Svc):
    def test_a_dentist_or_manager_strikes_out_a_mistake(self):
        line = self.put(self.visit(), "central_line")
        e = self.found(line)
        self.assertIn("dentist or a manager", self.irefused(DI.strike, self.user(), e, "entered_in_error"))
        for bad in (9999, "1", True):
            self.assertIn("record was not found", self.irefused(DI.strike, self.user("dent"), bad, "entered_in_error"))
        self.assertIn("reason", self.irefused(DI.strike, self.user("dent"), e, "bored"))
        DI.strike(self.conn, self.clinic, self.user("mgr"), e, "not_confirmed", now=later(days=6))
        self.conn.commit()
        r = DI.get(self.conn, 1, e)
        self.assertEqual((r["void_reason"], r["voided_at"], r["voided_by"]), ("not_confirmed", "2026-12-14 10:00", self.user("mgr")["id"]))
        self.assertIn("already struck out", self.irefused(DI.strike, self.user("dent"), e, "entered_in_error"))
        again = self.found(line, day(3))                                            # a new record once the old one is struck out
        self.assertEqual([x["id"] for x in DI.for_devices(self.conn, 1, [line])[line]], [again, e])
        self.assertEqual(DI.for_devices(self.conn, 2, [line]), {})
        self.assertEqual(DI.for_devices(self.conn, 1, []), {})
        self.assertEqual(DI.for_devices(self.conn, 1, [True, "1"]), {})
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'dai.strike'").fetchall()
        self.assertEqual([x["detail"] for x in log], ["not_confirmed"])


class Report(Svc):
    def test_infections_per_thousand_device_days(self):
        vid = self.visit()
        line, picc, cath, spare = (self.put(vid, k) for k in ("central_line", "picc", "urinary_catheter", "urinary_catheter"))
        D.remove(self.conn, self.clinic, self.user(), picc, "not_needed", at=t(days=3), now=later(days=4))
        self.conn.commit()
        self.found(line, day(2))
        self.found(cath, day(3))
        struck = self.found(spare, day(3))
        DI.strike(self.conn, self.clinic, self.user("dent"), struck, "entered_in_error", now=later(days=5))
        self.conn.commit()
        rep = DI.report(self.conn, self.clinic, day(0), day(9))
        # central line in all 10 days, PICC 4 days (8 to 11 December): 14 line days; two urinary catheters 10 days each: 20
        self.assertEqual(rep["rows"]["clabsi"], {"infections": 1, "device_days": 14, "rate": 71.43})
        self.assertEqual(rep["rows"]["cauti"], {"infections": 1, "device_days": 20, "rate": 50.0})
        before = DI.report(self.conn, self.clinic, day(0), day(1))
        self.assertEqual(before["rows"]["clabsi"], {"infections": 0, "device_days": 4, "rate": 0.0})
        empty = DI.report(self.conn, self.other, day(0), day(9))
        self.assertEqual(empty["rows"]["cauti"], {"infections": 0, "device_days": 0, "rate": None})
        self.assertIn("2026-12-31", self.irefused(DI.report, "8 Dec", day(9)))
        self.assertIn("one year", self.irefused(DI.report, "2025-01-01", day(9)))
        self.assertEqual(DI.report(self.conn, self.clinic, day(3), day(3))["rows"]["cauti"]["infections"], 1)
        self.assertEqual(DI.report(self.conn, self.clinic, day(4), day(9))["rows"]["cauti"]["infections"], 0)


class Data(Svc):
    def test_patient_data_and_the_database_keeps_the_rules(self):
        self.assertIn("device_infections", privacy.DIRECT)
        line = self.put(self.visit(), "central_line")
        self.found(line)
        for sql in ("UPDATE device_infections SET event = 'vap'", "UPDATE device_infections SET void_reason = 'bored'",
                    f"INSERT INTO device_infections(clinic_id, patient_id, device_id, event, event_on, recorded_by, recorded_at) VALUES (1, 1, {line}, 'clabsi', '2026-12-11', 3, '2026-12-11 10:00')"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_records_move_with_a_merge(self):
        line = self.put(self.visit(2), "central_line")
        e = self.found(line)
        merge.merge(self.conn, self.clinic, 1, 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(DI.get(self.conn, 1, e)["patient_id"], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local, to_str
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = now - datetime.timedelta(days=3)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=start)
        self.conn.commit()
        mgr, asst = self.login("mgr"), self.login("asst")
        self.post(asst, f"/devices/visit/{vid}", {"kind": "central_line", "site": "Right neck", "at": to_str(start)})
        self.post(asst, f"/devices/visit/{vid}", {"kind": "peripheral_cannula", "site": "Left hand", "at": to_str(start)})
        line = self.conn.execute("SELECT * FROM invasive_devices WHERE kind = 'central_line'").fetchone()
        page = self.page(asst, f"/devices/visit/{vid}")
        self.assertEqual(page.count("Record an infection linked to this device"), 1)  # not offered for the cannula
        out = self.post(asst, f"/devices/{line['id']}/infection", {"on": "soon"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("2026-12-31", out)
        self.post(asst, f"/devices/{line['id']}/infection", {"on": now.date().isoformat()})
        e = self.conn.execute("SELECT * FROM device_infections").fetchone()
        self.assertEqual((e["device_id"], e["event"], e["event_on"]), (line["id"], "clabsi", now.date().isoformat()))
        page = self.page(asst, f"/devices/visit/{vid}")
        self.assertIn("Central line-associated bloodstream infection", page)
        self.assertNotIn("Record an infection linked to this device", page)
        self.assertIn("Central line-associated bloodstream infection", self.page(asst, "/devices/patient/1"))
        rep = self.page(asst, f"/devices?start={start.date().isoformat()}&end={now.date().isoformat()}")
        self.assertIn("Per 1,000 device days", rep)
        self.assertIn("250.0", rep)                                                 # one infection in four line days
        self.post(asst, f"/devices/infection/{e['id']}/strike", {"reason": "not_confirmed"})
        self.assertEqual(DI.get(self.conn, 1, e["id"])["void_reason"], "")
        self.post(mgr, f"/devices/infection/{e['id']}/strike", {"reason": "not_confirmed"})
        self.assertEqual(DI.get(self.conn, 1, e["id"])["void_reason"], "not_confirmed")
        self.assertIn("Record an infection linked to this device", self.page(asst, f"/devices/visit/{vid}"))
        self.assertEqual(asst.post("/devices/infection/9999/strike", data={"reason": "not_confirmed"}).status_code in (400, 404), True)
        self.assertEqual(asst.post("/devices/9999/infection", data={"on": "2026-12-08"}).status_code in (400, 404), True)
