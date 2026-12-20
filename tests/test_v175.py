"""v0.175: surgical counts for a theatre case. Swabs, sharps and instruments: one baseline, items added, closing counts at set points, each
made by two people; a closing count is correct when it equals the baseline plus what was added; a wrong one is followed by a correct count or
resolved by a dentist or a manager; once a baseline exists the sign out check waits for that (WHO Surgical Safety Checklist sign out;
Pennsylvania Patient Safety Authority advisory on retained surgical items). All data here is made up."""
from tests.test_v87 import Svc as Base, mins, stamp
from dental_os.services import privacy, surgicalcounts as SC, theatre as T

N = {"swabs": 10, "sharps": 5, "instruments": 20}


def nums(**kw):
    out = dict(N)
    out.update(kw)
    return out


class Svc(Base):
    def in_theatre(self, start=60):
        cid = self.book(start=start, minutes=60)
        self.here(1, at=start - 20)
        self.step("bring_in", cid, start - 10)
        self.conn.commit()
        return cid

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def rec(self, cid, kind, values=None, stage="", who="asst", other="dent", at=70):
        n = SC.record(self.conn, self.clinic, self.user(who), cid, kind, values or dict(N), self.user(other)["id"], stage, stamp(mins(at)), now=mins(at + 1))
        self.conn.commit()
        return n

    def rec_raw(self, cid, values):
        """A wrong closing count written in directly, as if it had been recorded before the sign out."""
        n = self.conn.execute("""INSERT INTO theatre_counts(clinic_id, case_id, patient_id, kind, stage, swabs, sharps, instruments, correct, counted_by,
                                 checked_by, counted_at) VALUES (1, ?, 1, 'closing', 'skin', ?, ?, ?, 0, ?, ?, '2026-12-08 11:00')""",
                              (cid, values["swabs"], values["sharps"], values["instruments"], self.user("asst")["id"], self.user("dent")["id"])).lastrowid
        self.conn.commit()
        return n

    def crefused(self, fn, *a, **kw):
        tabs = ("theatre_counts", "theatre_count_resolutions", "theatre_cases")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        kw.setdefault("now", mins(300))
        with self.assertRaises(T.TheatreError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Recording(Svc):
    def test_baseline_added_and_closing(self):
        cid = self.in_theatre()
        a, d = self.user("asst"), self.user("dent")
        self.assertEqual(SC.state(self.conn, 1, cid), "none")
        self.assertIsNone(SC.expected(self.conn, 1, cid))
        self.assertIn("clinical staff", self.crefused(SC.record, self.user("desk"), cid, "baseline", N, d["id"]))
        self.assertIn("Record the baseline", self.crefused(SC.record, a, cid, "closing", N, d["id"], "skin"))
        self.assertIn("Record the baseline", self.crefused(SC.record, a, cid, "added", N, d["id"]))
        self.assertIn("kind of count", self.crefused(SC.record, a, cid, "middle", N, d["id"]))
        for bad in ({"swabs": 1, "sharps": 1}, nums(swabs=-1), nums(swabs=10000), nums(sharps="5"), nums(instruments=True), nums(swabs=None)):
            self.assertIn("whole number from 0 to 9999", self.crefused(SC.record, a, cid, "baseline", bad, d["id"]))
        for other in (a["id"], 9999, None, str(d["id"]), self.user("desk")["id"], self.user("mgr2")["id"]):
            self.assertIn("second person", self.crefused(SC.record, a, cid, "baseline", N, other))
        self.assertIn("future", self.crefused(SC.record, a, cid, "baseline", N, d["id"], "", stamp(mins(301))))
        self.assertIn("before the person came into theatre", self.crefused(SC.record, a, cid, "baseline", N, d["id"], "", stamp(mins(49))))
        b = self.rec(cid, "baseline", stage="skin")
        row = self.conn.execute("SELECT * FROM theatre_counts WHERE id = ?", (b,)).fetchone()
        self.assertEqual((row["kind"], row["stage"], row["swabs"], row["sharps"], row["instruments"], row["correct"], row["counted_by"], row["checked_by"],
                          row["patient_id"], row["counted_at"]), ("baseline", "", 10, 5, 20, None, a["id"], d["id"], 1, stamp(mins(70))))
        self.assertEqual(SC.state(self.conn, 1, cid), "baseline")
        self.assertIn("already recorded", self.crefused(SC.record, a, cid, "baseline", N, d["id"]))
        self.assertIn("at least one item", self.crefused(SC.record, a, cid, "added", nums(swabs=0, sharps=0, instruments=0), d["id"]))
        self.rec(cid, "added", nums(swabs=5, sharps=0, instruments=0), stage="cavity", at=80)
        self.assertEqual(self.conn.execute("SELECT stage FROM theatre_counts WHERE kind = 'added'").fetchone()[0], "")
        self.assertEqual(SC.expected(self.conn, 1, cid), {"swabs": 15, "sharps": 5, "instruments": 20})
        self.assertIn("when the closing count", self.crefused(SC.record, a, cid, "closing", N, d["id"], ""))
        self.assertIn("when the closing count", self.crefused(SC.record, a, cid, "closing", N, d["id"], "end"))
        wrong = self.rec(cid, "closing", N, stage="wound", at=90)
        self.assertEqual(self.conn.execute("SELECT correct FROM theatre_counts WHERE id = ?", (wrong,)).fetchone()[0], 0)
        self.assertEqual(SC.state(self.conn, 1, cid), "wrong")
        for bad in (nums(swabs=15, sharps=4), nums(swabs=15, instruments=21)):
            self.rec(cid, "closing", bad, stage="wound", at=91)
            self.assertEqual(SC.state(self.conn, 1, cid), "wrong")
        self.rec(cid, "closing", nums(swabs=15), stage="skin", at=95)
        self.assertEqual(SC.state(self.conn, 1, cid), "correct")
        self.assertEqual([r["kind"] for r in SC.counts(self.conn, 1, cid)], ["baseline", "added", "closing", "closing", "closing", "closing"])
        self.assertEqual(SC.counts(self.conn, 1, cid)[0]["checked_name"], "Dent")
        details = [r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'theatre.count%' ORDER BY id")]
        self.assertEqual(details, ["", "", "wrong", "wrong", "wrong", ""])

    def test_only_while_in_theatre(self):
        cid = self.book(start=60, minutes=60)
        self.conn.commit()
        self.assertIn("in theatre", self.crefused(SC.record, self.user("asst"), cid, "baseline", N, self.user("dent")["id"]))
        self.assertIn("not found", self.crefused(SC.record, self.user("asst"), 9999, "baseline", N, self.user("dent")["id"]))
        self.assertIn("not found", self.crefused(SC.record, self.user("asst"), True, "baseline", N, self.user("dent")["id"]))
        with self.assertRaises(T.TheatreError):
            SC.record(self.conn, self.other, self.user("mgr2"), cid, "baseline", N, self.user("dent")["id"], now=mins(300))
        self.conn.rollback()


class SignOut(Svc):
    def test_no_baseline_signs_out_as_before(self):
        cid = self.in_theatre()
        self.run_to(cid, "sign_out", skip=1)
        self.conn.commit()
        self.assertIsNotNone(self.case(cid)["signed_out_at"])

    def test_the_sign_out_waits_for_a_correct_or_resolved_count(self):
        cid = self.in_theatre()
        self.rec(cid, "baseline", at=52)
        for i, name in enumerate(("sign_in", "time_out", "start", "end")):
            self.step(name, cid, 60 + 10 * i)
        self.conn.commit()
        with self.assertRaises(T.TheatreError) as cm:
            self.step("sign_out", cid, 100)
        self.conn.rollback()
        self.assertIn("Do the closing count", str(cm.exception))
        wrong = self.rec(cid, "closing", nums(swabs=9), stage="skin", at=95)
        with self.assertRaises(T.TheatreError) as cm:
            self.step("sign_out", cid, 100)
        self.conn.rollback()
        self.assertIn("does not match", str(cm.exception))
        self.assertIsNone(self.case(cid)["signed_out_at"])
        d = self.user("dent")
        self.assertIn("dentist or a manager", self.crefused(SC.resolve, self.user("asst"), wrong, "xray_clear", "Clear film"))
        self.assertIn("not found", self.crefused(SC.resolve, d, 9999, "xray_clear", "Clear film"))
        base = self.conn.execute("SELECT id FROM theatre_counts WHERE kind = 'baseline'").fetchone()[0]
        self.assertIn("Only a wrong closing count", self.crefused(SC.resolve, d, base, "xray_clear", "Clear film"))
        ok_count = self.rec(cid, "closing", N, stage="cavity", at=94)
        self.assertIn("Only a wrong closing count", self.crefused(SC.resolve, d, ok_count, "xray_clear", "Clear film"))
        wrong = self.rec(cid, "closing", nums(swabs=9), stage="skin", at=95)
        self.assertIn("how it was resolved", self.crefused(SC.resolve, d, wrong, "ignored", "Clear film"))
        self.assertIn("Write what was done", self.crefused(SC.resolve, d, wrong, "xray_clear", "   "))
        self.assertIn("300 characters", self.crefused(SC.resolve, d, wrong, "xray_clear", "x" * 301))
        SC.resolve(self.conn, self.clinic, d, wrong, "xray_clear", "Film of the  abdomen clear", now=mins(97))
        self.conn.commit()
        self.assertEqual(SC.resolutions(self.conn, 1, cid)[wrong]["note"], "Film of the abdomen clear")
        self.assertEqual(SC.state(self.conn, 1, cid), "resolved")
        self.assertIn("already resolved", self.crefused(SC.resolve, d, wrong, "found", "Found it"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'theatre.count_resolved'").fetchone()[0], "xray_clear")
        self.step("sign_out", cid, 100)
        self.conn.commit()
        self.assertIsNotNone(self.case(cid)["signed_out_at"])
        self.assertIn("sign out check is done", self.crefused(SC.record, self.user("asst"), cid, "closing", N, d["id"], "skin"))
        late = self.rec_raw(cid, nums(swabs=1))
        self.assertIn("sign out check is done", self.crefused(SC.resolve, d, late, "found", "Found"))

    def test_a_later_wrong_count_needs_resolving_again(self):
        cid = self.in_theatre()
        self.rec(cid, "baseline", at=52)
        wrong = self.rec(cid, "closing", nums(swabs=9), stage="cavity", at=60)
        SC.resolve(self.conn, self.clinic, self.user("mgr"), wrong, "found", "Swab found under the drape", now=mins(61))
        self.conn.commit()
        self.assertEqual(SC.state(self.conn, 1, cid), "resolved")
        self.rec(cid, "closing", nums(sharps=4), stage="skin", at=62)
        self.assertEqual(SC.state(self.conn, 1, cid), "wrong")
        self.rec(cid, "closing", N, stage="skin", at=63)
        self.assertEqual(SC.state(self.conn, 1, cid), "correct")


class Report(Svc):
    def test_report_and_records(self):
        c1 = self.in_theatre(start=60)
        self.rec(c1, "baseline", at=52)
        w = self.rec(c1, "closing", nums(swabs=9), stage="skin", at=55)
        SC.resolve(self.conn, self.clinic, self.user("dent"), w, "xray_clear", "Clear film, Dr Mensah", now=mins(56))
        self.run_to(c1, "patient_out", skip=1)
        self.conn.commit()
        self.here(2, at=200)
        c2 = self.book(pid=2, start=240, minutes=30, at=200)
        self.step("bring_in", c2, 235)
        self.run_to(c2, "patient_out", base=240, skip=1)
        self.conn.commit()
        pid3 = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Esi', 'Test', '+233201112299', '1980-01-01')").lastrowid
        self.here(pid3, at=300)
        c3 = self.book(pid=pid3, start=340, minutes=30, at=300)
        self.step("bring_in", c3, 335)
        self.rec(c3, "baseline", at=336)
        w3 = self.rec(c3, "closing", nums(sharps=4), stage="wound", at=337)
        SC.resolve(self.conn, self.clinic, self.user("dent"), w3, "found", "Needle on the floor", now=mins(338))
        self.rec(c3, "closing", N, stage="skin", at=339)
        self.run_to(c3, "patient_out", base=340, skip=1)
        pid4 = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Yaw', 'Test', '+233201112298', '1981-01-01')").lastrowid
        self.here(pid4, at=400)
        c4 = self.book(pid=pid4, start=440, minutes=30, at=400)
        self.step("bring_in", c4, 435)
        self.rec(c4, "baseline", at=436)
        self.rec(c4, "closing", N, stage="skin", at=437)
        self.run_to(c4, "sign_out", base=440, skip=1)
        self.conn.commit()
        r = SC.report(self.conn, 1, mins(0).date().isoformat(), mins(0).date().isoformat())
        self.assertEqual(r, {"signed_out": 4, "counted": 3, "wrong": 2, "xray": 1, "not_counted": 1})
        self.assertEqual(SC.report(self.conn, 2, mins(0).date().isoformat(), mins(0).date().isoformat())["signed_out"], 0)
        import datetime
        day_after = (mins(0).date() + datetime.timedelta(days=1)).isoformat()
        self.assertEqual(SC.report(self.conn, 1, day_after, day_after)["signed_out"], 0)
        day_before = (mins(0).date() - datetime.timedelta(days=1)).isoformat()
        self.assertEqual(SC.report(self.conn, 1, day_before, day_before)["signed_out"], 0)
        self.assertIn("theatre_counts", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["theatre_count_resolutions"], ("case_id", "theatre_cases"))
        self.conn.execute("UPDATE visits SET status = 'finished', ended_at = ?, disposition = 'home'", (stamp(mins(400)),))
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.conn.commit()
        self.assertEqual(SC.resolutions(self.conn, 1, c1)[w]["note"], "[removed]")


class DatabaseRules(Svc):
    def test_the_database_refuses_bad_rows(self):
        cid = self.in_theatre()
        b = self.rec(cid, "baseline", at=52)
        c = self.rec(cid, "closing", nums(swabs=9), stage="skin", at=55)
        bad = [("UPDATE theatre_counts SET kind = 'other' WHERE id = ?", (b,)),
               ("UPDATE theatre_counts SET stage = 'end' WHERE id = ?", (c,)),
               ("UPDATE theatre_counts SET stage = 'skin' WHERE id = ?", (b,)),
               ("UPDATE theatre_counts SET stage = '' WHERE id = ?", (c,)),
               ("UPDATE theatre_counts SET correct = NULL WHERE id = ?", (c,)),
               ("UPDATE theatre_counts SET correct = 1 WHERE id = ?", (b,)),
               ("UPDATE theatre_counts SET correct = 2 WHERE id = ?", (c,)),
               ("UPDATE theatre_counts SET swabs = -1 WHERE id = ?", (b,)),
               ("UPDATE theatre_counts SET sharps = 10000 WHERE id = ?", (b,)),
               ("UPDATE theatre_counts SET instruments = -1 WHERE id = ?", (b,)),
               ("UPDATE theatre_counts SET checked_by = counted_by WHERE id = ?", (b,)),
               ("UPDATE theatre_counts SET kind = 'added', swabs = 0, sharps = 0, instruments = 0 WHERE id = ?", (b,)),
               ("""INSERT INTO theatre_counts(clinic_id, case_id, patient_id, kind, swabs, sharps, instruments, counted_by, checked_by, counted_at)
                   VALUES (1, ?, 1, 'baseline', 1, 1, 1, 1, 2, '2026-12-08 11:00')""", (cid,)),
               ("INSERT INTO theatre_count_resolutions(clinic_id, case_id, count_id, how, note, resolved_by) VALUES (1, ?, ?, 'guess', 'x', 1)", (cid, c)),
               ("INSERT INTO theatre_count_resolutions(clinic_id, case_id, count_id, how, note, resolved_by) VALUES (1, ?, ?, 'found', '', 1)", (cid, c))]
        for sql, args in bad:
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql, args)
            self.conn.rollback()
        self.conn.execute("INSERT INTO theatre_count_resolutions(clinic_id, case_id, count_id, how, note, resolved_by) VALUES (1, ?, ?, 'found', 'x', 1)", (cid, c))
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO theatre_count_resolutions(clinic_id, case_id, count_id, how, note, resolved_by) VALUES (1, ?, ?, 'found', 'y', 1)", (cid, c))
        self.conn.rollback()


class Pages(Svc):
    def test_pages(self):
        import datetime
        from dental_os.services import visits as V
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"]).replace(second=0, microsecond=0)
        start = (now - datetime.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
        cid = T.book(self.conn, self.clinic, self.user(), 1, self.t1, "Hernia repair", "elective", self.surgeon, start, 60, now=now - datetime.timedelta(minutes=60))
        V.arrive(self.conn, self.clinic, 1, 1, "day_case", now=now - datetime.timedelta(minutes=50))
        self.conn.commit()
        dent, asst = self.login("dent"), self.login("asst")
        self.assertIn(f"/theatre/case/{cid}/counts", self.page(dent, "/theatre/patient/1"))
        self.assertIn(f"/theatre/case/{cid}/counts", self.page(dent, "/theatre?date=" + start[:10]))
        page = self.page(asst, f"/theatre/case/{cid}/counts")
        self.assertIn("No count recorded", page)
        self.assertNotIn("Record the count", page)
        T.bring_in(self.conn, self.clinic, self.user(), cid, now=now - datetime.timedelta(minutes=10))
        self.conn.commit()
        page = self.page(asst, f"/theatre/case/{cid}/counts")
        self.assertIn("Record the count", page)
        self.assertIn('<option value="baseline">', page)
        self.assertNotIn(f'<option value="{self.user("asst")["id"]}">', page)
        d = str(self.user("dent")["id"])
        self.assertIn("second person", self.post(asst, f"/theatre/case/{cid}/counts", {"kind": "baseline", "swabs": "10", "sharps": "5", "instruments": "20"},
                                                 follow_redirects=True).get_data(as_text=True))
        self.assertIn("whole number", self.post(asst, f"/theatre/case/{cid}/counts", {"kind": "baseline", "swabs": "ten", "sharps": "5", "instruments": "20",
                                                                                     "checked_by": d}, follow_redirects=True).get_data(as_text=True))
        self.post(asst, f"/theatre/case/{cid}/counts", {"kind": "baseline", "swabs": "10", "sharps": "5", "instruments": "20", "checked_by": d})
        page = self.page(asst, f"/theatre/case/{cid}/counts")
        self.assertIn("Expected at closing: 10 swabs, 5 sharps, 20 instruments", page)
        self.assertNotIn('<option value="baseline">', page)
        self.post(asst, f"/theatre/case/{cid}/counts", {"kind": "closing", "stage": "skin", "swabs": "9", "sharps": "5", "instruments": "20", "checked_by": d})
        page = self.page(asst, f"/theatre/case/{cid}/counts")
        self.assertIn("Count does not match", page)
        self.assertNotIn("How it was resolved", page)
        wrong = self.conn.execute("SELECT id FROM theatre_counts WHERE kind = 'closing'").fetchone()[0]
        self.assertIn("How it was resolved", self.page(dent, f"/theatre/case/{cid}/counts"))
        self.post(dent, f"/theatre/case/{cid}/counts/{wrong}/resolve", {"how": "xray_clear", "note": "<b>Clear</b>"})
        page = self.page(dent, f"/theatre/case/{cid}/counts")
        self.assertIn("&lt;b&gt;Clear&lt;/b&gt;", page)
        self.assertIn("Wrong count resolved", page)
        self.assertIn("Signed out with no count", self.page(dent, "/theatre/report"))
        for url in ("/theatre/case/9999/counts",):
            self.assertEqual(dent.get(url).status_code, 404)
        self.assertEqual(self.post(dent, "/theatre/case/9999/counts", {}).status_code, 404)
        self.assertEqual(self.post(dent, f"/theatre/case/9999/counts/{wrong}/resolve", {}).status_code, 404)
        self.assertEqual(self.login("mgr2").get(f"/theatre/case/{cid}/counts").status_code, 404)
