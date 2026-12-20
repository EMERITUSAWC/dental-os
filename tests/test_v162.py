"""v0.162: food and drink chart for a stay (meals with how much was eaten, supplements, drinks in ml; struck out, never deleted), the review of
intake after 3 days following a medium-risk 'MUST' screen; board (BAPEN 'MUST'). All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import foodchart as FC, merge, nutrition as NU, privacy, visits as V

DAY = 24 * 60


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1950-01-01' WHERE id IN (1, 2)")
        self.conn.commit()

    def stay(self, pid=1, at=0):
        vid = V.arrive(self.conn, self.clinic, 1, pid, "inpatient", now=mins(at))
        self.conn.commit()
        return vid

    def screen(self, vid, weight="55", at=30):
        sid = NU.screen(self.conn, self.clinic, self.user("asst"), vid, weight, 170, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return sid

    def eat(self, vid, meal="lunch", portion="half", supplement=False, drink=None, at=60):
        e = FC.record(self.conn, self.clinic, self.user("asst"), vid, meal, portion, supplement, drink, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return e

    def frefused(self, fn, *a, **kw):
        tabs = ("food_intake", "food_reviews")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", mins(3000))
        with self.assertRaises(FC.FoodError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Record(Svc):
    def test_record_and_strike(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("clinical staff", self.frefused(FC.record, self.user("desk"), vid, "lunch", "half"))
        out = self.reg(pid=2, at=0)
        self.conn.commit()
        for v in (9999, True, str(vid), out):
            self.assertIn("going on", self.frefused(FC.record, a, v, "lunch", "half"))
        for args, words in ((("lunch", None), "together"), ((None, "half"), "together"), (("brunch", "half"), "meal, from the list"),
                            (("lunch", "most"), "how much was eaten"), (("lunch", "half", "yes"), "supplement was taken"),
                            ((None, None, True, 200), "with the meal"), ((None, None, False, 0), "whole millilitres"), ((None, None, False, 3001), "whole millilitres"),
                            ((None, None, False, "200"), "whole millilitres"), ((None, None, False, True), "whole millilitres"), ((None, None), "a drink, or both")):
            self.assertIn(words, self.frefused(FC.record, a, vid, *args))
        for at, words in (("soon", "2026-12-31 14:30"), (stamp(mins(-1)), "before the stay"), (stamp(mins(3001)), "future")):
            self.assertIn(words, self.frefused(FC.record, a, vid, "lunch", "half", at=at))
        e = self.eat(vid, "breakfast", "all", True, 250, at=60)
        r = self.conn.execute("SELECT meal, portion, supplement, drink_ml, eaten_at, patient_id FROM food_intake WHERE id = ?", (e,)).fetchone()
        self.assertEqual(tuple(r), ("breakfast", "all", 1, 250, stamp(mins(60)), 1))
        d = self.eat(vid, None, None, False, 150, at=70)
        self.assertIn("not found", self.frefused(FC.strike, a, 9999, "duplicate"))
        self.assertIn("not found", self.frefused(FC.strike, a, str(d), "duplicate"))
        with self.assertRaises(FC.FoodError):
            FC.strike(self.conn, self.other, self.user("mgr2"), d, "duplicate", now=mins(80))
        self.conn.rollback()
        self.assertIn("struck out, from the list", self.frefused(FC.strike, a, d, "oops"))
        self.assertIn("clinical staff", self.frefused(FC.strike, self.user("desk"), d, "duplicate"))
        FC.strike(self.conn, self.clinic, a, d, "duplicate", now=mins(65))
        self.conn.commit()
        r = self.conn.execute("SELECT struck_reason, struck_at, struck_by FROM food_intake WHERE id = ?", (d,)).fetchone()
        self.assertEqual(tuple(r), ("duplicate", stamp(mins(70)), a["id"]))
        self.assertIn("already struck out", self.frefused(FC.strike, a, d, "other"))
        self.assertEqual([x[0] for x in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'food.%' ORDER BY id")], ["breakfast", "drink", "duplicate"])

    def test_days(self):
        vid = self.stay()
        self.eat(vid, "breakfast", "all", drink=200, at=60)
        self.eat(vid, "lunch", "quarter", at=120)
        self.eat(vid, "supper", "half", at=300)
        self.eat(vid, None, None, drink=300, at=310)
        gone = self.eat(vid, "evening", "none", drink=500, at=320)
        FC.strike(self.conn, self.clinic, self.user("asst"), gone, "wrong_person", now=mins(330))
        self.eat(vid, "breakfast", "three_quarters", at=DAY + 60)
        self.conn.commit()
        days = FC.days(self.conn, 1, vid)
        self.assertEqual([d["date"] for d in days], ["2026-12-09", "2026-12-08"])
        today = days[1]
        self.assertEqual((today["drink_ml"], today["meals"], today["half_or_more"], today["share"], len(today["entries"])), (500, 3, 2, 67, 5))
        self.assertEqual([e["struck"] for e in today["entries"]], [False, False, False, False, True])
        self.assertEqual((days[0]["share"], days[0]["drink_ml"]), (100, 0))
        drinks = self.stay(2)
        self.eat(drinks, None, None, drink=100, at=10)
        self.assertEqual(FC.days(self.conn, 1, drinks)[0]["share"], None)
        self.assertEqual(FC.days(self.conn, 2, vid), [])


class Review(Svc):
    def test_review_and_board(self):
        vid = self.stay()
        low = self.stay(2)
        NU.screen(self.conn, self.clinic, self.user("asst"), low, "70", 170, now=mins(30))
        sid = self.screen(vid, at=30)
        a = self.user("asst")
        b = FC.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual([(v["id"], v["screen_id"], v["day"], v["due"]) for v in b["charting"]], [(vid, sid, 1, False)])
        self.assertEqual(FC.board(self.conn, self.clinic, now=mins(30 + DAY))["charting"][0]["day"], 2)
        self.assertEqual([(v["day"], v["due"]) for v in FC.board(self.conn, self.clinic, now=mins(30 + 3 * DAY - 1))["charting"]], [(3, False)])
        self.assertEqual([(v["day"], v["due"]) for v in FC.board(self.conn, self.clinic, now=mins(30 + 5 * DAY))["charting"]], [(3, True)])
        lowsid = self.conn.execute("SELECT id FROM nutrition_screens WHERE visit_id = ?", (low,)).fetchone()[0]
        self.assertIn("clinical staff", self.frefused(FC.review, self.user("desk"), sid, "adequate"))
        for s in (9999, True, str(sid)):
            self.assertIn("not found", self.frefused(FC.review, a, s, "adequate"))
        with self.assertRaises(FC.FoodError):
            FC.review(self.conn, self.other, self.user("mgr2"), sid, "adequate", now=mins(5000))
        self.conn.rollback()
        self.assertIn("medium-risk", self.frefused(FC.review, a, lowsid, "adequate"))
        self.assertIn("from the list", self.frefused(FC.review, a, sid, "fine"))
        self.assertIn("3 days have passed", self.frefused(FC.review, a, sid, "adequate", now=mins(30 + 3 * DAY - 1)))
        self.assertEqual(FC.for_visit(self.conn, 1, vid)["screen"]["id"], sid)
        FC.review(self.conn, self.clinic, a, sid, "inadequate", now=mins(30 + 3 * DAY))
        self.conn.commit()
        r = self.conn.execute("SELECT outcome, reviewed_at, reviewed_by, visit_id, patient_id FROM food_reviews").fetchone()
        self.assertEqual(tuple(r), ("inadequate", stamp(mins(30 + 3 * DAY)), a["id"], vid, 1))
        self.assertIn("already reviewed", self.frefused(FC.review, a, sid, "adequate"))
        b = FC.board(self.conn, self.clinic, now=mins(30 + 3 * DAY + 10))
        self.assertEqual((b["charting"], [v["id"] for v in b["inadequate"]]), ([], [vid]))
        page = FC.for_visit(self.conn, 1, vid)
        self.assertEqual((page["screen"], [x["outcome"] for x in page["reviews"]]), (None, ["inadequate"]))
        later = NU.screen(self.conn, self.clinic, a, vid, "70", 170, now=mins(30 + 3 * DAY + 20))
        self.conn.commit()
        self.assertEqual(FC.board(self.conn, self.clinic, now=mins(30 + 3 * DAY + 30))["charting"], [])
        self.assertTrue(later)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(30 + 3 * DAY + 40))
        self.conn.commit()
        self.assertEqual(FC.board(self.conn, self.clinic, now=mins(30 + 3 * DAY + 50))["inadequate"], [])
        self.assertEqual(FC.board(self.conn, self.other, now=mins(30 + 3 * DAY + 50)), {"charting": [], "inadequate": []})


class Database(Svc):
    def test_checks_privacy_merge(self):
        vid = self.stay(2)
        self.eat(vid, "lunch", "half", at=60)
        for sql in ("UPDATE food_intake SET portion = NULL", "UPDATE food_intake SET meal = NULL", "UPDATE food_intake SET meal = NULL, portion = NULL",
                    "UPDATE food_intake SET meal = 'brunch'", "UPDATE food_intake SET portion = 'most'", "UPDATE food_intake SET supplement = 2",
                    "UPDATE food_intake SET drink_ml = 0", "UPDATE food_intake SET drink_ml = 3001", "UPDATE food_intake SET struck_reason = 'other'",
                    "UPDATE food_intake SET struck_reason = 'other', struck_at = '2026-12-08 11:30'",
                    "UPDATE food_intake SET struck_reason = 'other', struck_at = '2026-12-08 10:30', struck_by = 1",
                    "UPDATE food_intake SET struck_reason = 'odd', struck_at = '2026-12-08 11:30', struck_by = 1",
                    "UPDATE food_intake SET struck_at = '2026-12-08 11:30', struck_by = 1"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.conn.execute("UPDATE food_intake SET meal = NULL, portion = NULL, drink_ml = 100")
        self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE food_intake SET meal = NULL, portion = NULL, drink_ml = 100, supplement = 1")
        self.conn.rollback()
        sid = self.screen(vid, at=10)
        FC.review(self.conn, self.clinic, self.user("asst"), sid, "adequate", now=mins(10 + 3 * DAY))
        self.conn.commit()
        for sql in ("UPDATE food_reviews SET outcome = 'fine'",
                    "INSERT INTO food_reviews(clinic_id, patient_id, visit_id, screen_id, outcome, reviewed_at, reviewed_by) SELECT clinic_id, patient_id, visit_id, screen_id, outcome, reviewed_at, reviewed_by FROM food_reviews"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        for t in ("food_intake", "food_reviews"):
            self.assertIn(t, privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(10 + 3 * DAY + 5))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual({r[0] for t in ("food_intake", "food_reviews") for r in self.conn.execute(f"SELECT patient_id FROM {t}")}, {1})


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("/food", self.page(asst, "/nutrition"))
        self.assertIn(f"/food/visit/{vid}", self.page(asst, f"/nutrition/visit/{vid}"))
        self.assertIn("Nothing recorded yet.", self.page(asst, f"/food/visit/{vid}"))
        self.assertIn("a drink, or both", self.post(asst, f"/food/visit/{vid}/record", {}, follow_redirects=True).get_data(as_text=True))
        self.assertIn("whole millilitres", self.post(asst, f"/food/visit/{vid}/record", {"drink_ml": "2.5"}, follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/food/visit/{vid}/record", {"meal": "lunch", "portion": "three_quarters", "supplement": "1", "drink_ml": "200"})
        e = self.conn.execute("SELECT id, meal, portion, supplement, drink_ml FROM food_intake").fetchone()
        self.assertEqual(tuple(e)[1:], ("lunch", "three_quarters", 1, 200))
        page = self.page(asst, f"/food/visit/{vid}")
        for word in ("Lunch: Three quarters, supplement taken", "Drinks 200 ml", "half or more eaten at 100% of meals", f"/food/entry/{e[0]}/strike"):
            self.assertIn(word, page)
        self.post(asst, f"/food/entry/{e[0]}/strike", {"reason": "duplicate"})
        page = self.page(asst, f"/food/visit/{vid}")
        self.assertIn("(Entered twice)", page)
        self.assertNotIn(f"/food/entry/{e[0]}/strike", page)
        NU.screen(self.conn, self.clinic, self.user("asst"), vid, "55", 170, now=now)
        self.conn.commit()
        sid = self.conn.execute("SELECT id FROM nutrition_screens").fetchone()[0]
        self.assertIn("Review after 3 days", self.page(asst, f"/food/visit/{vid}"))
        self.assertIn("Day 1 of 3", self.page(asst, "/food"))
        self.assertIn("3 days have passed", self.post(asst, f"/food/screen/{sid}/review", {"outcome": "adequate"}, follow_redirects=True).get_data(as_text=True))
        for url in ("/food/visit/9999/record", "/food/entry/9999/strike", "/food/screen/9999/review"):
            self.assertEqual(self.post(asst, url, {}).status_code, 404, url)
        self.assertEqual(asst.get("/food/visit/9999").status_code, 404)
        self.assertNotEqual(self.login("desk").get("/food").status_code, 200)


class Gaps(Svc):
    def test_edges(self):
        a = self.user("asst")
        done = self.stay(2)
        V.finish(self.conn, self.clinic, 1, done, "home", now=mins(5))
        self.conn.commit()
        self.assertIn("going on", self.frefused(FC.record, a, done, "lunch", "half"))
        vid = self.stay(1)
        self.screen(vid, at=30)
        NU.screen(self.conn, self.clinic, a, vid, "70", 170, now=mins(40))
        self.conn.commit()
        self.assertEqual(FC.board(self.conn, self.clinic, now=mins(50))["charting"], [])

    def test_reviews_due_time_and_latest(self):
        a = self.user("asst")
        vid = self.stay(1)
        s1 = self.screen(vid, at=30)
        self.assertEqual(FC.board(self.conn, self.clinic, now=mins(30 + 3 * DAY))["charting"][0]["due"], True)
        FC.review(self.conn, self.clinic, a, s1, "inadequate", at=stamp(mins(30 + 3 * DAY + 5)), now=mins(30 + 4 * DAY))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT reviewed_at FROM food_reviews").fetchone()[0], stamp(mins(30 + 3 * DAY + 5)))
        s2 = self.screen(vid, at=30 + 4 * DAY)
        FC.review(self.conn, self.clinic, a, s2, "adequate", now=mins(30 + 7 * DAY))
        self.conn.commit()
        other = self.stay(2)
        s3 = self.screen(other, at=30)
        FC.review(self.conn, self.clinic, a, s3, "adequate", now=mins(30 + 3 * DAY))
        self.conn.commit()
        self.assertEqual(FC.board(self.conn, self.clinic, now=mins(30 + 7 * DAY + 5))["inadequate"], [])

    def test_page_blank_meal(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        self.post(self.login("asst"), f"/food/visit/{vid}/record", {"meal": "", "portion": "", "drink_ml": "150"})
        self.assertEqual(tuple(self.conn.execute("SELECT meal, drink_ml FROM food_intake").fetchone()), (None, 150))
