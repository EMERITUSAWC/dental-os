"""v0.178: repeat prescriptions, laid out like NHS England's electronic repeat dispensing. A dentist or a manager authorises a written
prescription as issue 1 of 2 to 13 issues at 7 to 91 days apart, within a year; controlled medicines cannot be repeated. Each later issue needs
both questions asked, is a new prescription with its own items, is checked again against allergies, and is due one interval after the last (from
seven days before, earlier only with a reason). On hold, resume, cancel, the end with the authorising prescription, no issue after a death, and
the pages. All data here is made up."""
from datetime import datetime, time, timedelta

from tests.test_v83 import Svc as V83
from tests.test_v145 import record_death
from dental_os.services import pharmacy as PH, prescriptions as RX, privacy, repeats as R
from dental_os.services.timeutil import parse_date


class Svc(V83):
    def start(self, *drugs, n=6, gap=28):
        rx_id, items = self.rx(*(drugs or ("Ibuprofen", "Paracetamol")))
        sid = R.authorise(self.conn, self.clinic, self.user("dent"), rx_id, n, gap)
        self.conn.commit()
        self.t0 = parse_date(RX.get(self.conn, 1, rx_id)["issued_on"])
        return sid, rx_id, items

    def on(self, days):
        return datetime.combine(self.t0 + timedelta(days=days), time(10, 0))

    def give(self, sid, days, who="asst", **kw):
        kw.setdefault("still_taking", True)
        kw.setdefault("no_concerns", True)
        new = R.issue(self.conn, self.clinic, self.user(who), sid, kw.pop("still_taking"), kw.pop("no_concerns"), now=self.on(days), **kw)
        self.conn.commit()
        return new

    def rrefused(self, fn, *a, **kw):
        self.conn.commit()
        tables = ("repeat_series", "repeat_issues", "prescriptions", "prescription_items")
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in tables}
        with self.assertRaises(R.RepeatError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in tables}, snap)
        return str(cm.exception)


class Authorise(Svc):
    def test_authorise(self):
        rx_id, _items = self.rx("Ibuprofen")
        d = self.user("dent")
        self.assertIn("dentist or a manager", self.rrefused(R.authorise, self.user("asst"), rx_id, 6, 28))
        for bad in (9999, True, str(rx_id), None):
            self.assertIn("not found", self.rrefused(R.authorise, d, bad, 6, 28))
        for n, gap, words in ((1, 28, "from 2 to 13"), (14, 28, "from 2 to 13"), ("six", 28, "from 2 to 13"), (None, 28, "from 2 to 13"),
                              (6, 6, "from 7 to 91"), (6, 92, "from 7 to 91"), (6, "", "from 7 to 91"), (13, 29, "at most a year"),
                              (5, 91, "at most a year")):
            self.assertIn(words, self.rrefused(R.authorise, d, rx_id, n, gap))
        sid = R.authorise(self.conn, self.clinic, self.user("dent"), rx_id, " 13 ", "28")
        self.conn.commit()
        s = R.get(self.conn, 1, sid)
        self.assertEqual((s["issues"], s["interval_days"], s["status"], s["patient_id"], s["started_on"]),
                         (13, 28, "active", 1, RX.get(self.conn, 1, rx_id)["issued_on"]))
        first = R.issues(self.conn, sid)
        self.assertEqual([(i["issue_no"], i["prescription_id"], i["due_on"], i["issued_by"]) for i in first],
                         [(1, rx_id, s["started_on"], self.user("dent")["id"])])
        self.assertIn("already part of a repeat", self.rrefused(R.authorise, d, rx_id, 6, 28))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'repeat.authorise'").fetchone()[0],
                         f"repeat {sid}: 13 issues, every 28 days")
        self.assertIsNone(R.get(self.conn, 2, sid))
        rx2, _ = self.rx("Paracetamol")
        self.assertTrue(R.authorise(self.conn, self.clinic, self.user("mgr"), rx2, 2, 7))

    def test_what_cannot_be_repeated(self):
        d = self.user("dent")
        rx_id, _ = self.rx("Ibuprofen")
        self.conn.execute("UPDATE prescription_items SET controlled = 1 WHERE prescription_id = ?", (rx_id,))
        self.conn.commit()
        self.assertIn("controlled medicine", self.rrefused(R.authorise, d, rx_id, 6, 28))
        rx2, _ = self.rx("Paracetamol")
        RX.cancel(self.conn, self.clinic, d, rx2, "Wrong medicine")
        self.conn.commit()
        self.assertIn("cancelled prescription", self.rrefused(R.authorise, d, rx2, 6, 28))
        rx3, _ = self.rx("Paracetamol")
        record_death(self.conn)
        self.assertIn("has died", self.rrefused(R.authorise, d, rx3, 6, 28))
        self.conn.execute("DELETE FROM deaths")
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 1")
        self.conn.commit()
        self.assertIn("archived", self.rrefused(R.authorise, d, rx3, 6, 28))

    def test_an_issue_cannot_start_a_repeat_of_its_own(self):
        sid, _rx, _ = self.start()
        new = self.give(sid, 28)
        self.assertIn("already part of a repeat", self.rrefused(R.authorise, self.user("dent"), new, 6, 28))


