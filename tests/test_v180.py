"""v0.180: the recovery room. After the person leaves the theatre a clinician records the arrival in recovery, scores the person on the five
Aldrete criteria (StatPearls, Table 1) and records where they went; leaving for a ward, the day unit or home needs the latest score to be 8
or more (StatPearls: "A score of 8 or higher indicates that a patient is suitable for discharge from the PACU"); intensive care or back to
theatre can be at any score. All data here is made up."""
from tests.test_v179 import Svc as Base
from tests.test_v87 import mins, stamp, DAY
from dental_os.services import merge, privacy, recovery as R, theatre as T

GOOD = {"activity": 2, "respiration": 2, "circulation": 2, "consciousness": 1, "oxygenation": 2}
LOW = {"activity": 1, "respiration": 1, "circulation": 2, "consciousness": 1, "oxygenation": 2}


class Svc(Base):
    def rrefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("recovery_stays", "recovery_scores")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        if fn not in (R.report,):
            kw.setdefault("now", mins(400))
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)

    def out(self, pid=1, theatre=None, start=60, surgeon=None):
        """A case run to patient out: in at start-10, out at start+50."""
        cid = self.in_room(pid, theatre, start, surgeon)
        self.run_to(cid, "patient_out", base=start - 10, skip=1)
        self.conn.commit()
        return cid

    def stay(self, cid, at=115):
        sid = R.arrive(self.conn, self.clinic, self.user("asst"), cid, stamp(mins(at)), now=mins(400))
        self.conn.commit()
        return sid

    def mark(self, sid, values=None, at=130):
        n = R.score(self.conn, self.clinic, self.user("asst"), sid, dict(values or GOOD), stamp(mins(at)), now=mins(400))
        self.conn.commit()
        return n


class Arrival(Svc):
    def test_arrival(self):
        a = self.user("asst")
        live = self.in_room()
        self.assertIn("after leaving the theatre", self.rrefused(R.arrive, a, live))
        cid = self.out(pid=2, theatre=self.t2, start=60, surgeon=self.second)          # out at 110
        self.assertIn("clinical staff", self.rrefused(R.arrive, self.user("desk"), cid))
        self.assertIn("not found", self.rrefused(R.arrive, a, 9999))
        self.assertIn("not found", self.rrefused(R.arrive, a, True))
        self.assertIn("before the person left", self.rrefused(R.arrive, a, cid, stamp(mins(109))))
        self.assertIn("future", self.rrefused(R.arrive, a, cid, stamp(mins(401))))
        sid = self.stay(cid, at=110)
        row = R.get(self.conn, 1, sid)
        self.assertEqual((row["case_id"], row["patient_id"], row["arrived_at"], row["discharged_at"]), (cid, 2, stamp(mins(110)), None))
        self.assertEqual(R.for_case(self.conn, 1, cid)["id"], sid)
        self.assertIsNone(R.for_case(self.conn, 1, live))
        self.assertIn("already has a recovery stay", self.rrefused(R.arrive, a, cid))
        self.assertIsNone(R.get(self.conn, 2, sid))
        with self.assertRaises(T.TheatreError):
            R.arrive(self.conn, self.other, self.user("mgr2"), cid, now=mins(400))
        self.conn.rollback()


class Scores(Svc):
    def test_scores(self):
        a = self.user("asst")
        sid = self.stay(self.out())
        self.assertIn("clinical staff", self.rrefused(R.score, self.user("desk"), sid, GOOD))
        self.assertIn("not found", self.rrefused(R.score, a, sid + 50, GOOD))
        for bad in (dict(GOOD, activity=3), dict(GOOD, activity=-1), dict(GOOD, oxygenation="2"), dict(GOOD, consciousness=True),
                    {k: v for k, v in GOOD.items() if k != "circulation"}, None, "good"):
            self.assertIn("five criteria", self.rrefused(R.score, a, sid, bad))
        self.assertIn("before the person arrived", self.rrefused(R.score, a, sid, GOOD, stamp(mins(114))))
        self.assertIn("future", self.rrefused(R.score, a, sid, GOOD, stamp(mins(401))))
        first = self.mark(sid, LOW, at=120)
        self.mark(sid, GOOD, at=140)
        rows = R.scores(self.conn, 1, sid)
        self.assertEqual([(r["id"], r["total"]) for r in rows][:1], [(first, 7)])
        self.assertEqual([r["total"] for r in rows], [7, 9])
        self.assertEqual(R.latest(self.conn, 1, sid)["total"], 9)
        self.assertEqual(R.latest(self.conn, 1, sid, mins(130))["total"], 7)
        self.assertIsNone(R.latest(self.conn, 1, sid, mins(119)))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'recovery.score' ORDER BY id")], ["7", "9"])
        self.mark(sid, dict(GOOD, activity=1), at=125)          # entered last, timed earlier
        self.assertEqual([r["total"] for r in R.scores(self.conn, 1, sid)], [7, 8, 9])
        self.assertEqual(R.latest(self.conn, 1, sid)["total"], 9)

    def test_criteria_wording(self):
        self.assertEqual([k for k, _l, _w in R.CRITERIA], ["activity", "respiration", "circulation", "consciousness", "oxygenation"])
        words = dict((k, w) for k, _l, w in R.CRITERIA)
        self.assertEqual(words["oxygenation"][2], "Able to maintain O2 saturation >92% on room air")
        self.assertEqual(words["circulation"][0], "Blood pressure +/- 50% or more of the preanesthetic level")
        self.assertEqual(R.DISCHARGE_SCORE, 8)


