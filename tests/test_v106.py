"""v0.106: ward medicine rounds. A dentist or a manager puts a medicine from an issued prescription on the ward round for a person who is here in a bed
visit (an inpatient, a day case or an emergency), with the times of day it is due. Each due dose is then recorded as given, held, refused or missed,
with who and when. A controlled medicine needs a second person to witness it being given. A wrong entry is struck out with a reason and kept. The
round ends when it is stopped, when the prescription is cancelled, or when the visit ends. The round list shows every dose due on the ward, with what
is due now and what is overdue. Service rules first, then the database rules, privacy and the pages."""
import datetime
import unittest

from tests.test_v04 import Base
from dental_os.services import audit, medrounds as M, prescriptions as RX, privacy, visits as V, wards as W

NOW = datetime.datetime(2026, 12, 8, 10, 0)


def mins(n, base=NOW):
    return base + datetime.timedelta(minutes=n)


def stamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


TABLES = ("ward_med_orders", "ward_med_doses", "audit_log")
NOT_HERE = "The person must be here, as an inpatient, a day case or an emergency."


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.conn.execute("UPDATE clinics SET address = '12 Oxford Street, Osu, Accra' WHERE id = 1")
        self.conn.execute("UPDATE providers SET reg_body = 'MDC', reg_number = 'D1234', qualifications = 'BDS' WHERE id = 1")
        self.conn.commit()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        RX.add_starter_drugs(self.conn, self.clinic, 1)
        self.drug = {r["name"]: r["id"] for r in self.conn.execute("SELECT id, name FROM drugs WHERE clinic_id = 1")}
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Esi', 'Boateng', '+233200000011', '1985-03-03')")  # 4
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def here(self, pid=1, kind="inpatient", at=-120):
        extra = {"triage_level": 3} if kind == "emergency" else {}
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, now=mins(at), **extra)
        self.conn.commit()
        return vid

    def item(self, drug="Amoxicillin", pid=1, controlled=False):
        if controlled:
            self.conn.execute("UPDATE drugs SET controlled = 1 WHERE id = ?", (self.drug[drug],))
        rx_id = RX.create(self.conn, self.clinic, self.user("dent"), pid, 1, [{"drug_id": self.drug[drug], "dose": "1 capsule three times daily"}])
        self.conn.commit()
        return RX.items(self.conn, rx_id)[0]["id"]

    def start(self, item=None, pid=1, times="08:00 14:00 20:00", at=None, now=0, user="dent"):
        item = item or self.item(pid=pid)
        oid = M.start(self.conn, self.clinic, self.user(user), pid, item, times, at=None if at is None else stamp(mins(at)), now=mins(now))
        self.conn.commit()
        return oid

    def give(self, oid, due="2026-12-08 14:00", outcome="given", reason=None, at=None, now=240, user="asst", witness=None):
        did = M.record(self.conn, self.clinic, self.user(user), oid, due, outcome, reason=reason, at=None if at is None else stamp(mins(at)),
                       witness_id=witness, now=mins(now))
        self.conn.commit()
        return did

    def refused(self, fn, *a, **kw):
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()] for t in TABLES}
        with self.assertRaises(M.RoundError) as cm:
            fn(*a, **kw)
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()] for t in TABLES}, snap,
                         "a refused request must store and change nothing")
        return str(cm.exception)

    def try_start(self, item, pid=1, times="08:00 14:00 20:00", at=None, now=0, user="dent"):
        return self.refused(M.start, self.conn, self.clinic, self.user(user), pid, item, times, at=at, now=mins(now))

    def try_give(self, oid, due="2026-12-08 14:00", outcome="given", reason=None, at=None, now=240, user="asst", witness=None):
        return self.refused(M.record, self.conn, self.clinic, self.user(user), oid, due, outcome, reason=reason, at=at, witness_id=witness, now=mins(now))


class Times(unittest.TestCase):
    def test_times_are_read_from_spaces_or_commas_and_put_in_order(self):
        self.assertEqual(M.parse_times("20:00, 08:00 14:00"), ["08:00", "14:00", "20:00"])
        self.assertEqual(M.parse_times(" 06:30 "), ["06:30"])
        self.assertEqual(M.parse_times(["22:00", "10:00"]), ["10:00", "22:00"])

    def test_loose_or_wrong_times_are_refused(self):
        for bad in ("", "8:00", "08.00", "24:00", "12:60", "08:00 08:00", "noon", "08:00 x", None, 8,
                    "01:00 02:00 03:00 04:00 05:00 06:00 07:00"):
            with self.assertRaises(M.RoundError, msg=repr(bad)):
                M.parse_times(bad)

    def test_six_times_a_day_is_the_most(self):
        self.assertEqual(len(M.parse_times("00:00 04:00 08:00 12:00 16:00 20:00")), 6)