class Issues(Svc):
    def test_each_issue_is_a_new_prescription(self):
        sid, rx_id, items = self.start(n=3, gap=28)
        self.assertEqual(R.next_issue(self.conn, R.get(self.conn, 1, sid)), (2, self.t0 + timedelta(days=28), self.t0 + timedelta(days=21)))
        self.assertIn("clinical staff", self.rrefused(R.issue, self.user("desk"), sid, True, True, now=self.on(28)))
        for v in (9999, True, str(sid)):
            self.assertIn("not found", self.rrefused(R.issue, self.user("asst"), v, True, True, now=self.on(28)))
        for st, nc in ((False, True), (True, False), (False, False), ("1", True), (True, 1)):
            self.assertIn("both questions", self.rrefused(R.issue, self.user("asst"), sid, st, nc, now=self.on(28)))
        new = self.give(sid, 21)
        self.assertNotEqual(new, rx_id)
        got = RX.items(self.conn, new)
        old = RX.items(self.conn, rx_id)
        self.assertEqual([(i["drug_id"], i["name"], i["dose"], i["days"], i["quantity"], i["controlled"]) for i in got],
                         [(i["drug_id"], i["name"], i["dose"], i["days"], i["quantity"], i["controlled"]) for i in old])
        new_rx = RX.get(self.conn, 1, new)
        self.assertEqual((new_rx["patient_id"], new_rx["provider_id"], new_rx["status"], new_rx["created_by"], new_rx["issued_on"]),
                         (1, 1, "issued", self.user("asst")["id"], (self.t0 + timedelta(days=21)).isoformat()))
        rows = R.issues(self.conn, sid)
        self.assertEqual([(i["issue_no"], i["due_on"], i["left_out"], i["early_reason"]) for i in rows][1],
                         (2, (self.t0 + timedelta(days=28)).isoformat(), 0, ""))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'repeat.issue'").fetchone()[0], f"repeat {sid}: issue 2 of 3")
        self.assertEqual(R.get(self.conn, 1, sid)["status"], "active")
        self.give(sid, 56, who="dent")
        s = R.get(self.conn, 1, sid)
        self.assertEqual(s["status"], "finished")
        self.assertIsNone(R.next_issue(self.conn, s))
        self.assertIn("This repeat has ended", self.rrefused(R.issue, self.user("asst"), sid, True, True, now=self.on(84)))
        self.assertEqual(len(R.issues(self.conn, sid)), 3)

    def test_timing(self):
        sid, _rx, _ = self.start(n=4, gap=28)
        a = self.user("asst")
        self.assertIn("not due yet", self.rrefused(R.issue, a, sid, True, True, now=self.on(20)))
        self.assertIn("not due yet", self.rrefused(R.issue, a, sid, True, True, early_reason="   ", now=self.on(0)))
        self.give(sid, 5, early_reason="Going   away for a month")
        row = R.issues(self.conn, sid)[1]
        self.assertEqual(row["early_reason"], "Going away for a month")
        self.assertIn(", early", self.conn.execute("SELECT detail FROM audit_log WHERE action = 'repeat.issue'").fetchone()[0])
        self.assertEqual(R.next_issue(self.conn, R.get(self.conn, 1, sid))[1], self.t0 + timedelta(days=56))
        self.assertIn("not due yet", self.rrefused(R.issue, a, sid, True, True, now=self.on(48)))
        self.give(sid, 49)
        self.give(sid, 100)
        self.assertEqual(R.get(self.conn, 1, sid)["status"], "finished")
        long_reason = "x" * 300
        sid2, _rx2, _ = self.start(n=2, gap=7)
        self.give(sid2, 0, early_reason=long_reason)
        self.assertEqual(len(R.issues(self.conn, sid2)[1]["early_reason"]), 200)

    def test_leaving_medicines_out(self):
        sid, _rx, items = self.start("Ibuprofen", "Paracetamol", n=3)
        a = self.user("asst")
        self.assertIn("at least one medicine", self.rrefused(R.issue, a, sid, True, True, item_ids=[], now=self.on(28)))
        other_rx, other_items = self.rx("Amoxicillin")
        self.assertIn("from this prescription", self.rrefused(R.issue, a, sid, True, True, item_ids=[items[0], other_items[0]], now=self.on(28)))
        new = self.give(sid, 28, item_ids=[items[1]])
        self.assertEqual([i["name"] for i in RX.items(self.conn, new)], ["Paracetamol"])
        self.assertEqual(R.issues(self.conn, sid)[1]["left_out"], 1)
        new = self.give(sid, 56)
        self.assertEqual(len(RX.items(self.conn, new)), 2)

    def test_checks_again_at_each_issue(self):
        sid, _rx, items = self.start("Ibuprofen", "Amoxicillin")
        a = self.user("asst")
        self.conn.execute("INSERT INTO patient_alerts(clinic_id, patient_id, kind, severity, text) VALUES (1, 1, 'allergy', 'critical', 'Penicillin')")
        self.conn.commit()
        self.assertIn("safety check stops", self.rrefused(R.issue, a, sid, True, True, now=self.on(28)))
        self.give(sid, 28, item_ids=[items[0]])
        self.conn.execute("UPDATE drugs SET active = 0 WHERE name = 'Ibuprofen'")
        self.conn.commit()
        self.assertIn("no longer on the clinic's medicines list", self.rrefused(R.issue, a, sid, True, True, item_ids=[items[0]], now=self.on(56)))
        self.conn.execute("UPDATE drugs SET active = 1, controlled = 1 WHERE name = 'Ibuprofen'")
        self.conn.commit()
        self.assertIn("now a controlled medicine", self.rrefused(R.issue, a, sid, True, True, item_ids=[items[0]], now=self.on(56)))

    def test_dispensing_an_issue_works_as_for_any_prescription(self):
        self.linked("Amoxicillin", price="2")
        sid, rx_id, items = self.start("Amoxicillin")
        PH.dispense(self.conn, self.clinic, self.user("dent"), items[0], 15)
        self.conn.commit()
        new = self.give(sid, 28)
        new_item = RX.items(self.conn, new)[0]["id"]
        PH.dispense(self.conn, self.clinic, self.user("dent"), new_item, 15)
        self.conn.commit()
        self.assertEqual(self.count("dispenses", "status = 'dispensed'"), 2)
        with self.assertRaises(PH.PharmacyError):
            PH.dispense(self.conn, self.clinic, self.user("dent"), new_item, 15)
        self.conn.rollback()


