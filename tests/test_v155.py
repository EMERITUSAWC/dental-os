"""v0.155: postpartum haemorrhage, early detection and the first response bundle. Blood loss readings after a birth; 500 mL, or 300 mL with an
abnormal observation, or judgement opens a record; the time each part of the MOTIVE bundle is given; outcome and final loss; a board and a report.
Sources: WHO, FIGO and ICM consolidated guidelines (2025) and the E-MOTIVE trial (NEJM 2023). All data here is made up."""
import datetime

from tests.test_v151 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import maternity as M, pph as PPH, privacy


def at(minutes):                       # minutes after 06:00 on the test day, when the baby is born
    return day() - datetime.timedelta(hours=4) + datetime.timedelta(minutes=minutes)


def hm(minutes):
    return at(minutes).strftime("%Y-%m-%d %H:%M")


class Svc(Base):
    def born(self):
        self.book(weeks=38, at=-1)
        self.deliver(at=iso(0) + " 06:00")
        return self.conn.execute("SELECT id FROM deliveries").fetchone()[0]

    def loss(self, d, ml, minute, method="drape", abnormal=False, user="asst"):
        r = PPH.record_loss(self.conn, self.clinic, self.user(user), d, ml, method, abnormal, hm(minute), now=at(minute + 1))
        self.conn.commit()
        return r

    def mrefused(self, fn, *a, **kw):
        tabs = ("pph_losses", "pph_episodes")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", at(120))
        with self.assertRaises(M.MaternityError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Triggers(Svc):
    def test_triggers(self):
        self.assertEqual([PPH.trigger_of(ml, ab) for ml, ab in ((299, True), (300, False), (300, True), (499, False), (500, False))],
                         [None, None, "300_abnormal", None, "500"])

    def test_readings_open_one_episode(self):
        d = self.born()
        r1, e = self.loss(d, 250, 10)
        self.assertIsNone(e)
        self.assertEqual(self.conn.execute("SELECT taken_at, loss_ml, method, abnormal, recorded_by FROM pph_losses WHERE id = ?", (r1,)).fetchone()[:],
                         (hm(10), 250, "drape", 0, self.user("asst")["id"]))
        r2, e = self.loss(d, 320, 20, abnormal=True)
        self.assertEqual(self.conn.execute("SELECT abnormal FROM pph_losses WHERE id = ?", (r2,)).fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT recognised_at, trigger_kind, patient_id, delivery_id FROM pph_episodes WHERE id = ?", (e,)).fetchone()[:],
                         (hm(20), "300_abnormal", 1, d))
        _, again = self.loss(d, 600, 30)
        self.assertIsNone(again)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pph_episodes").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'pph.recognise'").fetchone()[0], "300_abnormal")
        PPH.strike(self.conn, self.clinic, self.user(), e, "wrong_value", now=at(40))
        self.conn.commit()
        _, e2 = self.loss(d, 700, 45)
        self.assertEqual(self.conn.execute("SELECT trigger_kind FROM pph_episodes WHERE id = ?", (e2,)).fetchone()[0], "500")
        self.assertEqual([x["id"] for x in PPH.for_delivery(self.conn, self.clinic, d, now=at(50))["episodes"]], [e2, e])
        self.assertEqual([x["id"] for x in PPH.board(self.conn, self.clinic, now=at(50))], [e2])
        PPH.close(self.conn, self.clinic, self.user(), e2, "controlled", 700, now=at(60))           # the final loss may equal the largest reading
        self.conn.commit()

    def test_loss_rules(self):
        d = self.born()
        a = self.user("asst")
        for args, kw, words in (((a, d, -1, "drape"), {}, "millilitres"), ((a, d, 10001, "drape"), {}, "millilitres"), ((a, d, "300", "drape"), {}, "millilitres"),
                                ((a, d, 300, "guess"), {}, "how the blood loss"), ((a, d, 300, "drape", "yes"), {}, "abnormal"),
                                ((a, 9999, 300, "drape"), {}, "birth was not found"), ((a, d, 300, "drape", False, hm(-1)), {}, "before the birth"),
                                ((a, d, 300, "drape", False, hm(24 * 60 + 1)), {"now": at(24 * 60 + 2)}, "24 hours"),
                                ((a, d, 300, "drape", False, hm(121)), {}, "future"), ((a, d, 300, "drape", False, "soon"), {}, "2026-12-31"),
                                ((self.user("desk"), d, 300, "drape"), {}, "clinical staff")):
            self.assertIn(words, self.mrefused(PPH.record_loss, *args, **kw), (args[2:], kw))
        self.loss(d, 300, 0)
        self.loss(d, 300, 24 * 60)

    def test_judgement(self):
        d = self.born()
        e = PPH.open_on_judgement(self.conn, self.clinic, self.user("asst"), d, hm(5), now=at(10))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT trigger_kind, recognised_at FROM pph_episodes WHERE id = ?", (e,)).fetchone()[:], ("judgement", hm(5)))
        self.assertIn("already recorded", self.mrefused(PPH.open_on_judgement, self.user("asst"), d, hm(6)))
        self.assertIn("before the birth", self.mrefused(PPH.open_on_judgement, self.user("asst"), d, hm(-5)))
        self.assertIn("clinical staff", self.mrefused(PPH.open_on_judgement, self.user("desk"), d))
        self.assertIn("birth was not found", self.mrefused(PPH.open_on_judgement, self.user("asst"), 9999))


