"""v0.203: medicines reconciliation on admission. For an inpatient who is here, clinical staff list the medicines taken before admission from
the sources ticked, each with a dose, how often, a route, what is to happen to it in hospital and whether a difference was found. The list is
finished with a source and medicines (or a tick that the person takes none) and cannot be changed after; a dentist or a manager strikes out a
wrong one. A manager sets within how many hours of admission a list is due (no number is built in). The board marks the lists that are due and
the report counts the stays, the lists finished and those finished in time. All data here is made up."""
from tests.test_v106 import Svc as Base, mins, stamp
from dental_os.services import discharge as D, medrec as MR, merge, privacy, visits as V

TABS = ("med_reconciliations", "med_rec_items", "med_rec_settings", "audit_log")


class Svc(Base):
    def mrefused(self, fn, *a, **kw):
        self.conn.commit()
        snap = [tuple(r) for x in TABS for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")]
        if fn in (MR.start, MR.add_item, MR.finish, MR.strike, MR.set_hours):
            kw.setdefault("now", mins(600))
        with self.assertRaises(MR.RecError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for x in TABS for r in self.conn.execute(f"SELECT * FROM {x} ORDER BY id")], snap)
        return str(cm.exception)

    def begin(self, vid, now=0, user="asst"):
        r = MR.start(self.conn, self.clinic, self.user(user), vid, now=mins(now))
        self.conn.commit()
        return r

    def src(self, rid, keys=("brought_in", "person"), user="asst"):
        MR.set_sources(self.conn, self.clinic, self.user(user), rid, list(keys))
        self.conn.commit()

    def add(self, rid, name="Metformin", dose="500 mg", often="twice a day", route="oral", action="continue", diff=False, now=30):
        i = MR.add_item(self.conn, self.clinic, self.user("asst"), rid, name, dose, often, route, action, difference=diff, now=mins(now))
        self.conn.commit()
        return i

    def done(self, rid, none=False, at=None, now=60, user="asst"):
        MR.finish(self.conn, self.clinic, self.user(user), rid, no_medicines=none, at=None if at is None else stamp(mins(at)), now=mins(now))
        self.conn.commit()

    def hours(self, n):
        MR.set_hours(self.conn, self.clinic, self.user("mgr"), n, now=mins(0))
        self.conn.commit()


class Starting(Svc):
    def test_a_list_is_started_for_an_inpatient_who_is_here(self):
        vid = self.here()                                                             # admitted at 08:00 on 8 December
        self.assertIn("clinical", self.mrefused(MR.start, self.user("desk"), vid))
        for bad in (9999, "1", True, None):
            self.assertIn("stay was not found", self.mrefused(MR.start, self.user(), bad))
        self.assertIn("stay was not found", self.mrefused(MR.start, self.user(), self.here(pid=2, kind="day_case")))
        self.assertIsNone(MR.stay(self.conn, 2, vid))
        r = self.begin(vid)
        row = MR.get(self.conn, 1, r)
        self.assertEqual((row["patient_id"], row["visit_id"], row["status"], row["sources"], row["started_at"], row["started_by"], row["no_medicines"]),
                         (1, vid, "open", "", "2026-12-08 10:00", self.user("asst")["id"], 0))
        self.assertIsNone(MR.get(self.conn, 2, r))
        self.assertEqual(MR.live(self.conn, 1, vid)["id"], r)
        self.assertIsNone(MR.live(self.conn, 2, vid))
        self.assertIn("already has", self.mrefused(MR.start, self.user(), vid))
        self.assertEqual(self.sql("SELECT action, detail FROM audit_log WHERE action LIKE 'medrec.%'")[0][:], ("medrec.start", str(vid)))

    def test_the_person_must_still_be_here_and_not_anonymised(self):
        vid = self.here()
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(10))
        self.conn.commit()
        self.assertIn("must be here as an inpatient", self.mrefused(MR.start, self.user(), vid))
        v2 = self.here(pid=4)
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-08' WHERE id = 4")
        self.assertIn("anonymised", self.mrefused(MR.start, self.user(), v2))


