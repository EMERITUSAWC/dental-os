"""v0.100: register reviews with readings, targets the clinic sets, and review reminders on the send list. Names are made up."""
import datetime

from tests.test_v99 import Svc, NOW
from dental_os.services import outbox, problems as PR, msgtemplates as MT


class Readings(Svc):
    def test_a_review_keeps_its_readings_and_the_register_shows_the_newest(self):
        self.add()
        PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", "2026-06-01", now=NOW, readings={"systolic": "150", "diastolic": "95", "hba1c": "64"})
        PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", "2026-09-01", now=NOW, readings={"hba1c": " 58 "})
        PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", "2026-03-01", now=NOW, readings={"systolic": "120", "diastolic": "70"})
        r = PR.members(self.conn, self.clinic, "diabetes", now=NOW)[0]["readings"]
        self.assertEqual((r["bp"], r["bp_on"], r["hba1c"], r["hba1c_on"], r["peak_flow"]), ((150, 95), "2026-06-01", 58, "2026-09-01", None))
        rows = [(v["reviewed_on"], v["systolic"], v["diastolic"], v["hba1c"], v["peak_flow"]) for v in PR.reviews_for_patient(self.conn, 1, 1)]
        self.assertEqual(rows, [("2026-09-01", None, None, 58, None), ("2026-06-01", 150, 95, 64, None), ("2026-03-01", 120, 70, None, None)])
        self.add(code="J45.9", title="Asthma")
        PR.review(self.conn, self.clinic, self.user(), 1, "asthma", "2026-12-01", now=NOW, readings={"peak_flow": "420", "systolic": "", "diastolic": ""})
        r = PR.members(self.conn, self.clinic, "asthma", now=NOW)[0]["readings"]
        self.assertEqual((r["bp"], r["peak_flow"], r["peak_flow_on"]), ((150, 95), 420, "2026-12-01"))     # readings follow the person
        self.assertEqual((r["hba1c"], r["hba1c_on"]), (58, "2026-09-01"))                                   # a later review without one
        self.assertEqual(PR.latest_readings(self.conn, 2, 1)["bp"], None)                                     # not across clinics

    def test_bad_readings_are_refused(self):
        self.add()
        for bad in ({"systolic": "130"}, {"diastolic": "85"}, {"systolic": "85", "diastolic": "130"}, {"systolic": "85", "diastolic": "85"},
                    {"systolic": "130.5", "diastolic": "85"}, {"systolic": "301", "diastolic": "85"}, {"systolic": "49", "diastolic": "20"},
                    {"systolic": "130", "diastolic": "19"}, {"systolic": "130", "diastolic": "201"}, {"hba1c": "14"}, {"hba1c": "251"},
                    {"hba1c": "7.5"}, {"peak_flow": "29"}, {"peak_flow": "1001"}, {"peak_flow": "-300"}, {"systolic": "１３０", "diastolic": "85"}):
            self.refused("register_reviews", PR.review, self.conn, self.clinic, self.user(), 1, "diabetes", now=NOW, readings=bad)
        for good in ({"systolic": "300", "diastolic": "200"}, {"systolic": "50", "diastolic": "20"}, {"hba1c": "15"}, {"hba1c": "250"},
                     {"peak_flow": "30"}, {"peak_flow": "1000"}):
            PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", now=NOW, readings=good)
            self.conn.execute("DELETE FROM register_reviews")
        self.conn.commit()
        with self.assertRaises(Exception):                       # the database refuses a top number below the bottom one too
            self.conn.execute("INSERT INTO register_reviews(clinic_id, patient_id, register, reviewed_on, systolic, diastolic) VALUES (1,1,'diabetes','2026-12-01',80,90)")
        self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO register_reviews(clinic_id, patient_id, register, reviewed_on, systolic) VALUES (1,1,'diabetes','2026-12-01',120)")
        self.conn.rollback()


