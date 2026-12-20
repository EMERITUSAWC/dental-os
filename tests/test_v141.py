"""v0.141: the death register, laid out as the WHO international form of medical certificate of cause of death (fields from WHO's DORIS exchange
format): Part 1 lines a to d with the time from onset, Part 2, manner of death, external cause, surgery, autopsy, pregnancy for women, details for a
baby before age one, and the marks for maternal and perinatal death review. All data here is made up."""
import datetime

from tests.test_v119 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import deaths as D, maternity as M, merge, privacy


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET dob = '1990-05-01' WHERE id = 1")
        self.conn.execute("UPDATE patients SET gender = 'Male', dob = '1960-02-01' WHERE id = 2")
        self.conn.commit()

    def die(self, pid=2, at=None, user="dent", causes=("Pneumonia",), manner="disease", surgery="no", autopsy="no", place="here", **kw):
        if self.conn.execute("SELECT gender FROM patients WHERE id = ?", (pid,)).fetchone()[0] == "Female" and "was_pregnant" not in kw:
            kw["was_pregnant"] = "no"
        d = D.record(self.conn, self.clinic, self.user(user), pid, at or iso(-1) + " 23:10", place, list(causes), manner, surgery, autopsy, now=day(), **kw)
        self.conn.commit()
        return d

    def drefused(self, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM deaths ORDER BY id")]
        kw.setdefault("now", day())
        with self.assertRaises(D.DeathError) as cm:
            D.record(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM deaths ORDER BY id")], snap)
        return str(cm.exception)

    def args(self, pid=2, **kw):
        base = dict(died_at=iso(-1) + " 23:10", place="here", causes=["Pneumonia"], manner="disease", surgery="no", autopsy="no")
        base.update(kw)
        return (self.user(base.pop("user", "dent")), pid, base.pop("died_at"), base.pop("place"), base.pop("causes"), base.pop("manner"), base.pop("surgery"),
                base.pop("autopsy")), base


class Record(Svc):
    def test_a_full_certificate(self):
        d = self.die(causes=["Respiratory failure", "Pneumonia", "Chronic obstructive pulmonary disease"], intervals=["2 hours", "5 days", "10 years"],
                     other_conditions=" Type 2 diabetes ", surgery="yes", surgery_on=iso(-10), surgery_reason="Hernia repair", autopsy="yes", autopsy_used="no")
        r = self.conn.execute("SELECT * FROM deaths WHERE id = ?", (d,)).fetchone()
        self.assertEqual((r["died_at"], r["place"], r["cause_a"], r["interval_a"], r["cause_c"], r["interval_c"], r["cause_d"], r["other_conditions"],
                          r["surgery_on"], r["autopsy_used"], r["age_days"], r["certified_by"]),
                         (iso(-1) + " 23:10", "here", "Respiratory failure", "2 hours", "Chronic obstructive pulmonary disease", "10 years", "",
                          "Type 2 diabetes", iso(-10), "no", (datetime.date(2026, 12, 7) - datetime.date(1960, 2, 1)).days, self.user()["id"]))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'death.record'").fetchone()[0], "disease")
        s = D.for_patient(self.conn, self.clinic, 2)["standing"]
        self.assertEqual((s["underlying"], [l["line"] for l in s["lines"]], s["marks"]), ("Chronic obstructive pulmonary disease", ["a", "b", "c"], []))

    def test_who_and_when(self):
        a, kw = self.args(user="asst")
        self.assertIn("dentist or a manager", self.drefused(*a, **kw))
        for pid in (9999, 3, "2", True):
            a, kw = self.args(pid=pid)
            self.assertIn("not found", self.drefused(*a, **kw))
        for at, words in ((iso(0) + " 10:01", "future"), (iso(0), "2026-12-31 14:30"), ("1959-12-31 10:00", "date of birth"), (None, "2026-12-31 14:30"),
                          (iso(-1) + " 9:05", "2026-12-31 14:30"), ("1960-01-31 23:59", "date of birth")):
            a, kw = self.args(died_at=at)
            self.assertIn(words, self.drefused(*a, **kw))
        self.die(at=iso(0) + "T10:00", user="mgr")
        a, kw = self.args()
        self.assertIn("already recorded", self.drefused(*a, **kw))
        self.conn.execute("UPDATE patients SET anonymised_on = ? WHERE id = 2", (iso(0),))
        self.assertIn("anonymised", self.drefused(*a, **kw))

    def test_part_one(self):
        for causes, intervals, words in (([""], [], "line a"), (["  "], [], "line a"), (["A", "", "C"], [], "no empty line"), (["A"], ["", "2 days"], "only on a line"),
                                         (["A", "B", "C", "D", "E"], [], "four lines"), (["x" * 201], [], "200 characters"), (["A"], ["x" * 41], "40 characters")):
            a, kw = self.args(causes=causes, intervals=intervals)
            self.assertIn(words, self.drefused(*a, **kw), causes)
        a, kw = self.args(other_conditions="x" * 301)
        self.assertIn("300 characters", self.drefused(*a, **kw))
        self.die(causes=["A", "B", "C", "D", ""], intervals=["1", "2", "3", "4"])

    def test_codes(self):
        for field, words in (("place", "where the death"), ("manner", "manner of death"), ("surgery", "surgery"), ("autopsy", "autopsy")):
            a, kw = self.args(**{field: "nope"})
            self.assertIn(words, self.drefused(*a, **kw).lower())

    def test_external_causes(self):
        a, kw = self.args(manner="accident")
        self.assertIn("Describe how", self.drefused(*a, **kw))
        a, kw = self.args(manner="assault", external={"how": "Hit", "on": iso(0)})
        self.assertIn("after the death", self.drefused(*a, **kw))
        a, kw = self.args(manner="disease", external={"how": "Fell"})
        self.assertIn("only for an accident", self.drefused(*a, **kw))
        a, kw = self.args(manner="pending", external={"place": "street"})
        self.assertIn("only for an accident", self.drefused(*a, **kw))
        a, kw = self.args(manner="accident", external={"how": "Fell", "place": "moon"})
        self.assertIn("where the injury", self.drefused(*a, **kw))
        a, kw = self.args(manner="accident", external={"how": "Fell", "on": "yesterday"})
        self.assertIn("date of the injury", self.drefused(*a, **kw))
        d = self.die(manner="accident", external={"how": " Road traffic collision as a pedestrian ", "on": iso(-1), "place": "street"})
        r = self.conn.execute("SELECT external_how, external_on, external_place FROM deaths WHERE id = ?", (d,)).fetchone()
        self.assertEqual(r[:], ("Road traffic collision as a pedestrian", iso(-1), "street"))

    def test_surgery_and_autopsy(self):
        for kw_, words in ((dict(surgery="yes"), "reason for the surgery"), (dict(surgery="yes", surgery_reason="R", surgery_on=iso(-30)), "four weeks"),
                           (dict(surgery="yes", surgery_reason="R", surgery_on=iso(0)), "four weeks"), (dict(surgery="no", surgery_reason="R"), "only when"),
                           (dict(surgery="unknown", surgery_on=iso(-3)), "only when"), (dict(autopsy="yes"), "findings were used"),
                           (dict(autopsy="no", autopsy_used="yes"), "only when an autopsy"), (dict(autopsy="yes", autopsy_used="maybe"), "findings")):
            a, kw = self.args(**kw_)
            self.assertIn(words, self.drefused(*a, **kw), kw_)
        self.die(surgery="yes", surgery_reason="R", surgery_on=iso(-29))


class Pregnancy(Svc):
    def test_the_question_is_asked_of_women_10_to_54(self):
        a, kw = self.args(pid=1)
        self.assertIn("Say whether she was pregnant", self.drefused(*a, **kw))
        a, kw = self.args(pid=2, was_pregnant="no")
        self.assertIn("for women", self.drefused(*a, **kw))
        self.conn.execute("UPDATE patients SET dob = '1960-01-01' WHERE id = 1")
        self.conn.commit()
        self.assertFalse(D.asks_pregnancy(dict(self.conn.execute("SELECT * FROM patients WHERE id = 1").fetchone()), datetime.date(2026, 12, 7)))
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 1")
        self.assertTrue(D.asks_pregnancy(dict(self.conn.execute("SELECT * FROM patients WHERE id = 1").fetchone()), datetime.date(2026, 12, 7)))
        p = {"gender": "Female", "dob": "2016-12-07"}
        self.assertTrue(D.asks_pregnancy(p, datetime.date(2026, 12, 7)))
        self.assertFalse(D.asks_pregnancy(p, datetime.date(2026, 12, 6)))
        p = {"gender": "Female", "dob": "1971-12-08"}
        self.assertTrue(D.asks_pregnancy(p, datetime.date(2026, 12, 7)))
        self.assertFalse(D.asks_pregnancy(p, datetime.date(2026, 12, 8)))

    def test_the_answers_hang_together(self):
        for kw_, words in ((dict(was_pregnant="yes"), "when she was pregnant"), (dict(was_pregnant="no", pregnancy_timing="unknown"), "only when she was"),
                           (dict(was_pregnant="unknown", pregnancy_contributed="no"), "only when she was"), (dict(was_pregnant="maybe"), "pregnant"),
                           (dict(was_pregnant="yes", pregnancy_timing="soon"), "when she was")):
            a, kw = self.args(pid=1, **kw_)
            self.assertIn(words, self.drefused(*a, **kw), kw_)

    def test_the_record_is_checked(self):
        self.book(weeks=30)
        a, kw = self.args(pid=1, was_pregnant="no")
        self.assertIn("pregnancy going on", self.drefused(*a, **kw))
        d = self.die(pid=1, was_pregnant="yes", pregnancy_timing="at_death", pregnancy_contributed="unknown", causes=["Eclampsia"])
        self.assertEqual(D.for_patient(self.conn, self.clinic, 1)["standing"]["marks"], ["maternal"])
        self.assertEqual(self.conn.execute("SELECT was_pregnant, pregnancy_timing FROM deaths WHERE id = ?", (d,)).fetchone()[:], ("yes", "at_death"))

    def test_birth_in_the_42_days_before(self):
        self.born(ago=40)
        a, kw = self.args(pid=1, was_pregnant="no")
        self.assertIn("42 days", self.drefused(*a, **kw))
        self.conn.execute("UPDATE deliveries SET delivered_at = ?", (iso(-44) + " 06:00",))       # 43 days before the death
        self.conn.commit()
        self.die(pid=1, was_pregnant="no")

    def test_the_marks(self):
        row = {"was_pregnant": "yes", "pregnancy_timing": "within_42_days", "pregnancy_contributed": "yes", "manner": "disease", "age_days": 9000}
        self.assertEqual(D.marks_of(row), ["maternal"])
        self.assertEqual(D.marks_of({**row, "pregnancy_timing": "43_days_to_1_year"}), ["late_maternal"])
        self.assertEqual(D.marks_of({**row, "pregnancy_timing": "over_1_year"}), [])
        self.assertEqual(D.marks_of({**row, "pregnancy_contributed": "no"}), [])
        self.assertEqual(D.marks_of({**row, "pregnancy_contributed": "unknown"}), ["maternal"])
        self.assertEqual(D.marks_of({**row, "manner": "accident"}), [])
        self.assertEqual(D.marks_of({**row, "was_pregnant": "unknown", "pregnancy_timing": ""}), [])
        self.assertEqual(D.marks_of({**row, "was_pregnant": "no", "age_days": 27}), ["neonatal"])
        self.assertEqual(D.marks_of({**row, "was_pregnant": "no", "age_days": 28}), [])
        self.assertEqual(D.marks_of({**row, "was_pregnant": "no", "age_days": None}), [])


class Infant(Svc):
    def test_baby_details(self):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-20),))
        self.conn.commit()
        for kw_, words in ((dict(weight_g=199), "birth weight"), (dict(weight_g=7001), "birth weight"), (dict(weeks=19), "weeks"), (dict(weeks=46), "weeks"),
                           (dict(mother_age=9), "mother"), (dict(mother_age=71), "mother"), (dict(multiple="twins"), "multiple"), (dict(weight_g="3000"), "birth weight")):
            a, kw = self.args(infant=kw_)
            self.assertIn(words, self.drefused(*a, **kw).lower(), kw_)
        d = self.die(infant={"multiple": "yes", "weight_g": 1800, "weeks": 34, "mother_age": 19})
        r = self.conn.execute("SELECT * FROM deaths WHERE id = ?", (d,)).fetchone()
        self.assertEqual((r["multiple_birth"], r["birth_weight_g"], r["birth_weeks"], r["mother_age"], r["age_days"]), ("yes", 1800, 34, 19, 19))
        self.assertEqual(D.for_patient(self.conn, self.clinic, 2)["standing"]["marks"], ["neonatal"])

    def test_only_before_age_one(self):
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-366),))       # 365 days old at death
        self.conn.commit()
        a, kw = self.args(infant={"weight_g": 3000})
        self.assertIn("before age one", self.drefused(*a, **kw))
        a2, kw2 = self.args(infant={"mother_age": 20})
        self.assertIn("before age one", self.drefused(*a2, **kw2))
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 2")
        self.assertIn("before age one", self.drefused(*a, **kw))
        self.conn.execute("UPDATE patients SET dob = ? WHERE id = 2", (iso(-365),))       # 364 days old
        self.conn.commit()
        self.die(infant={"weight_g": 3000})


