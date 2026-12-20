"""v0.153: blood groups and blood stock. A grouping per sample; the group is confirmed when two samples on different days agree; units in the fridge
with expiry; compatible units for a person, best choice first (Australian Red Cross Lifeblood component compatibility). All data here is made up."""
from tests.test_v142 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import bloodbank as BB, merge, privacy


class Svc(Base):
    def grp(self, pid=1, abo="A", rhd="pos", on=0, ref="", user="asst"):
        g = BB.add_grouping(self.conn, self.clinic, self.user(user), pid, abo, rhd, iso(on), ref, now=day())
        self.conn.commit()
        return g

    def unit(self, number, product="red_cells", abo="O", rhd="neg", expires=10, received=-1):
        u = BB.receive_unit(self.conn, self.clinic, self.user("asst"), number, product, abo, rhd, iso(expires), iso(received), now=day())
        self.conn.commit()
        return u

    def brefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM blood_groupings ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM blood_units ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(BB.BloodError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM blood_groupings ORDER BY id")] + [tuple(r) for r in self.conn.execute("SELECT * FROM blood_units ORDER BY id")], snap)
        return str(cm.exception)


class Compatibility(Svc):
    def test_tables(self):
        red = {r: [d for d in BB.ABO if BB.compatible("red_cells", d, "pos", r, "pos") is not None] for r in BB.ABO}
        self.assertEqual(red, {"O": ["O"], "A": ["O", "A"], "B": ["O", "B"], "AB": ["O", "A", "B", "AB"]})
        plasma = {r: [d for d in BB.ABO if BB.compatible("plasma", d, "pos", r, "neg") is not None] for r in BB.ABO}
        self.assertEqual(plasma, {"O": ["O", "A", "B", "AB"], "A": ["A", "AB"], "B": ["B", "AB"], "AB": ["AB"]})
        self.assertEqual(BB.ORDER["cryo"], BB.PLASMA)
        self.assertEqual({r: [d for d in BB.ABO if BB.compatible("whole_blood", d, "pos", r, "pos") is not None] for r in BB.ABO},
                         {g: [g] for g in BB.ABO})
        self.assertEqual([d for d in BB.ABO if BB.compatible("platelets", d, "neg", "B", "neg") is not None], list(BB.ABO))
        for product in ("red_cells", "whole_blood", "platelets"):
            self.assertIsNone(BB.compatible(product, "O", "pos", "O", "neg"), product)
            self.assertIsNotNone(BB.compatible(product, "O", "neg", "O", "pos"), product)
        self.assertIsNotNone(BB.compatible("plasma", "O", "pos", "O", "neg"))
        self.assertLess(BB.compatible("red_cells", "A", "pos", "A", "pos"), BB.compatible("red_cells", "A", "neg", "A", "pos"))
        self.assertLess(BB.compatible("red_cells", "A", "neg", "A", "pos"), BB.compatible("red_cells", "O", "pos", "A", "pos"))
        self.assertEqual(BB.compatible("plasma", "AB", "neg", "A", "pos"), BB.compatible("plasma", "AB", "pos", "A", "pos"))


class Groups(Svc):
    def test_group_states(self):
        self.assertEqual(BB.group_of(self.conn, 1, 1)["state"], "none")
        g1 = self.grp(on=-5, ref=" S-1 ")
        self.assertEqual(self.conn.execute("SELECT abo, rhd, sampled_on, sample_ref, recorded_by FROM blood_groupings WHERE id = ?", (g1,)).fetchone()[:],
                         ("A", "pos", iso(-5), "S-1", self.user("asst")["id"]))
        g = BB.group_of(self.conn, 1, 1)
        self.assertEqual((g["state"], g["abo"], g["rhd"]), ("one", "A", "pos"))
        self.grp(on=-5)                                                   # a second result from the same day is not a second sample
        self.assertEqual(BB.group_of(self.conn, 1, 1)["state"], "one")
        g3 = self.grp(on=0)
        self.assertEqual(BB.group_of(self.conn, 1, 1)["state"], "confirmed")
        g4 = self.grp(on=0, rhd="neg")
        g = BB.group_of(self.conn, 1, 1)
        self.assertEqual((g["state"], g["abo"], g["rhd"]), ("conflict", None, None))
        self.assertIn("two samples", self.brefused(BB.matching_units, 1, "red_cells"))
        self.assertIn("dentist or a manager", self.brefused(BB.strike_grouping, self.user("asst"), g4, "wrong_value"))
        self.assertIn("from the list", self.brefused(BB.strike_grouping, self.user(), g4, "x"))
        BB.strike_grouping(self.conn, self.clinic, self.user(), g4, "wrong_value", now=day())
        self.conn.commit()
        self.assertIn("not found", self.brefused(BB.strike_grouping, self.user(), g4, "duplicate"))
        g = BB.group_of(self.conn, 1, 1)
        self.assertEqual((g["state"], g["rows"][0]["id"], g["rows"][-1]["id"]), ("confirmed", g3, g4))
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_by FROM blood_groupings WHERE id = ?", (g4,)).fetchone()[:], ("wrong_value", self.user()["id"]))
        self.assertEqual(BB.group_of(self.conn, 2, 1)["state"], "none")
        self.assertTrue(g1)

    def test_grouping_rules(self):
        u = self.user("asst")
        for args, kw, words in (((u, 9999, "A", "pos"), {}, "person was not found"), ((u, 3, "A", "pos"), {}, "person was not found"),
                                ((u, 1, "C", "pos"), {}, "ABO group"), ((u, 1, ["A"], "pos"), {}, "ABO group"), ((u, 1, "A", "+"), {}, "RhD type"),
                                ((u, 1, "A", "pos", iso(1)), {}, "future"), ((u, 1, "A", "pos", "1990-04-30"), {}, "before the person was born"),
                                ((u, 1, "A", "pos", "today"), {}, "2026-12-31"), ((u, 1, "A", "pos", iso(0), "x" * 41), {}, "40 characters")):
            self.assertIn(words, self.brefused(BB.add_grouping, *args, **kw), args[1:])
        self.grp(pid=1, on=0)
        BB.add_grouping(self.conn, self.clinic, u, 1, "A", "pos", "1990-05-01", now=day())          # on the day of birth
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 2")
        self.conn.commit()
        self.grp(pid=2, on=-9000)


class Stock(Svc):
    def test_receive_discard_and_stock(self):
        u1 = self.unit(" 001 ", expires=2)
        self.assertEqual(self.conn.execute("SELECT unit_number, product, abo, rhd, received_on, expires_on, status FROM blood_units WHERE id = ?", (u1,)).fetchone()[:],
                         ("001", "red_cells", "O", "neg", iso(-1), iso(2), "stock"))
        a = self.user("asst")
        for args, words in (((a, "001", "red_cells", "O", "neg", iso(5)), "already recorded"), ((a, " ", "red_cells", "O", "neg", iso(5)), "unit number"),
                            ((a, "x" * 31, "red_cells", "O", "neg", iso(5)), "30 characters"), ((a, "9", "blood", "O", "neg", iso(5)), "product"),
                            ((a, "9", "plasma", "X", "neg", iso(5)), "ABO group"), ((a, "9", "plasma", "O", "minus", iso(5)), "RhD type"),
                            ((a, "9", "plasma", "O", "neg", "soon"), "2026-12-31"), ((a, "9", "plasma", "O", "neg", iso(-2)), "already expired"),
                            ((a, "9", "plasma", "O", "neg", iso(5), iso(1)), "future")):
            self.assertIn(words, self.brefused(BB.receive_unit, *args), args[1:])
        self.unit("9", expires=-1, received=-1)                         # expires the day it came: allowed, already out of date tomorrow
        u3 = self.unit("003", product="plasma", abo="AB", rhd="pos", expires=30)
        s = BB.stock(self.conn, self.clinic, now=day())
        self.assertEqual([(u["unit_number"], u["expired"], u["soon"]) for u in s["units"]], [("9", True, False), ("001", False, True), ("003", False, False)])
        self.assertEqual((s["expired"], s["soon"], s["counts"]["red_cells"]["Oneg"], s["counts"]["plasma"]["ABpos"], s["counts"]["red_cells"]["Apos"]), (1, 1, 1, 1, 0))
        self.assertFalse(BB.stock(self.conn, self.clinic, now=day(-2))["units"][1]["soon"])
        self.assertIn("from the list", self.brefused(BB.discard_unit, a, u1, "lost"))
        self.assertIn("not found", self.brefused(BB.discard_unit, a, 9999, "expired"))
        BB.discard_unit(self.conn, self.clinic, a, u1, "damaged", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT status, discard_reason, discarded_on, discarded_by FROM blood_units WHERE id = ?", (u1,)).fetchone()[:],
                         ("discarded", "damaged", iso(0), a["id"]))
        self.assertIn("in stock", self.brefused(BB.discard_unit, a, u1, "expired"))
        self.assertEqual([u["unit_number"] for u in BB.recent_units(self.conn, self.clinic, now=day())], ["001"])
        self.assertEqual(BB.stock(self.conn, self.other, now=day())["units"], [])
        self.unit("001x")
        self.assertTrue(u3)
        self.unit("today", expires=0)
        self.unit("three", expires=3)
        s = {u["unit_number"]: u for u in BB.stock(self.conn, self.clinic, now=day())["units"]}
        self.assertEqual((s["today"]["expired"], s["today"]["soon"], s["three"]["soon"]), (False, True, True))
        self.conn.execute("UPDATE blood_units SET status = 'transfused' WHERE unit_number = 'three'")
        self.conn.commit()
        self.assertNotIn("three", [u["unit_number"] for u in BB.stock(self.conn, self.clinic, now=day())["units"]])

    def test_matching(self):
        self.unit("O-neg", abo="O", rhd="neg", expires=20)
        self.unit("A-pos", abo="A", rhd="pos", expires=20)
        self.unit("A-neg", abo="A", rhd="neg", expires=20)
        self.unit("A-pos-soon", abo="A", rhd="pos", expires=3)
        self.unit("B-pos", abo="B", rhd="pos", expires=20)
        self.unit("A-pos-old", abo="A", rhd="pos", expires=-1, received=-3)
        self.unit("FFP-AB", product="plasma", abo="AB", rhd="pos", expires=20)
        self.unit("FFP-today", product="plasma", abo="A", rhd="neg", expires=0)
        u = self.unit("A-pos-gone", abo="A", rhd="pos", expires=20)
        BB.discard_unit(self.conn, self.clinic, self.user(), u, "expired", now=day())
        self.conn.commit()
        self.grp(on=-5)
        self.assertIn("two samples", self.brefused(BB.matching_units, 1, "red_cells"))
        self.grp(on=0)
        self.assertEqual([x["unit_number"] for x in BB.matching_units(self.conn, self.clinic, 1, "red_cells", now=day())], ["A-pos-soon", "A-pos", "A-neg", "O-neg"])
        self.assertEqual([x["unit_number"] for x in BB.matching_units(self.conn, self.clinic, 1, "plasma", now=day())], ["FFP-today", "FFP-AB"])
        self.grp(pid=2, abo="A", rhd="neg", on=-3)
        self.grp(pid=2, abo="A", rhd="neg", on=-1)
        self.assertEqual([x["unit_number"] for x in BB.matching_units(self.conn, self.clinic, 2, "red_cells", now=day())], ["A-neg", "O-neg"])
        self.assertIn("product", self.brefused(BB.matching_units, 1, "blood"))
        self.assertIn("person was not found", self.brefused(BB.matching_units, 3, "red_cells"))
        self.assertEqual(BB.matching_units(self.conn, self.clinic, 1, "red_cells", now=day(2))[0]["unit_number"], "A-pos-soon")
        self.assertEqual([x["unit_number"] for x in BB.matching_units(self.conn, self.clinic, 1, "red_cells", now=day(4))], ["A-pos", "A-neg", "O-neg"])


class Database(Svc):
    def test_checks_privacy_and_merge(self):
        cols = "clinic_id, unit_number, product, abo, rhd, received_on, expires_on, recorded_by"
        ok = [1, "U1", "red_cells", "O", "neg", iso(0), iso(5), self.user()["id"]]
        self.conn.execute(f"INSERT INTO blood_units({cols}) VALUES (?,?,?,?,?,?,?,?)", ok)
        self.conn.commit()
        for i, v in ((1, "U1"), (2, "blood"), (3, "C"), (4, "+"), (6, iso(-1)), (1, "")):
            row = list(ok)
            row[i] = v
            with self.assertRaises(Exception, msg=row):
                self.conn.execute(f"INSERT INTO blood_units({cols}) VALUES (?,?,?,?,?,?,?,?)", row)
            self.conn.rollback()
        for sql in ("UPDATE blood_units SET status = 'discarded'", "UPDATE blood_units SET discard_reason = 'expired'",
                    "UPDATE blood_groupings SET abo = 'C'"):
            self.grp(on=0) if sql.startswith("UPDATE blood_groupings") else None
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertIn("blood_groupings", privacy.DIRECT)
        self.grp(pid=1, ref="S-9")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual({x[0] for x in self.conn.execute("SELECT sample_ref FROM blood_groupings")}, {""})

    def test_merge(self):
        self.grp(pid=1, abo="A")
        g2 = self.grp(pid=2, abo="A", rhd="neg")                         # same ABO, different RhD
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("different blood groups", str(cm.exception))
        self.conn.rollback()
        BB.strike_grouping(self.conn, self.clinic, self.user(), g2, "wrong_person", now=day())
        self.grp(pid=2, abo="A", on=-2)
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(BB.group_of(self.conn, 1, 1)["state"], "confirmed")


class Pages(Svc):
    def test_pages(self):
        asst = self.login("asst")
        self.assertIn("/blood/patient/1", self.page(asst, "/patients/1/problems"))
        self.assertIn("/blood", self.page(asst, "/registers"))
        self.post(asst, "/blood/unit", {"unit_number": "<b>U</b>", "product": "red_cells", "abo": "A", "rhd": "pos", "expires_on": iso(400), "received_on": iso(0)})
        u = self.conn.execute("SELECT id FROM blood_units").fetchone()[0]
        page = self.page(asst, "/blood")
        self.assertIn("&lt;b&gt;U&lt;/b&gt;", page)
        self.assertIn("Receive a unit", page)
        bad = self.post(asst, "/blood/unit", {"unit_number": "X", "product": "red_cells", "abo": "A", "rhd": "pos", "expires_on": ""}, follow_redirects=True)
        self.assertIn("2026-12-31", bad.get_data(as_text=True))
        self.post(asst, "/blood/patient/1/group", {"abo": "A", "rhd": "pos", "sampled_on": iso(-3), "sample_ref": "S1"})
        self.assertIn("One sample only", self.page(asst, "/blood/patient/1"))
        self.post(asst, "/blood/patient/1/group", {"abo": "A", "rhd": "pos", "sampled_on": iso(0)})
        page = self.page(asst, "/blood/patient/1")
        for word in ("Confirmed on two samples", "Units in stock that suit this person", "&lt;b&gt;U&lt;/b&gt;"):
            self.assertIn(word, page)
        g = self.conn.execute("SELECT id FROM blood_groupings").fetchone()[0]
        self.post(self.login("dent"), f"/blood/group/{g}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM blood_groupings WHERE id = ?", (g,)).fetchone()[0], "duplicate")
        self.post(asst, f"/blood/unit/{u}/discard", {"reason": "damaged"})
        self.assertEqual(self.conn.execute("SELECT status FROM blood_units").fetchone()[0], "discarded")
        for url in ("/blood/unit/9999/discard", "/blood/group/9999/strike", "/blood/patient/3/group", "/blood/patient/9999/group"):
            self.assertEqual(self.post(asst, url, {"reason": "damaged", "abo": "A", "rhd": "pos"}).status_code, 404, url)
        self.assertEqual(asst.get("/blood/patient/3").status_code, 404)
        self.assertNotEqual(self.login("desk").get("/blood").status_code, 200)
