"""v0.205: when a bed was out of use and why. Taking a bed out of use keeps the time and a reason from a list; putting it back closes that
time. The bed occupancy report (0.203) then counts the bed as out of use only at the midnights it was out. A bed taken out before 0.205, with
no time kept, still counts as out on every past day. All data here is made up."""
from tests.test_v203 import Svc as Base, at
from dental_os.services import wards as W


class Closing(Base):
    def test_a_bed_out_of_use_keeps_when_and_why(self):
        self.assertEqual(set(W.CLOSE_REASONS), {"repair", "cleaning", "infection", "staffing", "other"})
        for bad in ("bored", None, 3):
            with self.assertRaises(W.WardError) as cm:
                W.set_bed_active(self.conn, self.clinic, 1, self.a1, False, reason=bad, now=at(8, 9))
            self.assertIn("reason", str(cm.exception))
            self.conn.rollback()
        self.assertEqual(W.closures(self.conn, 1), [])
        self.assertEqual(self.conn.execute("SELECT active FROM beds WHERE id = ?", (self.a1,)).fetchone()[0], 1)
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, False, reason="repair", now=at(8, 9, 30))
        self.conn.commit()
        c = W.closures(self.conn, 1, self.a1)
        self.assertEqual([(x["bed_id"], x["reason"], x["closed_at"], x["closed_by"], x["reopened_at"]) for x in c],
                         [(self.a1, "repair", "2026-12-08 09:30", 1, None)])
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, False, reason="cleaning", now=at(8, 10))      # already out: no second time kept
        self.conn.commit()
        self.assertEqual(len(W.closures(self.conn, 1, self.a1)), 1)
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, True, now=at(9, 14))
        self.conn.commit()
        c = W.closures(self.conn, 1, self.a1)[0]
        self.assertEqual((c["reopened_at"], c["reopened_by"]), ("2026-12-09 14:00", 1))
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, True, now=at(9, 15))                          # already in use: nothing changes
        self.conn.commit()
        self.assertEqual(W.closures(self.conn, 1, self.a1)[0]["reopened_at"], "2026-12-09 14:00")
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, False, now=at(10, 8))                          # no reason given: another reason
        W.set_bed_active(self.conn, self.clinic, 1, self.a2, False, reason="infection", now=at(10, 9))
        self.conn.commit()
        self.assertEqual([(x["bed_id"], x["reason"]) for x in W.closures(self.conn, 1)], [(self.a2, "infection"), (self.a1, "other"), (self.a1, "repair")])
        self.assertEqual(W.closures(self.conn, 2), [])
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, True, now=at(11, 7))                          # only the open time is closed
        self.conn.commit()
        self.assertEqual([(x["reason"], x["reopened_at"]) for x in W.closures(self.conn, 1, self.a1)],
                         [("other", "2026-12-11 07:00"), ("repair", "2026-12-09 14:00")])
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'bed.active' ORDER BY id")],
                         ["off", "off", "on", "on", "off", "off", "on"])

    def test_a_reopening_is_never_before_the_closing(self):
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, False, reason="staffing", now=at(8, 9))
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, True, now=at(8, 8))
        self.conn.commit()
        self.assertEqual(W.closures(self.conn, 1, self.a1)[0]["reopened_at"], "2026-12-08 09:00")

    def test_the_database_keeps_the_rules(self):
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, False, reason="staffing", now=at(8, 9))
        self.conn.commit()
        for sql in ("UPDATE bed_closures SET reason = 'bored'", "UPDATE bed_closures SET reopened_at = '2026-12-08 08:00'",
                    f"INSERT INTO bed_closures(clinic_id, bed_id, reason, closed_at) VALUES (1, {self.a1}, 'other', '2026-12-09 09:00')"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()


class Occupancy(Base):
    def test_a_bed_counts_as_out_only_at_the_midnights_it_was_out(self):
        W.set_bed_active(self.conn, self.clinic, 1, self.a3, False, reason="repair", now=at(9, 10))     # out at the midnight ending the 9th
        W.set_bed_active(self.conn, self.clinic, 1, self.a3, True, now=at(11, 0))                       # back on the dot of the next one
        W.set_bed_active(self.conn, self.clinic, 1, self.a2, False, reason="cleaning", now=at(10, 0))   # out from the midnight ending the 9th
        self.conn.commit()
        rows = {w["name"]: w for w in self.rep("2026-12-08", "2026-12-11")["wards"]}
        self.assertEqual(rows["Ward A"]["available"], 3 + 1 + 2 + 2)                                    # 8th: 3; 9th: A2 and A3 out; then A2 out
        c1 = {w["name"]: w for w in self.rep("2026-12-08", "2026-12-08")["wards"]}
        self.assertEqual(c1["Ward A"]["available"], 3)
        self.conn.execute("UPDATE beds SET active = 0 WHERE id = ?", (self.a1,))                         # out before 0.205: no time kept
        self.conn.commit()
        self.assertEqual({w["name"]: w for w in self.rep("2026-12-08", "2026-12-11")["wards"]}["Ward A"]["available"], 2 + 0 + 1 + 1)

    def test_a_bed_somebody_was_in_still_counts(self):
        v = self.stay(1, at(8, 9), self.a1)
        self.leave(v, at(9, 9))
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, False, reason="repair", now=at(9, 10))
        self.conn.commit()
        rows = {w["name"]: w for w in self.rep("2026-12-08", "2026-12-09")["wards"]}
        self.assertEqual((rows["Ward A"]["available"], rows["Ward A"]["occupied"]), (3 + 2, 1))


class Pages(Base):
    def test_the_setup_page(self):
        mgr = self.login("mgr")
        out = self.post(mgr, f"/wards/beds/{self.a1}/active", {"active": "0", "reason": "bored"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Pick the reason the bed is out of use, from the list.", out)
        self.assertEqual(self.conn.execute("SELECT active FROM beds WHERE id = ?", (self.a1,)).fetchone()[0], 1)
        self.post(mgr, f"/wards/beds/{self.a1}/active", {"active": "0", "reason": "infection"})
        c = W.closures(self.conn, 1, self.a1)
        self.assertEqual((len(c), c[0]["reason"], c[0]["reopened_at"]), (1, "infection", None))
        page = self.page(mgr, "/wards/setup")
        self.assertIn(f"since {c[0]['closed_at']}: Infection control", page)
        self.assertIn('name="reason"', page)
        self.post(mgr, f"/wards/beds/{self.a1}/active", {"active": "1"})
        self.assertIsNotNone(W.closures(self.conn, 1, self.a1)[0]["reopened_at"])
        self.post(mgr, f"/wards/beds/{self.a2}/active", {"active": "0"})
        self.assertEqual(W.closures(self.conn, 1, self.a2)[0]["reason"], "other")