class Strike(Svc):
    def test_strike(self):
        d = self.die()
        for user, reason, words in (("asst", "duplicate", "dentist or a manager"), ("dent", "nope", "from the list")):
            with self.assertRaises(D.DeathError) as cm:
                D.strike(self.conn, self.clinic, self.user(user), d, reason, now=day())
            self.assertIn(words, str(cm.exception))
            self.conn.rollback()
        D.strike(self.conn, self.clinic, self.user("mgr"), d, "wrong_person", now=day())
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT void_reason, voided_at, voided_by FROM deaths").fetchone()[:], ("wrong_person", iso(0), self.user("mgr")["id"]))
        with self.assertRaises(D.DeathError):
            D.strike(self.conn, self.clinic, self.user("mgr"), d, "duplicate", now=day())
        self.conn.rollback()
        with self.assertRaises(D.DeathError):
            D.strike(self.conn, self.clinic, self.user("mgr2"), d, "duplicate", now=day())
        self.conn.rollback()
        f = D.for_patient(self.conn, self.clinic, 2)
        self.assertEqual((f["standing"], len(f["rows"])), (None, 1))
        self.die()                                                                     # a new standing record after the wrong one is struck
        f = D.for_patient(self.conn, self.clinic, 2)
        self.assertEqual([r["void_reason"] for r in f["rows"]], ["", "wrong_person"])
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'death.strike'").fetchone()[0], "wrong_person")


