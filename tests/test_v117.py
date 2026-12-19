"""v0.117: immunisations. A manager keeps the clinic's own schedule (no national schedule is shipped), typed in or imported from a CSV file. A dose is
due on the date of birth plus its age. A clinician records a dose given with the day, batch and site; a wrong record is struck out and kept. A person's
card shows every dose's state, and the clinic's list shows everyone with a dose due, longest due first. All data here is made up."""
import datetime

from tests.test_v115 import Svc as Base115, TODAY, day, iso
from dental_os.services import immunise as I, merge, privacy

SCHEDULE = "vaccine,dose,age\nBCG,dose 1,birth\nPolio,dose 1,6 weeks\nPolio,dose 2,10 weeks\nMeasles,dose 1,9 months\n"


class Svc(Base115):
    def setUp(self):
        super().setUp()
        self.set_dob(1, iso(-80))           # 80 days old on TODAY

    def set_dob(self, pid, dob):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = ?", (dob, pid))
        self.conn.commit()

    def sched(self, text=SCHEDULE):
        r = I.import_schedule(self.conn, self.clinic, self.user("mgr"), text, save=True)
        self.conn.commit()
        return {(d["vaccine"], d["dose_label"]): d["id"] for d in I.doses(self.conn, 1)} if r else None

    def give(self, dose, pid=1, on=None, user="dent", **kw):
        i = I.record(self.conn, self.clinic, self.user(user), pid, dose, given_on=on, now=day(), **kw)
        self.conn.commit()
        return i

    def irefused(self, fn, *a, **kw):
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("vaccine_doses", "immunisations")}
        with self.assertRaises(I.ImmuniseError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("vaccine_doses", "immunisations")}, snap)
        return str(cm.exception)


