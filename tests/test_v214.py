"""v0.214: the clinic's own maternity early warning chart. A manager copies the bands of the printed chart the clinic uses (each reading's values
that score 1 or 2 points; anything outside scores 0) and switches the chart on once every reading has a band. Each set keeps the chart and the
points it was scored with. Until it is switched on, the built-in bands (BMJ Medicine 2024) are used. The bands here are made up for the test; the
temperature ones are deliberately unlike the built-in ones so the test can tell which chart scored a set. All data here is made up."""
from tests.test_v141 import Svc
from tests.test_v115 import day, iso
from dental_os import db as DB
from dental_os.services import maternity as M, mews as MW

CHART = {"resp_rate": (("", "6", 2), ("7", "8", 1), ("22", "24", 1), ("25", "", 2)),
         "spo2": (("", "92", 2), ("93", "94", 1)),
         "temp_tenths": (("", "35.6", 2), ("35.7", "36.1", 1), ("37.3", "37.4", 1), ("37.5", "", 2)),
         "pulse_antenatal": (("", "62", 2), ("63", "70", 1), ("113", "121", 1), ("122", "", 2)),
         "pulse_postnatal": (("", "50", 2), ("51", "57", 1), ("99", "107", 1), ("108", "", 2)),
         "systolic": (("", "93", 2), ("94", "100", 1), ("136", "144", 1), ("145", "", 2)),
         "diastolic": (("", "56", 2), ("57", "61", 1), ("89", "96", 1), ("97", "", 2))}


class Base(Svc):
    def band(self, measure, low, high, points, user="mgr"):
        b = MW.add_chart_band(self.conn, self.clinic, self.user(user), measure, low, high, points)
        self.conn.commit()
        return b

    def fill(self, skip=()):
        for measure, rows in CHART.items():
            if measure not in skip:
                for low, high, pts in rows:
                    self.band(measure, low, high, pts)

    def use(self, on=True):
        MW.set_own_chart(self.conn, self.clinic, self.user("mgr"), on, now=day())
        self.conn.commit()

    def refused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM mews_chart_bands ORDER BY id")]
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM mews_chart_bands ORDER BY id")], snap)
        return str(cm.exception)


