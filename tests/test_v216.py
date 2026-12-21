"""v0.216: births on the month's hospital figures and in its spreadsheet: deliveries, babies born alive and stillborn, caesareans, blood loss of
500 ml or more, low birth weight and a low five-minute Apgar score, each the number the births report (0.116) gives for the month. All data here
is made up."""
import csv
import io

from tests.test_v119 import Svc as Base
from tests.test_v115 import day
from tests.test_v116 import baby
from dental_os.services import hospitalmonth as HM, maternity as M


class Births(Base):
    def test_from_the_births_report(self):
        self.born(ago=2)                                                                            # one live baby, 300 ml
        self.book(weeks=39, pid=2, at=-1)
        self.deliver(at="2026-12-07 09:00", pid=2, mode="caesarean_emergency", loss=800,
                     babies=[baby(weight_g=2100), baby(outcome="stillbirth", apgar1=None, apgar5=None, weight_g=1900)])
        f = HM.figures(self.conn, self.clinic, "2026-12", now=day())
        self.assertEqual(f["births"], M.births_report(self.conn, self.clinic, "2026-12-01", "2026-12-31"))
        n = f["births"]
        self.assertEqual((n["deliveries"], n["babies"], n["live"], n["stillbirths"], n["caesareans"], n["pph"], n["low_weight"]), (2, 3, 2, 1, 1, 1, 2))
        got = {(r[1], r[2]): r[3] for r in csv.reader(io.StringIO(HM.as_csv(f)))}
        for key, value in (("deliveries", "2"), ("babies", "3"), ("live_births", "2"), ("stillbirths", "1"), ("caesareans", "1"),
                           ("caesarean_percent", "50.0"), ("blood_loss_500ml_or_more", "1"), ("low_birth_weight", "2"),
                           ("low_apgar_5_minutes", str(n["low_apgar"]))):
            self.assertEqual(got[("births", key)], value, key)
        self.assertEqual(HM.figures(self.conn, self.clinic, "2026-11", now=day())["births"]["deliveries"], 0)
        self.assertEqual(HM.figures(self.conn, self.other, "2026-12", now=day())["births"]["deliveries"], 0)
        empty = {(r[1], r[2]): r[3] for r in csv.reader(io.StringIO(HM.as_csv(HM.figures(self.conn, self.clinic, "2026-11", now=day()))))}
        self.assertEqual(empty[("births", "caesarean_percent")], "")

    def test_the_page(self):
        self.born(ago=2)
        page = self.login("dent").get("/hospital/month?month=2026-12").get_data(as_text=True)
        self.assertIn("1 deliveries, 1 babies born alive and 0 stillborn. Caesareans: 0 (0.0%).", page)
        self.assertIn("Blood loss of 500 ml or more: 0. Low birth weight: 0. Five-minute Apgar below 7: 0.", page)
        self.assertIn('href="/antenatal/births?start=2026-12-01&amp;end=2026-12-31"', page)
        self.assertIn('href="/antenatal/summary?start=2026-12-01&amp;end=2026-12-31"', page)
