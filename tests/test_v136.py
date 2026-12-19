"""v0.136: the WHO Labour Care Guide. A labour record from the active first stage, observations with the Guide's alert criteria, the cervical
dilatation time limits (6, 5, 3, 2.5 and 2 hours at 5 to 9 cm), the second-stage limit (3 hours for a first birth, 2 after a birth before), and
when the next fetal heart rate is due. All data here is made up."""
import datetime

from tests.test_v116 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import labour as LB, maternity as M, privacy


def at(h, m=0, n=0):
    return f"{iso(n)} {h:02d}:{m:02d}"


def mins(n):
    return day() + datetime.timedelta(minutes=n)


class Svc(Base):
    def labour(self, para=1, active=None, **kw):
        g = M.book(self.conn, self.clinic, self.user(), 1, para + 1, para, lmp=iso(-275), now=day())
        lid = LB.start(self.conn, self.clinic, self.user(), 1, active_from=active or at(6), now=day(), **kw)
        self.conn.commit()
        return g, lid

    def obs(self, lid, when=None, now=None, user="dent", **readings):
        o = LB.observe(self.conn, self.clinic, self.user(user), lid, readings, at=when, now=now or day())
        self.conn.commit()
        return o

    def lrefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM labour_records ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM labour_observations ORDER BY id")]
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM labour_records ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM labour_observations ORDER BY id")], snap)
        return str(cm.exception)

    def view(self, now=None):
        return LB.for_patient(self.conn, self.clinic, 1, now=now or day())


class Start(Svc):
    def test_start(self):
        g, lid = self.labour(membranes_at=at(5), risk_factors=" Previous caesarean ")
        r = self.conn.execute("SELECT * FROM labour_records WHERE id = ?", (lid,)).fetchone()
        self.assertEqual((r["pregnancy_id"], r["active_from"], r["membranes_at"], r["risk_factors"], r["started_by"]),
                         (g, at(6), at(5), "Previous caesarean", self.user()["id"]))
        self.assertIn("already open", self.lrefused(LB.start, self.conn, self.clinic, self.user(), 1, now=day()))
        v = self.view()
        self.assertEqual((v["open"]["id"], v["can_start"]), (lid, False))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'labour.start'").fetchone()[0], 1)

    def test_who_can_start(self):
        self.assertIn("No pregnancy", self.lrefused(LB.start, self.conn, self.clinic, self.user(), 1, now=day()))
        self.assertIn("not found", self.lrefused(LB.start, self.conn, self.clinic, self.user(), 9999, now=day()))
        M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=iso(-275), now=day())
        self.conn.commit()
        for t, words in ((at(10, 1), "future"), ("06:00", "2026-12-31 14:30"), (iso(0) + " 6:00", "2026-12-31 14:30")):
            self.assertIn(words, self.lrefused(LB.start, self.conn, self.clinic, self.user(), 1, active_from=t, now=day()))
        self.assertIn("future", self.lrefused(LB.start, self.conn, self.clinic, self.user(), 1, membranes_at=at(11), now=day()))
        self.assertIn("300 characters", self.lrefused(LB.start, self.conn, self.clinic, self.user(), 1, risk_factors="x" * 301, now=day()))
        lid = LB.start(self.conn, self.clinic, self.user("asst"), 1, now=mins(0) + datetime.timedelta(seconds=30))
        self.assertEqual(self.conn.execute("SELECT active_from FROM labour_records WHERE id = ?", (lid,)).fetchone()[0], at(10))

    def test_membranes_second_stage_and_stop(self):
        g, lid = self.labour()
        LB.set_membranes(self.conn, self.clinic, self.user(), lid, at=at(7), now=day())
        self.conn.commit()
        self.assertIn("already recorded", self.lrefused(LB.set_membranes, self.conn, self.clinic, self.user(), lid, now=day()))
        self.assertIn("before the active", self.lrefused(LB.set_second_stage, self.conn, self.clinic, self.user(), lid, at=at(5, 59), now=day()))
        LB.set_second_stage(self.conn, self.clinic, self.user(), lid, at=at(9), now=day())
        self.conn.commit()
        self.assertIn("already recorded", self.lrefused(LB.set_second_stage, self.conn, self.clinic, self.user(), lid, now=day()))
        self.assertIn("dentist or a manager", self.lrefused(LB.stop, self.conn, self.clinic, self.user("asst"), lid, "transferred", now=day()))
        self.assertIn("from the list", self.lrefused(LB.stop, self.conn, self.clinic, self.user(), lid, "nope", now=day()))
        LB.stop(self.conn, self.clinic, self.user(), lid, "transferred", now=day())
        self.conn.commit()
        r = self.conn.execute("SELECT stopped_at, stop_reason, membranes_at, second_stage_from FROM labour_records WHERE id = ?", (lid,)).fetchone()
        self.assertEqual(r[:], (at(10), "transferred", at(7), at(9)))
        for fn, args in ((LB.stop, (lid, "other")), (LB.set_membranes, (lid,)), (LB.set_second_stage, (lid,)), (LB.observe, (lid, {"fhr": 140}))):
            self.assertIn("closed", self.lrefused(fn, self.conn, self.clinic, self.user(), *args, now=day()))
        self.assertIn("not found", self.lrefused(LB.stop, self.conn, self.clinic, self.user(), 9999, "other", now=day()))
        self.assertIn("not found", self.lrefused(LB.stop, self.conn, self.other, self.user("mgr2"), lid, "other", now=day()))
        v = self.view()
        self.assertEqual((v["open"], v["can_start"]), (None, True))
        self.labour_again = LB.start(self.conn, self.clinic, self.user(), 1, now=day())

    def test_a_delivery_closes_it(self):
        g, lid = self.labour()
        self.deliver(at=at(9))
        v = self.view()
        self.assertEqual((v["open"], v["can_start"], v["rows"][0]["open"]), (None, False, False))
        self.assertIn("closed", self.lrefused(LB.observe, self.conn, self.clinic, self.user(), lid, {"fhr": 140}, now=day()))
        self.assertEqual(LB.board(self.conn, self.clinic, now=day()), [])


