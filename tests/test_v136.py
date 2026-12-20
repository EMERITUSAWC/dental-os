"""v0.136: readings at emergency triage. The emergency board shows the latest NEWS2 score from the nursing readings of the visit, marks an adult
waiting with no readings, and marks a high score with triage level 3 to 5; the waiting time report counts arrivals with readings and the time to the
first set. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import emergency as E, nursing as N


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1985-03-03' WHERE id = 2")

    def obs(self, pid, at, high=False, **kw):
        a = (26, 91, 90, 135, "alert", "39.5") if high else (16, 97, 120, 70, "alert", "37.0")
        return N.record_observation(self.conn, self.clinic, self.user(), pid, *a, at=stamp(mins(at)), now=mins(at + 1), **kw)

    def board(self, at=60):
        return E.board(self.conn, self.clinic, now=mins(at))


class Board(Svc):
    def test_the_latest_reading_shows_and_struck_ones_do_not(self):
        v = self.reg(pid=1, level=3, at=0)
        self.obs(1, 5)
        h = self.obs(1, 20, high=True)
        r = self.board()["waiting"][0]
        self.assertEqual((r["news"]["news_level"], r["news"]["taken_at"], r["news_check"], r["no_readings"]), ("high", stamp(mins(20)), True, False))
        N.strike_observation(self.conn, self.clinic, self.user(), h, "wrong_value", now=mins(30))
        r = self.board()["waiting"][0]
        self.assertEqual((r["news"]["news_score"], r["news"]["news_level"], r["news_check"]), (0, "low", False))
        self.assertEqual(r["id"], v)

    def test_marks_and_counts(self):
        a = self.reg(pid=1, level=4, at=0)
        b = self.reg(pid=2, level=2, at=5)
        self.obs(2, 10, high=True)                                    # high score at level 2: no check
        out = self.board()
        rows = {r["id"]: r for r in out["waiting"]}
        self.assertEqual((rows[a]["no_readings"], rows[a]["news"], rows[b]["news_check"]), (True, None, False))
        self.assertEqual((out["no_readings_count"], out["check_count"]), (1, 0))
        self.obs(1, 15, high=True)
        out = self.board()
        self.assertEqual((out["no_readings_count"], out["check_count"]), (0, 1))
        self.see(a, at=20)
        out = self.board()
        self.assertEqual(([r["id"] for r in out["seen"]], out["check_count"]), ([a], 1))     # seen people still count for the check
        self.assertEqual(out["seen"][0]["news_check"], True)

    def test_levels_three_to_five_are_checked(self):
        for pid, level, check in ((1, 3, True), (2, 5, True)):
            self.reg(pid=pid, level=level, at=0)
            self.obs(pid, 5, high=True)
        self.assertEqual(sorted(r["news_check"] for r in self.board()["waiting"]), [True, True])

    def test_children_get_no_mark(self):
        self.conn.execute("UPDATE patients SET dob = '2020-01-01' WHERE id = 2")
        self.reg(pid=2, level=3, at=0)
        r = self.board()["waiting"][0]
        self.assertEqual((r["adult"], r["no_readings"], r["news"]), (False, False, None))
        self.assertEqual(self.board()["no_readings_count"], 0)


class Report(Svc):
    def test_readings_in_the_report(self):
        a = self.reg(pid=1, level=3, at=0)
        self.obs(1, 12)
        self.obs(1, 40)
        self.leave(a, at=60)
        b = self.reg(pid=2, level=3, at=100)
        x = self.obs(2, 130)
        N.strike_observation(self.conn, self.clinic, self.user(), x, "duplicate", now=mins(135))
        self.obs(2, 140)
        self.leave(b, at=200)
        d = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Yaw','Boateng','+233201112229')").lastrowid
        self.reg(pid=d, level=4, at=210)
        r = E.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")
        self.assertEqual((r["arrivals"], r["with_readings"], r["with_readings_pct"], r["to_first_reading_median"]), (3, 2, 66.7, 26))
        e = E.report(self.conn, self.clinic, "2026-12-01", "2026-12-01")
        self.assertEqual((e["with_readings"], e["with_readings_pct"], e["to_first_reading_median"]), (0, None, None))


class Pages(Svc):
    def test_the_board_shows_the_score(self):
        from tests.test_v86 import Pages as P86
        now = P86.now(self)
        vid = E.register(self.conn, self.clinic, self.user("dent"), 1, 4, "walk_in", "Fever", now=now)
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/ed")
        for word in ("No readings yet", "Record readings", "/nursing/patient/1", "Early warning score"):
            self.assertIn(word, page)
        N.record_observation(self.conn, self.clinic, self.user(), 1, 26, 91, 90, 135, "alert", "39.5", at=now.strftime("%Y-%m-%d %H:%M"), now=now)
        self.conn.commit()
        page = self.page(dent, "/ed")
        for word in ("Check the triage level", "High score, check the triage level"):
            self.assertIn(word, page)
        self.assertIn("Arrivals with at least one set of readings", self.page(dent, "/ed/report"))
        del vid


class Edges(Svc):
    def test_a_medium_score_is_not_checked(self):
        self.reg(pid=1, level=4, at=0)
        o = N.record_observation(self.conn, self.clinic, self.user(), 1, 22, 95, 105, 95, "alert", "37.0", at=stamp(mins(5)), now=mins(6))
        r = self.board()["waiting"][0]
        self.assertEqual((r["news"]["news_level"], r["news_check"]), ("medium", False))
        del o

    def test_only_those_waiting_count_as_no_readings(self):
        a = self.reg(pid=1, level=3, at=0)
        self.see(a, at=10)
        out = self.board()
        self.assertEqual((out["seen"][0]["no_readings"], out["no_readings_count"]), (True, 0))