class Discharge(Svc):
    def test_discharge_needs_8(self):
        a = self.user("asst")
        sid = self.stay(self.out())
        self.assertIn("Score the person", self.rrefused(R.discharge, a, sid, "ward", stamp(mins(150))))
        self.mark(sid, LOW, at=120)
        self.assertIn("below 8", self.rrefused(R.discharge, a, sid, "home", stamp(mins(150))))
        self.mark(sid, dict(LOW, respiration=2), at=130)           # 8
        self.assertIn("below 8", self.rrefused(R.discharge, a, sid, "ward", stamp(mins(125))))      # the 8 was later than that
        self.assertIn("from the list", self.rrefused(R.discharge, a, sid, "garden", stamp(mins(150))))
        self.assertIn("clinical staff", self.rrefused(R.discharge, self.user("desk"), sid, "ward"))
        self.assertIn("before they arrived", self.rrefused(R.discharge, a, sid, "ward", stamp(mins(114))))
        self.assertIn("future", self.rrefused(R.discharge, a, sid, "ward", stamp(mins(401))))
        R.discharge(self.conn, self.clinic, a, sid, "ward", stamp(mins(150)), now=mins(400))
        self.conn.commit()
        row = R.get(self.conn, 1, sid)
        self.assertEqual((row["discharged_at"], row["destination"], row["discharge_score"]), (stamp(mins(150)), "ward", 8))
        self.assertIn("already left", self.rrefused(R.discharge, a, sid, "home"))
        self.assertIn("left recovery", self.rrefused(R.score, a, sid, GOOD))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'recovery.discharge'").fetchone()[0], "ward")

    def test_more_care_at_any_score(self):
        a = self.user("asst")
        s1 = self.stay(self.out())
        R.discharge(self.conn, self.clinic, a, s1, "icu", stamp(mins(120)), now=mins(400))
        s2 = self.stay(self.out(pid=2, theatre=self.t2, start=60, surgeon=self.second))
        self.mark(s2, LOW, at=120)
        R.discharge(self.conn, self.clinic, a, s2, "theatre", stamp(mins(125)), now=mins(400))
        self.conn.commit()
        self.assertEqual((R.get(self.conn, 1, s1)["discharge_score"], R.get(self.conn, 1, s2)["discharge_score"]), (None, 7))


class Board(Svc):
    def test_board_and_report(self):
        a = self.user("asst")
        s1 = self.stay(self.out(), at=112)
        s2 = self.stay(self.out(pid=2, theatre=self.t2, start=60, surgeon=self.second), at=115)
        self.mark(s1, LOW, at=118)
        self.mark(s2, GOOD, at=120)
        b = R.board(self.conn, self.clinic, now=mins(160))
        self.assertEqual([(r["id"], r["minutes"], r["score"], r["ready"]) for r in b], [(s1, 48, 7, False), (s2, 45, 9, True)])
        R.discharge(self.conn, self.clinic, a, s2, "day_unit", stamp(mins(145)), now=mins(400))
        self.conn.commit()
        self.assertEqual([r["id"] for r in R.board(self.conn, self.clinic, now=mins(160))], [s1])
        self.assertEqual(R.board(self.conn, self.other, now=mins(160)), [])
        r = R.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["stays"], r["left"], r["still_in"], r["median_minutes"], r["destinations"]["day_unit"], r["destinations"]["ward"]),
                         (2, 1, 1, 30, 1, 0))
        self.assertEqual(R.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["stays"], 0)
        self.assertEqual(R.report(self.conn, self.clinic, "2026-12-07", "2026-12-07")["stays"], 0)
        self.assertIsNone(R.report(self.conn, self.other, DAY, DAY)["median_minutes"])
        self.assertIn("comes after", self.rrefused(R.report, "2026-12-09", DAY))
        self.assertIn("one year", self.rrefused(R.report, "2025-01-01", DAY))


