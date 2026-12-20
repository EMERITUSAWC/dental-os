"""v0.125: child welfare (under-five) visits: weight, length or height, MUAC for 6 to 59 months, oedema, vitamin A and deworming. A visit is marked
when a WHO criterion for severe acute malnutrition is met (MUAC below 115 mm, or bilateral pitting oedema). All data here is made up."""
from tests.test_v115 import Svc as Base, day, iso
from dental_os.services import childwelfare as CW, maternity as M, mchreport as MCH, privacy


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-400),))       # about 13 months
        self.conn.commit()

    def visit(self, pid=2, on=None, user="dent", **kw):
        v = CW.record(self.conn, self.clinic, self.user(user), pid, seen_on=on, now=day(), **kw)
        self.conn.commit()
        return v

    def crefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM cwc_visits ORDER BY id")]
        with self.assertRaises(M.MaternityError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM cwc_visits ORDER BY id")], snap)
        return str(cm.exception)


class Record(Svc):
    def test_a_visit_is_stored(self):
        v = self.visit(on=iso(-1), weight_g=9100, length_mm=760, muac_mm=112, oedema=True, vitamin_a=True, deworming=True, note=" Small. ")
        r = self.conn.execute("SELECT * FROM cwc_visits WHERE id = ?", (v,)).fetchone()
        self.assertEqual((r["seen_on"], r["age_days"], r["weight_g"], r["length_mm"], r["muac_mm"], r["oedema"], r["vitamin_a"], r["deworming"], r["note"]),
                         (iso(-1), 399, 9100, 760, 112, 1, 1, 1, "Small."))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'cwc.visit'").fetchone()[0], "sam")
        self.visit(weight_g=9200)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'cwc.visit' ORDER BY id DESC").fetchone()[0], "ok")

    def test_bad_visits_are_refused(self):
        cases = (({"on": iso(1)}, "future"), ({"on": iso(-401)}, "before the birth"), ({"on": "today"}, "2026-12-31"),
                 ({"weight_g": 299}, "grams"), ({"weight_g": 40001}, "grams"), ({"length_mm": 299}, "millimetres"), ({"length_mm": 1301}, "millimetres"),
                 ({"muac_mm": 49}, "MUAC"), ({"muac_mm": 251}, "MUAC"), ({"muac_mm": "120"}, "MUAC"), ({"oedema": 1}, "oedema"),
                 ({"vitamin_a": "yes"}, "vitamin A"), ({"deworming": None}, "deworming"), ({}, "at least one"), ({"weight_g": 9000, "note": "x" * 301}, "300"),
                 ({"pid": 9999, "weight_g": 9000}, "was not found"), ({"pid": 1, "weight_g": 9000}, "under five"))
        for kw, words in cases:
            self.assertIn(words, self.crefused(self.visit, **kw))
        self.visit(weight_g=300, length_mm=300, muac_mm=50)
        self.visit(weight_g=40000, length_mm=1300, muac_mm=250, note="x" * 300)
        self.visit(vitamin_a=True)
        self.visit(on=iso(-400), weight_g=3000)                       # on the day of birth
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 2")
        self.conn.commit()
        self.assertIn("date of birth", self.crefused(self.visit, weight_g=9000))
        self.conn.execute("UPDATE patients SET dob = ?, anonymised_on = '2026-12-08' WHERE id = 2", (iso(-400),))
        self.conn.commit()
        self.assertIn("anonymised", self.crefused(self.visit, weight_g=9000))

    def test_the_age_limits(self):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-179),))
        self.conn.commit()
        self.assertIn("6 to 59 months", self.crefused(self.visit, muac_mm=130))
        self.visit(on=iso(0), weight_g=7000)
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-180),))
        self.conn.commit()
        self.visit(muac_mm=130)
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-1799),))
        self.conn.commit()
        self.visit(muac_mm=150)
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-1800),))
        self.conn.commit()
        self.assertIn("6 to 59 months", self.crefused(self.visit, muac_mm=150))
        self.visit(weight_g=17000)
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-1825),))
        self.conn.commit()
        self.visit(weight_g=17000)
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-1826),))
        self.conn.commit()
        self.assertIn("under five", self.crefused(self.visit, weight_g=17000))

    def test_strike(self):
        v = self.visit(weight_g=9000, user="asst")
        self.assertIn("Only the person who recorded it", self.crefused(CW.strike, self.conn, self.clinic, self.user("desk"), v, "duplicate"))
        self.assertIn("Pick why", self.crefused(CW.strike, self.conn, self.clinic, self.user("asst"), v, "x"))
        self.assertIn("was not found", self.crefused(CW.strike, self.conn, dict(self.other), self.user("asst"), v, "duplicate"))
        self.assertIn("was not found", self.crefused(CW.strike, self.conn, self.clinic, self.user("asst"), 9999, "duplicate"))
        CW.strike(self.conn, self.clinic, self.user("asst"), v, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(tuple(self.conn.execute("SELECT void_reason, voided_at, voided_by FROM cwc_visits").fetchone()), ("duplicate", iso(0), self.user("asst")["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'cwc.strike'").fetchone()[0], "duplicate")
        self.assertIn("already struck out", self.crefused(CW.strike, self.conn, self.clinic, self.user("dent"), v, "other"))


class Views(Svc):
    def test_marks_and_their_edge(self):
        self.assertEqual(CW.marks_of({"muac_mm": 114, "oedema": 0}), ["muac"])
        self.assertEqual(CW.marks_of({"muac_mm": 115, "oedema": 0}), [])
        self.assertEqual(CW.marks_of({"muac_mm": None, "oedema": 1}), ["oedema"])
        self.assertEqual(CW.marks_of({"muac_mm": 100, "oedema": 1}), ["muac", "oedema"])
        self.assertEqual([CW.age_text(d) for d in (13, 59, 60, 729, 730, 800)], ["1 wk", "8 wk", "2 m", "24 m", "2 y 0 m", "2 y 2 m"])

    def test_weight_change_skips_struck_visits(self):
        self.visit(on=iso(-60), weight_g=8000)
        x = self.visit(on=iso(-30), weight_g=8900)
        self.visit(on=iso(-20), vitamin_a=True)
        self.visit(on=iso(-1), weight_g=8600)
        CW.strike(self.conn, self.clinic, self.user(), x, "wrong_value", now=day())
        c = CW.for_child(self.conn, self.clinic, 2, now=day())
        self.assertEqual([(v["seen_on"], v["change_g"]) for v in c["visits"]], [(iso(-1), 600), (iso(-20), None), (iso(-30), None), (iso(-60), None)])
        self.assertEqual((c["latest"]["seen_on"], c["under_five"], c["muac_age"], c["age"]), (iso(-1), True, True, "13 m"))
        self.assertEqual(CW.for_child(self.conn, self.clinic, 1, now=day())["under_five"], False)

    def test_the_marked_list(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1,'Esi','Small','+233201112299',?)", (iso(-300),))
        self.conn.commit()
        self.visit(on=iso(-5), muac_mm=110)                         # child 2: marked, then better
        self.visit(on=iso(-2), muac_mm=125)
        self.visit(pid=4, on=iso(-3), weight_g=6000, oedema=True)    # child 4: marked and latest
        d = CW.marked(self.conn, self.clinic, now=day())
        self.assertEqual([(r["patient_id"], r["marks"]) for r in d["rows"]], [(4, ["oedema"])])
        self.assertEqual(CW.marked(self.conn, self.clinic, days=2, now=day())["rows"], [])
        self.assertEqual(len(CW.marked(self.conn, self.clinic, days=3, now=day())["rows"]), 1)
        late = self.conn.execute("SELECT id FROM cwc_visits WHERE muac_mm = 125").fetchone()[0]
        CW.strike(self.conn, self.clinic, self.user(), late, "duplicate", now=day())
        self.assertEqual([r["patient_id"] for r in CW.marked(self.conn, self.clinic, now=day())["rows"]], [4, 2])
        self.assertEqual(CW.marked(self.conn, dict(self.other), now=day())["rows"], [])

    def test_the_summary(self):
        self.visit(on=iso(-5), weight_g=9000, muac_mm=110, vitamin_a=True)
        self.visit(on=iso(-2), weight_g=9100, deworming=True, oedema=True)
        x = self.visit(on=iso(-1), weight_g=9100, vitamin_a=True, muac_mm=100)
        CW.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(MCH.report(self.conn, self.clinic, iso(-30), iso(0))["cwc"],
                         {"visits": 2, "children": 1, "marked": 2, "vitamin_a": 1, "deworming": 1})
        self.assertEqual(MCH.report(self.conn, self.clinic, iso(-1), iso(0))["cwc"], {"visits": 0, "children": 0, "marked": 0, "vitamin_a": 0, "deworming": 0})


class Edges(Svc):
    def set_dob(self, days_ago, pid=2):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = ?", (iso(-days_ago), pid))
        self.conn.commit()

    def test_latest_skips_a_struck_visit(self):
        self.visit(on=iso(-10), weight_g=8000)
        x = self.visit(on=iso(-1), weight_g=8100)
        CW.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.assertEqual(CW.for_child(self.conn, self.clinic, 2, now=day())["latest"]["seen_on"], iso(-10))

    def test_the_age_edges_on_the_page(self):
        for days_ago, under, muac in ((1826, False, False), (1825, True, False), (1800, True, False), (1799, True, True), (180, True, True),
                                      (179, True, False)):
            self.set_dob(days_ago)
            c = CW.for_child(self.conn, self.clinic, 2, now=day())
            self.assertEqual((days_ago, c["under_five"], c["muac_age"]), (days_ago, under, muac))

    def test_the_marked_list_leaves_out_struck_anonymised_and_same_day_later(self):
        x = self.visit(on=iso(-3), muac_mm=100)
        CW.strike(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        self.assertEqual(CW.marked(self.conn, self.clinic, now=day())["rows"], [])
        self.visit(on=iso(-2), oedema=True)
        self.visit(on=iso(-2), weight_g=9000)                       # same day, recorded later, not marked
        self.assertEqual(CW.marked(self.conn, self.clinic, now=day())["rows"], [])
        self.visit(on=iso(-1), oedema=True)
        self.assertEqual(len(CW.marked(self.conn, self.clinic, now=day())["rows"]), 1)
        self.conn.execute("UPDATE patients SET anonymised_on = ? WHERE id = 2", (iso(0),))
        self.conn.commit()
        self.assertEqual(CW.marked(self.conn, self.clinic, now=day())["rows"], [])

    def test_the_summary_counts_each_thing_on_its_own(self):
        self.visit(on=iso(-3), muac_mm=115, vitamin_a=True)
        self.visit(on=iso(-2), weight_g=9000, deworming=True)
        self.visit(on=iso(-1), weight_g=9000, deworming=True)
        self.assertEqual(MCH.report(self.conn, self.clinic, iso(-30), iso(0))["cwc"],
                         {"visits": 3, "children": 1, "marked": 0, "vitamin_a": 1, "deworming": 2})


class DatabasePrivacy(Svc):
    def test_the_database_refuses_bad_rows(self):
        base = "INSERT INTO cwc_visits(clinic_id, patient_id, seen_on, age_days"
        for sql in (f"{base}) VALUES (1,2,'x',1826)", f"{base}, weight_g) VALUES (1,2,'x',1,299)", f"{base}, muac_mm) VALUES (1,2,'x',200,251)",
                    f"{base}, oedema) VALUES (1,2,'x',1,2)", f"{base}, void_reason) VALUES (1,2,'x',1,'duplicate')"):
            with self.subTest(sql=sql[-30:]):
                with self.assertRaises(Exception):
                    self.conn.execute(sql)
                self.conn.rollback()

    def test_privacy(self):
        self.assertIn("cwc_visits", privacy.DIRECT)
        self.visit(weight_g=9000, note="Private words")
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 2, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT note FROM cwc_visits").fetchone()[0], "")


class Pages(Svc):
    def test_record_and_see(self):
        from dental_os.services.timeutil import now_local
        import datetime
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", ((now_local(self.clinic["timezone"]).date() - datetime.timedelta(days=400)).isoformat(),))
        self.conn.commit()
        dent = self.login("dent")
        self.assertIn("/child-welfare/patient/2", self.page(dent, "/patients/2/problems"))
        self.assertIn("Arm measurement, MUAC (mm)", self.page(dent, "/child-welfare/patient/2"))
        self.post(dent, "/child-welfare/patient/2/visit", {"seen_on": "", "weight": "9050", "length": "", "muac": "112", "vitamin_a": "1", "note": "<b>n</b>"})
        r = self.conn.execute("SELECT * FROM cwc_visits").fetchone()
        self.assertEqual((r["weight_g"], r["length_mm"], r["muac_mm"], r["vitamin_a"], r["deworming"], r["oedema"]), (9050, None, 112, 1, 0, 0))
        page = self.page(dent, "/child-welfare/patient/2")
        for word in ("Arm measurement below 115 mm", "Vitamin A given", "&lt;b&gt;n&lt;/b&gt;"):
            self.assertIn(word, page)
        self.assertIn("Kofi Young", self.page(dent, "/child-welfare"))
        self.assertIn("/child-welfare", self.page(dent, "/antenatal"))
        self.assertIn("Child welfare visits", self.page(dent, "/antenatal/summary"))
        self.assertNotIn("Arm measurement, MUAC (mm)", self.page(dent, "/child-welfare/patient/1"))
        self.post(dent, f"/child-welfare/visit/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM cwc_visits").fetchone()[0], "duplicate")

    def test_bad_input_and_who_is_kept_out(self):
        r = self.post(self.login("dent"), "/child-welfare/patient/2/visit", {"weight": "abc"}, follow_redirects=True)
        self.assertIn("Give the weight as a whole number of grams from 300 to 40000.", r.get_data(as_text=True))
        self.assertNotEqual(self.login("desk").get("/child-welfare").status_code, 200)
        self.assertEqual(self.post(self.login("dent"), "/child-welfare/visit/9999/strike", {"reason": "duplicate"}).status_code, 404)
