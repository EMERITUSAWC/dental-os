"""v0.204: bed occupancy and length of stay. For a range of days, each ward's available and occupied bed days (a bed is occupied on a day
when somebody is in it at midnight at the end of that day, as NHS England's KH03 counts overnight beds), the share occupied, the average beds,
and the bed stays begun; and for inpatient stays, how many began and ended, the deaths, and the average and median length of stay in whole
days. Nothing is stored. All data here is made up."""
import datetime

from tests.test_v106 import Svc as Base
from dental_os.services import bedstats as BS, visits as V, wards as W


def at(day, hh=0, mm=0):
    return datetime.datetime(2026, 12, day, hh, mm)


class Svc(Base):
    def setUp(self):
        super().setUp()
        c = self.conn
        self.p5 = c.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Kofi', 'Ansah', '+233200000015', '1970-01-01')").lastrowid
        self.p6 = c.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Ama', 'Owusu', '+233200000016', '1981-02-02')").lastrowid
        self.wa = W.add_ward(c, self.clinic, 1, "Ward A", "general")
        self.wb = W.add_ward(c, self.clinic, 1, "B Surgical", "surgical")
        self.wc = W.add_ward(c, self.clinic, 1, "C Closed", "general")
        self.wd = W.add_ward(c, self.clinic, 1, "Day Unit", "day_unit")
        self.a1, self.a2, self.a3 = (W.add_bed(c, self.clinic, 1, self.wa, x) for x in ("A1", "A2", "A3"))
        self.b1 = W.add_bed(c, self.clinic, 1, self.wb, "B1")
        self.c1 = W.add_bed(c, self.clinic, 1, self.wc, "C1")
        self.d1 = W.add_bed(c, self.clinic, 1, self.wd, "D1")
        c.execute("UPDATE beds SET created_at = '2026-11-01 09:00:00'")
        c.execute("UPDATE beds SET created_at = '2026-12-09 15:00:00' WHERE id = ?", (self.b1,))
        c.commit()

    def stay(self, pid, arrive, bed, kind="inpatient"):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=arrive)
        W.assign(self.conn, self.clinic, 1, vid, bed, now=arrive)
        self.conn.commit()
        return vid

    def leave(self, vid, when, how="home"):
        V.finish(self.conn, self.clinic, 1, vid, how, now=when)
        self.conn.commit()

    def rep(self, start="2026-12-08", end="2026-12-12", now=at(12, 10), clinic=None):
        return BS.report(self.conn, clinic or self.clinic, start, end, now=now)


