"""v0.189: lines and catheters. Clinical staff record a device put in a person during a visit (a peripheral cannula, central line, PICC,
urinary catheter or other), review it (is it still needed, is the site all right) and record its removal with a reason. A manager sets how
often each kind should be reviewed; no numbers are built in. The devices board lists every device in place in people here, with days in place
and a mark when a review is due or the last review said it is no longer needed. The report counts days in place by kind and removals by
reason. All data here is made up."""
import datetime

from tests.test_v81 import Service as Base, NOW
from dental_os.services import devices as D, merge, privacy, visits as V


def t(minutes=0, days=0):
    return (NOW + datetime.timedelta(days=days, minutes=minutes)).strftime("%Y-%m-%d %H:%M")


def later(minutes=0, days=0):
    return NOW + datetime.timedelta(days=days, minutes=minutes)


class Svc(Base):
    def user(self, name="asst"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def drefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("invasive_devices", "device_reviews", "device_review_hours", "audit_log")
        snap = [tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        if fn is not D.report:
            kw.setdefault("now", NOW)
        with self.assertRaises(D.DeviceError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def visit(self, pid=1, kind="inpatient"):
        vid = self.stay(pid, kind)
        self.conn.commit()
        return vid

    def put(self, vid, kind="peripheral_cannula", site="Left forearm", at=None, now=NOW, user="asst"):
        d = D.insert(self.conn, self.clinic, self.user(user), vid, kind, site, at=at, now=now)
        self.conn.commit()
        return d

    def get(self, did):
        return D.get(self.conn, 1, did)


class Inserting(Svc):
    def test_clinical_staff_record_a_device(self):
        vid = self.visit()
        self.assertEqual(set(D.KINDS), {"peripheral_cannula", "central_line", "picc", "urinary_catheter", "other"})
        self.assertIn("clinical", self.drefused(D.insert, self.user("desk"), vid, "central_line", "Neck"))
        self.assertIn("visit was not found", self.drefused(D.insert, self.user(), 9999, "central_line", ""))
        self.assertIn("visit was not found", self.drefused(D.insert, self.user(), "1", "central_line", ""))
        self.assertIn("kind of device", self.drefused(D.insert, self.user(), vid, "drain", ""))
        self.assertIn("60", self.drefused(D.insert, self.user(), vid, "central_line", "x" * 61))
        self.assertIn("future", self.drefused(D.insert, self.user(), vid, "central_line", "", at=t(1)))
        self.assertIn("before the person arrived", self.drefused(D.insert, self.user(), vid, "central_line", "", at=t(-1)))
        self.assertIn("2026-12-31 14:30", self.drefused(D.insert, self.user(), vid, "central_line", "", at="soon"))
        d = self.put(vid, "central_line", "  Right   neck ")
        r = self.get(d)
        self.assertEqual((r["patient_id"], r["visit_id"], r["kind"], r["site"], r["inserted_at"], r["inserted_by"], r["removed_at"]),
                         (1, vid, "central_line", "Right neck", "2026-12-08 10:00", self.user()["id"], None))
        self.assertTrue(self.put(vid, "central_line", "Right neck"))                # two devices of a kind are allowed
        self.assertIsNone(D.get(self.conn, 2, d))

    def test_only_a_person_who_is_here_and_not_an_outpatient(self):
        out = self.visit(2, "outpatient")
        self.assertIn("outpatient", self.drefused(D.insert, self.user(), out, "peripheral_cannula", ""))
        vid = self.visit()
        V.finish(self.conn, self.clinic, 1, vid, "home", now=later(60))
        self.conn.commit()
        self.assertIn("not here", self.drefused(D.insert, self.user(), vid, "peripheral_cannula", "", now=later(90)))
        theirs = V.arrive(self.conn, self.other, 5, 3, "inpatient", now=NOW)
        self.conn.commit()
        self.assertIn("visit was not found", self.drefused(D.insert, self.user(), theirs, "peripheral_cannula", ""))
        self.assertTrue(self.put(self.visit(2, "emergency")))

    def test_the_audit_trail_carries_no_typed_words(self):
        vid = self.visit()
        d = self.put(vid, "urinary_catheter", "Secret words")
        D.review(self.conn, self.clinic, self.user(), d, False, True, now=later(60))
        D.remove(self.conn, self.clinic, self.user(), d, "not_needed", now=later(90))
        self.conn.commit()
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'device.%' ORDER BY id").fetchall()
        self.assertEqual([(r["action"], r["detail"]) for r in rows],
                         [("device.insert", "urinary_catheter"), ("device.review", "not_needed"), ("device.remove", "not_needed")])
        self.assertNotIn("Secret", " ".join(str(r["detail"]) for r in self.conn.execute("SELECT detail FROM audit_log")))


class Reviewing(Svc):
    def test_a_review_and_a_removal(self):
        vid = self.visit()
        d = self.put(vid)
        self.assertIn("clinical", self.drefused(D.review, self.user("desk"), d, True, True))
        self.assertIn("not found", self.drefused(D.review, self.user(), 9999, True, True))
        self.assertIn("before it was put in", self.drefused(D.review, self.user(), d, True, True, at=t(-1)))
        self.assertIn("future", self.drefused(D.review, self.user(), d, True, True, at=t(1)))
        D.review(self.conn, self.clinic, self.user(), d, True, False, at=t(30), now=later(60))
        self.conn.commit()
        rv = D.reviews(self.conn, 1, d)
        self.assertEqual([(r["reviewed_at"], r["still_needed"], r["site_ok"]) for r in rv], [("2026-12-08 10:30", 1, 0)])
        self.assertIn("reason", self.drefused(D.remove, self.user(), d, "fell out", now=later(60)))
        self.assertIn("before it was put in", self.drefused(D.remove, self.user(), d, "failed", at=t(-1), now=later(60)))
        D.remove(self.conn, self.clinic, self.user(), d, "suspected_infection", at=t(45), now=later(60))
        self.conn.commit()
        r = self.get(d)
        self.assertEqual((r["removed_at"], r["removal_reason"], r["removed_by"]), ("2026-12-08 10:45", "suspected_infection", self.user()["id"]))
        self.assertIn("already out", self.drefused(D.remove, self.user(), d, "failed", now=later(60)))
        self.assertIn("already out", self.drefused(D.review, self.user(), d, True, True, now=later(60)))

    def test_a_mistaken_record_is_struck_out_by_a_dentist_or_manager(self):
        d = self.put(self.visit())
        self.assertIn("dentist or a manager", self.drefused(D.strike, self.user(), d, "duplicate"))
        self.assertIn("reason", self.drefused(D.strike, self.user("dent"), d, "bored"))
        D.strike(self.conn, self.clinic, self.user("dent"), d, "entered_in_error", now=NOW)
        self.conn.commit()
        self.assertEqual(self.get(d)["void_reason"], "entered_in_error")
        self.assertIn("struck out", self.drefused(D.strike, self.user("dent"), d, "duplicate"))
        self.assertIn("struck out", self.drefused(D.remove, self.user(), d, "failed"))
        self.assertIn("struck out", self.drefused(D.review, self.user(), d, True, True))
        self.assertEqual([x["status"] for x in D.for_patient(self.conn, 1, 1)], ["struck"])

    def test_a_manager_sets_how_often_each_kind_is_reviewed(self):
        self.assertIn("manager", self.drefused(D.set_review_hours, self.user("dent"), "central_line", "24"))
        self.assertIn("kind of device", self.drefused(D.set_review_hours, self.user("mgr"), "drain", "24"))
        for bad in ("0", "169", "x", "1.5", " 2 4"):
            self.assertIn("1 to 168", self.drefused(D.set_review_hours, self.user("mgr"), "central_line", bad))
        D.set_review_hours(self.conn, self.clinic, self.user("mgr"), "central_line", " 24 ", now=NOW)
        D.set_review_hours(self.conn, self.clinic, self.user("mgr"), "central_line", "12", now=NOW)
        D.set_review_hours(self.conn, self.clinic, self.user("mgr"), "urinary_catheter", "168", now=NOW)
        self.conn.commit()
        self.assertEqual(D.review_hours(self.conn, 1), {"central_line": 12, "urinary_catheter": 168})
        self.assertEqual(D.review_hours(self.conn, 2), {})
        D.set_review_hours(self.conn, self.clinic, self.user("mgr"), "urinary_catheter", "", now=NOW)
        self.conn.commit()
        self.assertEqual(D.review_hours(self.conn, 1), {"central_line": 12})


class Board(Svc):
    def test_the_board_lists_devices_in_people_here_with_review_marks(self):
        vid = self.visit()
        cvc = self.put(vid, "central_line", "Neck")
        pvc = self.put(vid, "peripheral_cannula", "Arm")
        rows = D.board(self.conn, self.clinic, now=later(days=2))
        self.assertEqual([(r["id"], r["days"], r["due"], r["not_needed"]) for r in rows], [(cvc, 3, False, False), (pvc, 3, False, False)])
        D.set_review_hours(self.conn, self.clinic, self.user("mgr"), "central_line", "24", now=NOW)
        self.conn.commit()
        self.assertEqual([r["due"] for r in D.board(self.conn, self.clinic, now=later(minutes=24 * 60 - 1))], [False, False])
        self.assertEqual([r["due"] for r in D.board(self.conn, self.clinic, now=later(minutes=24 * 60))], [True, False])
        D.review(self.conn, self.clinic, self.user(), cvc, False, True, now=later(minutes=24 * 60))
        self.conn.commit()
        r = D.board(self.conn, self.clinic, now=later(minutes=24 * 60 + 1))[0]
        self.assertEqual((r["due"], r["not_needed"], r["last_review"]), (False, True, "2026-12-09 10:00"))
        self.assertEqual(D.board(self.conn, self.clinic, now=later(minutes=48 * 60))[0]["due"], True)
        D.remove(self.conn, self.clinic, self.user(), cvc, "not_needed", now=later(days=2))
        self.conn.commit()
        self.assertEqual([r["id"] for r in D.board(self.conn, self.clinic, now=later(days=2))], [pvc])
        V.finish(self.conn, self.clinic, 1, vid, "home", now=later(days=2, minutes=5))
        self.conn.commit()
        self.assertEqual(D.board(self.conn, self.clinic, now=later(days=3)), [])
        self.assertEqual([x["status"] for x in D.for_patient(self.conn, 1, 1)], ["left_in", "removed"])
        self.assertEqual(D.board(self.conn, self.other, now=later(days=2)), [])


class Report(Svc):
    def test_days_in_place_by_kind_and_removals_by_reason(self):
        vid = self.visit()
        a = self.put(vid, "urinary_catheter", at=t(0))                         # in on 8 December
        b = self.put(vid, "central_line", at=t(0))
        c = self.put(vid, "central_line", at=t(0))
        D.remove(self.conn, self.clinic, self.user(), a, "not_needed", at=t(0, 2), now=later(days=3))   # out on 10 December: 3 days
        D.strike(self.conn, self.clinic, self.user("dent"), c, "duplicate", now=later(days=3))
        self.conn.commit()
        out = D.report(self.conn, self.clinic, "2026-12-01", "2026-12-10")
        self.assertEqual(out["days"], {"urinary_catheter": 3, "central_line": 3})           # b still in: 8 to 10 December
        self.assertEqual(out["removed"], {"not_needed": 1})
        self.assertEqual(out["inserted"], {"urinary_catheter": 1, "central_line": 1})
        self.assertEqual(D.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["days"], {"urinary_catheter": 1, "central_line": 1})
        self.assertEqual(D.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["inserted"], {})
        self.assertIn("2026-12-31", self.drefused(D.report, "2026-12-01", "soon"))
        self.assertIn("comes after", self.drefused(D.report, "2026-12-10", "2026-12-01"))
        self.assertIn("one year", self.drefused(D.report, "2025-01-01", "2026-12-31"))
        self.assertEqual(D.report(self.conn, self.other, "2026-12-01", "2026-12-10")["days"], {})
        self.assertTrue(b)


class Data(Svc):
    def test_devices_are_patient_data_and_the_database_keeps_the_rules(self):
        self.assertIn("invasive_devices", privacy.DIRECT)
        self.assertEqual(privacy.CHILD.get("device_reviews"), ("device_id", "invasive_devices"))
        d = self.put(self.visit())
        for sql in ("UPDATE invasive_devices SET removed_at = '2026-12-08 11:00'",
                    "UPDATE invasive_devices SET removed_at = '2026-12-08 09:00', removal_reason = 'failed'",
                    "UPDATE invasive_devices SET kind = 'drain'"):
            with self.assertRaises(Exception):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertTrue(d)

    def test_devices_move_with_a_merge(self):
        d = self.put(self.visit(2))
        merge.merge(self.conn, self.clinic, 1, 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.get(d)["patient_id"], 1)


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now - datetime.timedelta(hours=1))
        self.conn.commit()
        mgr, asst, desk = self.login("mgr"), self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/devices").status_code, 200)
        self.post(asst, f"/devices/visit/{vid}", {"kind": "central_line", "site": "Right neck", "at": ""})
        d = self.conn.execute("SELECT * FROM invasive_devices").fetchone()
        self.assertEqual((d["kind"], d["site"]), ("central_line", "Right neck"))
        out = self.post(asst, f"/devices/visit/{vid}", {"kind": "drain", "site": "", "at": ""}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("kind of device", out)
        self.assertIn("Right neck", self.page(asst, "/devices"))
        self.assertIn("Right neck", self.page(asst, f"/devices/visit/{vid}"))
        self.assertIn("Right neck", self.page(asst, "/devices/patient/1"))
        self.post(asst, f"/devices/{d['id']}/review", {"still_needed": "0", "site_ok": "1", "at": ""})
        self.assertEqual([r["still_needed"] for r in D.reviews(self.conn, 1, d["id"])], [0])
        self.assertIn("No longer needed", self.page(asst, "/devices"))
        self.post(mgr, "/devices/hours", {"kind": "central_line", "hours": "24"})
        self.assertEqual(D.review_hours(self.conn, 1), {"central_line": 24})
        self.post(asst, f"/devices/{d['id']}/remove", {"reason": "not_needed", "at": ""})
        self.assertEqual(self.get(d["id"])["removal_reason"], "not_needed")
        self.assertIn("Days in place", self.page(asst, "/devices?start=2026-01-01&end=2026-12-31"))
        self.assertEqual(asst.get("/devices/patient/3").status_code, 404)
        self.assertEqual(asst.get("/devices/visit/9999").status_code, 404)
        self.assertIn('href="/devices"', self.page(asst, "/nursing"))


class Edges(Svc):
    def test_odd_ids_times_and_rights_are_refused(self):
        vid = self.visit()
        self.assertIn("visit was not found", self.drefused(D.insert, self.user(), True, "central_line", ""))
        self.assertIn("2026-12-31 14:30", self.drefused(D.insert, self.user(), vid, "central_line", "", at="2026-12-08 9:00"))
        d = self.put(vid, at=t(30), now=later(60))
        self.assertEqual(self.get(d)["inserted_at"], "2026-12-08 10:30")          # the time typed, not the time it was recorded
        self.assertIn("not found", self.drefused(D.review, self.user(), True, True, True))
        self.assertIn("not found", self.drefused(D.remove, self.user(), True, "failed"))
        self.assertIn("clinical", self.drefused(D.remove, self.user("desk"), d, "failed", now=later(60)))

    def test_the_latest_review_counts_and_devices_in_place_come_first(self):
        vid = self.visit()
        old = self.put(vid, "urinary_catheter")
        D.review(self.conn, self.clinic, self.user(), old, False, True, now=later(60))
        D.review(self.conn, self.clinic, self.user(), old, True, True, now=later(120))
        self.conn.commit()
        r = D.board(self.conn, self.clinic, now=later(180))[0]
        self.assertEqual((r["last_review"], r["not_needed"]), ("2026-12-08 12:00", False))
        new = self.put(vid, "peripheral_cannula", at=t(150), now=later(150))
        D.remove(self.conn, self.clinic, self.user(), new, "failed", now=later(160))
        self.conn.commit()
        self.assertEqual([(x["id"], x["status"]) for x in D.for_patient(self.conn, 1, 1)], [(old, "in"), (new, "removed")])

    def test_a_struck_device_is_off_the_board_and_a_removal_day_counts(self):
        vid = self.visit()
        a = self.put(vid, "central_line")
        b = self.put(vid, "urinary_catheter")
        D.strike(self.conn, self.clinic, self.user("dent"), a, "duplicate", now=NOW)
        D.remove(self.conn, self.clinic, self.user(), b, "not_needed", at=t(0, 2), now=later(days=2))
        self.conn.commit()
        self.assertEqual(D.board(self.conn, self.clinic, now=later(days=1)), [])
        out = D.report(self.conn, self.clinic, "2026-12-10", "2026-12-11")
        self.assertEqual((out["days"], out["removed"]), ({"urinary_catheter": 1}, {"not_needed": 1}))

    def test_a_removal_after_the_range_is_not_counted_in_it(self):
        d = self.put(self.visit())
        D.remove(self.conn, self.clinic, self.user(), d, "failed", at=t(0, 4), now=later(days=4))
        self.conn.commit()
        out = D.report(self.conn, self.clinic, "2026-12-08", "2026-12-10")
        self.assertEqual((out["days"], out["removed"]), ({"peripheral_cannula": 3}, {}))
