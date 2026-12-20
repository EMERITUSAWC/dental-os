"""v0.183: a sepsis screen can take its NEWS2 from a set of nursing readings. The clinician picks a set taken on the same visit, at or before the
screen; the score comes from the set (or must match it when typed too), the set is kept with the screen, and the screen shows when it was taken
and which single readings scored 3. The criteria stay the clinician's judgement. All data here is made up."""
from tests.test_v160 import Svc as Base
from tests.test_v86 import mins, stamp
from dental_os.services import merge, nursing as N, privacy, sepsis as S


class Svc(Base):
    def obs(self, pid=1, resp=16, spo2=97, systolic=120, pulse=72, conscious="alert", temp="36.8", at=3, now=None):
        oid = N.record_observation(self.conn, self.clinic, self.user("asst"), pid, resp, spo2, systolic, pulse, conscious, temp,
                                   at=stamp(mins(at)), now=mins(now if now is not None else at))
        self.conn.commit()
        return oid

    def link(self, sid):
        return self.conn.execute("SELECT observation_id FROM sepsis_screen_readings WHERE screen_id = ?", (sid,)).fetchone()


class FromReadings(Svc):
    def test_score_from_readings(self):
        vid = self.visit()
        seven = self.obs(resp=25, spo2=93, pulse=115)                    # 3 + 2 + 2
        sid = S.screen(self.conn, self.clinic, self.user("dent"), vid, None, at=stamp(mins(5)), now=mins(5), observation_id=seven)
        self.conn.commit()
        row = self.row(sid)
        self.assertEqual((row["news2"], row["band"]), (7, "high"))
        self.assertEqual(self.link(sid)[0], seven)
        r = S.reading(self.conn, 1, sid)
        self.assertEqual((r["id"], r["taken_at"], r["news_score"], r["threes"], r["voided"]), (seven, stamp(mins(3)), 7, ["resp"], False))
        self.assertIsNone(S.reading(self.conn, 2, sid))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'sepsis.screen'")], ["high"])

    def test_typed_score_must_match(self):
        vid = self.visit()
        oid = self.obs(resp=25)                                           # 3, a single 3
        d = self.user("dent")
        self.assertIn("differs from the readings", self.srefused(S.screen, d, vid, 4, observation_id=oid, at=stamp(mins(5))))
        sid = self.scr(vid, news2=3, observation_id=oid)
        self.assertEqual((self.row(sid)["band"], S.reading(self.conn, 1, sid)["threes"]), ("low", ["resp"]))

    def test_no_score_and_no_readings(self):
        vid = self.visit()
        self.assertIn("NEWS2 score", self.srefused(S.screen, self.user("dent"), vid, None, at=stamp(mins(5))))

    def test_which_readings(self):
        vid = self.visit()
        other_vid = self.visit(pid=2)
        d = self.user("dent")
        theirs = self.obs(pid=2)
        late = self.obs(at=20)
        struck = self.obs(at=4)
        N.strike_observation(self.conn, self.clinic, self.user("asst"), struck, "wrong_value", now=mins(21))
        self.conn.commit()
        for bad, word in ((theirs, "this visit"), (late, "after the screen"), (struck, "struck out"), (9999, "not found"), (True, "not found"), ("1", "not found")):
            self.assertIn(word, self.srefused(S.screen, d, vid, None, observation_id=bad, at=stamp(mins(10))))
        self.assertIn("this visit", self.srefused(S.screen, d, other_vid, None, observation_id=late, at=stamp(mins(25))))
        sid = self.scr(vid, news2=None, observation_id=late, at=20)
        self.assertEqual(self.link(sid)[0], late)
        self.assertEqual([r["id"] for r in S.readings_for_visit(self.conn, 1, vid)], [late])
        self.assertEqual(S.readings_for_visit(self.conn, 2, vid), [])

    def test_same_person_other_visit_and_order(self):
        vid = self.visit()
        first = self.obs(at=2)
        second = self.obs(at=4)
        self.assertEqual([r["id"] for r in S.readings_for_visit(self.conn, 1, vid)], [second, first])
        old = self.conn.execute("""INSERT INTO visits(clinic_id, patient_id, visit_type, status, arrived_at, triage_level, ended_at, disposition)
                                   SELECT clinic_id, patient_id, visit_type, 'finished', arrived_at, triage_level, arrived_at, 'home' FROM visits WHERE id = ?""", (vid,)).lastrowid
        self.conn.execute("UPDATE nursing_observations SET visit_id = ? WHERE id = ?", (old, first))
        self.conn.commit()
        self.assertIn("this visit", self.srefused(S.screen, self.user("dent"), vid, None, observation_id=first, at=stamp(mins(10))))

    def test_oxygen_scale_two(self):
        vid = self.visit()
        oid = N.record_observation(self.conn, self.clinic, self.user("asst"), 1, 16, 88, 120, 72, "alert", "36.8", spo2_scale=2,
                                   at=stamp(mins(3)), now=mins(3))
        self.conn.commit()
        sid = self.scr(vid, news2=None, observation_id=oid)
        self.assertEqual((self.row(sid)["news2"], S.reading(self.conn, 1, sid)["threes"]), (0, []))

    def test_struck_after_the_screen(self):
        vid = self.visit()
        oid = self.obs()
        sid = self.scr(vid, news2=None, observation_id=oid)
        N.strike_observation(self.conn, self.clinic, self.user("asst"), oid, "wrong_person", now=mins(30))
        self.conn.commit()
        self.assertTrue(S.reading(self.conn, 1, sid)["voided"])
        self.assertEqual(self.row(sid)["news2"], 0)                        # the screen keeps the score it was made with

    def test_typed_screen_has_no_reading(self):
        vid = self.visit()
        sid = self.scr(vid, news2=5)
        self.assertIsNone(S.reading(self.conn, 1, sid))
        self.assertIsNone(self.link(sid))


class Database(Svc):
    def test_database_and_privacy(self):
        vid = self.visit()
        oid = self.obs()
        sid = self.scr(vid, news2=None, observation_id=oid)
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO sepsis_screen_readings(clinic_id, screen_id, observation_id) VALUES (1, ?, ?)", (sid, oid))
        self.conn.rollback()
        self.assertEqual(privacy.CHILD["sepsis_screen_readings"], ("screen_id", "sepsis_screens"))
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 2, 1, confirm=True)
        self.conn.commit()
        self.assertEqual(S.reading(self.conn, 1, sid)["id"], oid)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services import emergency as E
        from dental_os.services.timeutil import now_local
        import datetime
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = E.register(self.conn, self.clinic, self.user("dent"), 1, 3, "walk_in", "Fever", now=now - datetime.timedelta(minutes=30))
        oid = N.record_observation(self.conn, self.clinic, self.user("asst"), 1, 25, 93, 120, 115, "alert", "38.5", now=now - datetime.timedelta(minutes=20))
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/sepsis/patient/1")
        self.assertIn(f'<option value="{oid}">', page)
        self.assertIn("Use a set of nursing readings", page)
        self.post(dent, "/sepsis/patient/1/screen", {"visit_id": str(vid), "news2": "", "observation_id": str(oid), "at": ""})
        sid = self.conn.execute("SELECT id FROM sepsis_screens").fetchone()[0]
        self.assertEqual(self.link(sid)[0], oid)
        page = self.page(dent, "/sepsis/patient/1")
        self.assertIn("From the readings taken at", page)
        self.assertIn("Scored 3", page)
