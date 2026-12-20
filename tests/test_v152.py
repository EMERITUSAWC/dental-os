"""v0.152: alerts for critical, urgent and significant unexpected imaging findings: a clinician raises one alert on a written report; it stays
open until a different clinician takes responsibility, saying who told them and what happens next; critical or urgent alerts open more than 24
hours are overdue; a report on time to acknowledgement (Royal College of Radiologists, 2016). All data here is made up."""
from datetime import datetime, timedelta

from tests.test_v85 import Svc as Base
from dental_os.services import imagingalerts as IA, merge, privacy

T0 = datetime(2026, 12, 8, 10, 0)


def h(n):
    return T0 + timedelta(hours=n)


class Svc(Base):
    def alert(self, oid, level="critical", who="dent", at=0):
        a = IA.raise_alert(self.conn, self.clinic, self.user(who), oid, level, now=h(at))
        self.conn.commit()
        return a

    def ack(self, aid, who="mgr", at=1, told="Dr Mensah phoned me", action="Seen in clinic today"):
        IA.acknowledge(self.conn, self.clinic, self.user(who), aid, told, action, now=h(at))
        self.conn.commit()

    def refused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM imaging_alerts ORDER BY id")]
        kw.setdefault("now", h(5))
        with self.assertRaises(IA.ImagingAlertError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM imaging_alerts ORDER BY id")], snap)
        return str(cm.exception)


class Raise(Svc):
    def test_raise(self):
        o = self.order()
        p = self.performed(eid=self.mk("CXR", "Chest X-ray", "xray", "50"))
        self.conn.commit()
        d = self.user("dent")
        self.assertIn("clinical staff", self.refused(IA.raise_alert, self.user("desk"), o, "critical"))
        for oid, level, words in ((9999, "critical", "not found"), ("1", "critical", "not found"), (True, "critical", "not found"),
                                  (o, "critical", "Write the report"), (p, "critical", "Write the report")):
            self.assertIn(words, self.refused(IA.raise_alert, d, oid, level))
        r = self.reported(eid=self.mk("CT1", "CT head", "ct", "100"))
        self.conn.commit()
        for level in ("", "urgent", None, 1):
            self.assertIn("Pick critical", self.refused(IA.raise_alert, d, r, level))
        with self.assertRaises(IA.ImagingAlertError):
            IA.raise_alert(self.conn, self.other, self.user("mgr2"), r, "critical", now=h(0))
        self.conn.rollback()
        a = self.alert(r, "critical")
        row = self.conn.execute("SELECT * FROM imaging_alerts").fetchone()
        self.assertEqual((row["id"], row["order_id"], row["patient_id"], row["level"], row["raised_by"], row["raised_at"], row["acknowledged_at"]),
                         (a, r, 1, "critical", d["id"], "2026-12-08 10:00", None))
        self.assertIn("already has an alert", self.refused(IA.raise_alert, self.user("mgr"), r, "unexpected"))
        v = self.verified(eid=self.mk("US1", "Ultrasound", "ultrasound", "60"))
        self.conn.commit()
        self.alert(v, "unexpected", who="asst")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'radiology.alert' ORDER BY id")],
                         ["critical", "unexpected"])