class Bundle(Svc):
    def opened(self):
        d = self.born()
        _, e = self.loss(d, 550, 20)
        return d, e

    def test_give_and_close(self):
        d, e = self.opened()
        a = self.user("asst")
        for args, kw, words in (((a, e, "prayer"), {}, "part of the bundle"), ((a, e, "massage", hm(19)), {}, "before the haemorrhage"),
                                ((a, 9999, "massage"), {}, "not found"), ((self.user("desk"), e, "massage"), {}, "clinical staff")):
            self.assertIn(words, self.mrefused(PPH.give, *args, **kw), (args[2:], kw))
        for i, k in enumerate(("massage", "oxytocic", "tranexamic", "fluids")):
            PPH.give(self.conn, self.clinic, a, e, k, hm(21 + i * 3), now=at(40))
        self.conn.commit()
        self.assertIn("already recorded", self.mrefused(PPH.give, a, e, "massage"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'pph.give' ORDER BY id").fetchone()[0], "massage")
        c = PPH.for_delivery(self.conn, self.clinic, d, now=at(40))["standing"]
        self.assertEqual((c["missing"], c["minutes"]["tranexamic"], c["since"]), (["examination"], 7, 20))
        self.assertEqual([(x["id"], x["missing"], x["name"]) for x in PPH.board(self.conn, self.clinic, now=at(40))], [(e, ["examination"], "Ama Mensah")])
        PPH.give(self.conn, self.clinic, a, e, "examination", hm(35), now=at(40))
        self.conn.commit()
        self.assertEqual(PPH.board(self.conn, self.clinic, now=at(40))[0]["missing"], [])
        for args, kw, words in (((a, e, "fine", 900), {}, "outcome"), ((a, e, "controlled", 500), {}, "less than a loss already measured"),
                                ((a, e, "controlled", "900"), {}, "millilitres"), ((a, e, "controlled", 10001), {}, "millilitres"), ((a, e, "controlled", 900, hm(19)), {}, "before the haemorrhage"),
                                ((self.user("desk"), e, "controlled", 900), {}, "clinical staff")):
            self.assertIn(words, self.mrefused(PPH.close, *args, **kw), (args[2:], kw))
        PPH.close(self.conn, self.clinic, a, e, "controlled", 1000, hm(60), now=at(70))
        self.conn.commit()
        c = PPH.for_delivery(self.conn, self.clinic, d, now=at(200))["standing"]
        self.assertEqual((c["outcome"], c["final_loss_ml"], c["severe"], c["since"]), ("controlled", 1000, True, 40))
        self.assertIn("closed", self.mrefused(PPH.give, a, e, "escalation"))
        self.assertIn("closed", self.mrefused(PPH.close, a, e, "controlled", 1000))
        self.assertEqual(PPH.board(self.conn, self.clinic, now=at(70)), [])
        self.assertEqual(PPH.board(self.conn, self.other, now=at(70)), [])

    def test_strikes(self):
        d, e = self.opened()
        r = self.conn.execute("SELECT id FROM pph_losses").fetchone()[0]
        self.assertIn("dentist or a manager", self.mrefused(PPH.strike, self.user("asst"), e, "duplicate"))
        self.assertIn("from the list", self.mrefused(PPH.strike, self.user(), e, "x"))
        self.assertIn("dentist or a manager", self.mrefused(PPH.strike_loss, self.user("asst"), r, "duplicate"))
        self.assertIn("from the list", self.mrefused(PPH.strike_loss, self.user(), r, "x"))
        self.assertIn("not found", self.mrefused(PPH.strike_loss, self.user(), 9999, "duplicate"))
        PPH.strike_loss(self.conn, self.clinic, self.user(), r, "wrong_value", now=at(30))
        self.conn.commit()
        self.assertIn("not found", self.mrefused(PPH.strike_loss, self.user(), r, "duplicate"))
        PPH.close(self.conn, self.clinic, self.user(), e, "controlled", 100, now=at(30))          # the struck 550 no longer sets the floor
        self.conn.commit()
        PPH.strike(self.conn, self.clinic, self.user(), e, "wrong_value", now=at(40))
        self.conn.commit()
        self.assertIn("not found", self.mrefused(PPH.strike, self.user(), e, "duplicate"))
        self.assertIn("not found", self.mrefused(PPH.give, self.user(), e, "massage"))
        c = PPH.for_delivery(self.conn, self.clinic, d, now=at(40))
        self.assertEqual((c["standing"], [x["id"] for x in c["episodes"]], c["losses"][0]["void_reason"]), (None, [e], "wrong_value"))


class Report(Svc):
    def test_report(self):
        d = self.born()
        self.loss(d, 550, 20)
        e = self.conn.execute("SELECT id FROM pph_episodes").fetchone()[0]
        for k, m in (("massage", 22), ("oxytocic", 23), ("tranexamic", 30), ("fluids", 24), ("examination", 25)):
            PPH.give(self.conn, self.clinic, self.user(), e, k, hm(m), now=at(40))
        PPH.close(self.conn, self.clinic, self.user(), e, "controlled", 1200, now=at(60))
        self.conn.commit()
        self.loss(d, 100, 50, method="visual")
        r = PPH.report(self.conn, self.clinic, iso(0), iso(0))
        self.assertEqual((r["births"], r["drape"], r["episodes"], r["triggers"], r["bundle_complete"], r["median_txa"], r["severe"], r["open"]),
                         (1, 1, 1, {"500": 1, "300_abnormal": 0, "judgement": 0}, 1, 10, 1, 0))
        self.assertEqual(PPH.report(self.conn, self.clinic, iso(1), iso(1))["births"], 0)
        self.assertEqual(PPH.report(self.conn, self.other, iso(0), iso(0))["episodes"], 0)
        for s_, e_, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(M.MaternityError) as cm:
                PPH.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))

    def test_median_of_two(self):
        d = self.born()
        _, e = self.loss(d, 600, 0)
        PPH.give(self.conn, self.clinic, self.user(), e, "tranexamic", hm(5), now=at(10))
        self.conn.execute("UPDATE patients SET gender = 'Female', dob = '1995-01-01' WHERE id = 2")
        self.conn.commit()
        self.book(weeks=38, at=-1, pid=2)
        self.deliver(at=iso(0) + " 06:00", pid=2)
        d2 = self.conn.execute("SELECT id FROM deliveries WHERE patient_id = 2").fetchone()[0]
        _, e2 = self.loss(d2, 600, 0, method="visual")
        PPH.give(self.conn, self.clinic, self.user(), e2, "tranexamic", hm(10), now=at(20))
        self.conn.commit()
        r = PPH.report(self.conn, self.clinic, iso(0), iso(0))
        self.assertEqual((r["median_txa"], r["births"], r["drape"], r["episodes"], r["bundle_complete"], r["open"]), (7.5, 2, 1, 2, 0, 2))
        reading = self.conn.execute("SELECT id FROM pph_losses WHERE delivery_id = ?", (d,)).fetchone()[0]
        PPH.strike_loss(self.conn, self.clinic, self.user(), reading, "wrong_value", now=at(30))
        PPH.strike(self.conn, self.clinic, self.user(), e2, "duplicate", now=at(30))
        self.conn.commit()
        r = PPH.report(self.conn, self.clinic, iso(0), iso(0))
        self.assertEqual((r["drape"], r["episodes"], r["median_txa"]), (0, 1, 5))