class Starting(Svc):
    def test_a_dentist_puts_a_prescribed_medicine_on_the_round(self):
        vid = self.here()
        item = self.item()
        oid = self.start(item)
        r = self.sql("SELECT * FROM ward_med_orders WHERE id = ?", oid)[0]
        self.assertEqual((r["patient_id"], r["visit_id"], r["prescription_item_id"], r["times"], r["starts_at"], r["status"], r["started_by"]),
                         (1, vid, item, "08:00 14:00 20:00", "2026-12-08 10:00", "active", self.user("dent")["id"]))
        log = self.sql("SELECT * FROM audit_log WHERE action = 'wardmed.start'")
        self.assertEqual(len(log), 1)
        self.assertEqual((log[0]["object_type"], log[0]["object_id"]), ("ward_med_order", oid))
        self.assertNotIn("Amoxicillin", log[0]["detail"] or "")

    def test_a_manager_may_start_one_and_the_start_can_be_later_today(self):
        self.here()
        oid = self.start(user="mgr", at=60)
        self.assertEqual(self.sql("SELECT starts_at FROM ward_med_orders WHERE id = ?", oid)[0][0], "2026-12-08 11:00")

    def test_an_assistant_or_the_front_desk_cannot_start_one(self):
        self.here()
        item = self.item()
        for name in ("asst", "desk"):
            self.assertEqual(self.try_start(item, user=name), "Only a dentist or a manager can put a medicine on the ward round.")

    def test_the_person_must_be_here_in_a_bed_visit(self):
        item = self.item()
        self.assertEqual(self.try_start(item), NOT_HERE)
        V.arrive(self.conn, self.clinic, 1, 1, "outpatient", now=mins(-30))
        self.conn.commit()
        self.assertEqual(self.try_start(item), NOT_HERE)

    def test_day_cases_and_emergencies_count_as_here(self):
        self.here(kind="day_case")
        self.start()
        self.here(pid=4, kind="emergency")
        self.start(pid=4)
        self.assertEqual(self.count("ward_med_orders"), 2)

    def test_the_item_must_be_this_persons_and_on_an_issued_prescription(self):
        self.here()
        self.here(pid=4)
        theirs = self.item(pid=4)
        self.assertEqual(self.try_start(theirs), "That medicine is not on one of this person's prescriptions.")
        self.assertEqual(self.try_start(99999), "That medicine is not on one of this person's prescriptions.")
        self.assertEqual(self.try_start("1"), "That medicine is not on one of this person's prescriptions.")
        mine = self.item()
        rx_id = self.sql("SELECT prescription_id FROM prescription_items WHERE id = ?", mine)[0][0]
        RX.cancel(self.conn, self.clinic, self.user("dent"), rx_id, "Changed")
        self.conn.commit()
        self.assertEqual(self.try_start(mine), "That prescription was cancelled.")

    def test_another_clinics_person_is_not_found(self):
        self.here()
        item = self.item()
        self.assertEqual(self.try_start(item, pid=3), "That person was not found.")

    def test_one_medicine_is_on_the_round_once_at_a_time(self):
        self.here()
        item = self.item()
        oid = self.start(item)
        self.assertEqual(self.try_start(item), "That medicine is already on the round.")
        M.stop(self.conn, self.clinic, self.user("dent"), oid, "changed", now=mins(30))
        self.conn.commit()
        self.start(item, times="09:00 21:00", now=31)
        self.assertEqual(self.count("ward_med_orders"), 2)

    def test_bad_times_are_refused(self):
        self.here()
        item = self.item()
        self.assertEqual(self.try_start(item, times="8 o'clock"), "Give the times as 08:00, up to six a day, each once.")

    def test_the_start_cannot_be_before_the_person_arrived_or_more_than_a_day_ahead(self):
        self.here(at=-120)
        item = self.item()
        self.assertEqual(self.try_start(item, at=stamp(mins(-121))), "The round cannot start before the person arrived.")
        self.assertEqual(self.try_start(item, at=stamp(mins(24 * 60 + 1))), "The round can start at most a day ahead.")
        self.assertEqual(self.try_start(item, at="tomorrow"), "Give the time as 2026-12-31 14:30.")
        self.start(item, at=-120)

    def test_an_anonymised_person_is_refused(self):
        self.here()
        item = self.item()
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-01' WHERE id = 1")
        self.conn.commit()
        self.assertEqual(self.try_start(item), "That person has been anonymised.")


