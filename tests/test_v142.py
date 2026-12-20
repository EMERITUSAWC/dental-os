"""v0.142: transfusions. Issue a unit that suits a person with a confirmed group, a two-person bedside check with the unit number typed from the bag,
a baseline set of observations within the hour before the start, observations at about 15 minutes and within the hour after the end, the four-hour
limit, and an end that is given, stopped for a reaction with its signs, or stopped for another reason. All data here is made up."""
import datetime

from tests.test_v141 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import bloodbank as BB, privacy, transfusion as TR


def at(minutes):
    return day() + datetime.timedelta(minutes=minutes)


def hm(minutes):
    return at(minutes).strftime("%Y-%m-%d %H:%M")


class Svc(Base):
    def ready(self, pid=1, number="U-1", abo="A", rhd="pos", product="red_cells"):
        self.grp(pid=pid, abo="A", rhd="pos", on=-5)
        self.grp(pid=pid, abo="A", rhd="pos", on=-1)
        return self.unit(number, product=product, abo=abo, rhd=rhd, expires=10)

    def issued(self, minute=0, **kw):
        u = self.ready(**kw)
        t = TR.issue(self.conn, self.clinic, self.user("asst"), kw.get("pid", 1), u, now=at(minute))
        self.conn.commit()
        return t, u

    def obs(self, t, minute, temp="36.8", now=None):
        o = TR.observe(self.conn, self.clinic, self.user("asst"), t, temp, 80, 120, 70, 16, hm(minute), now=at(now if now is not None else minute))
        self.conn.commit()
        return o

    def check(self, t, minute=5, number="U-1"):
        TR.bedside_check(self.conn, self.clinic, self.user("asst"), t, self.user("dent")["id"], number, now=at(minute))
        self.conn.commit()

    def running(self, start=10):
        t, u = self.issued()
        self.check(t)
        self.obs(t, start - 2)
        TR.start(self.conn, self.clinic, self.user("asst"), t, hm(start), now=at(start))
        self.conn.commit()
        return t, u

    def trefused(self, fn, *a, **kw):
        tabs = ("transfusions", "transfusion_observations", "blood_units")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", at(30))
        with self.assertRaises(BB.BloodError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Issue(Svc):
    def test_issue_rules(self):
        u = self.unit("U-1", abo="A", rhd="pos", expires=10)
        a = self.user("asst")
        self.assertIn("two samples", self.trefused(TR.issue, a, 1, u))
        self.grp(on=-5, rhd="neg")
        self.grp(on=-1, rhd="neg")
        self.assertIn("does not suit", self.trefused(TR.issue, a, 1, u))           # an RhD negative person
        old = self.unit("U-old", abo="A", rhd="neg", expires=0, received=-3)
        self.assertIn("expired", self.trefused(TR.issue, a, 1, old, now=at(24 * 60)))
        self.assertIn("not in stock", self.trefused(TR.issue, a, 1, 9999))
        self.assertIn("person was not found", self.trefused(TR.issue, a, 3, old))
        self.assertIn("clinical staff", self.trefused(TR.issue, self.user("desk"), 1, old))
        t = TR.issue(self.conn, self.clinic, a, 1, old, now=at(0))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT status FROM blood_units WHERE id = ?", (old,)).fetchone()[0], "issued")
        self.assertEqual(self.conn.execute("SELECT patient_id, unit_id, issued_at, issued_by, outcome FROM transfusions WHERE id = ?", (t,)).fetchone()[:],
                         (1, old, hm(0), a["id"], ""))
        self.assertIn("not in stock", self.trefused(TR.issue, a, 1, old))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'transfusion.issue'").fetchone()[0], "red_cells")

    def test_bedside_check(self):
        t, u = self.issued()
        a, d = self.user("asst"), self.user("dent")
        for args, words in (((a, t, d["id"], "U-2"), "does not match"), ((a, t, a["id"], "U-1"), "another person"),
                            ((a, t, self.user("desk")["id"], "U-1"), "second checker"), ((a, t, self.user("mgr2")["id"], "U-1"), "second checker"),
                            ((a, t, None, "U-1"), "second checker"), ((self.user("desk"), t, d["id"], "U-1"), "clinical staff"),
                            ((a, 9999, d["id"], "U-1"), "not found"), ((a, t, d["id"], "u-1"), "does not match")):
            self.assertIn(words, self.trefused(TR.bedside_check, *args), args[2:])
        self.assertIn("Check the unit at the bedside", self.trefused(TR.start, a, t, hm(10)))
        self.check(t, number=" U-1 ")
        self.assertEqual(self.conn.execute("SELECT checked_at, checked_by, second_checker FROM transfusions WHERE id = ?", (t,)).fetchone()[:], (hm(5), a["id"], d["id"]))
        self.assertIn("already been checked", self.trefused(TR.bedside_check, a, t, d["id"], "U-1"))

    def test_check_refused_when_group_no_longer_confirmed(self):
        t, u = self.issued()
        g = self.conn.execute("SELECT id FROM blood_groupings ORDER BY id DESC").fetchone()[0]
        BB.strike_grouping(self.conn, self.clinic, self.user(), g, "wrong_value", now=day())
        self.conn.commit()
        self.assertIn("two samples", self.trefused(TR.bedside_check, self.user("asst"), t, self.user("dent")["id"], "U-1"))


class Running(Svc):
    def test_start_needs_a_baseline(self):
        t, u = self.issued()
        self.check(t)
        a = self.user("asst")
        self.assertIn("baseline", self.trefused(TR.start, a, t, hm(10)))
        self.obs(t, -50, now=5)
        self.assertIn("baseline", self.trefused(TR.start, a, t, hm(30)))     # 80 minutes after the only set
        self.assertIn("baseline", self.trefused(TR.start, a, t, hm(11)))     # 61 minutes after the only set
        self.assertIn("clinical staff", self.trefused(TR.start, self.user("desk"), t, hm(10)))
        self.obs(t, 20, now=25)                                              # a set after the start time is not a baseline
        self.assertIn("baseline", self.trefused(TR.start, a, t, hm(15)))
        self.assertIn("before the bedside check", self.trefused(TR.start, a, t, hm(4)))
        self.assertIn("future", self.trefused(TR.start, a, t, hm(40)))
        self.assertIn("2026-12-31", self.trefused(TR.start, a, t, "now"))
        TR.start(self.conn, self.clinic, a, t, hm(10), now=at(30))          # 60 minutes after the set: still within the hour
        self.conn.commit()
        self.assertIn("already started", self.trefused(TR.start, a, t, hm(10)))
        self.assertIn("already started", self.trefused(TR.not_used, a, t))

    def test_observations(self):
        t, u = self.issued()
        a = self.user("asst")
        good = ("36.8", 80, 120, 70, 16)
        for vals, kw, words in ((("hot", 80, 120, 70, 16), {}, "temperature"), (("50", 80, 120, 70, 16), {}, "temperature"), (("45.1", 80, 120, 70, 16), {}, "temperature"),
                                (("36.8", 10, 120, 70, 16), {}, "pulse"), (("36.8", "80", 120, 70, 16), {}, "pulse"),
                                (("36.8", 80, 301, 70, 16), {}, "systolic"), (("36.8", 80, 120, 201, 16), {}, "diastolic"),
                                (("36.8", 80, 120, 120, 16), {}, "lower blood pressure"), (("36.8", 80, 120, 70, 3), {}, "breathing rate"),
                                (good, {"taken_at": hm(-61)}, "before this unit was issued"), (good, {"taken_at": hm(31)}, "future"),
                                (good, {"taken_at": "x"}, "2026-12-31")):
            self.assertIn(words, self.trefused(TR.observe, a, t, *vals, **kw), (vals, kw))
        o = TR.observe(self.conn, self.clinic, a, t, "37.25", 90, 110, 60, 18, hm(-60), now=at(30))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT taken_at, temperature, pulse, systolic, diastolic, resp_rate FROM transfusion_observations WHERE id = ?", (o,)).fetchone()[:],
                         (hm(-60), 37.2 if round(37.25, 1) == 37.2 else 37.3, 90, 110, 60, 18))
        self.assertIn("clinical staff", self.trefused(TR.observe, self.user("desk"), t, *good))

    def test_finish(self):
        t, u = self.running()
        a = self.user("asst")
        for args, kw, words in (((a, t, "done"), {}, "how the transfusion ended"), ((a, t, "stopped_reaction"), {}, "at least one sign"),
                                ((a, t, "stopped_reaction", ["sneezing"]), {}, "from the list"), ((a, t, "given", ["fever"]), {}, "go with a transfusion stopped"),
                                ((a, t, "stopped_other"), {}, "Say why"), ((a, t, "given"), {"ended_at": hm(9)}, "before the start"),
                                ((a, t, "given"), {"note": "x" * 301}, "300 characters")):
            self.assertIn(words, self.trefused(TR.finish, *args, **kw), (args[2:], kw))
        self.assertIn("clinical staff", self.trefused(TR.finish, self.user("desk"), t, "given"))
        TR.finish(self.conn, self.clinic, a, t, "stopped_reaction", ["rigors", "fever"], hm(25), " Shivering ", now=at(30))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT ended_at, outcome, reaction_signs, note FROM transfusions WHERE id = ?", (t,)).fetchone()[:],
                         (hm(25), "stopped_reaction", "fever,rigors", "Shivering"))
        self.assertEqual(self.conn.execute("SELECT status FROM blood_units WHERE id = ?", (u,)).fetchone()[0], "transfused")
        self.assertIn("already finished", self.trefused(TR.finish, a, t, "given"))
        self.assertEqual(TR.for_patient(self.conn, self.clinic, 1, now=at(30))[0]["missing"], ["fifteen"])   # ended before 15 minutes were up
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'transfusion.finish'").fetchone()[0], "stopped_reaction")
        t2, u2 = self.issued(number="U-2")
        self.assertIn("not started", self.trefused(TR.finish, a, t2, "given"))

    def test_not_used(self):
        t, u = self.issued()
        a = self.user("asst")
        self.assertIn("300 characters", self.trefused(TR.not_used, a, t, "x" * 301))
        self.assertIn("clinical staff", self.trefused(TR.not_used, self.user("desk"), t))
        TR.not_used(self.conn, self.clinic, a, t, "Patient refused", now=at(20))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT status, discard_reason, discarded_on FROM blood_units WHERE id = ?", (u,)).fetchone()[:],
                         ("discarded", "returned_late", iso(0)))
        self.assertIn("already finished", self.trefused(TR.not_used, a, t))
        self.assertIn("not used", self.trefused(TR.observe, a, t, "36.8", 80, 120, 70, 16))
        self.assertEqual(TR.for_patient(self.conn, self.clinic, 1, now=at(300))[0]["over_limit"], False)