class Acknowledge(Svc):
    def test_acknowledge(self):
        r = self.reported()
        self.conn.commit()
        a = self.alert(r)
        m = self.user("mgr")
        self.assertIn("clinical staff", self.refused(IA.acknowledge, self.user("desk"), a, "Told by phone", "Recall"))
        self.assertIn("not found", self.refused(IA.acknowledge, m, 9999, "Told by phone", "Recall"))
        self.assertIn("not found", self.refused(IA.acknowledge, m, True, "Told by phone", "Recall"))
        self.assertIn("raised the alert", self.refused(IA.acknowledge, self.user("dent"), a, "Told by phone", "Recall"))
        for told, action, words in (("", "Recall", "who told you"), ("ab", "Recall", "who told you"), (None, "Recall", "who told you"),
                                    ("x" * 201, "Recall", "200 characters"), ("Told by phone", "  ", "what happens next"),
                                    ("Told by phone", "ab", "what happens next"), ("Told by phone", "y" * 201, "200 characters")):
            self.assertIn(words, self.refused(IA.acknowledge, m, a, told, action))
        self.assertIn("before it was raised", self.refused(IA.acknowledge, m, a, "Told by phone", "Recall", now=h(-1)))
        with self.assertRaises(IA.ImagingAlertError):
            IA.acknowledge(self.conn, self.other, self.user("mgr2"), a, "Told by phone", "Recall", now=h(1))
        self.conn.rollback()
        IA.acknowledge(self.conn, self.clinic, m, a, "  Dr  Mensah\nphoned  ", " Seen today ", now=h(2))
        self.conn.commit()
        row = self.conn.execute("SELECT * FROM imaging_alerts").fetchone()
        self.assertEqual((row["told"], row["action"], row["acknowledged_by"], row["acknowledged_at"]), ("Dr Mensah phoned", "Seen today", m["id"],
                                                                                                       "2026-12-08 12:00"))
        self.assertIn("already taken responsibility", self.refused(IA.acknowledge, self.user("asst"), a, "Told by phone", "Recall"))
        detail = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'radiology.alert_ack'").fetchone()[0]
        self.assertNotIn("Mensah", detail or "")
        self.assertNotIn("Seen", detail or "")

    def test_list_and_overdue(self):
        a1 = self.alert(self.reported(), "unexpected", at=0)
        a2 = self.alert(self.reported(eid=self.mk("CT1", "CT head", "ct", "100")), "critical", at=2)
        a3 = self.alert(self.reported(eid=self.mk("US1", "Ultrasound", "ultrasound", "60"), pid=2), "critical", at=1)
        rows = IA.alerts(self.conn, self.clinic, now=h(25))
        self.assertEqual([(r["id"], r["hours"], r["overdue"]) for r in rows], [(a3, 24, False), (a2, 23, False), (a1, 25, False)])
        rows = IA.alerts(self.conn, self.clinic, now=h(25) + timedelta(minutes=1))
        self.assertEqual([r["overdue"] for r in rows], [True, False, False])
        self.ack(a3, at=30)
        self.assertEqual([r["id"] for r in IA.alerts(self.conn, self.clinic, now=h(31))], [a2, a1])
        every = IA.alerts(self.conn, self.clinic, open_only=False, now=h(40))
        self.assertEqual([(r["id"], r["hours"], r["overdue"]) for r in every], [(a3, 29, False), (a2, 38, True), (a1, 40, False)])
        self.assertEqual([r["id"] for r in IA.alerts(self.conn, self.clinic, patient_id=2, open_only=False, now=h(40))], [a3])
        self.assertEqual(IA.alerts(self.conn, self.other, now=h(40)), [])
        self.assertEqual(set(IA.for_orders(self.conn, 1, [1, 2, 99])), {1, 2})
        self.assertEqual(IA.for_orders(self.conn, 1, []), {})


