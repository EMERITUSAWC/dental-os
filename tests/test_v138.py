"""v0.138: malaria prevention in pregnancy with sulfadoxine-pyrimethamine (IPTp-SP): doses in an ongoing pregnancy from 13 weeks, at least one
month apart, none for a woman on co-trimoxazole, a due mark, and the counts on the Mother and child summary. All data here is made up."""
from tests.test_v115 import Svc as Base, day, iso
from dental_os.services import iptp as IP, maternity as M, mchreport as MCH, privacy


class Svc(Base):
    def give(self, g, on=None, user="dent"):
        d = IP.give(self.conn, self.clinic, self.user(user), g, given_on=on, now=day())
        self.conn.commit()
        return d

    def irefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM iptp_doses ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM pregnancies ORDER BY id")]
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM iptp_doses ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM pregnancies ORDER BY id")], snap)
        return str(cm.exception)

    def status(self):
        return M.for_patient(self.conn, self.clinic, 1, now=day())["current"]["iptp"]


class Give(Svc):
    def test_a_dose_is_stored(self):
        g = self.book(weeks=10, at=-40)                               # booked 40 days ago at 10 weeks; 15+5 today
        d = self.give(g, on=iso(-5))
        r = self.conn.execute("SELECT * FROM iptp_doses WHERE id = ?", (d,)).fetchone()
        self.assertEqual((r["patient_id"], r["pregnancy_id"], r["given_on"], r["gestation_days"]), (1, g, iso(-5), 105))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'iptp.dose'").fetchone()[0], "sp")

    def test_the_rules(self):
        g = self.book(weeks=10, at=-40)                               # day 91 (13 weeks) is iso(-19)
        for on, words in ((iso(1), "future"), (iso(-41), "booked"), (iso(-20), "first trimester"), ("soon", "2026-12-31")):
            self.assertIn(words, self.irefused(IP.give, self.conn, self.clinic, self.user(), g, given_on=on, now=day()))
        self.assertIn("not going on", self.irefused(IP.give, self.conn, self.clinic, self.user(), 9999, now=day()))
        self.give(g, on=iso(-19))                                     # exactly 13 weeks
        self.assertIn("one month apart", self.irefused(IP.give, self.conn, self.clinic, self.user(), g, now=day()))
        self.assertEqual(IP.add_months(day() if not hasattr(day(), "date") else day().date(), 0) is not None, True)

    def test_one_month_apart_both_ways(self):
        g = self.book(weeks=20, at=-120)                              # 37+1 today
        self.give(g, on="2026-10-08")
        self.assertIn("one month apart", self.irefused(IP.give, self.conn, self.clinic, self.user(), g, given_on="2026-11-07", now=day()))
        self.assertIn("one month apart", self.irefused(IP.give, self.conn, self.clinic, self.user(), g, given_on="2026-09-09", now=day()))
        self.give(g, on="2026-11-08")
        self.give(g, on="2026-09-08")                                 # a month before the first, recorded late
        self.assertEqual(self.status()["count"], 3)

    def test_too_late_and_ended_pregnancies(self):
        g = self.book(weeks=41, at=-40)                               # 46+5 today, past 45 weeks
        self.assertIn("45 weeks", self.irefused(IP.give, self.conn, self.clinic, self.user(), g, now=day()))
        M.end(self.conn, self.clinic, self.user(), g, "miscarriage", now=day())
        self.conn.commit()
        self.assertIn("not going on", self.irefused(IP.give, self.conn, self.clinic, self.user(), g, given_on=iso(-30), now=day()))
        self.assertIn("not going on", self.irefused(IP.set_cotrimoxazole, self.conn, self.clinic, self.user(), g, True))

    def test_cotrimoxazole(self):
        g = self.book(weeks=10, at=-40)
        self.assertIn("yes or no", self.irefused(IP.set_cotrimoxazole, self.conn, self.clinic, self.user(), g, 1))
        IP.set_cotrimoxazole(self.conn, self.clinic, self.user(), g, True)
        self.conn.commit()
        self.assertIn("co-trimoxazole", self.irefused(IP.give, self.conn, self.clinic, self.user(), g, now=day()))
        s = self.status()
        self.assertEqual((s["on_cotrimoxazole"], s["due"], s["next_on"]), (True, False, None))
        IP.set_cotrimoxazole(self.conn, self.clinic, self.user(), g, False)
        self.conn.commit()
        self.give(g)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'iptp.cotrimoxazole' ORDER BY id")], ["on", "off"])

    def test_strike(self):
        g = self.book(weeks=10, at=-40)
        d = self.give(g, user="asst")
        self.assertIn("Only the person", self.irefused(IP.strike, self.conn, self.clinic, self.user("desk"), d, "duplicate", now=day()))
        self.assertIn("Pick why", self.irefused(IP.strike, self.conn, self.clinic, self.user("asst"), d, "x", now=day()))
        IP.strike(self.conn, self.clinic, self.user("asst"), d, "duplicate", now=day())
        self.conn.commit()
        self.assertIn("not found", self.irefused(IP.strike, self.conn, self.clinic, self.user(), d, "duplicate", now=day()))
        self.give(g)                                                  # a struck dose does not block the month
        self.assertEqual(self.status()["count"], 1)


