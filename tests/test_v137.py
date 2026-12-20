"""v0.137: four-hour breaches in the emergency department: a mark on the board after four hours, a reason for each stay over four hours, and the
reasons counted in the report. All data here is made up."""
from tests.test_v136 import Svc as Base
from tests.test_v86 import mins
from dental_os.services import emergency as E


class Svc(Base):
    def breach(self, vid, reason="bed", at=300, user="dent"):
        return E.set_breach(self.conn, self.clinic, self.user(user), vid, reason, now=mins(at))

    def ref(self, fn, *a, **kw):
        return self.refused(fn, *a, **kw)


class Breach(Svc):
    def test_a_reason_is_kept_and_can_change(self):
        v = self.reg(pid=1, at=0)
        self.breach(v, "specialist", at=241)
        self.assertEqual(self.episode(v)["breach_reason"], "specialist")
        self.breach(v, "results", at=250)
        self.assertEqual(self.episode(v)["breach_reason"], "results")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'ed.breach' ORDER BY id")], ["specialist", "results"])

    def test_refused_when_not_over_four_hours_or_bad(self):
        v = self.reg(pid=1, at=0)
        self.assertIn("more than four hours", self.ref(self.breach, v, at=240))
        self.assertIn("from the list", self.ref(self.breach, v, "slow", at=300))
        self.assertIn("from the list", self.ref(self.breach, v, None, at=300))
        self.assertIn("not found", self.ref(self.breach, 9999))
        self.leave(v, at=230)
        self.assertIn("more than four hours", self.ref(self.breach, v, at=500))       # a finished stay counts to its end, not to now
        w = self.reg(pid=2, at=0)
        self.leave(w, at=245)
        self.breach(w, "transport", at=900)
        self.assertEqual(self.episode(w)["breach_reason"], "transport")

    def test_only_emergency_visits(self):
        from dental_os.services import visits as V
        vid = V.arrive(self.conn, self.clinic, self.user()["id"], 1, "outpatient", now=mins(0))
        self.assertIn("not found", self.ref(self.breach, vid))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(300))
        self.assertIn("not found", self.ref(self.breach, vid, at=400))


class BoardAndReport(Svc):
    def test_the_board_marks_over_four_hours(self):
        a = self.reg(pid=1, at=0)
        b = self.reg(pid=2, at=60)
        self.see(b, at=70)
        out = E.board(self.conn, self.clinic, now=mins(241))
        rows = {r["id"]: r for r in out["waiting"] + out["seen"]}
        self.assertEqual((rows[a]["over_4h"], rows[b]["over_4h"], out["over_4h_count"]), (True, False, 1))
        out = E.board(self.conn, self.clinic, now=mins(301))
        self.assertEqual(out["over_4h_count"], 2)
        self.breach(a, "bed", at=301)
        self.assertEqual({r["id"]: r["breach_reason"] for r in E.board(self.conn, self.clinic, now=mins(301))["waiting"]}[a], "bed")
        self.assertEqual(E.board(self.conn, self.clinic, now=mins(240))["over_4h_count"], 0)

    def test_the_report_counts_reasons(self):
        a = self.reg(pid=1, at=0)
        self.leave(a, at=300)
        self.breach(a, "bed", at=400)
        b = self.reg(pid=2, at=10)
        self.leave(b, at=300)
        d = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Yaw','Boateng','+233201112229')").lastrowid
        c = self.reg(pid=d, at=20)
        self.leave(c, at=260)                                         # exactly four hours: not over
        e = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Esi','Four','+233201112228')").lastrowid
        x = self.reg(pid=e, at=30)
        self.breach(x, "clinical", at=300)                            # still here: not in the finished counts
        r = E.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")
        self.assertEqual((r["over_4h"], r["breach_unexplained"]), (2, 1))
        self.assertEqual(r["breaches"], {"bed": 1, "specialist": 0, "results": 0, "transport": 0, "clinical": 0, "other": 0})

    def test_the_persons_page_marks_finished_stays(self):
        a = self.reg(pid=1, at=0)
        self.leave(a, at=241)
        b = self.reg(pid=1, at=300)
        self.leave(b, at=540)
        rows = {r["id"]: r for r in E.for_patient(self.conn, 1, 1)}
        self.assertEqual((rows[a]["over_4h"], rows[b]["over_4h"]), (True, False))


class Pages(Svc):
    def test_record_a_reason_on_the_page(self):
        from tests.test_v86 import Pages as P86
        import datetime
        now = P86.now(self)
        vid = E.register(self.conn, self.clinic, self.user("dent"), 1, 3, "walk_in", "Fever", now=now - datetime.timedelta(minutes=250))
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/ed")
        for word in ("Over four hours", "Record why past four hours", "Waiting for a bed"):
            self.assertIn(word, page)
        self.post(dent, f"/ed/{vid}/breach", {"reason": "specialist", "back": "/ed"})
        self.assertEqual(self.conn.execute("SELECT breach_reason FROM ed_episodes").fetchone()[0], "specialist")
        r = self.post(dent, f"/ed/{vid}/breach", {"reason": "x"}, follow_redirects=True)
        self.assertIn("Pick why the stay went past four hours, from the list.", r.get_data(as_text=True))
        self.assertIn("Stays over four hours", self.page(dent, "/ed/report"))
        self.assertEqual(self.post(dent, "/ed/9999/breach", {"reason": "bed"}).status_code, 404)