class Report(Svc):
    def test_report(self):
        day = "2026-12-08"
        self.assertEqual(IA.report(self.conn, self.clinic, day, day, now=h(1)),
                         {"raised": 0, "by_level": {"critical": 0, "unexpected": 0}, "acknowledged": 0, "median_hours": None,
                          "critical_in_time": None, "critical_overdue": 0})
        a1 = self.alert(self.reported(), "critical", at=0)
        a2 = self.alert(self.reported(eid=self.mk("CT1", "CT head", "ct", "100")), "critical", at=1)
        a3 = self.alert(self.reported(eid=self.mk("US1", "Ultrasound", "ultrasound", "60")), "unexpected", at=2)
        a4 = self.alert(self.reported(eid=self.mk("MR1", "MRI knee", "mri", "200")), "critical", at=3)
        self.ack(a1, at=24)
        self.ack(a2, at=27)
        self.ack(a3, at=5)
        r = IA.report(self.conn, self.clinic, day, day, now=h(27))
        self.assertEqual(r, {"raised": 4, "by_level": {"critical": 3, "unexpected": 1}, "acknowledged": 3, "median_hours": 24.0,
                             "critical_in_time": 33, "critical_overdue": 0})
        self.assertEqual(IA.report(self.conn, self.clinic, day, day, now=h(27) + timedelta(minutes=1))["critical_overdue"], 1)
        self.ack(a4, at=28)
        r = IA.report(self.conn, self.clinic, day, day, now=h(40))
        self.assertEqual((r["median_hours"], r["critical_in_time"], r["critical_overdue"]), (24.5, 33, 0))
        self.assertEqual(IA.report(self.conn, self.clinic, "2026-12-09", "2026-12-09", now=h(40))["raised"], 0)
        self.assertEqual(IA.report(self.conn, self.other, day, day, now=h(40))["raised"], 0)
        for s_, e_, words in (("x", day, "2026-12-31"), (day, "2026-12-07", "before the start"), ("2025-12-06", day, "one year")):
            with self.assertRaises(IA.ImagingAlertError) as cm:
                IA.report(self.conn, self.clinic, s_, e_, now=h(40))
            self.assertIn(words, str(cm.exception))
        self.assertEqual(IA.report(self.conn, self.clinic, "2025-12-07", day, now=h(40))["raised"], 4)


