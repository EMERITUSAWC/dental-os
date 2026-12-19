"""v0.123: family planning. Visits record the client type, the method chosen, continued or stopped with a reason, any supply and the return date.
The clinic sees who is late to come back and the method mix for any dates on the Mother and child summary. All data here is made up."""
from tests.test_v115 import Svc as Base, day, iso
from dental_os.services import familyplanning as FP, maternity as M, mchreport as MCH, privacy


class Svc(Base):
    def visit(self, method="injectable", client="new", pid=1, on=None, user="dent", **kw):
        v = FP.record(self.conn, self.clinic, self.user(user), pid, client, method, seen_on=on, now=day(), **kw)
        self.conn.commit()
        return v

    def frefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM fp_visits ORDER BY id")]
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM fp_visits ORDER BY id")], snap)
        return str(cm.exception)


class Record(Svc):
    def test_a_visit_and_a_stop(self):
        v = self.visit(on=iso(-2), quantity=1, return_on=iso(89), note=" First dose. ")
        r = self.conn.execute("SELECT * FROM fp_visits WHERE id = ?", (v,)).fetchone()
        self.assertEqual((r["seen_on"], r["client_type"], r["method"], r["stopped"], r["stop_reason"], r["quantity"], r["return_on"], r["note"]),
                         (iso(-2), "new", "injectable", 0, "", 1, iso(89), "First dose."))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'fp.visit'").fetchone()[0], "injectable")
        s = self.visit(client="continuing", stopped=True, stop_reason="side_effects")
        r = self.conn.execute("SELECT * FROM fp_visits WHERE id = ?", (s,)).fetchone()
        self.assertEqual((r["stopped"], r["stop_reason"], r["quantity"], r["return_on"], r["seen_on"]), (1, "side_effects", None, None, iso(0)))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'fp.stop'").fetchone()[0], "injectable")

    def test_bad_visits_are_refused(self):
        cases = (({"client": "old"}, "new, continuing or restarting"), ({"method": "pill"}, "the method"), ({"on": iso(1)}, "future"),
                 ({"on": "yesterday"}, "2026-12-31"), ({"quantity": 0}, "1 to 1000"), ({"quantity": 1001}, "1 to 1000"), ({"quantity": "2"}, "1 to 1000"),
                 ({"return_on": iso(0)}, "after the visit"), ({"return_on": iso(3654)}, "ten years"), ({"return_on": "soon"}, "2026-12-31"),
                 ({"stopped": 1}, "being stopped"), ({"stopped": True}, "why the method is stopped"),
                 ({"stopped": True, "stop_reason": "other", "quantity": 1}, "no supply"), ({"stopped": True, "stop_reason": "other", "return_on": iso(5)}, "no supply"),
                 ({"stop_reason": "other"}, "only for a method being stopped"), ({"note": "x" * 301}, "300 characters"), ({"pid": 9999}, "was not found"),
                 ({"pid": "1"}, "was not found"))
        for kw, words in cases:
            self.assertIn(words, self.frefused(self.visit, **kw))
        self.visit(return_on=iso(3653), quantity=1000, note="x" * 300)
        self.visit(on=iso(-5), return_on=iso(-4))
        other = self.conn.execute("SELECT id FROM patients WHERE clinic_id = 2").fetchone()[0]
        self.assertIn("was not found", self.frefused(self.visit, pid=other))
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-08' WHERE id = 1")
        self.conn.commit()
        self.assertIn("anonymised", self.frefused(self.visit))

    def test_strike(self):
        v = self.visit(user="asst")
        self.assertIn("Only the person who recorded it", self.frefused(FP.strike, self.conn, self.clinic, self.user("desk"), v, "duplicate"))
        self.assertIn("Pick why", self.frefused(FP.strike, self.conn, self.clinic, self.user("asst"), v, "x"))
        self.assertIn("was not found", self.frefused(FP.strike, self.conn, dict(self.other), self.user("asst"), v, "duplicate"))
        self.assertIn("was not found", self.frefused(FP.strike, self.conn, self.clinic, self.user("asst"), 9999, "duplicate"))
        FP.strike(self.conn, self.clinic, self.user("asst"), v, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT void_reason, voided_at, voided_by FROM fp_visits").fetchone()), ("duplicate", iso(0), self.user("asst")["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'fp.strike'").fetchone()[0], "duplicate")
        self.assertIn("already struck out", self.frefused(FP.strike, self.conn, self.clinic, self.user("dent"), v, "other"))


class Views(Svc):
    def test_the_method_in_use(self):
        self.assertIsNone(FP.for_patient(self.conn, self.clinic, 1, now=day())["current"])
        a = self.visit("pill_combined", on=iso(-100), return_on=iso(-10))
        f = FP.for_patient(self.conn, self.clinic, 1, now=day())
        self.assertEqual((f["current"]["id"], f["overdue"]), (a, True))
        b = self.visit("implant", client="continuing", on=iso(-5), return_on=iso(0))
        f = FP.for_patient(self.conn, self.clinic, 1, now=day())
        self.assertEqual((f["current"]["id"], f["overdue"], len(f["visits"])), (b, False, 2))
        FP.strike(self.conn, self.clinic, self.user(), b, "duplicate", now=day())
        self.assertEqual(FP.for_patient(self.conn, self.clinic, 1, now=day())["current"]["id"], a)
        self.visit("pill_combined", client="continuing", stopped=True, stop_reason="wants_pregnancy")
        f = FP.for_patient(self.conn, self.clinic, 1, now=day())
        self.assertEqual((f["current"], f["overdue"]), (None, False))

    def test_defaulters(self):
        self.visit("injectable", on=iso(-100), return_on=iso(-9))
        late = self.visit("condom_male", pid=2, on=iso(-40), return_on=iso(-20))
        d = FP.defaulters(self.conn, self.clinic, now=day())
        self.assertEqual([(r["patient_id"], r["days_late"]) for r in d["rows"]], [(2, 20), (1, 9)])      # longest overdue first
        FP.strike(self.conn, self.clinic, self.user(), late, "wrong_person", now=day())
        self.assertEqual([r["patient_id"] for r in FP.defaulters(self.conn, self.clinic, now=day())["rows"]], [1])   # a struck-out visit is not late
        self.visit("condom_male", pid=2, on=iso(-40), return_on=iso(-1))
        self.visit("condom_male", client="continuing", pid=2, on=iso(-1), return_on=iso(0))       # due today is not late
        self.assertEqual([r["patient_id"] for r in FP.defaulters(self.conn, self.clinic, now=day())["rows"]], [1])
        s = self.visit("injectable", client="continuing", stopped=True, stop_reason="switching")
        self.assertEqual(FP.defaulters(self.conn, self.clinic, now=day())["rows"], [])
        FP.strike(self.conn, self.clinic, self.user(), s, "duplicate", now=day())
        self.assertEqual([r["patient_id"] for r in FP.defaulters(self.conn, self.clinic, now=day())["rows"]], [1])
        self.visit("injectable", client="continuing", on=iso(-100))                                # same day, later visit with no return date
        self.assertEqual(FP.defaulters(self.conn, self.clinic, now=day())["rows"], [])
        self.conn.execute("DELETE FROM fp_visits WHERE return_on IS NULL")
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-08' WHERE id = 1")
        self.conn.commit()
        self.assertEqual(FP.defaulters(self.conn, self.clinic, now=day())["rows"], [])
        self.assertEqual(FP.defaulters(self.conn, dict(self.other), now=day())["rows"], [])

    def test_method_mix_on_the_summary(self):
        self.visit("injectable", on=iso(-10))
        self.visit("injectable", client="continuing", on=iso(-2))
        self.visit("injectable", pid=2, client="restart", on=iso(-3))
        self.visit("implant", on=iso(-40))
        self.visit("injectable", client="continuing", stopped=True, stop_reason="pregnant", pid=2)
        x = self.visit("pill_combined", on=iso(-1))
        FP.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.conn.commit()
        r = MCH.report(self.conn, self.clinic, iso(-30), iso(0))
        self.assertEqual(r["fp"], {"injectable": {"new": 1, "clients": 2, "stops": 1}})
        self.assertEqual(MCH.report(self.conn, self.clinic, iso(-40), iso(-40))["fp"], {"implant": {"new": 1, "clients": 1, "stops": 0}})
        self.visit("implant", client="continuing", stopped=True, stop_reason="side_effects", on=iso(-35))     # a stop alone still shows
        self.assertEqual(MCH.report(self.conn, self.clinic, iso(-35), iso(-35))["fp"], {"implant": {"new": 0, "clients": 0, "stops": 1}})


class DatabasePrivacy(Svc):
    def test_the_database_refuses_bad_rows(self):
        base = "INSERT INTO fp_visits(clinic_id, patient_id, seen_on, client_type, method"
        for sql in (f"{base}) VALUES (1,1,'x','old','implant')", f"{base}) VALUES (1,1,'x','new','pill')",
                    f"{base}, stopped) VALUES (1,1,'x','new','implant',1)", f"{base}, stop_reason) VALUES (1,1,'x','new','implant','other')",
                    f"{base}, stopped, stop_reason, quantity) VALUES (1,1,'x','new','implant',1,'other',1)",
                    f"{base}, stopped, stop_reason, return_on) VALUES (1,1,'x','new','implant',1,'other','2027-01-01')",
                    f"{base}, quantity) VALUES (1,1,'x','new','implant',0)", f"{base}, void_reason) VALUES (1,1,'x','new','implant','duplicate')"):
            with self.subTest(sql=sql[-40:]):
                with self.assertRaises(Exception):
                    self.conn.execute(sql)
                self.conn.rollback()

    def test_privacy(self):
        self.assertIn("fp_visits", privacy.DIRECT)
        self.visit(note="Private words")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT note FROM fp_visits").fetchone()[0], "")


class Pages(Svc):
    def test_record_and_see(self):
        dent = self.login("dent")
        self.assertIn("/family-planning/patient/1", self.page(dent, "/patients/1/problems"))
        self.post(dent, "/family-planning/patient/1/visit", {"seen_on": "", "client_type": "new", "method": "implant", "quantity": "1", "return_on": "",
                                                            "stop_reason": "other", "note": "<b>n</b>"})
        r = self.conn.execute("SELECT * FROM fp_visits").fetchone()
        self.assertEqual((r["method"], r["quantity"], r["stopped"], r["stop_reason"], r["return_on"]), ("implant", 1, 0, "", None))
        page = self.page(dent, "/family-planning/patient/1")
        for word in ("Implant", "New to family planning here", "&lt;b&gt;n&lt;/b&gt;", "Method in use"):
            self.assertIn(word, page)
        self.post(dent, "/family-planning/patient/1/visit", {"client_type": "continuing", "method": "implant", "stopped": "1", "stop_reason": "side_effects"})
        self.assertEqual(self.conn.execute("SELECT stopped, stop_reason FROM fp_visits ORDER BY id DESC").fetchone()[:], (1, "side_effects"))
        self.assertIn("Nobody is late", self.page(dent, "/family-planning"))
        self.assertIn("/family-planning", self.page(dent, "/antenatal"))
        self.assertIn("Family planning", self.page(dent, "/antenatal/summary"))
        self.post(dent, f"/family-planning/visit/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM fp_visits WHERE id = ?", (r["id"],)).fetchone()[0], "duplicate")

    def test_bad_input_and_who_is_kept_out(self):
        r = self.post(self.login("dent"), "/family-planning/patient/1/visit", {"client_type": "new", "method": ""}, follow_redirects=True)
        self.assertIn("Pick the method, from the list.", r.get_data(as_text=True))
        self.assertNotEqual(self.login("desk").get("/family-planning").status_code, 200)
        self.assertEqual(self.post(self.login("dent"), "/family-planning/visit/9999/strike", {"reason": "duplicate"}).status_code, 404)