class Due(Svc):
    def test_due_and_next(self):
        g = self.book(weeks=10, at=0)                                 # 10 weeks today
        s = self.status()
        self.assertEqual((s["due"], s["next_on"]), (False, iso(21)))
        self.conn.execute("UPDATE pregnancies SET lmp = ?, edd = ? WHERE id = ?", (iso(-91), iso(189), g))
        self.conn.commit()
        self.assertEqual((self.status()["due"], self.status()["next_on"]), (True, iso(0)))
        self.give(g)
        s = self.status()
        self.assertEqual((s["due"], s["next_on"], s["count"]), (False, "2027-01-08", 1))
        b = M.board(self.conn, self.clinic, now=day())
        self.assertEqual(b["iptp_due"], 0)
        self.conn.execute("UPDATE iptp_doses SET given_on = '2026-11-08'")
        self.conn.commit()
        self.assertEqual((self.status()["due"], M.board(self.conn, self.clinic, now=day())["iptp_due"]), (True, 1))


class Summary(Svc):
    def test_counts(self):
        g = self.book(weeks=20, at=-120)
        self.give(g, on="2026-09-08")
        self.give(g, on="2026-10-08")
        self.give(g, on="2026-11-08")
        x = self.give(g, on="2026-12-08")
        IP.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        M.record_delivery(self.conn, self.clinic, self.user(), 1, "vaginal", 200, [{"sex": "female", "outcome": "live", "weight_g": 3100, "apgar1": 8, "apgar5": 9, "resuscitated": False}], now=day())
        self.conn.commit()
        r = MCH.report(self.conn, self.clinic, iso(-120), iso(0))["iptp"]
        self.assertEqual(r, {"given": 3, "by_doses": {"0": 0, "1": 0, "2": 0, "3+": 1}})
        r = MCH.report(self.conn, self.clinic, "2026-10-01", "2026-10-31")["iptp"]
        self.assertEqual(r, {"given": 1, "by_doses": {"0": 0, "1": 0, "2": 0, "3+": 0}})

    def test_privacy(self):
        self.assertIn("iptp_doses", privacy.DIRECT)


class Pages(Svc):
    def test_give_on_the_page(self):
        from dental_os.services.timeutil import now_local
        import datetime
        today = now_local(self.clinic["timezone"]).date()
        g = M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=(today - datetime.timedelta(days=120)).isoformat())
        self.conn.execute("UPDATE pregnancies SET booked_on = ? WHERE id = ?", ((today - datetime.timedelta(days=60)).isoformat(), g))
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/antenatal/patient/1")
        for word in ("Malaria prevention: IPTp-SP", "A dose can be given at this visit", "Record an SP dose"):
            self.assertIn(word, page)
        self.assertIn("SP dose due", self.page(dent, "/antenatal"))
        self.post(dent, f"/antenatal/pregnancy/{g}/iptp", {"given_on": ""})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM iptp_doses").fetchone()[0], 1)
        r = self.post(dent, f"/antenatal/pregnancy/{g}/iptp", {"given_on": ""}, follow_redirects=True)
        self.assertIn("Doses must be at least one month apart.", r.get_data(as_text=True))
        d = self.conn.execute("SELECT id FROM iptp_doses").fetchone()[0]
        self.post(dent, f"/antenatal/iptp/{d}/strike", {"reason": "duplicate"})
        self.post(dent, f"/antenatal/pregnancy/{g}/cotrimoxazole", {"on": "1"})
        self.assertIn("On co-trimoxazole: no SP", self.page(dent, "/antenatal/patient/1"))
        self.assertIn("Malaria prevention in pregnancy (IPTp-SP)", self.page(dent, "/antenatal/summary"))
        for url in ("/antenatal/pregnancy/9999/iptp", "/antenatal/pregnancy/9999/cotrimoxazole", "/antenatal/iptp/9999/strike"):
            self.assertEqual(self.post(dent, url, {"reason": "duplicate"}).status_code, 404)


class Edges(Svc):
    def test_the_45_week_edge(self):
        g = self.book(weeks=20, at=-120)
        self.conn.execute("UPDATE pregnancies SET edd = ? WHERE id = ?", (iso(-36), g))      # 316 days today
        self.conn.commit()
        self.assertIn("45 weeks", self.irefused(IP.give, self.conn, self.clinic, self.user(), g, now=day()))
        self.conn.execute("UPDATE pregnancies SET edd = ? WHERE id = ?", (iso(-35), g))      # 315 days today
        self.conn.commit()
        self.give(g)

    def test_struck_doses_do_not_count_in_the_summary(self):
        g = self.book(weeks=20, at=-120)
        self.give(g, on="2026-09-08")
        self.give(g, on="2026-10-08")
        x = self.give(g, on="2026-11-08")
        IP.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        M.record_delivery(self.conn, self.clinic, self.user(), 1, "vaginal", 200, [{"sex": "female", "outcome": "live", "weight_g": 3100, "apgar1": 8, "apgar5": 9, "resuscitated": False}], now=day())
        self.conn.commit()
        self.assertEqual(MCH.report(self.conn, self.clinic, iso(-120), iso(0))["iptp"]["by_doses"], {"0": 0, "1": 0, "2": 1, "3+": 0})
        past = M.for_patient(self.conn, self.clinic, 1, now=day())["past"][0]["iptp"]
        self.assertEqual((past["due"], past["next_on"], past["count"]), (False, None, 2))
