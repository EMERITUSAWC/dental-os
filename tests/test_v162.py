"""v0.162: the anaesthetic record for a theatre case: assessment with consent, equipment check, start only after both and with the person in
theatre, readings (SpO2 and heart rate always; blood pressure at least every five minutes), drugs, end with complications, handover with a pain
score; gaps without a blood pressure shown; report (WHO-WFSA standards, 2018). All data here is made up."""
from tests.test_v87 import Svc as Base, mins, stamp, DAY
from dental_os.services import anaesthesia as AN, privacy, theatre as T, visits as V


class Svc(Base):
    def in_theatre(self, start=60):
        cid = self.book(start=start, minutes=60)
        self.here(1, at=start - 20)
        self.step("bring_in", cid, start - 10)
        self.conn.commit()
        return cid

    def ready(self, cid, at=40):
        AN.assess(self.conn, self.clinic, self.user("dent"), cid, 2, False, False, True, "general", "Fit", stamp(mins(at)), now=mins(at))
        AN.check(self.conn, self.clinic, self.user("asst"), cid, stamp(mins(at + 1)), now=mins(at + 1))
        self.conn.commit()

    def started(self, at=55):
        cid = self.in_theatre()
        self.ready(cid)
        AN.start(self.conn, self.clinic, self.user("dent"), cid, stamp(mins(at)), now=mins(at))
        self.conn.commit()
        return cid

    def read(self, cid, at, spo2=98, hr=80, sbp=120, dbp=70, **kw):
        r = AN.add_reading(self.conn, self.clinic, self.user("asst"), cid, spo2, hr, sbp, dbp, at=stamp(mins(at)), now=mins(at + 1), **kw)
        self.conn.commit()
        return r

    def arefused(self, fn, *a, **kw):
        tabs = ("anaesthetic_records", "anaesthetic_readings", "anaesthetic_drugs")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", mins(300))
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Assessment(Svc):
    def test_assess_and_change(self):
        cid = self.book(start=60)
        self.conn.commit()
        d = self.user("dent")
        self.assertIn("clinical staff", self.arefused(AN.assess, self.user("desk"), cid, 2, False, False, True, "general"))
        for args, words in (((9999, 2, False, False, True, "general"), "not found"), ((cid, 7, False, False, True, "general"), "ASA"),
                            ((cid, "2", False, False, True, "general"), "ASA"), ((cid, 2, False, False, False, "general"), "Consent"),
                            ((cid, 2, False, False, "yes", "general"), "Consent"), ((cid, 2, False, False, True, "gas"), "plan"),
                            ((cid, 2, False, False, True, "general", "x" * 301), "300 characters"),
                            ((cid, 2, False, False, True, "general", "", stamp(mins(400))), "future")):
            self.assertIn(words, self.arefused(AN.assess, d, *args))
        rid = AN.assess(self.conn, self.clinic, d, cid, 3, True, True, True, "spinal", "  Asthma  ", None, now=mins(10))
        self.conn.commit()
        row = self.conn.execute("SELECT * FROM anaesthetic_records").fetchone()
        self.assertEqual((row["asa"], row["emergency"], row["airway_difficult"], row["plan"], row["plan_note"], row["assessed_at"]),
                         (3, 1, 1, "spinal", "Asthma", stamp(mins(10))))
        self.assertEqual(AN.assess(self.conn, self.clinic, d, cid, 2, False, False, True, "general", "", None, now=mins(20)), rid)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT asa, emergency, plan FROM anaesthetic_records").fetchone()[:], (2, 0, "general"))
        self.assertEqual(self.count("anaesthetic_records"), 1)
        x = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=200)
        T.cancel(self.conn, self.clinic, self.user(), x, "no_bed", now=mins(1))
        self.conn.commit()
        self.assertIn("cancelled", self.arefused(AN.assess, d, x, 2, False, False, True, "general"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'anaesthesia.assess'").fetchone()[0], "")

    def test_order_before_the_start(self):
        cid = self.book(start=60)
        self.conn.commit()
        d = self.user("dent")
        self.assertIn("assessment first", self.arefused(AN.check, d, cid))
        self.assertIn("assessment first", self.arefused(AN.start, d, cid))
        AN.assess(self.conn, self.clinic, d, cid, 2, False, False, True, "general", now=mins(5))
        self.conn.commit()
        self.assertIn("Check the equipment", self.arefused(AN.start, d, cid))
        self.assertIn("clinical staff", self.arefused(AN.check, self.user("desk"), cid))
        AN.check(self.conn, self.clinic, d, cid, now=mins(6))
        self.conn.commit()
        self.assertIn("must be in theatre", self.arefused(AN.start, d, cid, stamp(mins(50))))
        self.here(1, at=40)
        self.step("bring_in", cid, 50)
        self.conn.commit()
        self.assertIn("before the person came", self.arefused(AN.start, d, cid, stamp(mins(49))))
        self.assertIn("future", self.arefused(AN.start, d, cid, stamp(mins(400))))
        self.assertIn("2026-12-31 14:30", self.arefused(AN.start, d, cid, "10am"))
        AN.check(self.conn, self.clinic, d, cid, stamp(mins(52)), now=mins(52))
        self.conn.commit()
        self.assertIn("before the assessment and the check", self.arefused(AN.start, d, cid, stamp(mins(51))))
        AN.start(self.conn, self.clinic, d, cid, stamp(mins(55)), now=mins(60))
        self.conn.commit()
        row = self.conn.execute("SELECT induced_at, induced_by FROM anaesthetic_records").fetchone()
        self.assertEqual(tuple(row), (stamp(mins(55)), d["id"]))
        self.assertIn("already started", self.arefused(AN.start, d, cid, stamp(mins(56))))
        self.assertIn("no longer change", self.arefused(AN.assess, d, cid, 2, False, False, True, "general"))
        self.assertIn("check comes before", self.arefused(AN.check, d, cid))


class Readings(Svc):
    def test_readings_and_drugs(self):
        a = self.user("asst")
        x = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=200)
        AN.assess(self.conn, self.clinic, a, x, 1, False, False, True, "general", now=mins(5))
        self.conn.commit()
        self.assertIn("Start the anaesthetic", self.arefused(AN.add_reading, a, x, 98, 80, at=stamp(mins(60))))
        self.assertIn("Start the anaesthetic", self.arefused(AN.add_drug, a, x, "x", "1", at=stamp(mins(60))))
        self.assertIn("Start the anaesthetic", self.arefused(AN.end, a, x, "", stamp(mins(60))))
        cid = self.started()
        self.assertIn("clinical staff", self.arefused(AN.add_reading, self.user("desk"), cid, 98, 80, at=stamp(mins(60))))
        for args, words in (((None, 80), "saturation"), ((49, 80), "saturation"), ((101, 80), "saturation"), (("98", 80), "saturation"),
                            ((98, None), "heart rate"), ((98, 19), "heart rate"), ((98, 251), "heart rate"),
                            ((98, 80, 120, None), "both"), ((98, 80, None, 70), "both"), ((98, 80, 39, 30), "systolic"), ((98, 80, 120, 19), "diastolic"),
                            ((98, 80, 120, 120), "below the systolic"), ((98, 80, None, None, 151), "carbon dioxide"),
                            ((98, 80, None, None, None, "hot"), "temperature"), ((98, 80, None, None, None, 29.9), "temperature"),
                            ((98, 80, None, None, None, 45.1), "temperature")):
            self.assertIn(words, self.arefused(AN.add_reading, a, cid, *args, at=stamp(mins(60))))
        self.assertIn("before the anaesthetic started", self.arefused(AN.add_reading, a, cid, 98, 80, at=stamp(mins(54))))
        self.read(cid, 56, etco2=35, temp="36.64")
        row = self.conn.execute("SELECT spo2, heart_rate, systolic, diastolic, etco2, temp FROM anaesthetic_readings").fetchone()
        self.assertEqual(tuple(row), (98, 80, 120, 70, 35, 36.6))
        self.read(cid, 57, sbp=None, dbp=None)
        self.assertIn("already a reading", self.arefused(AN.add_reading, a, cid, 98, 80, at=stamp(mins(57))))
        self.assertIn("Give the drug and the dose", self.arefused(AN.add_drug, a, cid, "Propofol", " ", at=stamp(mins(58))))
        self.assertIn("60 characters", self.arefused(AN.add_drug, a, cid, "x" * 61, "1", at=stamp(mins(58))))
        self.assertIn("30 characters", self.arefused(AN.add_drug, a, cid, "x", "1" * 31, at=stamp(mins(58))))
        self.assertIn("clinical staff", self.arefused(AN.add_drug, self.user("desk"), cid, "x", "1", at=stamp(mins(58))))
        AN.add_drug(self.conn, self.clinic, a, cid, "  Propofol ", " 150 mg ", at=stamp(mins(58)), now=mins(59))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT drug, dose FROM anaesthetic_drugs").fetchone()[:], ("Propofol", "150 mg"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action IN ('anaesthesia.reading', 'anaesthesia.drug') AND detail = ''").fetchone()[0], 3)

    def test_gaps(self):
        cid = self.started(at=55)
        self.read(cid, 60)
        self.read(cid, 62, sbp=None, dbp=None)
        self.read(cid, 68)
        g = AN.for_case(self.conn, self.clinic, cid, now=mins(70))
        self.assertEqual(g["gaps"], [(stamp(mins(60)), stamp(mins(68)), 8)])
        self.assertEqual(AN.for_case(self.conn, self.clinic, cid, now=mins(73))["gaps"], [(stamp(mins(60)), stamp(mins(68)), 8)])
        self.assertEqual(len(AN.for_case(self.conn, self.clinic, cid, now=mins(74))["gaps"]), 2)
        self.assertEqual(AN.bp_gaps([], stamp(mins(0)), stamp(mins(5))), [])
        self.assertEqual(AN.bp_gaps([], stamp(mins(0)), stamp(mins(6))), [(stamp(mins(0)), stamp(mins(6)), 6)])


