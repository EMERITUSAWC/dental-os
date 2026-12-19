"""v0.115: antenatal care. A pregnancy is booked from the last period (EDD = LMP + 280 days) or a scan date, with gravida and para. Contacts record the
blood pressure and, when taken, weight, fundal height, the baby's heart rate and urine protein, with the gestation worked out from the EDD. The schedule
is the WHO 2016 model of eight contacts. Service rules first, then the database, privacy, merging and the pages."""
import datetime

from tests.test_v04 import Base
from dental_os.services import maternity as M, merge, privacy

TODAY = datetime.date(2026, 12, 8)


def day(n=0):
    return datetime.datetime.combine(TODAY + datetime.timedelta(days=n), datetime.time(10, 0))


def iso(n):
    return (TODAY + datetime.timedelta(days=n)).isoformat()


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 1")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def book(self, weeks=10, pid=1, gravida=2, para=1, scan=None, note="", at=0):
        """A pregnancy whose last period began `weeks` weeks before day(at)."""
        g = M.book(self.conn, self.clinic, self.user(), pid, gravida, para, lmp=iso(at - weeks * 7), scan_edd=scan, risk_note=note, now=day(at))
        self.conn.commit()
        return g

    def contact(self, sys=118, dia=76, at=0, pid=1, **kw):
        k = M.record_contact(self.conn, self.clinic, self.user(kw.pop("user", "dent")), pid, sys, dia, seen_on=kw.pop("on", None), now=day(at), **kw)
        self.conn.commit()
        return k

    def refused(self, fn, *a, **kw):
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("pregnancies", "anc_contacts")}
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("pregnancies", "anc_contacts")}, snap)
        return str(cm.exception)


