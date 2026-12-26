"""v0.248: blood glucose charts. Readings in mmol/L to one decimal place on a stay or an emergency visit; low or high only against the range a
manager sets (none until then, and no number suggested); a reading outside the range needs a note of what was done; a board with readings
outside the range first; the database checks its own rules. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import glucosechart as GC, merge, privacy, visits as V


class Svc(Base):
    def stay(self, pid=1, kind="inpatient", at=0):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, **({"triage_level": 3} if kind == "emergency" else {}), now=mins(at))
        self.conn.commit()
        return vid

    def rng(self, low="4.0", high="11.0"):
        GC.save_range(self.conn, self.clinic, self.user("mgr"), low, high)
        self.conn.commit()

    def rec(self, vid, glucose="6.2", ketones=None, action="", recheck=None, at=30, user="asst"):
        rid = GC.record(self.conn, self.clinic, self.user(user), vid, glucose, ketones, action, stamp(mins(recheck)) if recheck is not None else None,
                        at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return self.conn.execute("SELECT * FROM glucose_readings WHERE id = ?", (rid,)).fetchone()

    def grefused(self, fn, *a, **kw):
        snap = [[tuple(r) for r in self.conn.execute(f"SELECT * FROM {t}")] for t in ("glucose_readings", "glucose_settings")]
        if fn is GC.record:
            kw.setdefault("now", mins(3000))
        with self.assertRaises(GC.GlucoseError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([[tuple(r) for r in self.conn.execute(f"SELECT * FROM {t}")] for t in ("glucose_readings", "glucose_settings")], snap)
        return str(cm.exception)


class Chart(Svc):
    def test_no_range_means_no_flag(self):
        vid = self.stay()
        r = self.rec(vid, "2.1", at=10)
        self.assertEqual((r["glucose_tenths"], r["flag"], r["low_tenths"]), (21, None, None))
        self.assertIsNone(GC.settings(self.conn, 1))

    def test_range_flags_actions_and_activity(self):
        vid = self.stay()
        self.rng("4", "11.0")
        self.assertEqual(tuple(GC.settings(self.conn, 1))[:2], (40, 110))
        self.assertEqual(self.rec(vid, "4", at=10)["flag"], "in")                        # the ends are inside the range
        self.assertEqual(self.rec(vid, "11.0", at=11)["flag"], "in")
        low = self.rec(vid, "3.9", None, "Gave <b>juice</b> as the policy says", 26, at=12)
        self.assertEqual((low["flag"], low["action"], low["recheck_at"]), ("low", "Gave <b>juice</b> as the policy says", stamp(mins(26))))
        high = self.rec(vid, "22.4", "1.6", "Told the doctor", at=13)
        self.assertEqual((high["flag"], high["ketone_tenths"]), ("high", 16))
        self.rng("5.0", "10.0")
        self.assertEqual(self.rec(vid, "4.5", None, "Told the nurse in charge", at=14)["flag"], "low")
        self.assertEqual(self.conn.execute("SELECT flag FROM glucose_readings WHERE id = ?", (low["id"],)).fetchone()[0], "low")   # kept as it was
        rows = GC.for_visit(self.conn, 1, vid)
        self.assertEqual([r["glucose"] for r in rows], ["4.0", "11.0", "3.9", "22.4", "4.5"])
        self.assertEqual(rows[3]["ketones"], "1.6")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE '%glucose%' ORDER BY id")],
                         ["4.0 to 11.0 mmol/L", "4.0 mmol/L, in", "11.0 mmol/L, in", "3.9 mmol/L, low", "22.4 mmol/L, high", "5.0 to 10.0 mmol/L",
                          "4.5 mmol/L, low"])
        self.assertNotIn("juice", " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log")))

    def test_refusals(self):
        vid = self.stay()
        a = self.user("asst")
        for who in ("dent", "asst", "desk"):
            self.assertIn("Only a manager", self.grefused(GC.save_range, self.user(who), "4", "10"))
        m = self.user("mgr")
        for lo, hi in (("0.9", "10"), ("4", "40.1"), ("4.05", "10"), ("4.", "10"), ("x", "10"), ("", "10"), (True, "10"), ("-4", "10"), ("4,0", "10")):
            self.assertIn("from 1.0 to 40.0", self.grefused(GC.save_range, m, lo, hi), (lo, hi))
        for lo, hi in (("10", "10"), ("10", "4")):
            self.assertIn("below the high end", self.grefused(GC.save_range, m, lo, hi))
        self.rng()
        self.assertIn("clinical staff", self.grefused(GC.record, self.user("desk"), vid, "5"))
        out = V.arrive(self.conn, self.clinic, 1, 2, "outpatient", now=mins(0))
        self.conn.commit()
        for bad in (9999, True, str(vid), out):
            self.assertIn("going on", self.grefused(GC.record, a, bad, "5"))
        for gl in ("0.9", "40.1", "5.55", "", None, "five", "5.5.1", " ", True):
            self.assertIn("blood glucose in mmol/L", self.grefused(GC.record, a, vid, gl), gl)
        for k in ("10.0", "1.25", "x", "-1"):
            self.assertIn("ketones", self.grefused(GC.record, a, vid, "5", k), k)
        self.assertIn("outside the clinic's range", self.grefused(GC.record, a, vid, "3.0"))
        self.assertIn("outside the clinic's range", self.grefused(GC.record, a, vid, "12.0", None, " ab "))
        self.assertIn("120 characters", self.grefused(GC.record, a, vid, "12.0", None, "x" * 121))
        self.assertIn("2026-12-31 14:30", self.grefused(GC.record, a, vid, "5", at="later"))
        self.assertIn("future", self.grefused(GC.record, a, vid, "5", at=stamp(mins(3001))))
        self.assertIn("before the visit", self.grefused(GC.record, a, vid, "5", at=stamp(mins(-1))))
        self.assertIn("after this reading", self.grefused(GC.record, a, vid, "5", None, "", stamp(mins(100)), at=stamp(mins(100))))
        self.assertIn("leave it empty", self.grefused(GC.record, a, vid, "5", None, "", "soon", at=stamp(mins(100))))
        self.assertEqual(self.rec(vid, 5, at=40)["glucose_tenths"], 50)                    # a whole number from code is taken

    def test_the_board(self):
        a, b, c = self.stay(1), self.stay(2, "emergency"), self.stay(self.conn.execute(
            "INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Kofi', 'Demo-Sugar', '0200000007')").lastrowid)
        none = self.stay(self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Abena', 'Demo-None', '0200000006')").lastrowid)
        self.rng()
        self.rec(a, "6.0", recheck=100, at=20)
        self.rec(b, "7.0", recheck=500, at=30)                                           # a recheck still to come is not overdue
        self.rec(c, "2.5", None, "Treated as the policy says", at=40)
        gone = self.stay(self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Yaw', 'Demo-Gone', '0200000005')").lastrowid)
        self.rec(gone, "1.5", None, "Treated", at=50)
        V.finish(self.conn, self.clinic, 1, gone, "home", now=mins(60))
        self.conn.commit()
        rows = GC.board(self.conn, self.clinic, now=mins(200))
        self.assertEqual([r["visit_id"] for r in rows], [c, a, b])                       # outside the range, then an overdue recheck, then the rest
        self.assertEqual([r["overdue"] for r in rows], [False, True, False])
        self.assertNotIn(none, [r["visit_id"] for r in rows])


class Data(Svc):
    def test_the_database_refuses_bad_rows(self):
        vid = self.stay()
        self.rng()
        r = self.rec(vid, "6.0", recheck=100)
        for sql in ("UPDATE glucose_readings SET glucose_tenths = 401 WHERE id = ?", "UPDATE glucose_readings SET glucose_tenths = 30 WHERE id = ?",
                    "UPDATE glucose_readings SET flag = 'high' WHERE id = ?", "UPDATE glucose_readings SET low_tenths = NULL WHERE id = ?",
                    "UPDATE glucose_readings SET ketone_tenths = 100 WHERE id = ?", "UPDATE glucose_readings SET recheck_at = taken_at WHERE id = ?",
                    "UPDATE glucose_readings SET flag = NULL WHERE id = ?"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, (r["id"],))
            self.conn.rollback()
        self.conn.execute("UPDATE glucose_readings SET glucose_tenths = 30, flag = 'low', action = 'Treated' WHERE id = ?", (r["id"],))   # a right change
        self.conn.rollback()
        for sql in ("UPDATE glucose_settings SET low_tenths = 120", "UPDATE glucose_settings SET high_tenths = 401"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_privacy_merge_and_forgetting(self):
        vid = self.stay(2)
        self.rng()
        self.rec(vid, "2.0", None, "Gave juice")
        self.assertIn("glucose_readings", privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(80))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT patient_id FROM glucose_readings")}, {1})
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT action, glucose_tenths FROM glucose_readings").fetchone()), ("(removed)", 20))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now_local(self.clinic["timezone"]))
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("/glucose", self.page(asst, "/wards"))
        self.assertIn("has not set its blood glucose range", self.page(asst, f"/glucose/visit/{vid}"))
        self.assertEqual(self.post(asst, "/glucose/range", {"low": "4", "high": "10"}).status_code, 403)
        mgr = self.login("mgr")
        self.assertIn("range is saved.", self.post(mgr, "/glucose/range", {"low": "4.0", "high": "10.0"}, follow_redirects=True).get_data(as_text=True))
        page = self.post(asst, f"/glucose/visit/{vid}", {"glucose": "3.1", "action": "<b>Gave juice</b>"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("The blood glucose is recorded.", page)
        self.assertIn("&lt;b&gt;Gave juice&lt;/b&gt;", page)
        self.assertIn("Below the clinic", page)
        self.assertIn(f"/glucose/visit/{vid}", self.page(asst, "/glucose"))
        desk = self.login("desk")
        self.assertEqual(desk.get("/glucose").status_code, 403)
        self.assertEqual(self.login("mgr2").get(f"/glucose/visit/{vid}").status_code, 404)