class Report(Svc):
    def test_report(self):
        self.conn.execute("UPDATE patients SET gender = 'Female', dob = ? WHERE id = 2", (iso(-10),))
        self.conn.commit()
        self.die(pid=2, at=iso(-2) + " 08:00", causes=["Sepsis", "Prematurity"], place="here")
        self.die(pid=1, at=iso(-1) + " 08:00", causes=["Haemorrhage", " postpartum   HAEMORRHAGE "], manner="disease", place="home",
                 was_pregnant="yes", pregnancy_timing="within_42_days")
        r = D.report(self.conn, self.clinic, iso(-2), iso(-1))
        self.assertEqual((r["total"], r["manners"]["disease"], r["places"]["here"], r["places"]["home"], r["marks"], r["under_five"]),
                         (2, 2, 1, 1, {"maternal": 1, "late_maternal": 0, "neonatal": 1}, 1))
        self.assertEqual([(c["cause"], c["count"]) for c in r["causes"]], [("postpartum   HAEMORRHAGE", 1), ("Prematurity", 1)])
        self.assertEqual(D.report(self.conn, self.clinic, iso(-1), iso(-1))["total"], 1)
        self.assertEqual(D.report(self.conn, self.clinic, iso(0), iso(0))["total"], 0)
        self.assertEqual(D.report(self.conn, self.other, iso(-2), iso(-1))["total"], 0)
        D.strike(self.conn, self.clinic, self.user(), self.conn.execute("SELECT id FROM deaths WHERE patient_id = 2").fetchone()[0], "duplicate", now=day())
        self.conn.commit()
        self.assertEqual(D.report(self.conn, self.clinic, iso(-2), iso(-1))["total"], 1)
        for s, e, words in (("x", iso(0), "2026-12-31"), (iso(0), iso(-1), "before the start"), (iso(-732), iso(0), "two years")):
            with self.assertRaises(D.DeathError) as cm:
                D.report(self.conn, self.clinic, s, e)
            self.assertIn(words, str(cm.exception))

    def test_causes_grouped_and_under_five_edge(self):
        for pid, dob in ((1, None), (2, "2021-12-07")):
            self.conn.execute("UPDATE patients SET dob = ? WHERE id = ?", (dob, pid))
        self.conn.execute("UPDATE patients SET gender = 'Male' WHERE id = 1")
        self.conn.commit()
        self.die(pid=1, causes=["Malaria"])
        self.die(pid=2, causes=[" MALARIA "])
        r = D.report(self.conn, self.clinic, iso(-1), iso(-1))
        self.assertEqual(([(c["cause"], c["count"]) for c in r["causes"]], r["under_five"], r["review"]), ([("Malaria", 2)], 0, []))
        self.assertEqual(D._years_from_days({"died_at": "2026-12-07 10:00", "age_days": (datetime.date(2026, 12, 7) - datetime.date(2021, 12, 7)).days}), 5)
        self.assertEqual(D._years_from_days({"died_at": "2026-12-07 10:00", "age_days": (datetime.date(2026, 12, 7) - datetime.date(2021, 12, 8)).days}), 4)