class Targets(Svc):
    def test_targets_are_the_clinics_and_mark_who_is_above(self):
        self.add()
        self.add(pid=2, code="E10.9", title="Type 1 diabetes")
        PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", "2026-11-01", now=NOW, readings={"systolic": "141", "diastolic": "80", "hba1c": "53"})
        PR.review(self.conn, self.clinic, self.user(), 2, "diabetes", "2026-11-01", now=NOW, readings={"systolic": "140", "diastolic": "90", "hba1c": "54"})
        m = {x["patient_id"]: x for x in PR.members(self.conn, self.clinic, "diabetes", now=NOW)}
        self.assertEqual([m[i]["above"] for i in (1, 2)], [False, False])                                    # no targets built in
        PR.set_targets(self.conn, self.clinic, self.user("mgr"), "diabetes", "140", "90", "53")
        m = {x["patient_id"]: x for x in PR.members(self.conn, self.clinic, "diabetes", now=NOW)}
        self.assertEqual([(m[i]["bp_above"], m[i]["hba1c_above"], m[i]["above"]) for i in (1, 2)], [(True, False, True), (False, True, True)])
        PR.review(self.conn, self.clinic, self.user(), 1, "diabetes", "2026-12-01", now=NOW, readings={"systolic": "130", "diastolic": "91"})
        m = {x["patient_id"]: x for x in PR.members(self.conn, self.clinic, "diabetes", now=NOW)}
        self.assertEqual((m[1]["bp_above"], m[1]["readings"]["bp"]), (True, (130, 91)))                       # the bottom number alone is over
        s = {x["register"]: x["above"] for x in PR.summary(self.conn, self.clinic, now=NOW)}
        self.assertEqual(s, {"diabetes": 2, "hypertension": 0, "asthma": 0, "copd": 0})
        self.assertEqual(PR.settings(self.conn, 1)["diabetes"], {"months": 12, "bp_sys_target": 140, "bp_dia_target": 90, "hba1c_target": 53})
        self.assertEqual(PR.settings(self.conn, 2)["diabetes"]["hba1c_target"], None)
        PR.set_targets(self.conn, self.clinic, self.user("mgr"), "diabetes", "", "", "")                      # cleared again
        self.assertEqual(PR.summary(self.conn, self.clinic, now=NOW)[0]["above"], 0)
        PR.set_interval(self.conn, self.clinic, self.user("mgr"), "hypertension", "6")
        PR.set_targets(self.conn, self.clinic, self.user("mgr"), "hypertension", "150", "90")
        self.assertEqual(PR.settings(self.conn, 1)["hypertension"], {"months": 6, "bp_sys_target": 150, "bp_dia_target": 90, "hba1c_target": None})
        self.assertEqual(self.count("register_settings"), 2)

    def test_bad_targets_are_refused(self):
        for who, reg, a in (("dent", "diabetes", ("140", "90", "")), ("mgr", "gout", ("140", "90", "")), ("mgr", "diabetes", ("140", "", "")),
                            ("mgr", "diabetes", ("", "90", "")), ("mgr", "diabetes", ("90", "90", "")), ("mgr", "diabetes", ("79", "40", "")),
                            ("mgr", "diabetes", ("221", "90", "")), ("mgr", "diabetes", ("140", "39", "")), ("mgr", "diabetes", ("140", "141", "")),
                            ("mgr", "diabetes", ("", "", "19")), ("mgr", "diabetes", ("", "", "201")), ("mgr", "hypertension", ("", "", "53")),
                            ("mgr", "diabetes", ("", "", "6.5"))):
            self.refused("register_settings", PR.set_targets, self.conn, self.clinic, self.user(who), reg, *a)
        PR.set_targets(self.conn, self.clinic, self.user("mgr"), "diabetes", "220", "40", "20")
        PR.set_targets(self.conn, self.clinic, self.user("mgr"), "diabetes", "80", "40", "200")
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'register.targets'").fetchall()[0][0], "diabetes")


