"""v0.204: the hospital at a glance. One page with the numbers from the boards already kept (beds, the emergency department, theatre today,
people going home, critical lab results, medicines reconciliation, antibiotic reviews and isolation), each linked to its own page. It stores
nothing and adds no rule: the numbers are counted from what each board returns. All data here is made up."""
import datetime
from unittest import mock

from tests.test_v203 import Svc as Base, at
from dental_os.services import hospitalnow as HN, medrec as MR, visits as V, wards as W


def fake_boards():
    return {
        "W.board": {"wards": [{"active": 1, "total": 4, "occupied": 3, "free": 1}, {"active": 1, "total": 2, "occupied": 0, "free": 2},
                              {"active": 0, "total": 5, "occupied": 1, "free": 4}], "waiting": [{}, {}], "free_beds": [], "others": []},
        "ED.board": {"total": 7, "waiting_count": 4, "over_count": 2, "over_4h_count": 1},
        "TH.day": {"counts": {"total": 5, "booked": 2, "in_progress": 1, "done": 1, "cancelled": 1},
                   "theatres": [{"cases": [{"late": True}, {"late": False}]}, {"cases": [{"late": True}]}, {"cases": []}]},
        "DP.board": [{"when": "today", "ready_at": None}, {"when": "today", "ready_at": "2026-12-12 08:00"}, {"when": "passed", "ready_at": None},
                     {"when": "later", "ready_at": "2026-12-12 09:00"}, {"when": "none", "ready_at": None}],
        "LC.open_list": [{"overdue": True}, {"overdue": False}, {"overdue": True}],
        "MR.board": [{"due": True, "state": "none"}, {"due": False, "state": "open"}, {"due": False, "state": "done"}],
        "AR.board": [{"due": True}, {"due": False}],
        "INF.board": [{"suitable": False}, {"suitable": True}, {"suitable": False}],
    }


class Summary(Base):
    def test_each_number_comes_from_its_board(self):
        fakes = fake_boards()
        with mock.patch.object(HN.W, "board", return_value=fakes["W.board"]), mock.patch.object(HN.ED, "board", return_value=fakes["ED.board"]), \
                mock.patch.object(HN.TH, "day", return_value=fakes["TH.day"]), mock.patch.object(HN.DP, "board", return_value=fakes["DP.board"]), \
                mock.patch.object(HN.LC, "open_list", return_value=fakes["LC.open_list"]), \
                mock.patch.object(HN.MR, "board", return_value=fakes["MR.board"]), mock.patch.object(HN.AR, "board", return_value=fakes["AR.board"]), \
                mock.patch.object(HN.INF, "board", return_value=fakes["INF.board"]):
            s = HN.summary(self.conn, self.clinic, now=at(12, 10, 30))
            self.assertEqual(HN.W.board.call_args.kwargs["now"], at(12, 10, 30))
        self.assertEqual(s["beds"], {"total": 6, "occupied": 3, "free": 3, "waiting": 2})          # a ward not in use is left out
        self.assertEqual(s["ed"], {"here": 7, "waiting": 4, "over_target": 2, "over_4h": 1})
        self.assertEqual(s["theatre"], {"total": 5, "booked": 2, "in_progress": 1, "done": 1, "cancelled": 1, "late": 2})
        self.assertEqual(s["going"], {"today": 2, "passed": 1, "ready": 2})
        self.assertEqual(s["lab"], {"open": 3, "late": 2})
        self.assertEqual(s["medrec"], {"inpatients": 3, "due": 1, "not_done": 2})
        self.assertEqual(s["abx"], {"on_round": 2, "due": 1})
        self.assertEqual(s["isolation"], {"people": 3, "unsuited": 2})

    def test_from_the_real_boards(self):
        s = HN.summary(self.conn, self.clinic, now=at(8, 10))
        self.assertEqual(s["beds"], {"total": 6, "occupied": 0, "free": 6, "waiting": 0})          # every bed in use now, the day unit too
        self.assertEqual((s["ed"]["here"], s["theatre"]["total"], s["going"]["today"], s["lab"]["open"], s["medrec"]["inpatients"],
                          s["abx"]["on_round"], s["isolation"]["people"]), (0, 0, 0, 0, 0, 0, 0))
        v1 = self.stay(1, at(8, 8), self.a1)
        V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=at(8, 9))                         # here, with no bed yet
        self.conn.commit()
        MR.set_hours(self.conn, self.clinic, self.user("mgr"), "1", now=at(8, 9))
        self.conn.commit()
        s = HN.summary(self.conn, self.clinic, now=at(8, 10))
        self.assertEqual(s["beds"], {"total": 6, "occupied": 1, "free": 5, "waiting": 1})
        self.assertEqual(s["medrec"], {"inpatients": 2, "due": 2, "not_done": 2})
        r = MR.start(self.conn, self.clinic, self.user("asst"), v1, now=at(8, 10))
        MR.set_sources(self.conn, self.clinic, self.user("asst"), r, ["person"])
        MR.finish(self.conn, self.clinic, self.user("asst"), r, no_medicines=True, now=at(8, 10))
        self.conn.commit()
        self.assertEqual(HN.summary(self.conn, self.clinic, now=at(8, 10))["medrec"], {"inpatients": 2, "due": 1, "not_done": 1})
        self.assertEqual(HN.summary(self.conn, self.other, now=at(8, 10))["beds"]["occupied"], 0)
        MR.set_hours(self.conn, self.clinic, self.user("mgr"), "168", now=at(8, 9))      # due a week after admission: not yet on the 8th
        self.conn.commit()
        self.assertEqual(HN.summary(self.conn, self.clinic, now=at(8, 10))["medrec"]["due"], 0)
        self.assertEqual(HN.summary(self.conn, self.clinic, now=at(15, 9))["medrec"]["due"], 1)


class Pages(Base):
    def test_the_page(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = now.replace(hour=0, minute=0)
        v = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=start)
        W.assign(self.conn, self.clinic, 1, v, self.a1, now=start)
        self.conn.commit()
        asst, desk = self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/hospital/now").status_code, 200)
        page = self.page(asst, "/hospital/now")
        self.assertIn("1 of 6 beds taken, 5 free.", page)
        self.assertIn("0 here, 0 waiting to be seen.", page)
        self.assertIn("0 cases: 0 booked, 0 in theatre, 0 done, 0 cancelled.", page)
        self.assertIn("1 of 1 inpatients without a finished list.", page)
        self.assertNotIn("lists due", page)
        for href in ("/wards", "/wards/occupancy", "/ed", "/theatre", "/discharges", "/labtests/critical", "/ward-medicines/reconciliation",
                     "/stewardship/ward", "/infection"):
            self.assertIn(f'href="{href}"', page)
        V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=start)
        self.conn.commit()
        self.assertIn("1 inpatients waiting for a bed", self.page(asst, "/hospital/now"))
        self.assertIn('href="/hospital/now"', self.page(asst, "/wards"))
