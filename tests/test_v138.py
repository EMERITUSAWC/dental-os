"""v0.138: four-hour breaches in the emergency department. At the merge into main this step was folded into the other build's 0.130, which
already records a reason for a stay of more than four hours (ed_milestones) and counts the reasons in the report; that is tested in
tests.test_v130. What is kept here: the board marks anyone in the department for more than four hours, waiting or seen, and counts them.
All data here is made up."""
from tests.test_v137 import Svc as Base
from tests.test_v86 import mins
from dental_os.services import emergency as E


class Svc(Base):
    pass


class Board(Svc):
    def test_the_board_marks_over_four_hours(self):
        a = self.reg(pid=1, at=0)
        b = self.reg(pid=2, at=60)
        self.see(b, at=70)
        out = E.board(self.conn, self.clinic, now=mins(241))
        rows = {r["id"]: r for r in out["waiting"] + out["seen"]}
        self.assertEqual((rows[a]["over_4h"], rows[b]["over_4h"], out["over_4h_count"]), (True, False, 1))
        self.assertEqual(E.board(self.conn, self.clinic, now=mins(301))["over_4h_count"], 2)
        self.assertEqual(E.board(self.conn, self.clinic, now=mins(240))["over_4h_count"], 0)
