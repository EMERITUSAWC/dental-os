"""v0.96: specialty clinics. A manager sets up clinics with targets in days. A clinician refers a person; a dentist or manager accepts or declines;
an accepted referral is booked as a planned outpatient visit; once the visit is finished the outcome closes the referral. The waiting list,
the person's page, the report, privacy and the pages are tested. All names and reasons here are made up."""
import datetime

from tests.test_v04 import Base
from dental_os.services import privacy, specialty as S, visits as V

NOW = datetime.datetime(2026, 12, 8, 10, 0)


def day(n, hour=10):
    return NOW.replace(hour=hour) + datetime.timedelta(days=n)


def stamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.eye = S.save_clinic(self.conn, self.clinic, 1, None, "eye", " Eye clinic ", "ophthalmology", "42", "14")
        self.ent = S.save_clinic(self.conn, self.clinic, 1, None, "ENT", "ENT clinic", "ent", "28", "7")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def row(self, rid):
        return self.conn.execute("SELECT * FROM clinic_referrals WHERE id = ?", (rid,)).fetchone()

    def refused(self, table, fn, *a, **kw):
        self.conn.commit()
        before = self.count(table)
        with self.assertRaises(S.SpecialtyError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual(self.count(table), before, "a refused request must store nothing")
        return str(cm.exception)

    def refer(self, pid=1, sc=None, priority="routine", at=0, by="asst"):
        return S.refer(self.conn, self.clinic, self.user(by), pid, sc or self.eye, priority, "Blurred vision for a month", now=day(at))

    def accepted(self, at=0, **kw):
        rid = self.refer(at=at, **kw)
        S.accept(self.conn, self.clinic, self.user(), rid, now=day(at))
        return rid

    def booked(self, at=0, visit_day=5, **kw):
        rid = self.accepted(at=at, **kw)
        vid = S.book(self.conn, self.clinic, self.user("asst"), rid, stamp(day(at + visit_day)), now=day(at))
        return rid, vid

    def seen(self, at=0, visit_day=5, **kw):
        rid, vid = self.booked(at=at, visit_day=visit_day, **kw)
        pid = self.row(rid)["patient_id"]
        V.arrive(self.conn, self.clinic, 1, pid, "outpatient", visit_id=vid, now=day(at + visit_day))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=day(at + visit_day, 11))
        return rid, vid


class Clinics(Svc):
    def test_a_clinic_is_saved_and_bad_ones_are_refused(self):
        c = S.get_clinic(self.conn, 1, self.eye)
        self.assertEqual((c["code"], c["name"], c["routine_days"], c["urgent_days"]), ("EYE", "Eye clinic", 42, 14))
        bad = [("", "N", "ent", "10", "5"), ("X" * 21, "N", "ent", "10", "5"), ("P", "", "ent", "10", "5"), ("P", "N" * 81, "ent", "10", "5"),
               ("P", "N", "astrology", "10", "5"), ("P", "N", "ent", "0", "0"), ("P", "N", "ent", "366", "5"), ("P", "N", "ent", "x", "5"),
               ("P", "N", "ent", "10", "11"), ("P", "N", "ent", "10", "-1"), ("ent", "Same code", "ent", "10", "5")]
        for b in bad:
            self.refused("specialty_clinics", S.save_clinic, self.conn, self.clinic, 1, None, *b)
        S.save_clinic(self.conn, self.clinic, 1, None, "P", "Edge", "other", "365", "365")
        S.save_clinic(self.conn, self.clinic, 1, self.eye, "EYE", "Eye clinic", "ophthalmology", "30", "10", active=False)
        self.assertEqual(S.get_clinic(self.conn, 1, self.eye)["active"], 0)
        self.refused("specialty_clinics", S.save_clinic, self.conn, self.other, 1, self.eye, "EYE", "Theirs", "ent", "10", "5")
        self.refused("specialty_clinics", S.save_clinic, self.conn, self.clinic, 1, self.ent, "EYE", "Code taken", "ent", "10", "5")
        self.assertEqual(S.clinics(self.conn, 2), [])
        self.assertEqual(self.count("audit_log", "action = 'specialty.clinic.save'"), 4)