class Booking(Svc):
    def test_the_edd_is_the_last_period_plus_280_days(self):
        g = self.book(weeks=10)
        r = M.get(self.conn, 1, g)
        self.assertEqual((r["lmp"], r["edd"], r["edd_source"], r["gravida"], r["para"], r["status"], r["booked_on"]),
                         (iso(-70), iso(210), "lmp", 2, 1, "ongoing", "2026-12-08"))
        self.assertEqual(M.edd_from_lmp(datetime.date(2026, 1, 1)), datetime.date(2026, 10, 8))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'maternity.book'").fetchone()[0], "lmp")

    def test_a_scan_date_wins_and_can_stand_alone(self):
        g = self.book(scan=iso(200))
        r = M.get(self.conn, 1, g)
        self.assertEqual((r["edd"], r["edd_source"], r["lmp"]), (iso(200), "scan", iso(-70)))
        g2 = M.book(self.conn, self.clinic, self.user(), 2, 1, 0, scan_edd=iso(100), now=day())
        self.assertEqual((M.get(self.conn, 1, g2)["lmp"], M.get(self.conn, 1, g2)["edd_source"]), (None, "scan"))

    def test_gestation_in_weeks_and_days(self):
        g = M.get(self.conn, 1, self.book(weeks=10))
        self.assertEqual(M.gestation(g["edd"], TODAY), 70)
        self.assertEqual(M.weeks_days(73), {"weeks": 10, "days": 3, "text": "10+3"})

    def test_bad_bookings_are_refused(self):
        b = lambda **kw: M.book(self.conn, self.clinic, self.user(), kw.pop("pid", 1), kw.pop("gravida", 1), kw.pop("para", 0), now=day(), **kw)
        self.assertEqual(self.refused(b, pid=999, lmp=iso(-70)), "That person was not found.")
        self.assertEqual(self.refused(b, gravida=0, lmp=iso(-70)), "Give the number of pregnancies, this one included, as a whole number from 1 to 30.")
        self.assertEqual(self.refused(b, gravida=2, para=2, lmp=iso(-70)), "Give the number of births as a whole number below the number of pregnancies.")
        self.assertEqual(self.refused(b, para=-1, lmp=iso(-70)), "Give the number of births as a whole number below the number of pregnancies.")
        self.assertEqual(self.refused(b), "Give the first day of the last period, or the date of delivery from a scan.")
        self.assertEqual(self.refused(b, lmp="8/12/2026"), "Give the date as 2026-12-31.")
        self.assertEqual(self.refused(b, lmp=iso(1)), "The last period cannot start in the future.")
        self.assertEqual(self.refused(b, lmp=iso(-295)), "That date gives a pregnancy of more than 42 weeks or one that has not started. Check the dates.")
        self.assertEqual(self.refused(b, scan_edd=iso(281)), "That date gives a pregnancy of more than 42 weeks or one that has not started. Check the dates.")
        self.assertEqual(self.refused(b, lmp=iso(-70), risk_note="x" * 301), "Keep the note to 300 characters or fewer.")
        M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=iso(-294), now=day())               # exactly 42 weeks is allowed

    def test_a_male_record_or_a_second_ongoing_pregnancy_is_refused(self):
        self.conn.execute("UPDATE patients SET gender = 'Male' WHERE id = 2")
        self.conn.commit()
        self.assertEqual(self.refused(M.book, self.conn, self.clinic, self.user(), 2, 1, 0, lmp=iso(-70), now=day()),
                         "This record is marked as male. Correct the record first if that is wrong.")
        self.book()
        self.assertEqual(self.refused(M.book, self.conn, self.clinic, self.user(), 1, 1, 0, lmp=iso(-30), now=day()),
                         "This person already has a pregnancy that is going on. End it first.")

    def test_ending_a_pregnancy(self):
        g = self.book(weeks=39)
        M.end(self.conn, self.clinic, self.user(), g, "live_birth", ended_on=iso(-1), now=day())
        self.conn.commit()
        r = M.get(self.conn, 1, g)
        self.assertEqual((r["status"], r["outcome"], r["ended_on"]), ("ended", "live_birth", iso(-1)))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'maternity.end'").fetchone()[0], "live_birth")
        self.assertEqual(self.refused(M.end, self.conn, self.clinic, self.user(), g, "live_birth", now=day()), "That pregnancy has already ended.")
        self.book(weeks=2, at=0)                                                    # a new one can be booked once the last has ended

    def test_bad_endings_are_refused(self):
        g = self.book(weeks=10)
        self.assertEqual(self.refused(M.end, self.conn, self.clinic, self.user(), g, "fine", now=day()), "Pick the outcome, from the list.")
        self.assertEqual(self.refused(M.end, self.conn, self.clinic, self.user(), g, "miscarriage", ended_on=iso(1), now=day()), "The date cannot be in the future.")
        self.assertEqual(self.refused(M.end, self.conn, self.clinic, self.user(), g, "miscarriage", ended_on=iso(-71), now=day()),
                         "The date cannot be before the pregnancy started.")
        self.assertEqual(self.refused(M.end, self.conn, self.other, self.user("mgr2"), g, "miscarriage", now=day()), "That pregnancy was not found.")


