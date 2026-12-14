"""v0.109: discharge summaries. A clinician writes a summary when a person leaves a bed stay; the draft is filled from the record of the stay and a
dentist or a manager signs it off. It is kept as one of the person's letters, one per stay. Service rules first, then the pages."""
import datetime

from tests.test_v106 import Svc, mins
from dental_os.services import discharge as D, medrounds as M, nursing as N, problems as PR, visits as V, wards as W


class Base(Svc):
    def stay(self, pid=1, kind="inpatient", leave=600):
        vid = self.here(pid=pid, kind=kind)
        if leave is not None:
            V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(leave))
            self.conn.commit()
        return vid

    def refused_d(self, fn, *a, **kw):
        before = self.count("letters"), self.sql("SELECT id, discharge_letter_id FROM visits ORDER BY id")
        with self.assertRaises(D.DischargeError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual((self.count("letters"), self.sql("SELECT id, discharge_letter_id FROM visits ORDER BY id")), before)
        return str(cm.exception)


class Drafting(Base):
    def test_the_draft_is_filled_from_the_stay(self):
        ward = W.add_ward(self.conn, self.clinic, 1, "Ward A", "general")
        bed = W.add_bed(self.conn, self.clinic, 1, ward, "A1")
        vid = self.here()
        W.assign(self.conn, self.clinic, 1, vid, bed, now=mins(-100))
        PR.add(self.conn, self.clinic, self.user("dent"), 1, "E11.9", "Type 2 diabetes", now=mins(-90))
        oid = self.start(at=-120)
        self.give(oid, due="2026-12-08 08:00", now=0)
        self.give(oid, due="2026-12-08 14:00", now=240)
        N.record_observation(self.conn, self.clinic, self.user("asst"), 1, 16, 97, 120, 72, "alert", "36.8", now=mins(30))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(600))
        self.conn.commit()
        d = D.draft(self.conn, self.clinic, vid)
        body = d["body"]
        for words in ("Patient: Ama Mensah, born 1990-05-01", "Type of stay: Inpatient", "Arrived: 2026-12-08 08:00", "Left: 2026-12-08 20:00 (Went home)",
                      "Ward A, bed A1, from 2026-12-08 08:20 to 2026-12-08 20:00", "E11.9 Type 2 diabetes",
                      "Amoxicillin 500 mg capsules: 1 capsule three times daily (08:00, 14:00, 20:00); 2 doses given",
                      "Latest early warning score: NEWS2 0 (Low) at 2026-12-08 10:30", "Clinical summary:", "Medicines to continue:", "Follow-up:"):
            self.assertIn(words, body)
        self.assertEqual(d["title"], "Discharge summary")

    def test_an_as_needed_medicine_and_an_empty_stay(self):
        vid = self.here()
        M.start(self.conn, self.clinic, self.user("dent"), 1, self.item(), None, now=mins(0), schedule="prn", max_per_day=4, min_gap_minutes=60)
        self.conn.commit()
        body = D.draft(self.conn, self.clinic, vid, now=mins(10))["body"]
        self.assertIn("(as needed); 0 doses given", body)
        self.assertIn("Left: still here when this was written", body)
        self.assertIn("No bed recorded", body)
        self.assertIn("Operations:\n- None", body)
        self.assertIn("Latest early warning score: None recorded", body)

    def test_only_bed_stays_that_have_begun_and_did_not_carry_on(self):
        out = V.arrive(self.conn, self.clinic, 1, 1, "outpatient", now=mins(-30))
        self.conn.commit()
        self.assertEqual(self.refused_d(D.draft, self.conn, self.clinic, out), "A discharge summary is for an inpatient stay, a day case or an emergency.")
        ed = self.here(pid=4, kind="emergency")
        V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=mins(10))
        self.conn.commit()
        self.assertEqual(self.refused_d(D.draft, self.conn, self.clinic, ed), "This visit carried on as an inpatient stay. Write the summary for that stay.")
        self.assertEqual(self.refused_d(D.draft, self.conn, self.clinic, 99999), "That visit was not found.")
        self.assertEqual(self.refused_d(D.draft, self.conn, self.other, out), "That visit was not found.")


