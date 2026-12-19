"""v0.127: the TB treatment card: doses taken by day and how, doses in the last 28 days, and a mark when 2 months pass with no dose.
All data here is made up."""
import datetime

from tests.test_v126 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import merge, privacy, tb as TB


class Svc(Base):
    def dose(self, case, how="staff", on=None, user="dent"):
        d = TB.record_dose(self.conn, self.clinic, self.user(user), case, how, given_on=on, now=day())
        self.conn.commit()
        return d

    def card(self, pid=1):
        return TB.for_patient(self.conn, self.clinic, pid, now=day())["cases"][0]["card"]


class Doses(Svc):
    def test_a_dose_is_stored_and_logged(self):
        c = self.case(start=iso(-10))
        d = self.dose(c, "supporter", on=iso(-1))
        r = self.conn.execute("SELECT * FROM tb_doses WHERE id = ?", (d,)).fetchone()
        self.assertEqual((r["case_id"], r["given_on"], r["how"], r["recorded_by"]), (c, iso(-1), "supporter", self.user()["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tb.dose'").fetchone()[0], "supporter")
        self.dose(c)
        self.assertEqual(self.conn.execute("SELECT given_on FROM tb_doses ORDER BY id DESC").fetchone()[0], iso(0))

    def test_bad_doses_are_refused(self):
        c = self.case(start=iso(-10))
        self.dose(c, on=iso(-10))
        for kw, words in (({"on": iso(1)}, "future"), ({"on": iso(-11)}, "before treatment"), ({"how": "phone"}, "how the dose"),
                          ({"on": iso(-10)}, "already recorded")):
            a = {"how": "staff", "on": None}
            a.update(kw)
            self.assertIn(words, self.refused(TB.record_dose, self.conn, self.clinic, self.user(), c, a["how"], given_on=a["on"], now=day()))
        self.assertIn("not found", self.refused(TB.record_dose, self.conn, self.clinic, self.user(), 9999, "staff", now=day()))
        self.close(c, "died")
        self.assertIn("has an outcome", self.refused(TB.record_dose, self.conn, self.clinic, self.user(), c, "staff", now=day()))

    def test_strike_a_dose(self):
        c = self.case(start=iso(-10), user="asst")
        d = self.dose(c, on=iso(-2), user="asst")
        self.assertIn("Only the person", self.refused(TB.strike_dose, self.conn, self.clinic, self.user("desk"), d, "duplicate", now=day()))
        self.assertIn("Pick why", self.refused(TB.strike_dose, self.conn, self.clinic, self.user("asst"), d, "x", now=day()))
        TB.strike_dose(self.conn, self.clinic, self.user("asst"), d, "duplicate", now=day())
        self.conn.commit()
        self.assertIn("not found", self.refused(TB.strike_dose, self.conn, self.clinic, self.user("asst"), d, "duplicate", now=day()))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tb.dose_strike'").fetchone()[0], "duplicate")
        self.dose(c, on=iso(-2))                                     # the day is free again
        e = self.conn.execute("SELECT MAX(id) FROM tb_doses").fetchone()[0]
        self.close(c, "died")
        self.assertIn("has an outcome", self.refused(TB.strike_dose, self.conn, self.clinic, self.user(), e, "duplicate", now=day()))


class Today(Svc):
    def test_record_today_for_several(self):
        a = self.case(pid=1, start=iso(-10))
        b = self.case(pid=2, start=iso(-10))
        self.dose(b)
        self.assertEqual(TB.record_today(self.conn, self.clinic, self.user(), [a, b, a], "video", now=day()), 1)
        self.conn.commit()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT case_id, given_on, how FROM tb_doses ORDER BY id")],
                         [(b, iso(0), "staff"), (a, iso(0), "video")])
        self.assertEqual(TB.record_today(self.conn, self.clinic, self.user(), [a, b], now=day()), 0)
        self.assertIn("Tick at least one", self.refused(TB.record_today, self.conn, self.clinic, self.user(), [], now=day()))
        self.assertIn("how the dose", self.refused(TB.record_today, self.conn, self.clinic, self.user(), [a], "phone", now=day()))
        c = self.case(pid=1 if False else 2, start=iso(-1)) if False else None
        self.close(a, "died")
        d = self.case(pid=1, start=iso(-1))
        self.assertIn("has an outcome", self.refused(TB.record_today, self.conn, self.clinic, self.user(), [d, a], now=day()))
        self.assertIn("not found", self.refused(TB.record_today, self.conn, self.clinic, self.user(), [9999], now=day()))
        del c