class Flags(Svc):
    def test_missing_and_over_limit(self):
        t, u = self.running(start=10)
        show = lambda m: TR.for_patient(self.conn, self.clinic, 1, now=at(m))[0]
        self.assertEqual((show(30)["missing"], show(30)["step"]), ([], "running"))
        self.assertEqual(show(41)["missing"], ["fifteen"])
        self.obs(t, 19, now=45)                                         # 9 minutes in: too early to count as the 15-minute set
        self.obs(t, 20 + 21, now=45)                                    # 31 minutes in: too late to count as the 15-minute set
        self.assertEqual(show(45)["missing"], ["fifteen"])
        self.obs(t, 20, now=45)                                         # 10 minutes in: counts
        self.assertEqual(show(45)["missing"], [])
        self.assertFalse(show(240)["over_limit"])
        self.assertTrue(show(241)["over_limit"])
        TR.finish(self.conn, self.clinic, self.user("asst"), t, "given", ended_at=hm(130), now=at(130))
        self.conn.commit()
        self.assertEqual(show(190)["missing"], [])
        self.assertEqual(show(191)["missing"], ["end"])
        self.assertFalse(show(500)["over_limit"])
        self.assertEqual([x["id"] for x in TR.board(self.conn, self.clinic, now=at(191))], [t])
        self.obs(t, 190, now=191)
        self.assertEqual(show(191)["missing"], [])
        self.assertEqual(TR.board(self.conn, self.clinic, now=at(191)), [])
        t2, u2 = self.issued(number="U-2", minute=200)
        b = TR.board(self.conn, self.clinic, now=at(210))
        self.assertEqual([(x["id"], x["step"], x["name"]) for x in b], [(t2, "check", "Ama Mensah")])
        self.assertEqual(TR.board(self.conn, self.other, now=at(210)), [])

    def test_over_limit_when_finished_late(self):
        t, u = self.running(start=10)
        TR.finish(self.conn, self.clinic, self.user("asst"), t, "given", ended_at=hm(241), now=at(245))
        self.conn.commit()
        r = TR.for_patient(self.conn, self.clinic, 1, now=at(300))[0]
        self.assertEqual((r["over_limit"], r["minutes"]), (True, 241))