class Schedule(Svc):
    def test_ages_in_days(self):
        self.assertEqual([I.age_days(n, u) for n, u in ((0, "days"), (6, "weeks"), (9, "months"), (1, "years"))], [0, 42, 270, 365])
        for bad in ((-1, "days"), (1, "fortnights"), (True, "days"), ("6", "weeks"), (101, "years"), (36501, "days")):
            with self.assertRaises(I.ImmuniseError):
                I.age_days(*bad)
        self.assertEqual(I.age_days(100, "years"), 36500)
        self.assertEqual([I.age_text(d) for d in (0, 42, 270, 365, 730, 10, 720)], ["at birth", "6 wk", "9 m", "1 y", "2 y", "10 d", "24 m"])

    def test_a_manager_adds_and_changes_doses(self):
        admin = self.user("mgr")
        d = I.save_dose(self.conn, self.clinic, admin, None, "  Rotavirus ", " dose 1 ", 42)
        r = self.conn.execute("SELECT * FROM vaccine_doses WHERE id = ?", (d,)).fetchone()
        self.assertEqual((r["vaccine"], r["dose_label"], r["due_age_days"], r["active"]), ("Rotavirus", "dose 1", 42, 1))
        self.assertEqual(I.save_dose(self.conn, self.clinic, admin, d, "Rotavirus", "dose 1", 49, active=False), d)
        r = self.conn.execute("SELECT * FROM vaccine_doses WHERE id = ?", (d,)).fetchone()
        self.assertEqual((r["due_age_days"], r["active"]), (49, 0))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'immunise.schedule'").fetchone()[0], 2)

    def test_bad_doses_are_refused(self):
        admin = self.user("mgr")
        d = I.save_dose(self.conn, self.clinic, admin, None, "Rotavirus", "dose 1", 42)
        self.conn.commit()
        cases = ((self.user("dent"), None, "Hep B", "dose 1", 0, "Only a manager"), (admin, None, "", "dose 1", 0, "vaccine's name"),
                 (admin, None, "x" * 61, "dose 1", 0, "vaccine's name"), (admin, None, "Hep B", "", 0, "Give the dose"),
                 (admin, None, "Hep B", "x" * 31, 0, "Give the dose"), (admin, None, "Hep B", "dose 1", -1, "Give the age"),
                 (admin, None, "Hep B", "dose 1", 36501, "Give the age"), (admin, None, "Hep B", "dose 1", "0", "Give the age"),
                 (admin, 9999, "Hep B", "dose 1", 0, "was not found"), (admin, None, "ROTAVIRUS", "Dose 1", 0, "already has that dose"))
        for user, did, v, dl, age, words in cases:
            self.assertIn(words, self.irefused(I.save_dose, self.conn, self.clinic, user, did, v, dl, age))
        self.assertEqual(I.save_dose(self.conn, self.clinic, admin, None, "x" * 60, "x" * 30, 36500) > d, True)
        self.assertEqual(I.save_dose(self.conn, self.clinic, admin, d, "rotavirus", "DOSE 1", 42), d)       # its own name, in other letters
        self.conn.commit()
        other = dict(self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone())
        self.assertIn("was not found", self.irefused(I.save_dose, self.conn, other, admin, d, "Rotavirus", "dose 1", 42))

    def test_import_checks_then_saves(self):
        admin = self.user("mgr")
        r = I.import_schedule(self.conn, self.clinic, admin, SCHEDULE)
        self.assertEqual((r["rows"], r["problems"]), ([("BCG", "dose 1", 0), ("Polio", "dose 1", 42), ("Polio", "dose 2", 70), ("Measles", "dose 1", 270)], []))
        self.assertEqual(self.count("vaccine_doses"), 0)
        ids = self.sched()
        self.assertEqual(len(ids), 4)
        self.sched("BCG,dose 1,at birth\nPolio,dose 1,1 week\n\nHib,dose 1,1 year\n")      # a second import updates and adds
        self.assertEqual(self.count("vaccine_doses"), 5)
        self.assertEqual(self.conn.execute("SELECT due_age_days FROM vaccine_doses WHERE id = ?", (ids[("Polio", "dose 1")],)).fetchone()[0], 7)

    def test_import_lists_every_bad_line_and_saves_nothing(self):
        admin = self.user("mgr")
        text = "BCG,dose 1,birth\nPolio,dose 1\nPolio,dose 2,soon\n,dose 1,6 weeks\nMMR,dose 1,six weeks\nOPV,dose 3,4 fortnights\n"
        r = I.import_schedule(self.conn, self.clinic, admin, text)
        self.assertEqual([n for n, _ in r["problems"]], [2, 3, 4, 5, 6])
        self.assertEqual(r["rows"], [("BCG", "dose 1", 0)])
        self.assertIn("Fix every line", self.irefused(I.import_schedule, self.conn, self.clinic, admin, text, save=True))
        self.assertIn("Fix every line", self.irefused(I.import_schedule, self.conn, self.clinic, admin, "", save=True))
        self.assertIn("Only a manager", self.irefused(I.import_schedule, self.conn, self.clinic, self.user("dent"), SCHEDULE))
        big = "".join(f"V{n},dose 1,{n} days\n" for n in range(201))
        r = I.import_schedule(self.conn, self.clinic, admin, big)
        self.assertEqual(r["problems"], [(0, "A file can hold up to 200 doses.")])
        self.assertEqual(I.import_schedule(self.conn, self.clinic, admin, big[:big.index("V200")])["problems"], [])