class Observe(Svc):
    def test_a_full_set(self):
        g, lid = self.labour()
        o = self.obs(lid, when=at(7), companion="Y", pain_relief="D", oral_fluid="Y", posture="MO", fhr=140, deceleration="E", fluid="C", position="A",
                     caput=1, moulding=0, pulse=88, systolic=118, diastolic=76, temp="36.9", urine_protein="T", urine_acetone="0", contractions=4,
                     contraction_secs=45, cervix_cm=6, descent=3, oxytocin=" ", medicine="Paracetamol 1 g", iv_fluids="", assessment=" Normal ", plan="Review at 11")
        r = self.conn.execute("SELECT * FROM labour_observations WHERE id = ?", (o,)).fetchone()
        self.assertEqual((r["taken_at"], r["temp_tenths"], r["cervix_cm"], r["caput"], r["medicine"], r["assessment"], r["oxytocin"]),
                         (at(7), 369, 6, 1, "Paracetamol 1 g", "Normal", ""))
        self.assertEqual(self.view()["open"]["observations"][0]["alerts"], [])
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'labour.observe'").fetchone()[0], "0")

    def test_every_alert(self):
        g, lid = self.labour()
        o = self.obs(lid, companion="N", pain_relief="N", oral_fluid="N", posture="SP", fhr=109, deceleration="L", fluid="M+++", position="P", caput=3,
                     moulding=3, pulse=59, systolic=79, diastolic=70, temp="34.9", urine_protein="++", urine_acetone="+++", contractions=2, contraction_secs=19)
        alerts = self.view()["open"]["observations"][0]["alerts"]
        self.assertEqual(set(alerts), set(LB.ALERT_WORDS) - {"diastolic"})
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'labour.observe'").fetchone()[0], str(len(alerts)))

    def test_alert_edges(self):
        row = lambda **kw: LB.alerts_of({"get": lambda k: kw.get(k)})
        for key, low_ok, low_alert, high_ok, high_alert in (("fhr", 110, 109, 159, 160), ("pulse", 60, 59, 119, 120), ("systolic", 80, 79, 139, 140),
                                                            ("temp_tenths", 350, 349, 374, 375), ("contractions", 3, 2, 5, 6), ("contraction_secs", 20, 19, 60, 61)):
            self.assertEqual((row(**{key: low_ok}), row(**{key: low_alert}), row(**{key: high_ok}), row(**{key: high_alert})), ([], [key], [], [key]), key)
        self.assertEqual((row(diastolic=89), row(diastolic=90)), ([], ["diastolic"]))
        self.assertEqual([row(fluid=f) for f in ("I", "C", "M+", "M++", "M+++", "B")], [[], [], [], [], ["fluid"], ["fluid"]])
        self.assertEqual([row(position=p) for p in ("A", "P", "T")], [[], ["position"], ["position"]])
        self.assertEqual([row(deceleration=d) for d in ("N", "E", "L", "V")], [[], [], ["deceleration"], []])
        self.assertEqual([row(urine_protein=u) for u in ("0", "T", "+", "++", "+++")], [[], [], [], ["urine_protein"], ["urine_protein"]])
        self.assertEqual([row(caput=c) for c in (0, 1, 2, 3)], [[], [], [], ["caput"]])
        self.assertEqual([row(moulding=c) for c in (2, 3)], [[], ["moulding"]])
        self.assertEqual([row(companion=c) for c in ("Y", "N", "D")], [[], ["companion"], []])
        self.assertEqual([row(posture=c) for c in ("MO", "SP")], [[], ["posture"]])
        self.assertEqual(row(contractions=0), ["contractions"])

    def test_readings_are_checked(self):
        g, lid = self.labour()
        bad = (({"fhr": 49}, "fetal heart"), ({"fhr": 241}, "fetal heart"), ({"fhr": "140"}, "fetal heart"), ({"pulse": 301}, "pulse"),
               ({"systolic": 120}, "both blood pressure"), ({"diastolic": 80}, "lower blood"), ({"systolic": 120, "diastolic": 120}, "lower blood"),
               ({"temp": "38,1"}, "temperature"), ({"cervix_cm": 11}, "cervical"), ({"descent": 6}, "descent"), ({"contractions": 11}, "contractions"),
               ({"contraction_secs": 301}, "seconds"), ({"caput": 4}, "caput"), ({"moulding": -1}, "moulding"), ({"fluid": "green"}, "from its list"),
               ({"companion": "yes"}, "from its list"), ({"urine_protein": "++++"}, "from its list"), ({"medicine": "x" * 101}, "100 characters"),
               ({"plan": "x" * 301}, "300 characters"), ({}, "at least one"), ({"fhr": None, "assessment": "  "}, "at least one"),
               ({"weight": 60}, "from the form"))
        for readings, words in bad:
            self.assertIn(words, self.lrefused(LB.observe, self.conn, self.clinic, self.user(), lid, readings, now=day()).lower(), readings)
        self.assertIn("from the form", self.lrefused(LB.observe, self.conn, self.clinic, self.user(), lid, ["fhr"], now=day()))
        self.assertIn("before the active", self.lrefused(LB.observe, self.conn, self.clinic, self.user(), lid, {"fhr": 140}, at=at(5, 59), now=day()))
        self.assertIn("future", self.lrefused(LB.observe, self.conn, self.clinic, self.user(), lid, {"fhr": 140}, at=at(10, 1), now=day()))
        self.assertIn("not found", self.lrefused(LB.observe, self.conn, self.clinic, self.user(), 9999, {"fhr": 140}, now=day()))
        self.obs(lid, fhr=50, pulse=20, systolic=300, diastolic=200, cervix_cm=0, descent=0, contractions=0, contraction_secs=0, caput=0, moulding=0, temp="30")
        self.obs(lid, fhr=240, pulse=300, systolic=41, diastolic=40, cervix_cm=10, descent=5, contractions=10, contraction_secs=300, caput=3, moulding=3,
                 temp="45.0", oxytocin="x" * 100, assessment="x" * 300, when=at(6))

    def test_strike(self):
        g, lid = self.labour()
        o = self.obs(lid, user="asst", fhr=100)
        self.assertIn("recorded it", self.lrefused(LB.strike, self.conn, self.clinic, self.user("desk"), o, "duplicate", now=day()))
        self.assertIn("from the list", self.lrefused(LB.strike, self.conn, self.clinic, self.user("asst"), o, "x", now=day()))
        LB.strike(self.conn, self.clinic, self.user("asst"), o, "wrong_value", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_at, voided_by FROM labour_observations").fetchone()[:], ("wrong_value", iso(0), self.user("asst")["id"]))
        self.assertIn("not found", self.lrefused(LB.strike, self.conn, self.clinic, self.user(), o, "duplicate", now=day()))
        v = self.view()["open"]
        self.assertEqual((len(v["observations"]), v["latest_alerts"]), (1, []))


class Progress(Svc):
    def test_cervix_limits(self):
        g, lid = self.labour(active=at(0))
        self.obs(lid, when=at(0), cervix_cm=5)
        self.obs(lid, when=at(4), cervix_cm=5)
        self.assertFalse(self.view(now=mins(-241))["open"]["progress"]["alert"])        # 05:59, under 6 hours at 5 cm
        p = self.view(now=mins(-240))["open"]["progress"]                               # 06:00
        self.assertEqual((p["cervix"], p["since"], p["limit"], p["alert"]), (5, at(0), 360, True))
        self.obs(lid, when=at(6), cervix_cm=7)
        self.assertFalse(self.view(now=mins(-61))["open"]["progress"]["alert"])        # 2 hours 59 at 7 cm
        self.assertTrue(self.view(now=mins(-60))["open"]["progress"]["alert"])         # 3 hours at 7 cm
        self.assertEqual(LB.progress([{"cervix_cm": c, "taken_at": t} for c, t in ((8, at(0)), (8, at(2)))], LB.parse_dt(at(2, 30)))["alert"], True)
        self.assertEqual(LB.progress([{"cervix_cm": 8, "taken_at": at(0)}], LB.parse_dt(at(2, 29)))["alert"], False)
        self.assertEqual(LB.progress([{"cervix_cm": 9, "taken_at": at(0)}], LB.parse_dt(at(2)))["alert"], True)
        self.assertEqual(LB.progress([{"cervix_cm": 9, "taken_at": at(0)}], LB.parse_dt(at(1, 59)))["alert"], False)
        self.assertEqual(LB.progress([{"cervix_cm": 6, "taken_at": at(0)}], LB.parse_dt(at(5)))["alert"], True)
        self.assertEqual(LB.progress([{"cervix_cm": 7, "taken_at": at(0)}], LB.parse_dt(at(3)))["alert"], True)
        self.assertEqual(LB.progress([{"cervix_cm": 7, "taken_at": at(0)}], LB.parse_dt(at(2, 59)))["alert"], False)
        self.assertEqual(LB.progress([{"cervix_cm": 10, "taken_at": at(0)}], LB.parse_dt(at(9)))["alert"], False)
        self.assertEqual(LB.progress([{"cervix_cm": 4, "taken_at": at(0)}], LB.parse_dt(at(9)))["alert"], False)
        self.assertEqual(LB.progress([{"cervix_cm": None, "taken_at": at(0)}], LB.parse_dt(at(9)))["cervix"], None)
        rows = [{"cervix_cm": c, "taken_at": t} for c, t in ((5, at(0)), (None, at(1)), (5, at(2)))]
        self.assertEqual(LB.progress(rows, LB.parse_dt(at(6)))["since"], at(0))                 # a set without the cervix changes nothing
        rows = [{"cervix_cm": c, "taken_at": t} for c, t in ((6, at(0)), (5, at(1)))]
        self.assertEqual(LB.progress(rows, LB.parse_dt(at(6)))["since"], at(1))                 # a lower reading starts again from it

    def test_a_struck_reading_does_not_count(self):
        g, lid = self.labour(active=at(0))
        self.obs(lid, when=at(0), cervix_cm=5)
        o = self.obs(lid, when=at(5), cervix_cm=8)
        self.assertFalse(self.view(now=mins(-210))["open"]["progress"]["alert"])        # 06:30, 1.5 hours at 8 cm
        LB.strike(self.conn, self.clinic, self.user(), o, "wrong_value", now=day())
        self.conn.commit()
        self.assertTrue(self.view(now=mins(-210))["open"]["progress"]["alert"])         # 6.5 hours at 5 cm

    def test_second_stage(self):
        for para, limit in ((0, 180), (1, 120), (2, 120)):
            self.conn.execute("DELETE FROM labour_observations")
            self.conn.execute("DELETE FROM labour_records")
            self.conn.execute("DELETE FROM pregnancies")
            self.conn.commit()
            g, lid = self.labour(para=para, active=at(0))
            self.obs(lid, when=at(1), cervix_cm=5)
            LB.set_second_stage(self.conn, self.clinic, self.user(), lid, at=at(7), now=day())
            self.conn.commit()
            v = self.view(now=mins(limit - 180 - 1))["open"]
            self.assertEqual((v["second"]["limit"], v["second"]["alert"], v["progress"]["alert"]), (limit, False, False), para)
            self.assertTrue(self.view(now=mins(limit - 180))["open"]["second"]["alert"], para)

    def test_fetal_heart_due(self):
        g, lid = self.labour(active=at(9))
        d = self.view(now=mins(-30))["open"]["due"]
        self.assertEqual((d["fhr_due"], d["fhr_overdue"]), (at(9, 30), False))
        self.assertTrue(self.view(now=mins(-29))["open"]["due"]["fhr_overdue"])
        self.obs(lid, when=at(9, 50), fhr=140)
        self.obs(lid, when=at(9, 55), pulse=80)
        self.assertEqual(self.view()["open"]["due"]["fhr_due"], at(10, 20))
        LB.set_second_stage(self.conn, self.clinic, self.user(), lid, at=at(9, 52), now=day())
        self.conn.commit()
        self.assertEqual(self.view()["open"]["due"]["fhr_due"], at(9, 57))
        self.obs(lid, when=at(9, 58), fhr=150)
        self.assertEqual(self.view()["open"]["due"]["fhr_due"], at(10, 3))
        LB.stop(self.conn, self.clinic, self.user(), lid, "other", now=day())
        self.conn.commit()
        self.assertIsNone(self.view()["rows"][0]["due"])

    def test_second_stage_without_a_heart_rate(self):
        g, lid = self.labour(active=at(8))
        LB.set_second_stage(self.conn, self.clinic, self.user(), lid, at=at(9, 40), now=day())
        self.conn.commit()
        self.assertEqual(self.view()["open"]["due"]["fhr_due"], at(9, 45))


class Board(Svc):
    def test_board(self):
        self.conn.execute("UPDATE patients SET gender = 'Female', dob = '1995-01-01' WHERE id = 2")
        self.conn.commit()
        g, lid = self.labour(active=at(9, 50))
        M.book(self.conn, self.clinic, self.user(), 2, 1, 0, lmp=iso(-275), now=day())
        l2 = LB.start(self.conn, self.clinic, self.user(), 2, active_from=at(9, 45), now=day())
        self.conn.commit()
        self.obs(l2, when=at(9, 50), fhr=140)
        self.obs(lid, when=at(9, 55), fhr=170)
        rows = LB.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["patient_id"], r["attention"]) for r in rows], [(1, True), (2, False)])
        self.assertEqual(rows[0]["name"], "Ama Mensah")
        self.assertEqual(LB.board(self.conn, self.other, now=day()), [])
        LB.stop(self.conn, self.clinic, self.user(), lid, "not_in_labour", now=day())
        self.conn.commit()
        self.assertEqual([r["patient_id"] for r in LB.board(self.conn, self.clinic, now=day())], [2])
        self.assertTrue(LB.board(self.conn, self.clinic, now=mins(21))[0]["attention"])      # 10:21, heart rate due at 10:20