class Recording(Svc):
    def setUp(self):
        super().setUp()
        self.vid = self.here()
        self.oid = self.start()

    def test_a_dose_given_on_time_is_stored_with_who_and_when(self):
        did = self.give(self.oid)
        r = self.sql("SELECT * FROM ward_med_doses WHERE id = ?", did)[0]
        self.assertEqual((r["order_id"], r["patient_id"], r["visit_id"], r["due_at"], r["outcome"], r["reason"], r["given_at"], r["recorded_by"], r["witness_by"]),
                         (self.oid, 1, self.vid, "2026-12-08 14:00", "given", "", "2026-12-08 14:00", self.user("asst")["id"], None))
        log = self.sql("SELECT * FROM audit_log WHERE action = 'wardmed.dose'")
        self.assertEqual((log[0]["object_type"], log[0]["object_id"], log[0]["detail"]), ("ward_med_dose", did, "given"))

    def test_held_refused_and_missed_need_a_reason_from_the_list(self):
        for due, outcome, reason in (("2026-12-08 14:00", "held", "nil_by_mouth"), ("2026-12-08 20:00", "refused", "declined"),
                                     ("2026-12-09 08:00", "missed", "not_available")):
            self.give(self.oid, due=due, outcome=outcome, reason=reason, now=24 * 60)
        self.assertEqual([tuple(r) for r in self.sql("SELECT outcome, reason FROM ward_med_doses ORDER BY due_at")],
                         [("held", "nil_by_mouth"), ("refused", "declined"), ("missed", "not_available")])
        self.assertEqual(self.try_give(self.oid, due="2026-12-09 14:00", outcome="held", now=28 * 60), "Pick why the dose was not given, from the list.")
        self.assertEqual(self.try_give(self.oid, due="2026-12-09 14:00", outcome="held", reason="bored", now=28 * 60),
                         "Pick why the dose was not given, from the list.")

    def test_a_given_dose_takes_no_reason_and_an_unknown_outcome_is_refused(self):
        self.assertEqual(self.try_give(self.oid, reason="asleep"), "A dose that was given needs no reason.")
        self.assertEqual(self.try_give(self.oid, outcome="lost"), "Pick what happened to the dose, from the list.")

    def test_a_dose_can_be_given_up_to_an_hour_early_and_recorded_late(self):
        self.give(self.oid, due="2026-12-08 14:00", now=180)                          # 13:00, one hour early
        self.give(self.oid, due="2026-12-08 20:00", at=600, now=20 * 60)              # given at 20:00, written up at 06:00 the next day
        self.assertEqual(self.try_give(self.oid, due="2026-12-09 08:00", now=20 * 60 - 1), "That dose is not due yet. A dose can be given up to an hour early.")
        self.assertEqual(self.try_give(self.oid, due="2026-12-09 14:00", now=28 * 60 - 61), "That dose is not due yet. A dose can be given up to an hour early.")

    def test_the_time_given_cannot_be_in_the_future_or_more_than_an_hour_before_it_was_due(self):
        self.assertEqual(self.try_give(self.oid, at=stamp(mins(241)), now=240), "The time cannot be in the future.")
        self.assertEqual(self.try_give(self.oid, at=stamp(mins(179)), now=240), "The time cannot be more than an hour before the dose was due.")
        self.assertEqual(self.try_give(self.oid, at="14:00", now=240), "Give the time as 2026-12-31 14:30.")
        for loose in ("2026-12-8 14:00", "2026-12-08 14:0", "2026-12-08 4:00 "):
            self.assertEqual(self.try_give(self.oid, at=loose, now=240), "Give the time as 2026-12-31 14:30.", loose)

    def test_the_due_time_must_be_one_of_the_rounds_times_after_it_started(self):
        self.assertEqual(self.try_give(self.oid, due="2026-12-08 15:00"), "That is not one of the times this medicine is due.")
        self.assertEqual(self.try_give(self.oid, due="2026-12-08 08:00"), "That is not one of the times this medicine is due.")   # before the start
        self.assertEqual(self.try_give(self.oid, due="2026-12-08"), "That is not one of the times this medicine is due.")
        self.assertEqual(self.try_give(self.oid, due=None), "That is not one of the times this medicine is due.")

    def test_a_dose_is_recorded_once(self):
        self.give(self.oid)
        self.assertEqual(self.try_give(self.oid, outcome="held", reason="asleep"), "That dose is already recorded. Strike it out first if it is wrong.")

    def test_the_front_desk_cannot_record_a_dose(self):
        self.assertEqual(self.try_give(self.oid, user="desk"), "Only clinical staff can record a dose.")

    def test_a_dose_cannot_be_recorded_on_a_stopped_round_or_another_clinics(self):
        M.stop(self.conn, self.clinic, self.user("dent"), self.oid, "course_done", now=mins(200))
        self.conn.commit()
        self.assertEqual(self.try_give(self.oid), "That medicine is no longer on the round.")
        self.assertEqual(self.refused(M.record, self.conn, self.other, self.user("mgr2"), self.oid, "2026-12-08 14:00", "given", now=mins(240)),
                         "That round was not found.")
        self.assertEqual(self.try_give(99999), "That round was not found.")