class Chart(Base):
    def test_bands_are_checked(self):
        mgr = self.user("mgr")
        add = lambda *a: MW.add_chart_band(self.conn, self.clinic, *a)
        self.assertIn("Only a manager", self.refused(add, self.user("dent"), "resp_rate", "", "6", 2))
        self.assertIn("Only a manager", self.refused(add, None, "resp_rate", "", "6", 2))
        self.assertIn("from the list", self.refused(add, mgr, "pulse", "", "6", 2))
        self.assertIn("at least one end", self.refused(add, mgr, "resp_rate", "", " ", 2))
        self.assertIn("not be above", self.refused(add, mgr, "resp_rate", "9", "8", 2))
        for p in (0, 3, "2", True, None):
            self.assertIn("1 or 2 points", self.refused(add, mgr, "resp_rate", "", "6", p))
        for measure, bad in (("resp_rate", "0"), ("resp_rate", "81"), ("resp_rate", "6.5"), ("resp_rate", "-1"), ("spo2", "49"), ("spo2", "101"),
                             ("temp_tenths", "29.9"), ("temp_tenths", "45.1"), ("temp_tenths", "36.05"), ("pulse_antenatal", "19"),
                             ("pulse_postnatal", "301"), ("systolic", "39"), ("systolic", "301"), ("diastolic", "19"), ("diastolic", "201"),
                             ("resp_rate", "６"), ("resp_rate", 6)):
            self.assertIn("Give the", self.refused(add, mgr, measure, bad, "", 1), (measure, bad))
        self.band("resp_rate", "7", "8", 1)
        self.band("resp_rate", "9", "9", 1)                                         # a band of one value
        for lo, hi in (("8", "8"), ("", "7"), ("6", "10"), ("9", ""), ("8", "9")):
            self.assertIn("overlaps", self.refused(add, mgr, "resp_rate", lo, hi, 2), (lo, hi))
        self.band("resp_rate", "", "6", 2)
        self.band("resp_rate", "25", "", 2)
        self.band("spo2", "", "92", 2)
        b = MW.chart_bands(self.conn, self.clinic["id"])
        self.assertEqual([(r["low"], r["high"], r["points"]) for r in b["resp_rate"]], [(None, 6, 2), (7, 8, 1), (9, 9, 1), (25, None, 2)])
        self.band("temp_tenths", "37.3", "37.4", 1)
        self.assertEqual([(r["low"], r["high"]) for r in MW.chart_bands(self.conn, self.clinic["id"])["temp_tenths"]], [(373, 374)])
        self.assertEqual(MW.chart_bands(self.conn, self.other["id"])["resp_rate"], [])                  # another clinic: apart
        self.assertIn("not found", self.refused(MW.remove_chart_band, self.conn, self.other, self.user("mgr"), b["resp_rate"][0]["id"]))
        self.assertIn("not found", self.refused(MW.remove_chart_band, self.conn, self.clinic, mgr, 99999))
        self.assertIn("not found", self.refused(MW.remove_chart_band, self.conn, self.clinic, mgr, True))
        self.assertIn("Only a manager", self.refused(MW.remove_chart_band, self.conn, self.clinic, self.user("dent"), b["resp_rate"][0]["id"]))
        MW.remove_chart_band(self.conn, self.clinic, mgr, b["resp_rate"][2]["id"])
        self.conn.commit()
        self.assertEqual(len(MW.chart_bands(self.conn, self.clinic["id"])["resp_rate"]), 3)
        acts = [r[0] for r in self.conn.execute("SELECT action FROM audit_log WHERE action LIKE 'mews.chart%' ORDER BY id")]
        self.assertEqual(acts.count("mews.chart_band"), 6)
        self.assertEqual(acts.count("mews.chart_band_remove"), 1)

    def test_switching_on_needs_every_reading(self):
        self.fill(skip=("pulse_postnatal",))
        self.assertIn("Every reading needs at least one band", self.refused(MW.set_own_chart, self.conn, self.clinic, self.user("mgr"), True, now=day()))
        self.assertFalse(MW.own_chart(self.conn, self.clinic["id"]))
        last = self.band("pulse_postnatal", "", "50", 2)
        self.assertIn("Only a manager", self.refused(MW.set_own_chart, self.conn, self.clinic, self.user("dent"), True, now=day()))
        self.assertIn("Say whether", self.refused(MW.set_own_chart, self.conn, self.clinic, self.user("mgr"), 1, now=day()))
        self.use()
        self.assertTrue(MW.own_chart(self.conn, self.clinic["id"]))
        self.assertFalse(MW.own_chart(self.conn, self.other["id"]))
        self.assertIn("Every reading needs a band while", self.refused(MW.remove_chart_band, self.conn, self.clinic, self.user("mgr"), last))
        self.use(False)
        MW.remove_chart_band(self.conn, self.clinic, self.user("mgr"), last)
        self.conn.commit()
        row = self.conn.execute("SELECT own_chart, changed_by FROM mews_chart_settings WHERE clinic_id = ?", (self.clinic["id"],)).fetchone()
        self.assertEqual(row[0], 0)

    def test_scores_on_the_chart_in_use(self):
        self.book(weeks=30)
        self.fill()
        before = self.reading(temp_c="35.8")                                                           # built-in bands: 35.8 scores 0
        self.use()
        on = self.reading(temp_c="35.8")                                                               # the clinic's chart: 35.8 scores 1
        hi = self.reading(temp_c="37.5", pulse=125, resp_rate=26)                                       # 2 + 2 + 2
        edge = self.reading(temp_c="36.1")                                                             # the top of a band is in it
        self.assertEqual(self.conn.execute("SELECT score FROM mews_readings WHERE id = ?", (edge,)).fetchone()[0], 1)
        self.assertTrue(MW.for_patient(self.conn, self.clinic, 1, now=day())["own_chart"])
        rows = {r[0]: tuple(r[1:]) for r in self.conn.execute("SELECT id, chart, score, parts FROM mews_readings")}
        self.assertEqual(rows[before], ("", 0, "resp_rate:0,spo2:0,temp_tenths:0,pulse:0,systolic:0,diastolic:0"))
        self.assertEqual(rows[on], ("clinic", 1, "resp_rate:0,spo2:0,temp_tenths:1,pulse:0,systolic:0,diastolic:0"))
        self.assertEqual(rows[hi], ("clinic", 6, "resp_rate:2,spo2:0,temp_tenths:2,pulse:2,systolic:0,diastolic:0"))
        self.use(False)
        MW.remove_chart_band(self.conn, self.clinic, self.user("mgr"), MW.chart_bands(self.conn, self.clinic["id"])["temp_tenths"][1]["id"])
        self.conn.commit()
        shown = {r["id"]: r for r in MW.for_patient(self.conn, self.clinic, 1, now=day())["rows"]}
        self.assertEqual((shown[on]["score"], shown[on]["parts"]["temp_tenths"], shown[on]["chart"]), (1, 1, "clinic"))   # kept as scored
        self.assertEqual(MW.for_patient(self.conn, self.clinic, 1, now=day())["own_chart"], False)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM mews_readings WHERE chart = ''").fetchone()[0], 1)

    def test_pulse_bands_after_birth_on_the_chart(self):
        self.born(ago=2)
        self.fill()
        self.use()
        early = self.reading(pulse=60, at=iso(-2) + " 07:00")                                          # pregnancy pulse bands: 2
        late = self.reading(pulse=60)                                                                  # after-birth bands: 0
        self.assertEqual(self.conn.execute("SELECT score FROM mews_readings WHERE id = ?", (early,)).fetchone()[0], 2)
        self.assertEqual(self.conn.execute("SELECT score FROM mews_readings WHERE id = ?", (late,)).fetchone()[0], 0)

    def test_the_database(self):
        c = self.conn
        for sql in ("INSERT INTO mews_chart_bands(clinic_id, measure, low, high, points) VALUES (1, 'pulse', 1, 2, 1)",
                    "INSERT INTO mews_chart_bands(clinic_id, measure, low, high, points) VALUES (1, 'spo2', NULL, NULL, 1)",
                    "INSERT INTO mews_chart_bands(clinic_id, measure, low, high, points) VALUES (1, 'spo2', 9, 8, 1)",
                    "INSERT INTO mews_chart_bands(clinic_id, measure, low, high, points) VALUES (1, 'spo2', 8, 9, 3)",
                    "INSERT INTO mews_chart_settings(clinic_id, own_chart) VALUES (1, 2)"):
            with self.assertRaises(Exception, msg=sql):
                c.execute(sql)
            c.rollback()
        self.book(weeks=30)
        r = self.reading()
        with self.assertRaises(Exception):
            c.execute("UPDATE mews_readings SET chart = 'other' WHERE id = ?", (r,))
        c.rollback()
        for col in (("mews_readings", "chart", "TEXT NOT NULL DEFAULT ''"), ("mews_readings", "parts", "TEXT NOT NULL DEFAULT ''")):
            self.assertIn(col, DB.COLUMN_UPGRADES)


