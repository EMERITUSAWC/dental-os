"""v0.182: the WHO Surgical Safety Checklist questions at sign in, time out and sign out. Answering a phase does its step; a question that
must be yes refuses a no; the antibiotic time must be within the 60 minutes before the time out; at the sign out the counts answer follows the
surgical counts (0.180); the report counts steps done with and without the questions. All data here is made up."""
from tests.test_v180 import Svc as Base, N, mins, stamp
from dental_os.services import privacy, surgicalcounts as SC, theatre as T, whochecklist as WC

SIGN_IN = {"identity": "yes", "site_marked": "na", "anaesthesia_check": "yes", "oximeter": "yes", "allergy": "no", "airway": "no", "blood_loss": "yes"}
TIME_OUT = {"team": "yes", "confirmed": "yes", "antibiotic": "na", "surgeon": "yes", "anaesthetist": "yes", "nursing": "yes", "imaging": "na"}
SIGN_OUT = {"procedure": "yes", "counts": "na", "specimen": "na", "equipment": "no", "recovery": "yes"}


def ans(base, **kw):
    out = dict(base)
    out.update(kw)
    return out


class Svc(Base):
    def go(self, cid, phase, answers, at, antibiotic_at=None, who="asst"):
        n = WC.answer(self.conn, self.clinic, self.user(who), cid, phase, answers, antibiotic_at, stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return n

    def wrefused(self, fn, *a, **kw):
        tabs = ("theatre_checklists", "theatre_checklist_answers", "theatre_cases")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", mins(300))
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Phases(Svc):
    def test_sign_in(self):
        cid = self.in_theatre()
        a = self.user("asst")
        self.assertIn("clinical staff", self.wrefused(WC.answer, self.user("desk"), cid, "sign_in", SIGN_IN))
        self.assertIn("phase", self.wrefused(WC.answer, a, cid, "start", SIGN_IN))
        self.assertIn("not found", self.wrefused(WC.answer, a, 9999, "sign_in", SIGN_IN))
        self.assertIn("not found", self.wrefused(WC.answer, a, True, "sign_in", SIGN_IN))
        missing = dict(SIGN_IN)
        del missing["oximeter"]
        for bad in (missing, ans(SIGN_IN, allergy="maybe"), None, "yes"):
            self.assertIn("Answer every question", self.wrefused(WC.answer, a, cid, "sign_in", bad))
        for key in ("identity", "anaesthesia_check", "oximeter"):
            for value in ("no", "na"):
                self.assertIn("Stop", self.wrefused(WC.answer, a, cid, "sign_in", ans(SIGN_IN, **{key: value})))
        self.assertIn("does not fit", self.wrefused(WC.answer, a, cid, "sign_in", ans(SIGN_IN, site_marked="no")))
        self.assertIn("does not fit", self.wrefused(WC.answer, a, cid, "sign_in", ans(SIGN_IN, allergy="na")))
        self.assertIn("Do the sign in check first", self.wrefused(WC.answer, a, cid, "time_out", TIME_OUT))
        chk = self.go(cid, "sign_in", SIGN_IN, 55)
        case = self.case(cid)
        self.assertEqual((case["signed_in_at"], case["signed_in_by"]), (stamp(mins(55)), a["id"]))
        got = WC.for_case(self.conn, 1, cid)
        self.assertEqual((got["sign_in"]["row"]["id"], got["sign_in"]["answers"]), (chk, SIGN_IN))
        self.assertEqual(got["sign_in"]["row"]["patient_id"], 1)
        self.assertIn("already answered", self.wrefused(WC.answer, a, cid, "sign_in", SIGN_IN))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.checklist_sign_in'").fetchone()[0], "")
        self.assertEqual(WC.for_case(self.conn, 2, cid), {})

    def test_time_out_and_the_antibiotic(self):
        cid = self.in_theatre()
        self.go(cid, "sign_in", SIGN_IN, 55)
        a = self.user("asst")
        for key in ("team", "confirmed", "surgeon", "anaesthetist", "nursing"):
            self.assertIn("Stop", self.wrefused(WC.answer, a, cid, "time_out", ans(TIME_OUT, **{key: "no"}), at=stamp(mins(60)), now=mins(60)))
        given = ans(TIME_OUT, antibiotic="yes")
        self.assertIn("Give the time", self.wrefused(WC.answer, a, cid, "time_out", given, at=stamp(mins(60)), now=mins(60)))
        self.assertEqual(self.wrefused(WC.answer, a, cid, "time_out", given, "", stamp(mins(60)), now=mins(60)), "Give the time the antibiotic was given.")
        self.assertIn("more than 60 minutes", self.wrefused(WC.answer, a, cid, "time_out", given, stamp(mins(-1)), stamp(mins(60)), now=mins(60)))
        self.assertIn("after the time out", self.wrefused(WC.answer, a, cid, "time_out", given, stamp(mins(61)), stamp(mins(60)), now=mins(70)))
        self.assertNotEqual(self.wrefused(WC.answer, a, cid, "time_out", given, "soon", stamp(mins(60)), now=mins(60)), "")
        self.go(cid, "time_out", given, 60, antibiotic_at=stamp(mins(0)))
        row = WC.for_case(self.conn, 1, cid)["time_out"]["row"]
        self.assertEqual(row["antibiotic_at"], stamp(mins(0)))
        self.assertEqual(self.case(cid)["time_out_at"], stamp(mins(60)))

    def test_no_antibiotic_time_is_kept_when_not_given(self):
        cid = self.in_theatre()
        self.go(cid, "sign_in", SIGN_IN, 55)
        self.go(cid, "time_out", TIME_OUT, 60, antibiotic_at=stamp(mins(30)))
        self.assertIsNone(WC.for_case(self.conn, 1, cid)["time_out"]["row"]["antibiotic_at"])

    def test_sign_out_follows_the_counts(self):
        cid = self.in_theatre()
        self.go(cid, "sign_in", SIGN_IN, 52)
        self.rec(cid, "baseline", at=53)
        self.go(cid, "time_out", TIME_OUT, 54)
        self.step("start", cid, 60)
        self.step("end", cid, 70)
        self.conn.commit()
        a = self.user("asst")
        self.assertIn("Do the closing count", self.wrefused(WC.answer, a, cid, "sign_out", ans(SIGN_OUT, counts="yes"), at=stamp(mins(80)), now=mins(80)))
        self.rec(cid, "closing", dict(N, swabs=9), stage="skin", at=71)
        self.assertIn("does not match", self.wrefused(WC.answer, a, cid, "sign_out", ans(SIGN_OUT, counts="yes"), at=stamp(mins(80)), now=mins(80)))
        self.rec(cid, "closing", N, stage="skin", at=72)
        self.assertIn("Answer yes", self.wrefused(WC.answer, a, cid, "sign_out", SIGN_OUT, at=stamp(mins(80)), now=mins(80)))
        for key in ("procedure", "recovery"):
            self.assertIn("Stop", self.wrefused(WC.answer, a, cid, "sign_out", ans(SIGN_OUT, counts="yes", **{key: "no"}), at=stamp(mins(80)), now=mins(80)))
        self.go(cid, "sign_out", ans(SIGN_OUT, counts="yes", equipment="yes"), 80)
        self.assertEqual(WC.for_case(self.conn, 1, cid)["sign_out"]["answers"]["equipment"], "yes")
        self.assertIsNotNone(self.case(cid)["signed_out_at"])

    def test_sign_out_after_resolved_counts(self):
        cid = self.in_theatre()
        self.go(cid, "sign_in", SIGN_IN, 52)
        self.rec(cid, "baseline", at=53)
        self.go(cid, "time_out", TIME_OUT, 54)
        self.step("start", cid, 60)
        self.step("end", cid, 70)
        self.conn.commit()
        wrong = self.rec(cid, "closing", dict(N, swabs=9), stage="skin", at=71)
        SC.resolve(self.conn, self.clinic, self.user("dent"), wrong, "found", "Found under the drape")
        self.conn.commit()
        self.assertEqual(SC.state(self.conn, 1, cid), "resolved")
        self.assertIn("Answer yes", self.wrefused(WC.answer, self.user("asst"), cid, "sign_out", SIGN_OUT, at=stamp(mins(80)), now=mins(80)))
        self.go(cid, "sign_out", ans(SIGN_OUT, counts="yes"), 80)

    def test_sign_out_without_counts(self):
        cid = self.in_theatre()
        self.run_to(cid, "end", skip=1)
        self.conn.commit()
        self.go(cid, "sign_out", ans(SIGN_OUT, counts="yes"), 120)
        self.assertEqual(SC.state(self.conn, 1, cid), "none")


class Report(Svc):
    def test_report_and_records(self):
        c1 = self.in_theatre()
        self.go(c1, "sign_in", SIGN_IN, 55)
        day = mins(0).date().isoformat()
        self.assertEqual(WC.report(self.conn, 1, day, day)["time_out"], {"done": 0, "answered": 0})
        self.step("time_out", c1, 60)
        self.conn.commit()
        day = mins(0).date().isoformat()
        r = WC.report(self.conn, 1, day, day)
        self.assertEqual(r, {"sign_in": {"done": 1, "answered": 1}, "time_out": {"done": 1, "answered": 0}, "sign_out": {"done": 0, "answered": 0}})
        self.assertEqual(WC.report(self.conn, 2, day, day)["sign_in"]["done"], 0)
        import datetime
        other = (mins(0).date() + datetime.timedelta(days=1)).isoformat()
        before = (mins(0).date() - datetime.timedelta(days=1)).isoformat()
        self.assertEqual(WC.report(self.conn, 1, other, other)["sign_in"]["done"], 0)
        self.assertEqual(WC.report(self.conn, 1, before, before)["sign_in"]["done"], 0)
        self.assertIn("theatre_checklists", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["theatre_checklist_answers"], ("checklist_id", "theatre_checklists"))

    def test_database_rules(self):
        cid = self.in_theatre()
        chk = self.go(cid, "sign_in", SIGN_IN, 55)
        bad = [("UPDATE theatre_checklists SET phase = 'start' WHERE id = ?", (chk,)),
               ("UPDATE theatre_checklists SET antibiotic_at = '2026-12-08 09:00' WHERE id = ?", (chk,)),
               ("INSERT INTO theatre_checklists(clinic_id, case_id, patient_id, phase, answered_by) VALUES (1, ?, 1, 'sign_in', 1)", (cid,)),
               ("UPDATE theatre_checklist_answers SET answer = 'maybe' WHERE checklist_id = ?", (chk,)),
               ("UPDATE theatre_checklist_answers SET question = '' WHERE id = (SELECT MIN(id) FROM theatre_checklist_answers WHERE checklist_id = ?)", (chk,)),
               ("INSERT INTO theatre_checklist_answers(clinic_id, checklist_id, question, answer) VALUES (1, ?, 'identity', 'yes')", (chk,))]
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        import datetime
        from dental_os.services import visits as V
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = (now - datetime.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
        cid = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Hernia repair", "elective", self.surgeon, start, 60, now=now - datetime.timedelta(minutes=60))
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=now - datetime.timedelta(minutes=50))
        T.bring_in(self.conn, self.clinic, self.user(), cid, now=now - datetime.timedelta(minutes=10))
        self.conn.commit()
        asst = self.login("asst")
        day = self.page(asst, "/theatre?date=" + start[:10])
        self.assertIn(f"/theatre/case/{cid}/checklist", day)
        self.assertIn("Answer the checklist questions", day)
        page = self.page(asst, f"/theatre/case/{cid}/checklist")
        self.assertIn(f"/theatre/case/{cid}/checklist/sign_in", page)
        self.assertNotIn(f"/theatre/case/{cid}/checklist/time_out", page)
        self.assertIn("Pulse oximeter on the person and working", page)
        self.assertIn("Stop", self.post(asst, f"/theatre/case/{cid}/checklist/sign_in", ans(SIGN_IN, oximeter="no"), follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/theatre/case/{cid}/checklist/sign_in", SIGN_IN)
        self.assertIsNotNone(self.case(cid)["signed_in_at"])
        page = self.page(asst, f"/theatre/case/{cid}/checklist")
        self.assertIn(f"/theatre/case/{cid}/checklist/time_out", page)
        self.assertIn("Not applicable", page)
        self.assertIn("Time the antibiotic was given", page)
        self.assertEqual(self.post(asst, f"/theatre/case/{cid}/checklist/start", {}).status_code, 404)
        self.assertEqual(self.post(asst, f"/theatre/case/9999/checklist/sign_in", {}).status_code, 404)
        self.assertEqual(asst.get("/theatre/case/9999/checklist").status_code, 404)
        self.assertIn("Checklist questions", self.page(asst, "/theatre/report"))
        self.assertEqual(self.login("mgr2").get(f"/theatre/case/{cid}/checklist").status_code, 404)
