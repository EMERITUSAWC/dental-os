"""v0.207: when a ward was out of use and why, kept like a bed's (0.206). The bed occupancy report counts the ward's beds as out only at the
midnights the ward was out. A ward taken out before 0.207, with no time kept, still counts as out on every past day. All data here is made
up."""
from tests.test_v204 import Svc as Base, at
from dental_os.services import wards as W


class Closing(Base):
    def test_a_ward_out_of_use_keeps_when_and_why(self):
        for bad in ("bored", None, 3):
            with self.assertRaises(W.WardError) as cm:
                W.set_ward_active(self.conn, self.clinic, 1, self.wa, False, reason=bad, now=at(8, 9))
            self.assertIn("reason the ward", str(cm.exception))
            self.conn.rollback()
        v = self.stay(1, at(8, 8), self.a1)
        with self.assertRaises(W.WardError) as cm:
            W.set_ward_active(self.conn, self.clinic, 1, self.wa, False, reason="bored", now=at(8, 9))
        self.assertIn("Somebody is still in a bed", str(cm.exception))                    # somebody in a bed is said first
        self.conn.rollback()
        self.leave(v, at(8, 9))
        self.assertEqual(W.ward_closures(self.conn, 1), [])
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, False, reason="staffing", now=at(8, 9, 30))
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, False, reason="repair", now=at(8, 10))      # already out: no second time
        self.conn.commit()
        self.assertEqual([(x["ward_id"], x["reason"], x["closed_at"], x["closed_by"], x["reopened_at"]) for x in W.ward_closures(self.conn, 1)],
                         [(self.wa, "staffing", "2026-12-08 09:30", 1, None)])
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, True, now=at(8, 7))                         # never before it was taken out
        self.conn.commit()
        self.assertEqual(W.ward_closures(self.conn, 1, self.wa)[0]["reopened_at"], "2026-12-08 09:30")
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, True, now=at(9, 7))                         # already in use: nothing changes
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, False, now=at(10, 8))                       # no reason given: another reason
        W.set_ward_active(self.conn, self.clinic, 1, self.wb, False, reason="infection", now=at(10, 9))
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, True, now=at(11, 8))
        self.conn.commit()
        self.assertEqual([(x["ward_id"], x["reason"], x["reopened_at"]) for x in W.ward_closures(self.conn, 1)],
                         [(self.wb, "infection", None), (self.wa, "other", "2026-12-11 08:00"), (self.wa, "staffing", "2026-12-08 09:30")])
        self.assertEqual([x["reason"] for x in W.ward_closures(self.conn, 1, self.wb)], ["infection"])
        self.assertEqual(W.ward_closures(self.conn, 2), [])

    def test_the_database_keeps_the_rules(self):
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, False, reason="staffing", now=at(8, 9))
        self.conn.commit()
        for sql in ("UPDATE ward_closures SET reason = 'bored'", "UPDATE ward_closures SET reopened_at = '2026-12-08 08:00'",
                    f"INSERT INTO ward_closures(clinic_id, ward_id, reason, closed_at) VALUES (1, {self.wa}, 'other', '2026-12-09 09:00')"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()


class Occupancy(Base):
    def test_a_wards_beds_count_as_out_only_at_the_midnights_it_was_out(self):
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, False, reason="cleaning", now=at(9, 10))    # out at the midnight ending the 9th
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, True, now=at(11, 0))                        # back on the dot of the next one
        W.set_ward_active(self.conn, self.clinic, 1, self.wb, False, reason="staffing", now=at(11, 0))    # B1 out from the midnight ending the 10th
        self.conn.commit()
        rows = {w["name"]: w for w in self.rep("2026-12-08", "2026-12-11")["wards"]}
        self.assertEqual(rows["Ward A"]["available"], 3 + 0 + 3 + 3)
        self.assertEqual(rows["B Surgical"]["available"], 0 + 1 + 0 + 0)                                 # B1 set up on the 9th
        self.assertEqual(rows["C Closed"]["available"], 4)
        self.conn.execute("UPDATE wards SET active = 0 WHERE id = ?", (self.wc,))                         # out before 0.207: no time kept
        self.conn.commit()
        self.assertNotIn("C Closed", [w["name"] for w in self.rep("2026-12-08", "2026-12-11")["wards"]])

    def test_a_bed_out_inside_a_ward_out_is_counted_once(self):
        W.set_bed_active(self.conn, self.clinic, 1, self.a1, False, reason="repair", now=at(8, 9))
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, False, reason="cleaning", now=at(9, 9))
        W.set_ward_active(self.conn, self.clinic, 1, self.wa, True, now=at(10, 9))
        self.conn.commit()
        rows = {w["name"]: w for w in self.rep("2026-12-08", "2026-12-10")["wards"]}
        self.assertEqual(rows["Ward A"]["available"], 2 + 0 + 2)


class Pages(Base):
    def test_the_setup_page(self):
        mgr = self.login("mgr")
        out = self.post(mgr, f"/wards/{self.wa}/active", {"active": "0", "reason": "bored"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Pick the reason the ward is out of use, from the list.", out)
        self.post(mgr, f"/wards/{self.wa}/active", {"active": "0", "reason": "infection"})
        c = W.ward_closures(self.conn, 1, self.wa)
        self.assertEqual((len(c), c[0]["reason"]), (1, "infection"))
        page = self.page(mgr, "/wards/setup")
        self.assertIn(f"since {c[0]['closed_at']}: Infection control", page)
        self.assertIn("Why the ward is out of use", page)
        self.post(mgr, f"/wards/{self.wa}/active", {"active": "1"})
        self.assertIsNotNone(W.ward_closures(self.conn, 1, self.wa)[0]["reopened_at"])
        self.post(mgr, f"/wards/{self.wb}/active", {"active": "0"})
        self.assertEqual(W.ward_closures(self.conn, 1, self.wb)[0]["reason"], "other")