class Listing(Svc):
    def setUp(self):
        super().setUp()
        self.vid = self.here()
        self.rid = self.begin(self.vid)

    def test_sources_are_ticked_from_the_list(self):
        self.assertIn("clinical", self.mrefused(MR.set_sources, self.user("desk"), self.rid, ["person"]))
        for bad in (["shop"], "person", [1], None, ("person", "the neighbour")):
            self.assertIn("sources from the list", self.mrefused(MR.set_sources, self.user(), self.rid, bad))
        for bad in (9999, "1", True):
            self.assertIn("reconciliation was not found", self.mrefused(MR.set_sources, self.user(), bad, ["person"]))
        self.src(self.rid, ["person", "brought_in", "person"])
        self.assertEqual(MR.sources(MR.get(self.conn, 1, self.rid)), ["brought_in", "person"])     # in the list's order, once each
        self.src(self.rid, ("pharmacy",))
        self.assertEqual(MR.get(self.conn, 1, self.rid)["sources"], "pharmacy")
        self.src(self.rid, [])
        self.assertEqual(MR.get(self.conn, 1, self.rid)["sources"], "")
        self.assertEqual([r[0] for r in self.sql("SELECT detail FROM audit_log WHERE action = 'medrec.sources' ORDER BY id")], ["2", "1", "0"])

    def test_a_medicine_is_added_and_taken_off(self):
        self.assertIn("clinical", self.mrefused(MR.add_item, self.user("desk"), self.rid, "Metformin", "", "", "oral", "continue"))
        self.assertIn("reconciliation was not found", self.mrefused(MR.add_item, self.user(), 9999, "Metformin", "", "", "oral", "continue"))
        for bad in ("", "   ", None):
            self.assertIn("medicine's name", self.mrefused(MR.add_item, self.user(), self.rid, bad, "", "", "oral", "continue"))
        self.assertIn("120 characters", self.mrefused(MR.add_item, self.user(), self.rid, "x" * 121, "", "", "oral", "continue"))
        self.assertIn("dose to 60", self.mrefused(MR.add_item, self.user(), self.rid, "Metformin", "x" * 61, "", "oral", "continue"))
        self.assertIn("how often to 60", self.mrefused(MR.add_item, self.user(), self.rid, "Metformin", "", "x" * 61, "oral", "continue"))
        self.assertIn("as text", self.mrefused(MR.add_item, self.user(), self.rid, 5, "", "", "oral", "continue"))
        self.assertIn("as text", self.mrefused(MR.add_item, self.user(), self.rid, "Metformin", 5, "", "oral", "continue"))
        self.assertIn("as text", self.mrefused(MR.add_item, self.user(), self.rid, "Metformin", "", 2, "oral", "continue"))
        for bad in ("by drip", "drip", None, ["oral"]):
            self.assertIn("route", self.mrefused(MR.add_item, self.user(), self.rid, "Metformin", "", "", bad, "continue"))
        self.assertIn("what is to happen", self.mrefused(MR.add_item, self.user(), self.rid, "Metformin", "", "", "oral", "later"))
        self.assertIn("difference", self.mrefused(MR.add_item, self.user(), self.rid, "Metformin", "", "", "oral", "continue", difference="1"))
        i = self.add(self.rid, name="  Metformin   modified release ", dose=" 500 mg ", often=None, route="oral", action="change", diff=True)
        row = MR.item(self.conn, 1, i)
        self.assertEqual((row["patient_id"], row["reconciliation_id"], row["name"], row["dose"], row["frequency"], row["route"], row["action"],
                          row["difference"], row["added_at"], row["added_by"]),
                         (1, self.rid, "Metformin modified release", "500 mg", "", "oral", "change", 1, "2026-12-08 10:30", self.user("asst")["id"]))
        self.assertIsNone(MR.item(self.conn, 2, i))
        self.add(self.rid, name="x" * 120, dose="y" * 60, often="z" * 60)                 # the longest of each is taken
        self.assertEqual([x["id"] for x in MR.items(self.conn, 1, self.rid)][0], i)
        self.assertEqual(MR.items(self.conn, 2, self.rid), [])
        self.assertIn("clinical", self.mrefused(MR.remove_item, self.user("desk"), i))
        for bad in (9999, "1", True):
            self.assertIn("not found on the list", self.mrefused(MR.remove_item, self.user(), bad))
        MR.remove_item(self.conn, self.clinic, self.user(), i)
        self.conn.commit()
        self.assertIsNone(MR.item(self.conn, 1, i))
        log = [tuple(r) for r in self.sql("SELECT action, detail FROM audit_log WHERE action LIKE 'medrec.item%' ORDER BY id")]
        self.assertEqual(log, [("medrec.item", "change"), ("medrec.item", "continue"), ("medrec.item_remove", "change")])
        self.assertFalse(any("Metformin" in (r[0] or "") for r in self.sql("SELECT detail FROM audit_log")))

    def test_a_list_holds_sixty_medicines(self):
        for n in range(60):
            self.add(self.rid, name=f"Medicine {n}")
        self.assertIn("60 medicines", self.mrefused(MR.add_item, self.user(), self.rid, "One more", "", "", "oral", "continue"))

    def test_a_list_is_finished_with_a_source_and_medicines_or_none(self):
        self.assertIn("clinical", self.mrefused(MR.finish, self.user("desk"), self.rid))
        self.assertIn("at least one source", self.mrefused(MR.finish, self.user(), self.rid, no_medicines=True))
        self.src(self.rid)
        self.assertIn("Add the medicines", self.mrefused(MR.finish, self.user(), self.rid))
        self.assertIn("yes or no", self.mrefused(MR.finish, self.user(), self.rid, no_medicines="1"))
        i = self.add(self.rid)
        self.assertIn("cannot be marked as taking none", self.mrefused(MR.finish, self.user(), self.rid, no_medicines=True))
        for bad in ("soon", "2026-12-08 9:00", 5):
            self.assertIn("2026-12-31 14:30", self.mrefused(MR.finish, self.user(), self.rid, at=bad))
        self.assertIn("future", self.mrefused(MR.finish, self.user(), self.rid, at=stamp(mins(601))))
        self.assertIn("before the person was admitted", self.mrefused(MR.finish, self.user(), self.rid, at=stamp(mins(-121))))
        self.done(self.rid, at=-120, now=600)                                         # at the very minute of admission
        row = MR.get(self.conn, 1, self.rid)
        self.assertEqual((row["status"], row["done_at"], row["done_by"], row["no_medicines"]), ("done", "2026-12-08 08:00", self.user("asst")["id"], 0))
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'medrec.done'")[0][0], "1")
        for fn, args in ((MR.set_sources, (self.rid, ["person"])), (MR.add_item, (self.rid, "Aspirin", "", "", "oral", "stop")),
                         (MR.remove_item, (i,)), (MR.finish, (self.rid,))):
            self.assertIn("finished and cannot be changed", self.mrefused(fn, self.user(), *args))

    def test_a_person_who_takes_no_medicines(self):
        self.src(self.rid, ["person"])
        self.done(self.rid, none=True)
        row = MR.get(self.conn, 1, self.rid)
        self.assertEqual((row["status"], row["no_medicines"], row["done_at"]), ("done", 1, "2026-12-08 11:00"))
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'medrec.done'")[0][0], "0")

    def test_a_blank_time_is_now_and_the_list_can_be_finished_after_the_person_left(self):
        self.src(self.rid)
        self.add(self.rid)
        V.finish(self.conn, self.clinic, 1, self.vid, "home", now=mins(100))
        self.conn.commit()
        MR.finish(self.conn, self.clinic, self.user(), self.rid, at="  ", now=mins(200))
        self.conn.commit()
        self.assertEqual(MR.get(self.conn, 1, self.rid)["done_at"], "2026-12-08 13:20")

    def test_a_mistaken_list_is_struck_out_and_a_new_one_started(self):
        self.assertIn("dentist or a manager", self.mrefused(MR.strike, self.user("asst"), self.rid, "entered_in_error"))
        for bad in (9999, "1", True):
            self.assertIn("reconciliation was not found", self.mrefused(MR.strike, self.user("dent"), bad, "entered_in_error"))
        self.assertIn("reason", self.mrefused(MR.strike, self.user("dent"), self.rid, "bored"))
        MR.strike(self.conn, self.clinic, self.user("dent"), self.rid, "wrong_person", now=mins(50))
        self.conn.commit()
        row = MR.get(self.conn, 1, self.rid)
        self.assertEqual((row["void_reason"], row["voided_at"], row["voided_by"]), ("wrong_person", "2026-12-08 10:50", self.user("dent")["id"]))
        self.assertIn("already struck out", self.mrefused(MR.strike, self.user("mgr"), self.rid, "entered_in_error"))
        self.assertIn("reconciliation was not found", self.mrefused(MR.add_item, self.user(), self.rid, "Aspirin", "", "", "oral", "stop"))
        self.assertIsNone(MR.live(self.conn, 1, self.vid))
        new = self.begin(self.vid, now=60)
        self.assertEqual(MR.live(self.conn, 1, self.vid)["id"], new)
        self.assertEqual([h["id"] for h in MR.history(self.conn, 1, self.vid)], [self.rid, new])
        self.assertEqual(MR.history(self.conn, 2, self.vid), [])
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'medrec.strike'")[0][0], "wrong_person")

    def test_a_finished_list_can_be_struck_out_by_a_manager(self):
        self.src(self.rid)
        self.add(self.rid)
        self.done(self.rid)
        MR.strike(self.conn, self.clinic, self.user("mgr"), self.rid, "entered_in_error", now=mins(70))
        self.conn.commit()
        self.assertEqual(MR.get(self.conn, 1, self.rid)["void_reason"], "entered_in_error")