class Referrals(Svc):
    def test_the_whole_road_from_referral_to_outcome(self):
        rid, vid = self.seen(priority="urgent")
        self.assertEqual(self.row(rid)["status"], "booked")
        self.assertEqual(V.get(self.conn, 1, vid)["reason"], "Eye clinic")              # the typed reason stays on the referral
        S.record_outcome(self.conn, self.clinic, self.user("asst"), rid, "discharged", now=day(5, 12))
        r = self.row(rid)
        self.assertEqual((r["status"], r["outcome"], r["seen_at"]), ("closed", "discharged", stamp(day(5))))
        self.assertEqual(S.waited(S.for_patient(self.conn, self.clinic, 1, now=day(9))[0], day(9)), 5)
        actions = [a for (a,) in self.conn.execute("SELECT action FROM audit_log WHERE action LIKE 'specialty.%' ORDER BY id")]
        self.assertEqual(actions, ["specialty.clinic.save", "specialty.clinic.save", "specialty.refer", "specialty.accept", "specialty.book", "specialty.outcome"])
        for (detail,) in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'specialty.%'"):
            self.assertNotIn("Blurred", detail or "")

    def test_bad_referrals_are_refused(self):
        for pid, sc, pr, reason in ((99, self.eye, "routine", "Fine reason"), (3, self.eye, "routine", "Fine reason"), (1, 999, "routine", "Fine reason"),
                                    (1, self.eye, "soon", "Fine reason"), (1, self.eye, "routine", "  ok "), (1, self.eye, "routine", None),
                                    (1, self.eye, "routine", "x" * 501), ("1", self.eye, "routine", "Fine reason")):
            self.refused("clinic_referrals", S.refer, self.conn, self.clinic, self.user(), pid, sc, pr, reason, now=NOW)
        other = S.save_clinic(self.conn, self.other, 1, None, "EYE", "Their eye clinic", "ophthalmology", "10", "5")
        self.refused("clinic_referrals", S.refer, self.conn, self.clinic, self.user(), 1, other, "routine", "Fine reason", now=NOW)
        S.save_clinic(self.conn, self.clinic, 1, self.ent, "ENT", "ENT clinic", "ent", "28", "7", active=False)
        self.refused("clinic_referrals", S.refer, self.conn, self.clinic, self.user(), 1, self.ent, "routine", "Fine reason", now=NOW)
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 2")
        self.refused("clinic_referrals", S.refer, self.conn, self.clinic, self.user(), 2, self.eye, "routine", "Fine reason", now=NOW)
        rid = S.refer(self.conn, self.clinic, self.user(), 1, self.eye, "routine", "  two   spaces  ", now=NOW)
        self.assertEqual(self.row(rid)["reason"], "two spaces")

    def test_one_open_referral_per_person_per_clinic(self):
        rid = self.refer()
        msg = self.refused("clinic_referrals", self.refer)
        self.assertEqual(msg, "This person already has an open referral to that clinic.")
        self.refer(sc=self.ent)                                                         # another clinic is fine
        self.refer(pid=2)                                                               # another person is fine
        S.decline(self.conn, self.clinic, self.user(), rid, "not_needed", now=NOW)
        self.refer()                                                                    # a closed one does not count
        self.conn.commit()
        with self.assertRaises(Exception):                                              # and the database holds the line too
            self.conn.execute("INSERT INTO clinic_referrals(clinic_id, patient_id, specialty_clinic_id, priority, reason, referred_at) VALUES (1,1,?,'routine','x','2026-12-08 10:00')",
                              (self.eye,))
        self.conn.rollback()

    def test_only_a_dentist_or_manager_accepts_or_declines_and_only_once(self):
        rid = self.refer()
        for who in ("asst", "desk"):
            self.refused("audit_log", S.accept, self.conn, self.clinic, self.user(who), rid, now=NOW)
            self.refused("audit_log", S.decline, self.conn, self.clinic, self.user(who), rid, "not_needed", now=NOW)
        self.refused("audit_log", S.accept, self.conn, self.clinic, self.user(), rid, "soon", now=NOW)
        self.refused("audit_log", S.decline, self.conn, self.clinic, self.user(), rid, "too busy", now=NOW)
        self.refused("audit_log", S.accept, self.conn, self.other, self.user("mgr2"), rid, now=NOW)
        S.accept(self.conn, self.clinic, self.user("mgr"), rid, "urgent", now=NOW)
        self.assertEqual((self.row(rid)["status"], self.row(rid)["priority"]), ("accepted", "urgent"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'specialty.accept'").fetchone()[0], "priority changed")
        self.refused("audit_log", S.accept, self.conn, self.clinic, self.user(), rid, now=NOW)
        self.refused("audit_log", S.decline, self.conn, self.clinic, self.user(), rid, "not_needed", now=NOW)
        other = self.refer(pid=2)
        S.decline(self.conn, self.clinic, self.user(), other, "wrong_clinic", now=NOW)
        self.assertEqual((self.row(other)["status"], self.row(other)["end_reason"]), ("declined", "wrong_clinic"))

    def test_booking_rules(self):
        rid = self.refer()
        self.refused("visits", S.book, self.conn, self.clinic, self.user(), rid, stamp(day(3)), now=NOW)        # not accepted yet
        S.accept(self.conn, self.clinic, self.user(), rid, now=NOW)
        for when in ("", "tomorrow", stamp(day(-1))):
            self.refused("visits", S.book, self.conn, self.clinic, self.user(), rid, when, now=NOW)
        self.refused("visits", S.book, self.conn, self.clinic, self.user(), rid, stamp(day(3)), provider_id=2, now=NOW)  # another clinic's dentist
        vid = S.book(self.conn, self.clinic, self.user(), rid, stamp(day(3)), provider_id=1, now=NOW)
        v = V.get(self.conn, 1, vid)
        self.assertEqual((v["visit_type"], v["status"], v["planned_for"], v["provider_id"]), ("outpatient", "planned", stamp(day(3)), 1))
        self.refused("visits", S.book, self.conn, self.clinic, self.user(), rid, stamp(day(4)), now=NOW)        # already booked
        V.no_show(self.conn, self.clinic, 1, vid, now=day(3))
        vid2 = S.book(self.conn, self.clinic, self.user(), rid, stamp(day(10)), now=day(3))                    # a missed visit is booked again
        self.assertEqual((self.row(rid)["visit_id"], self.row(rid)["bookings"]), (vid2, 2))
        V.cancel(self.conn, self.clinic, 1, vid2, "Clinician away", now=day(4))
        self.assertEqual(S.book(self.conn, self.clinic, self.user(), rid, stamp(day(12)), now=day(4)) > vid2, True)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'specialty.book' ORDER BY id DESC").fetchone()[0], "rebooked")

    def test_the_outcome_needs_a_finished_visit(self):
        rid, vid = self.booked()
        self.refused("audit_log", S.record_outcome, self.conn, self.clinic, self.user(), rid, "discharged", now=day(5))     # not yet come
        V.arrive(self.conn, self.clinic, 1, 1, "outpatient", visit_id=vid, now=day(5))
        self.refused("audit_log", S.record_outcome, self.conn, self.clinic, self.user(), rid, "discharged", now=day(5))     # still here
        V.finish(self.conn, self.clinic, 1, vid, "left_early", now=day(5, 11))
        msg = self.refused("audit_log", S.record_outcome, self.conn, self.clinic, self.user(), rid, "discharged", now=day(5, 12))
        self.assertEqual(msg, "The person has to have been seen first: finish the clinic visit, then record the outcome.")
        rid2, _ = self.seen(pid=2)
        self.refused("audit_log", S.record_outcome, self.conn, self.clinic, self.user(), rid2, "cured", now=day(6))
        S.record_outcome(self.conn, self.clinic, self.user(), rid2, "follow_up", now=day(6))
        self.refused("audit_log", S.record_outcome, self.conn, self.clinic, self.user(), rid2, "discharged", now=day(6))   # once only

    def test_cancelling_also_cancels_the_planned_visit(self):
        rid, vid = self.booked()
        self.refused("audit_log", S.cancel, self.conn, self.clinic, self.user(), rid, "bored", now=NOW)
        S.cancel(self.conn, self.clinic, self.user("asst"), rid, "moved_away", now=day(1))
        self.assertEqual((self.row(rid)["status"], self.row(rid)["end_reason"]), ("cancelled", "moved_away"))
        self.assertEqual(V.get(self.conn, 1, vid)["status"], "cancelled")
        self.refused("audit_log", S.cancel, self.conn, self.clinic, self.user(), rid, "duplicate", now=day(1))
        rid2, vid2 = self.booked(pid=2)
        V.arrive(self.conn, self.clinic, 1, 2, "outpatient", visit_id=vid2, now=day(5))
        self.refused("audit_log", S.cancel, self.conn, self.clinic, self.user(), rid2, "duplicate", now=day(5))
        V.finish(self.conn, self.clinic, 1, vid2, "home", now=day(5, 11))
        self.refused("audit_log", S.cancel, self.conn, self.clinic, self.user(), rid2, "duplicate", now=day(5, 12))
        rid3 = self.refer(sc=self.ent)
        S.cancel(self.conn, self.clinic, self.user(), rid3, "duplicate", now=NOW)                                   # before it was looked at
        self.assertEqual(self.row(rid3)["status"], "cancelled")

    def test_the_database_keeps_the_states_honest(self):
        rid = self.refer()
        self.conn.commit()
        for sql in ("UPDATE clinic_referrals SET status = 'booked' WHERE id = ?", "UPDATE clinic_referrals SET status = 'closed' WHERE id = ?",
                    "UPDATE clinic_referrals SET status = 'declined' WHERE id = ?", "UPDATE clinic_referrals SET priority = 'soon' WHERE id = ?",
                    "UPDATE clinic_referrals SET outcome = 'follow_up' WHERE id = ?"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, (rid,))
            self.conn.rollback()


class Lists(Svc):
    def test_the_waiting_list_is_urgent_first_then_oldest_and_marks_breaches(self):
        old = self.refer(at=-30)                                                       # routine, 30 days ago: target 42
        older = self.refer(pid=2, at=-50)                                              # routine, 50 days: past target
        urgent = self.refer(sc=self.ent, priority="urgent", at=-1)                      # urgent, 1 day: target 7
        done, _ = self.seen(sc=self.ent, pid=2, at=-20)
        S.record_outcome(self.conn, self.clinic, self.user(), done, "follow_up", now=day(-14))
        rows = S.waiting_list(self.conn, self.clinic, now=NOW)
        self.assertEqual([r["id"] for r in rows], [urgent, older, old])
        self.assertEqual([(r["days"], r["target"], r["over"]) for r in rows], [(1, 7, False), (50, 42, True), (30, 42, False)])
        self.assertEqual([r["id"] for r in S.waiting_list(self.conn, self.clinic, self.eye, now=NOW)], [older, old])
        self.assertEqual(S.waiting_list(self.conn, self.other, now=NOW), [])
        mine = S.for_patient(self.conn, self.clinic, 2, now=NOW)
        self.assertEqual([r["id"] for r in mine], [done, older])
        self.assertEqual(mine[0]["days"], 5)                                            # seen five days after the referral, not counted to today

    def test_a_referral_on_its_target_day_is_not_past_it(self):
        on = self.refer(at=-42)                                                        # routine eye target is 42 days
        past = self.refer(pid=2, at=-43)
        rows = {r["id"]: r for r in S.waiting_list(self.conn, self.clinic, now=NOW)}
        self.assertEqual((rows[on]["days"], rows[on]["over"]), (42, False))
        self.assertEqual((rows[past]["days"], rows[past]["over"]), (43, True))

    def test_seen_on_the_target_day_counts_as_within_target(self):
        a, _ = self.seen(at=-50, visit_day=42)
        S.record_outcome(self.conn, self.clinic, self.user(), a, "discharged", now=day(-8))
        r = S.report(self.conn, self.clinic, stamp(day(-60))[:10], stamp(NOW)[:10], now=NOW)
        eye = [x for x in r["clinics"] if x["clinic"]["id"] == self.eye][0]
        self.assertEqual((eye["seen"], eye["median_days"], eye["in_target_pct"]), (1, 42, 100.0))

    def test_the_report_per_clinic(self):
        a, _ = self.seen(at=-40, visit_day=10)                                          # eye, routine, seen in 10 days: in target
        S.record_outcome(self.conn, self.clinic, self.user(), a, "discharged", now=day(-29))
        b, _ = self.seen(pid=2, at=-60, visit_day=50, priority="urgent")                # eye, urgent, seen in 50 days: past 14
        S.record_outcome(self.conn, self.clinic, self.user(), b, "follow_up", now=day(-9))
        c = self.refer(sc=self.ent, at=-35)
        S.decline(self.conn, self.clinic, self.user(), c, "more_information", now=day(-34))
        self.refer(sc=self.ent, pid=2, at=-31)                                          # still waiting, past 28
        d = self.refer(sc=self.ent, pid=1, at=-30)
        S.cancel(self.conn, self.clinic, self.user(), d, "person_declined", now=day(-29))                          # cancelled is not declined
        self.refer(at=-100)                                                             # before the range: not counted in it
        r = S.report(self.conn, self.clinic, stamp(day(-60))[:10], stamp(NOW)[:10], now=NOW)
        eye, ent = [x for x in r["clinics"] if x["clinic"]["id"] == self.eye][0], [x for x in r["clinics"] if x["clinic"]["id"] == self.ent][0]
        self.assertEqual((eye["referred"], eye["urgent"], eye["seen"], eye["median_days"], eye["in_target_pct"]), (2, 1, 2, 30, 50.0))
        self.assertEqual((eye["waiting_now"], eye["over_target_now"]), (1, 1))
        self.assertEqual((ent["referred"], ent["seen"], ent["declined_total"], ent["declined"]["more_information"], ent["declined"]["person_declined"],
                          ent["cancelled"], ent["waiting_now"], ent["over_target_now"]), (3, 0, 1, 1, 0, 1, 1, 1))
        self.assertIsNone(ent["median_days"])
        for bad in (("2026-12-09", "2026-12-01"), ("2025-01-01", "2026-12-08"), ("8/12/2026", "2026-12-08")):
            with self.assertRaises(S.SpecialtyError):
                S.report(self.conn, self.clinic, *bad, now=NOW)


class Privacy(Svc):
    def test_an_open_referral_holds_up_anonymising_and_the_reason_is_cleared(self):
        rid = self.refer(pid=2)
        said = "A specialty clinic referral is still open. Record its outcome or cancel it first."
        self.assertIn(said, privacy.anonymise_check(self.conn, self.clinic, 2))
        self.assertNotIn(said, privacy.anonymise_check(self.conn, self.clinic, 1))
        S.cancel(self.conn, self.clinic, self.user(), rid, "no_longer_needed", now=NOW)
        self.assertNotIn(said, privacy.anonymise_check(self.conn, self.clinic, 2))
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 2, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.assertEqual(self.row(rid)["reason"], "(removed)")
        self.assertIn("clinic_referrals", privacy.DIRECT)


class Pages(Svc):
    def test_refer_accept_book_and_close_through_the_pages(self):
        asst, dent, mgr = self.login("asst"), self.login("dent"), self.login("mgr")
        page = self.page(asst, "/specialty/patient/1")
        self.assertIn("Refer to a clinic", page)
        self.assertIn("Eye clinic", page)
        self.post(asst, "/specialty/patient/1/refer", {"clinic_id": str(self.eye), "priority": "routine", "reason": "<b>Itchy eyes</b>"})
        page = self.page(asst, "/specialty/patient/1")
        self.assertIn("&lt;b&gt;Itchy eyes&lt;/b&gt;", page)                           # typed words are shown as text
        self.assertIn("A dentist or manager looks at it next.", page)
        rid = self.db().execute("SELECT id FROM clinic_referrals").fetchone()[0]
        self.post(asst, f"/specialty/{rid}/accept", {})
        self.assertEqual(self.db().execute("SELECT status FROM clinic_referrals").fetchone()[0], "waiting")
        self.assertIn("Accept", self.page(dent, "/specialty"))
        self.post(dent, f"/specialty/{rid}/accept", {"priority": "urgent", "back": "/specialty"})
        when = (datetime.date.today() + datetime.timedelta(days=3)).isoformat() + "T09:30"
        r = self.post(asst, f"/specialty/{rid}/book", {"planned_for": when, "provider_id": "1", "back": "https://evil.example/"})
        self.assertNotIn("evil.example", r.headers.get("Location", ""))
        conn = self.db()
        row = conn.execute("SELECT status, priority, visit_id FROM clinic_referrals").fetchone()
        self.assertEqual((row[0], row[1]), ("booked", "urgent"))
        self.assertEqual(conn.execute("SELECT status FROM visits WHERE id = ?", (row[2],)).fetchone()[0], "planned")
        conn.close()
        page = self.page(dent, "/specialty")
        self.assertIn("Booked", page)
        self.assertNotIn("Save the outcome", page)
        self.assertEqual(self.post(self.login("desk"), f"/specialty/{rid}/cancel", {"why": "duplicate"}).status_code, 403)
        self.assertEqual(self.post(self.login("mgr2"), f"/specialty/{rid}/cancel", {"why": "duplicate"}).status_code, 404)
        self.post(asst, f"/specialty/{rid}/cancel", {"why": "duplicate"})
        self.assertEqual(self.db().execute("SELECT status FROM clinic_referrals").fetchone()[0], "cancelled")

    def test_setup_and_report_are_for_managers(self):
        mgr, dent = self.login("mgr"), self.login("dent")
        self.post(mgr, "/specialty/setup", {"code": "AN", "name": "Antenatal clinic", "specialty": "obstetrics", "routine_days": "14", "urgent_days": "3", "active": "1"})
        page = self.page(mgr, "/specialty/setup")
        self.assertIn("Antenatal clinic", page)
        an = self.db().execute("SELECT id FROM specialty_clinics WHERE code = 'AN'").fetchone()[0]
        self.post(mgr, "/specialty/setup", {"sc_id": str(an), "code": "AN", "name": "Antenatal", "specialty": "obstetrics", "routine_days": "14", "urgent_days": "3"})
        self.assertEqual(self.db().execute("SELECT name, active FROM specialty_clinics WHERE id = ?", (an,)).fetchone()[:], ("Antenatal", 0))
        self.post(mgr, "/specialty/setup", {"sc_id": "abc", "code": "ZZ", "name": "Odd", "specialty": "other", "routine_days": "14", "urgent_days": "3"})
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM specialty_clinics WHERE code = 'ZZ'").fetchone()[0], 0)
        self.assertIn("Specialty clinic waiting times", self.page(mgr, "/specialty/report"))
        self.assertIn("Give both dates", self.page(mgr, "/specialty/report?start=x&end=y"))
        for url in ("/specialty/setup", "/specialty/report"):
            self.assertEqual(dent.get(url).status_code, 403)
        self.assertEqual(self.post(dent, "/specialty/setup", {"code": "X", "name": "X", "specialty": "other", "routine_days": "1", "urgent_days": "1"}).status_code, 403)
        self.assertEqual(self.login("desk").get("/specialty").status_code, 403)
        self.assertIn("Specialty clinics", self.page(dent, "/patients/1"))


class Tightened96(Svc):
    """0.97: gaps found by breaking the 0.96 code on purpose (limits at their exact edge, audit lines for declining and cancelling, the report's
    first and last day, and who may use each clinical page)."""

    def audit(self, action):
        return [dict(r) for r in self.conn.execute("SELECT object_type, object_id, detail FROM audit_log WHERE action = ? ORDER BY id", (action,))]

    def test_targets_of_one_day_a_code_of_20_and_a_name_of_80_are_allowed(self):
        sid = S.save_clinic(self.conn, self.clinic, 1, None, "c" * 20, "N" * 80, "ent", "1", "1")
        row = self.conn.execute("SELECT code, name, routine_days, urgent_days FROM specialty_clinics WHERE id = ?", (sid,)).fetchone()
        self.assertEqual((row["code"], len(row["name"]), row["routine_days"], row["urgent_days"]), ("C" * 20, 80, 1, 1))
        S.save_clinic(self.conn, self.clinic, 1, sid, "c" * 20, "N" * 80, "ent", "365", "365")
        for bad in ("0", "366", "", "x"):
            self.refused("specialty_clinics", S.save_clinic, self.conn, self.clinic, 1, None, "NEWC", "New", "ent", bad, "1")

    def test_a_reason_of_three_letters_and_of_500_is_allowed_and_501_is_not(self):
        S.refer(self.conn, self.clinic, self.user("asst"), 1, self.eye, "routine", " abc ", now=day(0))
        S.refer(self.conn, self.clinic, self.user("asst"), 1, self.ent, "routine", "r" * 500, now=day(0))
        self.assertIn("500", self.refused("clinic_referrals", S.refer, self.conn, self.clinic, self.user("asst"), 2, self.eye, "routine", "r" * 501, now=day(0)))

    def test_declining_and_cancelling_are_written_to_the_audit_trail_as_codes(self):
        a = self.refer()
        S.decline(self.conn, self.clinic, self.user(), a, "not_needed", now=day(0))
        b = self.refer(pid=2)
        S.cancel(self.conn, self.clinic, self.user("asst"), b, "duplicate", now=day(0))
        self.assertEqual(self.audit("specialty.decline"), [{"object_type": "patient", "object_id": 1, "detail": "not_needed"}])
        self.assertEqual(self.audit("specialty.cancel"), [{"object_type": "patient", "object_id": 2, "detail": "duplicate"}])

    def test_the_report_takes_a_single_day_and_a_year_of_366_days_but_not_367(self):
        one = S.report(self.conn, self.clinic, "2026-12-08", "2026-12-08", now=day(0))
        self.assertEqual((one["start"], one["end"], len(one["clinics"])), ("2026-12-08", "2026-12-08", 2))
        year = S.report(self.conn, self.clinic, "2026-01-01", "2027-01-01", now=day(0))
        self.assertEqual(len(year["clinics"]), 2)
        self.refused("clinic_referrals", S.report, self.conn, self.clinic, "2026-01-01", "2027-01-02", now=day(0))
        self.refused("clinic_referrals", S.report, self.conn, self.clinic, "2026-12-09", "2026-12-08", now=day(0))

    def test_front_desk_cannot_open_or_use_the_clinical_specialty_pages(self):
        rid = self.refer()
        self.conn.commit()
        desk = self.login("desk")
        for url in ("/specialty", "/specialty/patient/1"):
            self.assertEqual(desk.get(url).status_code, 403, url)
        for url, data in (("/specialty/patient/1/refer", {"clinic_id": str(self.eye), "priority": "routine", "reason": "Needs a look"}),
                          (f"/specialty/{rid}/accept", {}), (f"/specialty/{rid}/decline", {"why": "not_needed"}),
                          (f"/specialty/{rid}/book", {"planned_for": stamp(day(3))}), (f"/specialty/{rid}/outcome", {"outcome": "discharged"}),
                          (f"/specialty/{rid}/cancel", {"why": "duplicate"})):
            self.assertEqual(self.post(desk, url, data).status_code, 403, url)
        conn = self.db()
        self.assertEqual([r[0] for r in conn.execute("SELECT status FROM clinic_referrals")], ["waiting"])
        conn.close()

    def test_a_missing_person_or_referral_is_not_found(self):
        dent = self.login("dent")
        self.assertEqual(dent.get("/specialty/patient/99999").status_code, 404)
        self.assertEqual(self.post(dent, "/specialty/patient/99999/refer", {"clinic_id": str(self.eye), "priority": "routine", "reason": "Needs a look"}).status_code, 404)
        self.assertEqual(self.post(dent, "/specialty/99999/accept", {}).status_code, 404)
        self.assertEqual(self.post(self.login("mgr2"), "/specialty/patient/1/refer", {"clinic_id": str(self.eye), "priority": "routine", "reason": "Needs a look"}).status_code, 404)
