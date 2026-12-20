"""v0.159: ambulance pre-alerts and handovers: a crew rings ahead; the arrival starts the clock; a clinician accepts the handover onto the emergency
visit of a person registered as arriving by ambulance; waits are banded at 15, 30 and 60 minutes (NHS England letter, 15 November 2017); a
pre-alert that does not come is cancelled with a reason; report. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import ambulance as AM, merge, privacy


class Svc(Base):
    def pre(self, at=0, expected=20, summary="Man 60, fall at 09:40, hip pain, stable, analgesia given", who="dent"):
        a = AM.prealert(self.conn, self.clinic, self.user(who), "National Ambulance Service", "NAS 12", stamp(mins(expected)), summary, now=mins(at))
        self.conn.commit()
        return a

    def came(self, aid=None, at=25, **kw):
        a = AM.arrive(self.conn, self.clinic, self.user("asst"), aid, now=mins(at), **kw)
        self.conn.commit()
        return a

    def hand(self, aid, vid, at=30, crew="Paramedic K. Owusu"):
        AM.handover(self.conn, self.clinic, self.user("dent"), aid, vid, crew, now=mins(at))
        self.conn.commit()

    def amb_visit(self, pid=1, at=24):
        vid = self.reg(pid=pid, mode="ambulance", at=at)
        self.conn.commit()
        return vid

    def arefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM ambulance_arrivals ORDER BY id")]
        kw.setdefault("now", mins(120))
        with self.assertRaises(AM.AmbulanceError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM ambulance_arrivals ORDER BY id")], snap)
        return str(cm.exception)

    def row(self, aid):
        return self.conn.execute("SELECT * FROM ambulance_arrivals WHERE id = ?", (aid,)).fetchone()


class Flow(Svc):
    def test_prealert(self):
        d = self.user("dent")
        ok = ("National Ambulance Service", "NAS 12", stamp(mins(20)), "Woman 30, cut hand")
        self.assertIn("clinical staff", self.arefused(AM.prealert, self.user("desk"), *ok, now=mins(0)))
        for args, words in ((("", "NAS", stamp(mins(20)), "Cut hand"), "Name the ambulance service"),
                            (("x" * 81, "NAS", stamp(mins(20)), "Cut hand"), "80 characters"),
                            (("NAS", "y" * 21, stamp(mins(20)), "Cut hand"), "20 characters"),
                            (("NAS", "", stamp(mins(-1)), "Cut hand"), "cannot be in the past"),
                            (("NAS", "", "soon", "Cut hand"), "2026-12-31 14:30"),
                            (("NAS", "", stamp(mins(20)), "ab"), "what the crew said"),
                            (("NAS", "", stamp(mins(20)), None), "what the crew said"),
                            (("NAS", "", stamp(mins(20)), "z" * 501), "500 characters")):
            self.assertIn(words, self.arefused(AM.prealert, d, *args, now=mins(0)))
        a = AM.prealert(self.conn, self.clinic, d, "  National  Ambulance Service ", " NAS 12 ", "", "  Man 60,\nfall  ", now=mins(0))
        self.conn.commit()
        r = self.row(a)
        self.assertEqual((r["service"], r["call_sign"], r["prealert_at"], r["expected_at"], r["summary"], r["status"], r["prealert_by"]),
                         ("National Ambulance Service", "NAS 12", stamp(mins(0)), stamp(mins(0)), "Man 60, fall", "expected", d["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'ambulance.prealert'").fetchone()[0], "")

    def test_arrive(self):
        a = self.pre(at=0)
        self.assertIn("clinical staff", self.arefused(AM.arrive, self.user("desk"), a))
        self.assertIn("not found", self.arefused(AM.arrive, self.user(), 9999))
        self.assertIn("not found", self.arefused(AM.arrive, self.user(), True))
        self.assertIn("before the pre-alert", self.arefused(AM.arrive, self.user(), a, at=stamp(mins(-1)), now=mins(5)))
        self.assertIn("future", self.arefused(AM.arrive, self.user(), a, at=stamp(mins(10)), now=mins(5)))
        self.assertIn("2026-12-31 14:30", self.arefused(AM.arrive, self.user(), a, at="ten", now=mins(5)))
        with self.assertRaises(AM.AmbulanceError):
            AM.arrive(self.conn, self.other, self.user("mgr2"), a, now=mins(5))
        self.conn.rollback()
        self.assertEqual(self.came(a, at=25), a)
        r = self.row(a)
        self.assertEqual((r["status"], r["arrived_at"], r["arrived_by"]), ("arrived", stamp(mins(25)), self.user("asst")["id"]))
        self.assertIn("Only an expected", self.arefused(AM.arrive, self.user(), a))
        self.assertIn("Name the ambulance service", self.arefused(AM.arrive, self.user(), None, "", ""))
        b = AM.arrive(self.conn, self.clinic, self.user(), None, "St John Ambulance", "", at=stamp(mins(40)), now=mins(45))
        self.conn.commit()
        r = self.row(b)
        self.assertEqual((r["status"], r["prealert_at"], r["expected_at"], r["arrived_at"], r["summary"]), ("arrived", None, None, stamp(mins(40)), ""))

    def test_handover(self):
        a = self.pre()
        self.came(a, at=25)
        walk = self.reg(pid=2, mode="walk_in", at=20)
        vid = self.amb_visit(pid=1, at=24)
        d = self.user("dent")
        self.assertIn("clinical staff", self.arefused(AM.handover, self.user("desk"), a, vid, "Crew"))
        for v, words in ((9999, "emergency visit"), (True, "emergency visit"), (str(vid), "emergency visit"), (walk, "arriving by ambulance")):
            self.assertIn(words, self.arefused(AM.handover, d, a, v, "Crew K"))
        for crew, words in (("", "Name the crew"), ("K", "Name the crew"), ("c" * 81, "80 characters")):
            self.assertIn(words, self.arefused(AM.handover, d, a, vid, crew))
        self.assertIn("before the ambulance arrived", self.arefused(AM.handover, d, a, vid, "Crew K", at=stamp(mins(24))))
        self.assertIn("future", self.arefused(AM.handover, d, a, vid, "Crew K", at=stamp(mins(121))))
        b = self.pre(at=1)
        self.assertIn("Record the arrival", self.arefused(AM.handover, d, b, vid, "Crew K"))
        self.hand(a, vid, at=38)
        r = self.row(a)
        self.assertEqual((r["status"], r["patient_id"], r["visit_id"], r["crew_name"], r["handed_over_at"], r["accepted_by"]),
                         ("handed_over", 1, vid, "Paramedic K. Owusu", stamp(mins(38)), d["id"]))
        self.assertIn("Record the arrival", self.arefused(AM.handover, d, a, vid, "Crew K"))
        self.came(b, at=40)
        self.assertIn("already has an ambulance handover", self.arefused(AM.handover, d, b, vid, "Crew K"))
        self.leave(vid, at=50)
        self.conn.commit()
        self.assertIn("emergency visit", self.arefused(AM.handover, d, b, vid, "Crew K"))
        detail = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'ambulance.handover'").fetchone()[0]
        self.assertEqual(detail, "")

    def test_cancel(self):
        a = self.pre()
        self.assertIn("clinical staff", self.arefused(AM.cancel, self.user("desk"), a, "diverted"))
        for reason in ("", "lost", None):
            self.assertIn("from the list", self.arefused(AM.cancel, self.user(), a, reason))
        AM.cancel(self.conn, self.clinic, self.user(), a, "diverted", now=mins(10))
        self.conn.commit()
        r = self.row(a)
        self.assertEqual((r["status"], r["cancel_reason"], r["cancelled_at"]), ("cancelled", "diverted", stamp(mins(10))))
        self.assertIn("Only an expected", self.arefused(AM.cancel, self.user(), a, "other"))
        self.assertIn("Only an expected", self.arefused(AM.arrive, self.user(), a))
        b = self.came(None, at=20, service="NAS", call_sign="")
        self.assertIn("Only an expected", self.arefused(AM.cancel, self.user(), b, "other"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'ambulance.cancel'").fetchone()[0], "diverted")


class Board(Svc):
    def test_board_and_bands(self):
        self.assertEqual([AM.band(m) for m in (0, 15, 16, 30, 31, 60, 61)], ["ok", "ok", "late", "late", "escalate", "escalate", "serious"])
        a = self.pre(at=0, expected=40)
        b = self.pre(at=1, expected=20)
        c = self.came(None, at=10, service="NAS", call_sign="NAS 3")
        d = self.came(None, at=5, service="NAS", call_sign="NAS 4")
        self.came(a, at=30)
        walk = self.reg(pid=2, mode="walk_in", at=3)
        vid = self.amb_visit(pid=1, at=12)
        x = AM.board(self.conn, self.clinic, now=mins(46))
        self.assertEqual([r["id"] for r in x["expected"]], [b])
        self.assertEqual([(r["id"], r["minutes"], r["band"]) for r in x["waiting"]], [(d, 41, "escalate"), (c, 36, "escalate"), (a, 16, "late")])
        self.assertEqual([v["id"] for v in x["visits"]], [vid])
        self.hand(c, vid, at=46)
        x = AM.board(self.conn, self.clinic, now=mins(46))
        self.assertEqual(([r["id"] for r in x["waiting"]], x["visits"]), ([d, a], []))
        self.assertEqual(AM.board(self.conn, self.clinic, now=mins(0))["waiting"][0]["minutes"], 0)
        self.assertEqual(AM.board(self.conn, self.other, now=mins(46)), {"expected": [], "waiting": [], "visits": []})
        self.assertNotIn(walk, [v["id"] for v in x["visits"]])


class Report(Svc):
    def test_report(self):
        empty = AM.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(empty, {"arrived": 0, "prealerted": 0, "handed_over": 0, "median_minutes": None, "within_15": None, "over_30": 0, "over_60": 0,
                                 "not_handed_over": 0})
        waits = (10, 15, 31, 61)
        for i, w in enumerate(waits):
            a = self.pre(at=i) if i % 2 == 0 else None
            a = self.came(a, at=10 + i) if a else self.came(None, at=10 + i, service="NAS", call_sign="")
            vid = self.amb_visit(pid=1 if i % 2 == 0 else 2, at=10 + i)
            self.hand(a, vid, at=10 + i + w)
            self.leave(vid, at=200 + i)
            self.conn.commit()
        self.came(None, at=100, service="NAS", call_sign="")
        self.pre(at=101, expected=120)
        r = AM.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(r, {"arrived": 5, "prealerted": 2, "handed_over": 4, "median_minutes": 23.0, "within_15": 50, "over_30": 2, "over_60": 1,
                             "not_handed_over": 1})
        self.assertEqual(AM.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["arrived"], 0)
        self.assertEqual(AM.report(self.conn, self.other, TODAY, TODAY)["arrived"], 0)
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(AM.AmbulanceError) as cm:
                AM.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(AM.report(self.conn, self.clinic, "2025-12-07", TODAY)["arrived"], 5)

    def test_report_rounds(self):
        for i, w in enumerate((5, 10, 40)):
            a = self.came(None, at=i, service="NAS", call_sign="")
            vid = self.amb_visit(pid=1, at=i)
            self.hand(a, vid, at=i + w)
            self.leave(vid, at=100 + i)
            self.conn.commit()
        self.assertEqual(AM.report(self.conn, self.clinic, TODAY, TODAY)["within_15"], 67)


class Database(Svc):
    def test_checks(self):
        a = self.pre()
        u = self.user()["id"]
        for sql in ("UPDATE ambulance_arrivals SET status = 'lost'",
                    "UPDATE ambulance_arrivals SET expected_at = NULL",
                    "UPDATE ambulance_arrivals SET arrived_at = '2026-12-08 10:30'",
                    "UPDATE ambulance_arrivals SET status = 'arrived'",
                    "UPDATE ambulance_arrivals SET status = 'arrived', arrived_at = '2026-12-08 09:59'",
                    "UPDATE ambulance_arrivals SET status = 'cancelled'",
                    "UPDATE ambulance_arrivals SET cancel_reason = 'diverted'",
                    "UPDATE ambulance_arrivals SET status = 'cancelled', cancel_reason = 'lost', cancelled_at = '2026-12-08 10:05'",
                    "UPDATE ambulance_arrivals SET handed_over_at = '2026-12-08 10:40'",
                    f"UPDATE ambulance_arrivals SET status = 'handed_over', arrived_at = '2026-12-08 10:30', handed_over_at = '2026-12-08 10:40', accepted_by = {u}"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.came(a, at=25)
        vid = self.amb_visit()
        self.hand(a, vid, at=30)
        for sql in ("UPDATE ambulance_arrivals SET handed_over_at = '2026-12-08 10:20'", "UPDATE ambulance_arrivals SET crew_name = ''",
                    "UPDATE ambulance_arrivals SET visit_id = NULL", "UPDATE ambulance_arrivals SET patient_id = NULL"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        b = self.came(None, at=31, service="NAS", call_sign="")
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE ambulance_arrivals SET visit_id = ? WHERE id = ?", (vid, b))
        self.conn.rollback()

    def test_privacy_and_merge(self):
        self.assertIn("ambulance_arrivals", privacy.DIRECT)
        a = self.came(self.pre(at=0), at=25)
        vid = self.amb_visit(pid=2)
        self.hand(a, vid)
        merge_vid = vid
        self.leave(merge_vid, at=60)
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.row(a)["patient_id"], 1)
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual((self.row(a)["summary"], self.row(a)["crew_name"]), ("", "(removed)"))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        dent = self.login("dent")
        self.assertIn("/ed/ambulances", self.page(dent, "/ed"))
        page = self.page(dent, "/ed/ambulances")
        for word in ("No ambulance is expected.", "No ambulance is waiting to hand over.", "Ambulances arrived"):
            self.assertIn(word, page)
        self.post(dent, "/ed/ambulances/prealert", {"service": "National Ambulance Service", "call_sign": "NAS 7", "expected_at": "",
                                                    "summary": "<b>Child 4</b>, burn"})
        aid = self.conn.execute("SELECT id FROM ambulance_arrivals").fetchone()[0]
        page = self.page(dent, "/ed/ambulances")
        self.assertIn("&lt;b&gt;Child 4&lt;/b&gt;", page)
        bad = self.post(dent, "/ed/ambulances/prealert", {"service": "", "summary": "abc"}, follow_redirects=True)
        self.assertIn("Name the ambulance service", bad.get_data(as_text=True))
        self.post(dent, f"/ed/ambulances/{aid}/arrive", {"at": ""})
        self.assertEqual(self.row(aid)["status"], "arrived")
        page = self.page(dent, "/ed/ambulances")
        self.assertIn("Register the person as arriving by ambulance first", page)
        vid = E_register(self, now_local(self.clinic["timezone"]))
        page = self.page(dent, "/ed/ambulances")
        self.assertIn("Accept the handover", page)
        self.post(dent, f"/ed/ambulances/{aid}/handover", {"visit_id": str(vid), "crew_name": "Paramedic A. Boateng", "at": ""})
        self.assertEqual(self.row(aid)["status"], "handed_over")
        self.post(dent, "/ed/ambulances/arrive", {"service": "NAS", "call_sign": "NAS 9", "at": ""})
        self.post(dent, "/ed/ambulances/prealert", {"service": "NAS", "summary": "Fall"})
        last = self.conn.execute("SELECT MAX(id) FROM ambulance_arrivals").fetchone()[0]
        self.post(dent, f"/ed/ambulances/{last}/cancel", {"reason": "not_conveyed"})
        self.assertEqual(self.row(last)["status"], "cancelled")
        for url in ("/ed/ambulances/9999/arrive", "/ed/ambulances/9999/handover", "/ed/ambulances/9999/cancel"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertIn("one year or less", self.page(dent, "/ed/ambulances?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/ed/ambulances").status_code, 200)


def E_register(test, now):
    from dental_os.services import emergency as E
    vid = E.register(test.conn, test.clinic, test.user("dent"), 1, 3, "ambulance", "Burn", now=now)
    test.conn.commit()
    return vid


class Gaps(Svc):
    def test_edges(self):
        self.assertIn("Name the ambulance service", self.arefused(AM.arrive, self.user(), None, "N", ""))
        soon = self.pre(at=0, expected=30)
        late = self.pre(at=1, expected=50)
        self.assertEqual([r["id"] for r in AM.board(self.conn, self.clinic, now=mins(2))["expected"]], [soon, late])
        gone = self.amb_visit(pid=2, at=3)
        self.leave(gone, at=4)
        self.conn.commit()
        self.assertEqual(AM.board(self.conn, self.clinic, now=mins(5))["visits"], [])
        for i, w in enumerate((30, 60)):
            a = self.came(None, at=10 + i, service="NAS", call_sign="")
            vid = self.amb_visit(pid=1, at=10 + i)
            self.hand(a, vid, at=10 + i + w)
            self.leave(vid, at=100 + i)
            self.conn.commit()
        AM.arrive(self.conn, self.clinic, self.user(), None, "NAS", "", now=mins(24 * 60))
        self.conn.commit()
        r = AM.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual((r["arrived"], r["over_30"], r["over_60"], r["within_15"]), (2, 1, 0, 0))

    def test_cancel_page_needs_a_reason(self):
        a = self.pre(at=0, expected=20)
        dent = self.login("dent")
        self.post(dent, f"/ed/ambulances/{a}/cancel", {})
        self.assertEqual(self.row(a)["status"], "expected")
