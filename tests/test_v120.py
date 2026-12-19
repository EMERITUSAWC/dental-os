"""v0.120: newborn checks. In the first 28 days a baby's checks record weight, temperature, breathing rate, feeding, jaundice and cord, and the signs
of severe illness in young infants used in WHO guidance mark a check for urgent review. All data here is made up."""
import datetime

from tests.test_v118 import Svc as BabySvc
from tests.test_v115 import day, iso
from dental_os.services import maternity as M, newborn as NB, privacy


class Svc(BabySvc):
    def baby_record(self, ago=3, weight=3200):
        self.book(weeks=39, at=-ago)
        d = self.deliver([{"sex": "female", "outcome": "live", "weight_g": weight, "apgar1": 8, "apgar5": 9, "resuscitated": False}], at=iso(-ago) + " 06:00")
        bid = self.conn.execute("SELECT id FROM births WHERE delivery_id = ?", (d,)).fetchone()[0]
        return self.register(bid)

    def check(self, pid, feeding="well", on=None, user="dent", **kw):
        k = NB.record(self.conn, self.clinic, self.user(user), pid, seen_on=on, feeding=feeding, now=day(), **kw)
        self.conn.commit()
        return k

    def nrefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM newborn_checks ORDER BY id")]
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM newborn_checks ORDER BY id")], snap)
        return str(cm.exception)