class EndAndHandover(Svc):
    def test_end_and_handover(self):
        cid = self.started(at=55)
        d, a = self.user("dent"), self.user("asst")
        self.assertIn("End the anaesthetic first", self.arefused(AN.handover, d, cid, a["id"], 2))
        self.read(cid, 70)
        self.assertIn("before the last reading", self.arefused(AN.end, d, cid, "", stamp(mins(69))))
        self.assertIn("before the start", self.arefused(AN.end, d, cid, "", stamp(mins(54))))
        self.assertIn("500 characters", self.arefused(AN.end, d, cid, "x" * 501, stamp(mins(80))))
        self.assertIn("clinical staff", self.arefused(AN.end, self.user("desk"), cid, "", stamp(mins(80))))
        AN.end(self.conn, self.clinic, d, cid, "  Low blood pressure, treated  ", stamp(mins(80)), now=mins(90))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT emerged_at, complications FROM anaesthetic_records").fetchone()[:], (stamp(mins(80)), "Low blood pressure, treated"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'anaesthesia.end'").fetchone()[0], "complications")
        self.assertIn("already ended", self.arefused(AN.end, d, cid, "", stamp(mins(81))))
        self.assertIn("after the anaesthetic ended", self.arefused(AN.add_reading, a, cid, 98, 80, at=stamp(mins(81))))
        for args, words in (((d["id"], 2), "someone else"), ((9999, 2), "clinical staff taking over"), ((self.user("desk")["id"], 2), "clinical staff taking over"),
                            ((self.user("mgr2")["id"], 2), "clinical staff taking over"), ((a["id"], 11), "pain score"), ((a["id"], -1), "pain score"),
                            ((a["id"], "2"), "pain score"), ((a["id"], 2, stamp(mins(79))), "before the anaesthetic ended")):
            self.assertIn(words, self.arefused(AN.handover, d, cid, *args))
        AN.handover(self.conn, self.clinic, d, cid, a["id"], 3, stamp(mins(85)), now=mins(90))
        self.conn.commit()
        r = AN.for_case(self.conn, self.clinic, cid, now=mins(90))
        self.assertEqual((r["record"]["handed_to_name"], r["record"]["pain_score"], r["missing"]), (a["display_name"], 3, []))
        self.assertIn("already been handed over", self.arefused(AN.handover, d, cid, a["id"], 2))

    def test_missing(self):
        cid = self.book(start=60)
        self.assertEqual(AN.for_case(self.conn, self.clinic, cid, now=mins(0))["missing"], ["assessment", "check", "start", "end", "handover"])
        AN.assess(self.conn, self.clinic, self.user(), cid, 1, False, False, True, "local", now=mins(1))
        self.conn.commit()
        self.assertEqual(AN.for_case(self.conn, self.clinic, cid, now=mins(1))["missing"], ["check", "start", "end", "handover"])


