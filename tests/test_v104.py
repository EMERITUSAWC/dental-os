"""v0.104: tariff group suggestions from diagnoses (for example the NHIS G-DRG). The clinic keeps its own rules, a diagnosis to a group,
and the groups it charged before with the same diagnosis count too. Staff still choose. The codes, groups and prices here are made up."""
import datetime

from tests import test_v94 as T94
from dental_os.services import drg as DRG, hospitalbill as HB, problems as PR

mins = T94.mins


class Svc(T94.Svc):
    def setUp(self):
        super().setUp()
        HB.save_group(self.conn, self.clinic, 1, "OPD-T2", "Second outpatient group", "outpatient", "55")
        self.g = {r["code"]: r["code_id"] for r in HB.groups(self.conn, 1)}
        self.conn.commit()

    def dx(self, pid, code, day="2026-12-08", status="done"):
        self.conn.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, planned_on, done_on, dx_code)
                             VALUES (1, ?, ?, ?, ?, ?, ?)""", (pid, self.g["OPD-T2"], status, day, day if status == "done" else None, code))

    def drefused(self, table, fn, *a, **kw):
        self.conn.commit()
        before = self.count(table)
        with self.assertRaises(DRG.DrgError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual(self.count(table), before)
        return str(cm.exception)


class Rules(Svc):
    def test_a_manager_keeps_the_rules(self):
        mgr = self.user("mgr")
        DRG.add_rule(self.conn, self.clinic, mgr, " e11.9 ", self.g["OPD-T1"])
        DRG.add_rule(self.conn, self.clinic, mgr, "E11", str(self.g["IPD-T1"]))
        self.assertEqual([(r["dx"], r["code"], r["applies_to"]) for r in DRG.rules(self.conn, 1)],
                         [("E11", "IPD-T1", "inpatient"), ("E11.9", "OPD-T1", "outpatient")])
        self.assertEqual(self.drefused("drg_rules", DRG.add_rule, self.conn, self.clinic, mgr, "E11.9", self.g["OPD-T1"]), "That rule is already on the list.")
        for dx, code in (("E1", self.g["OPD-T1"]), ("11.9", self.g["OPD-T1"]), ("", self.g["OPD-T1"]), (None, self.g["OPD-T1"]),
                         ("E11.9", 99999), ("E11.9", "x"), ("E11.9", None)):
            self.drefused("drg_rules", DRG.add_rule, self.conn, self.clinic, mgr, dx, code)
        plain = self.conn.execute("SELECT id FROM procedure_codes WHERE clinic_id = 1 AND category != 'Tariff group' LIMIT 1").fetchone()
        if plain:
            self.drefused("drg_rules", DRG.add_rule, self.conn, self.clinic, mgr, "E11.9", plain["id"])  # not a tariff group
        self.drefused("drg_rules", DRG.add_rule, self.conn, self.clinic, self.user("dent"), "I10", self.g["OPD-T1"])
        self.drefused("drg_rules", DRG.add_rule, self.conn, self.other, self.user("mgr2"), "I10", self.g["OPD-T1"])   # another clinic's group
        rid = DRG.rules(self.conn, 1)[0]["id"]
        self.drefused("drg_rules", DRG.remove_rule, self.conn, self.clinic, self.user("dent"), rid)
        self.drefused("drg_rules", DRG.remove_rule, self.conn, self.other, self.user("mgr2"), rid)
        DRG.remove_rule(self.conn, self.clinic, mgr, rid)
        self.assertEqual([r["dx"] for r in DRG.rules(self.conn, 1)], ["E11.9"])
        self.assertEqual([a for (a,) in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'drg.%' ORDER BY id")], ["E11.9", "E11", "E11"])

    def test_rules_import_with_a_preview(self):
        mgr = self.user("mgr")
        data = ("ICD-10,G-DRG\nE11.9,OPD-T1\nI10,OPD-T2\nJ45,IPD-T1\nE11.9,OPD-T1\nX,OPD-T1\nK02.1,NOPE\n\n").encode()
        out = DRG.import_rules(self.conn, self.clinic, mgr, "rules.csv", data)
        self.assertEqual((out["rows"], out["new"], out["already"], len(out["problems"])), (6, 3, 1, 2))
        self.assertEqual([p["line"] for p in out["problems"]], [6, 7])
        self.assertEqual(self.count("drg_rules"), 0)                                        # a preview keeps nothing
        DRG.import_rules(self.conn, self.clinic, mgr, "rules.csv", data, keep=True)
        self.assertEqual([r["dx"] for r in DRG.rules(self.conn, 1)], ["E11.9", "I10", "J45"])
        again = DRG.import_rules(self.conn, self.clinic, mgr, "rules.csv", data, keep=True)
        self.assertEqual((again["new"], again["already"]), (0, 4))
        self.drefused("drg_rules", DRG.import_rules, self.conn, self.clinic, mgr, "rules.csv", b"code,name\nE11,x\n", keep=True)
        self.drefused("drg_rules", DRG.import_rules, self.conn, self.clinic, self.user("dent"), "rules.csv", data, keep=True)
        other = DRG.import_rules(self.conn, self.other, self.user("mgr2"), "rules.csv", b"diagnosis,group code\nE11,OPD-T1\n")
        self.assertEqual((other["new"], len(other["problems"])), (0, 1))                       # another clinic's group code
        big = "diagnosis,group code\n" + "E11.9,OPD-T1\n" * 5001
        self.drefused("drg_rules", DRG.import_rules, self.conn, self.clinic, mgr, "rules.csv", big.encode(), keep=True)


class Suggesting(Svc):
    def test_rules_then_history_pick_the_group(self):
        mgr = self.user("mgr")
        self.assertEqual(DRG.suggest(self.conn, 1, "outpatient", []), [])
        DRG.add_rule(self.conn, self.clinic, mgr, "E11", self.g["OPD-T2"])
        DRG.add_rule(self.conn, self.clinic, mgr, "E11.9", self.g["OPD-T1"])
        DRG.add_rule(self.conn, self.clinic, mgr, "E11.9", self.g["IPD-T1"])                 # inpatient: not for an outpatient visit
        s = DRG.suggest(self.conn, 1, "outpatient", ["E11.9"])
        self.assertEqual([(x["code"], x["rule_for"], x["category_for"]) for x in s], [("OPD-T1", ["E11.9"], []), ("OPD-T2", [], ["E11.9"])])
        self.assertEqual([x["code"] for x in DRG.suggest(self.conn, 1, "inpatient", ["E11.9"])], ["IPD-T1"])
        self.assertEqual([x["code"] for x in DRG.suggest(self.conn, 1, "outpatient", ["E11.2"])], ["OPD-T2"])
        self.assertEqual(DRG.suggest(self.conn, 2, "outpatient", ["E11.9"]), [])           # rules are the clinic's own
        # history: three charges of OPD-T2 and one of EM-T1 with I10
        for code, n in (("OPD-T2", 3), ("EM-T1", 1)):
            for _ in range(n):
                self.conn.execute("INSERT INTO procedures(clinic_id, patient_id, code_id, status, planned_on, done_on, dx_code) VALUES (1,1,?,'done','2026-11-01','2026-11-01','I10')",
                                  (self.g[code],))
        self.conn.execute("INSERT INTO procedures(clinic_id, patient_id, code_id, status, planned_on, dx_code) VALUES (1,1,?,'planned','2026-11-01','I10')", (self.g["OPD-T1"],))
        self.conn.execute("INSERT INTO procedures(clinic_id, patient_id, code_id, status, planned_on, done_on, dx_code) VALUES (1,1,?,'voided','2026-11-01','2026-11-01','I10')", (self.g["OPD-T1"],))
        s = DRG.suggest(self.conn, 1, "outpatient", ["I10"])
        self.assertEqual([(x["code"], x["used"]) for x in s], [("OPD-T2", 3)])
        self.assertEqual([(x["code"], x["used"]) for x in DRG.suggest(self.conn, 1, "emergency", ["I10"])], [("EM-T1", 1)])
        s = DRG.suggest(self.conn, 1, "outpatient", ["I10", "E11.9", "I10"])                 # a rule beats history
        self.assertEqual([(x["code"], x["used"]) for x in s], [("OPD-T1", 0), ("OPD-T2", 3)])
        self.assertEqual(len(DRG.suggest(self.conn, 1, "outpatient", ["I10", "E11.9"], limit=1)), 1)
        self.assertEqual(DRG.suggest(self.conn, 1, "outpatient", ["E11.9", "E11.9"])[0]["rule_for"], ["E11.9"])

    def test_the_diagnoses_of_a_visit(self):
        vid = self.finished(at=0, left=30)
        v = self.conn.execute("SELECT * FROM visits WHERE id = ?", (vid,)).fetchone()
        day = v["ended_at"][:10]
        self.dx(1, "I10", day)
        self.dx(1, "J45.9", "2026-01-01")                                                   # another day: not this visit
        self.dx(1, "K02.1", day, status="cancelled")
        self.dx(2, "E11.9", day)                                                            # another person
        PR.add(self.conn, self.clinic, self.user(), 1, "E11.9", "Type 2 diabetes", now=T94.NOW)
        PR.resolve(self.conn, self.clinic, self.user(), PR.add(self.conn, self.clinic, self.user(), 1, "J44.9", "COPD", now=T94.NOW), now=T94.NOW)
        DRG.add_rule(self.conn, self.clinic, self.user("mgr"), "E11", self.g["OPD-T2"])
        h = DRG.for_visit(self.conn, 1, 1, v)
        self.assertEqual(h["dx"], ["E11.9", "I10"])
        self.assertEqual([x["code"] for x in h["groups"]], ["OPD-T2"])
        self.assertEqual(DRG.diagnoses_for(self.conn, 1, 1, None, None), ["E11.9"])        # no dates: open problems only
        long = self.finished(pid=2, at=0, left=26 * 60)                                       # over midnight: arrival day counts too
        lv = self.conn.execute("SELECT * FROM visits WHERE id = ?", (long,)).fetchone()
        self.assertNotEqual(lv["arrived_at"][:10], lv["ended_at"][:10])
        self.assertEqual(DRG.for_visit(self.conn, 1, 2, lv)["dx"], ["E11.9"])

    def test_the_charge_page_shows_and_preselects_the_suggestion(self):
        vid = self.finished(at=0, left=30)
        DRG.add_rule(self.conn, self.clinic, self.user("mgr"), "E11", self.g["OPD-T2"])
        PR.add(self.conn, self.clinic, self.user(), 1, "E11.9", "Type 2 diabetes", now=T94.NOW)
        self.conn.commit()
        page = self.page(self.login("dent"), "/patients/1/hospital-charges")
        self.assertIn("clinic rule for E11.9", page)
        self.assertIn('value="%d" selected' % self.g["OPD-T2"], page)
        mgr = self.login("mgr")
        self.assertIn("E11", self.page(mgr, "/hospital/drg-rules"))
        self.post(mgr, "/hospital/drg-rules", {"dx": "I10", "code_id": str(self.g["OPD-T1"])})
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM drg_rules").fetchone()[0], 2)
        self.assertEqual(self.login("dent").get("/hospital/drg-rules").status_code, 403)
        self.assertIn("Diagnosis rules", self.page(mgr, "/hospital/tariffs"))