class Ending(Svc):
    def test_hold_resume_cancel(self):
        sid, _rx, _ = self.start()
        a, d = self.user("asst"), self.user("dent")
        self.assertIn("clinical staff", self.rrefused(R.hold, self.user("desk"), sid, "Rash"))
        self.assertIn("what the prescriber", self.rrefused(R.hold, a, sid, "  "))
        self.assertIn("not found", self.rrefused(R.hold, a, 9999, "Rash"))
        self.assertIn("not on hold", self.rrefused(R.resume, d, sid))
        R.hold(self.conn, self.clinic, a, sid, "New   rash since last issue")
        self.conn.commit()
        s = R.get(self.conn, 1, sid)
        self.assertEqual((s["status"], s["hold_reason"]), ("on_hold", "New rash since last issue"))
        self.assertIn("on hold", self.rrefused(R.issue, a, sid, True, True, now=self.on(28)))
        self.assertIn("Only an active", self.rrefused(R.hold, a, sid, "Again"))
        self.assertIn("dentist or a manager", self.rrefused(R.resume, a, sid))
        self.assertIn("not found", self.rrefused(R.resume, d, 9999))
        R.resume(self.conn, self.clinic, d, sid)
        self.conn.commit()
        s = R.get(self.conn, 1, sid)
        self.assertEqual((s["status"], s["hold_reason"]), ("active", ""))
        self.give(sid, 28)
        self.assertIn("dentist or a manager", self.rrefused(R.cancel, a, sid, "Stopped"))
        self.assertIn("Say why", self.rrefused(R.cancel, d, sid, ""))
        self.assertIn("not found", self.rrefused(R.cancel, d, 9999, "Stopped"))
        R.cancel(self.conn, self.clinic, d, sid, "Medicine stopped")
        self.conn.commit()
        s = R.get(self.conn, 1, sid)
        self.assertEqual((s["status"], s["end_reason"], s["ended_by"]), ("cancelled", "Medicine stopped", d["id"]))
        self.assertIn("ended", self.rrefused(R.issue, a, sid, True, True, now=self.on(56)))
        self.assertIn("already ended", self.rrefused(R.cancel, d, sid, "Again"))
        self.assertIn("Only an active", self.rrefused(R.hold, a, sid, "Again"))
        actions = [r[0] for r in self.conn.execute("SELECT action FROM audit_log WHERE action LIKE 'repeat.%' ORDER BY id")]
        self.assertEqual(actions, ["repeat.authorise", "repeat.hold", "repeat.resume", "repeat.issue", "repeat.cancel"])
        self.assertNotIn("rash", " ".join(r[0] for r in self.conn.execute("SELECT detail FROM audit_log")).lower())

    def test_a_held_repeat_can_be_cancelled(self):
        sid, _rx, _ = self.start()
        R.hold(self.conn, self.clinic, self.user("asst"), sid, "Rash")
        R.cancel(self.conn, self.clinic, self.user("mgr"), sid, "Stopped")
        self.conn.commit()
        self.assertEqual(R.get(self.conn, 1, sid)["status"], "cancelled")

    def test_cancelling_the_prescription_ends_the_repeat(self):
        sid, rx_id, _ = self.start()
        new = self.give(sid, 28)
        RX.cancel(self.conn, self.clinic, self.user("dent"), new, "Lost")
        self.conn.commit()
        self.assertEqual(R.get(self.conn, 1, sid)["status"], "active")
        RX.cancel(self.conn, self.clinic, self.user("dent"), rx_id, "Wrong dose")
        self.conn.commit()
        s = R.get(self.conn, 1, sid)
        self.assertEqual((s["status"], s["end_reason"]), ("cancelled", "The prescription was cancelled."))
        sid3, rx3, _ = self.start()
        R.hold(self.conn, self.clinic, self.user("asst"), sid3, "Rash")
        RX.cancel(self.conn, self.clinic, self.user("dent"), rx3, "Wrong dose")
        self.conn.commit()
        self.assertEqual(R.get(self.conn, 1, sid3)["status"], "cancelled")
        sid2, rx2, _ = self.start()
        R.cancel(self.conn, self.clinic, self.user("dent"), sid2, "Stopped")
        RX.cancel(self.conn, self.clinic, self.user("dent"), rx2, "Wrong dose")
        self.conn.commit()
        self.assertEqual(R.get(self.conn, 1, sid2)["end_reason"], "Stopped")

    def test_authorising_prescription_cancelled_behind_the_scenes(self):
        sid, rx_id, _ = self.start()
        self.conn.execute("UPDATE prescriptions SET status = 'cancelled' WHERE id = ?", (rx_id,))
        self.conn.commit()
        self.assertIn("authorising prescription was cancelled", self.rrefused(R.issue, self.user("asst"), sid, True, True, now=self.on(28)))

    def test_no_issue_after_a_death_or_for_an_archived_record(self):
        sid, _rx, _ = self.start()
        record_death(self.conn)
        self.assertIn("has died", self.rrefused(R.issue, self.user("asst"), sid, True, True, now=self.on(28)))
        self.conn.execute("DELETE FROM deaths")
        self.conn.commit()
        record_death(self.conn, void="wrong_person")
        self.give(sid, 28)
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 1")
        self.conn.commit()
        self.assertIn("archived", self.rrefused(R.issue, self.user("asst"), sid, True, True, now=self.on(56)))


