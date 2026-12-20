"""v0.151: antibiotic stewardship by WHO AWaRe group: a manager marks each drug Access, Watch, Reserve or not an antibiotic; the report counts the
antibiotic lines on issued prescriptions by group, gives the Access share against the 70% line (UN General Assembly, 2024), lists the Reserve
lines and counts drugs not marked yet. All data here is made up."""
from tests.test_v04 import Base
from dental_os.services import stewardship as ST

DAY = "2026-12-08"


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.d = {}
        for name, cls in (("Amoxicillin", "penicillin"), ("Azithromycin", "macrolide"), ("Colistin", "other"), ("Ibuprofen", "nsaid"), ("Old drug", "other")):
            self.d[name] = self.conn.execute("INSERT INTO drugs(clinic_id, name, strength, form, dose, drug_class) VALUES (1, ?, '500 mg', 'tablets', 'One a day', ?)",
                                             (name, cls)).lastrowid
        self.conn.execute("UPDATE drugs SET active = 0 WHERE name = 'Old drug'")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def user(self, name="mgr"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def mark(self, name, group, who="mgr"):
        ST.set_group(self.conn, self.clinic, self.user(who), self.d[name], group)
        self.conn.commit()

    def rx(self, names, day=DAY, pid=1, status="issued"):
        r = self.conn.execute("INSERT INTO prescriptions(clinic_id, patient_id, provider_id, issued_on, status) VALUES (1, ?, 1, ?, ?)", (pid, day, status)).lastrowid
        for n in names:
            self.conn.execute("INSERT INTO prescription_items(clinic_id, prescription_id, drug_id, name, strength, form, dose) VALUES (1, ?, ?, ?, '500 mg', 'tablets', 'One')",
                              (r, self.d[n], n))
        self.conn.commit()
        return r


class Groups(Svc):
    def test_set_group(self):
        for who, drug, group, words in (("dent", self.d["Amoxicillin"], "access", "manager"), ("mgr", 9999, "access", "not found"),
                                        ("mgr", self.d["Amoxicillin"], "maybe", "Pick"), ("mgr", self.d["Amoxicillin"], "", "Pick"),
                                        ("mgr", "1", "access", "not found"), ("mgr2", self.d["Amoxicillin"], "access", "not found")):
            with self.assertRaises(ST.StewardshipError) as cm:
                ST.set_group(self.conn, self.clinic if who != "mgr2" else self.other, self.user(who), drug, group)
            self.assertIn(words, str(cm.exception))
            self.conn.rollback()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT aware FROM drugs")}, {""})
        self.mark("Amoxicillin", "access")
        self.mark("Ibuprofen", "none")
        self.assertEqual({r["name"]: r["aware"] for r in ST.drug_list(self.conn, 1)}["Amoxicillin"], "access")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'aware.set' ORDER BY id")], ["access", "none"])
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE drugs SET aware = 'red'")
        self.conn.rollback()


class Report(Svc):
    def test_report(self):
        r = ST.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["total"], r["access_share"], r["below_target"], r["unmarked"]), (0, None, False, 4))
        self.mark("Amoxicillin", "access")
        self.mark("Azithromycin", "watch")
        self.mark("Colistin", "reserve")
        self.mark("Ibuprofen", "none")
        self.rx(["Amoxicillin", "Ibuprofen"])
        self.rx(["Amoxicillin"])
        self.rx(["Amoxicillin", "Azithromycin"])
        self.rx(["Colistin"], pid=2)
        self.rx(["Amoxicillin"], status="cancelled")
        self.rx(["Amoxicillin"], day="2026-12-09")
        r = ST.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["total"], r["counts"], r["access_share"], r["below_target"], r["unmarked"]),
                         (5, {"access": 3, "watch": 1, "reserve": 1}, 60, True, 0))
        prov = self.conn.execute("SELECT name FROM providers WHERE id = 1").fetchone()[0]
        self.assertEqual([(x["patient_id"], x["name"], x["prescriber"], x["issued_on"]) for x in r["reserve"]], [(2, "Colistin", prov, DAY)])
        self.rx(["Amoxicillin"])
        self.rx(["Amoxicillin"])
        r = ST.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["access_share"], r["below_target"]), (71, False))
        self.assertEqual(ST.report(self.conn, self.clinic, DAY, "2026-12-09")["total"], 8)
        self.assertEqual(ST.report(self.conn, self.other, DAY, DAY)["total"], 0)
        self.conn.execute("UPDATE drugs SET aware = 'none' WHERE name = 'Colistin'")
        self.assertEqual(ST.report(self.conn, self.clinic, DAY, DAY)["counts"]["reserve"], 0)
        self.conn.rollback()
        for s_, e_, words in (("x", DAY, "2026-12-31"), (DAY, "2026-12-07", "before the start"), ("2025-12-06", DAY, "one year")):
            with self.assertRaises(ST.StewardshipError) as cm:
                ST.report(self.conn, self.clinic, s_, e_)
            self.assertIn(words, str(cm.exception))
        self.assertEqual(ST.report(self.conn, self.clinic, "2025-12-07", DAY)["total"], 7)

    def test_exactly_seventy(self):
        self.mark("Amoxicillin", "access")
        self.mark("Azithromycin", "watch")
        for _ in range(7):
            self.rx(["Amoxicillin"])
        for _ in range(3):
            self.rx(["Azithromycin"])
        r = ST.report(self.conn, self.clinic, DAY, DAY)
        self.assertEqual((r["access_share"], r["below_target"]), (70, False))


