"""v0.111: fluid balance. A nurse records each amount that goes in or comes out, in millilitres and by route, for a person who is here. The nursing page
shows today's totals, the last 24 hours, the balance since arrival, a row per day and when urine was last recorded. The ward board shows today's balance.
A wrong entry is struck out and kept, and does not count."""
import datetime

from tests.test_v90 import Svc, NOW, mins, stamp, NOT_HERE
from dental_os.services import audit, nursing as N, privacy, visits as V

TABLES = ("nursing_fluids", "audit_log")


class Fluids(Svc):
    def fl(self, direction="in", route="oral", ml=200, pid=1, at=None, now=0, user="asst"):
        fid = N.record_fluid(self.conn, self.clinic, self.user(user), pid, direction, route, ml, at=None if at is None else stamp(mins(at)), now=mins(now))
        self.conn.commit()
        return fid

    def refused_fl(self, *a, **kw):
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()] for t in TABLES}
        with self.assertRaises(N.NursingError) as cm:
            self.fl(*a, **kw)
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()] for t in TABLES}, snap)
        return str(cm.exception)

    def bal(self, now=0, vid=None):
        vid = vid or self.conn.execute("SELECT id FROM visits WHERE patient_id = 1 ORDER BY id DESC LIMIT 1").fetchone()[0]
        return N.fluid_balance(self.conn, 1, vid, mins(now))


class Recording(Fluids):
    def test_an_amount_in_is_stored_with_the_visit_route_and_time(self):
        vid = self.here()
        fid = self.fl("in", "iv", 1000, at=-30)
        r = self.conn.execute("SELECT * FROM nursing_fluids WHERE id = ?", (fid,)).fetchone()
        self.assertEqual((r["clinic_id"], r["patient_id"], r["visit_id"], r["direction"], r["route"], r["ml"], r["measured_at"], r["void_reason"]),
                         (1, 1, vid, "in", "iv", 1000, "2026-12-08 09:30", ""))
        self.assertEqual(r["recorded_by"], self.user()["id"])

    def test_without_a_time_it_is_now(self):
        self.here()
        fid = self.fl("out", "urine", 350)
        self.assertEqual(self.conn.execute("SELECT measured_at FROM nursing_fluids WHERE id = ?", (fid,)).fetchone()[0], "2026-12-08 10:00")

    def test_every_route_on_each_side_is_taken(self):
        self.here()
        for route in N.FLUID_IN:
            self.fl("in", route, 10)
        for route in N.FLUID_OUT:
            self.fl("out", route, 10)
        self.assertEqual(self.count("nursing_fluids"), len(N.FLUID_IN) + len(N.FLUID_OUT))

    def test_the_audit_trail_says_the_side_and_route_and_never_the_amount(self):
        self.here()
        fid = self.fl("out", "drain", 475)
        a = self.sql("SELECT * FROM audit_log WHERE action = 'nursing.fluid'")
        self.assertEqual([(x["object_type"], x["object_id"], x["detail"]) for x in a], [("nursing_fluid", fid, "out:drain")])
        self.assertNotIn("475", " ".join(str(x["detail"]) for x in self.sql("SELECT detail FROM audit_log")))

    def test_bad_amounts_are_refused(self):
        self.here()
        for ml in (0, -5, 5001, "200", 2.5, True, None):
            with self.subTest(ml=ml):
                self.assertEqual(self.refused_fl(ml=ml), "Give the amount as a whole number of millilitres, from 1 to 5000.")
        self.fl(ml=1)
        self.fl(ml=5000)

    def test_the_route_must_belong_to_its_side(self):
        self.here()
        self.assertEqual(self.refused_fl("in", "urine"), "Pick the route, from the list.")
        self.assertEqual(self.refused_fl("out", "oral"), "Pick the route, from the list.")
        self.assertEqual(self.refused_fl("in", "coffee"), "Pick the route, from the list.")
        self.assertEqual(self.refused_fl("sideways", "oral"), "Say whether the fluid went in or came out.")

    def test_the_time_must_be_in_the_visit_and_not_ahead(self):
        self.here(at=-120)
        self.assertEqual(self.refused_fl(at=-121), "The time cannot be before the person arrived.")
        self.assertEqual(self.refused_fl(at=1), "The time cannot be in the future.")
        with self.assertRaises(N.NursingError) as cm:
            N.record_fluid(self.conn, self.clinic, self.user(), 1, "in", "oral", 100, at="today 9", now=mins(0))
        self.assertEqual(str(cm.exception), "Give the time as 2026-12-31 14:30.")
        self.fl(at=-120)

    def test_only_a_person_who_is_here_can_have_fluids_recorded(self):
        self.assertEqual(self.refused_fl(), NOT_HERE)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "outpatient", now=mins(-60))
        self.conn.commit()
        self.assertEqual(self.refused_fl(), NOT_HERE)
        self.assertEqual(self.refused_fl(pid=999), "That person was not found.")

    def test_children_can_have_fluids_recorded(self):
        self.conn.execute("UPDATE patients SET dob = '2020-01-01' WHERE id = 1")
        self.conn.commit()
        self.here()
        self.fl()
        self.assertEqual(self.count("nursing_fluids"), 1)


