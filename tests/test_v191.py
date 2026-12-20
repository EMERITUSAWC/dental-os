"""v0.191: surgical site infection checks. After an operation, clinical staff record wound checks (on the ward, at a clinic or by phone),
each with the type of surgical site infection found, as the CDC's NHSN names them (superficial incisional, deep incisional, organ or space)
or none. A manager sets how many days after the operation the clinic follows each case (NHSN uses 30 or 90 days by procedure; no number is
built in). The board lists cases inside that window with no check yet, and the report gives the infection rate by type. All data here is
made up."""
import datetime

from tests.test_v181 import Svc as Base
from tests.test_v87 import mins
from dental_os.services import merge, privacy, ssi as S


def day(n=0):
    return (datetime.date(2026, 12, 8) + datetime.timedelta(days=n)).isoformat()


def later(days=0, minutes=0):
    return mins(0) + datetime.timedelta(days=days, minutes=minutes)


class Svc(Base):
    def srefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("ssi_checks", "ssi_settings", "audit_log")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        if fn is not S.report:
            kw.setdefault("now", later(1))
        with self.assertRaises(S.WoundError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)

    def check(self, cid, on=None, how="clinic", kind="none", user="asst", now=None):
        c = S.check(self.conn, self.clinic, self.user(user), cid, on or day(1), how, kind, now=now or later(1))
        self.conn.commit()
        return c

    def days(self, n="30"):
        S.set_follow_days(self.conn, self.clinic, self.user("mgr"), n, now=later())
        self.conn.commit()


class Checking(Svc):
    def test_a_wound_check_after_the_operation(self):
        self.assertEqual(set(S.TYPES), {"none", "superficial", "deep", "organ_space"})
        booked = self.book()
        self.conn.commit()
        cid = self.out(start=200)                                                   # out at 14:10 on 8 December
        self.assertIn("clinical", self.srefused(S.check, self.user("desk"), cid, day(1), "clinic", "none"))
        for bad in (9999, "1", True):
            self.assertIn("case was not found", self.srefused(S.check, self.user("asst"), bad, day(1), "clinic", "none"))
        self.assertIn("has left the theatre", self.srefused(S.check, self.user("asst"), booked, day(1), "clinic", "none"))
        self.assertIn("2026-12-31", self.srefused(S.check, self.user("asst"), cid, "9 Dec", "clinic", "none"))
        self.assertIn("before the operation", self.srefused(S.check, self.user("asst"), cid, day(-1), "clinic", "none"))
        self.assertIn("future", self.srefused(S.check, self.user("asst"), cid, day(2), "clinic", "none"))
        self.assertIn("how the wound was seen", self.srefused(S.check, self.user("asst"), cid, day(1), "email", "none"))
        self.assertIn("type of infection", self.srefused(S.check, self.user("asst"), cid, day(1), "clinic", "mild"))
        k = self.check(cid, day(0), "ward", "superficial")
        r = S.get(self.conn, 1, k)
        self.assertEqual((r["case_id"], r["patient_id"], r["checked_on"], r["how"], r["ssi_type"], r["recorded_by"]),
                         (cid, 1, day(0), "ward", "superficial", self.user("asst")["id"]))
        self.assertIsNone(S.get(self.conn, 2, k))
        self.assertEqual([x["ssi_type"] for x in S.for_case(self.conn, 1, cid)], ["superficial"])

    def test_a_mistaken_check_is_struck_out_by_a_dentist_or_manager(self):
        cid = self.out()
        k = self.check(cid)
        self.assertIn("dentist or a manager", self.srefused(S.strike, self.user("asst"), k, "entered_in_error"))
        self.assertIn("reason", self.srefused(S.strike, self.user("dent"), k, "oops"))
        S.strike(self.conn, self.clinic, self.user("dent"), k, "wrong_case", now=later(1))
        self.conn.commit()
        self.assertEqual(S.get(self.conn, 1, k)["void_reason"], "wrong_case")
        self.assertIn("already struck out", self.srefused(S.strike, self.user("dent"), k, "entered_in_error"))
        self.assertEqual(S.for_case(self.conn, 1, cid)[0]["void_reason"], "wrong_case")

    def test_the_audit_trail_carries_no_typed_words(self):
        cid = self.out()
        self.check(cid, kind="deep")
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'ssi.%' ORDER BY id").fetchall()
        self.assertEqual([(r["action"], r["detail"]) for r in rows], [("ssi.check", "clinic/deep")])


