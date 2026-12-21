"""v0.212: the maternity early warning score uses the after-birth pulse bands only from 48 hours after the birth, as the national chart says
("The section pulse (from 48 hours after birth) cut-offs should be used for all women from 48 hours after birth"); before then the pregnancy bands
are used. Each set keeps the pulse bands it was scored on, so a set from before 0.212 keeps its score. All data here is made up."""
from tests.test_v141 import Svc
from tests.test_v115 import day, iso
from dental_os import db as DB
from dental_os.services import mews as MW


class PulseBands(Svc):
    def chart(self, r):
        return tuple(self.conn.execute("SELECT period, pulse_chart, score FROM mews_readings WHERE id = ?", (r,)).fetchone())

    def test_the_first_48_hours_after_birth(self):
        self.born(ago=2)                                                         # born at 06:00 two days before day() (10:00)
        self.assertEqual(self.chart(self.reading(pulse=60, at=iso(-2) + " 07:00")), ("postnatal", "antenatal", 2))   # 1 hour after: pregnancy bands
        self.assertEqual(self.chart(self.reading(pulse=60, at=iso(0) + " 05:59")), ("postnatal", "antenatal", 2))    # 47 hours 59 after
        self.assertEqual(self.chart(self.reading(pulse=60, at=iso(0) + " 06:00")), ("postnatal", "postnatal", 0))    # 48 hours: after-birth bands
        self.assertEqual(self.chart(self.reading(pulse=105)), ("postnatal", "postnatal", 1))
        self.assertEqual(self.chart(self.reading(pulse=105, at=iso(-1) + " 10:00")), ("postnatal", "antenatal", 0))

    def test_in_pregnancy(self):
        self.book(weeks=30)
        self.assertEqual(self.chart(self.reading(pulse=60)), ("antenatal", "antenatal", 2))

    def test_shown_on_the_bands_it_was_scored_on(self):
        self.born(ago=2)
        early = self.reading(pulse=60, at=iso(-2) + " 08:00")
        late = self.reading(pulse=60)
        rows = {r["id"]: r for r in MW.for_patient(self.conn, self.clinic, 1, now=day())["rows"]}
        self.assertEqual((rows[early]["pulse_chart"], rows[early]["parts"]["pulse"]), ("antenatal", 2))
        self.assertEqual((rows[late]["pulse_chart"], rows[late]["parts"]["pulse"]), ("postnatal", 0))
        self.conn.execute("UPDATE mews_readings SET pulse_chart = '', parts = '' WHERE id = ?", (early,))   # a set from before 0.212 (no parts kept before 0.214)
        rows = {r["id"]: r for r in MW.for_patient(self.conn, self.clinic, 1, now=day())["rows"]}
        self.assertEqual((rows[early]["pulse_chart"], rows[early]["parts"]["pulse"]), ("postnatal", 0))

    def test_the_database(self):
        self.born(ago=2)
        r = self.reading()
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE mews_readings SET pulse_chart = 'other' WHERE id = ?", (r,))
        self.conn.rollback()
        self.assertIn(("mews_readings", "pulse_chart", "TEXT NOT NULL DEFAULT ''"), DB.COLUMN_UPGRADES)


class Pages(Svc):
    def page(self, c, url):
        resp = c.get(url)
        self.assertEqual(resp.status_code, 200, url)
        return resp.get_data(as_text=True)

    def test_the_page(self):
        from dental_os.services.timeutil import now_local
        import datetime
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        from dental_os.services import maternity as M
        from tests.test_v116 import baby
        M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=(now.date() - datetime.timedelta(days=275)).isoformat())
        born = now - datetime.timedelta(hours=3)
        M.record_delivery(self.conn, self.clinic, self.user(), 1, "vaginal", 300, [baby()], delivered_at=born.strftime("%Y-%m-%d %H:%M"), now=now)
        self.conn.commit()
        MW.record(self.conn, self.clinic, self.user(), 1, 16, 98, "36.8", 60, 118, 74, now=now)
        self.conn.commit()
        page = self.page(self.login("dent"), "/antenatal/mews/1")
        self.assertIn("the after-birth pulse bands are used only from 48 hours after the birth", page)
        self.assertIn("pregnancy pulse bands", page)
        self.assertIn("Latest score: 2", page)
