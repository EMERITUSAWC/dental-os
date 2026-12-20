"""0.90: pharmacy stock counts: count the shelf, record the differences, a different person applies them, and nothing is rewritten."""
import sqlite3

from dental_os.services import pharm as PH, pharmcount as PCT, prescriptions as RX, stock as ST

from tests.test_v85 import Shelf


class Base(Shelf):
    def start(self, user=None):
        cid = PCT.start(self.conn, self.clinic(), user or self.asst)
        self.conn.commit()
        return cid

    def level(self):
        return ST.level(self.conn, 1, self.item)

    def count_line(self, cid, counted, user=None, note=None):
        PCT.record(self.conn, self.clinic(), user or self.asst, cid, self.item, counted, note)
        self.conn.commit()


class Counting(Base):
    def test_a_count_lists_linked_medicines_and_only_one_can_be_open(self):
        cid = self.start()
        self.assertEqual([l["item_id"] for l in PCT.lines(self.conn, 1, cid)], [self.item])
        with self.assertRaises(PCT.CountError):
            PCT.start(self.conn, self.clinic(), self.asst)

    def test_nothing_to_count_when_no_medicine_is_linked(self):
        self.conn.execute("DELETE FROM pharm_links")
        with self.assertRaises(PCT.CountError):
            PCT.start(self.conn, self.clinic(), self.asst)

    def test_controlled_drugs_are_left_to_their_own_register(self):
        drug = RX.save_drug(self.conn, self.clinic(), 1, None, "Morphine", "10 mg", "tablet", "1 tablet", 3, "10 tablets", "other", True, None)
        item = ST.save_item(self.conn, self.clinic(), 1, None, "Morphine stock", "MOR", "tablets", "Medicines", None, 5, 0, 10, None)
        PH.link(self.conn, self.clinic(), 1, drug, item)
        self.conn.commit()
        cid = self.start()
        self.assertEqual([l["item_id"] for l in PCT.lines(self.conn, 1, cid)], [self.item])

    def test_a_line_keeps_what_the_record_said_when_it_was_counted_and_the_stock_does_not_move(self):
        cid = self.start()
        self.count_line(cid, 55)
        (l,) = PCT.lines(self.conn, 1, cid)
        self.assertEqual((l["expected"], l["counted"], l["variance"]), (60, 55, -5))
        self.give(10)                                     # dispensing afterwards does not rewrite the count line
        self.conn.commit()
        (l,) = PCT.lines(self.conn, 1, cid)
        self.assertEqual((l["expected"], l["variance"]), (60, -5))
        self.assertEqual(self.level(), 50)

    def test_counting_again_replaces_the_earlier_number_while_open(self):
        cid = self.start()
        self.count_line(cid, 55)
        self.count_line(cid, 60)
        (l,) = PCT.lines(self.conn, 1, cid)
        self.assertEqual(l["variance"], 0)

    def test_bad_numbers_and_strangers_are_refused(self):
        cid = self.start()
        for bad in (-1, 1.5, "7", None, True):
            with self.assertRaises(PCT.CountError):
                PCT.record(self.conn, self.clinic(), self.asst, cid, self.item, bad)
        with self.assertRaises(PCT.CountError):
            PCT.record(self.conn, self.clinic(), self.asst, cid, 9999, 5)
        with self.assertRaises(LookupError):
            PCT.record(self.conn, self.clinic(), self.asst, 9999, self.item, 5)
        with self.assertRaises(LookupError):
            PCT.record(self.conn, {**self.clinic(), "id": 2}, self.asst, cid, self.item, 5)


class Applying(Base):
    def test_a_manager_who_did_not_count_it_applies_the_difference_as_one_correction(self):
        cid = self.start()
        self.count_line(cid, 55, note="Box damaged")
        self.assertEqual(self.level(), 60)               # untouched while open
        self.assertEqual(PCT.apply(self.conn, self.clinic(), self.mgr, cid), 1)
        self.conn.commit()
        self.assertEqual(self.level(), 55)
        move = self.conn.execute("SELECT * FROM stock_moves WHERE item_id = ? ORDER BY id DESC LIMIT 1", (self.item,)).fetchone()
        self.assertEqual((move["kind"], move["qty"]), ("adjust", -5))
        self.assertIn(f"Stock count {cid}", move["note"])
        self.assertIn("Box damaged", move["note"])
        self.assertEqual(PCT.get(self.conn, 1, cid)["status"], "applied")

    def test_the_difference_is_relative_so_dispensing_since_the_count_is_kept(self):
        cid = self.start()
        self.count_line(cid, 55)                        # 5 short
        self.give(10)
        self.conn.commit()
        PCT.apply(self.conn, self.clinic(), self.mgr, cid)
        self.assertEqual(self.level(), 45)              # 60 - 10 dispensed - 5 short, not 55

    def test_matching_lines_change_nothing(self):
        cid = self.start()
        self.count_line(cid, 60)
        before = self.conn.execute("SELECT COUNT(*) FROM stock_moves").fetchone()[0]
        self.assertEqual(PCT.apply(self.conn, self.clinic(), self.mgr, cid), 0)
        self.assertEqual(before, self.conn.execute("SELECT COUNT(*) FROM stock_moves").fetchone()[0])

    def test_a_manager_cannot_apply_a_difference_they_counted_themselves(self):
        cid = self.start()
        self.count_line(cid, 55, user=self.mgr)
        with self.assertRaises(PCT.CountError) as ctx:
            PCT.apply(self.conn, self.clinic(), self.mgr, cid)
        self.assertIn("Amoxicillin", str(ctx.exception))
        self.assertEqual(self.level(), 60)
        self.assertEqual(PCT.get(self.conn, 1, cid)["status"], "open")

    def test_a_manager_may_apply_when_their_own_count_matched(self):
        cid = self.start()
        self.count_line(cid, 60, user=self.mgr)
        self.assertEqual(PCT.apply(self.conn, self.clinic(), self.mgr, cid), 0)

    def test_only_a_manager_applies_or_cancels(self):
        cid = self.start()
        self.count_line(cid, 55)
        for fn in (PCT.apply, PCT.cancel):
            with self.assertRaises(PCT.CountError):
                fn(self.conn, self.clinic(), self.dent, cid)

    def test_nothing_counted_cannot_be_applied(self):
        cid = self.start()
        with self.assertRaises(PCT.CountError):
            PCT.apply(self.conn, self.clinic(), self.mgr, cid)

    def test_all_or_nothing_when_a_correction_would_take_stock_below_zero(self):
        cid = self.start()
        self.count_line(cid, 0)                         # all 60 gone
        self.give(10)
        self.conn.commit()
        with self.assertRaises(PCT.CountError):
            PCT.apply(self.conn, self.clinic(), self.mgr, cid)
        self.conn.rollback()
        self.assertEqual(self.level(), 50)
        self.assertEqual(PCT.get(self.conn, 1, cid)["status"], "open")

    def test_a_closed_count_cannot_be_applied_again_or_counted(self):
        cid = self.start()
        self.count_line(cid, 55)
        PCT.apply(self.conn, self.clinic(), self.mgr, cid)
        self.conn.commit()
        with self.assertRaises(PCT.CountError):
            PCT.apply(self.conn, self.clinic(), self.mgr, cid)
        with self.assertRaises(PCT.CountError):
            PCT.record(self.conn, self.clinic(), self.asst, cid, self.item, 1)
        self.assertEqual(self.level(), 55)

    def test_cancelling_changes_nothing_and_frees_the_way_for_a_new_count(self):
        cid = self.start()
        self.count_line(cid, 55)
        PCT.cancel(self.conn, self.clinic(), self.mgr, cid)
        self.conn.commit()
        self.assertEqual(self.level(), 60)
        self.assertIsNotNone(self.start())