class Hours(Svc):
    def test_a_manager_sets_when_a_list_is_due(self):
        self.assertIsNone(MR.hours(self.conn, 1))
        for who in ("dent", "asst", "desk"):
            self.assertIn("Only a manager", self.mrefused(MR.set_hours, self.user(who), "24"))
        self.assertIn("Only a manager", self.mrefused(MR.set_hours, None, "24"))
        for bad in ("0", "169", "1.5", "two", "-4", "\u0662\u0664", None, 24):
            self.assertIn("1 to 168", self.mrefused(MR.set_hours, self.user("mgr"), bad))
        self.hours(" 24 ")
        self.assertEqual(MR.hours(self.conn, 1), 24)
        self.assertIsNone(MR.hours(self.conn, 2))
        self.hours("168")
        self.hours("1")
        self.assertEqual(MR.hours(self.conn, 1), 1)
        self.hours("  ")
        self.assertIsNone(MR.hours(self.conn, 1))
        self.assertEqual([r[0] for r in self.sql("SELECT detail FROM audit_log WHERE action = 'medrec.hours' ORDER BY id")], ["24", "168", "1", "none"])


class Board(Svc):
    def setUp(self):
        super().setUp()
        self.p5 = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Kofi', 'Ansah', '+233200000015', '1970-01-01')").lastrowid
        self.conn.commit()

    def test_inpatients_here_and_lists_due(self):
        a = self.here(at=-120)                                                        # 08:00
        b = self.here(pid=2, at=-60)                                                  # 09:00
        c = self.here(pid=4, at=-30)                                                  # 09:30, left again
        V.finish(self.conn, self.clinic, 1, c, "home", now=mins(-10))
        self.here(pid=self.p5, kind="day_case")
        self.conn.commit()
        rows = MR.board(self.conn, self.clinic, now=mins(0))
        self.assertEqual([(r["id"], r["hours_in"], r["state"], r["due"]) for r in rows], [(a, 2, "none", False), (b, 1, "none", False)])
        self.assertEqual(MR.board(self.conn, self.other, now=mins(0)), [])
        self.hours("2")
        rows = MR.board(self.conn, self.clinic, now=mins(0))                          # due at 10:00 for a, 11:00 for b
        self.assertEqual([(r["id"], r["due"]) for r in rows], [(a, True), (b, False)])
        self.assertEqual([r["due"] for r in MR.board(self.conn, self.clinic, now=mins(-1))], [False, False])
        self.assertEqual([r["hours_in"] for r in MR.board(self.conn, self.clinic, now=mins(40))], [2, 1])   # whole hours, never rounded up
        r = self.begin(a)
        self.assertEqual([(x["state"], x["due"]) for x in MR.board(self.conn, self.clinic, now=mins(0))], [("open", True), ("none", False)])
        self.src(r)
        self.add(r)
        self.done(r)
        rows = MR.board(self.conn, self.clinic, now=mins(120))
        self.assertEqual([(x["state"], x["due"]) for x in rows], [("done", False), ("none", True)])
        self.assertEqual(rows[0]["hours_in"], 4)
        MR.strike(self.conn, self.clinic, self.user("dent"), r, "entered_in_error", now=mins(130))
        self.conn.commit()
        self.assertEqual(MR.board(self.conn, self.clinic, now=mins(130))[0]["state"], "none")

    def test_the_report(self):
        for bad in (("2026-12-01", "2026-12-1"), ("2026-12-9", "2026-12-10"), ("soon", "2026-12-10"), (None, "2026-12-10")):
            self.assertIn("2026-12-31", self.mrefused(MR.report, *bad))
        self.assertIn("comes after", self.mrefused(MR.report, "2026-12-09", "2026-12-08"))
        self.assertIn("one year", self.mrefused(MR.report, "2026-01-01", "2027-01-02"))
        self.assertEqual(MR.report(self.conn, self.clinic, "2026-01-01", "2027-01-01")["stays"], 0)  # 366 days is allowed
        a = self.here(at=-120)                                                        # 08:00
        b = self.here(pid=2, at=-60)                                                  # 09:00
        c = self.here(pid=4, at=-30)                                                  # 09:30
        self.here(pid=self.p5, kind="day_case")
        ra = self.begin(a)
        self.src(ra)
        self.add(ra, action="continue", diff=True)
        self.add(ra, name="Aspirin", action="stop", diff=True)
        self.add(ra, name="Ramipril", action="hold")
        self.done(ra, at=0)                                                           # 2 hours after admission
        rb = self.begin(b)
        self.src(rb)
        self.add(rb, name="Insulin", action="change")
        self.done(rb, at=300, now=300)                                                       # 6 hours after admission
        rc = self.begin(c)
        self.src(rc)
        self.add(rc, name="Struck", action="stop", diff=True)
        self.done(rc)
        MR.strike(self.conn, self.clinic, self.user("dent"), rc, "entered_in_error", now=mins(400))
        self.conn.commit()
        rep = MR.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")
        self.assertEqual((rep["stays"], rep["done"], rep["in_time"], rep["in_time_share"], rep["hours"]), (3, 2, None, None, None))
        self.assertEqual(rep["actions"], {"continue": 1, "stop": 1, "hold": 1, "change": 1})
        self.assertEqual(rep["differences"], 2)
        self.hours("6")
        rep = MR.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")
        self.assertEqual((rep["in_time"], rep["in_time_share"], rep["hours"]), (2, 66.7, 6))     # 6 hours on the dot is in time
        self.hours("5")
        self.assertEqual(MR.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["in_time"], 1)
        self.assertEqual(MR.report(self.conn, self.clinic, "2026-12-09", "2026-12-31")["stays"], 0)
        self.assertEqual(MR.report(self.conn, self.other, "2026-12-08", "2026-12-08")["stays"], 0)
        empty = MR.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")
        self.assertEqual((empty["in_time"], empty["in_time_share"]), (0, None))
        self.conn.execute("UPDATE visits SET status = 'cancelled' WHERE id = ?", (b,))
        rep = MR.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")
        self.assertEqual((rep["stays"], rep["done"]), (2, 1))


