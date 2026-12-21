"""v0.215: maternity and children's readings on the hospital at a glance: women in labour and those with an alert (0.143), women with a maternity
early warning score to act on in the last 24 hours and those whose prompt is to contact a clinician (0.141), and children here with readings
and those still needing a response (0.191). Each number is counted from its own board. All data here is made up."""
from unittest import mock

from tests.test_v141 import Svc as MewsBase
from tests.test_v115 import day
from tests.test_v204 import Svc as WardBase
from dental_os.services import hospitalnow as HN


class Counts(WardBase):
    def test_each_number_comes_from_its_board(self):
        labour = [{"attention": True}, {"attention": False}, {"attention": True}]
        mews = {"rows": [{"prompts": {"contact": "clinician"}}, {"prompts": {"contact": "midwife"}}], "since": ""}
        kids = [{"needs_response": True}, {"needs_response": False}, {"needs_response": False}, {"needs_response": True}]
        with mock.patch.object(HN.LB, "board", return_value=labour) as lb, mock.patch.object(HN.MEWS, "watch", return_value=mews) as mw, \
                mock.patch.object(HN.CO, "board", return_value=kids) as co:
            s = HN.summary(self.conn, self.clinic)
        self.assertEqual(s["maternity"], {"labour": 3, "labour_attention": 2, "mews": 2, "mews_clinician": 1})
        self.assertEqual(s["children"], {"here": 4, "needs_response": 2})
        for m in (lb, mw, co):
            self.assertEqual(m.call_args.args[1]["id"], self.clinic["id"])
            self.assertIsNotNone(m.call_args.kwargs["now"])

    def test_none(self):
        s = HN.summary(self.conn, self.clinic)
        self.assertEqual(s["maternity"], {"labour": 0, "labour_attention": 0, "mews": 0, "mews_clinician": 0})
        self.assertEqual(s["children"], {"here": 0, "needs_response": 0})


class Mews(MewsBase):
    def test_a_real_score(self):
        self.book(weeks=30)
        self.reading(resp_rate=26)                                                                  # 2 points: contact a clinician
        s = HN.summary(self.conn, self.clinic, now=day())
        self.assertEqual((s["maternity"]["mews"], s["maternity"]["mews_clinician"]), (1, 1))
        self.assertEqual(HN.summary(self.conn, self.other, now=day())["maternity"]["mews"], 0)


class Page(WardBase):
    def test_the_cards(self):
        asst = self.login("asst")
        with mock.patch.object(HN.LB, "board", return_value=[{"attention": True}]), \
                mock.patch.object(HN.MEWS, "watch", return_value={"rows": [{"prompts": {"contact": "clinician"}}], "since": ""}), \
                mock.patch.object(HN.CO, "board", return_value=[{"needs_response": True}, {"needs_response": False}]):
            page = asst.get("/hospital/now").get_data(as_text=True)
        for words in ("1 women in labour.", "1 with an alert", "1 women with a maternity score to act on.", "1 to see a clinician",
                      "2 children here with readings.", "1 need a response", 'href="/antenatal/labour"', 'href="/antenatal/mews"',
                      'href="/children/readings"'):
            self.assertIn(words, page)
        page = asst.get("/hospital/now").get_data(as_text=True)
        self.assertIn("0 women in labour.", page)
        self.assertNotIn("with an alert", page)
        self.assertNotIn("to see a clinician", page)
        self.assertNotIn("need a response", page)