class Pages(Base):
    def page(self, c, url):
        resp = c.get(url)
        self.assertEqual(resp.status_code, 200, url)
        return resp.get_data(as_text=True)

    def test_the_chart_page(self):
        mgr, dent, desk = self.login("mgr"), self.login("dent"), self.login("desk")
        self.assertNotEqual(desk.get("/antenatal/mews/chart").status_code, 200)
        page = self.page(dent, "/antenatal/mews/chart")
        self.assertIn("The built-in bands (BMJ Medicine, 2024) are in use", page)
        self.assertNotIn("Add the band", page)                                                         # only a manager changes it
        self.assertNotEqual(self.post(dent, "/antenatal/mews/chart/band", {"measure": "spo2", "low": "", "high": "92", "points": "2"}).status_code, 302)
        self.post(mgr, "/antenatal/mews/chart/band", {"measure": "temp_tenths", "low": "", "high": "35.6", "points": "2"})
        self.post(mgr, "/antenatal/mews/chart/band", {"measure": "temp_tenths", "low": "35.7", "high": "36.1", "points": "1"})
        page = self.page(mgr, "/antenatal/mews/chart")
        self.assertIn("35.6", page)
        self.assertIn("36.1", page)
        r = self.post(mgr, "/antenatal/mews/chart/band", {"measure": "temp_tenths", "low": "36.0", "high": "", "points": "9"}, follow_redirects=True)
        self.assertIn("Pick 1 or 2 points.", r.get_data(as_text=True))
        r = self.post(mgr, "/antenatal/mews/chart/use", {"on": "1"}, follow_redirects=True)
        self.assertIn("Every reading needs at least one band", r.get_data(as_text=True))
        self.fill(skip=("temp_tenths",))
        r = self.post(mgr, "/antenatal/mews/chart/use", {"on": "1"}, follow_redirects=True)
        self.assertIn("The clinic&#39;s chart is in use.", r.get_data(as_text=True))
        bid = MW.chart_bands(self.conn, self.clinic["id"])["temp_tenths"][0]["id"]
        self.post(mgr, f"/antenatal/mews/chart/band/{bid}/remove", {})
        self.assertEqual(len(MW.chart_bands(self.conn, self.clinic["id"])["temp_tenths"]), 1)
        self.assertIn('href="/antenatal/mews/chart"', self.page(dent, "/antenatal/mews/2"))
        self.assertIn("on this clinic&#39;s own chart", self.page(dent, "/antenatal/mews/2"))
        self.post(mgr, "/antenatal/mews/chart/use", {"on": "0"})
        self.assertNotIn("on this clinic&#39;s own chart", self.page(dent, "/antenatal/mews/2"))
