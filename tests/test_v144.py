"""v0.144: maternal and perinatal death review. A review of a death in the register: the summary, the ICD-MM cause group for a woman who was
pregnant, the three delays, whether the death was avoidable, and actions with an owner and a due date; the list of deaths waiting for review and of
open actions; and a summary of the reviews held. All data here is made up."""
from tests.test_v142 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import deathreview as DR, deaths as D, privacy

NO = {"delay_seeking": "no", "delay_reaching": "no", "delay_receiving": "no"}


class Svc(Base):
    def maternal(self):
        return self.die(pid=1, causes=["Postpartum haemorrhage"], was_pregnant="yes", pregnancy_timing="within_42_days", pregnancy_contributed="yes")

    def review(self, death_id, user="dent", group=None, avoidable="yes", delays=None, on=None, **kw):
        r = DR.add_review(self.conn, self.clinic, self.user(user), death_id, kw.pop("summary", "Bled after birth; blood took 3 hours to arrive."), avoidable,
                          delays or {**NO, "delay_receiving": "yes"}, reviewed_on=on, icd_mm_group=group, now=day(), **kw)
        self.conn.commit()
        return r

    def rrefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM death_reviews ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM death_review_actions ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(D.DeathError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM death_reviews ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM death_review_actions ORDER BY id")], snap)
        return str(cm.exception)


class Review(Svc):
    def test_a_maternal_review(self):
        d = self.maternal()
        r = self.review(d, group=3, factors=" No blood in stock ")
        row = self.conn.execute("SELECT * FROM death_reviews WHERE id = ?", (r,)).fetchone()
        self.assertEqual((row["death_id"], row["reviewed_on"], row["icd_mm_group"], row["delay_receiving"], row["delay_seeking"], row["avoidable"], row["factors"]),
                         (d, iso(0), 3, "yes", "no", "yes", "No blood in stock"))
        v = DR.for_death(self.conn, self.clinic, d, now=day())["standing"]
        self.assertEqual((v["type"], v["delays"]), ("direct", ["delay_receiving"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'death_review.record'").fetchone()[0], "yes")
        self.assertIn("already been reviewed", self.rrefused(DR.add_review, self.user(), d, "S", "no", NO))

    def test_the_rules(self):
        d = self.maternal()
        u = self.user()
        for args, kw, words in (((u, d, "S", "yes", NO), {}, "cause group for a maternal death"), ((u, d, "S", "yes", NO), {"icd_mm_group": 10}, "from the list"),
                                ((u, d, "S", "yes", NO), {"icd_mm_group": "3"}, "from the list"),
                                ((u, d, "S", "yes", NO), {"icd_mm_group": True}, "from the list"), ((u, d, " ", "yes", NO), {"icd_mm_group": 3}, "summary"),
                                ((u, d, "x" * 1001, "yes", NO), {"icd_mm_group": 3}, "1000 characters"), ((u, d, "S", "maybe", NO), {"icd_mm_group": 3}, "avoidable"),
                                ((u, d, "S", "yes", {"delay_seeking": "no"}), {"icd_mm_group": 3}, "three delays"),
                                ((u, d, "S", "yes", {**NO, "delay_reaching": "x"}), {"icd_mm_group": 3}, "three delays"),
                                ((u, d, "S", "yes", ["no"]), {"icd_mm_group": 3}, "three delays"),
                                ((u, d, "S", "yes", NO), {"icd_mm_group": 3, "factors": "x" * 501}, "500 characters"),
                                ((u, d, "S", "yes", NO), {"icd_mm_group": 3, "reviewed_on": iso(1)}, "future"),
                                ((u, d, "S", "yes", NO), {"icd_mm_group": 3, "reviewed_on": iso(-2)}, "before the death"),
                                ((u, d, "S", "yes", NO), {"icd_mm_group": 3, "reviewed_on": "today"}, "2026-12-31"),
                                ((self.user("asst"), d, "S", "yes", NO), {"icd_mm_group": 3}, "dentist or a manager"),
                                ((u, 9999, "S", "yes", NO), {}, "not found")):
            self.assertIn(words, self.rrefused(DR.add_review, *args, **kw), (args[2:], kw))
        self.review(d, group=3, on=iso(-1))                      # the day of the death

    def test_cause_group_only_for_pregnancy(self):
        d = self.die()
        self.assertIn("woman who was pregnant", self.rrefused(DR.add_review, self.user(), d, "S", "no", NO, icd_mm_group=7))
        self.review(d, avoidable="unknown", delays=NO)
        self.assertIsNone(DR.for_death(self.conn, self.clinic, d)["standing"]["type"])

    def test_late_maternal_needs_a_group_too(self):
        d = self.die(pid=1, was_pregnant="yes", pregnancy_timing="43_days_to_1_year")
        self.assertIn("cause group", self.rrefused(DR.add_review, self.user(), d, "S", "no", NO))
        self.review(d, group=9)
        self.assertEqual(DR.for_death(self.conn, self.clinic, d)["standing"]["type"], "coincidental")

    def test_a_struck_death_cannot_be_reviewed_and_strike(self):
        d = self.maternal()
        r = self.review(d, group=2)
        self.assertIn("dentist or a manager", self.rrefused(DR.strike_review, self.user("asst"), r, "duplicate"))
        self.assertIn("from the list", self.rrefused(DR.strike_review, self.user(), r, "x"))
        DR.strike_review(self.conn, self.clinic, self.user(), r, "wrong_value", now=day())
        self.conn.commit()
        self.assertIn("not found", self.rrefused(DR.strike_review, self.user(), r, "duplicate"))
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_at FROM death_reviews").fetchone()[:], ("wrong_value", iso(0)))
        r2 = self.review(d, group=3)
        self.assertEqual([x["id"] for x in DR.for_death(self.conn, self.clinic, d)["rows"]], [r2, r])
        D.strike(self.conn, self.clinic, self.user(), d, "duplicate", now=day())
        self.conn.commit()
        self.assertIn("not found", self.rrefused(DR.add_review, self.user(), d, "S", "no", NO, icd_mm_group=3))
        self.assertIn("not found", self.rrefused(DR.add_action, self.user(), 9999, "A", "B", iso(1)))


class Actions(Svc):
    def test_actions(self):
        d = self.maternal()
        r = self.review(d, group=3)
        u = self.user()
        for args, words in (((u, r, " ", "Matron", iso(5)), "what is to be done"), ((u, r, "Stock blood", " ", iso(5)), "who owns"),
                            ((u, r, "x" * 201, "M", iso(5)), "200 characters"), ((u, r, "A", "x" * 101, iso(5)), "100 characters"),
                            ((u, r, "A", "M", "soon"), "2026-12-31"), ((u, r, "A", "M", iso(-1)), "before the review"),
                            ((self.user("asst"), r, "A", "M", iso(5)), "dentist or a manager")):
            self.assertIn(words, self.rrefused(DR.add_action, *args), args[2:])
        a1 = DR.add_action(self.conn, self.clinic, u, r, " Keep 4 units of O negative ", " Lab manager ", iso(0), now=day())
        a2 = DR.add_action(self.conn, self.clinic, u, r, "Drill for haemorrhage", "Matron", iso(10), now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT action, owner, status FROM death_review_actions WHERE id = ?", (a1,)).fetchone()[:],
                         ("Keep 4 units of O negative", "Lab manager", "open"))
        self.assertEqual([a["overdue"] for a in DR.for_death(self.conn, self.clinic, d, now=day())["standing"]["actions"]], [False, False])
        acts = DR.for_death(self.conn, self.clinic, d, now=day(1))["standing"]["actions"]
        self.assertEqual([(a["id"], a["overdue"]) for a in acts], [(a1, True), (a2, False)])
        self.assertIn("done or dropped", self.rrefused(DR.close_action, u, a1, "open"))
        self.assertIn("dentist or a manager", self.rrefused(DR.close_action, self.user("asst"), a1, "done"))
        self.assertIn("not found", self.rrefused(DR.close_action, u, 9999, "done"))
        DR.close_action(self.conn, self.clinic, u, a1, "done", now=day())
        self.conn.commit()
        self.assertIn("already closed", self.rrefused(DR.close_action, u, a1, "dropped"))
        self.assertEqual(self.conn.execute("SELECT status, closed_on, closed_by FROM death_review_actions WHERE id = ?", (a1,)).fetchone()[:], ("done", iso(0), u["id"]))
        DR.strike_review(self.conn, self.clinic, u, r, "duplicate", now=day())
        self.conn.commit()
        self.assertIn("not found", self.rrefused(DR.add_action, u, r, "A", "M", iso(5)))


class Worklist(Svc):
    def test_worklist_and_summary(self):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-5),))
        self.conn.commit()
        n = self.die(pid=2, at=iso(-2) + " 08:00")
        m = self.maternal()                                             # recorded second but died later: the list goes by the time of death
        w = DR.worklist(self.conn, self.clinic, now=day())
        self.assertEqual([(x["id"], x["marks"]) for x in w["waiting"]], [(m, ["maternal"])])   # 0.151: a newborn death alone waits on the perinatal list
        self.assertIn(n, [x["id"] for x in __import__("dental_os.services.perinatal", fromlist=["x"]).worklist(self.conn, self.clinic, now=day())["waiting"]])
        r = self.review(m, group=3)
        DR.add_action(self.conn, self.clinic, self.user(), r, "A", "M", iso(0), now=day())
        DR.add_action(self.conn, self.clinic, self.user(), r, "B", "M", iso(3), now=day())
        DR.add_action(self.conn, self.clinic, self.user(), r, "C", "M", iso(4), now=day())
        self.conn.commit()
        self.assertEqual(DR.worklist(self.conn, self.clinic, now=day())["overdue"], 0)           # due today is not yet overdue
        w = DR.worklist(self.conn, self.clinic, now=day(1))
        # 0.151: the newborn death n now waits on the perinatal list, not here
        self.assertEqual(([x["id"] for x in w["waiting"]], [a["action"] for a in w["actions"]], w["overdue"], w["actions"][0]["name"]),
                         ([], ["A", "B", "C"], 1, "Ama Mensah"))
        self.assertEqual(DR.worklist(self.conn, self.other, now=day())["waiting"], [])
        r2 = self.review(n, avoidable="no", delays={**NO, "delay_seeking": "yes", "delay_reaching": "unknown"})
        ids = {row["action"]: row["id"] for row in self.conn.execute("SELECT id, action FROM death_review_actions")}
        DR.close_action(self.conn, self.clinic, self.user(), ids["A"], "done", now=day())
        DR.close_action(self.conn, self.clinic, self.user(), ids["C"], "dropped", now=day())
        self.conn.commit()
        self.assertEqual([a["action"] for a in DR.worklist(self.conn, self.clinic, now=day())["actions"]], ["B"])
        s = DR.summary(self.conn, self.clinic, iso(0), iso(0))
        self.assertEqual((s["reviews"], s["groups"][3], s["types"]["direct"], s["delays"], s["avoidable"], s["actions"], s["actions_done"]),
                         (2, 1, 1, {"delay_seeking": 1, "delay_reaching": 0, "delay_receiving": 1}, {"no": 1, "yes": 1, "unknown": 0}, 3, 1))
        self.assertEqual(DR.summary(self.conn, self.clinic, iso(1), iso(1))["reviews"], 0)
        DR.strike_review(self.conn, self.clinic, self.user(), r2, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(DR.summary(self.conn, self.clinic, iso(0), iso(0))["reviews"], 1)
        self.assertEqual([x["id"] for x in DR.worklist(self.conn, self.clinic, now=day())["waiting"]], [])      # 0.151: n waits on the perinatal list instead
        self.assertEqual(DR.summary(self.conn, self.other, iso(0), iso(0))["reviews"], 0)
        for s_, e, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(D.DeathError) as cm:
                DR.summary(self.conn, self.clinic, s_, e)
            self.assertIn(words, str(cm.exception))
        DR.strike_review(self.conn, self.clinic, self.user(), r, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(DR.worklist(self.conn, self.clinic, now=day())["actions"], [])
        D.strike(self.conn, self.clinic, self.user(), n, "wrong_person", now=day())
        self.conn.commit()
        self.assertEqual([x["id"] for x in DR.worklist(self.conn, self.clinic, now=day())["waiting"]], [m])     # a struck death drops out

    def test_a_death_with_no_mark_is_not_waiting(self):
        self.die(pid=2)
        self.assertEqual(DR.worklist(self.conn, self.clinic, now=day())["waiting"], [])

    def test_privacy(self):
        d = self.maternal()
        r = self.review(d, group=3, factors="Dr Named was late")
        DR.add_action(self.conn, self.clinic, self.user(), r, "A", "M", iso(3), now=day())
        self.conn.commit()
        self.assertEqual(privacy.CHILD["death_reviews"], ("death_id", "deaths"))
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT summary, factors FROM death_reviews").fetchone()[:], ("Removed", ""))


class Database(Svc):
    def test_checks(self):
        d = self.maternal()
        r = self.review(d, group=3)
        cols = "clinic_id, death_id, reviewed_on, summary, delay_seeking, delay_reaching, delay_receiving, avoidable, recorded_by"
        ok = [1, d, iso(0), "S", "no", "no", "no", "no", self.user()["id"]]
        with self.assertRaises(Exception):
            self.conn.execute(f"INSERT INTO death_reviews({cols}) VALUES (?,?,?,?,?,?,?,?,?)", ok)
        self.conn.rollback()
        DR.strike_review(self.conn, self.clinic, self.user(), r, "duplicate", now=day())
        self.conn.commit()
        for i, bad in ((3, ""), (4, "x"), (7, "maybe")):
            row = list(ok)
            row[i] = bad
            with self.assertRaises(Exception):
                self.conn.execute(f"INSERT INTO death_reviews({cols}) VALUES (?,?,?,?,?,?,?,?,?)", row)
            self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute(f"INSERT INTO death_reviews({cols}, icd_mm_group) VALUES (?,?,?,?,?,?,?,?,?,?)", ok + [10])
        self.conn.rollback()
        for sql in ("INSERT INTO death_review_actions(clinic_id, review_id, action, owner, due_on, status) VALUES (1, ?, 'A', 'M', '2026-12-31', 'done')",
                    "INSERT INTO death_review_actions(clinic_id, review_id, action, owner, due_on) VALUES (1, ?, '', 'M', '2026-12-31')"):
            with self.assertRaises(Exception):
                self.conn.execute(sql, (r,))
            self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        d = self.maternal()
        dent = self.login("dent")
        page = self.page(dent, "/deaths/patient/1")
        for word in ("Death review", "Cause group (ICD-MM)", "Delay in reaching care", "Record the review"):
            self.assertIn(word, page)
        self.assertIn("Ama Mensah", self.page(dent, "/deaths/reviews"))
        self.post(dent, f"/deaths/{d}/review", {"reviewed_on": "", "summary": "<b>s</b>", "icd_mm_group": "3", "delay_seeking": "no", "delay_reaching": "yes",
                                               "delay_receiving": "no", "avoidable": "yes", "factors": ""})
        r = self.conn.execute("SELECT id, icd_mm_group, delay_reaching FROM death_reviews").fetchone()
        self.assertEqual(tuple(r)[1:], (3, "yes"))
        bad = self.post(dent, f"/deaths/{d}/review", {"summary": "s", "icd_mm_group": "x", "delay_seeking": "no", "delay_reaching": "no", "delay_receiving": "no",
                                                     "avoidable": "yes"}, follow_redirects=True)
        self.assertIn("already been reviewed", bad.get_data(as_text=True))
        self.post(dent, f"/deaths/review/{r['id']}/action", {"action": "Stock blood", "owner": "Lab", "due_on": iso(400)})
        a = self.conn.execute("SELECT id FROM death_review_actions").fetchone()[0]
        page = self.page(dent, "/deaths/patient/1")
        for word in ("&lt;b&gt;s&lt;/b&gt;", "Obstetric haemorrhage", "Direct maternal death", "Delay in reaching care", "Stock blood"):
            self.assertIn(word, page)
        self.assertIn("Stock blood", self.page(dent, "/deaths/reviews"))
        r2 = self.post(dent, f"/deaths/action/{a}/close", {"status": "done", "back": "list"})
        self.assertIn("/deaths/reviews", r2.headers["Location"])
        self.assertEqual(self.conn.execute("SELECT status FROM death_review_actions").fetchone()[0], "done")
        self.post(dent, f"/deaths/review/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM death_reviews").fetchone()[0], "duplicate")
        for url in (f"/deaths/9999/review", "/deaths/review/9999/strike", "/deaths/review/9999/action", "/deaths/action/9999/close"):
            self.assertEqual(self.post(dent, url, {"reason": "duplicate"}).status_code, 404, url)
        self.assertIn("/deaths/reviews", self.page(dent, "/deaths"))