class FollowUp(Svc):
    def test_a_manager_sets_the_follow_up_days(self):
        self.assertIn("manager", self.srefused(S.set_follow_days, self.user("dent"), "30"))
        for bad in ("0", "91", "x", " 3 0", "1.5"):
            self.assertIn("1 to 90", self.srefused(S.set_follow_days, self.user("mgr"), bad))
        self.assertIsNone(S.follow_days(self.conn, 1))
        self.days(" 30 ")
        self.days("90")
        self.assertEqual(S.follow_days(self.conn, 1), 90)
        self.assertIsNone(S.follow_days(self.conn, 2))
        self.days("")
        self.assertIsNone(S.follow_days(self.conn, 1))

    def test_the_board_lists_cases_in_the_window_with_no_check(self):
        a = self.out(start=60)
        b = self.out(pid=2, start=200)
        self.assertEqual(S.board(self.conn, self.clinic, now=later(1)), {"days": None, "due": [], "infections": []})
        self.days("30")
        out = S.board(self.conn, self.clinic, now=later(1))
        self.assertEqual([(r["id"], r["day"]) for r in out["due"]], [(a, 2), (b, 2)])       # the day of the operation is day 1
        self.check(a, kind="organ_space")
        out = S.board(self.conn, self.clinic, now=later(1))
        self.assertEqual([r["id"] for r in out["due"]], [b])
        self.assertEqual([(r["case_id"], r["ssi_type"]) for r in out["infections"]], [(a, "organ_space")])
        self.assertEqual(S.board(self.conn, self.clinic, now=later(29))["due"][0]["day"], 30)
        self.assertEqual(S.board(self.conn, self.clinic, now=later(30))["due"], [])                   # day 31 is past the window
        self.assertEqual(S.board(self.conn, self.other, now=later(1))["due"], [])


class Report(Svc):
    def test_the_infection_rate_by_type(self):
        a = self.out(start=60)
        b = self.out(pid=2, start=200)
        third = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Esi', 'Made-up', '+233201112299')").lastrowid
        self.conn.commit()
        c = self.out(pid=third, start=400)
        self.check(a, kind="superficial")
        self.check(a, kind="deep")                                                  # the worst type found counts for the case
        self.check(b, kind="none")
        gone = self.check(c, kind="organ_space")
        S.strike(self.conn, self.clinic, self.user("dent"), gone, "entered_in_error", now=later(1))
        self.conn.commit()
        out = S.report(self.conn, self.clinic, day(-7), day(7))
        self.assertEqual((out["cases"], out["checked"], out["infections"], out["rate"]), (3, 2, 1, 33.3))
        self.assertEqual(out["by_type"], {"deep": 1})
        self.assertEqual(S.report(self.conn, self.clinic, day(1), day(7))["cases"], 0)
        self.assertIsNone(S.report(self.conn, self.clinic, day(1), day(7))["rate"])
        self.assertIn("2026-12-31", self.srefused(S.report, day(-7), "soon"))
        self.assertIn("comes after", self.srefused(S.report, day(7), day(-7)))
        self.assertIn("one year", self.srefused(S.report, "2025-01-01", "2026-12-31"))
        self.assertEqual(S.report(self.conn, self.other, day(-7), day(7))["cases"], 0)


