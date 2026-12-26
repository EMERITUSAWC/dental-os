"""v0.243: neurological observations. The Glasgow Coma Scale (eye 4 to 1, verbal 5 to 1, motor 6 to 1, total 3 to 15, a response not testable
recorded as NT with no total), each pupil's reaction and size, and the GCS-P (the total less the pupils with no reaction), on a stay or an
emergency visit; the change from the set before; a board; the database's own checks. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import merge, neuroobs as NO, privacy, visits as V


class Svc(Base):
    def stay(self, pid=1, kind="inpatient", at=0):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, **({"triage_level": 3} if kind == "emergency" else {}), now=mins(at))
        self.conn.commit()
        return vid

    def rec(self, vid, e=4, v=5, m=6, left="brisk", right="brisk", lmm=None, rmm=None, reason="", at=30, user="asst"):
        oid = NO.record(self.conn, self.clinic, self.user(user), vid, e, v, m, left, right, lmm, rmm, reason, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return self.conn.execute("SELECT * FROM neuro_obs WHERE id = ?", (oid,)).fetchone()

    def nrefused(self, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM neuro_obs ORDER BY id")]
        kw.setdefault("now", mins(3000))
        with self.assertRaises(NO.NeuroError) as cm:
            NO.record(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM neuro_obs ORDER BY id")], snap)
        return str(cm.exception)


class Record(Svc):
    def test_totals_pupils_and_gcs_p(self):
        vid = self.stay()
        full = self.rec(vid, at=10)
        self.assertEqual((full["total"], full["gcs_p"]), (15, 15))
        low = self.rec(vid, 2, 4, 6, "none", "brisk", 4, 3, at=20)
        self.assertEqual((low["total"], low["gcs_p"], low["left_mm"], low["right_mm"]), (12, 11, 4, 3))
        both = self.rec(vid, 1, 1, 4, "none", "none", at=30)
        self.assertEqual((both["total"], both["gcs_p"]), (6, 4))                 # the scale's own example: 6 less 2 pupils
        tube = self.rec(vid, 2, "nt", 5, "sluggish", "brisk", reason="Tube in the airway", at=40)
        self.assertEqual((tube["verbal"], tube["total"], tube["gcs_p"]), (None, None, None))
        eye = self.rec(vid, 3, 4, 5, "nt", "brisk", reason="Left eye swollen shut", at=50)
        self.assertEqual((eye["total"], eye["gcs_p"]), (12, None))
        sets = NO.for_visit(self.conn, 1, vid)
        self.assertEqual([s["short"] for s in sets], ["E4V5M6", "E2V4M6", "E1V1M4", "E2VNTM5", "E3V4M5"])
        self.assertEqual([s["change"] for s in sets], [None, -3, -6, None, 6])   # from the last set that had a total
        self.assertEqual([x[0] for x in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'neuro.obs' ORDER BY id")],
                         ["E4V5M6", "E2V4M6", "E1V1M4", "E2VNTM5", "E3V4M5"])
        self.assertNotIn("swollen", " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log")).lower())

    def test_an_emergency_visit_and_a_day_case_take_sets(self):
        for kind, pid in (("emergency", 1), ("day_case", 2)):
            self.assertEqual(self.rec(self.stay(pid, kind), at=10)["total"], 15)

    def test_refusals(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("clinical staff", self.nrefused(self.user("desk"), vid, 4, 5, 6, "brisk", "brisk"))
        out = V.arrive(self.conn, self.clinic, 1, 2, "outpatient", now=mins(0))
        self.conn.commit()
        for bad in (9999, True, str(vid), out):
            self.assertIn("going on", self.nrefused(a, bad, 4, 5, 6, "brisk", "brisk"))
        for args, words in (((5, 5, 6), "eye opening"), ((0, 5, 6), "eye opening"), (("4.0", 5, 6), "eye opening"), ((None, 5, 6), "eye opening"),
                            ((4, 6, 6), "verbal"), ((4, "x", 6), "verbal"), ((4, 5, 7), "motor"), ((4, 5, True), "motor")):
            self.assertIn(words, self.nrefused(a, vid, *args, "brisk", "brisk"), args)
        self.assertIn("pupil's reaction", self.nrefused(a, vid, 4, 5, 6, "fixed", "brisk"))
        self.assertIn("pupil's reaction", self.nrefused(a, vid, 4, 5, 6, "brisk", None))
        for size in ("0", "10", "3.5", "x", "03"):
            self.assertIn("whole number of millimetres", self.nrefused(a, vid, 4, 5, 6, "brisk", "brisk", size, None), size)
        self.assertIn("no size", self.nrefused(a, vid, 4, 5, 6, "nt", "brisk", 3, None, "Eye swollen"))
        self.assertIn("could not be tested", self.nrefused(a, vid, 4, "nt", 6, "brisk", "brisk"))
        self.assertIn("could not be tested", self.nrefused(a, vid, 4, 5, 6, "brisk", "nt", None, None, "ab"))
        self.assertIn("only when", self.nrefused(a, vid, 4, 5, 6, "brisk", "brisk", None, None, "No reason"))
        self.assertIn("80 characters", self.nrefused(a, vid, "nt", 5, 6, "brisk", "brisk", None, None, "x" * 81))
        self.assertIn("2026-12-31 14:30", self.nrefused(a, vid, 4, 5, 6, "brisk", "brisk", at="later"))
        self.assertIn("future", self.nrefused(a, vid, 4, 5, 6, "brisk", "brisk", at=stamp(mins(3001))))
        self.assertIn("before the visit", self.nrefused(a, vid, 4, 5, 6, "brisk", "brisk", at=stamp(mins(-5))))
        self.rec(vid, at=60)
        self.assertIn("last set", self.nrefused(a, vid, 4, 5, 6, "brisk", "brisk", at=stamp(mins(59))))
        self.rec(vid, at=60)                                                       # the same minute is allowed

    def test_the_board(self):
        c = self.stay(self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Kojo', 'Demo-Neuro', '0200000009')").lastrowid)
        b, a = self.stay(2, "emergency", at=1), self.stay(1, at=2)              # arrival order is not the board's order
        self.rec(a, 4, 5, 6, at=10)
        self.rec(a, 3, 4, 6, at=20)
        self.rec(b, 2, "nt", 5, reason="Tube in the airway", at=15)
        rows = NO.board(self.conn, self.clinic)
        self.assertEqual([r["visit_id"] for r in rows], [a, b, c])               # lowest total, then no total, then no set
        self.assertEqual((rows[0]["last"]["total"], rows[0]["last"]["change"]), (13, -2))
        self.assertIsNone(rows[2]["last"])
        V.finish(self.conn, self.clinic, 1, a, "home", now=mins(90))
        self.conn.commit()
        self.assertEqual([r["visit_id"] for r in NO.board(self.conn, self.clinic)], [b, c])


class Data(Svc):
    def test_the_database_refuses_bad_sets(self):
        vid = self.stay()
        good = self.rec(vid, at=10)
        for sql in ("UPDATE neuro_obs SET total = 14 WHERE id = ?", "UPDATE neuro_obs SET eye = 5, total = 16 WHERE id = ?",
                    "UPDATE neuro_obs SET gcs_p = 14 WHERE id = ?", "UPDATE neuro_obs SET gcs_p = NULL WHERE id = ?",
                    "UPDATE neuro_obs SET verbal = NULL WHERE id = ?", "UPDATE neuro_obs SET reason = 'x' WHERE id = ?",
                    "UPDATE neuro_obs SET left_pupil = 'nt', reason = 'x', gcs_p = NULL, left_mm = 3 WHERE id = ?",
                    "UPDATE neuro_obs SET left_pupil = 'fixed' WHERE id = ?", "UPDATE neuro_obs SET right_mm = 0 WHERE id = ?"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, (good["id"],))
            self.conn.rollback()
        self.conn.execute("UPDATE neuro_obs SET left_pupil = 'none', gcs_p = 14 WHERE id = ?", (good["id"],))   # a right change is taken
        self.conn.rollback()

    def test_privacy_merge_and_forgetting(self):
        vid = self.stay()
        self.rec(vid, 4, "nt", 6, reason="Tube in the airway", at=10)
        self.assertIn("neuro_obs", privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(80))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT patient_id FROM neuro_obs")}, {1})
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual([r[0] for r in self.conn.execute("SELECT reason FROM neuro_obs")], ["(removed)"])


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("/neuro", self.page(asst, "/wards"))
        board = self.page(asst, "/neuro")
        self.assertIn(f"/neuro/visit/{vid}", board)
        self.assertIn("glasgowcomascale.org", board)
        self.assertIn("Record the set", self.page(asst, f"/neuro/visit/{vid}"))
        self.assertIn("Pick the eye opening", self.post(asst, f"/neuro/visit/{vid}", {}, follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/neuro/visit/{vid}", {"eye": "3", "verbal": "nt", "motor": "6", "left": "brisk", "right": "none", "right_mm": "5",
                                                "reason": "<b>Intubated</b>"})
        r = self.conn.execute("SELECT total, gcs_p, right_mm FROM neuro_obs").fetchone()
        self.assertEqual(tuple(r), (None, None, 5))
        page = self.page(asst, f"/neuro/visit/{vid}")
        self.assertIn("E3VNTM6", page)
        self.assertIn("&lt;b&gt;Intubated&lt;/b&gt;", page)
        desk = self.login("desk")
        self.assertNotEqual(desk.get(f"/neuro/visit/{vid}").status_code, 200)
