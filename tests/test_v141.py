"""v0.141: the maternity early warning score (MEWS). Six readings for a woman who is pregnant or within 42 days of a birth recorded here, each scoring
0, 1 or 2 on the bands of the national MEWS for England (BMJ Medicine 2024, tables 2 and 3: only the pulse bands differ after birth), with the
contact and repeat prompts from the same paper. All data here is made up."""
import datetime

from tests.test_v119 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import maternity as M, merge, mews as MW, privacy

NORMAL = dict(resp_rate=16, spo2=98, temp_c="36.8", pulse=80, systolic=118, diastolic=74)


class Svc(Base):
    def reading(self, pid=1, user="dent", at=None, now=None, concern=False, **kw):
        v = {**NORMAL, **kw}
        r = MW.record(self.conn, self.clinic, self.user(user), pid, v["resp_rate"], v["spo2"], v["temp_c"], v["pulse"], v["systolic"], v["diastolic"],
                      concern=concern, at=at, now=now or day())
        self.conn.commit()
        return r

    def mrefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM mews_readings ORDER BY id")]
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM mews_readings ORDER BY id")], snap)
        return str(cm.exception)

    def score(self, period="antenatal", **kw):
        v = {**NORMAL, **kw}
        temp = v.pop("temp_c")
        return MW.score(period, v["resp_rate"], v["spo2"], int(round(float(temp) * 10)), v["pulse"], v["systolic"], v["diastolic"])


class Bands(Svc):
    def test_every_band_edge(self):
        cases = {"resp_rate": ((6, 2), (7, 1), (8, 1), (9, 0), (21, 0), (22, 1), (24, 1), (25, 2)),
                 "spo2": ((92, 2), (93, 1), (94, 1), (95, 0), (100, 0)),
                 "temp_c": (("34.8", 2), ("34.9", 1), ("35.5", 1), ("35.6", 0), ("37.2", 0), ("37.3", 1), ("37.5", 1), ("37.6", 2)),
                 "pulse": ((62, 2), (63, 1), (70, 1), (71, 0), (112, 0), (113, 1), (121, 1), (122, 2)),
                 "systolic": ((93, 2), (94, 1), (100, 1), (101, 0), (135, 0), (136, 1), (144, 1), (145, 2)),
                 "diastolic": ((56, 2), (57, 1), (61, 1), (62, 0), (88, 0), (89, 1), (96, 1), (97, 2))}
        key = {"temp_c": "temp_tenths"}
        for name, pairs in cases.items():
            for value, points in pairs:
                total, parts = self.score(**{name: value})
                self.assertEqual((parts[key.get(name, name)], total), (points, points), (name, value))

    def test_postnatal_pulse_bands(self):
        for value, points in ((50, 2), (51, 1), (57, 1), (58, 0), (98, 0), (99, 1), (107, 1), (108, 2)):
            self.assertEqual(self.score("postnatal", pulse=value)[1]["pulse"], points, value)
        self.assertEqual(self.score("antenatal", pulse=60)[1]["pulse"], 2)
        self.assertEqual(self.score("postnatal", pulse=60)[1]["pulse"], 0)
        self.assertEqual(self.score("antenatal", pulse=105)[1]["pulse"], 0)
        self.assertEqual(self.score("postnatal", pulse=105)[1]["pulse"], 1)

    def test_the_total_and_the_prompts(self):
        self.assertEqual(MW.score("antenatal", 25, 92, 376, 122, 145, 97)[0], 12)
        self.assertEqual(MW.prompts(0, False), {"contact": "", "repeat": ""})
        self.assertEqual(MW.prompts(0, True), {"contact": "midwife", "repeat": "60"})
        self.assertEqual(MW.prompts(1, False), {"contact": "midwife", "repeat": "30"})
        self.assertEqual(MW.prompts(2, False), {"contact": "clinician", "repeat": "30"})
        self.assertEqual(MW.prompts(4, True), {"contact": "clinician", "repeat": "30"})
        self.assertEqual(MW.prompts(5, False), {"contact": "clinician", "repeat": "15"})
        self.assertEqual(MW.prompts(7, False), {"contact": "clinician", "repeat": "15"})
        self.assertEqual(MW.prompts(8, False), {"contact": "clinician", "repeat": "continuous"})