class Database(Svc):
    def test_checks_and_privacy(self):
        g, lid = self.labour()
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO labour_records(clinic_id, patient_id, pregnancy_id, active_from) VALUES (1, 1, ?, ?)", (g, at(7)))
        self.conn.rollback()
        for col, val in (("stop_reason", "other"), ("stopped_at", at(8))):
            with self.assertRaises(Exception):
                self.conn.execute(f"UPDATE labour_records SET {col} = ? WHERE id = ?", (val, lid))
            self.conn.rollback()
        base = "INSERT INTO labour_observations(clinic_id, labour_id, taken_at, {}) VALUES (1, ?, ?, ?)"
        for col, val in (("fhr", 49), ("deceleration", "X"), ("fluid", "M"), ("caput", 4), ("diastolic", 80), ("urine_protein", "1"), ("cervix_cm", 11),
                         ("descent", 6), ("posture", "LY"), ("void_reason", "duplicate")):
            with self.assertRaises(Exception):
                self.conn.execute(base.format(col), (lid, at(7), val))
            self.conn.rollback()
        self.assertIn("labour_records", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["labour_observations"], ("labour_id", "labour_records"))
        self.obs(lid, assessment="Named relative present", plan="Call Dr X")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT assessment, plan FROM labour_observations").fetchone()[:], ("", ""))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        M.book(self.conn, self.clinic, self.user(), 1, 2, 1, lmp=(today - datetime.timedelta(days=275)).isoformat())
        self.conn.commit()
        dent = self.login("dent")
        self.assertIn("/antenatal/labour/patient/1", self.page(dent, "/antenatal/patient/1"))
        self.assertIn("/antenatal/labour", self.page(dent, "/antenatal"))
        self.assertIn("Start the labour record", self.page(dent, "/antenatal/labour/patient/1"))
        self.post(dent, "/antenatal/labour/patient/1/start", {"active_from": "", "membranes_at": "", "risk_factors": "<i>r</i>"})
        lid = self.conn.execute("SELECT id FROM labour_records").fetchone()[0]
        self.post(dent, f"/antenatal/labour/{lid}/observe", {"at": "", "fhr": "170", "companion": "Y", "cervix_cm": "6", "caput": "0", "temp": "",
                                                              "plan": "<b>p</b>"})
        r = self.conn.execute("SELECT fhr, companion, cervix_cm, caput, plan FROM labour_observations").fetchone()
        self.assertEqual(r[:], (170, "Y", 6, 0, "<b>p</b>"))
        page = self.page(dent, "/antenatal/labour/patient/1")
        for word in ("Fetal heart rate", "&lt;b&gt;p&lt;/b&gt;", "&lt;i&gt;r&lt;/i&gt;", "Record the observations"):
            self.assertIn(word, page)
        self.assertIn("Ama Mensah", self.page(dent, "/antenatal/labour"))
        bad = self.post(dent, f"/antenatal/labour/{lid}/observe", {"fhr": "x"}, follow_redirects=True)
        self.assertIn("Give the fetal heart rate as a whole number", bad.get_data(as_text=True))
        self.post(dent, f"/antenatal/labour/{lid}/membranes", {"at": ""})
        self.post(dent, f"/antenatal/labour/{lid}/second-stage", {"at": ""})
        r = self.conn.execute("SELECT membranes_at IS NOT NULL, second_stage_from IS NOT NULL FROM labour_records").fetchone()
        self.assertEqual(tuple(r), (1, 1))
        oid = self.conn.execute("SELECT id FROM labour_observations").fetchone()[0]
        self.post(dent, f"/antenatal/labour/observation/{oid}/strike", {"reason": "duplicate"})
        self.post(dent, f"/antenatal/labour/{lid}/stop", {"reason": "transferred"})
        self.assertEqual(self.conn.execute("SELECT stop_reason FROM labour_records").fetchone()[0], "transferred")
        self.assertIn("No woman is in labour.", self.page(dent, "/antenatal/labour"))
        for url in ("/antenatal/labour/9999/observe", "/antenatal/labour/9999/stop", "/antenatal/labour/9999/membranes", "/antenatal/labour/9999/second-stage",
                    "/antenatal/labour/observation/9999/strike"):
            self.assertEqual(self.post(dent, url, {"reason": "other"}).status_code, 404, url)
        self.assertEqual(dent.get("/antenatal/labour/patient/9999").status_code, 404)
        self.assertNotEqual(self.login("desk").get("/antenatal/labour/patient/1").status_code, 200)
