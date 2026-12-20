"""v0.185: readings for children, checked against the clinic's own limits. NEWS2 (0.90) is for adults, and the children's early warning charts
differ by country and by age, so no limits are built in: a manager sets age bands and, for each band, the low and high limit of each reading,
copied from the chart the clinic uses. A set of readings for a person under 16 is checked against the band for their age; a reading outside a
limit, a person who is not alert, or a worry from staff or family flags the set, and the response is recorded once. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import childobs as C, merge, privacy


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '2024-06-08' WHERE id = 1")      # 30 months old on 8 December 2026
        self.conn.execute("UPDATE patients SET dob = '1990-01-01' WHERE id = 2")
        self.conn.commit()
        self.m = self.user("mgr")

    def crefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("child_obs_bands", "child_obs_limits", "child_observations")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        if fn in (C.record, C.respond, C.strike):
            kw.setdefault("now", mins(300))
        with self.assertRaises(C.ChildObsError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)

    def band(self, label="1 to 4 years", lo=12, hi=60):
        b = C.add_band(self.conn, self.clinic, self.m, label, lo, hi)
        self.conn.commit()
        return b

    def limits(self, b):
        for measure, low, high in (("resp", "20", "40"), ("pulse", "90", "150"), ("spo2", "94", ""), ("temp", "36.0", "38.0")):
            C.set_limit(self.conn, self.clinic, self.m, b, measure, low, high)
        self.conn.commit()

    def here(self, pid=1, at=0):
        vid = self.reg(pid=pid, mode="walk_in", at=at)
        self.conn.commit()
        return vid

    def rec(self, pid=1, resp=30, pulse=120, spo2=97, temp="37.0", conscious="alert", at=10, **kw):
        oid = C.record(self.conn, self.clinic, self.user("asst"), pid, resp, pulse, spo2, temp, conscious, at=stamp(mins(at)), now=mins(at), **kw)
        self.conn.commit()
        return oid

    def row(self, oid):
        return self.conn.execute("SELECT * FROM child_observations WHERE id = ?", (oid,)).fetchone()


class Bands(Svc):
    def test_bands_and_limits(self):
        self.assertIn("manager", self.crefused(C.add_band, self.user("dent"), "Babies", 0, 12))
        for bad in ("", "x" * 41, None):
            self.assertIn("name", self.crefused(C.add_band, self.m, bad, 0, 12))
        for lo, hi in ((-1, 12), (12, 12), (12, 6), (0, 193), ("0", 12), (True, 12)):
            self.assertIn("months", self.crefused(C.add_band, self.m, "Babies", lo, hi))
        b = self.band()
        self.assertIn("overlaps", self.crefused(C.add_band, self.m, "Toddlers", 0, 13))
        self.assertIn("overlaps", self.crefused(C.add_band, self.m, "Older", 59, 120))
        self.assertIn("already", self.crefused(C.add_band, self.m, "1 TO 4 years", 60, 120))
        b2 = C.add_band(self.conn, self.clinic, self.m, "Under 1", 0, 12)
        self.conn.commit()
        self.assertEqual([x["id"] for x in C.bands(self.conn, 1)], [b2, b])
        self.assertEqual(C.bands(self.conn, 2), [])
        self.assertIn("manager", self.crefused(C.set_limit, self.user("dent"), b, "resp", "20", "40"))
        self.assertIn("not found", self.crefused(C.set_limit, self.m, 9999, "resp", "20", "40"))
        theirs = C.add_band(self.conn, self.other, self.user("mgr2"), "Theirs", 0, 12)
        self.conn.commit()
        self.assertIn("not found", self.crefused(C.set_limit, self.m, theirs, "resp", "20", "40"))
        self.assertIn("not found", self.crefused(C.set_band_active, self.m, theirs, False))
        self.assertIn("from the list", self.crefused(C.set_limit, self.m, b, "height", "20", "40"))
        self.assertIn("below the high", self.crefused(C.set_limit, self.m, b, "resp", "40", "20"))
        self.assertIn("below the high", self.crefused(C.set_limit, self.m, b, "resp", "40", "40"))
        for bad in ("0", "151", "2.5", "lots"):
            self.assertIn("1 to 150", self.crefused(C.set_limit, self.m, b, "resp", bad, ""))
        self.assertIn("30.0 to 45.0", self.crefused(C.set_limit, self.m, b, "temp", "29.9", ""))
        self.limits(b)
        self.assertEqual(C.limits(self.conn, 1, b), {"resp": (20, 40), "pulse": (90, 150), "spo2": (94, None), "temp": (360, 380)})
        C.set_limit(self.conn, self.clinic, self.m, b, "pulse", "", "")
        C.set_limit(self.conn, self.clinic, self.m, b, "resp", "22", "40")
        self.conn.commit()
        self.assertEqual(C.limits(self.conn, 1, b), {"resp": (22, 40), "spo2": (94, None), "temp": (360, 380)})
        self.assertEqual(C.limits(self.conn, 2, b), {})
        self.assertEqual([r[0] for r in self.conn.execute("SELECT action FROM audit_log WHERE action LIKE 'childobs.%' AND clinic_id = 1 ORDER BY id")][:3],
                         ["childobs.band", "childobs.band", "childobs.limit"])

    def test_band_out_of_use(self):
        b = self.band()
        C.set_band_active(self.conn, self.clinic, self.m, b, False)
        self.conn.commit()
        self.assertEqual(C.band_for_age(self.conn, 1, 30), None)
        C.add_band(self.conn, self.clinic, self.m, "Again", 12, 60)     # an out-of-use band does not block a new one
        self.conn.commit()
        self.assertEqual(C.band_for_age(self.conn, 1, 30)["label"], "Again")
        self.assertIn("overlaps", self.crefused(C.set_band_active, self.m, b, True))


class Readings(Svc):
    def test_record_and_flags(self):
        b = self.band()
        self.limits(b)
        self.here()
        ok = self.rec()
        r = self.row(ok)
        self.assertEqual((r["band_id"], r["flags"], r["temp_tenths"], r["response"]), (b, "", 370, ""))
        high = self.rec(resp=45, pulse=160, spo2=93, temp="38.5", at=20)
        self.assertEqual(self.row(high)["flags"], "resp,pulse,spo2,temp")
        low = self.rec(resp=19, conscious="voice", concern=True, at=30)
        self.assertEqual(self.row(low)["flags"], "resp,consciousness,concern")
        edge = self.rec(resp=40, pulse=90, spo2=94, temp="38.0", at=40)
        self.assertEqual(self.row(edge)["flags"], "")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'childobs.record' ORDER BY id")],
                         ["clear", "flagged", "flagged", "clear"])

    def test_who_and_when(self):
        self.band()
        a = self.user("asst")
        self.assertIn("here", self.crefused(C.record, a, 1, 30, 120, 97, "37.0", "alert"))
        self.here()
        self.here(pid=2)
        self.assertIn("clinical staff", self.crefused(C.record, self.user("desk"), 1, 30, 120, 97, "37.0", "alert"))
        self.assertIn("under 16", self.crefused(C.record, a, 2, 30, 120, 97, "37.0", "alert"))
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 1")
        self.conn.commit()
        self.assertIn("date of birth", self.crefused(C.record, a, 1, 30, 120, 97, "37.0", "alert"))
        self.conn.execute("UPDATE patients SET dob = '2024-06-08' WHERE id = 1")
        self.conn.commit()
        self.assertIn("not found", self.crefused(C.record, a, 9999, 30, 120, 97, "37.0", "alert"))
        self.assertIn("breathing rate", self.crefused(C.record, a, 1, 0, 120, 97, "37.0", "alert"))
        self.assertIn("pulse", self.crefused(C.record, a, 1, 30, 19, 97, "37.0", "alert"))
        self.assertIn("oxygen level", self.crefused(C.record, a, 1, 30, 120, 101, "37.0", "alert"))
        self.assertIn("temperature", self.crefused(C.record, a, 1, 30, 120, 97, "hot", "alert"))
        self.assertIn("awake", self.crefused(C.record, a, 1, 30, 120, 97, "37.0", "confused"))
        self.assertIn("blood pressure", self.crefused(C.record, a, 1, 30, 120, 97, "37.0", "alert", systolic=29))
        self.assertIn("future", self.crefused(C.record, a, 1, 30, 120, 97, "37.0", "alert", at=stamp(mins(301))))
        self.assertIn("before the person arrived", self.crefused(C.record, a, 1, 30, 120, 97, "37.0", "alert", at=stamp(mins(-1))))
        oid = C.record(self.conn, self.clinic, a, 1, 30, 120, 97, "37.0", "alert", systolic=95, on_oxygen=True, now=mins(50))
        self.conn.commit()
        r = self.row(oid)
        self.assertEqual((r["taken_at"], r["systolic"], r["on_oxygen"], r["concern"]), (stamp(mins(50)), 95, 1, 0))

    def test_age_edges_and_order(self):
        b = self.band()                                                   # 12 up to 60 months
        C.set_limit(self.conn, self.clinic, self.m, b, "temp", "36.0", "38.0")
        C.set_limit(self.conn, self.clinic, self.m, b, "resp", "20", "40")
        self.conn.commit()
        self.assertEqual(C.months_old("2025-12-09", __import__("datetime").date(2026, 12, 8)), 11)
        self.here()
        oid = self.rec(resp=50, temp="39.0")
        self.assertEqual(self.row(oid)["flags"], "resp,temp")
        self.conn.execute("UPDATE patients SET dob = '2025-12-09' WHERE id = 1")      # one day short of 12 months
        self.conn.commit()
        self.assertIsNone(self.row(self.rec(at=20))["band_id"])
        self.conn.execute("UPDATE patients SET dob = '2021-12-08' WHERE id = 1")      # 60 months today: past the band's end
        self.conn.commit()
        self.assertIsNone(self.row(self.rec(at=25))["band_id"])
        self.conn.execute("UPDATE patients SET dob = '2010-12-08' WHERE id = 1")      # 16 today
        self.conn.commit()
        self.assertIn("under 16", self.crefused(C.record, self.user("asst"), 1, 30, 120, 97, "37.0", "alert"))
        self.conn.execute("UPDATE patients SET dob = '2010-12-09' WHERE id = 1")      # 16 tomorrow
        self.conn.commit()
        self.rec(at=30)

    def test_no_band_for_the_age(self):
        self.band(lo=0, hi=12)
        self.here()
        oid = self.rec(resp=80)
        self.assertEqual((self.row(oid)["band_id"], self.row(oid)["flags"]), (None, ""))
        oid = self.rec(concern=True, at=20)
        self.assertEqual(self.row(oid)["flags"], "concern")

    def test_respond_and_strike(self):
        b = self.band()
        self.limits(b)
        self.here()
        ok, bad = self.rec(), self.rec(resp=50, at=20)
        a = self.user("asst")
        self.assertIn("no response", self.crefused(C.respond, a, ok, "doctor"))
        self.assertIn("from the list", self.crefused(C.respond, a, bad, "prayer"))
        self.assertIn("before the readings", self.crefused(C.respond, a, bad, "doctor", stamp(mins(19))))
        self.assertIn("not found", self.crefused(C.respond, a, 9999, "doctor"))
        C.respond(self.conn, self.clinic, a, bad, "doctor", stamp(mins(25)), now=mins(30))
        self.conn.commit()
        self.assertEqual((self.row(bad)["response"], self.row(bad)["responded_at"]), ("doctor", stamp(mins(25))))
        self.assertIn("already", self.crefused(C.respond, a, bad, "urgent_review"))
        self.assertIn("from the list", self.crefused(C.strike, a, ok, "oops"))
        C.strike(self.conn, self.clinic, self.user("dent"), ok, "duplicate", now=mins(40))
        self.conn.commit()
        self.assertEqual(self.row(ok)["void_reason"], "duplicate")
        self.assertIn("already struck out", self.crefused(C.strike, a, ok, "other"))
        three = self.rec(resp=50, at=50)
        self.assertIn("struck out", self.crefused(C.respond, a, ok, "doctor"))
        self.assertEqual([r["id"] for r in C.for_patient(self.conn, 1, 1)], [three, bad, ok])


class Board(Svc):
    def test_board(self):
        b = self.band()
        self.limits(b)
        self.here()
        self.rec(at=10)
        later = self.rec(resp=50, at=20)
        rows = C.board(self.conn, self.clinic, now=mins(80))
        self.assertEqual([(r["patient_id"], r["id"], r["minutes"], r["flags"], r["needs_response"]) for r in rows], [(1, later, 60, ["resp"], True)])
        C.respond(self.conn, self.clinic, self.user("asst"), later, "nurse_in_charge", now=mins(81))
        self.conn.commit()
        self.assertFalse(C.board(self.conn, self.clinic, now=mins(90))[0]["needs_response"])
        C.strike(self.conn, self.clinic, self.user("asst"), later, "wrong_value", now=mins(91))
        self.conn.commit()
        self.assertEqual([r["minutes"] for r in C.board(self.conn, self.clinic, now=mins(90))], [80])
        self.assertEqual(C.board(self.conn, self.other, now=mins(90)), [])


class Database(Svc):
    def test_database_and_privacy(self):
        b = self.band()
        self.here()
        oid = self.rec()
        bad = ["UPDATE child_observations SET consciousness = 'confused'", "UPDATE child_observations SET response = 'prayer'",
               "UPDATE child_obs_bands SET to_months = from_months", "INSERT INTO child_obs_limits(clinic_id, band_id, measure, low, high) VALUES (1, %d, 'resp', 40, 20)" % b,
               "INSERT INTO child_obs_limits(clinic_id, band_id, measure, low, high) VALUES (1, %d, 'height', 1, 2)" % b]
        for sql in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertIn("child_observations", privacy.DIRECT)
        merge.merge(self.conn, self.clinic, self.m["id"], 2, 1, confirm=True)
        self.conn.commit()
        self.assertEqual(self.row(oid)["patient_id"], 2)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services import emergency as E
        from dental_os.services.timeutil import now_local
        import datetime
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        b = self.band()
        self.limits(b)
        E.register(self.conn, self.clinic, self.user("dent"), 1, 3, "walk_in", "Fever", now=now - datetime.timedelta(minutes=30))
        self.conn.commit()
        asst, mgr, desk = self.login("asst"), self.login("mgr"), self.login("desk")
        self.assertNotEqual(desk.get("/children/readings").status_code, 200)
        setup = self.page(mgr, "/children/limits")
        self.assertIn("1 to 4 years", setup)
        self.assertNotIn('name="label"', self.page(asst, "/children/limits"))
        out = self.post(mgr, "/children/limits/band", {"label": "Babies", "from_months": "0", "to_months": "x"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("months", out)
        self.post(mgr, "/children/limits/band", {"label": "Babies", "from_months": "0", "to_months": "12"})
        self.assertEqual(len(C.bands(self.conn, 1)), 2)
        self.post(mgr, f"/children/limits/{b}", {"low_resp": "25", "high_resp": "40", "low_pulse": "", "high_pulse": "", "low_spo2": "94", "high_spo2": "",
                                                 "low_systolic": "", "high_systolic": "", "low_temp": "36.0", "high_temp": "38.0"})
        self.assertEqual(C.limits(self.conn, 1, b), {"resp": (25, 40), "spo2": (94, None), "temp": (360, 380)})
        page = self.page(asst, "/children/patient/1")
        self.assertIn("1 to 4 years", page)
        self.post(asst, "/children/patient/1", {"resp": "50", "pulse": "120", "spo2": "97", "temp": "37.0", "consciousness": "alert", "systolic": "88",
                                                "concern": "1", "at": ""})
        oid = self.conn.execute("SELECT id FROM child_observations").fetchone()[0]
        self.assertEqual((self.row(oid)["flags"], self.row(oid)["systolic"], self.row(oid)["concern"]), ("resp,concern", 88, 1))
        page = self.page(asst, "/children/patient/1")
        self.assertIn("Outside the limits", page)
        self.assertIn("Response needed", self.page(asst, "/children/readings"))
        self.post(asst, f"/children/readings/{oid}/respond", {"response": "doctor", "at": ""})
        self.assertEqual(self.row(oid)["response"], "doctor")
        self.assertEqual(asst.get("/children/patient/9999").status_code, 404)