class Record(Svc):
    def test_a_check_is_stored(self):
        pid = self.baby_record(ago=3)
        k = self.check(pid, "difficult", on=iso(-1), weight_g=3010, temp="37.6", resp_rate=64, jaundice="face", cord="red", convulsions=True,
                       lethargy=True, chest_indrawing=True, note=" Sleepy. ")
        r = self.conn.execute("SELECT * FROM newborn_checks WHERE id = ?", (k,)).fetchone()
        self.assertEqual((r["seen_on"], r["day_of_life"], r["weight_g"], r["temp_tenths"], r["resp_rate"], r["feeding"], r["jaundice"], r["cord"],
                          r["convulsions"], r["lethargy"], r["chest_indrawing"], r["note"]),
                         (iso(-1), 2, 3010, 376, 64, "difficult", "face", "red", 1, 1, 1, "Sleepy."))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'newborn.check'").fetchone()[0], "danger")
        k2 = self.check(pid)
        r = self.conn.execute("SELECT * FROM newborn_checks WHERE id = ?", (k2,)).fetchone()
        self.assertEqual((r["day_of_life"], r["weight_g"], r["temp_tenths"], r["resp_rate"], r["jaundice"], r["cord"], r["convulsions"]), (3, None, None, None, "", "", 0))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'newborn.check' ORDER BY id DESC").fetchone()[0], "ok")

    def test_any_baby_with_a_date_of_birth(self):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-28),))
        self.conn.commit()
        self.check(2)
        self.assertIn("first 28 days", self.nrefused(NB.record, self.conn, self.clinic, self.user(), 2, feeding="well", now=day(1)))

    def test_bad_checks_are_refused(self):
        pid = self.baby_record(ago=10)
        cases = (({"on": iso(1)}, "future"), ({"on": iso(-11)}, "before the birth"), ({"on": "1 Dec"}, "2026-12-31"),
                 ({"weight_g": 299}, "grams"), ({"weight_g": 7001}, "grams"), ({"weight_g": "3000"}, "grams"), ({"temp": "33.9"}, "temperature"),
                 ({"resp_rate": 9}, "breathing rate"), ({"resp_rate": 151}, "breathing rate"), ({"feeding": ""}, "feeding"), ({"feeding": "ok"}, "feeding"),
                 ({"jaundice": "yellow"}, "jaundice"), ({"cord": "wet"}, "cord"), ({"convulsions": 1}, "yes or no"), ({"lethargy": "no"}, "yes or no"),
                 ({"chest_indrawing": None}, "yes or no"), ({"note": "x" * 301}, "300 characters"))
        for kw, words in cases:
            kw = dict(kw)
            self.assertIn(words, self.nrefused(self.check, pid, feeding=kw.pop("feeding", "well"), **kw))
        self.check(pid, on=iso(-10), weight_g=300, resp_rate=10, temp="34.0", note="x" * 300)
        self.check(pid, weight_g=7000, resp_rate=150, temp="43.0")
        for bad in (9999, "1", True):
            self.assertIn("was not found", self.nrefused(self.check, bad))
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = ?", (pid,))
        self.conn.commit()
        self.assertIn("date of birth", self.nrefused(self.check, pid))
        self.conn.execute("UPDATE patients SET dob = ?, anonymised_on = '2026-12-08' WHERE id = ?", (iso(-3), pid))
        self.conn.commit()
        self.assertIn("anonymised", self.nrefused(self.check, pid))
        other = self.conn.execute("SELECT id FROM patients WHERE clinic_id = 2").fetchone()[0]
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = ?", (iso(-3), other))
        self.conn.commit()
        self.assertIn("was not found", self.nrefused(self.check, other))

    def test_strike(self):
        pid = self.baby_record()
        k = self.check(pid, user="asst")
        self.assertIn("Only the person who recorded it", self.nrefused(NB.strike, self.conn, self.clinic, self.user("desk"), k, "duplicate"))
        self.assertIn("Pick why", self.nrefused(NB.strike, self.conn, self.clinic, self.user("asst"), k, "x"))
        self.assertIn("was not found", self.nrefused(NB.strike, self.conn, dict(self.other), self.user("asst"), k, "duplicate"))
        self.assertIn("was not found", self.nrefused(NB.strike, self.conn, self.clinic, self.user("asst"), 9999, "duplicate"))
        NB.strike(self.conn, self.clinic, self.user("asst"), k, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT void_reason, voided_at, voided_by FROM newborn_checks").fetchone()), ("duplicate", iso(0), self.user("asst")["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'newborn.strike'").fetchone()[0], "duplicate")
        self.assertIn("already struck out", self.nrefused(NB.strike, self.conn, self.clinic, self.user("dent"), k, "other"))


class Signs(Svc):
    def sign(self, **over):
        row = {"feeding": "well", "convulsions": 0, "lethargy": 0, "resp_rate": None, "chest_indrawing": 0, "temp_tenths": None}
        row.update(over)
        return NB.signs_of(row)

    def test_each_sign_and_its_edges(self):
        self.assertEqual(self.sign(), [])
        self.assertEqual(self.sign(feeding="difficult"), ["poor_feeding"])
        self.assertEqual(self.sign(feeding="not_feeding"), ["poor_feeding"])
        self.assertEqual(self.sign(convulsions=1), ["convulsions"])
        self.assertEqual(self.sign(lethargy=1), ["lethargy"])
        self.assertEqual(self.sign(resp_rate=59), [])
        self.assertEqual(self.sign(resp_rate=60), ["fast_breathing"])
        self.assertEqual(self.sign(chest_indrawing=1), ["indrawing"])
        self.assertEqual(self.sign(temp_tenths=374), [])
        self.assertEqual(self.sign(temp_tenths=375), ["hot"])
        self.assertEqual(self.sign(temp_tenths=355), [])
        self.assertEqual(self.sign(temp_tenths=354), ["cold"])
        self.assertEqual(self.sign(feeding="not_feeding", convulsions=1, lethargy=1, resp_rate=70, chest_indrawing=1, temp_tenths=380),
                         ["poor_feeding", "convulsions", "lethargy", "fast_breathing", "indrawing", "hot"])

    def test_the_babys_page_and_weight_change(self):
        pid = self.baby_record(ago=5, weight=3000)
        self.check(pid, on=iso(-3), weight_g=2850)
        k = self.check(pid, weight_g=3100, resp_rate=62)
        n = NB.for_baby(self.conn, self.clinic, pid, now=day())
        self.assertEqual((n["born"], n["day"], n["newborn"], n["birth_weight"], len(n["checks"])), (iso(-5), 5, True, 3000, 2))
        self.assertEqual([(c["change_g"], c["change_pct"]) for c in n["checks"]], [(100, 3.3), (-150, -5.0)])
        self.assertEqual((n["latest"]["id"], n["latest"]["signs"]), (k, ["fast_breathing"]))
        NB.strike(self.conn, self.clinic, self.user(), k, "wrong_value", now=day())
        self.assertNotEqual(NB.for_baby(self.conn, self.clinic, pid, now=day())["latest"]["id"], k)
        self.assertFalse(NB.for_baby(self.conn, self.clinic, pid, now=day(24))["newborn"])
        self.assertTrue(NB.for_baby(self.conn, self.clinic, pid, now=day(23))["newborn"])
        self.conn.execute("UPDATE patients SET dob = '2026-12-01' WHERE id = 2")
        self.assertEqual(NB.for_baby(self.conn, self.clinic, 2, now=day())["birth_weight"], None)

    def test_the_board(self):
        a = self.baby_record(ago=3)
        self.check(a, temp="35.0")
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 2")
        self.conn.commit()
        b = NB.board(self.conn, self.clinic, now=day())
        self.assertEqual([(r["patient_id"], r["latest"]["signs"]) for r in b["rows"]], [(a, ["cold"])])
        self.assertEqual((b["danger"], b["unchecked"]), (1, 0))
        self.assertEqual(NB.board(self.conn, self.clinic, now=day(25))["rows"][0]["patient_id"], a)
        self.assertEqual(NB.board(self.conn, self.clinic, now=day(26))["rows"], [])
        self.assertEqual(NB.board(self.conn, dict(self.other), now=day())["rows"], [])

    def test_the_board_counts_and_leaves_out_anonymised_babies(self):
        a = self.baby_record(ago=3)
        self.check(a)                                                     # checked, no signs
        twin = self.conn.execute("INSERT INTO births(clinic_id, patient_id, delivery_id, baby_order, sex, outcome, weight_g, apgar1, apgar5) "
                                 "SELECT clinic_id, patient_id, delivery_id, 2, 'male', 'live', 3000, 8, 9 FROM births WHERE baby_patient_id = ?", (a,)).lastrowid
        self.conn.commit()
        b = self.register(twin)                                           # not checked
        r = NB.board(self.conn, self.clinic, now=day())
        self.assertEqual((len(r["rows"]), r["danger"], r["unchecked"]), (2, 0, 1))
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-08' WHERE id = ?", (b,))
        self.conn.commit()
        self.assertEqual([x["patient_id"] for x in NB.board(self.conn, self.clinic, now=day())["rows"]], [a])


class DatabasePrivacy(Svc):
    def test_the_database_refuses_bad_rows(self):
        pid = self.baby_record()
        base = "INSERT INTO newborn_checks(clinic_id, patient_id, seen_on, day_of_life, feeding"
        for sql in (f"{base}) VALUES (1,{pid},'x',29,'well')", f"{base}) VALUES (1,{pid},'x',1,'ok')", f"{base}, weight_g) VALUES (1,{pid},'x',1,'well',299)",
                    f"{base}, resp_rate) VALUES (1,{pid},'x',1,'well',151)", f"{base}, jaundice) VALUES (1,{pid},'x',1,'well','yellow')",
                    f"{base}, cord) VALUES (1,{pid},'x',1,'well','wet')", f"{base}, lethargy) VALUES (1,{pid},'x',1,'well',2)",
                    f"{base}, void_reason) VALUES (1,{pid},'x',1,'well','duplicate')"):
            with self.subTest(sql=sql[-40:]):
                with self.assertRaises(Exception):
                    self.conn.execute(sql)
                self.conn.rollback()

    def test_privacy(self):
        self.assertIn("newborn_checks", privacy.DIRECT)
        pid = self.baby_record()
        self.check(pid, note="Private words")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], pid, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT note FROM newborn_checks").fetchone()[0], "")


