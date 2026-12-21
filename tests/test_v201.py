"""v0.201: outbreak watch. A manager sets the rule (so many people with new alerts of one condition on one ward within so many days; no
numbers are built in). The watch groups the alerts identified in those days by condition and by the ward of the bed the person was in on the
day, and lists each group that reaches the rule, with the people, their beds and whether the infection began in hospital. All data here is
made up."""
import datetime

from tests.test_v193 import Svc as Base, NOW, day
from dental_os.services import infection as I, outbreak as O, wards as W


def at(days=0, minutes=0):
    return NOW + datetime.timedelta(days=days, minutes=minutes)


class Svc(Base):
    def setUp(self):
        super().setUp()
        for first in ("Kofi", "Ama"):                                               # patients 4 and 5, made up
            self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, ?, 'Made-up', '+233200000099')", (first,))
        self.conn.commit()
        self.wb = self.ward("Ward B")
        self.conn.commit()

    def orefused(self, *a):
        self.conn.commit()
        snap = [tuple(r) for x in ("outbreak_rules", "audit_log") for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        with self.assertRaises(O.OutbreakError) as cm:
            O.set_rule(self.conn, self.clinic, *a)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in ("outbreak_rules", "audit_log") for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def rule(self, cases="2", days="7"):
        O.set_rule(self.conn, self.clinic, self.user("mgr"), cases, days)
        self.conn.commit()

    def scene(self):
        """Ward A: patients 1 (bed B1) and 2 (bed B2) with MRSA; Ward B: patient 4 with MRSA; patient 5 with MRSA and no bed; patient 1
        with influenza too."""
        self.rule()
        mrsa, flu = self.cond(), self.cond("Influenza", "droplet")
        self.in_bed(1, "B1")
        self.in_bed(2, "B2")
        self.in_bed(4, "B1", self.wb)
        self.stay(5)
        self.conn.commit()
        a1 = self.alert(1, mrsa, day(2), now=at(2))
        a2 = self.alert(2, mrsa, day(0), "clinical")
        self.alert(4, mrsa, day(1), now=at(1))
        self.alert(5, mrsa, day(1), now=at(1))
        self.alert(1, flu, day(1), now=at(1))
        return mrsa, a1, a2


class Rule(Svc):
    def test_a_manager_sets_the_rule(self):
        self.assertIsNone(O.rule(self.conn, 1))
        self.assertEqual(O.watch(self.conn, self.clinic, now=NOW), {"rule": None, "first": None, "last": None, "clusters": [], "no_bed": 0})
        self.assertIn("manager", self.orefused(self.user("dent"), "3", "7"))
        for bad in ("1", "51", "x", "2.5", "", None, 3, "２"):
            self.assertIn("2 to 50", self.orefused(self.user("mgr"), bad, "7"))
        for bad in ("0", "91", "x", "", None):
            self.assertIn("1 to 90", self.orefused(self.user("mgr"), "3", bad))
        self.rule(" 3 ", " 7 ")
        self.assertEqual(O.rule(self.conn, 1), {"cases": 3, "days": 7})
        self.rule("2", "14")
        self.assertEqual((O.rule(self.conn, 1), O.rule(self.conn, 2)), ({"cases": 2, "days": 14}, None))
        self.rule(" ", "")
        self.assertIsNone(O.rule(self.conn, 1))
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'outbreak.rule' ORDER BY id").fetchall()
        self.assertEqual([x["detail"] for x in log], ["3/7", "2/14", "none"])


class Watching(Svc):
    def test_people_on_one_ward_with_the_same_condition(self):
        mrsa, a1, a2 = self.scene()
        w = O.watch(self.conn, self.clinic, now=at(2))
        self.assertEqual((w["rule"], w["first"], w["last"], w["no_bed"]), ({"cases": 2, "days": 7}, "2026-12-04", "2026-12-10", 1))
        self.assertEqual(len(w["clusters"]), 1)
        c = w["clusters"][0]
        self.assertEqual((c["condition_id"], c["condition"], c["ward_id"], c["ward"], c["count"]), (mrsa, "MRSA", self.wid, "Ward A", 2))
        self.assertEqual([(p["alert_id"], p["patient_id"], p["bed"], p["identified_on"], p["source"], p["hospital_onset"]) for p in c["people"]],
                         [(a2, 2, "B2", day(0), "clinical", False), (a1, 1, "B1", day(2), "lab", True)])   # day 3 of the stay: in hospital
        self.assertEqual(O.watch(self.conn, self.other, now=at(2))["clusters"], [])
        self.rule("3", "7")
        self.assertEqual(O.watch(self.conn, self.clinic, now=at(2))["clusters"], [])

    def test_the_window_of_days(self):
        self.scene()
        self.assertEqual(len(O.watch(self.conn, self.clinic, now=at(6))["clusters"]), 1)            # 14 December: 8 December is day 7
        w = O.watch(self.conn, self.clinic, now=at(7))
        self.assertEqual((w["first"], w["clusters"]), ("2026-12-09", []))
        self.assertEqual(O.watch(self.conn, self.clinic, now=at(1))["clusters"], [])                 # the second alert is not in yet

    def test_struck_out_alerts_leave_and_cleared_ones_stay(self):
        mrsa, a1, a2 = self.scene()
        I.clear(self.conn, self.clinic, self.user("dent"), a1, "treatment_done", now=at(3))
        self.conn.commit()
        self.assertEqual(O.watch(self.conn, self.clinic, now=at(3))["clusters"][0]["count"], 2)
        I.strike(self.conn, self.clinic, self.user("dent"), a2, "entered_in_error", now=at(3))
        self.conn.commit()
        self.assertEqual(O.watch(self.conn, self.clinic, now=at(3))["clusters"], [])

    def test_the_bed_on_the_day_counts(self):
        self.rule()
        mrsa = self.cond()
        v1, _ = self.in_bed(1, "B1")
        self.in_bed(4, "B1", self.wb)
        v2, _ = self.in_bed(2, "B2")
        W.move(self.conn, self.clinic, 1, v2, self.bed(self.wb, "B2"), now=at(1))   # patient 2 moves to Ward B on 9 December
        W.release(self.conn, self.clinic, 1, v1, now=at(1))                          # patient 1 leaves the bed on 9 December
        self.conn.commit()
        self.alert(4, mrsa, day(1), now=at(1))
        self.alert(2, mrsa, day(1), now=at(1))
        self.alert(1, mrsa, day(2), now=at(2))                                      # no bed on 10 December
        v5 = self.stay(5)
        self.conn.commit()
        self.alert(5, mrsa, day(0), now=at(2))                                      # found on 8 December, in a Ward A bed only from the 9th
        self.assign(v5, self.bed(self.wid, "B5"), now=at(1))
        self.conn.commit()
        w = O.watch(self.conn, self.clinic, now=at(2))
        self.assertEqual([(c["ward"], [p["patient_id"] for p in c["people"]]) for c in w["clusters"]], [("Ward B", [4, 2])])
        self.assertEqual([(p["bed"], p["hospital_onset"]) for p in w["clusters"][0]["people"]], [("B1", False), ("B2", False)])   # day 2
        self.assertEqual(w["no_bed"], 2)
        theirs = I.add_condition(self.conn, self.other, self.user("mgr2"), "MRSA", "contact", now=NOW)
        I.raise_alert(self.conn, self.other, self.user("mgr2"), 3, theirs, day(1), "lab", now=at(1))   # another clinic's alert
        self.conn.commit()
        self.assertEqual(O.watch(self.conn, self.clinic, now=at(2))["no_bed"], 2)

    def test_bigger_groups_come_first(self):
        self.rule()
        mrsa, flu = self.cond(), self.cond("Influenza", "droplet")
        self.in_bed(1, "B1")
        self.in_bed(2, "B2")
        self.in_bed(4, "B3")
        self.in_bed(5, "B1", self.wb)
        for pid in (1, 2):
            self.alert(pid, flu)
        for pid in (1, 2, 4):
            self.alert(pid, mrsa)
        w = O.watch(self.conn, self.clinic, now=NOW)
        self.assertEqual([(c["condition"], c["count"]) for c in w["clusters"]], [("MRSA", 3), ("Influenza", 2)])

    def test_the_database_keeps_the_rule(self):
        for sql in ("INSERT INTO outbreak_rules(clinic_id, cases, days) VALUES (1, 1, 7)",
                    "INSERT INTO outbreak_rules(clinic_id, cases, days) VALUES (1, 2, 91)"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        mrsa = self.cond()
        for pid, label in ((1, "B1"), (2, "B2")):
            vid = self.stay(pid)
            self.assign(vid, self.bed(self.wid, label))
            self.conn.commit()
            I.raise_alert(self.conn, self.clinic, self.user("asst"), pid, mrsa, today.date().isoformat(), "lab", now=today)
            self.conn.commit()
        mgr, asst, desk = self.login("mgr"), self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/infection/outbreaks").status_code, 200)
        self.assertIn("Not set", self.page(asst, "/infection/outbreaks"))
        board = self.page(asst, "/infection")
        self.assertNotIn("Possible outbreaks:", board)
        self.assertIn('href="/infection/outbreaks"', board)
        self.post(asst, "/infection/outbreaks/rule", {"cases": "2", "days": "5"})
        self.assertIsNone(O.rule(self.conn, 1))
        out = self.post(mgr, "/infection/outbreaks/rule", {"cases": "1", "days": "5"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("2 to 50", out)
        self.post(mgr, "/infection/outbreaks/rule", {"cases": "2", "days": "6"})
        self.assertEqual(O.rule(self.conn, 1), {"cases": 2, "days": 6})
        page = self.page(asst, "/infection/outbreaks")
        for word in ("2 or more people with the same condition on one ward within 6 days.", "MRSA", "Ward A", "B2", "Laboratory result"):
            self.assertIn(word, page)
        self.assertIn("Possible outbreaks: 1", self.page(asst, "/infection"))
        self.assertIn('href="/infection/outbreaks"', self.page(asst, "/infection"))