class Data(Svc):
    def test_checks_are_patient_data_and_the_database_keeps_the_rules(self):
        self.assertIn("ssi_checks", privacy.DIRECT)
        cid = self.out()
        self.check(cid)
        for sql in ("UPDATE ssi_checks SET ssi_type = 'mild'", "UPDATE ssi_checks SET how = 'email'"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_checks_move_with_a_merge(self):
        cid = self.out(pid=2)
        k = self.check(cid)
        merge.merge(self.conn, self.clinic, 1, 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(S.get(self.conn, 1, k)["patient_id"], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        cid = self.out()
        today = now_local(self.clinic["timezone"]).date().isoformat()
        cols = ("patient_in_at", "signed_in_at", "time_out_at", "started_at", "ended_at", "signed_out_at", "patient_out_at")
        self.conn.execute("UPDATE theatre_cases SET " + ", ".join(f"{c} = ? || substr({c}, 11)" for c in cols) + " WHERE id = ?",
                          (*[today] * len(cols), cid))                    # the operation moved to today, so the page's clock finds it
        self.conn.commit()
        asst, mgr, desk = self.login("asst"), self.login("mgr"), self.login("desk")
        self.assertNotEqual(desk.get("/theatre/ssi").status_code, 200)
        self.post(mgr, "/theatre/ssi/days", {"days": "21"})
        self.assertEqual(S.follow_days(self.conn, 1), 21)
        self.assertIn("Appendicectomy", self.page(asst, "/theatre/ssi"))
        self.assertIn("Superficial incisional", self.page(asst, f"/theatre/case/{cid}/wound"))
        self.post(asst, f"/theatre/case/{cid}/wound", {"checked_on": today, "how": "phone", "ssi_type": "superficial"})
        k = self.conn.execute("SELECT * FROM ssi_checks").fetchone()
        self.assertEqual((k["how"], k["ssi_type"]), ("phone", "superficial"))
        out = self.post(asst, f"/theatre/case/{cid}/wound", {"checked_on": "soon", "how": "phone", "ssi_type": "none"},
                        follow_redirects=True).get_data(as_text=True)
        self.assertIn("2026-12-31", out)
        self.assertIn("Infection rate", self.page(asst, "/theatre/ssi?start=2026-01-01&end=2026-12-31"))
        self.post(mgr, f"/theatre/ssi/check/{k['id']}/strike", {"reason": "entered_in_error"})
        self.assertEqual(S.get(self.conn, 1, k["id"])["void_reason"], "entered_in_error")
        self.assertEqual(asst.get("/theatre/case/9999/wound").status_code, 404)
        self.assertIn('href="/theatre/ssi"', self.page(asst, "/theatre"))


class Edges(Svc):
    def test_odd_cases_dates_and_the_worst_type(self):
        a = self.out()
        b = self.out(pid=2, start=200)
        self.assertIn("2026-12-31", self.srefused(S.check, self.user("asst"), a, "2026-12-9", "clinic", "none"))
        third = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Esi', 'Made-up', '+233201112299')").lastrowid
        self.conn.commit()
        ended = self.in_room(third, self.t2, 300, self.second)
        self.run_to(ended, "end", base=290, skip=1)                                # operated, but not yet out of the theatre
        self.conn.commit()
        self.assertIn("has left the theatre", self.srefused(S.check, self.user("asst"), ended, day(0), "clinic", "none"))
        self.check(a, kind="deep")
        self.check(a, kind="superficial")
        out = S.report(self.conn, self.clinic, day(-7), day(7))
        self.assertEqual((out["cases"], out["by_type"]), (2, {"deep": 1}))       # two cases out; the one still in theatre is not counted
        self.check(b, kind="none")
        self.days("30")
        board = S.board(self.conn, self.clinic, now=later(1))
        self.assertEqual([(r["case_id"], r["ssi_type"]) for r in board["infections"]], [(a, "deep")])
        self.conn.execute("UPDATE theatre_cases SET clinic_id = 2 WHERE id = ?", (b,))
        self.conn.commit()
        self.assertIn("case was not found", self.srefused(S.check, self.user("asst"), b, day(1), "clinic", "none"))
