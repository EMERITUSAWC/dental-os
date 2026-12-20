"""v0.163: nursing shift handover for a ward in ISBAR order: started by the person going off shift, an entry for everyone in a bed, given, then
accepted by someone else and locked; one handover being written per ward; list and report. All data here is made up."""
from tests.test_v86 import Svc as Base, mins, stamp, TODAY
from dental_os.services import handover as H, merge, privacy, visits as V, wards as W


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.ward = W.add_ward(self.conn, self.clinic, 1, "Ward A", "general")
        self.b1 = W.add_bed(self.conn, self.clinic, 1, self.ward, "A1")
        self.b2 = W.add_bed(self.conn, self.clinic, 1, self.ward, "A2")
        self.other_ward = W.add_ward(self.conn, self.clinic, 1, "Ward B", "general")
        self.b3 = W.add_bed(self.conn, self.clinic, 1, self.other_ward, "B1")
        self.conn.commit()

    def admit(self, pid, bed, at=0):
        vid = V.arrive(self.conn, self.clinic, 1, pid, "inpatient", now=mins(at))
        W.assign(self.conn, self.clinic, 1, vid, bed, now=mins(at))
        self.conn.commit()
        return vid

    def begin(self, who="asst", ward=None, at=60):
        hid = H.start(self.conn, self.clinic, self.user(who), ward or self.ward, now=mins(at))
        self.conn.commit()
        return hid

    def entry(self, hid, vid, who="asst", s="Day 2 after hip repair", b="", a="Pain controlled, eating", r="Sit out of bed at 8 am"):
        H.write(self.conn, self.clinic, self.user(who), hid, vid, s, b, a, r)
        self.conn.commit()

    def hrefused(self, fn, *a, **kw):
        tabs = ("shift_handovers", "handover_entries")
        snap = [tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")]
        with self.assertRaises(H.HandoverError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for t in tabs for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")], snap)
        return str(cm.exception)


class Flow(Svc):
    def test_start(self):
        a = self.user("asst")
        self.assertIn("clinical staff", self.hrefused(H.start, self.user("desk"), self.ward, now=mins(1)))
        for w in (9999, True, str(self.ward)):
            self.assertIn("not found", self.hrefused(H.start, a, w, now=mins(1)))
        self.conn.execute("UPDATE wards SET active = 0 WHERE id = ?", (self.other_ward,))
        self.assertIn("not in use", self.hrefused(H.start, a, self.other_ward, now=mins(1)))
        hid = self.begin(at=60)
        r = self.conn.execute("SELECT * FROM shift_handovers WHERE id = ?", (hid,)).fetchone()
        self.assertEqual((r["status"], r["started_by"], r["started_at"], r["ward_id"]), ("draft", a["id"], stamp(mins(60)), self.ward))
        self.assertIn("already being written", self.hrefused(H.start, self.user("dent"), self.ward, now=mins(61)))
        with self.assertRaises(H.HandoverError):
            H.start(self.conn, self.other, self.user("mgr2"), self.ward, now=mins(1))
        self.conn.rollback()

    def test_entries_give_accept(self):
        v1 = self.admit(1, self.b1)
        v2 = self.admit(2, self.b2)
        elsewhere = self.admit(self.person(), self.b3)
        hid = self.begin()
        a, d = self.user("asst"), self.user("dent")
        ok = ("Situation here", "", "Stable", "Check at 8")
        self.assertIn("clinical staff", self.hrefused(H.write, self.user("desk"), hid, v1, *ok))
        self.assertIn("not found", self.hrefused(H.write, a, 9999, v1, *ok))
        self.assertIn("who started the handover", self.hrefused(H.write, d, hid, v1, *ok))
        for v in (elsewhere, 9999, True, str(v1)):
            self.assertIn("in a bed on this ward", self.hrefused(H.write, a, hid, v, *ok))
        for args, words in ((("", "", "Stable", "Check"), "situation"), (("ab", "", "Stable", "Check"), "situation"),
                            ((None, "", "Stable", "Check"), "situation"), (("Sit", "", "", "Check"), "assessment"), (("Sit", "", "Stable", "  "), "recommendation"),
                            (("x" * 301, "", "Stable", "Check"), "300 characters"), (("Sit", "y" * 301, "Stable", "Check"), "300 characters"),
                            (("Sit", "", "z" * 301, "Check"), "300 characters"), (("Sit", "", "Stable", "w" * 301), "300 characters")):
            self.assertIn(words, self.hrefused(H.write, a, hid, v1, *args))
        self.assertIn("who started the handover", self.hrefused(H.give, d, hid))
        self.entry(hid, v1, s="  First  draft ")
        self.assertIn("everyone in a bed", self.hrefused(H.give, a, hid))
        self.entry(hid, v1, s="Day 2 after hip repair", b="Diabetic")
        rows = self.conn.execute("SELECT bed, situation, background, patient_id FROM handover_entries WHERE handover_id = ?", (hid,)).fetchall()
        self.assertEqual([tuple(r) for r in rows], [("A1", "Day 2 after hip repair", "Diabetic", 1)])
        self.entry(hid, v2)
        self.assertIn("not been given", self.hrefused(H.accept, d, hid))
        H.give(self.conn, self.clinic, a, hid, now=mins(70))
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT status, given_at FROM shift_handovers WHERE id = ?", (hid,)).fetchone()[:], ("given", stamp(mins(70))))
        self.assertIn("already been given", self.hrefused(H.give, a, hid))
        self.assertIn("can no longer change", self.hrefused(H.write, a, hid, v1, *ok))
        self.assertIn("someone else", self.hrefused(H.accept, a, hid))
        self.assertIn("clinical staff", self.hrefused(H.accept, self.user("desk"), hid))
        H.accept(self.conn, self.clinic, d, hid, now=mins(85))
        self.conn.commit()
        r = self.conn.execute("SELECT status, received_by, received_at FROM shift_handovers WHERE id = ?", (hid,)).fetchone()
        self.assertEqual(tuple(r), ("accepted", d["id"], stamp(mins(85))))
        self.assertIn("already been accepted", self.hrefused(H.accept, self.user("mgr"), hid))
        self.assertEqual([x[0] for x in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'handover.%'")], [""] * 6)
        f = H.for_ward(self.conn, 1, self.ward)
        self.assertEqual((f["current"], f["last"]["id"], [e["bed"] for e in f["last_entries"]]), (None, hid, ["A1", "A2"]))
        again = self.begin(at=90)
        self.assertEqual(H.for_ward(self.conn, 1, self.ward)["current"]["id"], again)

    def test_empty_ward_and_people(self):
        hid = self.begin(ward=self.other_ward)
        self.assertIn("nobody to hand over", self.hrefused(H.give, self.user("asst"), hid))
        v = self.admit(1, self.b1)
        done = self.admit(2, self.b2)
        V.finish(self.conn, self.clinic, 1, done, "home", now=mins(30))
        self.conn.commit()
        self.assertEqual([p["visit_id"] for p in H.people(self.conn, 1, self.ward)], [v])
        self.assertEqual(H.people(self.conn, 2, self.ward), [])

    def person(self):
        pid = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, dob, phone) VALUES (1, 'Esi', 'Test', '1970-01-01', '0200000000')").lastrowid
        self.conn.commit()
        return pid


class Lists(Svc):
    def test_waiting_and_report(self):
        empty = H.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(empty, {"given": 0, "accepted": 0, "median_minutes": None, "waiting": 0})
        v1 = self.admit(1, self.b1)
        v3 = self.admit(2, self.b3)
        h1 = self.begin(at=10)
        h2 = self.begin(ward=self.other_ward, at=5)
        self.assertEqual([h["id"] for h in H.waiting(self.conn, self.clinic)], [h2, h1])
        self.entry(h1, v1)
        self.entry(h2, v3)
        for hid, give_at, take_at in ((h1, 20, 30), (h2, 25, None)):
            H.give(self.conn, self.clinic, self.user("asst"), hid, now=mins(give_at))
            if take_at:
                H.accept(self.conn, self.clinic, self.user("dent"), hid, now=mins(take_at))
        self.conn.commit()
        self.assertEqual([h["id"] for h in H.waiting(self.conn, self.clinic)], [h2])
        h3 = self.begin(at=40)
        self.entry(h3, v1)
        H.give(self.conn, self.clinic, self.user("asst"), h3, now=mins(50))
        H.accept(self.conn, self.clinic, self.user("dent"), h3, now=mins(80))
        self.conn.commit()
        r = H.report(self.conn, self.clinic, TODAY, TODAY)
        self.assertEqual(r, {"given": 3, "accepted": 2, "median_minutes": 20.0, "waiting": 1})
        self.assertEqual(H.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["given"], 0)
        self.assertEqual(H.report(self.conn, self.other, TODAY, TODAY)["given"], 0)
        self.assertEqual(H.waiting(self.conn, self.other), [])
        for s_, e_, words in (("x", TODAY, "2026-12-31"), (TODAY, "2026-12-07", "before the start"), ("2025-12-06", TODAY, "one year")):
            with self.assertRaises(H.HandoverError) as cm:
                H.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(H.report(self.conn, self.clinic, "2025-12-07", TODAY)["given"], 3)


class Database(Svc):
    def test_checks_privacy_merge(self):
        v2 = self.admit(2, self.b1)
        hid = self.begin()
        self.entry(hid, v2)
        a = self.user("asst")["id"]
        for sql in ("UPDATE shift_handovers SET status = 'given'", "UPDATE shift_handovers SET given_at = '2026-12-08 11:10'",
                    f"UPDATE shift_handovers SET status = 'accepted', given_at = '2026-12-08 11:10', received_at = '2026-12-08 11:20', received_by = {a}",
                    "UPDATE shift_handovers SET status = 'given', given_at = '2026-12-08 10:59'",
                    "UPDATE shift_handovers SET status = 'other'", "UPDATE handover_entries SET situation = ''",
                    "UPDATE handover_entries SET assessment = ''", "UPDATE handover_entries SET recommendation = ''"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO shift_handovers(clinic_id, ward_id, status, started_by, started_at) VALUES (1, ?, 'draft', 1, '2026-12-08 11:00')",
                              (self.ward,))
        self.conn.rollback()
        H.give(self.conn, self.clinic, self.user("asst"), hid, now=mins(70))
        self.conn.commit()
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE shift_handovers SET status = 'accepted', received_at = '2026-12-08 11:05', received_by = 1")
        self.conn.rollback()
        self.assertIn("handover_entries", privacy.DIRECT)
        W.release(self.conn, self.clinic, 1, v2, now=mins(80))
        V.finish(self.conn, self.clinic, 1, v2, "home", now=mins(80))
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT patient_id FROM handover_entries").fetchone()[0], 1)
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT situation, background, assessment, recommendation FROM handover_entries").fetchone()),
                         ("(removed)", "", "(removed)", "(removed)"))


class Pages(Svc):
    def test_pages(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        W.assign(self.conn, self.clinic, 1, vid, self.b1, now=now)
        self.conn.commit()
        asst = self.login("asst")
        self.assertIn("/handover", self.page(asst, "/wards"))
        self.assertIn(f"/handover/ward/{self.ward}", self.page(asst, "/handover"))
        self.assertIn("Start the handover", self.page(asst, f"/handover/ward/{self.ward}"))
        self.post(asst, f"/handover/ward/{self.ward}/start", {})
        hid = self.conn.execute("SELECT id FROM shift_handovers").fetchone()[0]
        page = self.page(asst, f"/handover/ward/{self.ward}")
        self.assertIn("Save the entry", page)
        bad = self.post(asst, f"/handover/{hid}/entry", {"visit_id": str(vid), "situation": "Stable"}, follow_redirects=True)
        self.assertIn("Write the assessment", bad.get_data(as_text=True))
        self.post(asst, f"/handover/{hid}/entry", {"visit_id": str(vid), "situation": "<b>Post-op</b>", "assessment": "Stable", "recommendation": "Obs 4 hourly"})
        self.assertIn("&lt;b&gt;Post-op&lt;/b&gt;", self.page(asst, f"/handover/ward/{self.ward}"))
        self.post(asst, f"/handover/{hid}/give", {})
        self.assertIn("A different member of staff must accept it.", self.page(asst, f"/handover/ward/{self.ward}"))
        dent = self.login("dent")
        self.assertNotIn("Save the entry", self.page(dent, f"/handover/ward/{self.ward}"))
        self.post(dent, f"/handover/{hid}/accept", {})
        self.assertEqual(self.conn.execute("SELECT status FROM shift_handovers").fetchone()[0], "accepted")
        page = self.page(dent, f"/handover/ward/{self.ward}")
        for word in ("Last accepted handover", "Obs 4 hourly", "Start the handover"):
            self.assertIn(word, page)
        for url in ("/handover/ward/9999/start", "/handover/9999/entry", "/handover/9999/give", "/handover/9999/accept"):
            self.assertEqual(self.post(dent, url, {}).status_code, 404, url)
        self.assertEqual(dent.get("/handover/ward/9999").status_code, 404)
        self.assertIn("one year or less", self.page(dent, "/handover?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/handover").status_code, 200)


class Gaps(Svc):
    def test_words_ids_and_clinic(self):
        v1 = self.admit(1, self.b1)
        hid = self.begin()
        self.entry(hid, v1, s="Day  2\n after   surgery", r=" Walk\tat 8 ")
        row = self.conn.execute("SELECT situation, recommendation FROM handover_entries").fetchone()
        self.assertEqual(tuple(row), ("Day 2 after surgery", "Walk at 8"))
        a = self.user("asst")
        for h in (str(hid), True, float(hid)):
            self.assertIn("not found", self.hrefused(H.write, a, h, v1, "Sit", "", "Stable", "Check"))
            self.assertIn("not found", self.hrefused(H.give, a, h))
        with self.assertRaises(H.HandoverError) as cm:
            H.give(self.conn, self.other, self.user("mgr2"), hid, now=mins(70))
        self.conn.rollback()
        self.assertIn("not found", str(cm.exception))

    def test_people_need_an_open_stay_and_an_open_visit(self):
        moved = self.admit(1, self.b1)
        W.release(self.conn, self.clinic, 1, moved, now=mins(10))
        stay = self.admit(2, self.b2)
        self.conn.execute("UPDATE visits SET status = 'finished', ended_at = '2026-12-08 10:30', disposition = 'home' WHERE id = ?", (stay,))
        self.assertEqual(H.people(self.conn, 1, self.ward), [])
        self.conn.rollback()

    def test_times_never_go_backwards(self):
        v1 = self.admit(1, self.b1)
        hid = self.begin(at=60)
        self.entry(hid, v1)
        H.give(self.conn, self.clinic, self.user("asst"), hid, now=mins(30))
        H.accept(self.conn, self.clinic, self.user("dent"), hid, now=mins(20))
        self.conn.commit()
        r = self.conn.execute("SELECT given_at, received_at FROM shift_handovers").fetchone()
        self.assertEqual(tuple(r), (stamp(mins(60)), stamp(mins(60))))

    def test_one_open_per_ward_and_the_newest_last(self):
        v1 = self.admit(1, self.b1)
        a, d = self.user("asst"), self.user("dent")
        ids = []
        for at in (10, 40, 70):
            hid = self.begin(at=at)
            self.entry(hid, v1)
            H.give(self.conn, self.clinic, a, hid, now=mins(at + 5))
            self.conn.commit()
            if at == 70:
                self.assertIn("not been accepted", self.hrefused(H.start, d, self.ward, now=mins(at + 6)))
                self.assertEqual(H.for_ward(self.conn, 1, self.ward)["current"]["id"], hid)
            H.accept(self.conn, self.clinic, d, hid, now=mins(at + 5 + [10, 30, 80][len(ids)]))
            self.conn.commit()
            ids.append(hid)
        self.assertEqual(H.for_ward(self.conn, 1, self.ward)["last"]["id"], ids[-1])
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO shift_handovers(clinic_id, ward_id, status, started_by, started_at, given_at) VALUES "
                              "(1, ?, 'given', 1, '2026-12-08 12:00', '2026-12-08 12:05'), (1, ?, 'given', 1, '2026-12-08 12:00', '2026-12-08 12:05')",
                              (self.ward, self.ward))
        self.conn.rollback()
        late = self.begin(at=24 * 60 + 30)
        self.entry(late, v1)
        H.give(self.conn, self.clinic, a, late, now=mins(24 * 60 + 40))
        self.conn.commit()
        self.assertEqual(H.report(self.conn, self.clinic, TODAY, TODAY), {"given": 3, "accepted": 3, "median_minutes": 30.0, "waiting": 0})
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE shift_handovers SET received_at = given_at, received_by = ? WHERE id = ?", (d["id"], late))
        self.conn.rollback()

    def test_pages_post_the_visit_and_hide_the_form(self):
        from dental_os.services.timeutil import now_local
        now = now_local(self.clinic["timezone"])
        V.arrive(self.conn, self.clinic, 1, 2, "outpatient", now=now)
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient", now=now)
        W.assign(self.conn, self.clinic, 1, vid, self.b1, now=now)
        self.conn.commit()
        self.assertNotEqual(vid, 1)
        asst = self.login("asst")
        self.post(asst, f"/handover/ward/{self.ward}/start", {})
        hid = self.conn.execute("SELECT id FROM shift_handovers").fetchone()[0]
        self.post(asst, f"/handover/{hid}/entry", {"visit_id": str(vid), "situation": "Post-op", "assessment": "Stable", "recommendation": "Obs"})
        self.assertEqual(self.conn.execute("SELECT visit_id FROM handover_entries").fetchone()[0], vid)
        self.assertNotIn("Save the entry", self.page(self.login("dent"), f"/handover/ward/{self.ward}"))
