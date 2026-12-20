"""v0.187: ward staffing. A manager puts staff on a ward for a shift, in a role; registered nurses and midwives are counted against the
clinic's own targets for each ward (most patients for each registered nurse or midwife, and fewest registered staff on duty). No numbers are
built in. The staffing board shows, for each ward now, the patients in beds, who is on duty, the patients per registered member, and a flag
when a target is missed; the report gives staffed hours by role. All data here is made up."""
import datetime

from tests.test_v81 import Service as Base, NOW
from dental_os.services import wardstaff as S, wards as W


def t(minutes=0, days=0):
    return (NOW + datetime.timedelta(days=days, minutes=minutes)).strftime("%Y-%m-%d %H:%M")


class Svc(Base):
    def setUp(self):
        super().setUp()
        for name in ("nurse1", "nurse2", "nurse3"):
            self.conn.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (1, ?, ?, 'assistant', 'x')",
                              (name, "Nurse " + name[-1]))
        self.conn.commit()
        self.wid = self.ward()
        self.conn.commit()

    def user(self, name="mgr"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def srefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("ward_shifts", "ward_staff_targets")
        snap = [tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        if fn not in (S.report,):
            kw.setdefault("now", NOW)
        with self.assertRaises(S.StaffError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def shift(self, who="nurse1", role="nurse", start=-60, end=660, wid=None):
        sid = S.add_shift(self.conn, self.clinic, self.user(), wid or self.wid, self.user(who)["id"], role, t(start), t(end), now=NOW)
        self.conn.commit()
        return sid


class Shifts(Svc):
    def test_adding(self):
        m, n1 = self.user(), self.user("nurse1")["id"]
        self.assertIn("manager", self.srefused(S.add_shift, self.user("dent"), self.wid, n1, "nurse", t(0), t(60)))
        self.assertIn("ward was not found", self.srefused(S.add_shift, m, 9999, n1, "nurse", t(0), t(60)))
        theirs = W.add_ward(self.conn, self.other, 1, "Their ward", "general")
        self.conn.commit()
        self.assertIn("ward was not found", self.srefused(S.add_shift, m, theirs, n1, "nurse", t(0), t(60)))
        for bad in (9999, self.user("mgr2")["id"], True, "1"):
            self.assertIn("member of staff", self.srefused(S.add_shift, m, self.wid, bad, "nurse", t(0), t(60)))
        self.assertIn("role", self.srefused(S.add_shift, m, self.wid, n1, "porter", t(0), t(60)))
        self.assertIn("ends after it starts", self.srefused(S.add_shift, m, self.wid, n1, "nurse", t(60), t(60)))
        self.assertIn("16 hours", self.srefused(S.add_shift, m, self.wid, n1, "nurse", t(0), t(16 * 60 + 1)))
        self.assertIn("62 days", self.srefused(S.add_shift, m, self.wid, n1, "nurse", t(0, 63), t(60, 63)))
        self.assertNotEqual(self.srefused(S.add_shift, m, self.wid, n1, "nurse", "soon", t(60)), "")
        self.assertIn("2026-12-31 14:30", self.srefused(S.add_shift, m, self.wid, n1, "nurse", "2026-12-08 9:00", t(60)))
        sid = self.shift()
        r = S.get(self.conn, 1, sid)
        self.assertEqual((r["ward_id"], r["user_id"], r["role"], r["starts_at"], r["ends_at"]), (self.wid, n1, "nurse", t(-60), t(660)))
        self.assertIn("already on a shift", self.srefused(S.add_shift, m, self.wid, n1, "nurse", t(600), t(700)))
        other = self.ward("Ward B")
        self.conn.commit()
        self.assertIn("already on a shift", self.srefused(S.add_shift, m, other, n1, "nurse", t(0), t(60)))
        self.shift(start=660, end=1380)                                         # straight after is fine
        self.assertIsNone(S.get(self.conn, 2, sid))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'wardstaff.shift' ORDER BY id")], ["nurse", "nurse"])

    def test_cancel(self):
        sid = self.shift()
        m = self.user()
        self.assertIn("manager", self.srefused(S.cancel_shift, self.user("dent"), sid, "sick"))
        self.assertIn("from the list", self.srefused(S.cancel_shift, m, sid, "bored"))
        self.assertIn("not found", self.srefused(S.cancel_shift, m, 9999, "sick"))
        S.cancel_shift(self.conn, self.clinic, m, sid, "sick", now=NOW)
        self.conn.commit()
        self.assertEqual(S.get(self.conn, 1, sid)["cancel_reason"], "sick")
        self.assertIn("already cancelled", self.srefused(S.cancel_shift, m, sid, "other"))
        self.shift(start=0, end=60)                                             # a cancelled shift does not block another
        self.assertEqual([r["id"] for r in S.on_duty(self.conn, 1, self.wid, NOW)], [sid + 1])


class Targets(Svc):
    def test_targets(self):
        m = self.user()
        self.assertIn("manager", self.srefused(S.set_targets, self.user("dent"), self.wid, "8", "2"))
        for bad in ("0", "51", "x", "2.5"):
            self.assertIn("1 to 50", self.srefused(S.set_targets, m, self.wid, bad, ""))
            self.assertIn("1 to 50", self.srefused(S.set_targets, m, self.wid, "", bad))
        S.set_targets(self.conn, self.clinic, m, self.wid, " 8 ", "2")
        self.conn.commit()
        self.assertEqual(S.targets(self.conn, 1, self.wid), (8, 2))
        S.set_targets(self.conn, self.clinic, m, self.wid, "", "1")
        self.conn.commit()
        self.assertEqual(S.targets(self.conn, 1, self.wid), (None, 1))
        S.set_targets(self.conn, self.clinic, m, self.wid, "", "")
        self.conn.commit()
        self.assertEqual(S.targets(self.conn, 1, self.wid), (None, None))
        self.assertEqual(self.count("ward_staff_targets"), 0)


class Board(Svc):
    def test_board(self):
        m = self.user()
        S.set_targets(self.conn, self.clinic, m, self.wid, "2", "2")
        beds = [self.bed(self.wid, f"B{i}") for i in range(1, 6)]
        for pid, bid in zip((1, 2), beds):
            self.assign(self.stay(pid=pid), bid)
        self.conn.commit()
        self.shift("nurse1", "nurse")
        self.shift("nurse2", "nursing_assistant")
        self.shift("nurse3", "nurse", start=120, end=600)                     # starts later
        w = [x for x in S.board(self.conn, self.clinic, now=NOW) if x["ward"]["id"] == self.wid][0]
        self.assertEqual((w["patients"], w["registered"], w["others"], w["per_registered"], w["below_minimum"], w["over_ratio"]),
                         (2, 1, 1, 2.0, True, False))
        self.assertEqual([s["display_name"] for s in w["on_duty"]], ["Nurse 1", "Nurse 2"])
        w = [x for x in S.board(self.conn, self.clinic, now=NOW + datetime.timedelta(minutes=130)) if x["ward"]["id"] == self.wid][0]
        self.assertEqual((w["registered"], w["below_minimum"]), (2, False))
        self.assign(self.stay(pid=self.extra()), beds[2])
        self.assign(self.stay(pid=self.extra("Kwame")), beds[3])
        self.assign(self.stay(pid=self.extra("Yaw")), beds[4])
        self.conn.commit()
        w = [x for x in S.board(self.conn, self.clinic, now=NOW + datetime.timedelta(minutes=130)) if x["ward"]["id"] == self.wid][0]
        self.assertEqual((w["patients"], w["per_registered"], w["over_ratio"]), (5, 2.5, True))
        w = [x for x in S.board(self.conn, self.clinic, now=NOW + datetime.timedelta(minutes=700)) if x["ward"]["id"] == self.wid][0]
        self.assertEqual((w["registered"], w["per_registered"], w["over_ratio"], w["below_minimum"]), (0, None, True, True))
        w = [x for x in S.board(self.conn, self.clinic, now=NOW + datetime.timedelta(minutes=600)) if x["ward"]["id"] == self.wid][0]
        self.assertEqual(w["registered"], 1)                                   # nurse 3's shift ended at that minute
        W.release(self.conn, self.clinic, 1, self.conn.execute("SELECT visit_id FROM bed_stays WHERE bed_id = ?", (beds[4],)).fetchone()[0],
                  now=NOW + datetime.timedelta(minutes=701))
        self.conn.commit()
        w = [x for x in S.board(self.conn, self.clinic, now=NOW + datetime.timedelta(minutes=702)) if x["ward"]["id"] == self.wid][0]
        self.assertEqual(w["patients"], 4)
        closed = self.ward("Closed ward")
        W.set_ward_active(self.conn, self.clinic, 1, closed, False)
        self.conn.commit()
        self.assertNotIn(closed, [x["ward"]["id"] for x in S.board(self.conn, self.clinic, now=NOW)])
        self.assertEqual(S.board(self.conn, self.other, now=NOW), [])

    def extra(self, name="Esi"):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, ?, 'Testcase', '+233200000097')", (name,)).lastrowid
        self.conn.commit()
        return pid

    def test_no_targets_no_flags(self):
        self.assign(self.stay(pid=1), self.bed(self.wid, "B1"))
        self.conn.commit()
        w = [x for x in S.board(self.conn, self.clinic, now=NOW) if x["ward"]["id"] == self.wid][0]
        self.assertEqual((w["patients"], w["registered"], w["below_minimum"], w["over_ratio"]), (1, 0, False, False))
        other = self.ward("Ward B")
        S.set_targets(self.conn, self.clinic, self.user(), other, "4", "")
        self.conn.commit()
        w = [x for x in S.board(self.conn, self.clinic, now=NOW) if x["ward"]["id"] == other][0]
        self.assertEqual((w["patients"], w["registered"], w["over_ratio"]), (0, 0, False))


class Report(Svc):
    def test_report(self):
        self.shift("nurse1", "nurse", start=0, end=480)
        self.shift("nurse2", "midwife", start=0, end=240)
        self.shift("nurse3", "nurse", start=720, end=1200)                     # 22:00 on the 8th to 06:00 on the 9th
        gone = self.shift("dent", "doctor", start=0, end=60)
        S.cancel_shift(self.conn, self.clinic, self.user(), gone, "other", now=NOW)
        self.conn.commit()
        r = S.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")
        row = [x for x in r if x["ward_id"] == self.wid][0]
        self.assertEqual((row["hours"]["nurse"], row["hours"]["midwife"], row["hours"]["doctor"], row["shifts"]), (10.0, 4.0, 0, 3))
        r = S.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")
        self.assertEqual([x for x in r if x["ward_id"] == self.wid][0]["hours"]["nurse"], 6.0)
        self.assertIn("comes after", self.srefused(S.report, "2026-12-09", "2026-12-08"))
        self.assertIn("one year", self.srefused(S.report, "2025-01-01", "2026-12-08"))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        mgr, asst, desk = self.login("mgr"), self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/wards/staffing").status_code, 200)
        self.assertIn("/wards/staffing", self.page(asst, "/wards"))
        page = self.page(asst, "/wards/staffing")
        self.assertIn("Ward A", page)
        self.assertNotIn('name="user_id"', page)
        self.assertIn('name="user_id"', self.page(mgr, "/wards/staffing"))
        fmt = lambda d: d.strftime("%Y-%m-%dT%H:%M")
        n1 = self.user("nurse1")["id"]
        out = self.post(mgr, "/wards/staffing/shift", {"ward_id": str(self.wid), "user_id": str(n1), "role": "nurse", "starts_at": "x", "ends_at": ""},
                        follow_redirects=True).get_data(as_text=True)
        self.assertIn("2026-12-31 14:30", out)
        self.post(mgr, "/wards/staffing/shift", {"ward_id": str(self.wid), "user_id": str(n1), "role": "midwife", "starts_at": fmt(now - datetime.timedelta(hours=1)),
                                                 "ends_at": fmt(now + datetime.timedelta(hours=7))})
        self.assertEqual([r["role"] for r in S.on_duty(self.conn, 1, self.wid, now)], ["midwife"])
        self.post(mgr, f"/wards/staffing/{self.wid}/targets", {"max_patients": "6", "min_registered": "1"})
        self.assertEqual(S.targets(self.conn, 1, self.wid), (6, 1))
        self.assertIn("<li>Nurse 1, Midwife,", self.page(asst, "/wards/staffing"))
        sid = self.conn.execute("SELECT id FROM ward_shifts").fetchone()[0]
        self.post(mgr, f"/wards/staffing/shift/{sid}/cancel", {"reason": "sick"})
        self.assertEqual(S.get(self.conn, 1, sid)["cancel_reason"], "sick")
        self.assertIn("Staffed hours", self.page(mgr, "/wards/staffing"))