class Striking(Fluids):
    def test_the_recorder_strikes_an_entry_out_and_it_stops_counting(self):
        self.here()
        self.fl("in", "oral", 300)
        bad = self.fl("in", "oral", 3000)
        N.strike_fluid(self.conn, self.clinic, self.user(), bad, "wrong_value", now=mins(5))
        self.conn.commit()
        r = self.conn.execute("SELECT void_reason, voided_at FROM nursing_fluids WHERE id = ?", (bad,)).fetchone()
        self.assertEqual(tuple(r), ("wrong_value", "2026-12-08 10:05"))
        self.assertEqual(self.bal(5)["today"]["in"], 300)
        self.assertEqual(self.sql("SELECT detail FROM audit_log WHERE action = 'nursing.strike_fluid'")[0][0], "wrong_value")

    def test_someone_else_cannot_strike_it_unless_they_can_sign(self):
        self.here()
        fid = self.fl()
        other = dict(self.user(), id=self.user()["id"] + 1000, role="assistant")
        with self.assertRaises(N.NursingError) as cm:
            N.strike_fluid(self.conn, self.clinic, other, fid, "duplicate", now=mins(1))
        self.assertEqual(str(cm.exception), "Only the person who recorded it, a dentist or a manager can strike it out.")
        N.strike_fluid(self.conn, self.clinic, self.user("mgr"), fid, "duplicate", now=mins(1))

    def test_twice_or_unknown_or_another_clinics_is_refused(self):
        self.here()
        fid = self.fl()
        N.strike_fluid(self.conn, self.clinic, self.user(), fid, "duplicate", now=mins(1))
        for args, msg in (((fid, "duplicate"), "That fluid entry is already struck out."), ((fid + 99, "duplicate"), "That fluid entry was not found.")):
            with self.assertRaises(N.NursingError) as cm:
                N.strike_fluid(self.conn, self.clinic, self.user(), *args, now=mins(2))
            self.assertEqual(str(cm.exception), msg)
        good = self.fl()
        with self.assertRaises(N.NursingError) as cm:
            N.strike_fluid(self.conn, self.other, self.user(), good, "duplicate", now=mins(2))
        self.assertEqual(str(cm.exception), "That fluid entry was not found.")
        with self.assertRaises(N.NursingError) as cm:
            N.strike_fluid(self.conn, self.clinic, self.user(), good, "spilt", now=mins(2))
        self.assertEqual(str(cm.exception), "Pick why it is struck out, from the list.")