class Reminders(Svc):
    def setUp(self):
        super().setUp()
        self.add(pid=1, code="I10", title="Essential hypertension", at=datetime.datetime(2025, 1, 1, 9, 0))
        self.add(pid=2, code="I10", title="Essential hypertension", at=datetime.datetime(2025, 1, 1, 9, 0))
        self.conn.execute("UPDATE patients SET reminders_ok = 0 WHERE id = 2")

    def test_reminders_go_only_to_people_due_who_agreed(self):
        n = PR.queue_reminders(self.conn, self.clinic, self.user(), "hypertension", now=NOW)
        self.assertEqual(n, {"queued": 1, "no_consent": 1, "already": 0})
        self.assertEqual(PR.queue_reminders(self.conn, self.clinic, self.user(), "hypertension", now=NOW), {"queued": 0, "no_consent": 1, "already": 1})
        o = self.conn.execute("SELECT * FROM outbox WHERE kind = 'register_review'").fetchone()
        self.assertEqual((o["patient_id"], o["purpose"], o["dedupe_key"]), (1, "care", "regrev:hypertension:1:2025-01-01"))
        p, text = outbox.text_for(self.conn, self.clinic, o)
        self.assertEqual(text, "Hello Ama, this is %s. It is time for your regular health review. Reply to this message and we will find a time that suits you." % self.clinic["name"])
        for word in ("hypertension", "blood", "pressure", "diabetes", "asthma"):
            self.assertNotIn(word, text.lower())
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'register.remind'").fetchone()[0], "hypertension, 1 queued")
        self.assertEqual(PR.queue_reminders(self.conn, self.clinic, self.user(), "diabetes", now=NOW), {"queued": 0, "no_consent": 0, "already": 0})
        self.refused("outbox", PR.queue_reminders, self.conn, self.clinic, self.user("desk"), "hypertension", now=NOW)
        self.refused("outbox", PR.queue_reminders, self.conn, self.clinic, self.user(), "gout", now=NOW)

    def test_nobody_is_reminded_before_they_are_due(self):
        self.conn.execute("UPDATE patients SET reminders_ok = 1 WHERE id = 2")
        PR.review(self.conn, self.clinic, self.user(), 1, "hypertension", "2026-12-08", now=NOW)
        self.assertEqual(PR.queue_reminders(self.conn, self.clinic, self.user(), "hypertension", now=NOW), {"queued": 1, "no_consent": 0, "already": 0})
        self.assertEqual([r[0] for r in self.conn.execute("SELECT patient_id FROM outbox WHERE kind = 'register_review'")], [2])

    def test_a_person_reviewed_since_is_dropped_from_the_send_list(self):
        PR.queue_reminders(self.conn, self.clinic, self.user(), "hypertension", now=NOW)
        self.assertTrue(PR.still_due(self.conn, self.clinic, 1, "regrev:hypertension:1:2025-01-01", NOW))
        for key in ("regrev:hypertension:1:2025-01-02", "regrev:gout:1:2025-01-01", "regrev:hypertension:1", "", None):
            self.assertFalse(PR.still_due(self.conn, self.clinic, 1, key, NOW))
        self.assertFalse(PR.still_due(self.conn, self.clinic, 1, "regrev:hypertension:1:2025-01-01", datetime.datetime(2024, 12, 1, 9, 0)))
        PR.review(self.conn, self.clinic, self.user(), 1, "hypertension", "2026-12-07", now=NOW)
        self.conn.commit()
        outbox.refresh(self.conn, self.clinic)
        o = self.conn.execute("SELECT status, skip_reason FROM outbox WHERE kind = 'register_review'").fetchone()
        self.assertEqual((o["status"], o["skip_reason"]), ("skipped", "Already handled"))

    def test_the_wording_is_a_template_the_clinic_can_change_and_is_translated(self):
        self.assertIn("register_review", MT.KINDS)
        self.assertIn("register_review", outbox.KINDS)
        from dental_os.services import whatsapp, i18n_es, i18n_pt, i18n_ar, i18n_fr
        self.assertIn("register_review", whatsapp.KINDS)
        for mod in (i18n_es, i18n_pt, i18n_ar):
            self.assertIn("{first_name}", mod.STARTERS["register_review"])
        self.assertIn("register_review", i18n_fr.STARTERS_FR)


class Pages(Svc):
    def test_readings_targets_and_reminders_through_the_pages(self):
        dent, mgr = self.login("dent"), self.login("mgr")
        self.post(dent, "/patients/1/problems", {"code": "E11.9", "title": "Type 2 diabetes", "onset": ""})
        self.post(dent, "/patients/1/registers/diabetes/review", {"on": "", "systolic": "152", "diastolic": "96", "hba1c": "70"})
        page = self.page(dent, "/patients/1/problems")
        self.assertIn("152/96", page)
        self.assertIn("HbA1c (mmol/mol)", page)
        self.post(mgr, "/registers/targets", {"register": "diabetes", "bp_sys": "140", "bp_dia": "90", "hba1c": "53"})
        page = self.page(dent, "/registers?register=diabetes")
        self.assertIn("152/96", page)
        self.assertEqual(page.count("Above target"), 3)                                                   # the column head and both pills
        self.post(dent, "/registers/targets", {"register": "diabetes", "bp_sys": "", "bp_dia": "", "hba1c": ""})
        self.assertEqual(self.db().execute("SELECT hba1c_target FROM register_settings").fetchone()[0], 53)
        self.post(dent, "/patients/1/registers/diabetes/review", {"on": "2026-01-01", "systolic": "90", "diastolic": "120"})
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM register_reviews").fetchone()[0], 1)
        self.assertEqual(self.post(dent, "/registers/gout/remind", {}).status_code, 404)
        self.assertEqual(self.post(self.login("desk"), "/registers/diabetes/remind", {}).status_code, 403)
