"""v0.246: wound charts. A wound is opened with its site and kind, reviewed at each dressing change (size, tissue, exudate, signs of
infection, edges and skin, dressing, next change) and closed as healed; the area and its change from the first review are shown; a board
lists open wounds with overdue changes first; the database checks its own rules. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp
from dental_os.services import merge, privacy, wounds as W


class Svc(Base):
    def open(self, pid=1, site="Left heel", kind="diabetic_foot", at=0, user="asst"):
        wid = W.open_wound(self.conn, self.clinic, self.user(user), pid, site, kind, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return wid

    def rev(self, wid, ln=40, wd=30, dp=None, tissue=("granulation",), exudate="low", infection=(), note="", dressing="Foam", due=None, at=60, user="asst"):
        rid = W.review(self.conn, self.clinic, self.user(user), wid, ln, wd, dp, tissue, exudate, infection, note, dressing,
                       stamp(mins(due)) if due is not None else None, at=stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return rid

    def wrefused(self, fn, *a, **kw):
        snap = [[tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("wounds", "wound_reviews")]
        kw.setdefault("now", mins(5000))
        with self.assertRaises(W.WoundError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([[tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("wounds", "wound_reviews")], snap)
        return str(cm.exception)


class Chart(Svc):
    def test_open_review_and_heal(self):
        wid = self.open()
        self.rev(wid, 40, 30, 5, ("slough", "granulation"), "moderate", ("redness", "heat"), "Edges <b>macerated</b>", "Silver foam", due=60 + 48 * 60, at=60)
        self.rev(wid, 30, 20, None, ("granulation", "epithelial"), "low", (), "", "Foam", at=60 * 49)
        self.rev(wid, 40, 30, 2, ("granulation",), "nil", at=60 * 50)
        rs = W.reviews(self.conn, 1, wid)
        self.assertEqual([(r["area"], r["change"]) for r in rs], [(1200, None), (600, -50), (1200, 0)])
        self.assertEqual(rs[0]["tissue"], "granulation,slough")                     # kept in the list's own order
        self.assertEqual(rs[0]["infection"], "heat,redness")
        self.assertEqual(rs[0]["next_due"], stamp(mins(60 + 48 * 60)))
        W.heal(self.conn, self.clinic, self.user("dent"), wid, at=stamp(mins(60 * 60)), now=mins(60 * 60))
        self.conn.commit()
        w = W.get(self.conn, 1, wid)
        self.assertEqual(w["healed_at"], stamp(mins(3600)))
        self.assertIn("closed as healed", self.wrefused(W.review, self.user("asst"), wid, 1, 1, None, ["granulation"], "nil"))
        self.assertIn("already closed", self.wrefused(W.heal, self.user("asst"), wid))
        acts = [tuple(r) for r in self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'wound.%' ORDER BY id")]
        self.assertEqual(acts, [("wound.open", "diabetic_foot"), ("wound.review", "40x30 mm, exudate moderate"), ("wound.review", "30x20 mm, exudate low"),
                                ("wound.review", "40x30 mm, exudate nil"), ("wound.healed", None)])
        self.assertNotIn("macerated", " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log")))
        self.assertNotIn("heel", " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log")).lower())

    def test_refusals(self):
        a = self.user("asst")
        self.assertIn("clinical staff", self.wrefused(W.open_wound, self.user("desk"), 1, "Left heel", "burn"))
        for pid in (9999, True, "1", 3):
            self.assertIn("person of this clinic", self.wrefused(W.open_wound, a, pid, "Left heel", "burn"))
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 2")
        self.assertIn("person of this clinic", self.wrefused(W.open_wound, a, 2, "Left heel", "burn"))
        self.conn.execute("UPDATE patients SET status = 'active' WHERE id = 2")
        self.assertIn("Say where", self.wrefused(W.open_wound, a, 1, "  ab ", "burn"))
        self.assertIn("60 characters", self.wrefused(W.open_wound, a, 1, "x" * 61, "burn"))
        for kind in ("pressure_ulcer", None, "Burn"):
            self.assertIn("kind of wound", self.wrefused(W.open_wound, a, 1, "Left heel", kind))
        self.assertIn("future", self.wrefused(W.open_wound, a, 1, "Left heel", "burn", at=stamp(mins(5001))))
        self.assertIn("2026-12-31 14:30", self.wrefused(W.open_wound, a, 1, "Left heel", "burn", at="soon"))
        wid = self.open(at=0)
        self.assertIn("clinical staff", self.wrefused(W.review, self.user("desk"), wid, 1, 1, None, ["granulation"], "nil"))
        for bad in (9999, True, str(wid)):
            self.assertIn("wound of this clinic", self.wrefused(W.review, a, bad, 1, 1, None, ["granulation"], "nil"))
        for ln, wd, dp, words in (("", 1, None, "length"), (1, None, None, "width"), ("1000", 1, None, "length"), ("-1", 1, None, "length"),
                                  ("4.5", 1, None, "length"), (1, "x", None, "width"), (1, 1, "1000", "depth"), (1, 1, "07", "depth")):
            self.assertIn(words, self.wrefused(W.review, a, wid, ln, wd, dp, ["granulation"], "nil"), (ln, wd, dp))
        self.assertIn("at least one", self.wrefused(W.review, a, wid, 1, 1, None, [], "nil"))
        for t in (["scab"], ["granulation", "granulation"], [None]):
            self.assertIn("tissue seen", self.wrefused(W.review, a, wid, 1, 1, None, t, "nil"))
        for e in ("", "none", None, "High"):
            self.assertIn("exudate", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], e))
        self.assertIn("signs of infection", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], "low", ["fever"]))
        self.assertIn("160 characters", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], "low", [], "x" * 161))
        self.assertIn("80 characters", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], "low", [], "", "x" * 81))
        self.assertIn("future", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], "low", at=stamp(mins(5001))))
        self.assertIn("before the wound was found", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], "low", at=stamp(mins(-1))))
        self.assertIn("after this review", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], "low", [], "", "", stamp(mins(100)), at=stamp(mins(100))))
        self.assertIn("leave it empty", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], "low", [], "", "", "tomorrow", at=stamp(mins(100))))
        self.rev(wid, at=100)
        self.assertIn("last review", self.wrefused(W.review, a, wid, 1, 1, None, ["slough"], "low", at=stamp(mins(99))))
        self.assertIn("before its last review", self.wrefused(W.heal, a, wid, at=stamp(mins(99))))
        self.assertIn("future", self.wrefused(W.heal, a, wid, at=stamp(mins(5001))))
        self.assertIn("clinical staff", self.wrefused(W.heal, self.user("desk"), wid))

    def test_the_board(self):
        late = self.open(1, "Abdomen, midline", "surgical", at=0)
        soon = self.open(2, "Right shin", "trauma", at=1)
        none = self.open(1, "Left hand", "burn", at=2)
        nodue = self.open(2, "Left shin", "leg_ulcer", at=3)
        gone = self.open(1, "Chin", "trauma", at=4)
        self.rev(late, due=120, at=60)
        self.rev(soon, due=4000, at=61)
        self.rev(nodue, at=62)
        self.rev(gone, at=63)
        W.heal(self.conn, self.clinic, self.user("asst"), gone, now=mins(64))
        self.conn.commit()
        rows = W.board(self.conn, self.clinic, now=mins(200))
        self.assertEqual([r["id"] for r in rows], [late, soon, nodue, none])
        self.assertEqual([r["overdue"] for r in rows], [True, False, False, False])


class Data(Svc):
    def test_the_database_refuses_bad_rows(self):
        wid = self.open()
        rid = self.rev(wid, due=200)
        for sql, arg in (("UPDATE wound_reviews SET length_mm = 1000 WHERE id = ?", rid), ("UPDATE wound_reviews SET exudate = 'some' WHERE id = ?", rid),
                         ("UPDATE wound_reviews SET tissue = '' WHERE id = ?", rid), ("UPDATE wound_reviews SET next_due = seen_at WHERE id = ?", rid),
                         ("UPDATE wounds SET kind = 'pressure_ulcer' WHERE id = ?", wid), ("UPDATE wounds SET site = 'ab' WHERE id = ?", wid),
                         ("UPDATE wounds SET healed_at = '2000-01-01 00:00', healed_by = 1 WHERE id = ?", wid),
                         ("UPDATE wounds SET healed_at = found_at WHERE id = ?", wid)):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, (arg,))
            self.conn.rollback()

    def test_privacy_merge_and_forgetting(self):
        wid = self.open(2)
        self.rev(wid, note="Edges rolled", dressing="Foam")
        self.assertIn("wounds", privacy.DIRECT)
        self.assertIn("wound_reviews", privacy.DIRECT)
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT patient_id FROM wounds UNION SELECT patient_id FROM wound_reviews")}, {1})
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT note, dressing FROM wound_reviews").fetchone()), ("(removed)", "(removed)"))
        self.assertEqual(self.conn.execute("SELECT site FROM wounds").fetchone()[0], "(removed)")


class Pages(Svc):
    def test_pages(self):
        asst = self.login("asst")
        self.assertIn("/wounds", self.page(asst, "/wards"))
        self.assertIn("/wounds/patient/1", self.page(asst, "/patients/1"))
        self.assertIn("No open wounds", self.page(asst, "/wounds"))
        self.post(asst, "/wounds/patient/1", {"site": "<i>Left heel</i>", "kind": "diabetic_foot"})
        wid = self.conn.execute("SELECT id FROM wounds").fetchone()[0]
        r = self.post(asst, f"/wounds/{wid}/review", {"length_mm": "40", "width_mm": "30", "tissue": ["slough", "granulation"], "exudate": "low",
                                                      "infection": ["redness"], "note": "<b>rolled</b>", "dressing": "Foam"}, follow_redirects=True)
        page = r.get_data(as_text=True)
        self.assertIn("The wound review is recorded.", page)
        self.assertIn("&lt;b&gt;rolled&lt;/b&gt;", page)
        self.assertIn("&lt;i&gt;Left heel&lt;/i&gt;", page)
        self.assertIn("1200 mm²", page)
        self.assertIn("Pick how much the wound weeps", self.post(asst, f"/wounds/{wid}/review", {"length_mm": "1", "width_mm": "1", "tissue": "slough"},
                                                                  follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/wounds/{wid}/healed", {})
        self.assertIsNotNone(self.conn.execute("SELECT healed_at FROM wounds").fetchone()[0])
        self.assertIn("No open wounds", self.page(asst, "/wounds"))
        desk = self.login("desk")
        self.assertEqual(desk.get("/wounds").status_code, 403)
        self.assertEqual(desk.post(f"/wounds/{wid}/review", data={"_csrf": self.tok(desk)}).status_code, 403)
        self.assertEqual(self.login("mgr2").get("/wounds/patient/1").status_code, 404)
