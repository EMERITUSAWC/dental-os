"""v0.247: bowel charts. Each bowel movement of a person on a stay or in the emergency department, with its Bristol stool type, amount,
colour and whether a sample was sent; the constipation and ideal ranges named by the source; a board with the hours since the last one; the
database checks its own rules. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import bowel as B, merge, privacy, visits as V


class Svc(Base):
    def stay(self, pid=1, kind="inpatient", at=0):
        vid = V.arrive(self.conn, self.clinic, 1, pid, kind, **({"triage_level": 3} if kind == "emergency" else {}), now=mins(at))
        self.conn.commit()
        return vid

    def rec(self, vid, t=4, amount="medium", colour="", sample=False, note="", at=30, user="asst"):
        bid = B.record(self.conn, self.clinic, self.user(user), vid, t, amount, colour, sample, note, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return self.conn.execute("SELECT * FROM bowel_movements WHERE id = ?", (bid,)).fetchone()

    def brefused(self, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM bowel_movements ORDER BY id")]
        kw.setdefault("now", mins(3000))
        with self.assertRaises(B.BowelError) as cm:
            B.record(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM bowel_movements ORDER BY id")], snap)
        return str(cm.exception)


class Chart(Svc):
    def test_record_bands_and_activity(self):
        vid = self.stay()
        for t, at in ((1, 10), (4, 20), (7, 30)):
            self.rec(vid, t, at=at)
        self.rec(vid, 6, "large", "Green <b>x</b>", True, "Smells strong", at=40)
        rows = B.for_visit(self.conn, 1, vid)
        self.assertEqual([(r["stool_type"], r["band"]) for r in rows], [(1, "constipation"), (4, "ideal"), (7, None), (6, None)])
        self.assertEqual((rows[-1]["colour"], rows[-1]["sample_sent"], rows[-1]["note"]), ("Green <b>x</b>", 1, "Smells strong"))
        self.assertEqual([B.band(t) for t in range(1, 8)], ["constipation", "constipation", "ideal", "ideal", "ideal", None, None])
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'bowel.record' ORDER BY id")],
                         ["type 1, medium", "type 4, medium", "type 7, medium", "type 6, large, sample sent"])
        self.assertNotIn("Smells", " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log")))
        self.assertNotIn("Green", " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log")))
        for kind, pid in (("emergency", 2), ):
            self.assertEqual(self.rec(self.stay(pid, kind), at=10)["stool_type"], 4)

    def test_refusals(self):
        vid = self.stay()
        a = self.user("asst")
        self.assertIn("clinical staff", self.brefused(self.user("desk"), vid, 4, "small"))
        out = V.arrive(self.conn, self.clinic, 1, 2, "outpatient", now=mins(0))
        self.conn.commit()
        for bad in (9999, True, str(vid), out):
            self.assertIn("going on", self.brefused(a, bad, 4, "small"))
        for t in (0, 8, "4.0", "x", None, " 4x", True, "04"):
            self.assertIn("from 1 to 7", self.brefused(a, vid, t, "small"), t)
        for amt in ("", "huge", None, "Small"):
            self.assertIn("amount", self.brefused(a, vid, 4, amt))
        self.assertIn("30 characters", self.brefused(a, vid, 4, "small", "x" * 31))
        self.assertIn("120 characters", self.brefused(a, vid, 4, "small", "", False, "x" * 121))
        self.assertIn("sample", self.brefused(a, vid, 4, "small", "", "yes"))
        self.assertIn("2026-12-31 14:30", self.brefused(a, vid, 4, "small", at="later"))
        self.assertIn("future", self.brefused(a, vid, 4, "small", at=stamp(mins(3001))))
        self.assertIn("before the visit", self.brefused(a, vid, 4, "small", at=stamp(mins(-1))))
        self.rec(vid, at=50)
        self.rec(vid, at=20)                                                       # an earlier one written in late is allowed

    def test_the_board(self):
        a = self.stay(1, at=0)
        b = self.stay(2, "emergency", at=60)
        c = self.stay(self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Esi', 'Demo-Bowel', '0200000008')").lastrowid, at=120)
        self.rec(a, 5, at=500)
        self.rec(c, 1, at=200)
        rows = B.board(self.conn, self.clinic, now=mins(600))
        self.assertEqual([(r["visit_id"], r["hours"]) for r in rows], [(b, 9), (c, 6), (a, 1)])   # the longest since, whatever the arrival order
        self.assertIsNone(rows[0]["last"])
        self.assertEqual((rows[1]["last"]["band"], rows[2]["last"]["band"]), ("constipation", "ideal"))
        V.finish(self.conn, self.clinic, 1, a, "home", now=mins(700))
        self.conn.commit()
        self.assertEqual([r["visit_id"] for r in B.board(self.conn, self.clinic, now=mins(800))], [b, c])


class Data(Svc):
    def test_the_database_refuses_bad_rows(self):
        r = self.rec(self.stay())
        for sql in ("UPDATE bowel_movements SET stool_type = 8 WHERE id = ?", "UPDATE bowel_movements SET stool_type = 0 WHERE id = ?",
                    "UPDATE bowel_movements SET amount = 'huge' WHERE id = ?", "UPDATE bowel_movements SET sample_sent = 2 WHERE id = ?",
                    "UPDATE bowel_movements SET colour = '" + "x" * 31 + "' WHERE id = ?"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, (r["id"],))
            self.conn.rollback()

    def test_privacy_merge_and_forgetting(self):
        vid = self.stay(2)
        self.rec(vid, colour="Brown", note="After the enema")
        self.assertIn("bowel_movements", privacy.DIRECT)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=mins(80))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT patient_id FROM bowel_movements")}, {1})
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT colour, note, stool_type FROM bowel_movements").fetchone()), ("", "", 4))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now_local(self.clinic["timezone"]))
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("/bowel", self.page(asst, "/wards"))
        self.assertIn(f"/bowel/visit/{vid}", self.page(asst, "/bowel"))
        self.assertIn("Pick the Bristol stool type", self.post(asst, f"/bowel/visit/{vid}", {}, follow_redirects=True).get_data(as_text=True))
        page = self.post(asst, f"/bowel/visit/{vid}", {"stool_type": "2", "amount": "small", "colour": "<b>Dark</b>", "sample_sent": "1"},
                         follow_redirects=True).get_data(as_text=True)
        self.assertIn("The bowel movement is recorded.", page)
        self.assertIn("&lt;b&gt;Dark&lt;/b&gt;", page)
        self.assertIn("In the constipation range", page)
        self.assertEqual(tuple(self.conn.execute("SELECT stool_type, amount, sample_sent FROM bowel_movements").fetchone()), (2, "small", 1))
        desk = self.login("desk")
        self.assertEqual(desk.get(f"/bowel/visit/{vid}").status_code, 403)
        self.assertEqual(self.login("mgr2").get(f"/bowel/visit/{vid}").status_code, 404)