class Pages(Svc):
    def test_pages(self):
        mgr = self.login("mgr")
        self.assertIn("/stewardship", self.page(mgr, "/registers"))
        page = self.page(mgr, "/stewardship")
        for word in ("Antibiotic stewardship", "Not marked yet", "Amoxicillin"):
            self.assertIn(word, page)
        self.post(mgr, f"/stewardship/drug/{self.d['Amoxicillin']}", {"group": "access"})
        self.assertEqual(self.conn.execute("SELECT aware FROM drugs WHERE id = ?", (self.d["Amoxicillin"],)).fetchone()[0], "access")
        bad = self.post(mgr, f"/stewardship/drug/{self.d['Amoxicillin']}", {"group": "x"}, follow_redirects=True)
        self.assertIn("Pick Access", bad.get_data(as_text=True))
        self.assertEqual(self.post(mgr, "/stewardship/drug/9999", {"group": "access"}).status_code, 404)
        dent = self.login("dent")
        self.post(dent, f"/stewardship/drug/{self.d['Amoxicillin']}", {"group": "watch"})
        self.assertEqual(self.conn.execute("SELECT aware FROM drugs WHERE id = ?", (self.d["Amoxicillin"],)).fetchone()[0], "access")
        self.assertNotIn("<select name=\"group\"", self.page(dent, "/stewardship"))
        self.mark("Colistin", "reserve")
        self.rx(["Colistin"], day=self.today())
        page = self.page(dent, f"/stewardship?start={self.today()}&end={self.today()}")
        for word in ("Reserve antibiotics, for review", "Colistin", "Access: 0%", "Below the 70% Access line"):
            self.assertIn(word, page)
        self.assertIn("one year or less", self.page(dent, "/stewardship?start=2020-01-01&end=2026-12-31"))
        self.assertNotEqual(self.login("desk").get("/stewardship").status_code, 200)

    def today(self):
        from dental_os.services.timeutil import now_local
        return now_local(self.clinic["timezone"]).date().isoformat()

    def test_share_is_rounded(self):
        self.mark("Amoxicillin", "access")
        self.mark("Azithromycin", "watch")
        self.rx(["Amoxicillin"])
        self.rx(["Amoxicillin"])
        self.rx(["Azithromycin"])
        self.assertEqual(ST.report(self.conn, self.clinic, DAY, DAY)["access_share"], 67)