class DraftDetail(Base):
    def case(self, name, out):
        if not self.sql("SELECT id FROM theatres WHERE name = 'Theatre 1'"):
            self.conn.execute("INSERT INTO theatres(clinic_id, name) VALUES (1, 'Theatre 1')")
        tid = self.sql("SELECT id FROM theatres WHERE name = 'Theatre 1'")[0][0]
        t = out
        self.conn.execute("""INSERT INTO theatre_cases(clinic_id, patient_id, theatre_id, procedure_name, priority, surgeon_provider_id, planned_start,
                             planned_minutes, planned_end, status, patient_in_at, signed_in_at, time_out_at, started_at, ended_at, signed_out_at, patient_out_at)
                             VALUES (1, 1, ?, ?, 'elective', 1, ?, 60, ?, 'done', ?, ?, ?, ?, ?, ?, ?)""", (tid, name, t, t + "x", t, t, t, t, t, t, t))
        self.conn.commit()

    def dx(self, code, day):
        cid = self.sql("SELECT id FROM procedure_codes WHERE clinic_id = 1 LIMIT 1")[0][0]
        self.conn.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, dx_code)
                             VALUES (1, 1, ?, 'done', 0, ?, ?, ?)""", (cid, day, day, code))
        self.conn.commit()

    def test_only_operations_and_diagnoses_inside_the_stay_are_listed(self):
        vid = self.stay()
        self.case("Appendix removal", "2026-12-08 12:00")
        self.case("Knee scope", "2026-12-01 12:00")
        self.case("Hip repair", "2026-12-09 12:00")
        self.dx("K35.8", "2026-12-08")
        self.dx("J45.9", "2026-11-01")
        body = D.draft(self.conn, self.clinic, vid)["body"]
        self.assertIn("- Appendix removal on 2026-12-08", body)
        self.assertNotIn("Knee scope", body)
        self.assertNotIn("Hip repair", body)
        self.assertIn("K35.8", body)
        self.assertNotIn("J45.9", body)

    def test_only_given_doses_are_counted_and_the_score_is_the_latest_not_struck(self):
        vid = self.here()
        oid = self.start(at=-120)
        self.give(oid, due="2026-12-08 08:00", now=0)
        self.give(oid, due="2026-12-08 14:00", outcome="held", reason="asleep", now=240)
        N.record_observation(self.conn, self.clinic, self.user("asst"), 1, 16, 97, 120, 72, "alert", "36.8", now=mins(10))
        N.record_observation(self.conn, self.clinic, self.user("asst"), 1, 22, 97, 120, 72, "alert", "36.8", now=mins(60))
        late = N.record_observation(self.conn, self.clinic, self.user("asst"), 1, 30, 90, 120, 140, "alert", "39.5", now=mins(90))
        N.strike_observation(self.conn, self.clinic, self.user("asst"), late, "wrong_person", now=mins(91))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(600))
        self.conn.commit()
        body = D.draft(self.conn, self.clinic, vid)["body"]
        self.assertIn("1 dose given", body)
        self.assertIn("NEWS2 2 (Low) at 2026-12-08 11:00", body)

    def test_a_visit_not_yet_begun_has_no_summary(self):
        self.conn.execute("INSERT INTO visits(clinic_id, patient_id, visit_type, status, planned_for) VALUES (1, 1, 'inpatient', 'planned', '2026-12-20 09:00')")
        self.conn.commit()
        vid = self.sql("SELECT id FROM visits WHERE status = 'planned'")[0][0]
        self.assertEqual(self.refused_d(D.draft, self.conn, self.clinic, vid), "The person has not arrived for that visit.")


class Saving(Base):
    def test_a_dentist_signs_off_and_it_becomes_a_letter_once(self):
        vid = self.stay()
        body = D.draft(self.conn, self.clinic, vid)["body"].replace("Clinical summary: ", "Clinical summary: Recovered well.")
        lid = D.save(self.conn, self.clinic, self.user("dent"), vid, body, "Dr Owusu, Osu Clinic")
        self.conn.commit()
        letter = self.sql("SELECT * FROM letters WHERE id = ?", lid)[0]
        self.assertEqual((letter["patient_id"], letter["title"], letter["addressee"]), (1, "Discharge summary", "Dr Owusu, Osu Clinic"))
        self.assertIn("Recovered well.", letter["body"])
        self.assertEqual(self.sql("SELECT discharge_letter_id FROM visits WHERE id = ?", vid)[0][0], lid)
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'discharge.summary'")[0][0], f"visit {vid}")
        self.assertEqual(self.refused_d(D.save, self.conn, self.clinic, self.user("dent"), vid, body),
                         "This stay already has a discharge summary. Print it from the person's letters.")
        self.assertEqual(self.refused_d(D.draft, self.conn, self.clinic, vid),
                         "This stay already has a discharge summary. Print it from the person's letters.")

    def test_only_a_dentist_or_manager_signs_off_and_it_must_have_words(self):
        vid = self.stay()
        body = D.draft(self.conn, self.clinic, vid)["body"]
        for name in ("asst", "desk"):
            self.assertEqual(self.refused_d(D.save, self.conn, self.clinic, self.user(name), vid, body), "Only a dentist or a manager can sign off a discharge summary.")
        for bad in ("", "Too short", None):
            self.assertEqual(self.refused_d(D.save, self.conn, self.clinic, self.user("mgr"), vid, bad), "Write the summary before saving it.")
        D.save(self.conn, self.clinic, self.user("mgr"), vid, body)

    def test_a_summary_can_be_written_before_the_person_leaves(self):
        vid = self.here()
        D.save(self.conn, self.clinic, self.user("dent"), vid, D.draft(self.conn, self.clinic, vid, now=mins(0))["body"], now=mins(0))
        self.conn.commit()
        self.assertIsNotNone(self.sql("SELECT discharge_letter_id FROM visits WHERE id = ?", vid)[0][0])


class Lists(Base):
    def test_the_waiting_list_shows_recent_stays_without_a_summary(self):
        now = datetime.datetime.now()
        a = self.stay()
        b = self.stay(pid=4, kind="day_case", leave=300)
        lst = D.waiting(self.conn, self.clinic, now=datetime.datetime(2026, 12, 10, 9, 0))
        self.assertEqual([r["id"] for r in lst], [a, b])
        D.save(self.conn, self.clinic, self.user("dent"), a, D.draft(self.conn, self.clinic, a)["body"])
        self.conn.commit()
        self.assertEqual([r["id"] for r in D.waiting(self.conn, self.clinic, now=datetime.datetime(2026, 12, 10, 9, 0))], [b])
        self.assertEqual(D.waiting(self.conn, self.clinic, now=datetime.datetime(2027, 1, 30, 9, 0)), [])
        self.assertEqual(D.waiting(self.conn, self.other, now=datetime.datetime(2026, 12, 10, 9, 0)), [])
        self.assertTrue(now)

    def test_an_emergency_that_carried_on_as_a_stay_is_not_waiting_or_listed(self):
        ed = self.here(pid=4, kind="emergency")
        stay = V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=mins(10))
        V.finish(self.conn, self.clinic, 1, stay, "home", now=mins(600))
        self.conn.commit()
        self.assertEqual([r["id"] for r in D.waiting(self.conn, self.clinic, now=datetime.datetime(2026, 12, 10, 9, 0))], [stay])
        self.assertEqual([r["id"] for r in D.for_patient(self.conn, 1, 4)], [stay])

    def test_a_person_still_here_is_not_waiting_but_is_on_their_own_list(self):
        vid = self.here()
        self.assertEqual(D.waiting(self.conn, self.clinic, now=mins(10)), [])
        self.assertEqual([r["id"] for r in D.for_patient(self.conn, 1, 1)], [vid])


class Pages(Base):
    def now(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)

    def finished(self):
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=self.now() - datetime.timedelta(hours=5))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=self.now() - datetime.timedelta(hours=1))
        self.conn.commit()
        return vid

    def test_the_draft_page_and_signing_off(self):
        vid = self.finished()
        dent = self.login("dent")
        self.assertIn("Ama Mensah", self.page(dent, "/discharge"))
        page = self.page(dent, f"/discharge/visit/{vid}")
        self.assertIn("Clinical summary:", page)
        body = D.draft(self.conn, self.clinic, vid)["body"] + "\nWell."
        r = self.post(dent, f"/discharge/visit/{vid}", {"body": body, "addressee": "Family doctor"}, follow_redirects=True)
        self.assertIn("The discharge summary is saved.", r.get_data(as_text=True))
        self.assertEqual(self.count("letters", "title = 'Discharge summary'"), 1)
        self.assertNotIn(f"/discharge/visit/{vid}", self.page(dent, "/discharge"))
        self.assertIn("Print", self.page(dent, "/discharge/patient/1"))

    def test_an_assistant_sees_the_draft_but_cannot_sign_off(self):
        vid = self.finished()
        asst = self.login("asst")
        self.assertIn("A dentist or a manager signs off the summary.", self.page(asst, f"/discharge/visit/{vid}"))
        r = self.post(asst, f"/discharge/visit/{vid}", {"body": "x" * 60}, follow_redirects=True)
        self.assertIn("Only a dentist or a manager can sign off a discharge summary.", r.get_data(as_text=True))
        self.assertEqual(self.count("letters"), 0)

    def test_front_desk_and_another_clinic_are_kept_out(self):
        vid = self.finished()
        desk = self.login("desk")
        for path in ("/discharge", "/discharge/patient/1", f"/discharge/visit/{vid}"):
            self.assertEqual(desk.get(path).status_code, 403, path)
        mgr2 = self.login("mgr2")
        self.assertEqual(mgr2.get(f"/discharge/visit/{vid}").status_code, 404)
        self.assertEqual(self.post(mgr2, f"/discharge/visit/{vid}", {"body": "x" * 60}).status_code, 404)
        self.assertEqual(mgr2.get("/discharge/patient/1").status_code, 404)

    def test_a_stay_with_a_summary_goes_back_to_the_persons_list(self):
        vid = self.finished()
        D.save(self.conn, self.clinic, self.user("dent"), vid, D.draft(self.conn, self.clinic, vid)["body"])
        self.conn.commit()
        r = self.login("dent").get(f"/discharge/visit/{vid}", follow_redirects=True)
        self.assertIn("This stay already has a discharge summary.", r.get_data(as_text=True))
