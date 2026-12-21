"""v0.224: charging a bed stay over a rate change, as a setting. Off (the rule since 0.132): the whole stay at the rate on the day it
ended. On: each night at the rate in force that evening, kept as one line per rate on one piece of work. All data here is made up."""
import datetime

from tests.test_v81 import Service
from dental_os.services import bedcharges as BC, billing, hospitalbill as HB, money, visits as V, wards as W

D1 = datetime.datetime(2026, 11, 1, 10, 0)


def day(n):
    return (D1.date() + datetime.timedelta(days=n)).isoformat()


def _ready(self):
    Service.setUp(self)
    self.wid = self.ward("Ward A")
    self.b1 = self.bed(self.wid, "B1")
    BC.set_rate(self.conn, self.clinic, 1, self.wid, "100")
    BC.schedule_rate(self.conn, self.clinic, 1, self.wid, "150", day(2))                              # a rise on the third evening
    self.conn.commit()


class Split(Service):
    setUp = _ready

    def user(self, name):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def p(self, text):
        return money.parse_money(text, self.clinic["currency"])

    def finished_stay(self, nights=3, bed=None, pid=1):
        vid = V.arrive(self.conn, self.clinic, 1, pid, "inpatient", now=D1)
        W.assign(self.conn, self.clinic, 1, vid, bed or self.b1, now=D1)
        end = D1 + datetime.timedelta(days=nights, hours=-1)
        W.release(self.conn, self.clinic, 1, vid, now=end)
        self.conn.commit()
        return self.conn.execute("SELECT id FROM bed_stays WHERE visit_id = ?", (vid,)).fetchone()[0]

    def lines(self, proc):
        return [(r["days"], r["rate_p"], r["amount_p"]) for r in self.conn.execute(
            "SELECT * FROM bed_stay_charges WHERE procedure_id = ? ORDER BY id", (proc,))]

    def test_off_the_whole_stay_at_the_last_days_rate(self):
        self.assertFalse(BC.split_on(self.conn, 1))
        sid = self.finished_stay(3)
        self.assertEqual(BC.parts(self.conn, 1, self.b1, self.wid, f"{day(0)} 10:00", f"{day(3)} 09:00"), [(3, self.p("150"))])
        proc = BC.charge(self.conn, self.clinic, 1, sid)
        self.assertEqual(self.lines(proc), [(3, self.p("150"), self.p("450"))])

    def test_on_each_night_at_its_rate(self):
        BC.set_split(self.conn, self.clinic, self.user("mgr"), True)
        sid = self.finished_stay(3)                                                                       # nights of day 0, 1 and 2
        u = BC.unbilled(self.conn, self.clinic, 1)[0]
        self.assertEqual((u["days"], u["amount_p"], u["rate_p"]), (3, self.p("350"), None))
        self.assertEqual(u["parts"], [{"days": 2, "rate_p": self.p("100")}, {"days": 1, "rate_p": self.p("150")}])
        proc = BC.charge(self.conn, self.clinic, 1, sid)
        self.conn.commit()
        self.assertEqual(self.lines(proc), [(2, self.p("100"), self.p("200")), (1, self.p("150"), self.p("150"))])
        self.assertEqual(self.conn.execute("SELECT fee_p FROM procedures WHERE id = ?", (proc,)).fetchone()[0], self.p("350"))
        self.assertEqual(billing.totals(self.conn, 1, 1)["balance"], self.p("350"))
        with self.assertRaises(BC.BedChargeError):
            BC.charge(self.conn, self.clinic, 1, sid)                                                    # not twice
        self.conn.rollback()
        self.assertEqual(BC.unbilled(self.conn, self.clinic, 1), [])
        first = self.conn.execute("SELECT MIN(id) FROM bed_stay_charges").fetchone()[0]
        BC.void_charge(self.conn, self.clinic, 1, first, "Wrong ward")                                   # voiding one line voids the work
        self.conn.commit()
        self.assertEqual([c["live"] for c in BC.charges(self.conn, self.clinic, 1)], [0, 0])
        self.assertEqual(billing.totals(self.conn, 1, 1)["balance"], 0)
        self.assertEqual(len(BC.unbilled(self.conn, self.clinic, 1)), 1)

    def test_one_rate_all_through_is_one_line(self):
        BC.set_split(self.conn, self.clinic, self.user("mgr"), True)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=D1 + datetime.timedelta(days=5))
        W.assign(self.conn, self.clinic, 1, vid, self.b1, now=D1 + datetime.timedelta(days=5))
        W.release(self.conn, self.clinic, 1, vid, now=D1 + datetime.timedelta(days=7))
        sid = self.conn.execute("SELECT id FROM bed_stays WHERE visit_id = ?", (vid,)).fetchone()[0]
        u = BC.unbilled(self.conn, self.clinic, 1)[0]
        self.assertEqual((u["days"], u["rate_p"], u["amount_p"], u["parts"]), (2, self.p("150"), self.p("300"), []))
        self.assertEqual(self.lines(BC.charge(self.conn, self.clinic, 1, sid)), [(2, self.p("150"), self.p("300"))])

    def test_a_stay_of_no_night_and_a_bed_with_its_own_rate(self):
        BC.set_split(self.conn, self.clinic, self.user("mgr"), True)
        self.assertEqual(BC.parts(self.conn, 1, self.b1, self.wid, f"{day(1)} 08:00", f"{day(1)} 17:00"), [(1, self.p("100"))])
        self.assertEqual(BC.parts(self.conn, 1, self.b1, self.wid, f"{day(2)} 08:00", f"{day(2)} 17:00"), [(1, self.p("150"))])
        BC.schedule_bed_rate(self.conn, self.clinic, 1, self.b1, "300", day(1))                         # the bed's own price from day 1
        self.assertEqual(BC.parts(self.conn, 1, self.b1, self.wid, f"{day(0)} 10:00", f"{day(3)} 09:00"),
                         [(1, self.p("100")), (2, self.p("300"))])

    def test_a_free_night_after_a_charged_one_is_refused_as_before(self):
        BC.set_split(self.conn, self.clinic, self.user("mgr"), True)
        BC.schedule_rate(self.conn, self.clinic, 1, self.wid, "0", day(1))                              # a 0 rate counts as no rate, as since 0.132
        self.conn.commit()
        sid = self.finished_stay(3)
        self.assertIsNone(BC.unbilled(self.conn, self.clinic, 1)[0]["amount_p"])
        with self.assertRaises(BC.BedChargeError):
            BC.charge(self.conn, self.clinic, 1, sid)
        self.conn.rollback()
        self.assertEqual(self.count("bed_stay_charges"), 0)

    def test_a_night_with_no_rate_cannot_be_charged(self):
        BC.set_split(self.conn, self.clinic, self.user("mgr"), True)
        other = W.add_ward(self.conn, self.clinic, 1, "Ward B", "general")
        bed = W.add_bed(self.conn, self.clinic, 1, other, "X1")
        BC.schedule_rate(self.conn, self.clinic, 1, other, "200", day(1))                              # nothing before day 1
        self.conn.commit()
        sid = self.finished_stay(3, bed=bed)
        self.assertIsNone(BC.unbilled(self.conn, self.clinic, 1)[0]["amount_p"])
        with self.assertRaises(BC.BedChargeError) as cm:
            BC.charge(self.conn, self.clinic, 1, sid)
        self.assertIn("no daily rate", str(cm.exception))
        self.conn.rollback()
        self.assertEqual(self.count("bed_stay_charges"), 0)

    def test_the_setting(self):
        for name in ("dent", "desk"):
            with self.assertRaises(BC.BedChargeError):
                BC.set_split(self.conn, self.clinic, self.user(name), True)
            self.conn.rollback()
        with self.assertRaises(BC.BedChargeError):
            BC.set_split(self.conn, self.clinic, None, True)
        with self.assertRaises(BC.BedChargeError):
            BC.set_split(self.conn, self.clinic, self.user("mgr"), "on")
        self.conn.rollback()
        BC.set_split(self.conn, self.clinic, self.user("mgr"), True)
        self.assertTrue(BC.split_on(self.conn, 1))
        self.assertFalse(BC.split_on(self.conn, 2))
        BC.set_split(self.conn, self.clinic, self.user("mgr"), False)
        self.assertFalse(BC.split_on(self.conn, 1))
        self.assertEqual(self.count("bed_charge_settings"), 1)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'bed.charge_rule' ORDER BY id")],
                         ["split", "whole"])

    def test_charging_what_is_clear_reports_the_whole_amount(self):
        BC.set_split(self.conn, self.clinic, self.user("mgr"), True)
        self.conn.commit()
        self.finished_stay(3)
        out = HB.charge_clear(self.conn, self.clinic, 1, keep=False, limit=10)
        self.assertEqual([(x["kind"], x["amount_p"]) for x in out["charged"]], [("stay", self.p("350"))])


class Pages(Service):
    setUp = _ready

    def test_the_setup_and_the_charges_page(self):
        mgr = self.login("mgr")
        self.assertIn("Charging a stay over a rate change", self.page(mgr, "/wards/setup"))
        self.assertEqual(self.post(self.login("dent"), "/wards/setup/bed-charges", {"split": "on"}).status_code, 403)
        r = self.post(mgr, "/wards/setup/bed-charges", {"split": "on"}, follow_redirects=True)
        self.assertIn("A stay over a rate change is now charged night by night.", r.get_data(as_text=True))
        Split.finished_stay(self, 3)
        page = self.page(mgr, "/wards/charges/1")
        self.assertIn("2 at", page)
        self.assertIn("1 at", page)
        r = self.post(mgr, "/wards/setup/bed-charges", {}, follow_redirects=True)
        self.assertIn("A stay is now charged at the rate on the day it ended.", r.get_data(as_text=True))
        self.assertFalse(BC.split_on(self.conn, 1))
