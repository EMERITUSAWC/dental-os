"""v0.190: hand hygiene observations on the WHO observation form. Clinical staff observe a ward for a session and record each opportunity:
the professional category of the health worker, the WHO moments that apply (1 before touching a patient, 2 before a clean or aseptic
procedure, 3 after body fluid exposure risk, 4 after touching a patient, 5 after touching patient surroundings), and the action (hand rub,
hand wash or missed, with gloves noted only when missed). Compliance is actions times 100 divided by opportunities, as the WHO form counts it.
No person cared for and no health worker is named: this is staff practice data, not patient data. All data here is made up."""
import datetime

from tests.test_v81 import Service as Base, NOW
from dental_os.services import handhygiene as H, privacy, wards as W


def t(minutes=0, days=0):
    return (NOW + datetime.timedelta(days=days, minutes=minutes)).strftime("%Y-%m-%d %H:%M")


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.wid = self.ward()
        self.conn.commit()

    def user(self, name="asst"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def hrefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("hh_sessions", "hh_opportunities", "audit_log")
        snap = [tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        if fn is not H.report:
            kw.setdefault("now", NOW)
        with self.assertRaises(H.HygieneError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def session(self, wid=None, user="asst", at=None, now=NOW):
        s = H.start(self.conn, self.clinic, self.user(user), wid or self.wid, at=at, now=now)
        self.conn.commit()
        return s

    def opp(self, sid, category="nurse_midwife", moments=(1,), action="rub", gloves=False, user="asst", now=NOW):
        o = H.record(self.conn, self.clinic, self.user(user), sid, category, list(moments), action, gloves, now=now)
        self.conn.commit()
        return o


class Sessions(Svc):
    def test_clinical_staff_start_a_session_on_a_ward(self):
        self.assertIn("clinical", self.hrefused(H.start, self.user("desk"), self.wid))
        theirs = W.add_ward(self.conn, self.other, 5, "Their ward", "general")
        self.conn.commit()
        for bad in (theirs, 9999, "1", True):
            self.assertIn("ward was not found", self.hrefused(H.start, self.user(), bad))
        self.assertIn("future", self.hrefused(H.start, self.user(), self.wid, at=t(1)))
        self.assertIn("2026-12-31 14:30", self.hrefused(H.start, self.user(), self.wid, at="2026-12-08 9:00"))
        s = self.session(at=t(-30))
        r = H.get(self.conn, 1, s)
        self.assertEqual((r["ward_id"], r["observed_at"], r["observer_id"], r["closed_at"]), (self.wid, "2026-12-08 09:30", self.user()["id"], None))
        self.assertIsNone(H.get(self.conn, 2, s))
        self.assertEqual(H.sessions(self.conn, 1)[0]["ward"], "Ward A")

    def test_a_session_is_closed_by_its_observer_or_a_manager(self):
        s = self.session()
        self.assertIn("observer or a manager", self.hrefused(H.close, self.user("dent"), s))
        H.close(self.conn, self.clinic, self.user("mgr"), s, now=NOW)
        self.conn.commit()
        self.assertEqual(H.get(self.conn, 1, s)["closed_at"], "2026-12-08 10:00")
        self.assertIn("closed", self.hrefused(H.close, self.user(), s))
        self.assertIn("closed", self.hrefused(H.record, self.user(), s, "doctor", [4], "rub", False))
        t2 = self.session()
        H.close(self.conn, self.clinic, self.user(), t2, now=NOW)
        self.conn.commit()
        self.assertIsNotNone(H.get(self.conn, 1, t2)["closed_at"])


class Recording(Svc):
    def test_an_opportunity_follows_the_who_form(self):
        self.assertEqual(set(H.CATEGORIES), {"nurse_midwife", "auxiliary", "doctor", "other"})
        self.assertEqual(sorted(H.MOMENTS), [1, 2, 3, 4, 5])
        self.assertEqual(set(H.ACTIONS), {"rub", "wash", "missed"})
        s = self.session()
        u = self.user()
        self.assertIn("clinical", self.hrefused(H.record, self.user("desk"), s, "doctor", [1], "rub", False))
        self.assertIn("session was not found", self.hrefused(H.record, u, 9999, "doctor", [1], "rub", False))
        self.assertIn("session was not found", self.hrefused(H.record, u, True, "doctor", [1], "rub", False))
        self.assertIn("category", self.hrefused(H.record, u, s, "porter", [1], "rub", False))
        for bad in ([], [6], [0], ["1"], [1, 1], None, [True]):
            self.assertIn("moments", self.hrefused(H.record, u, s, "doctor", bad, "rub", False))
        self.assertIn("action", self.hrefused(H.record, u, s, "doctor", [1], "spray", False))
        self.assertIn("gloves", self.hrefused(H.record, u, s, "doctor", [1], "rub", True))
        o = self.opp(s, "doctor", (4, 1), "missed", True)
        r = self.conn.execute("SELECT * FROM hh_opportunities WHERE id = ?", (o,)).fetchone()
        self.assertEqual((r["category"], r["moments"], r["action"], r["gloves"], r["recorded_by"]), ("doctor", "1,4", "missed", 1, u["id"]))
        self.assertEqual(len(H.opportunities(self.conn, 1, s)), 1)

    def test_a_mistaken_opportunity_is_struck_out_while_the_session_is_open(self):
        s = self.session()
        o = self.opp(s)
        self.assertIn("not found", self.hrefused(H.strike, self.user(), 9999))
        H.strike(self.conn, self.clinic, self.user(), o, now=NOW)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT void_reason FROM hh_opportunities WHERE id = ?", (o,)).fetchone()[0], "entered_in_error")
        self.assertIn("already struck out", self.hrefused(H.strike, self.user(), o))
        o2 = self.opp(s)
        H.close(self.conn, self.clinic, self.user(), s, now=NOW)
        self.conn.commit()
        self.assertIn("closed", self.hrefused(H.strike, self.user(), o2))

    def test_the_audit_trail_and_privacy(self):
        s = self.session()
        self.opp(s, "auxiliary", (5,), "wash")
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'hh.%' ORDER BY id").fetchall()
        self.assertEqual([(r["action"], r["detail"]) for r in rows], [("hh.session", ""), ("hh.opportunity", "auxiliary/wash")])
        self.assertNotIn("hh_opportunities", privacy.DIRECT)
        self.assertNotIn("hh_sessions", privacy.DIRECT)


class Report(Svc):
    def test_compliance_by_ward_category_and_moment(self):
        s = self.session()
        self.opp(s, "nurse_midwife", (1,), "rub")
        self.opp(s, "nurse_midwife", (4, 5), "wash")
        self.opp(s, "nurse_midwife", (1,), "missed", True)
        self.opp(s, "doctor", (2,), "missed")
        gone = self.opp(s, "doctor", (2,), "rub")
        H.strike(self.conn, self.clinic, self.user(), gone, now=NOW)
        b = self.session(self.ward("Ward B"))
        self.opp(b, "auxiliary", (3,), "rub")
        old = self.session(at=t(0, -40), now=NOW)
        self.opp(old, "doctor", (1,), "missed")
        self.conn.commit()
        out = H.report(self.conn, self.clinic, "2026-12-01", "2026-12-31")
        self.assertEqual((out["opportunities"], out["actions"], out["compliance"], out["sessions"]), (5, 3, 60.0, 2))
        self.assertEqual({r["name"]: (r["opportunities"], r["actions"], r["compliance"]) for r in out["wards"]},
                         {"Ward A": (4, 2, 50.0), "Ward B": (1, 1, 100.0)})
        self.assertEqual({k: (v["opportunities"], v["actions"]) for k, v in out["categories"].items()},
                         {"nurse_midwife": (3, 2), "doctor": (1, 0), "auxiliary": (1, 1)})
        self.assertEqual(out["moments"], {1: (2, 1), 2: (1, 0), 3: (1, 1), 4: (1, 1), 5: (1, 1)})
        self.assertEqual(out["gloves_missed"], 1)
        only_b = H.report(self.conn, self.clinic, "2026-12-01", "2026-12-31", ward_id=[r for r in out["wards"] if r["name"] == "Ward B"][0]["ward_id"])
        self.assertEqual((only_b["opportunities"], only_b["compliance"]), (1, 100.0))
        self.assertIsNone(H.report(self.conn, self.clinic, "2026-12-20", "2026-12-31")["compliance"])
        self.assertEqual(H.report(self.conn, self.clinic, "2026-10-01", "2026-12-31")["opportunities"], 6)
        self.assertIn("2026-12-31", self.hrefused(H.report, "2026-12-01", "soon"))
        self.assertIn("comes after", self.hrefused(H.report, "2026-12-31", "2026-12-01"))
        self.assertIn("one year", self.hrefused(H.report, "2025-01-01", "2026-12-31"))
        self.assertEqual(H.report(self.conn, self.other, "2026-12-01", "2026-12-31")["opportunities"], 0)


class Data(Svc):
    def test_the_database_keeps_the_rules(self):
        s = self.session()
        o = self.opp(s)
        for sql in ("UPDATE hh_opportunities SET gloves = 1", "UPDATE hh_opportunities SET action = 'spray'",
                    "UPDATE hh_opportunities SET category = 'porter'", "UPDATE hh_opportunities SET moments = ''"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertTrue(o)


class Pages(Svc):
    def test_pages(self):
        asst, mgr, desk = self.login("asst"), self.login("mgr"), self.login("desk")
        self.assertNotEqual(desk.get("/hand-hygiene").status_code, 200)
        self.post(asst, "/hand-hygiene", {"ward_id": str(self.wid), "at": ""})
        s = self.conn.execute("SELECT * FROM hh_sessions").fetchone()
        self.assertEqual(s["ward_id"], self.wid)
        page = self.page(asst, f"/hand-hygiene/{s['id']}")
        self.assertIn("Before touching a patient", page)
        self.post(asst, f"/hand-hygiene/{s['id']}", {"category": "doctor", "moment": ["1", "4"], "action": "missed", "gloves": "1"})
        o = self.conn.execute("SELECT * FROM hh_opportunities").fetchone()
        self.assertEqual((o["category"], o["moments"], o["action"], o["gloves"]), ("doctor", "1,4", "missed", 1))
        out = self.post(asst, f"/hand-hygiene/{s['id']}", {"category": "doctor", "action": "rub"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("moments", out)
        self.post(asst, f"/hand-hygiene/opportunity/{o['id']}/strike", {})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM hh_opportunities").fetchone()[0], "entered_in_error")
        self.post(asst, f"/hand-hygiene/{s['id']}/close", {})
        self.assertIsNotNone(H.get(self.conn, 1, s["id"])["closed_at"])
        self.assertIn("Compliance", self.page(mgr, "/hand-hygiene?start=2026-01-01&end=2026-12-31"))
        self.assertEqual(asst.get("/hand-hygiene/9999").status_code, 404)
        self.assertIn('href="/hand-hygiene"', self.page(asst, "/infection"))


class Edges(Svc):
    def test_struck_opportunities_and_other_clinics_and_rounding(self):
        s = self.session()
        a = self.opp(s, action="rub")
        self.opp(s, action="rub")
        self.opp(s, action="missed")
        theirs_ward = W.add_ward(self.conn, self.other, 5, "Their ward", "general")
        self.conn.commit()
        theirs = H.start(self.conn, self.other, self.user("mgr2"), theirs_ward, now=NOW)
        other_opp = H.record(self.conn, self.other, self.user("mgr2"), theirs, "doctor", [1], "rub", False, now=NOW)
        self.conn.commit()
        self.assertIn("not found", self.hrefused(H.strike, self.user(), other_opp))
        self.assertEqual(H.report(self.conn, self.clinic, "2026-12-01", "2026-12-31")["compliance"], 66.7)
        self.assertEqual(H.report(self.conn, self.clinic, "2026-12-01", "2026-12-07")["opportunities"], 0)
        H.strike(self.conn, self.clinic, self.user(), a, now=NOW)
        self.conn.commit()
        self.assertEqual(len(H.opportunities(self.conn, 1, s)), 2)
        self.assertEqual(H.sessions(self.conn, 1)[0]["count"], 2)