class Database(Svc):
    def test_checks_and_privacy(self):
        t, u = self.issued()
        for sql in ("UPDATE transfusions SET started_at = '2026-12-08 10:00'", "UPDATE transfusions SET checked_at = '2026-12-08 10:00'",
                    "UPDATE transfusions SET outcome = 'given'", "UPDATE transfusions SET reaction_signs = 'fever'",
                    f"INSERT INTO transfusions(clinic_id, patient_id, unit_id, issued_at, issued_by) VALUES (1, 2, {u}, '2026-12-08 10:00', 1)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        a = self.user("asst")["id"]
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE transfusions SET checked_at = '2026-12-08 10:00', checked_by = ?, second_checker = ?", (a, a))
        self.conn.rollback()
        self.assertIn("transfusions", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["transfusion_observations"], ("transfusion_id", "transfusions"))
        TR.not_used(self.conn, self.clinic, self.user("asst"), t, "Named nurse", now=at(10))
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT note FROM transfusions").fetchone()[0], "")


class Pages(Svc):
    def test_pages(self):
        self.grp(on=-5)
        self.grp(on=-1)
        u = BB.receive_unit(self.conn, self.clinic, self.user("asst"), "<i>U9</i>", "red_cells", "A", "pos", iso(400), iso(0), now=day())
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("Issue for this person", self.page(asst, "/blood/patient/1"))
        self.post(asst, "/blood/patient/1/issue", {"unit_id": str(u)})
        t = self.conn.execute("SELECT id FROM transfusions").fetchone()[0]
        page = self.page(asst, "/blood/patient/1")
        for word in ("Waiting for the bedside check", "Record the bedside check", "Dent"):
            self.assertIn(word, page)
        self.assertIn("/blood/patient/1", self.page(asst, "/blood/transfusions"))
        bad = self.post(asst, f"/blood/transfusion/{t}/check", {"unit_number": "U9", "second": str(self.user("dent")["id"])}, follow_redirects=True)
        self.assertIn("does not match", bad.get_data(as_text=True))
        self.post(asst, f"/blood/transfusion/{t}/check", {"unit_number": "<i>U9</i>", "second": str(self.user("dent")["id"])})
        self.post(asst, f"/blood/transfusion/{t}/observe", {"temperature": "36.9", "pulse": "80", "systolic": "120", "diastolic": "70", "resp_rate": "16"})
        self.post(asst, f"/blood/transfusion/{t}/start", {})
        self.assertIsNotNone(self.conn.execute("SELECT started_at FROM transfusions").fetchone()[0])
        self.post(asst, f"/blood/transfusion/{t}/finish", {"outcome": "stopped_reaction", "signs": ["fever", "itching"], "note": "<b>n</b>"})
        page = self.page(asst, "/blood/patient/1")
        for word in ("Stopped: suspected reaction", "Itching or rash", "&lt;b&gt;n&lt;/b&gt;", "&lt;i&gt;U9&lt;/i&gt;"):
            self.assertIn(word, page)
        for url in ("/blood/transfusion/9999/check", "/blood/transfusion/9999/observe", "/blood/transfusion/9999/start", "/blood/transfusion/9999/finish",
                    "/blood/transfusion/9999/not-used", "/blood/patient/3/issue"):
            self.assertEqual(self.post(asst, url, {"unit_id": "1"}).status_code, 404, url)
        self.assertNotEqual(self.login("desk").get("/blood/transfusions").status_code, 200)