class Controlled(Svc):
    def setUp(self):
        super().setUp()
        self.here()
        self.oid = self.start(self.item(controlled=True))

    def test_a_controlled_medicine_given_needs_a_witness(self):
        self.assertEqual(self.try_give(self.oid), "A controlled medicine needs a second member of the clinical staff to witness it.")
        did = self.give(self.oid, witness=self.user("dent")["id"])
        self.assertEqual(self.sql("SELECT witness_by FROM ward_med_doses WHERE id = ?", did)[0][0], self.user("dent")["id"])

    def test_the_witness_must_be_someone_else_on_the_clinical_staff_of_this_clinic(self):
        me = self.user("asst")["id"]
        for who in (me, self.user("desk")["id"], self.user("mgr2")["id"], 99999, "2"):
            self.assertEqual(self.try_give(self.oid, witness=who), "The witness must be someone else on the clinical staff.", who)
        self.conn.execute("UPDATE users SET active = 0 WHERE username = 'dent'")
        self.conn.commit()
        self.assertEqual(self.try_give(self.oid, witness=self.user("dent")["id"]), "The witness must be someone else on the clinical staff.")

    def test_a_controlled_dose_not_given_needs_no_witness_and_a_witness_only_goes_with_a_dose_given(self):
        self.give(self.oid, outcome="held", reason="asleep")
        self.assertEqual(self.try_give(self.oid, due="2026-12-08 20:00", outcome="refused", reason="declined", witness=self.user("dent")["id"], now=600),
                         "A witness is only recorded for a dose that was given.")

    def test_any_medicine_may_have_a_witness_when_given(self):
        self.here(pid=4)
        oid = self.start(self.item(pid=4), pid=4)
        did = self.give(oid, witness=self.user("mgr")["id"])
        self.assertEqual(self.sql("SELECT witness_by FROM ward_med_doses WHERE id = ?", did)[0][0], self.user("mgr")["id"])


class Striking(Svc):
    def setUp(self):
        super().setUp()
        self.here()
        self.oid = self.start()
        self.did = self.give(self.oid)

    def test_the_recorder_strikes_a_dose_out_and_it_can_then_be_recorded_again(self):
        M.strike(self.conn, self.clinic, self.user("asst"), self.did, "wrong_person", now=mins(250))
        self.conn.commit()
        r = self.sql("SELECT * FROM ward_med_doses WHERE id = ?", self.did)[0]
        self.assertEqual((r["void_reason"], r["voided_at"], r["voided_by"]), ("wrong_person", "2026-12-08 14:10", self.user("asst")["id"]))
        self.give(self.oid, outcome="held", reason="asleep", now=255)
        self.assertEqual(self.count("ward_med_doses"), 2)
        self.assertEqual(len(self.sql("SELECT * FROM audit_log WHERE action = 'wardmed.strike'")), 1)

    def test_a_dentist_or_manager_may_strike_another_persons_entry_but_not_another_assistant(self):
        self.conn.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (1, 'asst2', 'Asst2', 'assistant', 'x')")
        self.conn.commit()
        self.assertEqual(self.refused(M.strike, self.conn, self.clinic, self.user("asst2"), self.did, "other", now=mins(250)),
                         "Only the person who recorded it, a dentist or a manager can strike it out.")
        M.strike(self.conn, self.clinic, self.user("mgr"), self.did, "duplicate", now=mins(250))

    def test_a_struck_dose_cannot_be_struck_again_and_the_reason_must_be_from_the_list(self):
        self.assertEqual(self.refused(M.strike, self.conn, self.clinic, self.user("asst"), self.did, "oops", now=mins(250)),
                         "Pick why it is struck out, from the list.")
        M.strike(self.conn, self.clinic, self.user("asst"), self.did, "other", now=mins(250))
        self.conn.commit()
        self.assertEqual(self.refused(M.strike, self.conn, self.clinic, self.user("asst"), self.did, "other", now=mins(251)), "That dose is already struck out.")
        self.assertEqual(self.refused(M.strike, self.conn, self.other, self.user("mgr2"), self.did, "other", now=mins(251)), "That dose was not found.")