class Locks(Base):
    def test_closed_counts_and_their_lines_cannot_be_changed_or_deleted_underneath(self):
        cid = self.start()
        self.count_line(cid, 55)
        PCT.apply(self.conn, self.clinic(), self.mgr, cid)
        self.conn.commit()
        for sql in ("UPDATE pharm_counts SET status = 'open'", "DELETE FROM pharm_counts", "UPDATE pharm_count_lines SET counted = 60",
                    "DELETE FROM pharm_count_lines", "UPDATE pharm_count_lines SET item_id = item_id + 1"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertEqual(self.conn.execute("SELECT counted FROM pharm_count_lines").fetchone()[0], 55)

    def test_an_open_count_cannot_be_deleted_or_have_its_lines_moved(self):
        cid = self.start()
        for sql in ("DELETE FROM pharm_counts", "DELETE FROM pharm_count_lines", "UPDATE pharm_count_lines SET count_id = count_id + 1"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()


class Web(Base):
    def hit(self, c, method, url, **data):
        if method == "GET":
            return c.get(url)
        data["_csrf"] = self.tok(c)
        return c.post(url, data=data)

    def test_signed_out_and_front_desk_are_kept_out(self):
        cid = self.start()
        self.assertEqual(self.app.test_client().get("/pharmacy/counts").status_code, 302)
        d = self.login("desk")
        for method, url in (("GET", "/pharmacy/counts"), ("POST", "/pharmacy/counts"), ("GET", f"/pharmacy/counts/{cid}"),
                            ("POST", f"/pharmacy/counts/{cid}/line"), ("POST", f"/pharmacy/counts/{cid}/apply")):
            self.assertEqual(self.hit(d, method, url).status_code, 403, url)

    def test_the_other_clinic_cannot_see_or_touch_a_count(self):
        cid = self.start()
        c = self.login("mgr2")
        self.assertEqual(self.hit(c, "GET", f"/pharmacy/counts/{cid}").status_code, 404)
        self.assertEqual(self.hit(c, "POST", f"/pharmacy/counts/{cid}/apply").status_code, 404)

    def test_the_full_flow_in_a_browser(self):
        a, m = self.login("asst"), self.login("mgr")
        r = self.hit(a, "POST", "/pharmacy/counts", note="Month end")
        self.assertEqual(r.status_code, 302)
        cid = int(r.headers["Location"].rstrip("/").split("/")[-1])
        page = a.get(f"/pharmacy/counts/{cid}").get_data(as_text=True)
        self.assertIn("Amoxicillin", page)
        self.assertNotIn("Apply the count", page)                                  # a assistant has no apply button
        self.hit(a, "POST", f"/pharmacy/counts/{cid}/line", item_id=self.item, counted=55, note="Box damaged")
        self.assertEqual(self.hit(a, "POST", f"/pharmacy/counts/{cid}/apply").status_code, 403)
        page = m.get(f"/pharmacy/counts/{cid}").get_data(as_text=True)
        self.assertIn("Apply the count", page)
        self.assertIn("-5", page)
        self.hit(m, "POST", f"/pharmacy/counts/{cid}/apply")
        self.assertEqual(self.level(), 55)
        self.assertIn("Applied", m.get("/pharmacy/counts").get_data(as_text=True))

    def test_a_bad_number_shows_a_message_and_changes_nothing(self):
        cid = self.start()
        a = self.login("asst")
        r = self.hit(a, "POST", f"/pharmacy/counts/{cid}/line", item_id=self.item, counted="-3")
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(PCT.lines(self.conn, 1, cid)[0]["counted"])