class Rules(Svc):
    def test_database_privacy_and_merge(self):
        sid = self.stay(self.out(pid=2))
        sc = self.mark(sid, LOW)
        bad = [("UPDATE recovery_scores SET total = 9 WHERE id = ?", (sc,)),
               ("UPDATE recovery_scores SET activity = 3, total = total + 2 WHERE id = ?", (sc,)),
               ("UPDATE recovery_stays SET discharged_at = '2026-12-08 12:00' WHERE id = ?", (sid,)),
               ("UPDATE recovery_stays SET discharged_at = '2026-12-08 09:00', destination = 'icu' WHERE id = ?", (sid,)),
               ("UPDATE recovery_stays SET discharged_at = '2026-12-08 12:00', destination = 'ward', discharge_score = 7 WHERE id = ?", (sid,)),
               ("UPDATE recovery_stays SET discharged_at = '2026-12-08 12:00', destination = 'garden', discharge_score = 9 WHERE id = ?", (sid,)),
               ("INSERT INTO recovery_stays(clinic_id, case_id, patient_id, arrived_at, arrived_by) SELECT clinic_id, case_id, patient_id, arrived_at, arrived_by FROM recovery_stays WHERE id = ?", (sid,))]
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        self.conn.execute("UPDATE recovery_stays SET discharged_at = '2026-12-08 12:00', destination = 'icu' WHERE id = ?", (sid,))
        self.conn.rollback()
        self.assertIn("recovery_stays", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["recovery_scores"], ("stay_id", "recovery_stays"))
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT patient_id FROM recovery_stays WHERE id = ?", (sid,)).fetchone()[0], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services import visits as V
        from dental_os.services.timeutil import now_local
        import datetime
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = (now - datetime.timedelta(minutes=90)).strftime("%Y-%m-%d %H:%M")
        cid = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Hip replacement", "elective", self.surgeon, start, 60, now=now - datetime.timedelta(minutes=120))
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=now - datetime.timedelta(minutes=100))
        for i, name in enumerate(T.STEPS):
            getattr(T, name)(self.conn, self.clinic, self.user(), cid, now=now - datetime.timedelta(minutes=80 - 5 * i))
        self.conn.commit()
        asst, desk = self.login("asst"), self.login("desk")
        day = self.page(asst, "/theatre?date=" + start[:10])
        self.assertIn("/theatre/recovery", day)
        self.assertIn(f"/theatre/case/{cid}/recovery", day)
        self.assertNotEqual(desk.get("/theatre/recovery").status_code, 200)
        self.assertIn("Nobody is in recovery", self.page(asst, "/theatre/recovery"))
        self.post(asst, f"/theatre/case/{cid}/recovery", {"at": ""})
        sid = self.conn.execute("SELECT id FROM recovery_stays").fetchone()[0]
        out = self.post(asst, f"/theatre/case/{cid}/recovery", {}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("already has a recovery stay", out)
        page = self.page(asst, f"/theatre/recovery/{sid}")
        self.assertIn("Able to maintain O2 saturation &gt;92% on room air", page)
        self.assertIn("Not scored yet", self.page(asst, "/theatre/recovery"))
        out = self.post(asst, f"/theatre/recovery/{sid}/score", dict({k: str(v) for k, v in LOW.items()}, activity="x"), follow_redirects=True).get_data(as_text=True)
        self.assertIn("five criteria", out)
        self.post(asst, f"/theatre/recovery/{sid}/score", {k: str(v) for k, v in LOW.items()})
        out = self.post(asst, f"/theatre/recovery/{sid}/discharge", {"destination": "home"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("below 8", out)
        self.post(asst, f"/theatre/recovery/{sid}/score", {k: str(v) for k, v in GOOD.items()})
        self.assertIn("Ready to leave", self.page(asst, "/theatre/recovery"))
        self.post(asst, f"/theatre/recovery/{sid}/discharge", {"destination": "home"})
        page = self.page(asst, f"/theatre/recovery/{sid}")
        self.assertIn("Left recovery", page)
        self.assertNotIn("Record the score", page)
        for url in ("/theatre/recovery/9999", ):
            self.assertEqual(asst.get(url).status_code, 404)
        self.assertEqual(self.post(asst, "/theatre/recovery/9999/score", {}).status_code, 404)
        self.assertEqual(self.post(asst, "/theatre/recovery/9999/discharge", {}).status_code, 404)
        self.assertIn("Median minutes in recovery", self.page(asst, f"/theatre/report?start={start[:10]}&end={start[:10]}"))
