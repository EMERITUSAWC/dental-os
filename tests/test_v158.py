"""v0.158: falls in hospital: the falls assessment for inpatients 65 or over and 50 to 64 with a condition (six parts; five or more is a good
one; due again weekly or after a fall), and each fall (checked before moving, signs of injury and safe handling, head injury, fast-track, a
medical examination within 12 hours or 30 minutes, harm); board and report (NICE NG249, NICE QS86, RCP National Audit of Inpatient Falls).
All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import falls as FA, merge, privacy, visits as V

ALL = list(FA.PARTS)


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1950-01-01' WHERE id IN (1, 2)")
        self.conn.commit()

    def person(self, dob="1940-01-01"):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Esi', 'Test', ?, '0200000000')",
                                (dob,)).lastrowid
        self.conn.commit()
        return pid

    def stay(self, pid=1, at=0, kind="inpatient"):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at))
        self.conn.commit()
        return vid

    def ass(self, vid, done=ALL, reason="", at=30, who="asst"):
        a = FA.assess(self.conn, self.clinic, self.user(who), vid, done, reason, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return a

    def fall(self, vid, checked=True, signs=False, moved=None, head=False, vulnerable=False, at=60):
        f = FA.record_fall(self.conn, self.clinic, self.user("asst"), vid, checked, signs, moved, head, vulnerable, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return f

    def exam(self, fid, harm="none", at=120, who="dent"):
        FA.examine(self.conn, self.clinic, self.user(who), fid, harm, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()

    def frefused(self, fn, *a, **kw):
        tabs = ("falls_assessments", "inpatient_falls")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", mins(3000))
        with self.assertRaises(FA.FallsError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Assess(Svc):
    def test_assess(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("clinical staff", self.frefused(FA.assess, self.user("desk"), vid, ALL))
        out = self.reg(pid=2, at=0)
        self.conn.commit()
        for v in (9999, True, str(vid), out):
            self.assertIn("going on", self.frefused(FA.assess, a, v, ALL))
        for done, words in ((["sight"], "from the list"), ("vision", "from the list"), ([None], "from the list"), ([], "at least one")):
            self.assertIn(words, self.frefused(FA.assess, a, vid, done))
        self.assertIn("80 characters", self.frefused(FA.assess, a, vid, ALL, "x" * 81))
        for at, words in (("soon", "2026-12-31 14:30"), (stamp(mins(-5)), "before the stay"), (stamp(mins(3001)), "future")):
            self.assertIn(words, self.frefused(FA.assess, a, vid, ALL, at=at))
        first = self.ass(vid, ["vision", "delirium"], reason="Parkinson's", at=30)
        r = self.conn.execute("SELECT * FROM falls_assessments WHERE id = ?", (first,)).fetchone()
        self.assertEqual((r["kind"], r["vision"], r["blood_pressure"], r["delirium"], r["reason"], r["assessed_at"], r["patient_id"]),
                         ("admission", 1, 0, 1, "", stamp(mins(30)), 1))
        self.assertIn("before the stay began or the last", self.frefused(FA.assess, a, vid, ALL, at=stamp(mins(20))))
        again = self.ass(vid, at=40)
        self.assertEqual(self.conn.execute("SELECT kind FROM falls_assessments WHERE id = ?", (again,)).fetchone()[0], "review")
        self.assertEqual([x[0] for x in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'falls.assess'")], ["2", "6"])

    def test_age(self):
        young = self.stay(self.person("1980-01-01"))
        mid = self.stay(self.person("1970-01-01"))
        nodob = self.stay(self.person(None))
        a = self.user("asst")
        self.assertIn("50 or over", self.frefused(FA.assess, a, young, ALL, "Stroke"))
        for reason in ("", "  ab "):
            self.assertIn("aged 50 to 64", self.frefused(FA.assess, a, mid, ALL, reason))
        self.assertIn("date of birth", self.frefused(FA.assess, a, nodob, ALL))
        self.ass(mid, reason="  Stroke,   weak  left leg ")
        self.assertEqual(self.conn.execute("SELECT reason FROM falls_assessments").fetchone()[0], "Stroke, weak left leg")
        turns_65 = self.stay(self.person("1961-12-08"))
        self.ass(turns_65)
        self.assertIn("aged 50 to 64", self.frefused(FA.assess, a, self.stay(self.person("1961-12-11")), ALL))


class Falls(Svc):
    def test_fall(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("clinical staff", self.frefused(FA.record_fall, self.user("desk"), vid, True, False, None, False))
        for args, words in (((None, False, None, False), "checked for injury"), ((True, "no", None, False), "fracture or a spinal"),
                            ((True, False, None, 0), "head injury"), ((True, True, None, False), "safe manual handling"),
                            ((True, False, True, False), "only when there were signs")):
            self.assertIn(words, self.frefused(FA.record_fall, a, vid, *args))
        self.assertIn("before the stay began", self.frefused(FA.record_fall, a, vid, True, False, None, False, at=stamp(mins(-1))))
        plain = self.fall(vid, at=60)
        r = self.conn.execute("SELECT * FROM inpatient_falls WHERE id = ?", (plain,)).fetchone()
        self.assertEqual((r["checked_first"], r["injury_signs"], r["moved_safely"], r["head_injury"], r["fast_track"], r["fell_at"]),
                         (1, 0, None, 0, 0, stamp(mins(60))))
        self.assertIn("already recorded at that minute", self.frefused(FA.record_fall, a, vid, True, False, None, False, at=stamp(mins(60))))
        signs = self.fall(vid, checked=False, signs=True, moved=False, at=70)
        head = self.fall(vid, head=True, at=80)
        frail = self.fall(vid, vulnerable=True, at=90)
        flags = [tuple(x) for x in self.conn.execute("SELECT checked_first, moved_safely, fast_track FROM inpatient_falls ORDER BY id")]
        self.assertEqual(flags, [(1, None, 0), (0, 0, 1), (1, None, 1), (1, None, 1)])
        self.assertEqual([x[0] for x in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'falls.fall'")], ["", "fast_track", "fast_track", "fast_track"])
        self.assertTrue(head and frail and signs)

    def test_examine(self):
        vid = self.stay()
        fid = self.fall(vid, at=60)
        self.assertIn("dentist or a manager", self.frefused(FA.examine, self.user("asst"), fid, "none"))
        self.assertIn("dentist or a manager", self.frefused(FA.examine, self.user("desk"), fid, "none"))
        d = self.user("dent")
        for f in (9999, True, str(fid)):
            self.assertIn("not found", self.frefused(FA.examine, d, f, "none"))
        with self.assertRaises(FA.FallsError):
            FA.examine(self.conn, self.other, self.user("mgr2"), fid, "none", now=mins(100))
        self.conn.rollback()
        for harm in ("bad", None):
            self.assertIn("harm", self.frefused(FA.examine, d, fid, harm))
        self.assertIn("before the fall", self.frefused(FA.examine, d, fid, "low", at=stamp(mins(59))))
        self.exam(fid, "moderate", at=200, who="mgr")
        r = self.conn.execute("SELECT examined_at, examined_by, harm FROM inpatient_falls").fetchone()
        self.assertEqual(tuple(r), (stamp(mins(200)), self.user("mgr")["id"], "moderate"))
        self.assertIn("already recorded", self.frefused(FA.examine, d, fid, "none"))
        self.assertEqual(FA.exam_due(self.conn.execute("SELECT * FROM inpatient_falls").fetchone()), mins(60 + 720))
        fast = self.fall(vid, head=True, at=300)
        self.assertEqual(FA.exam_due(self.conn.execute("SELECT * FROM inpatient_falls WHERE id = ?", (fast,)).fetchone()), mins(330))


class Board(Svc):
    def test_board(self):
        new = self.stay(1, at=0)
        mid = self.stay(self.person("1970-01-01"), at=0)
        done = self.stay(2, at=0)
        self.ass(done, at=10)
        b = FA.board(self.conn, self.clinic, now=mins(60))
        self.assertEqual(([v["id"] for v in b["unassessed"]], b["review_due"], b["exam_due"]), ([new], [], []))
        self.assertNotIn(mid, [v["id"] for v in b["unassessed"]])
        fid = self.fall(done, at=50)
        fast = self.fall(new, head=True, at=55)
        b = FA.board(self.conn, self.clinic, now=mins(90))
        self.assertEqual([(v["id"], v["after_fall"]) for v in b["review_due"]], [(done, True)])
        self.assertEqual([(f["id"], f["due"], f["overdue"]) for f in b["exam_due"]], [(fid, stamp(mins(50 + 720)), False), (fast, stamp(mins(85)), True)])
        self.exam(fid, at=95)
        self.ass(done, at=96)
        b = FA.board(self.conn, self.clinic, now=mins(100))
        self.assertEqual((b["review_due"], [f["id"] for f in b["exam_due"]]), ([], [fast]))
        week = FA.board(self.conn, self.clinic, now=mins(96 + 7 * 24 * 60 + 1))
        self.assertEqual([(v["id"], v["after_fall"], v["last"]) for v in week["review_due"]], [(done, False, stamp(mins(96)))])
        self.assertEqual(FA.board(self.conn, self.clinic, now=mins(96 + 7 * 24 * 60))["review_due"], [])
        V.finish(self.conn, self.clinic, 1, new, "home", now=mins(110))
        self.conn.commit()
        self.assertNotIn(new, [v["id"] for v in FA.board(self.conn, self.clinic, now=mins(120))["unassessed"]])
        self.assertEqual(FA.board(self.conn, self.other, now=mins(120)), {"unassessed": [], "review_due": [], "exam_due": []})
        page = FA.for_visit(self.conn, 1, done)
        self.assertEqual(([a["kind"] for a in page["assessments"]], [f["due"] for f in page["falls"]]), (["admission", "review"], [stamp(mins(770))]))


class Report(Svc):
    def test_report(self):
        empty = FA.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((empty["stays"], empty["assessed"], empty["good"], empty["falls"], empty["checked_first"], empty["examined_in_time"]),
                         (0, None, None, 0, None, None))
        s1, s2, s3 = self.stay(1), self.stay(2), self.stay(self.person())
        self.stay(self.person("1970-01-01"))
        self.ass(s1, ALL[:5])
        self.ass(s2, ALL[:4])
        self.ass(s2, ALL[:4], at=31)
        f1 = self.fall(s1, at=60)
        f2 = self.fall(s2, checked=False, signs=True, moved=True, at=70)
        f3 = self.fall(s3, head=True, at=80)
        self.exam(f1, "none", at=60 + 720)
        self.exam(f2, "severe", at=101)
        self.assertTrue(f3)
        r = FA.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual({k: r[k] for k in ("stays", "assessed", "good", "falls", "injury_signs", "head_injury", "checked_first", "examined_in_time",
                                             "not_examined")}, {"stays": 3, "assessed": 67, "good": 33, "falls": 3, "injury_signs": 1, "head_injury": 1,
                                                                "checked_first": 67, "examined_in_time": 33, "not_examined": 1})
        self.assertEqual(r["harm"], {"none": 1, "low": 0, "moderate": 0, "severe": 1, "death": 0})
        self.stay(self.person(), at=24 * 60)
        self.fall(s3, at=24 * 60)
        self.assertEqual((FA.report(self.conn, self.clinic, TODAY, TODAY)["stays"], FA.report(self.conn, self.clinic, TODAY, TODAY)["falls"]), (3, 3))
        self.assertEqual(FA.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["falls"], 1)
        self.assertEqual(FA.report(self.conn, self.other, TODAY, TODAY)["falls"], 0)
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(FA.FallsError) as cm:
                FA.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(FA.report(self.conn, self.clinic, "2025-12-07", TODAY)["falls"], 3)


class Database(Svc):
    def test_checks_privacy_merge(self):
        vid = self.stay(2)
        self.ass(vid, reason="", at=10)
        mid = self.stay(self.person("1970-01-01"))
        self.ass(mid, reason="Stroke", at=10)
        fid = self.fall(vid, at=60)
        for sql in ("UPDATE falls_assessments SET vision = 0, blood_pressure = 0, delirium = 0, medicines = 0, mobility = 0, continence = 0",
                    "UPDATE falls_assessments SET vision = 2", "UPDATE falls_assessments SET kind = 'other'",
                    "UPDATE inpatient_falls SET moved_safely = 1", "UPDATE inpatient_falls SET injury_signs = 1",
                    "UPDATE inpatient_falls SET head_injury = 1", "UPDATE inpatient_falls SET harm = 'none'",
                    "UPDATE inpatient_falls SET examined_at = '2026-12-08 11:30', examined_by = 1",
                    "UPDATE inpatient_falls SET examined_at = '2026-12-08 10:30', examined_by = 1, harm = 'none'",
                    "UPDATE inpatient_falls SET examined_at = '2026-12-08 11:30', examined_by = 1, harm = 'worse'"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        for sql in ("INSERT INTO falls_assessments(clinic_id, patient_id, visit_id, kind, vision, blood_pressure, delirium, medicines, mobility, continence, "
                    "assessed_at, assessed_by) SELECT clinic_id, patient_id, visit_id, 'admission', 1, 1, 1, 1, 1, 1, assessed_at, assessed_by FROM falls_assessments LIMIT 1",
                    "INSERT INTO inpatient_falls(clinic_id, patient_id, visit_id, fell_at, recorded_by, checked_first, injury_signs, head_injury, fast_track) "
                    "SELECT clinic_id, patient_id, visit_id, fell_at, recorded_by, 1, 0, 0, 0 FROM inpatient_falls"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertTrue(fid)
        for t in ("falls_assessments", "inpatient_falls"):
            self.assertIn(t, privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(80))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT patient_id FROM inpatient_falls")}, {1})
        mpid = self.conn.execute("SELECT patient_id FROM visits WHERE id = ?", (mid,)).fetchone()[0]
        V.finish(self.conn, self.clinic, 1, mid, "home", now=mins(80))
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], mpid, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(sorted(r[0] for r in self.conn.execute("SELECT reason FROM falls_assessments")), ["", "(removed)"])
        self.assertNotIn("Stroke", " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log")))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("/falls", self.page(asst, "/wards"))
        board = self.page(asst, "/falls")
        self.assertIn(f"/falls/visit/{vid}", board)
        self.assertIn("Record the assessment", self.page(asst, f"/falls/visit/{vid}"))
        bad = self.post(asst, f"/falls/visit/{vid}/assess", {}, follow_redirects=True)
        self.assertIn("Tick at least one part", bad.get_data(as_text=True))
        self.post(asst, f"/falls/visit/{vid}/assess", {"vision": "1", "mobility": "1", "continence": "1", "reason": "<b>x</b>"})
        r = self.conn.execute("SELECT vision, blood_pressure, mobility, continence, reason FROM falls_assessments").fetchone()
        self.assertEqual(tuple(r), (1, 0, 1, 1, ""))
        bad = self.post(asst, f"/falls/visit/{vid}/fall", {"checked_first": "yes", "injury_signs": "yes", "head_injury": "no"}, follow_redirects=True)
        self.assertIn("safe manual handling", bad.get_data(as_text=True))
        self.post(asst, f"/falls/visit/{vid}/fall", {"checked_first": "yes", "injury_signs": "no", "moved_safely": "yes", "head_injury": "no", "vulnerable": "1"})
        f = self.conn.execute("SELECT id, moved_safely, fast_track FROM inpatient_falls").fetchone()
        self.assertEqual(tuple(f)[1:], (None, 1))
        page = self.page(asst, f"/falls/visit/{vid}")
        self.assertIn("Fast-tracked", page)
        self.assertNotIn(f"/falls/fall/{f[0]}/examine", page)
        dent = self.login("dent")
        self.assertIn(f"/falls/fall/{f[0]}/examine", self.page(dent, f"/falls/visit/{vid}"))
        self.post(dent, f"/falls/fall/{f[0]}/examine", {"harm": "low"})
        self.assertEqual(self.conn.execute("SELECT harm FROM inpatient_falls").fetchone()[0], "low")
        self.assertIn("Low harm", self.page(dent, f"/falls/visit/{vid}"))
        self.assertIn("No fall is waiting", self.page(dent, "/falls"))
        for url in ("/falls/visit/9999/assess", "/falls/visit/9999/fall", "/falls/fall/9999/examine"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertEqual(dent.get("/falls/visit/9999").status_code, 404)
        self.assertIn("one year or less", self.page(dent, "/falls?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/falls").status_code, 200)


class Gaps(Svc):
    def test_edges(self):
        a, d = self.user("asst"), self.user("dent")
        done = self.stay(2)
        V.finish(self.conn, self.clinic, 1, done, "home", now=mins(5))
        self.conn.commit()
        self.assertIn("going on", self.frefused(FA.assess, a, done, ALL))
        vid = self.stay(1)
        self.assertIn("from the list", self.frefused(FA.assess, a, vid, {"vision": True}))
        self.assertIn("50 or over", self.frefused(FA.assess, a, self.stay(self.person("1977-12-01")), ALL, "Stroke"))
        fid = self.fall(vid, at=60)
        FA.examine(self.conn, self.clinic, d, fid, "none", at=stamp(mins(90)), now=mins(200))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT examined_at FROM inpatient_falls").fetchone()[0], stamp(mins(90)))
        for sql in ("UPDATE inpatient_falls SET injury_signs = 1, moved_safely = 1, examined_at = NULL, examined_by = NULL, harm = NULL",
                    "UPDATE inpatient_falls SET examined_by = NULL"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_anonymise_leaves_an_empty_condition_empty(self):
        pid = self.person()
        vid = self.stay(pid)
        self.ass(vid)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(40))
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], pid, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT reason FROM falls_assessments").fetchone()[0], "")