class Stopping(Svc):
    def setUp(self):
        super().setUp()
        self.vid = self.here()
        self.oid = self.start()

    def test_a_dentist_stops_a_round_with_a_reason(self):
        M.stop(self.conn, self.clinic, self.user("dent"), self.oid, "reaction", now=mins(60))
        self.conn.commit()
        r = self.sql("SELECT * FROM ward_med_orders WHERE id = ?", self.oid)[0]
        self.assertEqual((r["status"], r["stopped_at"], r["stopped_by"], r["stop_reason"]), ("stopped", "2026-12-08 11:00", self.user("dent")["id"], "reaction"))
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'wardmed.stop'")[0][0], "reaction")

    def test_only_a_dentist_or_manager_stops_it_with_a_reason_from_the_list_once(self):
        self.assertEqual(self.refused(M.stop, self.conn, self.clinic, self.user("asst"), self.oid, "reaction", now=mins(60)),
                         "Only a dentist or a manager can take a medicine off the ward round.")
        for bad in ("", "visit_ended", "rx_cancelled", "bored"):
            self.assertEqual(self.refused(M.stop, self.conn, self.clinic, self.user("dent"), self.oid, bad, now=mins(60)),
                             "Pick why it is stopped, from the list.")
        M.stop(self.conn, self.clinic, self.user("mgr"), self.oid, "course_done", now=mins(60))
        self.conn.commit()
        self.assertEqual(self.refused(M.stop, self.conn, self.clinic, self.user("mgr"), self.oid, "course_done", now=mins(61)),
                         "That medicine is no longer on the round.")
        self.assertEqual(self.refused(M.stop, self.conn, self.other, self.user("mgr2"), self.oid, "course_done", now=mins(61)), "That round was not found.")

    def test_a_round_that_has_not_started_yet_stops_at_its_start(self):
        later = self.start(self.item(drug="Ibuprofen"), at=120)
        M.stop(self.conn, self.clinic, self.user("dent"), later, "entered_wrongly", now=mins(10))
        self.assertEqual(self.sql("SELECT stopped_at FROM ward_med_orders WHERE id = ?", later)[0][0], "2026-12-08 12:00")

    def test_the_round_ends_when_the_visit_ends(self):
        V.finish(self.conn, self.clinic, 1, self.vid, "home", now=mins(300))
        self.conn.commit()
        r = self.sql("SELECT * FROM ward_med_orders WHERE id = ?", self.oid)[0]
        self.assertEqual((r["status"], r["stop_reason"], r["stopped_at"]), ("stopped", "visit_ended", "2026-12-08 15:00"))

    def test_an_emergency_admitted_ends_its_round(self):
        self.here(pid=4, kind="emergency")
        oid = self.start(self.item(pid=4), pid=4)
        evid = self.sql("SELECT id FROM visits WHERE patient_id = 4")[0][0]
        V.admit_from_emergency(self.conn, self.clinic, 1, evid, now=mins(30))
        self.conn.commit()
        self.assertEqual(tuple(self.sql("SELECT status, stop_reason FROM ward_med_orders WHERE id = ?", oid)[0]), ("stopped", "visit_ended"))

    def test_cancelling_the_prescription_stops_its_round(self):
        rx_id = self.sql("SELECT r.prescription_id FROM prescription_items r JOIN ward_med_orders o ON o.prescription_item_id = r.id")[0][0]
        RX.cancel(self.conn, self.clinic, self.user("dent"), rx_id, "Wrong medicine")
        self.conn.commit()
        self.assertEqual(tuple(self.sql("SELECT status, stop_reason FROM ward_med_orders WHERE id = ?", self.oid)[0]), ("stopped", "rx_cancelled"))


class Chart(Svc):
    def test_the_persons_chart_shows_each_round_with_todays_doses_and_their_state(self):
        self.here()
        oid = self.start(at=-120)                                                   # from 08:00
        self.give(oid, due="2026-12-08 08:00", now=0)
        c = M.chart(self.conn, self.clinic, 1, now=mins(0))                         # 10:00
        self.assertTrue(c["here"])
        o = c["orders"][0]
        self.assertEqual((o["id"], o["name"], o["strength"], o["dose"], o["times"]), (oid, "Amoxicillin", "500 mg", "1 capsule three times daily",
                                                                                     ["08:00", "14:00", "20:00"]))
        self.assertEqual([(s["due_at"], s["state"]) for s in o["slots"]],
                         [("2026-12-08 08:00", "given"), ("2026-12-08 14:00", "later"), ("2026-12-08 20:00", "later")])
        self.assertEqual(c["doses"][0]["recorded_name"], "Asst")

    def test_due_now_and_overdue(self):
        self.here()
        oid = self.start(at=-120)
        states = lambda now: [s["state"] for s in M.chart(self.conn, self.clinic, 1, now=mins(now))["orders"][0]["slots"]]
        self.assertEqual(states(180)[1], "due")         # 13:00, an hour before
        self.assertEqual(states(300)[1], "due")         # 15:00, an hour after
        self.assertEqual(states(301)[1], "overdue")     # 15:01
        self.assertEqual(states(0)[0], "overdue")       # 08:00 at 10:00, nothing recorded
        self.give(oid, due="2026-12-08 08:00", outcome="missed", reason="away", now=0)
        self.assertEqual(states(0)[0], "missed")

    def test_overdue_doses_from_the_last_day_still_show_after_midnight(self):
        self.here(at=-120)
        self.start(at=-120)
        slots = lambda now: [(s["due_at"], s["state"]) for s in M.chart(self.conn, self.clinic, 1, now=mins(now))["orders"][0]["slots"]]
        self.assertEqual(slots(15 * 60),                                             # 01:00 the next day
                         [("2026-12-08 08:00", "overdue"), ("2026-12-08 14:00", "overdue"), ("2026-12-08 20:00", "overdue"),
                          ("2026-12-09 08:00", "later"), ("2026-12-09 14:00", "later"), ("2026-12-09 20:00", "later")])
        self.assertEqual(slots(23 * 60)[0], ("2026-12-08 14:00", "overdue"))            # 09:00 the next day: more than a day old drops off

    def test_the_chart_lists_the_items_that_can_still_be_started(self):
        self.here()
        a, b = self.item(), self.item(drug="Ibuprofen")
        self.start(a)
        c = M.chart(self.conn, self.clinic, 1, now=mins(0))
        self.assertEqual([i["id"] for i in c["can_start"]], [b])

    def test_a_struck_dose_is_shown_struck_and_the_slot_is_open_again(self):
        self.here()
        oid = self.start(at=-120)
        did = self.give(oid, due="2026-12-08 08:00", now=0)
        M.strike(self.conn, self.clinic, self.user("asst"), did, "wrong_value", now=mins(1))
        self.conn.commit()
        c = M.chart(self.conn, self.clinic, 1, now=mins(2))
        self.assertTrue(c["doses"][0]["struck"])
        self.assertEqual(c["orders"][0]["slots"][0]["state"], "overdue")

    def test_someone_not_here_has_no_slots_but_keeps_the_history(self):
        vid = self.here()
        oid = self.start(at=-120)
        self.give(oid, due="2026-12-08 08:00", now=0)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(10))
        self.conn.commit()
        c = M.chart(self.conn, self.clinic, 1, now=mins(20))
        self.assertIsNone(c["here"])
        self.assertEqual(c["orders"][0]["status"], "stopped")
        self.assertEqual(c["orders"][0]["slots"], [])
        self.assertEqual(len(c["doses"]), 1)


