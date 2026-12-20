"""v0.193: infection alerts and isolation. A manager keeps the clinic's list of alert conditions, each with the precautions it needs (CDC's
transmission-based precautions: contact, droplet, airborne) and marks the beds that are single rooms or airborne infection isolation rooms.
Clinical staff raise an alert on a person; a dentist or a manager clears it with a reason or strikes it out. The isolation board shows each
person in a bed with an open alert and whether the room suits the precautions; the report counts new alerts, split as NHSN does into present
on admission (before calendar day 3 of the stay) and hospital onset (day 3 or later, the day of admission being day 1). All data here is
made up."""
import datetime

from tests.test_v81 import Service as Base, NOW
from dental_os.services import audit, infection as I, merge, privacy, wards as W


def day(n=0):
    return (NOW + datetime.timedelta(days=n)).strftime("%Y-%m-%d")


class Svc(Base):
    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def irefused(self, fn, *a, **kw):
        self.conn.commit()
        tabs = ("infection_conditions", "infection_alerts", "isolation_rooms", "audit_log")
        snap = [tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        if fn is not I.report:
            kw.setdefault("now", NOW)
        with self.assertRaises(I.InfectionError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in tabs for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def cond(self, name="MRSA", precaution="contact", clinic=None, user="mgr"):
        c = I.add_condition(self.conn, clinic or self.clinic, self.user(user), name, precaution, now=NOW)
        self.conn.commit()
        return c

    def alert(self, pid=1, cid=None, on=None, source="lab", user="asst", now=NOW):
        a = I.raise_alert(self.conn, self.clinic, self.user(user), pid, cid or self.cond(), on or day(), source, now=now)
        self.conn.commit()
        return a

    def get(self, aid):
        return I.get(self.conn, 1, aid)

    def in_bed(self, pid=1, label="B1", wid=None):
        vid = self.stay(pid)
        bid = self.bed(wid or self.wid, label)
        self.assign(vid, bid)
        self.conn.commit()
        return vid, bid

    def setUp(self):
        super().setUp()
        self.wid = self.ward()
        self.conn.commit()


class Conditions(Svc):
    def test_a_manager_keeps_the_list(self):
        self.assertEqual(set(I.PRECAUTIONS), {"contact", "droplet", "airborne"})
        self.assertIn("manager", self.irefused(I.add_condition, self.user("dent"), "MRSA", "contact"))
        self.assertIn("name", self.irefused(I.add_condition, self.user("mgr"), "   ", "contact"))
        self.assertIn("60", self.irefused(I.add_condition, self.user("mgr"), "x" * 61, "contact"))
        self.assertIn("precautions", self.irefused(I.add_condition, self.user("mgr"), "MRSA", "standard"))
        self.assertIn("precautions", self.irefused(I.add_condition, self.user("mgr"), "MRSA", None))
        c = self.cond("  MRSA ")
        r = self.conn.execute("SELECT * FROM infection_conditions WHERE id = ?", (c,)).fetchone()
        self.assertEqual((r["clinic_id"], r["name"], r["precaution"], r["active"]), (1, "MRSA", "contact", 1))
        self.assertIn("already", self.irefused(I.add_condition, self.user("mgr"), "mrsa", "droplet"))
        self.cond("MRSA", clinic=self.other, user="mgr2")                    # another clinic may use the same name
        self.cond("x" * 60, "airborne")
        self.assertEqual([x["name"] for x in I.conditions(self.conn, 1)], ["MRSA", "x" * 60])

    def test_a_condition_can_be_taken_out_of_use_and_back(self):
        c = self.cond()
        theirs = self.cond("Measles", "airborne", clinic=self.other, user="mgr2")
        self.assertIn("manager", self.irefused(I.set_condition_active, self.user("dent"), c, False))
        self.assertIn("not found", self.irefused(I.set_condition_active, self.user("mgr"), theirs, False))
        self.assertIn("not found", self.irefused(I.set_condition_active, self.user("mgr"), "1", False))
        I.set_condition_active(self.conn, self.clinic, self.user("mgr"), c, False, now=NOW)
        self.conn.commit()
        self.assertEqual(I.conditions(self.conn, 1)[0]["active"], 0)
        self.assertEqual(I.conditions(self.conn, 1, active_only=True), [])
        self.assertIn("out of use", self.irefused(I.raise_alert, self.user("asst"), 1, c, day(), "lab"))
        I.set_condition_active(self.conn, self.clinic, self.user("mgr"), c, True, now=NOW)
        self.conn.commit()
        self.assertTrue(self.alert(cid=c))


class Raising(Svc):
    def test_clinical_staff_raise_an_alert(self):
        c = self.cond()
        self.assertIn("clinical", self.irefused(I.raise_alert, self.user("desk"), 1, c, day(), "lab"))
        self.assertIn("person was not found", self.irefused(I.raise_alert, self.user("asst"), 3, c, day(), "lab"))
        self.assertIn("person was not found", self.irefused(I.raise_alert, self.user("asst"), 9999, c, day(), "lab"))
        theirs = self.cond("MRSA", clinic=self.other, user="mgr2")
        for bad in (theirs, 9999, "1", True):
            self.assertIn("condition", self.irefused(I.raise_alert, self.user("asst"), 1, bad, day(), "lab"))
        self.assertIn("2026-12-31", self.irefused(I.raise_alert, self.user("asst"), 1, c, "8 Dec", "lab"))
        self.assertIn("2026-12-31", self.irefused(I.raise_alert, self.user("asst"), 1, c, "2026-12-8", "lab"))
        self.assertIn("future", self.irefused(I.raise_alert, self.user("asst"), 1, c, day(1), "lab"))
        self.assertIn("how it is known", self.irefused(I.raise_alert, self.user("asst"), 1, c, day(), "rumour"))
        a = self.alert(cid=c, on=day(-3), source="elsewhere")
        r = self.get(a)
        self.assertEqual((r["patient_id"], r["condition_id"], r["identified_on"], r["source"], r["visit_id"], r["raised_at"], r["raised_by"]),
                         (1, c, day(-3), "elsewhere", None, "2026-12-08 10:00", self.user("asst")["id"]))
        self.assertIn("already has an open alert", self.irefused(I.raise_alert, self.user("dent"), 1, c, day(), "lab"))
        self.assertTrue(self.alert(pid=2, cid=c))                               # another person, same condition
        self.assertTrue(self.alert(cid=self.cond("Flu", "droplet")))         # same person, another condition
        self.assertIsNone(I.get(self.conn, 2, a))

    def test_an_alert_raised_during_an_inpatient_stay_is_linked_to_it(self):
        vid, _ = self.in_bed()
        c = self.cond()
        a = self.alert(cid=c)
        self.assertEqual(self.get(a)["visit_id"], vid)
        out = self.stay(2, "outpatient")
        self.conn.commit()
        self.assertIsNone(self.get(self.alert(pid=2, cid=c))["visit_id"])     # an outpatient visit is not a stay
        from dental_os.services import visits as V
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW + datetime.timedelta(hours=1))
        self.conn.commit()
        t = self.cond("TB", "airborne")
        self.assertIsNone(self.get(self.alert(cid=t, now=NOW + datetime.timedelta(hours=2)))["visit_id"])   # a stay that has ended is not linked
        self.assertTrue(out)

    def test_the_audit_trail_carries_no_typed_words(self):
        c = self.cond("Carbapenem resistant organism")
        self.alert(cid=c)
        rows = self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'infection.%' ORDER BY id").fetchall()
        self.assertEqual([(r["action"], r["detail"]) for r in rows], [("infection.condition", "contact"), ("infection.alert", "contact/lab")])
        self.assertNotIn("Carbapenem", " ".join(str(r["detail"]) for r in self.conn.execute("SELECT detail FROM audit_log")))


class Clearing(Svc):
    def test_a_dentist_or_manager_clears_an_alert_with_a_reason(self):
        a = self.alert()
        self.assertIn("dentist or a manager", self.irefused(I.clear, self.user("asst"), a, "tests_negative"))
        self.assertIn("reason", self.irefused(I.clear, self.user("dent"), a, "bored"))
        self.assertIn("not found", self.irefused(I.clear, self.user("dent"), 9999, "tests_negative"))
        I.clear(self.conn, self.clinic, self.user("dent"), a, "tests_negative", now=NOW + datetime.timedelta(hours=2))
        self.conn.commit()
        r = self.get(a)
        self.assertEqual((r["clear_reason"], r["cleared_at"], r["cleared_by"]), ("tests_negative", "2026-12-08 12:00", self.user("dent")["id"]))
        self.assertIn("already cleared", self.irefused(I.clear, self.user("dent"), a, "other"))
        self.assertIn("already cleared", self.irefused(I.strike, self.user("dent"), a, "entered_in_error"))
        self.assertTrue(self.alert(cid=self.get(a)["condition_id"]))        # a new alert for the same condition is allowed once cleared
        self.assertEqual([x["status"] for x in I.for_patient(self.conn, 1, 1)], ["open", "cleared"])
        newer = self.alert(cid=self.cond("Flu", "droplet"), on=day())
        I.clear(self.conn, self.clinic, self.user("dent"), newer, "other", now=NOW)
        self.conn.commit()
        self.assertEqual([(x["status"], x["name"]) for x in I.for_patient(self.conn, 1, 1)],
                         [("open", "MRSA"), ("cleared", "Flu"), ("cleared", "MRSA")])      # open ones first, then newest first

    def test_a_mistaken_alert_is_struck_out_and_kept(self):
        a = self.alert()
        self.assertIn("dentist or a manager", self.irefused(I.strike, self.user("asst"), a, "entered_in_error"))
        self.assertIn("reason", self.irefused(I.strike, self.user("mgr"), a, "other"))
        I.strike(self.conn, self.clinic, self.user("mgr"), a, "wrong_person", now=NOW)
        self.conn.commit()
        self.assertEqual((self.get(a)["void_reason"], self.get(a)["voided_at"]), ("wrong_person", "2026-12-08 10:00"))
        self.assertIn("struck out", self.irefused(I.strike, self.user("mgr"), a, "duplicate"))
        self.assertIn("struck out", self.irefused(I.clear, self.user("mgr"), a, "other"))
        self.assertEqual([x["status"] for x in I.for_patient(self.conn, 1, 1)], ["struck"])
        self.assertEqual(I.open_for(self.conn, 1, [1]), {})
        self.assertTrue(self.alert(cid=self.get(a)["condition_id"]))

    def test_open_alerts_for_several_people(self):
        c1, c2 = self.cond(), self.cond("TB", "airborne")
        self.alert(cid=c1)
        self.alert(cid=c2)
        self.alert(pid=2, cid=c1)
        got = I.open_for(self.conn, 1, [1, 2, 3])
        self.assertEqual({k: [x["name"] for x in v] for k, v in got.items()}, {1: ["MRSA", "TB"], 2: ["MRSA"]})
        self.assertEqual(I.open_for(self.conn, 1, []), {})


class Rooms(Svc):
    def test_a_manager_marks_the_isolation_rooms(self):
        bid = self.bed(self.wid, "SR1")
        self.conn.commit()
        theirs = W.add_bed(self.conn, self.other, 1, W.add_ward(self.conn, self.other, 1, "Their ward", "general"), "X1")
        self.conn.commit()
        self.assertEqual(set(I.ROOMS), {"single", "airborne"})
        self.assertIn("manager", self.irefused(I.set_room, self.user("dent"), bid, "single"))
        self.assertIn("bed was not found", self.irefused(I.set_room, self.user("mgr"), theirs, "single"))
        self.assertIn("bed was not found", self.irefused(I.set_room, self.user("mgr"), "1", "single"))
        self.assertIn("kind of room", self.irefused(I.set_room, self.user("mgr"), bid, "tent"))
        I.set_room(self.conn, self.clinic, self.user("mgr"), bid, "single", now=NOW)
        I.set_room(self.conn, self.clinic, self.user("mgr"), bid, "airborne", now=NOW)
        self.conn.commit()
        self.assertEqual(I.room_kinds(self.conn, 1), {bid: "airborne"})
        self.assertEqual([(r["label"], r["room"]) for r in I.rooms(self.conn, 1)], [("SR1", "airborne")])
        I.set_room(self.conn, self.clinic, self.user("mgr"), bid, "", now=NOW)
        self.conn.commit()
        self.assertEqual(I.room_kinds(self.conn, 1), {})


class Board(Svc):
    def test_the_board_shows_people_in_beds_with_open_alerts_and_whether_the_room_suits(self):
        self.assertEqual(I.SUITABLE, {"contact": ("single", "airborne"), "droplet": ("single", "airborne"), "airborne": ("airborne",)})
        tb, mrsa = self.cond("TB", "airborne"), self.cond()
        _, b1 = self.in_bed(1, "B1")
        _, b2 = self.in_bed(2, "B2")
        self.assertEqual(I.board(self.conn, self.clinic, now=NOW), [])
        a1 = self.alert(1, mrsa)
        rows = I.board(self.conn, self.clinic, now=NOW)
        self.assertEqual([(r["patient_id"], r["bed"], r["ward"], r["precautions"], r["room"], r["suitable"]) for r in rows],
                         [(1, "B1", "Ward A", ["contact"], "", False)])
        I.set_room(self.conn, self.clinic, self.user("mgr"), b1, "single", now=NOW)
        self.conn.commit()
        self.assertTrue(I.board(self.conn, self.clinic, now=NOW)[0]["suitable"])
        self.alert(1, tb)                                                          # airborne needs an airborne isolation room
        r = I.board(self.conn, self.clinic, now=NOW)[0]
        self.assertEqual((r["precautions"], r["suitable"], [c["name"] for c in r["alerts"]]), (["airborne", "contact"], False, ["MRSA", "TB"]))
        I.set_room(self.conn, self.clinic, self.user("mgr"), b1, "airborne", now=NOW)
        self.conn.commit()
        self.assertTrue(I.board(self.conn, self.clinic, now=NOW)[0]["suitable"])
        self.alert(2, tb)
        rows = I.board(self.conn, self.clinic, now=NOW)
        self.assertEqual([(r["patient_id"], r["suitable"]) for r in rows], [(2, False), (1, True)])   # rooms that do not suit come first
        I.clear(self.conn, self.clinic, self.user("dent"), a1, "treatment_done", now=NOW)
        self.conn.commit()
        self.assertEqual([c["name"] for c in I.board(self.conn, self.clinic, now=NOW)[1]["alerts"]], ["TB"])
        self.assertEqual(I.board(self.conn, self.other, now=NOW), [])
        self.assertTrue(b2)

    def test_a_person_who_has_left_their_bed_is_off_the_board(self):
        vid, _ = self.in_bed()
        self.alert()
        W.release(self.conn, self.clinic, 1, vid, now=NOW + datetime.timedelta(hours=1))
        self.conn.commit()
        self.assertEqual(I.board(self.conn, self.clinic, now=NOW + datetime.timedelta(hours=2)), [])


class Report(Svc):
    def test_new_alerts_split_by_present_on_admission_and_hospital_onset(self):
        mrsa, tb = self.cond(), self.cond("TB", "airborne")
        self.alert(1, mrsa, on=day(-1), now=NOW - datetime.timedelta(days=1))   # before the stay: not linked to a stay
        self.in_bed(1, "B1")                                                       # admitted on 8 December (day 1)
        self.in_bed(2, "B2")
        later = NOW + datetime.timedelta(days=2)
        self.alert(1, tb, on=day(1), now=later)                                    # day 2 of the stay: present on admission
        self.alert(2, mrsa, on=day(2), now=later)                                  # day 3: hospital onset
        gone = self.alert(2, tb, on=day(2), now=later)
        I.strike(self.conn, self.clinic, self.user("dent"), gone, "duplicate", now=later)
        self.conn.commit()
        out = I.report(self.conn, self.clinic, day(-7), day(7))
        self.assertEqual({r["name"]: (r["new"], r["on_admission"], r["hospital_onset"], r["outside"]) for r in out["rows"]},
                         {"MRSA": (2, 0, 1, 1), "TB": (1, 1, 0, 0)})
        self.assertEqual((out["new"], out["hospital_onset"], out["open"]), (3, 1, 3))
        first = self.conn.execute("SELECT id FROM infection_alerts ORDER BY id").fetchone()[0]
        I.clear(self.conn, self.clinic, self.user("dent"), first, "treatment_done", now=later)
        self.conn.commit()
        out = I.report(self.conn, self.clinic, day(-7), day(7))
        self.assertEqual((out["new"], out["open"], out["rows"][0]["cleared"]), (3, 2, 1))
        self.assertEqual(I.report(self.conn, self.clinic, day(5), day(7))["new"], 0)
        self.assertIn("2026-12-31", self.irefused(I.report, day(-7), "soon"))
        self.assertIn("comes after", self.irefused(I.report, day(7), day(-7)))
        self.assertIn("one year", self.irefused(I.report, "2025-01-01", "2026-12-31"))
        self.assertEqual(I.report(self.conn, self.other, day(-7), day(7))["new"], 0)


class Privacy(Svc):
    def test_alerts_are_patient_data_and_move_with_a_merge(self):
        self.assertIn("infection_alerts", privacy.DIRECT)
        self.assertNotIn("isolation_rooms", privacy.DIRECT)
        c = self.cond()
        a = self.alert(2, c)
        b = self.alert(1, c)
        with self.assertRaises(merge.MergeError) as cm:                         # two open alerts for one condition cannot become one record
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("same infection condition", str(cm.exception))
        self.conn.rollback()
        I.strike(self.conn, self.clinic, self.user("mgr"), b, "duplicate", now=NOW)
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.get(a)["patient_id"], 1)

    def test_one_open_alert_per_condition_is_kept_by_the_database_too(self):
        c = self.cond()
        self.alert(cid=c)
        with self.assertRaises(Exception):
            self.conn.execute("""INSERT INTO infection_alerts(clinic_id, patient_id, condition_id, identified_on, source, raised_at, raised_by)
                                 VALUES (1, 1, ?, '2026-12-08', 'lab', '2026-12-08 10:00', 1)""", (c,))
        self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE infection_alerts SET cleared_at = '2026-12-08 11:00'")   # a clearing needs its reason
        self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = self.stay(1)
        self.conn.execute("UPDATE visits SET arrived_at = ? WHERE id = ?", (now.strftime("%Y-%m-%d %H:%M"), vid))
        bid = self.bed(self.wid, "SR1")
        W.assign(self.conn, self.clinic, 1, vid, bid, now=now)
        self.conn.commit()
        mgr, asst, desk, dent = self.login("mgr"), self.login("asst"), self.login("desk"), self.login("dent")
        self.assertNotEqual(desk.get("/infection").status_code, 200)
        self.assertNotIn('name="name"', self.page(asst, "/infection/conditions"))
        self.post(mgr, "/infection/conditions", {"name": "MRSA", "precaution": "contact"})
        c = I.conditions(self.conn, 1)[0]["id"]
        out = self.post(mgr, "/infection/conditions", {"name": "", "precaution": "contact"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the condition a name", out)
        self.post(asst, "/infection/patient/1", {"condition_id": str(c), "identified_on": now.strftime("%Y-%m-%d"), "source": "clinical"})
        a = self.conn.execute("SELECT * FROM infection_alerts").fetchone()
        self.assertEqual((a["patient_id"], a["visit_id"], a["source"]), (1, vid, "clinical"))
        self.assertIn("MRSA", self.page(asst, "/infection/patient/1"))
        board = self.page(asst, "/infection")
        self.assertIn("SR1", board)
        self.assertIn("Room does not suit", board)
        self.post(mgr, f"/infection/rooms/{bid}", {"kind": "single"})
        self.assertNotIn("Room does not suit", self.page(asst, "/infection"))
        self.assertIn("SR1", self.page(mgr, "/infection/rooms"))
        self.assertIn('href="/infection"', self.page(asst, "/wards"))
        self.assertIn('href="/infection/patient/1"', self.page(asst, "/wards"))     # the ward board marks a bed with an open alert
        self.post(asst, f"/infection/alert/{a['id']}/clear", {"reason": "tests_negative"})
        self.assertIsNone(self.get(a["id"])["cleared_at"])                     # an assistant cannot clear
        self.post(dent, f"/infection/alert/{a['id']}/clear", {"reason": "tests_negative"})
        self.assertEqual(self.get(a["id"])["clear_reason"], "tests_negative")
        self.assertIn("New alerts", self.page(asst, "/infection?start=2026-01-01&end=2026-12-31"))
        self.assertEqual(asst.get("/infection/patient/3").status_code, 404)
        self.assertEqual(asst.get("/infection/patient/9999").status_code, 404)