class Lists(Svc):
    def test_due_and_for_patient(self):
        sid, _rx, _ = self.start(n=3, gap=28)
        rx2, _ = self.rx("Amoxicillin", pid=2)
        sid2 = R.authorise(self.conn, self.clinic, self.user("dent"), rx2, 2, 14)
        self.conn.commit()
        self.assertEqual(R.due(self.conn, self.clinic, now=self.on(6)), [])
        got = R.due(self.conn, self.clinic, now=self.on(7))
        self.assertEqual([v["s"]["id"] for v in got], [sid2])
        self.assertFalse(got[0]["overdue"])
        got = R.due(self.conn, self.clinic, now=self.on(21))
        self.assertEqual([v["s"]["id"] for v in got], [sid2, sid])
        self.assertTrue(got[0]["overdue"])
        due_day = R.due(self.conn, self.clinic, now=self.on(28))
        self.assertEqual([(v["s"]["id"], v["overdue"]) for v in due_day], [(sid2, True), (sid, False)])
        R.hold(self.conn, self.clinic, self.user("asst"), sid, "Rash")
        self.conn.commit()
        held = [v for v in R.due(self.conn, self.clinic, now=self.on(40)) if v["s"]["id"] == sid][0]
        self.assertEqual((held["ready"], held["overdue"]), (False, False))
        got = R.due(self.conn, self.clinic, now=self.on(0))
        self.assertEqual([(v["s"]["id"], v["ready"]) for v in got], [(sid, False)])
        self.assertEqual(R.due(self.conn, self.other, now=self.on(21)), [])
        mine = R.for_patient(self.conn, self.clinic, 1, now=self.on(0))
        self.assertEqual([(v["s"]["id"], v["done"], v["last"]) for v in mine], [(sid, 1, False)])
        R.resume(self.conn, self.clinic, self.user("dent"), sid)
        self.give(sid, 28)
        self.give(sid, 56)
        mine = R.for_patient(self.conn, self.clinic, 1, now=self.on(60))
        self.assertEqual([(v["done"], v["last"], v["next"]) for v in mine], [(3, True, None)])
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 2")
        self.conn.commit()
        self.assertEqual(R.due(self.conn, self.clinic, now=self.on(21)), [])

    def test_records(self):
        self.assertIn("repeat_series", privacy.DIRECT)
        self.assertIn(("series_id", "repeat_series"), [privacy.CHILD.get("repeat_issues")])
        sid, rx_id, _ = self.start(n=3, gap=7)
        self.give(sid, 0, early_reason="Going to Kumasi")
        R.hold(self.conn, self.clinic, self.user("asst"), sid, "Rash on the arm")
        sid2, rx2, _ = self.start(n=2, gap=7)
        R.cancel(self.conn, self.clinic, self.user("dent"), sid2, "Stopped by Dr Mensah")
        self.conn.execute("UPDATE prescriptions SET status = 'cancelled'")
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.conn.commit()
        self.assertEqual(R.get(self.conn, 1, sid)["hold_reason"], "[removed]")
        self.assertEqual(R.get(self.conn, 1, sid2)["end_reason"], "[removed]")
        self.assertEqual(R.issues(self.conn, sid)[1]["early_reason"], "[removed]")