class Records(Svc):
    def test_a_dose_is_recorded(self):
        ids = self.sched()
        i = self.give(ids[("Polio", "dose 1")], on=iso(-30), batch_no=" AB12 ", site="left_thigh")
        r = self.conn.execute("SELECT * FROM immunisations WHERE id = ?", (i,)).fetchone()
        self.assertEqual((r["patient_id"], r["given_on"], r["batch_no"], r["site"], r["given_by"], r["void_reason"]),
                         (1, iso(-30), "AB12", "left_thigh", self.user()["id"], ""))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'immunise.give'").fetchone()[0] or "", "")
        j = self.give(ids[("BCG", "dose 1")])
        self.assertEqual(self.conn.execute("SELECT given_on, site FROM immunisations WHERE id = ?", (j,)).fetchone()[:], (iso(0), ""))

    def test_bad_records_are_refused(self):
        ids = self.sched()
        polio = ids[("Polio", "dose 1")]
        self.give(polio)
        other_dose = I.save_dose(self.conn, dict(self.other), self.user("mgr"), None, "BCG", "dose 1", 0)
        self.conn.commit()
        other_pid = self.conn.execute("SELECT id FROM patients WHERE clinic_id = 2 LIMIT 1").fetchone()[0]
        cases = ((1, polio, {}, "already recorded"), (9999, ids[("BCG", "dose 1")], {}, "was not found"), (other_pid, ids[("BCG", "dose 1")], {}, "was not found"),
                 ("1", ids[("BCG", "dose 1")], {}, "was not found"), (1, other_dose, {}, "Pick the dose"), (1, None, {}, "Pick the dose"),
                 (1, ids[("BCG", "dose 1")], {"on": iso(1)}, "future"), (1, ids[("BCG", "dose 1")], {"on": iso(-81)}, "before the person was born"),
                 (1, ids[("BCG", "dose 1")], {"on": "20261201"}, "2026-12-31"), (1, ids[("BCG", "dose 1")], {"batch_no": "x" * 41}, "40 characters"),
                 (1, ids[("BCG", "dose 1")], {"site": "nose"}, "where it was given"))
        for pid, dose, kw, words in cases:
            self.assertIn(words, self.irefused(self.give, dose, pid=pid, **kw))
        self.give(ids[("BCG", "dose 1")], on=iso(-80), batch_no="x" * 40)        # the day of birth and 40 characters are fine
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.conn.commit()
        self.assertIn("anonymised", self.irefused(self.give, ids[("Polio", "dose 2")]))

    def test_a_strike_keeps_the_record_and_frees_the_dose(self):
        ids = self.sched()
        polio = ids[("Polio", "dose 1")]
        i = self.give(polio, user="asst")
        self.assertIn("Only the person who recorded it", self.irefused(I.strike, self.conn, self.clinic, self.user("desk"), i, "duplicate"))
        self.assertIn("Pick why", self.irefused(I.strike, self.conn, self.clinic, self.user("asst"), i, "bad"))
        self.assertIn("was not found", self.irefused(I.strike, self.conn, self.clinic, self.user("asst"), 9999, "duplicate"))
        self.assertIn("was not found", self.irefused(I.strike, self.conn, dict(self.other), self.user("asst"), i, "duplicate"))
        I.strike(self.conn, self.clinic, self.user("dent"), i, "wrong_person", now=day())
        self.conn.commit()
        r = self.conn.execute("SELECT void_reason, voided_at, voided_by FROM immunisations WHERE id = ?", (i,)).fetchone()
        self.assertEqual(tuple(r), ("wrong_person", iso(0), self.user("dent")["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'immunise.strike'").fetchone()[0], "wrong_person")
        self.assertIn("already struck out", self.irefused(I.strike, self.conn, self.clinic, self.user("dent"), i, "duplicate"))
        self.give(polio)                                                         # the dose can be recorded again
        self.assertEqual(self.count("immunisations"), 2)


class Card(Svc):
    def test_states_and_due_dates(self):
        ids = self.sched()
        self.give(ids[("BCG", "dose 1")], on=iso(-80))
        c = I.card(self.conn, self.clinic, 1, now=day())
        got = {(r["vaccine"], r["dose_label"]): (r["due_on"], r["state"], r["days_due"]) for r in c["rows"]}
        self.assertEqual(got, {("BCG", "dose 1"): (iso(-80), "given", 0), ("Polio", "dose 1"): (iso(-38), "due", 38),
                               ("Polio", "dose 2"): (iso(-10), "due", 10), ("Measles", "dose 1"): (iso(190), "to_come", 0)})
        self.assertEqual((c["born"], c["due"], len(c["records"])), (iso(-80), 2, 1))
        self.assertEqual([r["vaccine"] for r in c["rows"]], ["BCG", "Polio", "Polio", "Measles"])

    def test_the_due_day_itself_is_due(self):
        ids = self.sched()
        self.set_dob(1, iso(-70))
        got = {(r["vaccine"], r["dose_label"]): r["state"] for r in I.card(self.conn, self.clinic, 1, now=day())["rows"]}
        self.assertEqual((got[("Polio", "dose 2")], got[("Measles", "dose 1")]), ("due", "to_come"))
        self.set_dob(1, iso(-69))
        got = {(r["vaccine"], r["dose_label"]): r["state"] for r in I.card(self.conn, self.clinic, 1, now=day())["rows"]}
        self.assertEqual(got[("Polio", "dose 2")], "to_come")

    def test_struck_records_and_doses_out_of_use(self):
        ids = self.sched()
        i = self.give(ids[("Polio", "dose 1")])
        I.strike(self.conn, self.clinic, self.user("dent"), i, "duplicate", now=day())
        I.save_dose(self.conn, self.clinic, self.user("mgr"), ids[("Measles", "dose 1")], "Measles", "dose 1", 270, active=False)
        self.conn.commit()
        c = I.card(self.conn, self.clinic, 1, now=day())
        self.assertEqual({(r["vaccine"], r["dose_label"]): r["state"] for r in c["rows"]}[("Polio", "dose 1")], "due")
        self.assertNotIn("Measles", [r["vaccine"] for r in c["rows"]])
        self.assertEqual([r["void_reason"] for r in c["records"]], ["duplicate"])

    def test_no_date_of_birth(self):
        self.sched()
        self.set_dob(1, None)
        c = I.card(self.conn, self.clinic, 1, now=day())
        self.assertEqual(({r["state"] for r in c["rows"]}, c["born"], c["due"]), ({"no_birth_date"}, None, 0))


class DueList(Svc):
    def setUp(self):
        super().setUp()
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Esi','Baby','+233201112299')")    # patient 4
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Yaw','Later','+233201112298')")   # patient 5
        self.conn.commit()

    def test_longest_due_first_up_to_an_age(self):
        ids = self.sched()
        self.set_dob(2, iso(-300))           # all four due, BCG longest
        self.set_dob(4, iso(-5))             # only BCG due, and it is given
        self.give(ids[("BCG", "dose 1")], pid=4)
        d = I.due_list(self.conn, self.clinic, now=day())
        self.assertEqual([(r["patient_id"], r["due"], r["longest"]) for r in d["rows"]], [(2, 4, 300), (1, 3, 80)])
        self.assertEqual(d["today"], iso(0))
        self.assertEqual([r["patient_id"] for r in I.due_list(self.conn, self.clinic, max_age_days=100, now=day())["rows"]], [1])
        self.assertEqual([r["patient_id"] for r in I.due_list(self.conn, self.clinic, max_age_days=300, now=day())["rows"]], [2, 1])
        self.assertEqual([r["patient_id"] for r in I.due_list(self.conn, self.clinic, max_age_days=299, now=day())["rows"]], [1])
        for bad in (0, -1, 36501, "5", None):
            with self.assertRaises(I.ImmuniseError):
                I.due_list(self.conn, self.clinic, max_age_days=bad, now=day())

    def test_a_dose_due_today_counts(self):
        ids = self.sched()
        self.set_dob(1, iso(-42))
        self.give(ids[("BCG", "dose 1")])
        self.assertEqual([(r["patient_id"], r["due"], r["longest"]) for r in I.due_list(self.conn, self.clinic, now=day())["rows"]], [(1, 1, 0)])

    def test_nothing_without_a_schedule_and_no_one_from_another_clinic(self):
        self.assertEqual(I.due_list(self.conn, self.clinic, now=day())["rows"], [])
        self.sched()
        other_pid = self.conn.execute("SELECT id FROM patients WHERE clinic_id = 2 LIMIT 1").fetchone()[0]
        self.set_dob(other_pid, iso(-100))
        self.assertNotIn(other_pid, [r["patient_id"] for r in I.due_list(self.conn, self.clinic, now=day())["rows"]])
        self.set_dob(5, iso(10))              # not born yet by the record
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.conn.commit()
        self.set_dob(2, None)
        self.assertEqual([r["patient_id"] for r in I.due_list(self.conn, self.clinic, now=day())["rows"]], [])


class DatabasePrivacyMerge(Svc):
    def test_the_database_refuses_bad_rows(self):
        ids = self.sched()
        dose = ids[("BCG", "dose 1")]
        self.give(dose)
        for sql in (f"INSERT INTO immunisations(clinic_id, patient_id, dose_id, given_on) VALUES (1,1,{dose},'2026-12-01')",
                    f"INSERT INTO immunisations(clinic_id, patient_id, dose_id, given_on, site) VALUES (1,2,{dose},'2026-12-01','nose')",
                    f"INSERT INTO immunisations(clinic_id, patient_id, dose_id, given_on, void_reason) VALUES (1,2,{dose},'2026-12-01','duplicate')",
                    f"INSERT INTO immunisations(clinic_id, patient_id, dose_id, given_on, void_reason) VALUES (1,2,{dose},'2026-12-01','bad')",
                    "INSERT INTO vaccine_doses(clinic_id, vaccine, dose_label, due_age_days) VALUES (1,'X','d',-1)",
                    "INSERT INTO vaccine_doses(clinic_id, vaccine, dose_label, due_age_days) VALUES (1,'','d',0)",
                    "INSERT INTO vaccine_doses(clinic_id, vaccine, dose_label, due_age_days) VALUES (1,'BCG','dose 1',0)"):
            with self.subTest(sql=sql):
                with self.assertRaises(Exception):
                    self.conn.execute(sql)
                self.conn.rollback()
        self.conn.execute(f"INSERT INTO immunisations(clinic_id, patient_id, dose_id, given_on, void_reason, voided_at) VALUES (1,1,{dose},'2026-12-01','duplicate','2026-12-02')")

    def test_privacy_and_merge(self):
        ids = self.sched()
        self.assertIn("immunisations", privacy.DIRECT)
        self.give(ids[("BCG", "dose 1")])
        self.give(ids[("BCG", "dose 1")], pid=2)
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("same immunisation dose", str(cm.exception))
        self.conn.rollback()
        i = self.conn.execute("SELECT id FROM immunisations WHERE patient_id = 2").fetchone()[0]
        I.strike(self.conn, self.clinic, self.user("dent"), i, "duplicate", now=day())
        self.give(ids[("Polio", "dose 1")], pid=2)
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual([r[0] for r in self.conn.execute("SELECT DISTINCT patient_id FROM immunisations")], [1])


class Pages(Svc):
    def client_post_file(self, c, url, text, data):
        import io
        d = {"_csrf": self.tok(c), "file": (io.BytesIO(text.encode()), "schedule.csv")}
        d.update(data)
        return c.post(url, data=d, content_type="multipart/form-data", follow_redirects=True)

    def today(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).date()

    def test_set_up_record_and_see(self):
        admin = self.login("mgr")
        r = self.client_post_file(admin, "/immunisations/schedule/import", SCHEDULE, {})
        self.assertIn("4 doses read.", r.get_data(as_text=True))
        self.assertEqual(self.count("vaccine_doses"), 0)
        self.client_post_file(admin, "/immunisations/schedule/import", SCHEDULE, {"for_real": "1"})
        self.assertEqual(self.count("vaccine_doses"), 4)
        self.post(admin, "/immunisations/schedule/save", {"vaccine": "Yellow fever", "dose_label": "dose 1", "age": "9", "unit": "months"})
        self.assertEqual(self.conn.execute("SELECT due_age_days FROM vaccine_doses WHERE vaccine = 'Yellow fever'").fetchone()[0], 270)
        page = self.page(admin, "/immunisations/schedule")
        self.assertIn("Yellow fever", page)
        self.assertIn("9 m", page)
        self.set_dob(1, (self.today() - datetime.timedelta(days=50)).isoformat())
        dent = self.login("dent")
        polio = self.conn.execute("SELECT id FROM vaccine_doses WHERE vaccine = 'Polio' AND dose_label = 'dose 1'").fetchone()[0]
        self.post(dent, "/immunisations/patient/1/give", {"dose_id": str(polio), "given_on": "", "batch_no": "<b>LOT9</b>", "site": "right_thigh"})
        r = self.conn.execute("SELECT given_on, batch_no, site FROM immunisations").fetchone()
        self.assertEqual(tuple(r), (self.today().isoformat(), "<b>LOT9</b>", "right_thigh"))
        page = self.page(dent, "/immunisations/patient/1")
        for word in ("&lt;b&gt;LOT9&lt;/b&gt;", "Right thigh", "Given", "1 due"):
            self.assertIn(word, page)
        self.assertNotIn("<b>LOT9", page)
        self.assertIn("Ama Mensah", self.page(dent, "/immunisations"))
        self.assertIn("/immunisations", self.page(dent, "/nursing"))
        self.assertIn("/immunisations/patient/1", self.page(dent, "/patients/1/problems"))
        i = self.conn.execute("SELECT id FROM immunisations").fetchone()[0]
        self.post(dent, f"/immunisations/record/{i}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM immunisations").fetchone()[0], "duplicate")

    def test_bad_input_shows_the_reason(self):
        self.sched()
        r = self.post(self.login("dent"), "/immunisations/patient/1/give", {"dose_id": "abc"}, follow_redirects=True)
        self.assertIn("Pick the dose, from the schedule.", r.get_data(as_text=True))
        r = self.post(self.login("mgr"), "/immunisations/schedule/save", {"vaccine": "X", "dose_label": "d", "age": "", "unit": "days"}, follow_redirects=True)
        self.assertIn("Give the age as a whole number", r.get_data(as_text=True))
        r = self.client_post_file(self.login("mgr"), "/immunisations/schedule/import", "A,b,soon\n", {})
        self.assertIn("Line 1", r.get_data(as_text=True))
        self.assertIn("Give the age as a number", r.get_data(as_text=True))
        r = self.page(self.login("dent"), "/immunisations?years=x")
        self.assertIn("Give the age as a whole number", r)

    def test_who_is_kept_out(self):
        self.sched()
        self.assertNotEqual(self.login("desk").get("/immunisations").status_code, 200)
        self.assertNotEqual(self.login("desk").get("/immunisations/patient/1").status_code, 200)
        dent = self.login("dent")
        self.assertNotEqual(dent.get("/immunisations/schedule").status_code, 200)
        self.post(dent, "/immunisations/schedule/save", {"vaccine": "X", "dose_label": "d", "age": "1", "unit": "days"})
        self.assertEqual(self.count("vaccine_doses"), 4)
        other_pid = self.conn.execute("SELECT id FROM patients WHERE clinic_id = 2 LIMIT 1").fetchone()[0]
        self.assertEqual(dent.get(f"/immunisations/patient/{other_pid}").status_code, 404)
        self.assertEqual(dent.post("/immunisations/record/9999/strike", data={"reason": "duplicate"}).status_code in (400, 403, 404), True)
