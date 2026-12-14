"""v0.102: the registers linked to the rest of the record. Blood pressure from the Vitals page counts as the newest reading, and
register diagnoses on treatments are suggested for the problem list. Names are made up."""
import datetime

from tests.test_v99 import Svc, NOW
from dental_os.services import ghclaims, problems as PR


class Linked(Svc):
    def setUp(self):
        super().setUp()
        cur = self.conn.execute("INSERT INTO procedure_codes(clinic_id, code, name) VALUES (1, 'T1', 'Check-up')")
        self.code_id = cur.lastrowid
        ghclaims.add_diagnosis(self.conn, self.clinic, 1, "E11.9", "Type 2 diabetes mellitus without complications")

    def proc(self, pid, dx, status="done", on="2026-05-01"):
        self.conn.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, planned_on, done_on, dx_code)
                             VALUES (1, ?, ?, ?, ?, ?, ?)""", (pid, self.code_id, status, on, on if status == "done" else None, dx))

    def vitals(self, pid, when, sys_, dia, clinic=1):
        self.conn.execute("INSERT INTO vitals(clinic_id, patient_id, taken_at, bp_systolic, bp_diastolic) VALUES (?,?,?,?,?)",
                          (clinic, pid, when, sys_, dia))


class Vitals(Linked):
    def test_the_newest_blood_pressure_comes_from_vitals_or_a_review(self):
        self.add(code="I10", title="Essential hypertension")
        self.assertEqual(PR.latest_readings(self.conn, 1, 1)["bp"], None)
        self.vitals(1, "2026-11-01 09:30", 150, 95)
        r = PR.latest_readings(self.conn, 1, 1)
        self.assertEqual((r["bp"], r["bp_on"], r["bp_from"]), ((150, 95), "2026-11-01", "vitals"))
        PR.review(self.conn, self.clinic, self.user(), 1, "hypertension", "2026-11-01", now=NOW, readings={"systolic": "138", "diastolic": "85"})
        r = PR.latest_readings(self.conn, 1, 1)
        self.assertEqual((r["bp"], r["bp_from"]), ((138, 85), "review"))                         # a review wins on the same day
        self.vitals(1, "2026-11-20 10:00", 160, 100)
        self.vitals(1, "2026-11-10 10:00", 120, 70)
        self.vitals(1, "2026-12-01 10:00", None, None)                                           # a temperature only, say
        self.vitals(2, "2026-12-05 10:00", 110, 60)
        self.vitals(1, "2026-12-06 10:00", 100, 60, clinic=2)
        r = PR.latest_readings(self.conn, 1, 1)
        self.assertEqual((r["bp"], r["bp_on"], r["bp_from"]), ((160, 100), "2026-11-20", "vitals"))
        PR.set_targets(self.conn, self.clinic, self.user("mgr"), "hypertension", "140", "90")
        m = PR.members(self.conn, self.clinic, "hypertension", now=NOW)[0]
        self.assertEqual((m["readings"]["bp"], m["bp_above"]), ((160, 100), True))
        self.conn.commit()
        page = self.page(self.login("dent"), "/registers?register=hypertension")
        self.assertIn("160/100", page)
        self.assertIn("(Vitals)", page)
        self.assertIn("from the Vitals page", self.page(self.login("dent"), "/patients/1/problems"))


class Suggestions(Linked):
    def test_register_diagnoses_on_treatments_are_suggested_until_added(self):
        self.proc(1, "E11.9", on="2026-05-01")
        self.proc(1, "E11.9", status="planned", on="2026-03-01")
        self.proc(1, "K02.1")                                                                   # tooth decay: on no register
        self.proc(1, "J45.9", status="cancelled")                                               # a cancelled treatment does not count
        self.proc(1, "I10", status="voided")
        self.proc(2, "I10")
        s = PR.suggestions(self.conn, 1, 1)
        self.assertEqual([(x["code"], x["register"], x["first_seen"], x["title"]) for x in s],
                         [("E11.9", "diabetes", "2026-03-01", "Type 2 diabetes mellitus without complications")])
        self.assertEqual(PR.suggestions(self.conn, 2, 1), [])                                   # not across clinics
        possible = PR.possible_members(self.conn, self.clinic, "diabetes")
        self.assertEqual([(m["patient_id"], m["codes"], m["first_seen"]) for m in possible], [(1, "E11.9", "2026-03-01")])
        self.assertEqual([m["patient_id"] for m in PR.possible_members(self.conn, self.clinic, "hypertension")], [2])
        self.proc(1, "E14", on="2026-01-01")
        self.assertEqual([(m["codes"], m["first_seen"]) for m in PR.possible_members(self.conn, self.clinic, "diabetes")], [("E11.9, E14", "2026-01-01")])
        self.conn.execute("DELETE FROM procedures WHERE dx_code = 'E14'")
        s = {x["register"]: x["possible"] for x in PR.summary(self.conn, self.clinic, now=NOW)}
        self.assertEqual(s, {"diabetes": 1, "hypertension": 1, "asthma": 0, "copd": 0})
        self.add(code="E11.9", title="")                                                        # the title comes from the clinic's list
        self.assertEqual(PR.suggestions(self.conn, 1, 1), [])
        self.assertEqual(PR.possible_members(self.conn, self.clinic, "diabetes"), [])
        self.add(code="E10.9", title="Type 1 diabetes")                                         # another diabetes code counts as on the register
        self.proc(1, "E14", on="2026-06-01")
        self.assertEqual(PR.possible_members(self.conn, self.clinic, "diabetes"), [])
        self.assertEqual([x["code"] for x in PR.suggestions(self.conn, 1, 1)], ["E14"])          # but the code itself is still suggested
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 2")
        self.assertEqual(PR.possible_members(self.conn, self.clinic, "hypertension"), [])
        self.refused("patient_problems", PR.possible_members, self.conn, self.clinic, "gout")

    def test_suggestions_through_the_pages(self):
        self.proc(1, "E11.9")
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/patients/1/problems")
        self.assertIn("Suggested from diagnoses on treatments", page)
        self.assertIn("Add to the problem list", page)
        self.assertIn("Possible members", self.page(dent, "/registers?register=diabetes"))
        self.post(dent, "/patients/1/problems", {"code": "E11.9"})
        self.assertEqual(self.db().execute("SELECT title FROM patient_problems").fetchone()[0], "Type 2 diabetes mellitus without complications")
        self.assertNotIn("Suggested from diagnoses on treatments", self.page(dent, "/patients/1/problems"))
        self.assertEqual(self.login("desk").get("/patients/1/problems").status_code, 403)
