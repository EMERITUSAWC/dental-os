"""v0.222: beds marked clean between patients. A manager can require a bed that is let go (a move, a released bed or a visit that ends) to
be marked clean before it is given again. Off by default, so nothing changes until it is turned on. Turning it off marks waiting beds
clean. All data here is made up."""
from tests.test_v81 import Service, NOW
from dental_os.services import bedclean as BCL, visits as V, wards as W


def _ready(self):
    Service.setUp(self)
    self.wid = self.ward("Ward A")
    self.b1, self.b2, self.b3 = (self.bed(self.wid, x) for x in ("B1", "B2", "B3"))
    self.conn.commit()


class Cleaning(Service):
    setUp = _ready

    def user(self, name):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def on(self, value=True, user="mgr"):
        BCL.set_on(self.conn, self.clinic, self.user(user), value, now=NOW)
        self.conn.commit()

    def dirty(self):
        return sorted(r[0] for r in self.conn.execute("SELECT id FROM beds WHERE needs_cleaning = 1"))

    def test_off_by_default_nothing_changes(self):
        self.assertFalse(BCL.is_on(self.conn, 1))
        vid = self.stay()
        self.assign(vid, self.b1)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW)
        self.assertEqual(self.dirty(), [])
        self.assertEqual(self.count("bed_cleanings"), 0)
        self.assertEqual(self.assign(self.stay(pid=2), self.b1) > 0, True)

    def test_each_way_of_letting_a_bed_go_waits_for_cleaning(self):
        self.on()
        third = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Esi', 'Demo', '+233200000000')").lastrowid
        a, b, c = self.stay(pid=1), self.stay(pid=2), self.stay(pid=third, kind="emergency")
        self.assign(a, self.b1)
        self.assign(b, self.b2)
        self.assign(c, self.b3)
        W.release(self.conn, self.clinic, 1, b, now=NOW)                                                 # released
        self.assertEqual(self.dirty(), [self.b2])
        V.finish(self.conn, self.clinic, 1, a, "home", now=NOW)                                          # went home
        self.assertEqual(self.dirty(), [self.b1, self.b2])
        V.admit_from_emergency(self.conn, self.clinic, 1, c, now=NOW)                                     # the emergency bay is let go
        self.assertEqual(self.dirty(), [self.b1, self.b2, self.b3])
        rows = self.conn.execute("SELECT bed_id, freed_at, cleaned_at FROM bed_cleanings ORDER BY bed_id").fetchall()
        self.assertEqual([(r[0], r[2]) for r in rows], [(self.b1, None), (self.b2, None), (self.b3, None)])
        self.assertEqual({r[1] for r in rows}, {"2026-12-08 10:00"})

    def test_a_move_lets_the_old_bed_go_and_a_waiting_bed_cannot_be_given(self):
        self.on()
        vid = self.stay()
        self.assign(vid, self.b1)
        W.move(self.conn, self.clinic, 1, vid, self.b2, now=NOW)
        self.assertEqual(self.dirty(), [self.b1])
        other = self.stay(pid=2)
        self.assertIn("waiting to be cleaned", self.refused("bed_stays", self.assign, other, self.b1))
        self.assertIn("waiting to be cleaned", self.refused("bed_stays", W.move, self.conn, self.clinic, 1, vid, self.b1, now=NOW))
        board = W.board(self.conn, self.clinic, now=NOW)
        ward = board["wards"][0]
        self.assertEqual((ward["occupied"], ward["free"], ward["cleaning"], ward["total"]), (1, 1, 1, 3))
        self.assertEqual([b["id"] for b in board["free_beds"]], [self.b3])
        self.assertEqual([b["cleaning"] for b in ward["beds"]], [True, False, False])
        self.assertTrue(board["cleaning_step"])

    def test_marking_clean(self):
        self.on()
        vid = self.stay()
        self.assign(vid, self.b1)
        W.release(self.conn, self.clinic, 1, vid, now=NOW)
        self.conn.commit()
        for user, bed in (("desk", self.b1), ("dent", self.b2), ("dent", None), ("dent", True), ("dent", 99999)):
            with self.assertRaises(BCL.CleaningError):
                BCL.clean(self.conn, self.clinic, self.user(user), bed, now=NOW)
            self.conn.rollback()
        with self.assertRaises(BCL.CleaningError):
            BCL.clean(self.conn, self.other, self.user("dent"), self.b1, now=NOW)                         # another clinic's view
        self.conn.rollback()
        later = NOW.replace(hour=11, minute=15)
        BCL.clean(self.conn, self.clinic, self.user("dent"), self.b1, now=later)
        self.conn.commit()
        self.assertEqual(self.dirty(), [])
        row = self.conn.execute("SELECT * FROM bed_cleanings").fetchone()
        self.assertEqual((row["freed_at"], row["cleaned_at"], row["cleaned_by"]), ("2026-12-08 10:00", "2026-12-08 11:15", self.user("dent")["id"]))
        with self.assertRaises(BCL.CleaningError):
            BCL.clean(self.conn, self.clinic, self.user("dent"), self.b1, now=later)                     # not twice
        self.conn.rollback()
        self.assertTrue(self.assign(self.stay(pid=2), self.b1))
        acts = [r[0] for r in self.conn.execute("SELECT action FROM audit_log WHERE action LIKE 'bed.clean%' ORDER BY id")]
        self.assertEqual(acts, ["bed.cleaning_step", "bed.cleaned"])

    def test_an_earlier_time_never_goes_before_the_bed_was_let_go(self):
        self.on()
        vid = self.stay()
        self.assign(vid, self.b1)
        W.release(self.conn, self.clinic, 1, vid, now=NOW)
        BCL.clean(self.conn, self.clinic, self.user("dent"), self.b1, now=NOW.replace(hour=9))
        self.assertEqual(self.conn.execute("SELECT cleaned_at FROM bed_cleanings").fetchone()[0], "2026-12-08 10:00")

    def test_the_setting(self):
        for user in ("dent", "desk"):
            with self.assertRaises(BCL.CleaningError):
                BCL.set_on(self.conn, self.clinic, self.user(user), True)
            self.conn.rollback()
        with self.assertRaises(BCL.CleaningError):
            BCL.set_on(self.conn, self.clinic, self.user("mgr"), "on")
        self.conn.rollback()
        self.on()
        self.assertTrue(BCL.is_on(self.conn, 1))
        self.assertFalse(BCL.is_on(self.conn, 2))
        vid = self.stay()
        self.assign(vid, self.b1)
        W.release(self.conn, self.clinic, 1, vid, now=NOW)
        self.conn.commit()
        self.on(False)                                                                                   # off: waiting beds are marked clean
        self.assertEqual(self.dirty(), [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM bed_cleanings WHERE cleaned_at IS NULL").fetchone()[0], 0)
        self.on()
        self.assertTrue(BCL.is_on(self.conn, 1))
        self.assertEqual(self.count("bed_settings"), 1)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'bed.cleaning_step' ORDER BY id")],
                         ["on", "off", "on"])


class Pages(Service):
    setUp = _ready
    user = Cleaning.user

    def test_the_board_and_the_setup(self):
        mgr, dent = self.login("mgr"), self.login("dent")
        self.assertIn("Cleaning between patients", self.page(mgr, "/wards/setup"))
        self.assertEqual(self.post(dent, "/wards/setup/cleaning", {"cleaning_step": "on"}).status_code, 403)
        r = self.post(mgr, "/wards/setup/cleaning", {"cleaning_step": "on"}, follow_redirects=True)
        self.assertIn("Beds must now be marked clean before they are given again.", r.get_data(as_text=True))
        self.assertTrue(BCL.is_on(self.conn, 1))
        vid = self.stay()
        self.assign(vid, self.b1)
        W.release(self.conn, self.clinic, 1, vid, now=NOW)
        self.conn.commit()
        page = self.page(dent, "/wards")
        self.assertIn("Waiting to be cleaned", page)
        self.assertIn(f"/wards/beds/{self.b1}/clean", page)
        self.assertIn("1 waiting to be cleaned", page)
        self.assertEqual(self.post(self.login("desk"), f"/wards/beds/{self.b1}/clean").status_code, 403)
        r = self.post(dent, f"/wards/beds/{self.b1}/clean", follow_redirects=True)
        self.assertIn("The bed is marked clean.", r.get_data(as_text=True))
        r = self.post(dent, f"/wards/beds/{self.b1}/clean", follow_redirects=True)
        self.assertIn("That bed is not waiting to be cleaned.", r.get_data(as_text=True))
        r = self.post(mgr, "/wards/setup/cleaning", {}, follow_redirects=True)
        self.assertIn("Beds no longer need to be marked clean.", r.get_data(as_text=True))
        self.assertFalse(BCL.is_on(self.conn, 1))
