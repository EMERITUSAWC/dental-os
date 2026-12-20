"""v0.171: the falls assessment form shows the stay's latest 4AT delirium screen and offers the delirium part ticked when the screen is newer
than the last falls assessment. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import delirium as DE, falls as FA, visits as V

CLEAR = ("normal", "none", "seven_plus", "no")


class Link(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1950-01-01' WHERE id IN (1, 2)")
        self.conn.commit()

    def test_for_visit(self):
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=mins(0))
        other = V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=mins(0))
        self.conn.commit()
        a = self.user("asst")
        self.assertIsNone(FA.for_visit(self.conn, 1, vid)["delirium"])
        DE.screen(self.conn, self.clinic, a, other, *CLEAR, at=stamp(mins(5)), now=mins(5))
        s1 = DE.screen(self.conn, self.clinic, a, vid, "normal", "one", "seven_plus", "no", at=stamp(mins(10)), now=mins(10))
        self.conn.commit()
        d = FA.for_visit(self.conn, 1, vid)["delirium"]
        self.assertEqual((d["id"], d["total"], d["newer"]), (s1, 1, True))
        FA.assess(self.conn, self.clinic, a, vid, ["delirium"], at=stamp(mins(20)), now=mins(20))
        self.conn.commit()
        self.assertFalse(FA.for_visit(self.conn, 1, vid)["delirium"]["newer"])
        s2 = DE.screen(self.conn, self.clinic, a, vid, *CLEAR, at=stamp(mins(30)), now=mins(30))
        self.conn.commit()
        d = FA.for_visit(self.conn, 1, vid)["delirium"]
        self.assertEqual((d["id"], d["total"], d["newer"]), (s2, 0, True))
        self.assertIsNone(FA.for_visit(self.conn, 2, vid)["delirium"])

    def test_page(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        self.conn.commit()
        asst = self.login("asst")
        page = self.page(asst, f"/falls/visit/{vid}")
        self.assertIn('name="delirium" value="1">', page)
        self.assertNotIn("/delirium/visit/", page)
        DE.screen(self.conn, self.clinic, self.user("asst"), vid, "normal", "one", "fewer", "no", now=now)
        self.conn.commit()
        page = self.page(asst, f"/falls/visit/{vid}")
        self.assertIn('name="delirium" value="1" checked>', page)
        self.assertIn(f"/delirium/visit/{vid}", page)
        self.assertIn("4AT 2 on", page)
        self.assertIn('name="vision" value="1">', page)
