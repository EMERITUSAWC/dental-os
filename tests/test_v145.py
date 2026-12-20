"""v0.145: perinatal death review. A stillbirth recorded with a delivery or a baby's death in the first 28 days is reviewed once: timing, ICD-PM
cause group and mother's condition, the three delays, avoidability, and actions; a list of what waits for review; a summary of the reviews held.
All data here is made up."""
from tests.test_v143 import Svc as Base, NO
from tests.test_v116 import baby
from tests.test_v115 import day, iso
from dental_os.services import deathreview as DR, deaths as D, perinatal as PN, privacy


class Svc(Base):
    def stillbirth(self):
        self.book(weeks=36, at=-1)
        self.deliver(babies=[baby(outcome="stillbirth", apgar1=None, apgar5=None)], at=iso(-1) + " 06:00")
        return self.conn.execute("SELECT id FROM births WHERE outcome = 'stillbirth'").fetchone()[0]

    def newborn_death(self):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-5),))
        self.conn.commit()
        return self.die(pid=2, at=iso(-1) + " 08:00")

    def preview(self, user="dent", timing="antepartum", group="A3", maternal="M1", **kw):
        r = PN.add_review(self.conn, self.clinic, self.user(user), kw.pop("summary", "No fetal heart at admission."), timing, group, maternal, "yes",
                          kw.pop("delays", {**NO, "delay_seeking": "yes"}), now=day(), **kw)
        self.conn.commit()
        return r

    def prefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM perinatal_reviews ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM perinatal_review_actions ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(D.DeathError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM perinatal_reviews ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM perinatal_review_actions ORDER BY id")], snap)
        return str(cm.exception)


class Review(Svc):
    def test_a_stillbirth(self):
        b = self.stillbirth()
        r = self.preview(birth_id=b, factors=" Came late ")
        row = self.conn.execute("SELECT * FROM perinatal_reviews WHERE id = ?", (r,)).fetchone()
        self.assertEqual((row["birth_id"], row["death_id"], row["timing"], row["icd_pm"], row["maternal_condition"], row["delay_seeking"], row["factors"], row["reviewed_on"]),
                         (b, None, "antepartum", "A3", "M1", "yes", "Came late", iso(0)))
        self.conn.execute("UPDATE perinatal_reviews SET delay_reaching = 'unknown' WHERE id = ?", (r,))
        self.conn.commit()
        c = PN.for_case(self.conn, self.clinic, birth_id=b, now=day())
        self.assertEqual((c["standing"]["id"], c["standing"]["delays"], c["case"]["weight_g"]), (r, ["delay_seeking"], 3200))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'perinatal_review.record'").fetchone()[0], "A3")
        self.assertIn("already been reviewed", self.prefused(PN.add_review, self.user(), "S", "intrapartum", "I3", "M5", "no", NO, birth_id=b))

    def test_a_newborn_death(self):
        d = self.newborn_death()
        r = self.preview(death_id=d, timing="neonatal", group="N9", maternal="M5")
        self.assertEqual(self.conn.execute("SELECT death_id, icd_pm FROM perinatal_reviews WHERE id = ?", (r,)).fetchone()[:], (d, "N9"))
        self.assertEqual(PN.for_case(self.conn, self.clinic, death_id=d)["standing"]["id"], r)
        PN.strike_review(self.conn, self.clinic, self.user(), r, "wrong_value", now=day())
        self.conn.commit()
        r2 = self.preview(death_id=d, timing="neonatal", group="N6", maternal="M5")           # a struck review can be done again
        self.assertEqual(PN.for_case(self.conn, self.clinic, death_id=d)["standing"]["id"], r2)

    def test_the_rules(self):
        b = self.stillbirth()
        d = self.newborn_death()
        u = self.user()
        for args, kw, words in (((u, "S", "antepartum", "A3", "M1", "yes", NO), {}, "one stillbirth or one newborn"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", NO), {"birth_id": b, "death_id": d}, "one stillbirth or one newborn"),
                                ((u, "S", "neonatal", "N9", "M1", "yes", NO), {"birth_id": b}, "before or during labour"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", NO), {"death_id": d}, "before or during labour"),
                                ((u, "S", "antepartum", "I3", "M1", "yes", NO), {"birth_id": b}, "for the time"),
                                ((u, "S", "intrapartum", "A3", "M1", "yes", NO), {"birth_id": b}, "for the time"),
                                ((u, "S", "later", "A3", "M1", "yes", NO), {"birth_id": b}, "when the baby died"),
                                ((u, "S", "antepartum", "A7", "M1", "yes", NO), {"birth_id": b}, "cause group, from the list"),
                                ((u, "S", "antepartum", "A3", "M6", "yes", NO), {"birth_id": b}, "mother's condition"),
                                ((u, "S", "antepartum", "A3", "M1", "maybe", NO), {"birth_id": b}, "avoidable"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", {"delay_seeking": "no"}), {"birth_id": b}, "three delays"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", {**NO, "delay_reaching": "x"}), {"birth_id": b}, "three delays"),
                                ((u, " ", "antepartum", "A3", "M1", "yes", NO), {"birth_id": b}, "summary"),
                                ((u, "x" * 1001, "antepartum", "A3", "M1", "yes", NO), {"birth_id": b}, "1000 characters"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", NO), {"birth_id": b, "factors": "x" * 501}, "500 characters"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", NO), {"birth_id": b, "reviewed_on": iso(1)}, "future"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", NO), {"birth_id": b, "reviewed_on": iso(-2)}, "before the death"),
                                ((u, "S", "neonatal", "N9", "M1", "yes", NO), {"death_id": d, "reviewed_on": iso(-2)}, "before the death"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", NO), {"birth_id": b, "reviewed_on": "today"}, "2026-12-31"),
                                ((self.user("asst"), "S", "antepartum", "A3", "M1", "yes", NO), {"birth_id": b}, "dentist or a manager"),
                                ((u, "S", "antepartum", "A3", "M1", "yes", NO), {"birth_id": 9999}, "stillbirth was not found"),
                                ((u, "S", "neonatal", "N9", "M1", "yes", NO), {"death_id": 9999}, "newborn death was not found")):
            self.assertIn(words, self.prefused(PN.add_review, *args, **kw), (args[1:], kw))
        self.preview(birth_id=b, reviewed_on=iso(-1))

    def test_only_stillbirths_and_newborn_deaths(self):
        self.book(weeks=36, at=-1)
        self.deliver(at=iso(-1) + " 06:00")
        live = self.conn.execute("SELECT id FROM births").fetchone()[0]
        self.assertIn("stillbirth was not found", self.prefused(PN.add_review, self.user(), "S", "antepartum", "A3", "M1", "yes", NO, birth_id=live))
        adult = self.die(pid=2)
        self.assertEqual(PN.worklist(self.conn, self.clinic, now=day())["waiting"], [])          # a live birth and an adult death wait for nothing here
        self.assertIn("newborn death was not found", self.prefused(PN.add_review, self.user(), "S", "neonatal", "N9", "M1", "yes", NO, death_id=adult))
        D.strike(self.conn, self.clinic, self.user(), adult, "wrong_person", now=day())
        self.conn.commit()
        d = self.newborn_death()
        D.strike(self.conn, self.clinic, self.user(), d, "wrong_value", now=day())
        self.conn.commit()
        self.assertIn("newborn death was not found", self.prefused(PN.add_review, self.user(), "S", "neonatal", "N9", "M1", "yes", NO, death_id=d))

    def test_strike_and_actions(self):
        b = self.stillbirth()
        r = self.preview(birth_id=b)
        u = self.user()
        for args, words in (((u, r, " ", "M", iso(5)), "what is to be done"), ((u, r, "A", " ", iso(5)), "who owns"), ((u, r, "x" * 201, "M", iso(5)), "200"),
                            ((u, r, "A", "x" * 101, iso(5)), "100"), ((u, r, "A", "M", "soon"), "2026-12-31"), ((u, r, "A", "M", iso(-1)), "before the review"),
                            ((self.user("asst"), r, "A", "M", iso(5)), "dentist or a manager"), ((u, 9999, "A", "M", iso(5)), "not found")):
            self.assertIn(words, self.prefused(PN.add_action, *args), args[2:])
        a = PN.add_action(self.conn, self.clinic, u, r, " Check fetal heart at every visit ", " Midwife in charge ", iso(0), now=day())
        a2 = PN.add_action(self.conn, self.clinic, u, r, "B", "M", iso(2), now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT action, owner FROM perinatal_review_actions WHERE id = ?", (a,)).fetchone()[:], ("Check fetal heart at every visit", "Midwife in charge"))
        self.assertEqual([x["overdue"] for x in PN.for_case(self.conn, self.clinic, birth_id=b, now=day())["standing"]["actions"]], [False, False])
        self.assertEqual([x["overdue"] for x in PN.for_case(self.conn, self.clinic, birth_id=b, now=day(1))["standing"]["actions"]], [True, False])
        for args, words in (((u, a, "open"), "done or dropped"), ((self.user("asst"), a, "done"), "dentist or a manager"), ((u, 9999, "done"), "not found")):
            self.assertIn(words, self.prefused(PN.close_action, *args))
        PN.close_action(self.conn, self.clinic, u, a, "done", now=day())
        self.conn.commit()
        self.assertIn("already closed", self.prefused(PN.close_action, u, a, "dropped"))
        self.assertEqual(self.conn.execute("SELECT status, closed_on, closed_by FROM perinatal_review_actions WHERE id = ?", (a,)).fetchone()[:], ("done", iso(0), u["id"]))
        self.assertEqual([x["id"] for x in PN.worklist(self.conn, self.clinic, now=day())["actions"]], [a2])
        self.assertIn("dentist or a manager", self.prefused(PN.strike_review, self.user("asst"), r, "duplicate"))
        self.assertIn("from the list", self.prefused(PN.strike_review, u, r, "x"))
        PN.strike_review(self.conn, self.clinic, u, r, "wrong_value", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_at, voided_by FROM perinatal_reviews WHERE id = ?", (r,)).fetchone()[:], ("wrong_value", iso(0), u["id"]))
        self.assertIn("not found", self.prefused(PN.strike_review, u, r, "duplicate"))
        self.assertIn("not found", self.prefused(PN.add_action, u, r, "A", "M", iso(5)))
        self.assertEqual(PN.worklist(self.conn, self.clinic, now=day())["actions"], [])
        r2 = self.preview(birth_id=b, timing="intrapartum", group="I3")
        self.assertEqual([x["id"] for x in PN.for_case(self.conn, self.clinic, birth_id=b)["rows"]], [r2, r])


class Lists(Svc):
    def test_worklist_and_summary(self):
        d = self.newborn_death()                                       # died iso(-1) 08:00
        b = self.stillbirth()                                          # born iso(-1) 06:00, recorded after it
        w = PN.worklist(self.conn, self.clinic, now=day())
        self.assertEqual([(x["kind"], x["id"]) for x in w["waiting"]], [("stillbirth", b), ("neonatal", d)])
        self.assertEqual(w["waiting"][0]["name"], "Ama Mensah")
        self.assertEqual(DR.worklist(self.conn, self.clinic, now=day())["waiting"], [])    # newborn deaths are reviewed here, not on the maternal list
        self.assertEqual(PN.worklist(self.conn, self.other, now=day())["waiting"], [])
        r1 = self.preview(birth_id=b, delays={**NO, "delay_receiving": "yes", "delay_reaching": "unknown"})
        r2 = self.preview(death_id=d, timing="neonatal", group="N9", maternal="M5", delays=NO)
        PN.add_action(self.conn, self.clinic, self.user(), r1, "A", "M", iso(0), now=day())
        self.conn.commit()
        w = PN.worklist(self.conn, self.clinic, now=day(1))
        self.assertEqual((w["waiting"], w["overdue"]), ([], 1))
        self.assertEqual(PN.worklist(self.conn, self.clinic, now=day())["overdue"], 0)
        s = PN.summary(self.conn, self.clinic, iso(0), iso(0))
        self.assertEqual((s["reviews"], s["timings"], s["groups"]["A3"], s["groups"]["N9"], s["maternal"]["M1"], s["maternal"]["M5"], s["delays"], s["avoidable"]["yes"]),
                         (2, {"antepartum": 1, "intrapartum": 0, "neonatal": 1}, 1, 1, 1, 1, {"delay_seeking": 0, "delay_reaching": 0, "delay_receiving": 1}, 2))
        PN.strike_review(self.conn, self.clinic, self.user(), r2, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(PN.summary(self.conn, self.clinic, iso(0), iso(0))["reviews"], 1)
        self.assertEqual([x["id"] for x in PN.worklist(self.conn, self.clinic, now=day())["waiting"]], [d])
        self.assertEqual(PN.summary(self.conn, self.clinic, iso(1), iso(1))["reviews"], 0)
        self.assertEqual(PN.summary(self.conn, self.other, iso(0), iso(0))["reviews"], 0)
        for s_, e, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(D.DeathError) as cm:
                PN.summary(self.conn, self.clinic, s_, e)
            self.assertIn(words, str(cm.exception))
        D.strike(self.conn, self.clinic, self.user(), d, "wrong_person", now=day())
        self.conn.commit()
        self.assertEqual(PN.worklist(self.conn, self.clinic, now=day())["waiting"], [])
        PN.strike_review(self.conn, self.clinic, self.user(), r1, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual([x["id"] for x in PN.worklist(self.conn, self.clinic, now=day())["waiting"]], [b])

    def test_a_maternal_death_still_waits_on_its_own_list(self):
        m = self.maternal()
        self.assertEqual([x["id"] for x in DR.worklist(self.conn, self.clinic, now=day())["waiting"]], [m])


class Database(Svc):
    def test_checks_and_privacy(self):
        b = self.stillbirth()
        d = self.newborn_death()
        cols = "clinic_id, birth_id, death_id, reviewed_on, summary, timing, icd_pm, maternal_condition, delay_seeking, delay_reaching, delay_receiving, avoidable, recorded_by"
        ok = [1, b, None, iso(0), "S", "antepartum", "A3", "M1", "no", "no", "no", "no", self.user()["id"]]
        self.conn.execute(f"INSERT INTO perinatal_reviews({cols}) VALUES ({','.join('?' * 13)})", ok)
        self.conn.commit()
        bad = []
        for i, v in ((1, None), (2, d), (5, "intrapartum"), (5, "neonatal"), (6, "N9"), (6, "A7"), (7, "M6"), (4, "")):
            row = list(ok)
            row[i] = v
            bad.append(row)
        bad.append(list(ok))                                              # a second standing review of the same stillbirth
        nb = list(ok)
        nb[1], nb[2], nb[5], nb[6] = None, d, "antepartum", "A3"
        bad.append(nb)
        for row in bad:
            with self.assertRaises(Exception, msg=row):
                self.conn.execute(f"INSERT INTO perinatal_reviews({cols}) VALUES ({','.join('?' * 13)})", row)
            self.conn.rollback()
        self.assertEqual(privacy.CHILD["perinatal_reviews"], ("death_id", "deaths"))
        r = self.preview(death_id=d, timing="neonatal", group="N6", maternal="M5", factors="Named nurse")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 2, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual({tuple(x) for x in self.conn.execute("SELECT summary, factors FROM perinatal_reviews")}, {("Removed", "")})


class Pages(Svc):
    def test_pages(self):
        b = self.stillbirth()
        d = self.newborn_death()
        dent = self.login("dent")
        self.assertIn(f"/antenatal/perinatal/stillbirth/{b}", self.page(dent, "/antenatal/patient/1"))
        self.assertIn(f"/antenatal/perinatal/newborn/{d}", self.page(dent, "/deaths/patient/2"))
        self.assertIn("/antenatal/perinatal", self.page(dent, "/antenatal"))
        board = self.page(dent, "/antenatal/perinatal")
        for word in ("Waiting for review", "Stillbirth", "Newborn death"):
            self.assertIn(word, board)
        page = self.page(dent, f"/antenatal/perinatal/stillbirth/{b}")
        for word in ("Antepartum hypoxia", "Complications of placenta, cord and membranes", "Record the review"):
            self.assertIn(word, page)
        self.assertNotIn("Low birth weight and prematurity", page)
        self.post(dent, f"/antenatal/perinatal/stillbirth/{b}/review", {"summary": "<b>s</b>", "timing": "intrapartum", "icd_pm": "I3", "maternal": "M3",
                                                                       "delay_seeking": "no", "delay_reaching": "no", "delay_receiving": "yes", "avoidable": "yes"})
        r = self.conn.execute("SELECT id, icd_pm, maternal_condition FROM perinatal_reviews").fetchone()
        self.assertEqual(tuple(r)[1:], ("I3", "M3"))
        bad = self.post(dent, f"/antenatal/perinatal/newborn/{d}/review", {"summary": "s", "timing": "neonatal", "icd_pm": "A3", "maternal": "M5",
                                                                           "delay_seeking": "no", "delay_reaching": "no", "delay_receiving": "no", "avoidable": "no"}, follow_redirects=True)
        self.assertIn("Pick a cause group for the time the baby died.", bad.get_data(as_text=True))
        self.post(dent, f"/antenatal/perinatal/review/{r['id']}/action", {"action": "Fetal heart every 30 minutes", "owner": "Labour ward", "due_on": iso(400)})
        a = self.conn.execute("SELECT id FROM perinatal_review_actions").fetchone()[0]
        page = self.page(dent, f"/antenatal/perinatal/stillbirth/{b}")
        for word in ("&lt;b&gt;s&lt;/b&gt;", "Acute intrapartum event", "Delay in receiving adequate care", "Fetal heart every 30 minutes"):
            self.assertIn(word, page)
        resp = self.post(dent, f"/antenatal/perinatal/action/{a}/close", {"status": "done", "back": "list"})
        self.assertIn("/antenatal/perinatal", resp.headers["Location"])
        self.post(dent, f"/antenatal/perinatal/review/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM perinatal_reviews").fetchone()[0], "duplicate")
        for url in ("/antenatal/perinatal/stillbirth/9999/review", "/antenatal/perinatal/newborn/9999/review", "/antenatal/perinatal/review/9999/strike",
                    "/antenatal/perinatal/review/9999/action", "/antenatal/perinatal/action/9999/close"):
            self.assertEqual(self.post(dent, url, {"reason": "duplicate"}).status_code, 404, url)
        self.assertEqual(dent.get("/antenatal/perinatal/stillbirth/9999").status_code, 404)
        self.assertEqual(dent.get(f"/antenatal/perinatal/newborn/{d + 100}").status_code, 404)
        self.assertNotEqual(self.login("desk").get("/antenatal/perinatal").status_code, 200)