class Database(Svc):
    def test_checks_privacy_and_merge(self):
        r = self.verified(eid=self.mk("FREE", "Free view", "xray", "0"))
        self.conn.commit()
        a = self.alert(r)
        d, m = self.user("dent")["id"], self.user("mgr")["id"]
        bad = ("INSERT INTO imaging_alerts(clinic_id, order_id, patient_id, level, raised_by, raised_at) VALUES (1, ?, 1, 'critical', ?, '2026-12-08 10:00')",)
        for sql, args in ((bad[0], (r, d)),
                          ("UPDATE imaging_alerts SET level = 'urgent'", ()),
                          ("UPDATE imaging_alerts SET acknowledged_by = ?, acknowledged_at = '2026-12-08 11:00', told = 'x', action = 'y'", (d,)),
                          ("UPDATE imaging_alerts SET acknowledged_by = ?, acknowledged_at = '2026-12-08 11:00', told = '', action = 'y'", (m,)),
                          ("UPDATE imaging_alerts SET acknowledged_by = ?, acknowledged_at = '2026-12-08 11:00', told = 'x', action = ''", (m,)),
                          ("UPDATE imaging_alerts SET acknowledged_by = ?, acknowledged_at = '2026-12-08 09:00', told = 'x', action = 'y'", (m,)),
                          ("UPDATE imaging_alerts SET acknowledged_by = ?, told = 'x', action = 'y'", (m,)),
                          ("UPDATE imaging_alerts SET told = 'x'", ())):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        self.assertIn("imaging_alerts", privacy.DIRECT)
        self.ack(a)
        privacy.anonymise(self.conn, self.clinic, m, 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT told, action FROM imaging_alerts").fetchone()), ("(removed)", "(removed)"))

    def test_merge_moves_alerts(self):
        a = self.alert(self.reported(pid=2))
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT patient_id FROM imaging_alerts WHERE id = ?", (a,)).fetchone()[0], 1)


class Pages(Svc):
    def test_pages(self):
        r = self.reported()
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/imagingorders/patient/1")
        self.assertIn("Raise alert", page)
        self.assertIn("Imaging alerts", self.page(dent, "/imagingorders"))
        self.post(dent, f"/imagingorders/{r}/alert", {"level": "critical"})
        self.assertEqual(self.count("imaging_alerts"), 1)
        page = self.page(dent, "/imagingorders/patient/1")
        self.assertIn("Waiting for someone to take responsibility", page)
        self.assertNotIn("Raise alert", page)
        self.assertIn("1 open", self.page(dent, "/imagingorders"))
        self.assertIn("a different clinician must take responsibility", self.page(dent, "/imagingorders/alerts"))
        bad = self.post(dent, f"/imagingorders/{r}/alert", {"level": "unexpected"}, follow_redirects=True)
        self.assertIn("already has an alert", bad.get_data(as_text=True))
        self.assertEqual(self.post(dent, "/imagingorders/9999/alert", {"level": "critical"}).status_code, 404)
        mgr = self.login("mgr")
        aid = self.conn.execute("SELECT id FROM imaging_alerts").fetchone()[0]
        page = self.page(mgr, "/imagingorders/alerts")
        self.assertIn("Take responsibility", page)
        bad = self.post(mgr, f"/imagingorders/alerts/{aid}/ack", {"told": "x", "action": "Recall"}, follow_redirects=True)
        self.assertIn("who told you", bad.get_data(as_text=True))
        self.post(mgr, f"/imagingorders/alerts/{aid}/ack", {"told": "Dr Mensah by phone", "action": "Seen today"})
        self.assertIsNotNone(self.conn.execute("SELECT acknowledged_at FROM imaging_alerts").fetchone()[0])
        page = self.page(mgr, "/imagingorders/alerts")
        for word in ("No imaging alerts are open.", "Recently acknowledged", "Dr Mensah by phone", "Alerts raised"):
            self.assertIn(word, page)
        self.assertEqual(self.post(mgr, "/imagingorders/alerts/9999/ack", {"told": "abc", "action": "abc"}).status_code, 404)
        self.assertIn("one year or less", self.page(mgr, "/imagingorders/alerts?start=2020-01-01&end=2026-12-31"))
        desk = self.login("desk")
        self.assertNotEqual(desk.get("/imagingorders/alerts").status_code, 200)
        self.post(desk, f"/imagingorders/alerts/{aid}/ack", {"told": "abc", "action": "abc"})


class Gaps(Svc):
    def test_hours_round_down_and_report_edges(self):
        a1 = self.alert(self.reported(), "critical", at=0)
        self.assertEqual(IA.alerts(self.conn, self.clinic, now=h(1) + timedelta(minutes=40))[0]["hours"], 1)
        a2 = self.alert(self.reported(eid=self.mk("CT1", "CT head", "ct", "100")), "critical", at=1)
        a3 = self.alert(self.reported(eid=self.mk("US1", "Ultrasound", "ultrasound", "60")), "critical", at=2)
        u = self.alert(self.reported(eid=self.mk("MR1", "MRI knee", "mri", "200")), "unexpected", at=3)
        self.ack(a1, at=5)
        self.ack(a2, at=6)
        late = self.alert(self.reported(eid=self.mk("XR2", "Wrist X-ray", "xray", "30")), "critical", at=24)
        r = IA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08", now=h(40))
        self.assertEqual((r["raised"], r["critical_in_time"], r["critical_overdue"]), (4, 67, 1))
        self.assertEqual(IA.report(self.conn, self.clinic, "2026-12-09", "2026-12-09", now=h(40))["raised"], 1)
        self.assertTrue(u and late and a3)

    def test_pages_need_a_level_and_a_report(self):
        o = self.order()
        self.conn.commit()
        dent = self.login("dent")
        self.assertNotIn("Raise alert", self.page(dent, "/imagingorders/patient/1"))
        IO = __import__("dental_os.services.imagingorders", fromlist=["x"])
        IO.perform(self.conn, self.clinic, self.user("asst"), o, None)
        IO.report(self.conn, self.clinic, self.user("dent"), o, "Mass seen.", "Needs review.")
        self.conn.commit()
        self.assertIn("Raise alert", self.page(dent, "/imagingorders/patient/1"))
        self.post(dent, f"/imagingorders/{o}/alert", {})
        self.assertEqual(self.count("imaging_alerts"), 0)
        self.post(dent, f"/imagingorders/{o}/alert", {"level": "unexpected"})
        self.assertEqual(self.conn.execute("SELECT level FROM imaging_alerts").fetchone()[0], "unexpected")