class RoundList(Svc):
    def setUp(self):
        super().setUp()
        self.ward = W.add_ward(self.conn, self.clinic, 1, "Ward A", "general")
        self.bed = W.add_bed(self.conn, self.clinic, 1, self.ward, "A1")
        self.ward2 = W.add_ward(self.conn, self.clinic, 1, "Ward B", "general")
        self.bed2 = W.add_bed(self.conn, self.clinic, 1, self.ward2, "B1")
        self.conn.commit()
        self.v1 = self.here(pid=1)
        self.v4 = self.here(pid=4)
        W.assign(self.conn, self.clinic, 1, self.v1, self.bed, now=mins(-110))
        W.assign(self.conn, self.clinic, 1, self.v4, self.bed2, now=mins(-110))
        self.conn.commit()
        self.o1 = self.start(pid=1, at=-120)
        self.o4 = self.start(self.item(drug="Ibuprofen", pid=4), pid=4, times="10:00 22:00", at=-120)

    def test_the_round_lists_every_dose_due_on_the_wards_with_counts(self):
        self.give(self.o1, due="2026-12-08 08:00", now=0)
        r = M.round_list(self.conn, self.clinic, now=mins(0))
        self.assertEqual([(x["ward"], x["bed"], x["name"], x["medicine"], x["due_at"], x["state"]) for x in r["rows"]],
                         [("Ward A", "A1", "Ama Mensah", "Amoxicillin", "2026-12-08 08:00", "given"),
                          ("Ward B", "B1", "Esi Boateng", "Ibuprofen", "2026-12-08 10:00", "due"),
                          ("Ward A", "A1", "Ama Mensah", "Amoxicillin", "2026-12-08 14:00", "later"),
                          ("Ward A", "A1", "Ama Mensah", "Amoxicillin", "2026-12-08 20:00", "later"),
                          ("Ward B", "B1", "Esi Boateng", "Ibuprofen", "2026-12-08 22:00", "later")])
        self.assertEqual(r["counts"], {"due": 1, "overdue": 0, "done": 1, "later": 3})

    def test_one_ward_only(self):
        r = M.round_list(self.conn, self.clinic, ward_id=self.ward2, now=mins(0))
        self.assertEqual({x["name"] for x in r["rows"]}, {"Esi Boateng"})
        with self.assertRaises(M.RoundError):
            M.round_list(self.conn, self.clinic, ward_id=99999, now=mins(0))

    def test_overdue_is_counted(self):
        r = M.round_list(self.conn, self.clinic, now=mins(61))
        self.assertEqual(r["counts"]["overdue"], 2)          # 08:00 for Ama and 10:00 for Esi, both past their hour

    def test_another_clinic_sees_nothing(self):
        self.assertEqual(M.round_list(self.conn, self.other, now=mins(0))["rows"], [])

    def test_a_person_who_has_left_drops_off_the_round(self):
        V.finish(self.conn, self.clinic, 1, self.v4, "home", now=mins(0))
        self.conn.commit()
        self.assertEqual({x["name"] for x in M.round_list(self.conn, self.clinic, now=mins(1))["rows"]}, {"Ama Mensah"})


class DatabaseRules(Svc):
    def setUp(self):
        super().setUp()
        self.here()
        self.oid = self.start()
        self.did = self.give(self.oid)

    def bad(self, q, *a):
        with self.assertRaises(Exception):
            self.conn.execute(q, a)
        self.conn.rollback()

    def test_the_database_refuses_a_second_live_dose_for_the_same_time(self):
        self.bad("INSERT INTO ward_med_doses(clinic_id, patient_id, order_id, visit_id, due_at, outcome, given_at) SELECT clinic_id, patient_id, order_id, visit_id, "
                 "due_at, 'given', given_at FROM ward_med_doses WHERE id = ?", self.did)

    def test_the_database_refuses_a_second_active_round_for_one_item(self):
        self.bad("INSERT INTO ward_med_orders(clinic_id, patient_id, visit_id, prescription_item_id, times, starts_at) "
                 "SELECT clinic_id, patient_id, visit_id, prescription_item_id, times, starts_at FROM ward_med_orders WHERE id = ?", self.oid)

    def test_the_database_refuses_odd_outcomes_reasons_and_witnesses(self):
        self.bad("UPDATE ward_med_doses SET outcome = 'lost' WHERE id = ?", self.did)
        self.bad("UPDATE ward_med_doses SET reason = 'asleep' WHERE id = ?", self.did)
        self.bad("UPDATE ward_med_doses SET outcome = 'held' WHERE id = ?", self.did)
        self.bad("UPDATE ward_med_doses SET witness_by = recorded_by WHERE id = ?", self.did)
        self.bad("UPDATE ward_med_doses SET void_reason = 'other' WHERE id = ?", self.did)

    def test_the_database_refuses_a_stopped_round_without_a_reason_or_time(self):
        self.bad("UPDATE ward_med_orders SET status = 'stopped' WHERE id = ?", self.oid)
        self.bad("UPDATE ward_med_orders SET status = 'stopped', stopped_at = '2026-12-01 00:00', stop_reason = 'reaction' WHERE id = ?", self.oid)
        self.bad("UPDATE ward_med_orders SET stop_reason = 'bored' WHERE id = ?", self.oid)