class Report(Svc):
    def test_report(self):
        cid = self.started(at=55)
        for t in (56, 61, 66):
            self.read(cid, t)
        AN.end(self.conn, self.clinic, self.user(), cid, "", stamp(mins(70)), now=mins(70))
        AN.handover(self.conn, self.clinic, self.user(), cid, self.user("asst")["id"], 1, stamp(mins(72)), now=mins(72))
        for name, t in (("sign_in", 50), ("time_out", 56), ("start", 57), ("end", 67), ("sign_out", 68), ("patient_out", 73)):
            self.step(name, cid, t)
        self.conn.commit()
        r = AN.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual(r, {"done": 1, "recorded": 1, "complete": 1, "no_gap": 1, "handed_over": 1, "complications": 0})
        self.conn.execute("UPDATE anaesthetic_readings SET systolic = NULL, diastolic = NULL WHERE at = ?", (stamp(mins(61)),))
        self.conn.execute("UPDATE anaesthetic_records SET complications = 'Vomiting'")
        self.conn.commit()
        r = AN.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["no_gap"], r["complications"]), (0, 1))
        self.assertEqual(AN.report(self.conn, self.other, DAY, DAY)["done"], 0)
        for s_, e_, words in (("x", DAY, "2026-12-31"), (DAY, "2026-12-07", "before the start"), ("2025-12-06", DAY, "one year")):
            with self.assertRaises(T.TheatreError) as cm:
                AN.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))