class Report(Svc):
    def scene(self):
        v1 = self.stay(1, at(8, 8), self.a1)                                          # A1 from the 8th 08:00 to the 10th 11:00
        v2 = self.stay(2, at(8, 9), self.a2)                                          # A2 on the 8th, B1 from the 9th 16:00, died on the 11th
        W.move(self.conn, self.clinic, 1, v2, self.b1, now=at(9, 16))
        self.conn.commit()
        v3 = self.stay(4, at(10, 20), self.a3)                                        # A3 overnight from the 10th to the 11th
        self.leave(v1, at(10, 11))
        self.leave(v2, at(11, 10), "died")
        self.leave(v3, at(11, 8))
        self.conn.execute("UPDATE beds SET active = 0 WHERE id = ?", (self.a3,))      # A3 taken out of use after
        self.conn.execute("UPDATE wards SET active = 0 WHERE id = ?", (self.wc,))
        dc = self.stay(self.p5, at(9, 9), self.d1)                                    # an inpatient on the day unit, overnight even
        self.leave(dc, at(10, 9))
        self.conn.commit()

    def test_beds_occupied_at_midnight_and_stays(self):
        self.scene()
        r = self.rep()
        self.assertEqual((r["days"], r["counted_to"]), (4, "2026-12-11"))            # the 12th is today: not counted
        rows = {w["name"]: w for w in r["wards"]}
        self.assertEqual(list(rows), ["B Surgical", "Ward A"])                        # sorted by name; the closed ward and the day unit left out
        a, b = rows["Ward A"], rows["B Surgical"]
        self.assertEqual((a["kind"], a["available"], a["occupied"], a["share"], a["avg_available"], a["avg_occupied"], a["started"]),
                         ("general", 9, 4, 44.4, 2.2, 1.0, 3))
        self.assertEqual((b["available"], b["occupied"], b["share"], b["avg_available"], b["avg_occupied"], b["started"]),
                         (3, 2, 66.7, 0.8, 0.5, 1))
        self.assertEqual(r["total"], {"available": 12, "occupied": 6, "started": 4, "share": 50.0})
        self.assertEqual(r["day_units"], ["Day Unit"])
        self.assertEqual((r["admissions"], r["discharges"], r["deaths"], r["los_mean"], r["los_median"]), (4, 4, 1, 1.8, 1.5))   # 2, 3, 1 and 1 days
        self.assertEqual(self.rep(clinic=self.other)["wards"], [])
        self.assertEqual(self.rep(clinic=self.other)["discharges"], 0)

    def test_another_clinic_is_counted_apart(self):
        self.scene()
        before = self.rep()
        c = self.conn
        pid = c.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (2, 'Yaw', 'Mensah', '+233200000017', '1990-03-03')").lastrowid
        wid = W.add_ward(c, self.other, 1, "Other Day Unit", "day_unit")
        oid = W.add_ward(c, self.other, 1, "Other Ward", "general")
        W.add_bed(c, self.other, 1, wid, "X1")
        ob = W.add_bed(c, self.other, 1, oid, "Y1")
        c.execute("UPDATE beds SET created_at = '2026-11-01 09:00:00' WHERE clinic_id = 2")
        v = V.arrive(c, self.other, 1, pid, "inpatient", now=at(8, 9))
        W.assign(c, self.other, 1, v, ob, now=at(8, 9))
        V.finish(c, self.other, 1, v, "died", now=at(10, 9))
        c.commit()
        self.assertEqual(self.rep(), before)
        o = self.rep(clinic=self.other)
        self.assertEqual([(w["name"], w["available"], w["occupied"], w["started"]) for w in o["wards"]], [("Other Ward", 4, 2, 1)])
        self.assertEqual((o["day_units"], o["admissions"], o["discharges"], o["deaths"], o["los_mean"]), (["Other Day Unit"], 1, 1, 1, 2.0))

    def test_today_and_later_days_are_not_counted(self):
        self.scene()
        r = self.rep("2026-12-08", "2026-12-31")
        self.assertEqual((r["days"], r["counted_to"], r["total"]["occupied"]), (4, "2026-12-11", 6))
        r = self.rep("2026-12-12", "2026-12-12")
        self.assertEqual((r["days"], r["counted_to"], r["wards"], r["total"]["share"]), (0, None, [], None))
        r = self.rep("2026-12-11", "2026-12-12")                                     # one day: nobody in a bed at midnight
        rows = {w["name"]: w for w in r["wards"]}
        self.assertEqual((rows["Ward A"]["available"], rows["Ward A"]["occupied"], rows["Ward A"]["share"]), (2, 0, 0.0))
        self.assertEqual((r["admissions"], r["discharges"], r["deaths"]), (0, 2, 1))
        r = self.rep("2026-12-08", "2026-12-08", now=at(8, 23, 59))                  # a ward with stays begun but no day counted
        self.assertEqual([(w["name"], w["available"], w["share"], w["avg_available"], w["started"]) for w in r["wards"]],
                         [("Ward A", 0, None, None, 2)])
        self.assertEqual(self.rep("2026-12-08", "2026-12-08", now=at(9, 0))["days"], 1)
        r = self.rep("2026-12-14", "2026-12-15")                                     # a range still to come
        self.assertEqual((r["days"], r["counted_to"], r["wards"], r["total"]["share"]), (0, None, [], None))

    def test_midnight_on_the_dot(self):
        v = self.stay(1, at(8, 0), self.a1)                                          # in at midnight starting the 8th
        self.leave(v, at(10, 0))                                                     # out at midnight starting the 10th
        r = self.rep("2026-12-07", "2026-12-10")
        a = {w["name"]: w for w in r["wards"]}["Ward A"]
        self.assertEqual(a["occupied"], 2)                                           # at midnight ending the 7th, and the 8th; not the 9th
        r = self.rep("2026-12-07", "2026-12-07")
        self.assertEqual({w["name"]: w for w in r["wards"]}["Ward A"]["occupied"], 1)
        r = self.rep("2026-12-09", "2026-12-09")                                     # B1 was set up that day: available from it
        self.assertEqual({w["name"]: w for w in r["wards"]}["B Surgical"]["available"], 1)
        r = self.rep("2026-12-09", "2026-12-09")
        self.assertEqual({w["name"]: w for w in r["wards"]}["Ward A"]["occupied"], 0)
        self.assertEqual((r["discharges"], r["los_mean"]), (0, None))
        r = self.rep("2026-12-10", "2026-12-10")
        self.assertEqual((r["discharges"], r["los_mean"], r["los_median"]), (1, 2.0, 2))

    def test_length_of_stay_counts_days_and_a_same_day_stay_is_zero(self):
        for pid, came, went in ((1, at(1, 23, 50), at(8, 0, 10)), (2, at(8, 9), at(8, 17)), (4, at(6, 9), at(8, 9))):
            self.leave(V.arrive(self.conn, self.clinic, 1, pid, "inpatient", now=came), went)
        dc = V.arrive(self.conn, self.clinic, 1, self.p5, "day_case", now=at(8, 9))
        self.leave(dc, at(8, 12))
        self.conn.commit()
        r = self.rep("2026-12-08", "2026-12-08", now=at(12))
        self.assertEqual((r["discharges"], r["los_mean"], r["los_median"], r["admissions"]), (3, 3.0, 2, 1))   # 7, 0 and 2 days
        cancelled = V.arrive(self.conn, self.clinic, 1, self.p6, "inpatient", now=at(8, 10))
        self.conn.execute("UPDATE visits SET status = 'cancelled' WHERE id = ?", (cancelled,))
        self.assertEqual(self.rep("2026-12-08", "2026-12-08", now=at(12))["admissions"], 1)

    def test_bad_ranges(self):
        for bad in (("2026-12-01", "2026-12-1"), ("2026-12-9", "2026-12-10"), ("soon", "2026-12-10"), (None, "2026-12-10")):
            with self.assertRaises(BS.StatsError) as cm:
                self.rep(*bad)
            self.assertIn("2026-12-31", str(cm.exception))
        with self.assertRaises(BS.StatsError) as cm:
            self.rep("2026-12-09", "2026-12-08")
        self.assertIn("comes after", str(cm.exception))
        with self.assertRaises(BS.StatsError) as cm:
            self.rep("2026-01-01", "2027-01-02")
        self.assertIn("one year", str(cm.exception))
        self.assertEqual(self.rep("2026-01-01", "2027-01-01")["days"], 345)           # 366 days allowed; counted to the 11th of December


class Pages(Svc):
    def test_the_page(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        y = today - datetime.timedelta(days=1)
        v = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=datetime.datetime(y.year, y.month, y.day, 9))
        W.assign(self.conn, self.clinic, 1, v, self.a1, now=datetime.datetime(y.year, y.month, y.day, 9))
        self.conn.commit()
        asst, desk = self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/wards/occupancy").status_code, 200)
        page = self.page(asst, f"/wards/occupancy?start={y.isoformat()}&end={today.isoformat()}")
        self.assertIn(f"1 days counted, to {y.isoformat()}.", page)
        self.assertIn("<td>Ward A</td><td>General</td><td>3</td><td>1</td>", page)
        self.assertIn("33.3%", page)
        self.assertIn("Day units are not counted at midnight: Day Unit", page)
        self.assertIn("1 stays began and 0 ended, 0 of them with a death.", page)
        out = self.page(asst, "/wards/occupancy?start=2026-12-09&end=2026-12-08")
        self.assertIn("The first date comes after the last.", out)
        self.assertIn("No day in this range has ended yet.", self.page(asst, f"/wards/occupancy?start={today.isoformat()}&end={today.isoformat()}"))
        self.assertIn('href="/wards/occupancy"', self.page(asst, "/wards"))
