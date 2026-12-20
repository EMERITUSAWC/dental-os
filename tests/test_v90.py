"""0.89: the Pharmacy link in the top bar shows a number when something needs doing: expired stock, medicines at their reorder
level, and open recalls. It counts only medicines linked to stock, and it is cheap enough to compute on every page."""
import re
from datetime import date
from unittest import mock

from dental_os.services import pharm as PH, pharmrecall as RC, stock as ST

from tests.test_v04 import PW
from tests.test_v85 import Shelf


class Counts(Shelf):
    def test_a_well_stocked_shelf_has_nothing_to_show(self):
        self.assertEqual(PH.alerts(self.conn, self.clinic()), {"expired": 0, "low": 0, "recalls": 0, "total": 0})

    def test_a_medicine_at_or_below_its_reorder_level_counts_once(self):
        self.give(20)                                    # 60 - 20 = 40, exactly the level of 40
        self.assertEqual(PH.alerts(self.conn, self.clinic())["low"], 1)
        self.give(5)
        self.assertEqual(PH.alerts(self.conn, self.clinic())["low"], 1)

    def at(self, day):
        """Receiving stock that has already expired is refused, so move the clock instead."""
        return mock.patch.object(ST, "_today", return_value=date.fromisoformat(day))

    def test_expired_stock_counts_the_medicine_not_each_lot(self):
        with self.at("2028-01-01"):                      # both lots (June and December 2027) are past their dates
            self.assertEqual(PH.alerts(self.conn, self.clinic())["expired"], 1)
        with self.at("2027-08-01"):                      # only lot A is
            self.assertEqual(PH.alerts(self.conn, self.clinic())["expired"], 1)
        with self.at("2027-01-01"):
            self.assertEqual(PH.alerts(self.conn, self.clinic())["expired"], 0)

    def test_open_recalls_count_and_closed_ones_do_not(self):
        rid = RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "LOT-A", "Supplier notice: wrong strength")
        self.assertEqual(PH.alerts(self.conn, self.clinic())["recalls"], 1)
        RC.close(self.conn, self.clinic(), self.mgr, rid, "All returned")
        self.assertEqual(PH.alerts(self.conn, self.clinic())["recalls"], 0)

    def test_total_is_the_sum_and_unlinked_stock_is_ignored(self):
        plain = ST.save_item(self.conn, self.clinic(), 1, None, "Gauze", None, "each", "General", None, 50, 0, 5, None)
        ST.move(self.conn, self.clinic(), 1, plain, "receive", 1, moved_on="2026-01-01", expires_on="2027-07-01")   # low and expired, but not a medicine
        self.give(25)
        RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "LOT-B", "Supplier notice: wrong strength")
        self.conn.commit()
        with self.at("2027-08-01"):
            a = PH.alerts(self.conn, self.clinic())
        self.assertEqual((a["low"], a["expired"], a["recalls"], a["total"]), (1, 1, 1, 3))

    def test_another_clinics_stock_is_not_counted(self):
        self.assertEqual(PH.alerts(self.conn, {**self.clinic(), "id": 2})["total"], 0)

    def test_it_agrees_with_the_pharmacy_pages_own_figures(self):
        self.give(25)
        RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "LOT-B", "Supplier notice: wrong strength")
        att = PH.attention(self.conn, self.clinic())
        a = PH.alerts(self.conn, self.clinic())
        self.assertEqual((a["low"], a["recalls"]), (att["low"], att["recalls"]))


class NavBadge(Shelf):
    def page(self, user):
        c = self.login(user)
        return c.get("/").get_data(as_text=True)

    def badge(self, html):
        m = re.search(r'href="/pharmacy"[^>]*>\s*Pharmacy(?:\s*<span class="badge">(\d+)</span>)?', html)
        self.assertIsNotNone(m, "the Pharmacy link should be on the page")
        return m.group(1)

    def test_no_badge_when_nothing_needs_doing(self):
        self.assertIsNone(self.badge(self.page("mgr")))

    def test_the_badge_shows_the_total_to_clinical_staff_and_managers(self):
        self.give(25)
        RC.open_recall(self.conn, self.clinic(), self.mgr, self.item, "LOT-B", "Supplier notice: wrong strength")
        self.conn.commit()
        for who in ("mgr", "dent", "asst"):
            self.assertEqual(self.badge(self.page(who)), "2", who)

    def test_front_desk_sees_no_pharmacy_link_at_all(self):
        self.give(25)
        self.conn.commit()
        self.assertNotIn('href="/pharmacy"', self.page("desk"))

    def test_the_other_clinic_sees_nothing(self):
        self.give(25)
        self.conn.commit()
        self.assertIsNone(self.badge(self.page("mgr2")))