class Balance(Fluids):
    def test_totals_per_day_newest_first_with_routes(self):
        self.here(at=-60 * 30)                                                        # arrived the day before, at 04:00
        self.fl("in", "iv", 1000, at=-60 * 20, now=0)                                 # 2026-12-07 14:00
        self.fl("out", "urine", 400, at=-60 * 18)                                     # 2026-12-07 16:00
        self.fl("in", "oral", 250, at=-60 * 9)                                        # 2026-12-08 01:00
        self.fl("out", "urine", 300, at=-60)                                          # 2026-12-08 09:00
        self.fl("out", "vomit", 100, at=-30)
        b = self.bal()
        self.assertEqual([(d["day"], d["in"], d["out"], d["balance"]) for d in b["days"]],
                         [("2026-12-08", 250, 400, -150), ("2026-12-07", 1000, 400, 600)])
        self.assertEqual(b["days"][0]["routes"], {"oral": 250, "urine": 300, "vomit": 100})
        self.assertEqual((b["today"]["in"], b["today"]["out"], b["today"]["balance"]), (250, 400, -150))
        self.assertEqual((b["since_arrival"]["in"], b["since_arrival"]["out"], b["since_arrival"]["balance"]), (1250, 800, 450))

    def test_the_last_24_hours_leave_out_older_and_later_entries(self):
        self.here(at=-60 * 30)
        self.fl("in", "iv", 1000, at=-60 * 24)                                        # exactly 24 hours ago: left out
        self.fl("in", "iv", 500, at=-60 * 24 + 1)                                     # just inside
        self.fl("out", "urine", 200, at=-10)
        b = self.bal()
        self.assertEqual((b["last_24"]["in"], b["last_24"]["out"], b["last_24"]["balance"], b["last_24"]["entries"]), (500, 200, 300, 2))
        b = self.bal(now=-20)                                                         # seen from earlier: the urine is not yet in
        self.assertEqual(b["last_24"]["out"], 0)

    def test_when_urine_was_last_recorded(self):
        self.here()
        self.assertEqual((self.bal()["last_urine"], self.bal()["hours_since_urine"]), (None, None))
        self.fl("out", "urine", 100, at=-110)
        self.fl("out", "drain", 100, at=-10)
        b = self.bal(now=70)
        self.assertEqual((b["last_urine"], b["hours_since_urine"]), ("2026-12-08 08:10", 3))

    def test_the_latest_of_several_urines_is_the_last(self):
        self.here()
        self.fl("out", "urine", 100, at=-110)
        self.fl("out", "urine", 100, at=-50)
        self.assertEqual(self.bal()["last_urine"], "2026-12-08 09:10")

    def test_today_is_empty_when_only_yesterday_has_entries(self):
        self.here(at=-60 * 20)
        self.fl("in", "oral", 400, at=-60 * 12)                                      # 2026-12-07 22:00
        b = self.bal()
        self.assertEqual(([d["day"] for d in b["days"]], b["today"]["in"], b["today"]["entries"]), (["2026-12-07"], 0, 0))

    def test_struck_urine_does_not_count_as_the_last(self):
        self.here()
        self.fl("out", "urine", 100, at=-110)
        late = self.fl("out", "urine", 100, at=-10)
        N.strike_fluid(self.conn, self.clinic, self.user(), late, "wrong_person", now=mins(0))
        self.conn.commit()
        self.assertEqual(self.bal()["last_urine"], "2026-12-08 08:10")

    def test_an_empty_day_has_zero_totals(self):
        self.here()
        b = self.bal()
        self.assertEqual((b["days"], b["today"]["in"], b["today"]["out"], b["today"]["balance"], b["today"]["entries"]), ([], 0, 0, 0, 0))

    def test_only_the_visits_own_entries_count(self):
        old = self.here(at=-600)
        self.fl("in", "oral", 900, at=-500)
        V.finish(self.conn, self.clinic, 1, old, "home", now=mins(-400))
        self.conn.commit()
        new = self.here(at=-120)
        self.fl("in", "oral", 100)
        self.assertEqual(self.bal(vid=new)["since_arrival"]["in"], 100)
        self.assertEqual(self.bal(vid=old)["since_arrival"]["in"], 900)

    def test_the_patient_page_data_and_the_board_carry_it(self):
        self.here()
        self.fl("in", "oral", 600)
        self.fl("out", "urine", 250)
        d = N.for_patient(self.conn, self.clinic, 1, now=mins(0))
        self.assertEqual((d["balance"]["today"]["balance"], len(d["fluids"])), (350, 2))
        self.assertEqual(d["fluids"][0]["route"], "urine")


class DatabaseRules(Fluids):
    def ins(self, **over):
        vid = self.conn.execute("SELECT id FROM visits ORDER BY id DESC LIMIT 1").fetchone()[0]
        v = dict(clinic_id=1, patient_id=1, visit_id=vid, direction="in", route="oral", ml=100, measured_at="2026-12-08 10:00")
        v.update(over)
        cols = ",".join(v)
        self.conn.execute(f"INSERT INTO nursing_fluids({cols}) VALUES ({','.join('?' for _ in v)})", tuple(v.values()))

    def bad(self, **over):
        with self.assertRaises(Exception):
            self.ins(**over)
        self.conn.rollback()

    def test_the_database_refuses_bad_rows(self):
        self.here()
        self.ins()
        self.ins(direction="out", route="urine", ml=5000)
        self.conn.commit()
        self.bad(direction="in", route="urine")
        self.bad(direction="out", route="iv")
        self.bad(direction="both")
        self.bad(ml=0)
        self.bad(ml=5001)
        self.bad(void_reason="duplicate")
        self.bad(voided_at="2026-12-08 10:00")
        self.bad(void_reason="spilt", voided_at="2026-12-08 10:00")