class Pages(Svc):
    def test_record_and_see(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=(today - datetime.timedelta(days=275)).isoformat())
        d = M.record_delivery(self.conn, self.clinic, self.user(), 1, "vaginal", 300, [{"sex": "male", "outcome": "live", "weight_g": 3000, "apgar1": 8,
                              "apgar5": 9, "resuscitated": False}], delivered_at=(today - datetime.timedelta(days=2)).isoformat() + " 05:00")
        bid = self.conn.execute("SELECT id FROM births WHERE delivery_id = ?", (d,)).fetchone()[0]
        pid = M.register_baby(self.conn, self.clinic, self.user(), bid)
        self.conn.commit()
        dent = self.login("dent")
        self.assertIn(f"/antenatal/newborn/{pid}", self.page(dent, "/antenatal/patient/1"))
        self.assertIn(f"/antenatal/newborn/{pid}", self.page(dent, f"/immunisations/patient/{pid}"))
        self.assertIn("Record a newborn check", self.page(dent, f"/antenatal/newborn/{pid}"))
        self.post(dent, f"/antenatal/newborn/{pid}/check", {"seen_on": "", "weight": "2900", "temp": "37.8", "resp_rate": "", "feeding": "well",
                                                           "jaundice": "body", "cord": "clean", "lethargy": "1", "note": "<b>n</b>"})
        r = self.conn.execute("SELECT * FROM newborn_checks").fetchone()
        self.assertEqual((r["weight_g"], r["temp_tenths"], r["resp_rate"], r["jaundice"], r["lethargy"], r["convulsions"], r["day_of_life"]), (2900, 378, None, "body", 1, 0, 2))
        page = self.page(dent, f"/antenatal/newborn/{pid}")
        for word in ("Moves only when stimulated", "Temperature 37.5 or more", "Below the face", "-100 g (-3.3%) from birth", "&lt;b&gt;n&lt;/b&gt;"):
            self.assertIn(word, page)
        board = self.page(dent, "/antenatal/newborn")
        self.assertIn(f"/antenatal/newborn/{pid}", board)
        self.assertIn("/antenatal/newborn", self.page(dent, "/antenatal"))
        self.post(dent, f"/antenatal/newborn/check/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM newborn_checks").fetchone()[0], "duplicate")

    def test_bad_input_and_who_is_kept_out(self):
        pid = self.baby_record(ago=0)
        r = self.post(self.login("dent"), f"/antenatal/newborn/{pid}/check", {"feeding": "well", "weight": "abc"}, follow_redirects=True)
        self.assertIn("Give the weight as a whole number of grams from 300 to 7000.", r.get_data(as_text=True))
        self.assertNotEqual(self.login("desk").get("/antenatal/newborn").status_code, 200)
        self.assertEqual(self.post(self.login("dent"), "/antenatal/newborn/check/9999/strike", {"reason": "duplicate"}).status_code, 404)
        self.assertEqual(self.login("dent").get("/antenatal/newborn/9999").status_code, 404)