class Database(Svc):
    def test_checks_and_privacy(self):
        cid = self.started()
        for sql in ("UPDATE anaesthetic_records SET consent = 0", "UPDATE anaesthetic_records SET asa = 7", "UPDATE anaesthetic_records SET checked_at = NULL",
                    "UPDATE anaesthetic_records SET emerged_at = '2026-12-08 09:00'", "UPDATE anaesthetic_records SET pain_score = 3",
                    f"INSERT INTO anaesthetic_readings(clinic_id, record_id, at, spo2, heart_rate, systolic, recorded_by) VALUES (1, 1, '2026-12-08 11:00', 98, 80, 120, 1)"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        self.assertEqual(privacy.CHILD["anaesthetic_records"], ("case_id", "theatre_cases"))
        self.assertEqual(privacy.CHILD["anaesthetic_readings"], ("record_id", "anaesthetic_records"))
        self.assertEqual(privacy.CHILD["anaesthetic_drugs"], ("record_id", "anaesthetic_records"))
        AN.end(self.conn, self.clinic, self.user(), cid, "Private words", stamp(mins(70)), now=mins(70))
        for name, t in (("sign_in", 50), ("time_out", 56), ("start", 57), ("end", 67), ("sign_out", 68), ("patient_out", 73)):
            self.step(name, cid, t)
        V.finish(self.conn, self.clinic, 1, self.conn.execute("SELECT id FROM visits WHERE patient_id = 1 AND status = 'in'").fetchone()[0], "home", now=mins(90))
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT plan_note, complications FROM anaesthetic_records").fetchone()[:], ("", ""))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = (now - __import__("datetime").timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
        cid = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Hernia repair", "elective", self.surgeon, start, 60,
                     now=now - __import__("datetime").timedelta(minutes=60))
        self.conn.commit()
        dent = self.login("dent")
        self.assertIn(f"/theatre/case/{cid}/anaesthesia", self.page(dent, "/theatre/patient/1"))
        self.assertIn("/theatre/anaesthesia-report", self.page(dent, "/theatre?date=" + start[:10]))
        page = self.page(dent, f"/theatre/case/{cid}/anaesthesia")
        self.assertIn("Save the assessment", page)
        bad = self.post(dent, f"/theatre/case/{cid}/anaesthesia/assess", {"asa": "2", "plan": "general"}, follow_redirects=True)
        self.assertIn("Consent must be taken", bad.get_data(as_text=True))
        self.post(dent, f"/theatre/case/{cid}/anaesthesia/assess", {"asa": "2", "plan": "general", "consent": "1", "airway": "1", "note": "<b>x</b>"})
        self.post(dent, f"/theatre/case/{cid}/anaesthesia/check", {})
        page = self.page(dent, f"/theatre/case/{cid}/anaesthesia")
        for word in ("difficult airway", "&lt;b&gt;x&lt;/b&gt;", "Start the anaesthetic"):
            self.assertIn(word, page)
        V = __import__("dental_os.services.visits", fromlist=["x"])
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=now - __import__("datetime").timedelta(minutes=50))
        T.bring_in(self.conn, self.clinic, self.user(), cid, now=now - __import__("datetime").timedelta(minutes=5))
        self.conn.commit()
        self.post(dent, f"/theatre/case/{cid}/anaesthesia/start", {"at": ""})
        self.assertIsNotNone(self.conn.execute("SELECT induced_at FROM anaesthetic_records").fetchone()[0])
        self.post(dent, f"/theatre/case/{cid}/anaesthesia/reading", {"spo2": "97", "heart_rate": "88", "systolic": "118", "diastolic": "72"})
        self.post(dent, f"/theatre/case/{cid}/anaesthesia/drug", {"drug": "<i>Ketamine</i>", "dose": "50 mg"})
        page = self.page(dent, f"/theatre/case/{cid}/anaesthesia")
        for word in ("118/72", "&lt;i&gt;Ketamine&lt;/i&gt;", "End the anaesthetic"):
            self.assertIn(word, page)
        self.post(dent, f"/theatre/case/{cid}/anaesthesia/end", {"complications": ""})
        asst = self.user("asst")
        page = self.page(dent, f"/theatre/case/{cid}/anaesthesia")
        self.assertIn(f'<option value="{asst["id"]}">', page)
        for other in (self.user("desk"), self.user("dent")):
            self.assertNotIn(f'<option value="{other["id"]}">', page)
        self.post(dent, f"/theatre/case/{cid}/anaesthesia/handover", {"to_user": str(asst["id"]), "pain": "2"})
        self.assertIn("pain 2 out of 10", self.page(dent, f"/theatre/case/{cid}/anaesthesia"))
        self.assertIn("With an anaesthetic record", self.page(dent, "/theatre/anaesthesia-report"))
        self.assertIn("one year or less", self.page(dent, "/theatre/anaesthesia-report?start=2020-01-01&end=2026-12-31"))
        for url in ("/theatre/case/9999/anaesthesia/assess", "/theatre/case/9999/anaesthesia/check", "/theatre/case/9999/anaesthesia/start",
                    "/theatre/case/9999/anaesthesia/reading", "/theatre/case/9999/anaesthesia/drug", "/theatre/case/9999/anaesthesia/end",
                    "/theatre/case/9999/anaesthesia/handover"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertEqual(dent.get("/theatre/case/9999/anaesthesia").status_code, 404)
        self.assertNotEqual(self.login("desk").get(f"/theatre/case/{cid}/anaesthesia").status_code, 200)


class Gaps(Svc):
    def test_done_case_and_odd_values(self):
        d = self.user("dent")
        cid = self.in_theatre()
        self.assertIn("ASA", self.arefused(AN.assess, d, cid, True, False, False, True, "general"))
        for name, t in (("sign_in", 50), ("time_out", 56), ("start", 57), ("end", 67), ("sign_out", 68), ("patient_out", 73)):
            self.step(name, cid, t)
        self.conn.commit()
        self.assertIn("left the theatre", self.arefused(AN.assess, d, cid, 2, False, False, True, "general"))
        self.assertEqual(self.count("anaesthetic_records"), 0)

    def test_start_after_a_later_assessment(self):
        d = self.user("dent")
        cid = self.in_theatre()
        self.ready(cid, at=40)
        AN.assess(self.conn, self.clinic, d, cid, 3, False, False, True, "general", "", stamp(mins(53)), now=mins(53))
        self.conn.commit()
        self.assertIn("before the assessment and the check", self.arefused(AN.start, d, cid, stamp(mins(52))))
        AN.start(self.conn, self.clinic, d, cid, stamp(mins(54)), now=mins(54))
        self.conn.commit()

    def test_handover_to_inactive_and_unordered_readings(self):
        cid = self.started(at=55)
        AN.end(self.conn, self.clinic, self.user("dent"), cid, "", stamp(mins(60)), now=mins(60))
        self.conn.execute("UPDATE users SET active = 0 WHERE username = 'asst'")
        self.conn.commit()
        self.assertIn("clinical staff taking over", self.arefused(AN.handover, self.user("dent"), cid, self.user("asst")["id"], 2))
        readings = [{"at": stamp(mins(8)), "systolic": 120}, {"at": stamp(mins(3)), "systolic": 120}]
        self.assertEqual(AN.bp_gaps(readings, stamp(mins(0)), stamp(mins(10))), [])

    def test_report_counts_only_finished_parts(self):
        cid = self.started(at=55)
        for name, t in (("sign_in", 50), ("time_out", 56), ("start", 57), ("end", 67), ("sign_out", 68), ("patient_out", 73)):
            self.step(name, cid, t)
        other = self.book(pid=2, theatre=self.t2, surgeon=self.second, start=200)
        AN.assess(self.conn, self.clinic, self.user("dent"), other, 2, False, False, True, "general", now=mins(10))
        self.conn.commit()
        r = AN.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["done"], r["recorded"], r["complete"], r["handed_over"], r["complications"]), (1, 1, 0, 0, 0))