class Database(Svc):
    def test_checks(self):
        d = self.die()
        D.strike(self.conn, self.clinic, self.user(), d, "duplicate", now=day())
        self.conn.commit()
        cols = "clinic_id, patient_id, died_at, place, cause_a, manner, surgery, autopsy, certified_by"
        ok = [1, 2, iso(-1) + " 10:00", "here", "X", "disease", "no", "no", self.user()["id"]]
        self.conn.execute(f"INSERT INTO deaths({cols}) VALUES (?,?,?,?,?,?,?,?,?)", ok)
        self.conn.commit()
        with self.assertRaises(Exception):                                             # a second standing record
            self.conn.execute(f"INSERT INTO deaths({cols}) VALUES (?,?,?,?,?,?,?,?,?)", ok)
        self.conn.rollback()
        bad = ((", was_pregnant", "yes"), (", pregnancy_timing", "at_death"), (", pregnancy_contributed", "no"), (", surgery_reason", "R"),
               (", autopsy_used", "no"), (", external_how", "Fell"), (", external_place", "farm"), (", birth_weight_g", 100), (", void_reason", "duplicate"))
        ok[1] = 1
        for col, val in bad:
            with self.assertRaises(Exception):
                self.conn.execute(f"INSERT INTO deaths({cols}{col}) VALUES (?,?,?,?,?,?,?,?,?,?)", ok + [val])
            self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute(f"INSERT INTO deaths({cols}) VALUES (?,?,?,?,?,?,?,?,?)", ok[:4] + [""] + ok[5:])
        self.conn.rollback()

    def test_privacy_and_merge(self):
        self.assertIn("deaths", privacy.DIRECT)
        self.conn.execute("UPDATE patients SET gender = 'Male' WHERE id = 1")
        self.conn.commit()
        self.die(pid=1, manner="accident", external={"how": "Struck by a named driver"})
        d2 = self.die(pid=2)
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.assertIn("Both records have a death recorded", str(cm.exception))
        self.conn.rollback()
        D.strike(self.conn, self.clinic, self.user(), d2, "wrong_person", now=day())
        self.conn.commit()
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 1, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM deaths WHERE patient_id = 1").fetchone()[0], 2)
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 1, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual({r[0] for r in self.conn.execute("SELECT external_how FROM deaths")}, {""})


