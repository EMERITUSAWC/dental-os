"""v0.226: a prompt to consider a sepsis screen from a high NEWS2. The clinic sets its own score (none built in); the sepsis board lists people
aged 16 or over whose latest readings on a visit going on reach it with no screen since. A clinician can mark a set as needing no screen,
with a fixed reason. All data here is made up."""
from tests.test_v189 import Svc as Base
from tests.test_v86 import mins, stamp
from dental_os.services import nursing as N, sepsis as S, sepsisprompt as SP, visits as V


class Prompt(Base):
    def rule(self, text="5", user="mgr"):
        SP.set_threshold(self.conn, self.clinic, self.user(user), text)
        self.conn.commit()

    def listed(self, at=60):
        return [(q["patient_id"], q["news2"]) for q in SP.prompts(self.conn, self.clinic, now=mins(at))]

    def test_no_number_no_prompt(self):
        self.visit()
        self.obs(resp=25, spo2=93, pulse=115)                                                             # NEWS2 7
        self.assertIsNone(SP.threshold(self.conn, 1))
        self.assertEqual(self.listed(), [])

    def test_the_latest_high_set_is_listed_until_a_screen(self):
        self.rule("5")
        vid = self.visit()
        self.obs(resp=16, at=2)                                                                           # 0
        self.assertEqual(self.listed(), [])
        self.obs(resp=25, spo2=93, at=3)                                                                  # 3 + 2 = 5
        got = SP.prompts(self.conn, self.clinic, now=mins(45))
        self.assertEqual([(q["patient_id"], q["news2"], q["minutes"], q["visit_id"]) for q in got], [(1, 5, 42, vid)])
        sid = self.scr(vid, news2=5, at=2)                                                                # an open screen covers it
        self.assertEqual(self.listed(), [])
        S.step(self.conn, self.clinic, self.user("dent"), sid, "review", at=stamp(mins(2)), now=mins(3))
        S.close(self.conn, self.clinic, self.user("dent"), sid, "not_sepsis", at=stamp(mins(2)), now=mins(3))
        self.conn.commit()
        self.assertEqual(self.listed(), [(1, 5)])                                                         # a closed screen before the set does not
        sid = self.scr(vid, news2=5, at=4)
        self.assertEqual(self.listed(), [])
        self.obs(resp=25, spo2=93, pulse=115, at=15)
        self.assertEqual(self.listed(), [])                                                               # the screen is still open
        S.step(self.conn, self.clinic, self.user("dent"), sid, "review", at=stamp(mins(16)), now=mins(16))
        S.close(self.conn, self.clinic, self.user("dent"), sid, "not_sepsis", at=stamp(mins(16)), now=mins(16))
        self.conn.commit()
        self.obs(resp=25, spo2=93, pulse=115, at=20)                                                      # a later high set prompts again
        self.assertEqual(self.listed(), [(1, 7)])
        self.obs(resp=16, at=30)                                                                          # the latest set is fine again
        self.assertEqual(self.listed(), [])

    def test_who_is_left_out(self):
        self.rule("5")
        vid = self.visit()
        oid = self.obs(resp=25, spo2=93, at=3)
        self.assertEqual(self.listed(), [(1, 5)])
        self.rule("6")
        self.assertEqual(self.listed(), [])                                                               # below the clinic's score
        self.rule("5")
        N.strike_observation(self.conn, self.clinic, self.user("asst"), oid, "wrong_value", now=mins(10))
        self.conn.commit()
        self.assertEqual(self.listed(), [])                                                               # struck out
        self.obs(resp=25, spo2=93, at=12)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(30))
        self.conn.commit()
        self.assertEqual(self.listed(), [])                                                               # the visit ended
        self.conn.execute("UPDATE patients SET dob = '2015-01-01' WHERE id = 2")                         # under 16 (a record put right later)
        self.conn.commit()
        vid2 = self.visit(pid=2, at=31)
        self.conn.execute("""INSERT INTO nursing_observations(clinic_id, patient_id, visit_id, taken_at, resp_rate, spo2, systolic, pulse, consciousness,
                             temp_tenths, news_score, news_level) VALUES (1, 2, ?, ?, 25, 93, 120, 72, 'alert', 368, 5, 'medium')""", (vid2, stamp(mins(35))))
        self.conn.commit()
        self.assertEqual(self.listed(), [])                                                               # under 16

    def test_marking_no_screen_needed(self):
        self.rule("5")
        self.visit()
        oid = self.obs(resp=25, spo2=93, at=3)
        for who, reason, o in (("desk", "no_infection", oid), ("asst", "bored", oid), ("asst", None, oid), ("asst", "no_infection", 99999),
                               ("asst", "no_infection", True)):
            with self.assertRaises(SP.PromptError):
                SP.dismiss(self.conn, self.clinic, self.user(who), o, reason)
            self.conn.rollback()
        with self.assertRaises(SP.PromptError):
            SP.dismiss(self.conn, self.other, self.user("asst"), oid, "no_infection")                     # another clinic
        self.conn.rollback()
        SP.dismiss(self.conn, self.clinic, self.user("asst"), oid, "no_infection")
        self.conn.commit()
        self.assertEqual(self.listed(), [])
        with self.assertRaises(SP.PromptError):
            SP.dismiss(self.conn, self.clinic, self.user("asst"), oid, "other")                           # not twice
        self.conn.rollback()
        self.obs(resp=25, spo2=93, at=20)
        self.assertEqual(self.listed(), [(1, 5)])                                                         # a new set prompts again
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'sepsis.prompt_dismiss'")], ["no_infection"])

    def test_the_setting(self):
        for who in ("dent", "asst", "desk"):
            with self.assertRaises(SP.PromptError):
                SP.set_threshold(self.conn, self.clinic, self.user(who), "5")
            self.conn.rollback()
        for bad in ("0", "21", "5.5", "-1", "five", None, 5):
            with self.assertRaises(SP.PromptError):
                SP.set_threshold(self.conn, self.clinic, self.user("mgr"), bad)
            self.conn.rollback()
        self.rule(" 7 ")
        self.assertEqual(SP.threshold(self.conn, 1), 7)
        self.assertIsNone(SP.threshold(self.conn, 2))
        self.rule("1")
        self.rule("20")
        self.rule("")
        self.assertIsNone(SP.threshold(self.conn, 1))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'sepsis.prompt_rule' ORDER BY id")],
                         ["7", "1", "20", "off"])