class Contacts(Svc):
    def test_a_contact_is_recorded_with_its_gestation(self):
        self.book(weeks=20)
        k = self.contact(sys=124, dia=82, weight="68.4", fundal_cm=20, fetal_heart=140, protein="negative", note="Well.")
        r = self.conn.execute("SELECT * FROM anc_contacts WHERE id = ?", (k,)).fetchone()
        self.assertEqual((r["seen_on"], r["gestation_days"], r["systolic"], r["diastolic"], r["weight_tenths"], r["fundal_cm"], r["fetal_heart"], r["urine_protein"], r["note"]),
                         ("2026-12-08", 140, 124, 82, 684, 20, 140, "negative", "Well."))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'maternity.contact'").fetchone()[0], "ok")

    def test_an_earlier_date_takes_its_own_gestation(self):
        self.book(weeks=20)
        k = self.contact(on=iso(-14))
        self.assertEqual(self.conn.execute("SELECT gestation_days FROM anc_contacts WHERE id = ?", (k,)).fetchone()[0], 126)

    def test_high_blood_pressure_and_protein_are_marked(self):
        self.book(weeks=30)
        for sys, dia, prot, want in ((139, 89, "trace", []), (140, 80, "", ["bp"]), (120, 90, "", ["bp"]), (120, 80, "plus1", ["protein"]),
                                     (150, 95, "plus3", ["bp", "protein"])):
            self.assertEqual(M._flags_of(sys, dia, prot), want, (sys, dia, prot))
        self.contact(sys=150, dia=100)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'maternity.contact'").fetchone()[0], "flag")
        self.assertEqual(M.for_patient(self.conn, self.clinic, 1, now=day())["current"]["latest"]["flags"], ["bp"])

    def test_bad_contacts_are_refused(self):
        c = lambda sys=118, dia=76, **kw: M.record_contact(self.conn, self.clinic, self.user(), kw.pop("pid", 1), sys, dia, now=day(), **kw)
        self.assertEqual(self.refused(c), "This person has no pregnancy that is going on. Book it first.")
        self.book(weeks=20)
        self.assertEqual(self.refused(c, seen_on=iso(1)), "The date cannot be in the future.")
        self.assertEqual(self.refused(c, seen_on=iso(-141)), "The date cannot be before the pregnancy started.")
        self.assertEqual(self.refused(c, seen_on="yesterday"), "Give the date as 2026-12-31.")
        self.assertEqual(self.refused(c, sys=49), "Give the top blood pressure as a whole number from 50 to 260.")
        self.assertEqual(self.refused(c, sys=261), "Give the top blood pressure as a whole number from 50 to 260.")
        self.assertEqual(self.refused(c, dia=118), "Give the lower blood pressure as a whole number from 30 to 180, below the top number.")
        self.assertEqual(self.refused(c, dia=29), "Give the lower blood pressure as a whole number from 30 to 180, below the top number.")
        for w in ("heavy", "29.9", "250.1", "64.55", "6"):
            self.assertEqual(self.refused(c, weight=w), "Give the weight in kilograms with at most one decimal, from 30.0 to 250.0.", w)
        self.assertEqual(self.refused(c, fundal_cm=9), "Give the fundal height as a whole number of centimetres from 10 to 50.")
        self.assertEqual(self.refused(c, fetal_heart=221), "Give the baby's heart rate as a whole number from 60 to 220 beats a minute.")
        self.assertEqual(self.refused(c, protein="lots"), "Pick the urine protein, from the list.")
        self.assertEqual(self.refused(c, note="x" * 501), "Keep the note to 500 characters or fewer.")
        c(sys=260, dia=180 - 1, weight="250.0", fundal_cm=50, fetal_heart=220, protein="plus3", note="x" * 500)
        c(sys=50, dia=30, weight="30", fundal_cm=10, fetal_heart=60)

    def test_striking_a_contact(self):
        self.book(weeks=20)
        k = self.contact()
        other = dict(self.user("asst"))
        self.assertEqual(self.refused(M.strike_contact, self.conn, self.clinic, other, k, "duplicate", now=day()),
                         "Only the person who recorded it, a dentist or a manager can strike it out.")
        self.assertEqual(self.refused(M.strike_contact, self.conn, self.clinic, self.user(), k, "oops", now=day()), "Pick why it is struck out, from the list.")
        M.strike_contact(self.conn, self.clinic, self.user(), k, "wrong_value", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT void_reason FROM anc_contacts WHERE id = ?", (k,)).fetchone()[0], "wrong_value")
        self.assertEqual(self.refused(M.strike_contact, self.conn, self.clinic, self.user(), k, "duplicate", now=day()), "That contact is already struck out.")
        self.assertEqual(self.refused(M.strike_contact, self.conn, self.other, self.user("mgr2"), k, "duplicate", now=day()), "That contact was not found.")
        self.assertIsNone(M.for_patient(self.conn, self.clinic, 1, now=day())["current"]["latest"])


class Schedule(Svc):
    def sched(self, at=0):
        return M.for_patient(self.conn, self.clinic, 1, now=day(at))["current"]["schedule"]

    def test_the_eight_who_weeks_and_their_dates(self):
        self.book(weeks=10)
        s = self.sched()
        self.assertEqual([r["week"] for r in s["rows"]], [12, 20, 26, 30, 34, 36, 38, 40])
        self.assertEqual(s["rows"][0]["due_on"], iso(14))
        self.assertEqual(s["delivery_on"], iso(-70 + 287))
        self.assertEqual((s["met"], s["missed"], s["next"]["week"]), (0, 0, 12))

    def test_a_contact_meets_its_window_and_a_closed_empty_window_is_missed(self):
        self.book(weeks=10, at=-100)                       # 10 weeks on day(-100): 24+2 today
        self.contact(on=iso(-100))                         # 10 weeks: window 1
        s = self.sched()
        self.assertEqual([(r["met"], r["missed"]) for r in s["rows"][:3]], [(True, False), (False, True), (False, False)])
        self.assertEqual((s["met"], s["missed"], s["next"]["week"]), (1, 1, 26))

    def test_window_edges(self):
        self.book(weeks=30)
        self.contact(on=iso(-30 * 7 + 12 * 7 + 6))           # 12+6: still window 1
        self.contact(on=iso(-30 * 7 + 13 * 7))               # 13+0: window 2
        s = self.sched()
        self.assertEqual([r["met"] for r in s["rows"][:2]], [True, True])
        self.assertTrue(s["rows"][2]["missed"])             # week 26 window closed at 26+6 with nothing

    def test_a_contact_on_the_last_day_of_a_window_counts_only_there(self):
        self.book(weeks=19)
        self.contact(on=iso(-19 * 7 + 12 * 7 + 6))          # 12+6: the last day of window 1
        s = self.sched()
        self.assertEqual([r["met"] for r in s["rows"][:2]], [True, False])

    def test_a_window_is_open_until_the_end_of_its_last_day(self):
        self.book(weeks=19)                                  # today 19+0
        self.contact(on=iso(-19 * 7 + 70))                   # 10+0, window 1
        self.assertFalse(self.sched(at=13)["rows"][1]["missed"])    # 20+6: still open
        self.assertTrue(self.sched(at=14)["rows"][1]["missed"])     # 21+0: closed with nothing

    def test_struck_contacts_do_not_count(self):
        self.book(weeks=11)
        k = self.contact()
        M.strike_contact(self.conn, self.clinic, self.user(), k, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(self.sched()["met"], 0)

    def test_past_41_weeks_is_marked(self):
        self.book(weeks=40)
        self.assertFalse(M.for_patient(self.conn, self.clinic, 1, now=day(6))["current"]["past_delivery_week"])
        self.assertTrue(M.for_patient(self.conn, self.clinic, 1, now=day(7))["current"]["past_delivery_week"])

    def test_the_board_lists_ongoing_pregnancies_soonest_first_with_counts(self):
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 2")
        self.conn.commit()
        late = self.book(weeks=8)
        soon = self.book(weeks=36, pid=2)
        self.contact(pid=2, sys=145, dia=90)
        b = M.board(self.conn, self.clinic, now=day())
        self.assertEqual([r["id"] for r in b["rows"]], [soon, late])
        self.assertEqual((b["flagged"], b["missed"] > 0), (1, True))
        M.end(self.conn, self.clinic, self.user(), late, "miscarriage", now=day())
        self.conn.commit()
        self.assertEqual([r["id"] for r in M.board(self.conn, self.clinic, now=day())["rows"]], [soon])
        self.assertEqual(M.board(self.conn, self.other, now=day())["rows"], [])


class DatabasePrivacyMerge(Svc):
    def test_the_database_refuses_bad_rows(self):
        def ins(**over):
            v = dict(clinic_id=1, patient_id=1, lmp="2026-10-01", edd="2027-07-08", edd_source="lmp", gravida=1, para=0, booked_on="2026-12-08")
            v.update(over)
            self.conn.execute(f"INSERT INTO pregnancies({','.join(v)}) VALUES ({','.join('?' for _ in v)})", tuple(v.values()))
        for over in (dict(edd_source="lmp", lmp=None), dict(para=1), dict(gravida=0), dict(status="ended"), dict(outcome="live_birth"),
                     dict(status="ended", outcome="live_birth"), dict(edd_source="guess")):
            with self.subTest(over=over):
                with self.assertRaises(Exception):
                    ins(**over)
                self.conn.rollback()
        ins(edd_source="scan", lmp=None)
        self.conn.commit()

    def test_privacy_and_anonymising(self):
        for t in ("pregnancies", "anc_contacts"):
            self.assertIn(t, privacy.DIRECT)
        self.book(note="Partner Yaw is the contact.")
        self.contact(note="Lives with her mother.")
        d = privacy.record_data(self.conn, 1, 1)
        self.assertEqual((len(d["pregnancies"]), len(d["anc_contacts"])), (1, 1))

    def test_two_records_with_ongoing_pregnancies_cannot_be_merged(self):
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 2")
        self.conn.commit()
        self.book()
        self.book(pid=2)
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertEqual(str(cm.exception), "Both records have a pregnancy that is going on. End the wrong one first, then merge.")


class Pages(Svc):
    def test_book_record_and_see_it(self):
        dent = self.login("dent")
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        self.post(dent, "/antenatal/patient/1/book", {"lmp": (today - datetime.timedelta(days=84)).isoformat(), "scan_edd": "", "gravida": "1", "para": "0",
                                                      "risk_note": "Sickle cell trait"})
        self.assertEqual(self.count("pregnancies"), 1)
        self.post(dent, "/antenatal/patient/1/contact", {"seen_on": "", "systolic": "150", "diastolic": "96", "weight": "70.2", "fundal": "",
                                                         "fetal_heart": "", "protein": "plus2", "note": ""})
        r = self.conn.execute("SELECT * FROM anc_contacts").fetchone()
        self.assertEqual((r["systolic"], r["weight_tenths"], r["fundal_cm"], r["urine_protein"], r["gestation_days"]), (150, 702, None, "plus2", 84))
        page = self.page(dent, "/antenatal/patient/1")
        for word in ("12 weeks and 0 days today.", "Sickle cell trait", "140/90 or more", "150/96", "12+0"):
            self.assertIn(word, page)
        board = self.page(dent, "/antenatal")
        self.assertIn("Ama Mensah", board)
        self.assertIn("/antenatal", self.page(dent, "/nursing"))
        self.assertIn("/antenatal/patient/1", self.page(dent, "/patients/1/problems"))

    def test_bad_input_shows_the_reason(self):
        r = self.post(self.login("dent"), "/antenatal/patient/1/book", {"lmp": "", "scan_edd": "", "gravida": "1", "para": "0"}, follow_redirects=True)
        self.assertIn("Give the first day of the last period, or the date of delivery from a scan.", r.get_data(as_text=True))

    def test_end_and_strike_from_the_pages(self):
        g = self.book(weeks=0, at=0)
        from dental_os.services.timeutil import now_local
        g = M.get(self.conn, 1, g)
        self.conn.execute("UPDATE pregnancies SET lmp = ?, edd = ? WHERE id = ?", ((now_local(self.clinic["timezone"]).date() - datetime.timedelta(days=60)).isoformat(),
                                                                                  (now_local(self.clinic["timezone"]).date() + datetime.timedelta(days=220)).isoformat(), g["id"]))
        self.conn.commit()
        dent = self.login("dent")
        self.post(dent, "/antenatal/patient/1/contact", {"systolic": "110", "diastolic": "70"})
        k = self.conn.execute("SELECT id FROM anc_contacts").fetchone()[0]
        self.post(dent, f"/antenatal/contact/{k}/strike", {"reason": "duplicate"})
        self.post(dent, f"/antenatal/pregnancy/{g['id']}/end", {"outcome": "miscarriage", "ended_on": ""})
        self.assertEqual((self.conn.execute("SELECT void_reason FROM anc_contacts").fetchone()[0], M.get(self.conn, 1, g["id"])["status"]), ("duplicate", "ended"))

    def test_front_desk_and_other_clinics_are_kept_out(self):
        self.assertNotEqual(self.login("front").get("/antenatal").status_code, 200)
        other_pid = self.conn.execute("SELECT id FROM patients WHERE clinic_id = 2 LIMIT 1").fetchone()[0]
        self.assertEqual(self.login("dent").get(f"/antenatal/patient/{other_pid}").status_code, 404)
