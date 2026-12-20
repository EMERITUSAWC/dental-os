"""v0.161: charts of nursing readings over 24 hours, 3 days or 7 days for the stay going on: a line per reading, the NEWS2 score-0 band shaded,
the totals of 5 and 7 marked on the NEWS2 chart, values outside the range drawn at the edge; struck-out sets left out. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import nursing as N, obschart as OC, visits as V

PARTS = {"resp_rate": "resp", "systolic": "systolic", "pulse": "pulse", "temp_tenths": "temperature"}


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1950-01-01' WHERE id IN (1, 2)")
        self.conn.commit()
        self.vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=mins(-3000))
        self.conn.commit()

    def obs(self, at, resp=16, spo2=97, systolic=120, pulse=70, temp="37.0", conscious="alert"):
        oid = N.record_observation(self.conn, self.clinic, self.user("asst"), 1, resp, spo2, systolic, pulse, conscious, temp, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return oid


class Bands(Svc):
    def test_the_shaded_band_is_where_news2_scores_nothing(self):
        normal = {"resp": 16, "spo2": 97, "on_oxygen": False, "systolic": 120, "pulse": 70, "consciousness": "alert", "temp_tenths": 370}
        for key, label, unit, low, high, band, marks in OC.MEASURES:
            if band is None:
                continue
            arg = {"resp_rate": "resp"}.get(key, key)
            part = PARTS.get(key, "spo2")
            for value, zero in ((band[0], True), (band[1], True), (band[0] - 1, False), (band[1] + 1, key == "spo2")):
                if key == "spo2" and value > 100:
                    continue
                score = N.news2(**dict(normal, **{arg: value}))[2][part]
                self.assertEqual(score == 0, zero, (key, value))


class Chart(Svc):
    def test_points_window_and_scale(self):
        self.obs(-1500)
        a = self.obs(-120, resp=20, temp="38.4")
        b = self.obs(-60, resp=26, spo2=91, systolic=95, pulse=115, conscious="voice")
        struck = self.obs(-30, resp=8)
        N.strike_observation(self.conn, self.clinic, self.user("mgr"), struck, "wrong_value", now=mins(-20))
        self.obs(10)
        self.conn.commit()
        c = OC.chart(self.conn, 1, self.vid, mins(0), 24)
        self.assertEqual((c["hours"], c["start"], c["end"], c["count"]), (24, stamp(mins(-1440)), stamp(mins(0)), 2))
        m = {x["key"]: x for x in c["measures"]}
        self.assertEqual([p["value"] for p in m["resp_rate"]["points"]], ["20", "26"])
        self.assertEqual([p["value"] for p in m["temp_tenths"]["points"]], ["38.4", "37.0"])
        self.assertEqual(m["temp_tenths"]["latest"], "37.0")
        xs = [p["x"] for p in m["pulse"]["points"]]
        self.assertEqual(xs, [round(4 + 592 * (1440 - 120) / 1440, 1), round(4 + 592 * (1440 - 60) / 1440, 1)])
        self.assertEqual(m["resp_rate"]["points"][0]["y"], round(4 + 112 * (40 - 20) / 40, 1))
        self.assertEqual(m["resp_rate"]["line"], " ".join(f"{p['x']},{p['y']}" for p in m["resp_rate"]["points"]))
        self.assertEqual(m["spo2"]["points"][1]["value"], "91")
        news = [p["value"] for p in m["news_score"]["points"]]
        self.assertEqual(news, [str(N.news2(20, 97, False, 120, 70, "alert", 384)[0]), str(N.news2(26, 91, False, 95, 115, "voice", 370)[0])])
        self.assertEqual([k["value"] for k in m["news_score"]["marks"]], [5, 7])
        self.assertEqual(m["news_score"]["band"], None)
        band = m["resp_rate"]["band"]
        self.assertEqual((band["top"], band["height"]), (round(4 + 112 * 20 / 40, 1), round(112 * 8 / 40, 1)))
        self.assertEqual(m["temp_tenths"]["range"], ("34.0", "41.0"))
        self.assertEqual(OC.chart(self.conn, 1, self.vid, mins(0), 72)["count"], 3)
        self.assertEqual(OC.chart(self.conn, 1, self.vid, mins(0), 5)["hours"], 72)
        self.assertEqual(OC.chart(self.conn, 2, self.vid, mins(0), 72)["count"], 0)
        self.assertEqual(OC.chart(self.conn, 1, self.vid, mins(-60), 24)["count"], 3)
        self.assertEqual(OC.chart(self.conn, 1, self.vid, mins(-61), 24)["count"], 2)

    def test_outside_the_range(self):
        self.obs(-30, resp=50, systolic=250, pulse=25, temp="33.5")
        m = {x["key"]: x for x in OC.chart(self.conn, 1, self.vid, mins(0), 24)["measures"]}
        for key, y in (("resp_rate", 4.0), ("systolic", 4.0), ("pulse", 116.0), ("temp_tenths", 116.0)):
            self.assertEqual((m[key]["points"][0]["outside"], m[key]["points"][0]["y"]), (True, y), key)
        self.assertFalse(m["spo2"]["points"][0]["outside"])
        self.assertEqual(m["temp_tenths"]["points"][0]["value"], "33.5")


class Pages(Svc):
    def test_page(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        self.conn.execute("UPDATE visits SET arrived_at = ? WHERE id = ?", (stamp(now.replace(year=now.year - 1)), self.vid))
        self.conn.commit()
        for back, resp in ((90, 18), (30, 24)):
            N.record_observation(self.conn, self.clinic, self.user("asst"), 1, resp, 97, 120, 70, "alert", "37.0",
                                 at=stamp(now - (mins(back) - mins(0))), now=now)
        self.conn.commit()
        asst = self.login("asst")
        page = self.page(asst, "/nursing/patient/1")
        self.assertIn('class="card obs-charts"', page)
        self.assertEqual(page.count("<polyline"), 6)
        self.assertIn("Breathing rate, 2 readings, latest 24", page)
        self.assertIn("<strong>3 days</strong>", page)
        week = self.page(asst, "/nursing/patient/1?hours=168")
        self.assertIn("<strong>7 days</strong>", week)
        self.assertIn("<strong>3 days</strong>", self.page(asst, "/nursing/patient/1?hours=abc"))
        self.assertNotIn("obs-charts", self.page(asst, "/nursing/patient/2"))
        V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=now)
        self.conn.commit()
        self.assertIn("No readings in this time.", self.page(asst, "/nursing/patient/2"))