class Discharge(Svc):
    def section(self, vid):
        body = D.draft(self.conn, self.clinic, vid, now=mins(500))["body"]
        part = body.split("Medicines before admission:\n", 1)[1]
        self.assertLess(body.index("Medicines before admission:"), body.index("Medicines given on the ward:"))
        return part.split("\n\n", 1)[0]

    def test_the_discharge_summary_lists_the_medicines_before_admission(self):
        vid = self.here()
        self.assertEqual(self.section(vid), "- No medicines reconciliation was made")
        r = self.begin(vid)
        self.add(r, name="Metformin", dose="500 mg", often="twice a day", route="oral", action="change", diff=True)
        self.add(r, name="Salbutamol", dose="", often="", route="inhaled", action="continue")
        self.assertEqual(self.section(vid), "- The medicines reconciliation was not finished")
        self.src(r)
        self.done(r)
        self.assertEqual(self.section(vid), "- Metformin 500 mg twice a day, by mouth: continue with a change (a difference was found)\n"
                                            "- Salbutamol, inhaled: continue in hospital")
        self.assertIsNone(MR.live(self.conn, 2, vid))
        MR.strike(self.conn, self.clinic, self.user("dent"), r, "entered_in_error", now=mins(70))
        self.conn.commit()
        self.assertEqual(self.section(vid), "- No medicines reconciliation was made")
        r2 = self.begin(vid, now=80)
        self.src(r2)
        self.done(r2, none=True, now=90)
        self.assertEqual(self.section(vid), "- Took no medicines")