class Pages(Base):
    def test_the_board(self):
        mgr, asst = self.login("mgr"), self.login("asst")
        self.assertIn("Prompt a screen from a NEWS2 score", self.page(mgr, "/sepsis"))
        self.assertNotIn("Prompt a screen from a NEWS2 score", self.page(asst, "/sepsis"))
        self.assertEqual(self.post(asst, "/sepsis/prompt/setting", {"news2_from": "5"}).status_code, 403)
        r = self.post(mgr, "/sepsis/prompt/setting", {"news2_from": "50"}, follow_redirects=True)
        self.assertIn("Give the NEWS2 score as a whole number from 1 to 20", r.get_data(as_text=True))
        r = self.post(mgr, "/sepsis/prompt/setting", {"news2_from": "5"}, follow_redirects=True)
        self.assertIn("The prompt setting is saved.", r.get_data(as_text=True))
        self.visit()
        oid = self.obs(resp=25, spo2=93, at=3)
        page = self.page(asst, "/sepsis")
        self.assertIn("May need a sepsis screen (1)", page)
        self.assertIn(f"/sepsis/prompt/{oid}/dismiss", page)
        self.assertEqual(self.post(self.login("desk"), f"/sepsis/prompt/{oid}/dismiss", {"reason": "no_infection"}).status_code, 403)
        r = self.post(asst, f"/sepsis/prompt/{oid}/dismiss", {"reason": "known_cause"}, follow_redirects=True)
        self.assertIn("The set is marked as not needing a screen.", r.get_data(as_text=True))
        self.assertIn("May need a sepsis screen (0)", self.page(asst, "/sepsis"))