class Pages(Svc):
    def test_record_print_and_report(self):
        dent = self.login("dent")
        self.assertIn("/deaths/patient/2", self.page(dent, "/patients/2/problems"))
        self.assertIn("/deaths", self.page(dent, "/registers"))
        page = self.page(dent, "/deaths/patient/2")
        self.assertIn("Record a death", page)
        self.assertNotIn("For a woman", page)
        self.assertIn("For a woman", self.page(dent, "/deaths/patient/1"))
        from dental_os.services.timeutil import now_local
        at = (now_local(self.clinic["timezone"]) - datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        form = {"died_at": at, "place": "here", "cause_a": "Respiratory failure", "interval_a": "1 hour", "cause_b": "<b>Pneumonia</b>", "manner": "disease",
                "surgery": "no", "autopsy": "no", "birth_weight_g": ""}
        self.post(dent, "/deaths/patient/2", form)
        r = self.conn.execute("SELECT * FROM deaths").fetchone()
        self.assertEqual((r["cause_a"], r["cause_b"], r["interval_a"]), ("Respiratory failure", "<b>Pneumonia</b>", "1 hour"))
        page = self.page(dent, "/deaths/patient/2")
        for word in ("Print the medical certificate of cause of death", "&lt;b&gt;Pneumonia&lt;/b&gt;"):
            self.assertIn(word, page)
        self.assertNotIn("Record a death", page)
        cert = self.page(dent, f"/deaths/{r['id']}/certificate")
        for word in ("Medical certificate of cause of death", "Respiratory failure", "Kofi Young", "Certified by"):
            self.assertIn(word, cert)
        self.assertIn("&lt;b&gt;Pneumonia&lt;/b&gt;</td><td>1</td>", self.page(dent, f"/deaths?start={at[:10]}&end={at[:10]}"))
        bad = self.post(dent, "/deaths/patient/1", {**form, "birth_weight_g": "x", "was_pregnant": "no"}, follow_redirects=True)
        self.assertIn("Give the birth weight in grams", bad.get_data(as_text=True))
        self.post(dent, f"/deaths/{r['id']}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM deaths").fetchone()[0], "duplicate")
        self.assertIn("Struck out", self.page(dent, f"/deaths/{r['id']}/certificate"))
        for url in ("/deaths/9999/strike",):
            self.assertEqual(self.post(dent, url, {"reason": "duplicate"}).status_code, 404)
        self.assertEqual(dent.get("/deaths/9999/certificate").status_code, 404)
        self.assertEqual(dent.get("/deaths/patient/9999").status_code, 404)
        desk = self.login("desk")
        self.assertNotEqual(desk.get("/deaths/patient/2").status_code, 200)
