"""v0.225: the WHO checklist questions can be required. A manager turns on a rule; then sign in, time out and sign out are done only by
answering the checklist questions (0.182), and the single step button is refused. Off by default. All data here is made up."""
import datetime

from tests.test_v182 import Svc as Base, SIGN_IN, TIME_OUT, SIGN_OUT
from dental_os.services import theatre as T, whochecklist as WC


class Rule(Base):
    def on(self, value=True):
        T.set_checklist_required(self.conn, self.clinic, self.user("mgr"), value)
        self.conn.commit()

    def test_off_by_default_the_button_still_works(self):
        self.assertFalse(T.checklist_required(self.conn, 1))
        cid = self.in_theatre()
        self.step("sign_in", cid, 55)
        self.assertIsNotNone(self.case(cid)["signed_in_at"])

    def test_on_only_the_questions_do_the_steps(self):
        self.on()
        cid = self.in_theatre()
        for name in ("sign_in",):
            with self.assertRaises(T.TheatreError) as cm:
                self.step(name, cid, 55)
            self.assertIn("WHO checklist questions", str(cm.exception))
            self.conn.rollback()
        self.assertIsNone(self.case(cid)["signed_in_at"])
        self.go(cid, "sign_in", SIGN_IN, 55)
        with self.assertRaises(T.TheatreError):
            self.step("time_out", cid, 60)
        self.conn.rollback()
        self.go(cid, "time_out", TIME_OUT, 60)
        self.step("start", cid, 65)                                                                       # steps without questions are not touched
        self.step("end", cid, 100)
        self.conn.commit()
        with self.assertRaises(T.TheatreError):
            self.step("sign_out", cid, 105)
        self.conn.rollback()
        self.go(cid, "sign_out", SIGN_OUT, 105)
        self.step("patient_out", cid, 110)
        case = self.case(cid)
        self.assertEqual(case["status"], "done")
        self.assertEqual(self.count("theatre_checklists", f"case_id = {cid}"), 3)

    def test_turning_it_off_lets_the_button_work_again(self):
        self.on()
        self.on(False)
        cid = self.in_theatre()
        self.step("sign_in", cid, 55)
        self.assertIsNotNone(self.case(cid)["signed_in_at"])
        self.assertFalse(T.checklist_required(self.conn, 1))
        self.assertFalse(T.checklist_required(self.conn, 2))

    def test_the_setting(self):
        for who in ("dent", "asst", "desk"):
            with self.assertRaises(T.TheatreError):
                T.set_checklist_required(self.conn, self.clinic, self.user(who), True)
            self.conn.rollback()
        with self.assertRaises(T.TheatreError):
            T.set_checklist_required(self.conn, self.clinic, None, True)
        with self.assertRaises(T.TheatreError):
            T.set_checklist_required(self.conn, self.clinic, self.user("mgr"), "yes")
        self.conn.rollback()
        self.on()
        self.on(False)
        self.on()
        self.assertTrue(T.checklist_required(self.conn, 1))
        self.assertEqual(self.count("theatre_rules"), 1)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.checklist_rule' ORDER BY id")],
                         ["required", "optional", "required"])


class Pages(Base):
    def test_the_list_offers_the_questions_and_the_button_is_refused(self):
        from dental_os.services import visits as V
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = (now - datetime.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
        cid = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Hernia repair", "elective", self.surgeon, start, 60, now=now - datetime.timedelta(minutes=60))
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=now - datetime.timedelta(minutes=50))
        T.bring_in(self.conn, self.clinic, self.user(), cid, now=now - datetime.timedelta(minutes=10))
        self.conn.commit()
        mgr, asst = self.login("mgr"), self.login("asst")
        self.assertIn("WHO checklist", self.page(mgr, "/theatre/setup"))
        self.assertEqual(self.post(asst, "/theatre/setup/checklist", {"required": "on"}).status_code, 403)
        r = self.post(mgr, "/theatre/setup/checklist", {"required": "on"}, follow_redirects=True)
        self.assertIn("The checklist questions are now needed at sign in, time out and sign out.", r.get_data(as_text=True))
        day = self.page(asst, "/theatre?date=" + start[:10])
        self.assertIn(": answer the checklist", day)
        self.assertNotIn(f"/theatre/case/{cid}/sign-in", day)
        r = self.post(asst, f"/theatre/case/{cid}/sign-in", {}, follow_redirects=True)
        self.assertIn("This clinic asks the WHO checklist questions at this step.", r.get_data(as_text=True))
        self.assertIsNone(self.case(cid)["signed_in_at"])
        r = self.post(mgr, "/theatre/setup/checklist", {}, follow_redirects=True)
        self.assertIn("The checklist questions are now optional.", r.get_data(as_text=True))
        self.assertIn(f"/theatre/case/{cid}/sign-in", self.page(asst, "/theatre?date=" + start[:10]))