class DatabaseRules(Svc):
    def test_the_database_refuses_bad_rows(self):
        import sqlite3
        sid, rx_id, _ = self.start()
        other_rx, _ = self.rx("Amoxicillin")
        self.conn.commit()
        bad = [
            ("UPDATE repeat_series SET issues = 1 WHERE id = ?", (sid,)),
            ("UPDATE repeat_series SET issues = 14 WHERE id = ?", (sid,)),
            ("UPDATE repeat_series SET interval_days = 6 WHERE id = ?", (sid,)),
            ("UPDATE repeat_series SET interval_days = 92 WHERE id = ?", (sid,)),
            ("UPDATE repeat_series SET issues = 13, interval_days = 30 WHERE id = ?", (sid,)),
            ("UPDATE repeat_series SET status = 'paused' WHERE id = ?", (sid,)),
            ("UPDATE repeat_series SET status = 'on_hold' WHERE id = ?", (sid,)),
            ("UPDATE repeat_series SET hold_reason = 'x' WHERE id = ?", (sid,)),
            ("UPDATE repeat_series SET status = 'cancelled' WHERE id = ?", (sid,)),
            ("UPDATE repeat_issues SET still_taking = 0 WHERE series_id = ?", (sid,)),
            ("UPDATE repeat_issues SET no_concerns = 0 WHERE series_id = ?", (sid,)),
            ("UPDATE repeat_issues SET issue_no = 0 WHERE series_id = ?", (sid,)),
            ("UPDATE repeat_issues SET left_out = -1 WHERE series_id = ?", (sid,)),
            ("""INSERT INTO repeat_series(clinic_id, patient_id, prescription_id, issues, interval_days, started_on, authorised_by)
                VALUES (1, 1, ?, 2, 28, '2026-01-01', 1)""", (rx_id,)),
            ("""INSERT INTO repeat_issues(clinic_id, series_id, issue_no, due_on, prescription_id, still_taking, no_concerns, issued_by)
                VALUES (1, ?, 1, '2026-01-01', ?, 1, 1, 1)""", (sid, other_rx)),
            ("""INSERT INTO repeat_issues(clinic_id, series_id, issue_no, due_on, prescription_id, still_taking, no_concerns, issued_by)
                VALUES (1, ?, 2, '2026-01-01', ?, 1, 1, 1)""", (sid, rx_id)),
        ]
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        rx_id, items = self.rx("Ibuprofen", "Paracetamol")
        self.conn.commit()
        dent, asst = self.login("dent"), self.login("asst")
        page = self.page(dent, "/patients/1/prescriptions")
        self.assertIn(f"/prescriptions/{rx_id}/repeat", page)
        self.assertIn("/patients/1/repeats", page)
        self.assertIn("/repeats", self.page(dent, "/pharmacy"))
        self.assertIn("Authorise the repeat", self.page(dent, f"/prescriptions/{rx_id}/repeat"))
        self.assertNotIn("Authorise the repeat", self.page(asst, f"/prescriptions/{rx_id}/repeat"))
        self.assertIn("dentist or a manager", self.post(asst, f"/prescriptions/{rx_id}/repeat", {"issues": "3", "interval_days": "28"},
                                                         follow_redirects=True).get_data(as_text=True))
        self.assertIn("from 2 to 13", self.post(dent, f"/prescriptions/{rx_id}/repeat", {"issues": "30", "interval_days": "28"},
                                                follow_redirects=True).get_data(as_text=True))
        r = self.post(dent, f"/prescriptions/{rx_id}/repeat", {"issues": "3", "interval_days": "28"})
        self.assertEqual(r.status_code, 302)
        sid = self.conn.execute("SELECT id FROM repeat_series").fetchone()[0]
        self.assertTrue(r.headers["Location"].endswith(f"/repeats/{sid}"))
        self.assertTrue(dent.get(f"/prescriptions/{rx_id}/repeat").headers["Location"].endswith(f"/repeats/{sid}"))
        page = self.page(asst, f"/repeats/{sid}")
        self.assertIn("Make issue 2", page)
        self.assertIn("Why it is needed early", page)
        self.assertNotIn("Cancel the rest of the repeat", page)
        page = self.page(dent, f"/repeats/{sid}")
        self.assertIn("Cancel the rest of the repeat", page)
        self.assertNotIn("Take off hold", page)
        self.assertIn("both questions", self.post(asst, f"/repeats/{sid}/issue", {"item": [str(i) for i in items], "still_taking": "1", "early_reason": "Travelling"},
                                                  follow_redirects=True).get_data(as_text=True))
        self.assertIn("both questions", self.post(asst, f"/repeats/{sid}/issue", {"item": [str(i) for i in items], "no_concerns": "1", "early_reason": "Travelling"},
                                                  follow_redirects=True).get_data(as_text=True))
        self.assertIn("not due yet", self.post(asst, f"/repeats/{sid}/issue", {"item": [str(i) for i in items], "still_taking": "1", "no_concerns": "1"},
                                               follow_redirects=True).get_data(as_text=True))
        r = self.post(asst, f"/repeats/{sid}/issue", {"item": [str(items[1])], "still_taking": "1", "no_concerns": "1", "early_reason": "Travelling"})
        self.assertEqual(r.status_code, 302)
        new = self.conn.execute("SELECT prescription_id FROM repeat_issues WHERE issue_no = 2").fetchone()[0]
        self.assertTrue(r.headers["Location"].endswith(f"/prescriptions/{new}"))
        page = self.page(dent, f"/repeats/{sid}")
        self.assertIn("1 left out", page)
        self.assertIn("Early", page)
        self.assertIn("2 of 3, every 28 days", page)
        self.post(asst, f"/repeats/{sid}/hold", {"reason": "Asked about <b>side effects</b>"})
        page = self.page(dent, "/repeats")
        self.assertIn("&lt;b&gt;side effects&lt;/b&gt;", page)
        self.assertIn("Take off hold", self.page(dent, f"/repeats/{sid}"))
        self.assertNotIn("Take off hold", self.page(asst, f"/repeats/{sid}"))
        self.post(dent, f"/repeats/{sid}/resume", {})
        self.post(dent, f"/repeats/{sid}/cancel", {"reason": "Stopped"})
        self.assertIn("Cancelled", self.page(dent, "/patients/1/repeats"))
        for url in ("/repeats/9999", "/patients/9999/repeats", "/prescriptions/9999/repeat"):
            self.assertEqual(dent.get(url).status_code, 404)
        for url in ("/repeats/9999/issue", "/repeats/9999/hold", "/repeats/9999/resume", "/repeats/9999/cancel"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404)
        desk = self.login("desk")
        self.assertNotEqual(desk.get("/repeats").status_code, 200)
        other = self.login("mgr2")
        self.assertEqual(other.get(f"/repeats/{sid}").status_code, 404)
