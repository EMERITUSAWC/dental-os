"""v0.122: the mother and child summary. Antenatal bookings (early ones too) and contacts, deliveries after four or more contacts, births, postnatal
checks within three days, newborn checks and immunisation doses by vaccine, for any dates up to 366 days. Struck-out records never count."""
import datetime

from tests.test_v120 import Svc as NewbornSvc
from tests.test_v115 import day, iso
from tests.test_v117 import SCHEDULE
from dental_os.services import immunise as I, maternity as M, mchreport as MCH, newborn as NB, postnatal as PN


class Svc(NewbornSvc):
    def report(self, start=-30, end=0, clinic=None):
        return MCH.report(self.conn, clinic or self.clinic, iso(start), iso(end))


class Report(Svc):
    def test_antenatal_figures(self):
        g = self.book(weeks=10, at=-20)                       # booked 20 days ago at 10 weeks
        self.contact(at=-20, on=iso(-20))                     # 10+0: early
        self.contact(at=-5, on=iso(-5))
        k = self.contact(at=-1, on=iso(-1))
        M.strike_contact(self.conn, self.clinic, self.user(), k, "duplicate", now=day())
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 2")
        self.conn.commit()
        self.book(weeks=14, pid=2, at=-3)
        self.contact(pid=2, at=-3, on=iso(-3))                # 14+0: not early
        r = self.report()
        self.assertEqual(r["anc"], {"booked": 2, "early": 1, "early_pct": 50.0, "contacts": 3})
        self.assertEqual(self.report(-2, 0)["anc"]["booked"], 0)
        self.assertEqual(self.report(-20, -20)["anc"]["booked"], 1)
        for k in self.conn.execute("SELECT id FROM anc_contacts WHERE patient_id = 1 AND void_reason = ''").fetchall():
            M.strike_contact(self.conn, self.clinic, self.user(), k[0], "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(self.report()["anc"]["early"], 0)                # struck-out contacts do not make a booking early

    def test_the_early_edge(self):
        self.book(weeks=12, at=0)
        self.conn.execute("UPDATE pregnancies SET edd = ? WHERE patient_id = 1", (iso(280 - 90),))   # 90 days, 12+6, today
        self.conn.commit()
        self.contact()
        self.assertEqual(self.report()["anc"]["early"], 1)
        self.conn.execute("UPDATE anc_contacts SET gestation_days = 91")
        self.conn.commit()
        self.assertEqual(self.report()["anc"]["early"], 0)

    def test_deliveries_postnatal_and_newborn(self):
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 2")
        self.conn.commit()
        for _ in range(2):                                     # two earlier pregnancies, so pregnancy and delivery numbers differ
            g0 = self.book(weeks=8, pid=2, at=-100)
            M.end(self.conn, self.clinic, self.user(), g0, "miscarriage", ended_on=iso(-99), now=day())
            self.conn.commit()
        self.book(weeks=30, at=-60)
        for n in range(4):
            self.contact(at=-50 + n * 10, on=iso(-50 + n * 10))
        d = self.deliver(at=iso(-4) + " 07:00")
        PN.record(self.conn, self.clinic, self.user(), 1, 120, 80, seen_on=iso(-1), now=day())         # day 3
        PN.record(self.conn, self.clinic, self.user(), 1, 120, 80, now=day())                          # day 4
        bid = self.conn.execute("SELECT id FROM births WHERE delivery_id = ?", (d,)).fetchone()[0]
        baby = self.register(bid)
        NB.record(self.conn, self.clinic, self.user(), baby, feeding="well", now=day())
        NB.record(self.conn, self.clinic, self.user(), baby, feeding="well", seen_on=iso(-1), now=day())
        self.conn.commit()
        r = self.report()
        self.assertEqual((r["births"]["deliveries"], r["four_plus"], r["four_plus_pct"]), (1, 1, 100.0))
        self.assertEqual(r["pnc"], {"within_3_days": 1, "within_3_days_pct": 100.0, "checks": 2})
        self.assertEqual(r["newborn"], {"checks": 2, "babies": 1})
        self.conn.execute("UPDATE postnatal_contacts SET void_reason = 'duplicate', voided_at = '2026-12-08' WHERE day_after_birth = 3")
        self.conn.commit()
        self.assertEqual(self.report()["pnc"]["within_3_days"], 0)
        k = self.conn.execute("SELECT id FROM anc_contacts ORDER BY id LIMIT 1").fetchone()[0]
        M.strike_contact(self.conn, self.clinic, self.user(), k, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(self.report()["four_plus"], 0)

    def test_doses_by_vaccine(self):
        I.import_schedule(self.conn, self.clinic, self.user("mgr"), SCHEDULE, save=True)
        ids = {(d["vaccine"], d["dose_label"]): d["id"] for d in I.doses(self.conn, 1)}
        self.conn.execute("UPDATE patients SET dob = ? WHERE id IN (1, 2)", (iso(-80),))
        self.conn.commit()
        for pid in (1, 2):
            I.record(self.conn, self.clinic, self.user(), pid, ids[("Polio", "dose 1")], now=day())
        x = I.record(self.conn, self.clinic, self.user(), 1, ids[("BCG", "dose 1")], given_on=iso(-40), now=day())
        I.record(self.conn, self.clinic, self.user(), 2, ids[("BCG", "dose 1")], given_on=iso(-31), now=day())
        I.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.conn.commit()
        r = self.report(-40, 0)
        self.assertEqual([(d["vaccine"], d["dose_label"], d["given"]) for d in r["doses"]], [("BCG", "dose 1", 1), ("Polio", "dose 1", 2)])
        self.assertEqual(r["doses_total"], 3)
        self.assertEqual(self.report()["doses_total"], 2)
        self.assertEqual(self.report(clinic=dict(self.other))["doses"], [])

    def test_dates(self):
        r = self.report()
        self.assertEqual((r["start"], r["end"], r["anc"]["early_pct"], r["four_plus_pct"], r["pnc"]["within_3_days_pct"]), (iso(-30), iso(0), None, None, None))
        self.assertEqual(self.report(-365, 0)["start"], iso(-365))
        for a, b in (("2026-12-09", "2026-12-08"), ("2025-12-07", "2026-12-08"), ("8/12/2026", "2026-12-08")):
            with self.assertRaises(M.MaternityError):
                MCH.report(self.conn, self.clinic, a, b)


class Pages(Svc):
    def test_the_page(self):
        dent = self.login("dent")
        page = self.page(dent, "/antenatal/summary")
        for word in ("Mother and child summary", "Pregnancies booked", "No doses were recorded in these dates."):
            self.assertIn(word, page)
        self.assertIn("/antenatal/summary", self.page(dent, "/antenatal"))
        r = self.login("dent").get("/antenatal/summary?start=2026-12-09&end=2026-12-01", follow_redirects=True)
        self.assertIn("The first date comes after the last.", r.get_data(as_text=True))
        self.assertNotEqual(self.login("desk").get("/antenatal/summary").status_code, 200)