class Database(Svc):
    def test_checks_and_privacy(self):
        d = self.born()
        _, e = self.loss(d, 600, 0)
        for sql in ("UPDATE pph_episodes SET outcome = 'controlled'", "UPDATE pph_episodes SET closed_at = '2026-12-08 07:00'",
                    "UPDATE pph_episodes SET trigger_kind = 'feel'", "UPDATE pph_losses SET method = 'guess'", "UPDATE pph_losses SET loss_ml = -1",
                    f"INSERT INTO pph_episodes(clinic_id, delivery_id, patient_id, recognised_at, trigger_kind, recorded_by) VALUES (1, {d}, 1, '2026-12-08 07:00', '500', 1)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertIn("pph_episodes", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["pph_losses"], ("delivery_id", "deliveries"))


class Pages(Svc):
    def test_pages(self):
        d = self.born()
        asst = self.login("asst")
        self.assertIn(f"/antenatal/pph/delivery/{d}", self.page(asst, "/antenatal/patient/1"))
        self.assertIn("/antenatal/pph", self.page(asst, "/antenatal"))
        page = self.page(asst, f"/antenatal/pph/delivery/{d}")
        self.assertIn("Start the bundle on clinical judgement", page)
        self.post(asst, f"/antenatal/pph/delivery/{d}/loss", {"loss_ml": "650", "method": "drape", "taken_at": hm(30)})
        e = self.conn.execute("SELECT id FROM pph_episodes").fetchone()[0]
        bad = self.post(asst, f"/antenatal/pph/delivery/{d}/loss", {"loss_ml": "abc", "method": "drape"}, follow_redirects=True)
        self.assertIn("millilitres", bad.get_data(as_text=True))
        page = self.page(asst, f"/antenatal/pph/delivery/{d}")
        for word in ("Blood loss of 500 mL or more", "Given now", "Tranexamic acid", "Close the record"):
            self.assertIn(word, page)
        self.post(asst, f"/antenatal/pph/{e}/give/tranexamic", {"at": hm(35)})
        self.assertEqual(self.conn.execute("SELECT tranexamic_at FROM pph_episodes").fetchone()[0], hm(35))
        board = self.page(asst, "/antenatal/pph")
        self.assertIn("Massage of the uterus", board)
        self.post(asst, f"/antenatal/pph/{e}/close", {"outcome": "referred", "final_loss_ml": "900", "at": hm(60)})
        self.assertEqual(self.conn.execute("SELECT outcome FROM pph_episodes").fetchone()[0], "referred")
        self.post(self.login("dent"), f"/antenatal/pph/{e}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM pph_episodes").fetchone()[0], "duplicate")
        for url in ("/antenatal/pph/delivery/9999/loss", "/antenatal/pph/delivery/9999/judgement", "/antenatal/pph/9999/give/massage",
                    "/antenatal/pph/9999/close", "/antenatal/pph/9999/strike", "/antenatal/pph/loss/9999/strike"):
            self.assertEqual(self.post(asst, url, {"reason": "duplicate"}).status_code, 404, url)
        self.assertEqual(asst.get("/antenatal/pph/delivery/9999").status_code, 404)
        self.assertNotEqual(self.login("desk").get("/antenatal/pph").status_code, 200)