class Record(Svc):
    def test_in_pregnancy(self):
        g = self.book(weeks=30)
        r = self.reading(pulse=118, systolic=140, concern=True, at=iso(0) + " 09:15")
        row = self.conn.execute("SELECT * FROM mews_readings WHERE id = ?", (r,)).fetchone()
        self.assertEqual((row["period"], row["pregnancy_id"], row["taken_at"], row["pulse"], row["temp_tenths"], row["concern"], row["score"], row["recorded_by"]),
                         ("antenatal", g, iso(0) + " 09:15", 118, 368, 1, 2, self.user()["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'mews.record'").fetchone()[0], "2")
        r2 = self.reading(temp_c="37")
        self.assertEqual(self.conn.execute("SELECT taken_at, temp_tenths FROM mews_readings WHERE id = ?", (r2,)).fetchone()[:], (iso(0) + " 10:00", 370))

    def test_after_birth(self):
        self.born(ago=10)
        d = self.conn.execute("SELECT pregnancy_id FROM deliveries").fetchone()[0]
        r = self.reading(pulse=105)
        row = self.conn.execute("SELECT period, pregnancy_id, score FROM mews_readings WHERE id = ?", (r,)).fetchone()
        self.assertEqual(row[:], ("postnatal", d, 1))
        self.reading(at=iso(-10) + " 07:00")                            # the birth was at 06:00 that day
        self.assertIn("42 days", self.mrefused(MW.record, self.conn, self.clinic, self.user(), 1, 16, 98, "36.8", 80, 118, 74, now=day(33)))
        self.reading(now=day(32))                                       # day 42 after birth
        self.assertIn("42 days", self.mrefused(MW.record, self.conn, self.clinic, self.user(), 1, 16, 98, "36.8", 80, 118, 74, at=iso(-11) + " 10:00"))

    def test_who_can_have_a_score(self):
        self.assertIn("42 days", self.mrefused(MW.record, self.conn, self.clinic, self.user(), 1, 16, 98, "36.8", 80, 118, 74, now=day()))
        self.conn.execute("UPDATE patients SET gender = 'Male' WHERE id = 1")
        self.assertIn("male", self.mrefused(MW.record, self.conn, self.clinic, self.user(), 1, 16, 98, "36.8", 80, 118, 74, now=day()))
        for pid in (9999, 3, "1", True):
            self.assertIn("not found", self.mrefused(MW.record, self.conn, self.clinic, self.user(), pid, 16, 98, "36.8", 80, 118, 74, now=day()))
        self.conn.execute("UPDATE patients SET gender = 'Female', anonymised_on = ? WHERE id = 1", (iso(0),))
        self.assertIn("anonymised", self.mrefused(MW.record, self.conn, self.clinic, self.user(), 1, 16, 98, "36.8", 80, 118, 74, now=day()))

    def test_readings_are_checked(self):
        self.book(weeks=30)
        bad = (("resp_rate", 0, "breathing"), ("resp_rate", 81, "breathing"), ("resp_rate", True, "breathing"), ("resp_rate", "16", "breathing"),
               ("spo2", 49, "oxygen"), ("spo2", 101, "oxygen"), ("temp_c", "29.9", "temperature"), ("temp_c", "45.1", "temperature"),
               ("temp_c", "36,8", "temperature"), ("temp_c", "36.85", "temperature"), ("temp_c", None, "temperature"), ("pulse", 19, "pulse"),
               ("pulse", 301, "pulse"), ("systolic", 39, "top blood"), ("systolic", 301, "top blood"), ("diastolic", 19, "lower blood"),
               ("diastolic", 118, "lower blood"), ("diastolic", 201, "lower blood"))
        for name, value, words in bad:
            v = {**NORMAL, name: value}
            msg = self.mrefused(MW.record, self.conn, self.clinic, self.user(), 1, v["resp_rate"], v["spo2"], v["temp_c"], v["pulse"], v["systolic"], v["diastolic"], now=day())
            self.assertIn(words, msg.lower(), (name, value))
        self.assertIn("yes or no", self.mrefused(MW.record, self.conn, self.clinic, self.user(), 1, 16, 98, "36.8", 80, 118, 74, concern=1, now=day()))
        self.reading(resp_rate=1, spo2=50, temp_c="30.0", pulse=20, systolic=300, diastolic=200)
        self.reading(resp_rate=80, spo2=100, temp_c="45", pulse=300, systolic=40, diastolic=20)

    def test_the_time(self):
        self.book(weeks=30)
        for at, words in ((iso(0) + " 10:01", "future"), ("today", "2026-12-31 14:30"), (iso(0), "2026-12-31 14:30"), (iso(0) + " 9:00", "2026-12-31 14:30"),
                          (5, "2026-12-31 14:30")):
            self.assertIn(words, self.mrefused(MW.record, self.conn, self.clinic, self.user(), 1, 16, 98, "36.8", 80, 118, 74, at=at, now=day()))
        r = self.reading(at=iso(0) + "T08:05")
        self.assertEqual(self.conn.execute("SELECT taken_at FROM mews_readings WHERE id = ?", (r,)).fetchone()[0], iso(0) + " 08:05")
        self.reading(at=iso(0) + " 10:00", now=day() + datetime.timedelta(seconds=40))


class Strike(Svc):
    def test_strike(self):
        self.book(weeks=30)
        r = self.reading(user="asst", resp_rate=25)
        self.assertIn("recorded it", self.mrefused(MW.strike, self.conn, self.clinic, self.user("desk"), r, "duplicate", now=day()))
        self.assertIn("from the list", self.mrefused(MW.strike, self.conn, self.clinic, self.user("asst"), r, "nope", now=day()))
        self.assertIn("not found", self.mrefused(MW.strike, self.conn, self.clinic, self.user("asst"), 9999, "duplicate", now=day()))
        MW.strike(self.conn, self.clinic, self.user("dent"), r, "wrong_value", now=day())
        self.conn.commit()
        row = self.conn.execute("SELECT void_reason, voided_at, voided_by FROM mews_readings WHERE id = ?", (r,)).fetchone()
        self.assertEqual(row[:], ("wrong_value", iso(0), self.user("dent")["id"]))
        self.assertIn("not found", self.mrefused(MW.strike, self.conn, self.clinic, self.user(), r, "duplicate", now=day()))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'mews.strike'").fetchone()[0], "wrong_value")
        m = MW.for_patient(self.conn, self.clinic, 1, now=day())
        self.assertEqual((len(m["rows"]), m["latest"], m["period"]), (1, None, "antenatal"))

    def test_for_patient(self):
        self.book(weeks=30)
        self.reading(at=iso(0) + " 08:00", pulse=125)
        self.reading(at=iso(0) + " 09:00", temp_c="37.4")
        m = MW.for_patient(self.conn, self.clinic, 1, now=day())
        self.assertEqual([r["taken_at"] for r in m["rows"]], [iso(0) + " 09:00", iso(0) + " 08:00"])
        l = m["latest"]
        self.assertEqual((l["score"], l["temp"], l["parts"]["temp_tenths"], l["prompts"]), (1, "37.4", 1, {"contact": "midwife", "repeat": "30"}))


class Watch(Svc):
    def test_who_is_listed(self):
        self.book(weeks=30)
        self.conn.execute("UPDATE patients SET gender = 'Female', dob = '1995-01-01' WHERE id = 2")
        self.conn.commit()
        self.book(weeks=20, pid=2)
        self.reading(pid=1, at=iso(0) + " 08:00", pulse=125, systolic=150)          # 4, then a calm reading replaces it
        self.reading(pid=1, at=iso(0) + " 09:00")
        self.assertEqual(MW.watch(self.conn, self.clinic, now=day())["rows"], [])
        self.reading(pid=1, at=iso(0) + " 09:30", concern=True)                     # 0 with a concern: the midwife, hourly
        self.reading(pid=2, at=iso(0) + " 09:10", resp_rate=26)
        rows = MW.watch(self.conn, self.clinic, now=day())["rows"]
        self.assertEqual([(r["patient_id"], r["score"], r["prompts"]["contact"]) for r in rows], [(2, 2, "clinician"), (1, 0, "midwife")])
        self.assertEqual(rows[1]["name"], "Ama Mensah")
        self.assertEqual([r["patient_id"] for r in MW.watch(self.conn, self.clinic, now=day() + datetime.timedelta(hours=23, minutes=30))["rows"]], [1])
        self.assertEqual(MW.watch(self.conn, self.clinic, now=day() + datetime.timedelta(hours=23, minutes=31))["rows"], [])
        last = self.conn.execute("SELECT id FROM mews_readings WHERE patient_id = 2").fetchone()[0]
        MW.strike(self.conn, self.clinic, self.user(), last, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual([r["patient_id"] for r in MW.watch(self.conn, self.clinic, now=day())["rows"]], [1])
        self.assertEqual(MW.watch(self.conn, self.other, now=day())["rows"], [])
        self.conn.execute("UPDATE patients SET anonymised_on = ? WHERE id = 1", (iso(0),))
        self.assertEqual(MW.watch(self.conn, self.clinic, now=day())["rows"], [])

    def test_a_struck_newer_set_does_not_hide_the_older_one(self):
        self.book(weeks=30)
        self.reading(at=iso(0) + " 09:00", resp_rate=26)
        r = self.reading(at=iso(0) + " 09:30")
        MW.strike(self.conn, self.clinic, self.user(), r, "wrong_value", now=day())
        self.conn.commit()
        self.assertEqual([x["score"] for x in MW.watch(self.conn, self.clinic, now=day())["rows"]], [2])

    def test_same_time_ties_go_to_the_newest(self):
        self.book(weeks=30)
        self.reading(at=iso(0) + " 09:00", resp_rate=26)
        self.reading(at=iso(0) + " 09:00")
        self.assertEqual(MW.watch(self.conn, self.clinic, now=day())["rows"], [])


class Database(Svc):
    def test_checks(self):
        g = self.book(weeks=30)
        base = "INSERT INTO mews_readings(clinic_id, patient_id, period, pregnancy_id, taken_at, resp_rate, spo2, temp_tenths, pulse, systolic, diastolic, score"
        ok = (1, 1, "antenatal", g, iso(0) + " 08:00", 16, 98, 368, 80, 118, 74, 0)
        self.conn.execute(base + ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ok)
        self.conn.commit()
        bad = [dict(enumerate(ok)) for _ in range(5)]
        bad[0][2] = "labour"
        bad[1][10] = 118
        bad[2][11] = 13
        bad[3][7] = 299
        bad[4][6] = 101
        for b in bad:
            with self.assertRaises(Exception):
                self.conn.execute(base + ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", tuple(b[i] for i in range(12)))
            self.conn.rollback()
        for extra, vals in ((", void_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", ("duplicate",)), (", voided_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (iso(0),)),
                            (", void_reason, voided_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("nope", iso(0)))):
            with self.assertRaises(Exception):
                self.conn.execute(base + extra, ok + vals)
            self.conn.rollback()

    def test_privacy_and_merge(self):
        self.assertIn("mews_readings", privacy.DIRECT)
        self.conn.execute("UPDATE patients SET gender = 'Female', dob = '1995-01-01' WHERE id = 2")
        self.conn.commit()
        self.book(weeks=30, pid=2)
        self.reading(pid=2)
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT patient_id FROM mews_readings").fetchone()[0], 1)
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM mews_readings").fetchone()[0], 1)


class Pages(Svc):
    def test_record_and_see(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=(today - datetime.timedelta(days=200)).isoformat())
        self.conn.commit()
        dent = self.login("dent")
        self.assertIn("/antenatal/mews/1", self.page(dent, "/antenatal/patient/1"))
        self.assertIn("/antenatal/mews", self.page(dent, "/antenatal"))
        page = self.page(dent, "/antenatal/mews/1")
        for word in ("Record the readings", "Pregnancy", "No scores are recorded."):
            self.assertIn(word, page)
        self.post(dent, "/antenatal/mews/1", {"at": "", "resp_rate": "26", "spo2": "93", "temp": "37.4", "pulse": "80", "systolic": "118", "diastolic": "74", "concern": "1"})
        row = self.conn.execute("SELECT score, concern, spo2 FROM mews_readings").fetchone()
        self.assertEqual(row[:], (4, 1, 93))
        page = self.page(dent, "/antenatal/mews/1")
        for word in ("Latest score: 4", "Contact a clinician (more senior as the score rises)", "Repeat the readings every 30 minutes", "Breathing rate 2"):
            self.assertIn(word, page)
        self.assertIn("Ama Mensah", self.page(dent, "/antenatal/mews"))
        r = self.post(dent, "/antenatal/mews/1", {"resp_rate": "x", "spo2": "93", "temp": "37.4", "pulse": "80", "systolic": "118", "diastolic": "74"}, follow_redirects=True)
        self.assertIn("Give the breathing rate as a whole number", r.get_data(as_text=True))
        rid = self.conn.execute("SELECT id FROM mews_readings").fetchone()[0]
        self.post(dent, f"/antenatal/mews/reading/{rid}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM mews_readings").fetchone()[0], "duplicate")
        self.assertIn("No woman has a score to act on", self.page(dent, "/antenatal/mews"))
        self.assertEqual(self.post(dent, "/antenatal/mews/reading/9999/strike", {"reason": "duplicate"}).status_code, 404)
        self.assertEqual(dent.get("/antenatal/mews/9999").status_code, 404)
        desk = self.login("desk")
        self.assertNotEqual(desk.get("/antenatal/mews/1").status_code, 200)
        self.assertIn("The maternity score is for a pregnancy going on", self.page(dent, "/antenatal/mews/2"))