class Privacy(Fluids):
    def test_the_table_is_in_the_record_copy(self):
        self.assertIn("nursing_fluids", privacy.DIRECT)
        self.here(pid=1)
        self.here(pid=4)
        a = self.fl(pid=1)
        self.fl(pid=4)
        self.assertEqual([r["id"] for r in privacy.record_data(self.conn, 1, 1)["nursing_fluids"]], [a])


class Pages(Fluids):
    def now(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)

    def arrive(self, pid=1):
        vid = V.arrive(self.conn, self.clinic, 1, pid, "inpatient", now=self.now() - datetime.timedelta(minutes=120))
        self.conn.commit()
        return vid

    def test_a_nurse_records_in_and_out_from_the_page(self):
        self.arrive()
        asst = self.login("asst")
        self.post(asst, "/nursing/patient/1/fluid", {"at": "", "direction": "in", "route_in": "iv", "route_out": "urine", "ml": "1000"})
        self.post(asst, "/nursing/patient/1/fluid", {"at": "", "direction": "out", "route_in": "iv", "route_out": "urine", "ml": "400"})
        rows = [(r["direction"], r["route"], r["ml"]) for r in self.sql("SELECT * FROM nursing_fluids ORDER BY id")]
        self.assertEqual(rows, [("in", "iv", 1000), ("out", "urine", 400)])
        page = self.page(asst, "/nursing/patient/1")
        for word in ("Fluid balance", "in 1000 ml, out 400 ml, balance 600 ml.", "Into a vein (drip)", "Urine last recorded at"):
            self.assertIn(word, page)

    def test_a_bad_amount_shows_the_reason_and_stores_nothing(self):
        self.arrive()
        asst = self.login("asst")
        page = self.post(asst, "/nursing/patient/1/fluid", {"direction": "in", "route_in": "oral", "ml": "lots"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the amount as a whole number of millilitres, from 1 to 5000.", page)
        self.assertEqual(self.count("nursing_fluids"), 0)

    def test_striking_from_the_page(self):
        self.arrive()
        fid = N.record_fluid(self.conn, self.clinic, self.user(), 1, "in", "oral", 200, now=self.now())
        self.conn.commit()
        asst = self.login("asst")
        self.post(asst, f"/nursing/fluid/{fid}/strike", {"reason": "duplicate"})
        self.assertEqual(self.sql("SELECT void_reason FROM nursing_fluids")[0][0], "duplicate")
        self.assertIn("Struck out", self.page(asst, "/nursing/patient/1"))

    def test_the_board_shows_todays_balance(self):
        from dental_os.services import wards as W
        admin = self.user("mgr")
        ward = W.add_ward(self.conn, self.clinic, admin["id"], "Ward A", "general")
        bed = W.add_bed(self.conn, self.clinic, admin["id"], ward, "A1")
        vid = self.arrive()
        W.assign(self.conn, self.clinic, admin["id"], vid, bed, now=self.now() - datetime.timedelta(minutes=110))
        N.record_fluid(self.conn, self.clinic, self.user(), 1, "in", "oral", 700, now=self.now())
        self.conn.commit()
        page = self.page(self.login("asst"), "/nursing")
        self.assertIn("Fluids today", page)
        self.assertIn("balance 700 ml", page)

    def test_another_clinics_entry_is_not_found(self):
        self.arrive()
        fid = N.record_fluid(self.conn, self.clinic, self.user(), 1, "in", "oral", 200, now=self.now())
        self.conn.commit()
        self.conn.execute("UPDATE nursing_fluids SET clinic_id = 2 WHERE id = ?", (fid,))
        self.conn.commit()
        r = self.login("asst").post(f"/nursing/fluid/{fid}/strike", data={"reason": "duplicate", "_csrf": "x"})
        self.assertIn(r.status_code, (400, 403, 404))