class Privacy(Svc):
    def test_both_tables_are_part_of_the_record_and_hold_no_typed_words(self):
        self.assertIn("ward_med_orders", privacy.DIRECT)
        self.assertIn("ward_med_doses", privacy.DIRECT)

    def test_the_export_carries_the_rounds(self):
        self.here()
        oid = self.start()
        self.give(oid)
        data = privacy.record_data(self.conn, 1, 1)
        self.assertEqual(len(data["ward_med_orders"]), 1)
        self.assertEqual(len(data["ward_med_doses"]), 1)


class Pages(Svc):
    """Through the screens, on the clinic's real clock."""

    def now(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)

    def arrive(self, pid=1):
        vid = V.arrive(self.conn, self.clinic, 1, pid, "inpatient", now=self.now() - datetime.timedelta(hours=3))
        self.conn.commit()
        return vid

    def start_now(self):
        oid = M.start(self.conn, self.clinic, self.user("dent"), 1, self.item(), "08:00 20:00", now=self.now())
        self.conn.commit()
        return oid

    def due_slot(self, oid):
        """Make one of the round's times five minutes ago, so a dose is due now whatever the clock says. Returns that due time."""
        due = self.now() - datetime.timedelta(minutes=5)
        self.conn.execute("UPDATE ward_med_orders SET starts_at = ?, times = ? WHERE id = ?",
                          (stamp(self.now() - datetime.timedelta(hours=2)), due.strftime("%H:%M"), oid))
        self.conn.commit()
        return stamp(due)

    def test_a_dentist_starts_a_round_from_the_persons_page(self):
        self.arrive()
        item = self.item()
        dent = self.login("dent")
        self.assertIn("Amoxicillin", self.page(dent, "/ward-medicines/patient/1"))
        r = self.post(dent, "/ward-medicines/patient/1/start", {"item": str(item), "times": "08:00, 20:00", "at": ""}, follow_redirects=True)
        self.assertIn("The medicine is on the ward round.", r.get_data(as_text=True))
        self.assertEqual(tuple(self.sql("SELECT prescription_item_id, times FROM ward_med_orders")[0]), (item, "08:00 20:00"))
        r = self.post(dent, "/ward-medicines/patient/1/start", {"item": str(item), "times": "08:00"}, follow_redirects=True)
        self.assertIn("That medicine is already on the round.", r.get_data(as_text=True))
        r = self.post(dent, "/ward-medicines/patient/1/start", {"item": "x", "times": "08:00"}, follow_redirects=True)
        self.assertIn("That medicine is not on one of this person&#39;s prescriptions.", r.get_data(as_text=True))

    def test_an_assistant_gives_a_dose_and_it_shows_on_the_round(self):
        self.arrive()
        oid = self.start_now()
        due = self.due_slot(oid)
        asst = self.login("asst")
        page = self.page(asst, "/ward-medicines/patient/1")
        for word in ("Amoxicillin", "500 mg", due[11:], "Ama Mensah"):
            self.assertIn(word, page)
        r = self.post(asst, f"/ward-medicines/round/{oid}/dose", {"due": due, "outcome": "given", "reason": "", "at": "", "witness": ""}, follow_redirects=True)
        self.assertIn("The dose is recorded.", r.get_data(as_text=True))
        self.assertEqual(self.count("ward_med_doses", "outcome = 'given'"), 1)
        self.assertIn("Ama Mensah", self.page(asst, "/ward-medicines"))

    def test_a_held_dose_with_a_witness_box_left_empty(self):
        self.arrive()
        oid = self.start_now()
        due = self.due_slot(oid)
        asst = self.login("asst")
        self.post(asst, f"/ward-medicines/round/{oid}/dose", {"due": due, "outcome": "held", "reason": "nil_by_mouth", "witness": ""})
        self.assertEqual(tuple(self.sql("SELECT outcome, reason, witness_by FROM ward_med_doses")[0]), ("held", "nil_by_mouth", None))

    def test_a_controlled_dose_takes_a_witness_from_the_list(self):
        self.arrive()
        oid = M.start(self.conn, self.clinic, self.user("dent"), 1, self.item(controlled=True), "08:00", now=self.now())
        self.conn.commit()
        due = self.due_slot(oid)
        asst = self.login("asst")
        r = self.post(asst, f"/ward-medicines/round/{oid}/dose", {"due": due, "outcome": "given", "witness": ""}, follow_redirects=True)
        self.assertIn("A controlled medicine needs a second member of the clinical staff to witness it.", r.get_data(as_text=True))
        self.post(asst, f"/ward-medicines/round/{oid}/dose", {"due": due, "outcome": "given", "witness": str(self.user("dent")["id"])})
        self.assertEqual(self.sql("SELECT witness_by FROM ward_med_doses")[0][0], self.user("dent")["id"])

    def test_a_refused_dose_shows_the_reason_and_stores_nothing(self):
        self.arrive()
        oid = self.start_now()
        asst = self.login("asst")
        r = self.post(asst, f"/ward-medicines/round/{oid}/dose", {"due": "2020-01-01 08:00", "outcome": "given"}, follow_redirects=True)
        self.assertIn("That is not one of the times this medicine is due.", r.get_data(as_text=True))
        self.assertEqual(self.count("ward_med_doses"), 0)

    def test_stop_and_strike_from_the_page(self):
        self.arrive()
        oid = self.start_now()
        due = self.due_slot(oid)
        did = M.record(self.conn, self.clinic, self.user("asst"), oid, due, "given", now=self.now())
        self.conn.commit()
        asst = self.login("asst")
        r = self.post(asst, f"/ward-medicines/dose/{did}/strike", {"reason": "duplicate"}, follow_redirects=True)
        self.assertIn("The dose is struck out.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT void_reason FROM ward_med_doses")[0][0], "duplicate")
        dent = self.login("dent")
        r = self.post(dent, f"/ward-medicines/round/{oid}/stop", {"reason": "course_done"}, follow_redirects=True)
        self.assertIn("The medicine is off the ward round.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT status FROM ward_med_orders")[0][0], "stopped")

    def test_the_front_desk_is_kept_out_and_another_clinics_rows_are_not_found(self):
        self.arrive()
        oid = self.start_now()
        did_due = self.due_slot(oid)
        did = M.record(self.conn, self.clinic, self.user("asst"), oid, did_due, "given", now=self.now())
        self.conn.commit()
        desk = self.login("desk")
        self.assertEqual(desk.get("/ward-medicines").status_code, 403)
        self.assertEqual(desk.get("/ward-medicines/patient/1").status_code, 403)
        for path, data in ((f"/ward-medicines/round/{oid}/stop", {"reason": "course_done"}), (f"/ward-medicines/dose/{did}/strike", {"reason": "other"}),
                           (f"/ward-medicines/round/{oid}/dose", {"due": did_due, "outcome": "given"}),
                           ("/ward-medicines/patient/1/start", {"item": "1", "times": "08:00"})):
            self.assertEqual(self.post(desk, path, data).status_code, 403, path)
        mgr2 = self.login("mgr2")
        for path, data in ((f"/ward-medicines/round/{oid}/stop", {"reason": "course_done"}), (f"/ward-medicines/dose/{did}/strike", {"reason": "other"}),
                           (f"/ward-medicines/round/{oid}/dose", {"due": did_due, "outcome": "given"}),
                           ("/ward-medicines/patient/1/start", {"item": "1", "times": "08:00"})):
            self.assertEqual(self.post(mgr2, path, data).status_code, 404, path)
        self.assertEqual(mgr2.get("/ward-medicines/patient/1").status_code, 404)
        self.assertEqual(self.sql("SELECT status FROM ward_med_orders")[0][0], "active")

    def test_the_round_page_filters_by_ward(self):
        ward = W.add_ward(self.conn, self.clinic, 1, "Ward A", "general")
        bed = W.add_bed(self.conn, self.clinic, 1, ward, "A1")
        vid = self.arrive()
        W.assign(self.conn, self.clinic, 1, vid, bed, now=self.now() - datetime.timedelta(hours=2))
        self.conn.commit()
        self.due_slot(self.start_now())                                  # a dose due now, so the round lists the person whatever the time of day
        asst = self.login("asst")
        page = self.page(asst, f"/ward-medicines?ward={ward}")
        self.assertIn("Ward A", page)
        self.assertIn("Ama Mensah", page)
        self.page(asst, "/ward-medicines?ward=99999")

    def test_the_nursing_page_links_to_ward_medicines(self):
        self.arrive()
        asst = self.login("asst")
        self.assertIn("/ward-medicines/patient/1", self.page(asst, "/nursing/patient/1"))

    def test_words_typed_by_nobody_reach_the_audit_trail(self):
        self.arrive()
        oid = self.start_now()
        due = self.due_slot(oid)
        M.record(self.conn, self.clinic, self.user("asst"), oid, due, "held", reason="asleep", now=self.now())
        self.conn.commit()
        details = " ".join(r[0] or "" for r in self.sql("SELECT detail FROM audit_log WHERE action LIKE 'wardmed.%'"))
        self.assertNotIn("Amoxicillin", details)
        self.assertNotIn("capsule", details)


if __name__ == "__main__":
    unittest.main()
