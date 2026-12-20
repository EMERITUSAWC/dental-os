"""v0.208: turnaround targets. A manager sets a target in minutes from order to checked result for lab tests and imaging exams, routine and
urgent apart (none built in). The report counts the checked orders within the target, and the page lists the open orders already past it.
All data here is made up."""
import datetime

from tests import test_v207
from tests.test_v207 import Svc as Base
from unittest import mock

from dental_os.services import labtests as LT, turnaround as TA


def utc(day, hh, mm=0):
    return datetime.datetime(2026, 12, day, hh, mm)


class Targets(Base):
    scene = test_v207.Report.scene

    def setgoal(self, kind, priority, minutes, user="mgr"):
        TA.set_target(self.conn, self.clinic, self.user(user), kind, priority, minutes)
        self.conn.commit()

    def refused(self, *a):
        self.conn.commit()
        snap = [tuple(r) for x in ("turnaround_targets", "audit_log") for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        with self.assertRaises(TA.TurnaroundError) as cm:
            TA.set_target(self.conn, self.clinic, *a)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in ("turnaround_targets", "audit_log") for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def test_a_manager_sets_the_targets(self):
        self.assertEqual(TA.targets(self.conn, 1), {})
        for who in ("dent", "asst", "desk"):
            self.assertIn("Only a manager", self.refused(self.user(who), "lab", "urgent", "60"))
        self.assertIn("Only a manager", self.refused(None, "lab", "urgent", "60"))
        for kind, priority in (("blood", "urgent"), ("lab", "stat"), (None, "urgent")):
            self.assertIn("kind and the priority", self.refused(self.user("mgr"), kind, priority, "60"))
        for bad in ("0", "10081", "1.5", "an hour", "-5", "\u0666\u0660", None, 60):
            self.assertIn("1 to 10080", self.refused(self.user("mgr"), "lab", "urgent", bad))
        self.setgoal("lab", "urgent", " 60 ")
        self.setgoal("lab", "routine", "10080")
        self.setgoal("imaging", "urgent", "1")
        self.assertEqual(TA.targets(self.conn, 1), {("lab", "urgent"): 60, ("lab", "routine"): 10080, ("imaging", "urgent"): 1})
        self.assertEqual(TA.targets(self.conn, 2), {})
        self.setgoal("lab", "urgent", "45")
        self.setgoal("imaging", "urgent", "  ")
        self.setgoal("imaging", "routine", "")                                                            # blank when none is set: nothing
        self.assertEqual(TA.targets(self.conn, 1), {("lab", "urgent"): 45, ("lab", "routine"): 10080})
        log = [r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'turnaround.target' ORDER BY id")]
        self.assertEqual(log, ["lab urgent 60", "lab routine 10080", "imaging urgent 1", "lab urgent 45", "imaging urgent none", "imaging routine none"])

    def test_the_report_counts_orders_within_the_target(self):
        self.scene()                                                                          # Haemoglobin: routine 120 and 240, urgent 40
        r = TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["lab"]
        self.assertEqual((r["all"]["with_target"], r["all"]["in_target"], r["all"]["in_target_share"]), (0, 0, None))
        self.setgoal("lab", "routine", "120")
        r = TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["lab"]
        hb = r["rows"][0]
        self.assertEqual((hb["routine"]["with_target"], hb["routine"]["in_target"], hb["routine"]["in_target_share"]), (2, 1, 50.0))  # 120 on the dot is in
        self.assertEqual((hb["urgent"]["with_target"], hb["urgent"]["in_target"]), (0, 0))
        self.setgoal("imaging", "urgent", "1000")                                                         # an imaging target only
        self.assertEqual(TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["lab"]["urgent"]["with_target"], 0)
        self.setgoal("imaging", "urgent", "")
        self.assertEqual((hb["all"]["with_target"], hb["all"]["in_target"]), (2, 1))
        self.setgoal("lab", "urgent", "39")
        r = TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")
        self.assertEqual((r["lab"]["all"]["with_target"], r["lab"]["all"]["in_target"], r["lab"]["all"]["in_target_share"]), (3, 1, 33.3))
        self.assertEqual(r["imaging"]["all"]["with_target"], 0)                                          # the lab's targets are not imaging's
        self.setgoal("imaging", "routine", "110")
        im = TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["imaging"]["all"]
        self.assertEqual((im["with_target"], im["in_target"]), (1, 1))
        lab = TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["lab"]["all"]
        self.assertEqual((lab["with_target"], lab["in_target"]), (3, 1))                                # imaging's target is not the lab's

    def test_open_orders_past_their_target(self):
        self.scene()
        self.assertEqual(TA.overdue(self.conn, self.clinic, now=utc(8, 23)), [])                         # no targets: nothing listed
        self.setgoal("lab", "routine", "60")
        self.setgoal("imaging", "urgent", "30")
        late = TA.overdue(self.conn, self.clinic, now=utc(8, 11))
        self.assertEqual([(x["kind"], x["name"], x["status"], x["minutes_open"], x["target"], x["over"]) for x in late],
                         [("imaging", "Panoramic X-ray", "performed", 120, 30, 90)])                      # the lab test at 60 is not yet past
        late = TA.overdue(self.conn, self.clinic, now=utc(8, 11, 1))
        self.assertEqual([(x["kind"], x["over"]) for x in late], [("imaging", 91), ("lab", 1)])          # one minute past the target
        self.assertEqual((late[1]["patient_id"], late[1]["priority"]), (2, "routine"))
        self.assertEqual(TA.overdue(self.conn, self.clinic, now=utc(8, 9, 0)), [])                       # not yet past
        self.setgoal("lab", "urgent", "1")                                                                # glucose ordered on the 9th, urgent
        self.assertEqual([x["name"] for x in TA.overdue(self.conn, self.clinic, now=utc(9, 9))], ["Panoramic X-ray", "Haemoglobin", "glucose"])
        self.assertEqual(TA.overdue(self.conn, self.other, now=utc(9, 9)), [])
        self.setgoal("imaging", "urgent", "1400")                                                         # now the lab test is the furthest over
        self.assertEqual([(x["name"], x["over"]) for x in TA.overdue(self.conn, self.clinic, now=utc(9, 9))],
                         [("Haemoglobin", 1320), ("glucose", 59), ("Panoramic X-ray", 40)])
        self.img("reported", "urgent", "2026-12-08 08:00:00", "2026-12-08 08:10:00", "2026-12-08 08:40:00", pid=1, name="Written up")
        other = LT.save_test(self.conn, self.other, 1, None, "HB", "Haemoglobin", "blood", "g/dL", "12", "16", "0")
        self.lab(other, "Other clinic", "ordered", "routine", "2026-12-08 08:00:00", pid=3, clinic=2)
        self.conn.commit()
        names = [x["name"] for x in TA.overdue(self.conn, self.clinic, now=utc(9, 9))]
        self.assertIn("Written up", names)                                                                # a written report not yet checked is open
        self.assertNotIn("Other clinic", names)
        with mock.patch.object(TA, "_utc_now", return_value=utc(8, 9)):
            self.assertEqual(TA.overdue(self.conn, self.clinic), [])                                      # no time given: the UTC clock
        early = TA.overdue(self.conn, self.clinic, now=utc(7, 0))
        self.assertEqual(early, [])                                                                       # never less than nothing open

    def test_the_database_keeps_the_rules(self):
        self.setgoal("lab", "urgent", "60")
        for sql in ("INSERT INTO turnaround_targets(clinic_id, kind, priority, minutes) VALUES (1, 'lab', 'urgent', 30)",
                    "INSERT INTO turnaround_targets(clinic_id, kind, priority, minutes) VALUES (1, 'blood', 'urgent', 30)",
                    "INSERT INTO turnaround_targets(clinic_id, kind, priority, minutes) VALUES (1, 'lab', 'stat', 30)",
                    "INSERT INTO turnaround_targets(clinic_id, kind, priority, minutes) VALUES (1, 'imaging', 'urgent', 0)",
                    "INSERT INTO turnaround_targets(clinic_id, kind, priority, minutes) VALUES (1, 'imaging', 'urgent', 10081)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()


class Pages(Base):
    def test_the_page(self):
        from datetime import timezone
        now = datetime.datetime.now(timezone.utc).replace(tzinfo=None)
        then = (now - datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
        self.lab(self.hb, "Haemoglobin", "collected", "urgent", then, then)
        self.conn.commit()
        mgr, asst = self.login("mgr"), self.login("asst")
        page = self.page(asst, "/labtests/turnaround")
        self.assertIn("No open order is past its target.", page)
        self.assertIn("Lab tests, Urgent: Not set", page)
        self.post(asst, "/labtests/turnaround/target", {"lab_urgent": "60"})
        self.assertEqual(TA.targets(self.conn, 1), {})
        out = self.post(mgr, "/labtests/turnaround/target", {"lab_urgent": "60", "lab_routine": "x"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the target as whole minutes from 1 to 10080, or leave it blank.", out)
        self.assertEqual(TA.targets(self.conn, 1), {})                                                  # all or nothing
        self.post(mgr, "/labtests/turnaround/target", {"lab_routine": "60", "imaging_urgent": "soon"})
        self.assertEqual(TA.targets(self.conn, 1), {})                                                  # a later wrong one: nothing saved
        self.post(mgr, "/labtests/turnaround/target", {"lab_urgent": "60", "imaging_routine": "240"})
        self.assertEqual(TA.targets(self.conn, 1), {("lab", "urgent"): 60, ("imaging", "routine"): 240})
        page = self.page(mgr, "/labtests/turnaround")
        self.assertIn('value="60"', page)
        self.assertIn("Haemoglobin", page.split("Open orders past their target")[1].split("</section>")[0])
        self.assertIn('href="/labtests/patient/1"', page)
        today = now.strftime("%Y-%m-%d")
        self.lab(self.gl, "glucose", "verified", "urgent", today + " 00:00:00", today + " 00:10:00", today + " 00:20:00", today + " 00:30:00", pid=2)
        self.conn.commit()
        self.assertIn("1 / 1 (100.0%)", self.page(mgr, f"/labtests/turnaround?start={today}&end={today}"))