class Data(Svc):
    def test_patient_data_and_the_database_keeps_the_rules(self):
        for t in ("med_reconciliations", "med_rec_items"):
            self.assertIn(t, privacy.DIRECT)
        vid = self.here()
        r = self.begin(vid)
        self.add(r)
        for sql in ("UPDATE med_reconciliations SET status = 'later'", "UPDATE med_reconciliations SET void_reason = 'bored'",
                    "UPDATE med_reconciliations SET status = 'done'", "UPDATE med_reconciliations SET no_medicines = 1",
                    f"INSERT INTO med_reconciliations(clinic_id, patient_id, visit_id, started_at, started_by) VALUES (1, 1, {vid}, '2026-12-08 10:00', 1)",
                    "UPDATE med_rec_items SET route = 'drip'", "UPDATE med_rec_items SET action = 'later'", "UPDATE med_rec_items SET difference = 2",
                    "UPDATE med_rec_items SET name = ''", "UPDATE med_rec_items SET dose = substr(hex(zeroblob(40)), 1, 61)",
                    "INSERT INTO med_rec_settings(clinic_id, hours) VALUES (1, 169)", "INSERT INTO med_rec_settings(clinic_id, hours) VALUES (1, 0)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_lists_move_with_a_merge(self):
        vid = self.here(pid=2)
        r = self.begin(vid)
        i = self.add(r)
        merge.merge(self.conn, self.clinic, 1, 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual((MR.get(self.conn, 1, r)["patient_id"], MR.item(self.conn, 1, i)["patient_id"]), (1, 1))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now.replace(hour=0, minute=0))
        self.conn.commit()
        mgr, asst, desk = self.login("mgr"), self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/ward-medicines/reconciliation").status_code, 200)
        page = self.page(asst, "/ward-medicines/reconciliation")
        self.assertIn(f'href="/ward-medicines/reconciliation/visit/{vid}"', page)
        self.assertIn("Not started", page)
        self.assertIn("Not set", page)
        self.assertIn("No list has been started", self.page(asst, f"/ward-medicines/reconciliation/visit/{vid}"))
        self.post(asst, f"/ward-medicines/reconciliation/visit/{vid}/start", {})
        rec = MR.live(self.conn, 1, vid)
        self.assertIsNotNone(rec)
        self.post(asst, f"/ward-medicines/reconciliation/{rec['id']}/sources", {"source": ["brought_in", "pharmacy"]})
        self.assertEqual(MR.sources(MR.get(self.conn, 1, rec["id"])), ["brought_in", "pharmacy"])
        out = self.post(asst, f"/ward-medicines/reconciliation/{rec['id']}/item", {"name": "", "route": "oral", "action": "continue"},
                        follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the medicine&#39;s name.", out)
        self.post(asst, f"/ward-medicines/reconciliation/{rec['id']}/item",
                  {"name": "<b>Metformin</b>", "dose": "500 mg", "frequency": "twice a day", "route": "oral", "action": "hold", "difference": "1"})
        line = MR.items(self.conn, 1, rec["id"])[0]
        self.assertEqual((line["name"], line["action"], line["difference"]), ("<b>Metformin</b>", "hold", 1))
        page = self.page(asst, f"/ward-medicines/reconciliation/visit/{vid}")
        self.assertIn("&lt;b&gt;Metformin&lt;/b&gt;", page)
        self.assertNotIn("<b>Metformin</b>", page)
        self.assertIn("Hold for now", page)
        self.post(asst, f"/ward-medicines/reconciliation/{rec['id']}/item", {"name": "Aspirin", "route": "oral", "action": "stop"})
        second = MR.items(self.conn, 1, rec["id"])[1]
        self.assertEqual(second["difference"], 0)
        self.post(asst, f"/ward-medicines/reconciliation/item/{second['id']}/remove", {})
        self.assertEqual(len(MR.items(self.conn, 1, rec["id"])), 1)
        self.post(asst, f"/ward-medicines/reconciliation/{rec['id']}/finish", {"no_medicines": "1", "at": ""})
        self.assertEqual(MR.get(self.conn, 1, rec["id"])["status"], "open")                    # medicines and "none" together: refused
        self.post(asst, f"/ward-medicines/reconciliation/{rec['id']}/finish", {"at": ""})
        self.assertEqual(MR.get(self.conn, 1, rec["id"])["status"], "done")
        self.assertIn("Finished", self.page(asst, "/ward-medicines/reconciliation"))
        self.post(asst, "/ward-medicines/reconciliation/hours", {"hours": "24"})
        self.assertIsNone(MR.hours(self.conn, 1))
        self.post(mgr, "/ward-medicines/reconciliation/hours", {"hours": "24"})
        self.assertEqual(MR.hours(self.conn, 1), 24)
        rep = self.page(asst, f"/ward-medicines/reconciliation?start={now.date().isoformat()}&end={now.date().isoformat()}")
        self.assertIn("Within 24 hours", rep)
        self.assertIn("1 inpatient stays began, 1 with a finished list.", rep)
        self.assertIn("Differences found: 1", rep)
        self.post(asst, f"/ward-medicines/reconciliation/{rec['id']}/strike", {"reason": "entered_in_error"})
        self.assertEqual(MR.get(self.conn, 1, rec["id"])["void_reason"], "")
        self.post(mgr, f"/ward-medicines/reconciliation/{rec['id']}/strike", {"reason": "wrong_person"})
        self.assertEqual(MR.get(self.conn, 1, rec["id"])["void_reason"], "wrong_person")
        self.assertIn("Recorded for the wrong person", self.page(asst, f"/ward-medicines/reconciliation/visit/{vid}"))
        for url, data in ((f"/ward-medicines/reconciliation/visit/9999/start", {}), ("/ward-medicines/reconciliation/9999/sources", {}),
                          ("/ward-medicines/reconciliation/9999/item", {}), ("/ward-medicines/reconciliation/item/9999/remove", {}),
                          ("/ward-medicines/reconciliation/9999/finish", {}), ("/ward-medicines/reconciliation/9999/strike", {})):
            self.assertIn(asst.post(url, data=data).status_code, (400, 404))
        self.assertEqual(asst.get("/ward-medicines/reconciliation/visit/9999").status_code, 404)
        self.assertIn('href="/ward-medicines/reconciliation"', self.page(asst, "/ward-medicines"))