class Card(Svc):
    def test_the_card_and_the_28_days(self):
        c = self.case(start=iso(-60))
        self.dose(c, on=iso(-28))                                    # just outside the 28 days
        self.dose(c, "self", on=iso(-27))
        self.dose(c, "video", on=iso(-3))
        x = self.dose(c, on=iso(-1))
        TB.strike_dose(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.conn.commit()
        k = self.card()
        self.assertEqual((k["last"], k["days_since"], k["in_28"], k["seen_28"], k["possibly_lost"], len(k["doses"])), (iso(-3), 3, 2, 1, False, 4))
        self.assertEqual([d["given_on"] for d in k["doses"]], [iso(-1), iso(-3), iso(-27), iso(-28)])

    def test_possibly_lost_after_two_months(self):
        c = self.case(start="2026-09-30")
        self.assertEqual(self.card()["possibly_lost"], True)          # no dose since the start, more than 2 months ago
        self.dose(c, on="2026-10-08")
        self.assertEqual(self.card()["possibly_lost"], True)          # 2026-12-08 is exactly 2 months on
        self.dose(c, on="2026-10-09")
        self.assertEqual(self.card()["possibly_lost"], False)
        d = self.case(pid=2, start="2026-10-09")
        self.assertEqual(self.card(2)["possibly_lost"], False)
        b = TB.board(self.conn, self.clinic, now=day())
        self.assertEqual((b["possibly_lost"], b["today"]), (0, iso(0)))
        self.close(d, "died", on=iso(0))
        self.assertEqual(self.card(2)["possibly_lost"], False)       # a closed case is not marked
        self.conn.execute("UPDATE tb_doses SET void_reason = 'duplicate', voided_at = ? WHERE given_on = '2026-10-09'", (iso(0),))
        self.conn.commit()
        b = TB.board(self.conn, self.clinic, now=day())
        self.assertEqual((b["possibly_lost"], [r["card"]["last"] for r in b["rows"]]), (1, ["2026-10-08"]))
        e = self.case(pid=2, start="2026-09-01")
        TB.strike_case(self.conn, self.clinic, self.user(), e, "duplicate", now=day())
        self.conn.commit()
        cases = TB.for_patient(self.conn, self.clinic, 2, now=day())["cases"]
        self.assertEqual([k["card"]["possibly_lost"] for k in cases if k["id"] == e], [False])       # a struck case is not marked


class PrivacyMerge(Svc):
    def test_doses_move_with_the_case(self):
        self.assertEqual(privacy.CHILD["tb_doses"], ("case_id", "tb_cases"))
        c = self.case(pid=2)
        self.dose(c)
        self.close(c, "died")
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT c.patient_id FROM tb_doses d JOIN tb_cases c ON c.id = d.case_id").fetchone()[0], 1)

    def test_the_database_refuses_bad_rows(self):
        c = self.case()
        for sql in (f"INSERT INTO tb_doses(clinic_id, case_id, given_on, how) VALUES (1,{c},'x','phone')",
                    f"INSERT INTO tb_doses(clinic_id, case_id, given_on, how, void_reason) VALUES (1,{c},'x','staff','duplicate')"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()
        self.conn.execute(f"INSERT INTO tb_doses(clinic_id, case_id, given_on, how) VALUES (1,{c},'x','staff')")
        with self.assertRaises(Exception):
            self.conn.execute(f"INSERT INTO tb_doses(clinic_id, case_id, given_on, how) VALUES (1,{c},'x','self')")
        self.conn.rollback()


class Pages(Svc):
    def test_card_and_register(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        start = (today - datetime.timedelta(days=10)).isoformat()
        a = TB.register(self.conn, self.clinic, self.user(), 1, start, "pulmonary", True, "new")
        b = TB.register(self.conn, self.clinic, self.user(), 2, start, "pulmonary", True, "new")
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/tb")
        for word in ("Record today", "Doses in the last 28 days", f'value="{a}"'):
            self.assertIn(word, page)
        r = self.post(dent, "/tb/doses", {"case_id": [str(a), str(b), "x"], "how": "staff"}, follow_redirects=True)
        self.assertIn("Today&#39;s dose is recorded.", r.get_data(as_text=True))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM tb_doses").fetchone()[0], 2)
        r = self.post(dent, "/tb/doses", {"case_id": [str(a)], "how": "staff"}, follow_redirects=True)
        self.assertIn("Everyone ticked already has today", r.get_data(as_text=True))
        r = self.post(dent, "/tb/doses", {"how": "staff"}, follow_redirects=True)
        self.assertIn("Tick at least one person.", r.get_data(as_text=True))
        self.post(dent, f"/tb/case/{a}/dose", {"given_on": (today - datetime.timedelta(days=1)).isoformat(), "how": "video"})
        page = self.page(dent, "/tb/patient/1")
        for word in ("Treatment card", "Seen on video", "Doses recorded (2)"):
            self.assertIn(word, page)
        d = self.conn.execute("SELECT id FROM tb_doses WHERE how = 'video'").fetchone()[0]
        self.post(dent, f"/tb/dose/{d}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM tb_doses WHERE id = ?", (d,)).fetchone()[0], "duplicate")
        for url in ("/tb/case/9999/dose", "/tb/dose/9999/strike"):
            self.assertEqual(self.post(dent, url, {"reason": "duplicate", "how": "staff"}).status_code, 404)
        self.assertNotEqual(self.post(self.login("desk"), "/tb/doses", {"case_id": [str(a)], "how": "staff"}).status_code, 302)


class MoreEdges(Svc):
    def test_doses_are_listed_by_day_not_by_when_typed(self):
        c = self.case(start=iso(-30))
        self.dose(c, on=iso(-2))
        self.dose(c, on=iso(-20))
        k = self.card()
        self.assertEqual(([d["given_on"] for d in k["doses"]], k["last"]), ([iso(-2), iso(-20)], iso(-2)))

    def test_a_closed_old_case_is_not_marked(self):
        c = self.case(start="2026-09-01")
        self.close(c, "died", on=iso(0))
        self.assertEqual(self.card()["possibly_lost"], False)
