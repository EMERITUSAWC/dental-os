"""v0.95: lab reference ranges by sex and age, panels of tests ordered together, and alerts for critical results. The limits and values
here are made up for the tests; they are not clinical advice."""
import re

from tests import test_v84 as T84
from dental_os.services import labpanels as LP, labtests as LT, merge, privacy


class Svc(T84.Svc):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 1")          # Ama, born 1990
        self.conn.execute("UPDATE patients SET gender = 'Male' WHERE id = 2")            # Kofi, born 2016
        self.conn.commit()

    def crit(self, code="K", name="Potassium", low="3.5", high="5.0", crit_low="2.5", crit_high="6.5"):
        return LT.save_test(self.conn, self.clinic, 1, None, code, name, "blood", "mmol/L", low, high, "15", crit_low=crit_low, crit_high=crit_high)

    def refused(self, table, fn, *a, **kw):
        self.conn.commit()
        before = self.count(table)
        with self.assertRaises(LT.LabError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual(self.count(table), before, "a refused request must store nothing")
        return str(cm.exception)


class Ranges(Svc):
    def test_the_most_fitting_range_is_used_and_copied_onto_the_order(self):
        tid = self.mk(low="12", high="17")
        LP.add_range(self.conn, self.clinic, 1, tid, "female", "18", "", "11.5", "15.5")
        LP.add_range(self.conn, self.clinic, 1, tid, "any", "0", "18", "10", "14")
        LP.add_range(self.conn, self.clinic, 1, tid, "male", "5", "12", "11", "13.5")         # a band for boys of 5 to 11 beats the one for anyone
        ama = self.resulted("11.8", tid=tid)
        o = LT.get_order(self.conn, 1, ama)
        self.assertEqual((o["ref_low"], o["ref_high"], o["flag"]), ("11.5", "15.5", "N"))         # the women's range, not the test's 12
        self.assertIsNotNone(o["range_id"])
        kofi = self.resulted("13.8", tid=tid, pid=2)
        o = LT.get_order(self.conn, 1, kofi)
        self.assertEqual((o["ref_low"], o["ref_high"], o["flag"]), ("11", "13.5", "H"))         # his own sex first, even with an "any" band
        self.conn.execute("UPDATE patients SET gender = '' WHERE id = 1")
        LT.verify(self.conn, self.clinic, self.user("mgr"), ama)
        third = self.resulted("11.8", tid=tid)
        o = LT.get_order(self.conn, 1, third)
        self.assertEqual((o["ref_low"], o["ref_high"], o["flag"], o["range_id"]), ("12", "17", "L", None))   # no sex known: the test's own

    def test_a_person_with_no_birthday_only_gets_ranges_for_every_age(self):
        tid = self.mk(low="12", high="17")
        LP.add_range(self.conn, self.clinic, 1, tid, "any", "0", "18", "10", "14")
        LP.add_range(self.conn, self.clinic, 1, tid, "female", "", "", "11", "16")
        self.conn.execute("UPDATE patients SET dob = NULL WHERE id = 1")
        o = LT.get_order(self.conn, 1, self.resulted("11.5", tid=tid))
        self.assertEqual((o["ref_low"], o["ref_high"]), ("11", "16"))

    def test_a_range_for_the_persons_own_sex_wins_even_when_wider(self):
        tid = self.mk(low="12", high="17")
        LP.add_range(self.conn, self.clinic, 1, tid, "female", "0", "", "11.5", "15.5")
        LP.add_range(self.conn, self.clinic, 1, tid, "any", "18", "", "13", "17")
        o = LT.get_order(self.conn, 1, self.resulted("12", tid=tid))
        self.assertEqual((o["ref_low"], o["ref_high"]), ("11.5", "15.5"))

    def test_the_upper_age_is_not_counted_in(self):
        tid = self.mk(low="12", high="17")
        dob = self.conn.execute("SELECT dob FROM patients WHERE id = 1").fetchone()[0]
        age = LT._age(dob, LT._today(self.clinic))
        LP.add_range(self.conn, self.clinic, 1, tid, "any", "0", str(age), "10", "14")
        o = LT.get_order(self.conn, 1, self.resulted("12.5", tid=tid))
        self.assertEqual((o["ref_low"], o["range_id"]), ("12", None))
        LP.add_range(self.conn, self.clinic, 1, tid, "any", str(age), str(age + 1), "9", "13")
        LT.verify(self.conn, self.clinic, self.user("mgr"), self.conn.execute("SELECT max(id) FROM lab_orders").fetchone()[0])
        o = LT.get_order(self.conn, 1, self.resulted("12.5", tid=tid))
        self.assertEqual((o["ref_low"], o["ref_high"]), ("9", "13"))

    def test_an_age_band_is_never_used_without_a_real_birthday(self):
        tid = self.mk(low="12", high="17")
        LP.add_range(self.conn, self.clinic, 1, tid, "any", "0", "100", "10", "14")
        for dob in (None, "2999-01-01", "not a date"):
            self.conn.execute("UPDATE patients SET dob = ? WHERE id = 1", (dob,))
            oid = self.resulted("12.5", tid=tid)
            self.assertEqual(LT.get_order(self.conn, 1, oid)["ref_low"], "12", dob)
            LT.verify(self.conn, self.clinic, self.user("mgr"), oid)

    def test_a_changed_range_never_moves_an_old_flag(self):
        tid = self.mk()
        rid = LP.add_range(self.conn, self.clinic, 1, tid, "female", "18", "", "11.5", "15.5")
        oid = self.resulted("11.8", tid=tid)
        LP.remove_range(self.conn, self.clinic, 1, rid)
        o = LT.get_order(self.conn, 1, oid)
        self.assertEqual((o["ref_low"], o["flag"]), ("11.5", "N"))

    def test_bad_and_overlapping_ranges_are_refused(self):
        tid = self.mk()
        LP.add_range(self.conn, self.clinic, 1, tid, "female", "18", "65", "11", "15")
        bad = [(tid, "child", "0", "", "1", "2"), (tid, "any", "-1", "", "1", "2"), (tid, "any", "x", "", "1", "2"), (tid, "any", "10", "10", "1", "2"),
               (tid, "any", "131", "", "1", "2"), (tid, "any", "0", "132", "1", "2"), (tid, "any", "0", "", "", ""), (tid, "any", "0", "", "5", "1"),
               (tid, "any", "0", "", "1e5", ""), (tid, "female", "60", "", "11", "15"), (tid, "female", "0", "19", "11", "15"),
               (9999, "any", "0", "", "1", "2"), (None, "any", "0", "", "1", "2")]
        for b in bad:
            self.refused("lab_test_ranges", LP.add_range, self.conn, self.clinic, 1, *b)
        self.refused("lab_test_ranges", LP.add_range, self.conn, self.clinic, 1, tid, "female", "64", "70", "11", "15")   # one year shared
        LP.add_range(self.conn, self.clinic, 1, tid, "female", "65", "", "11", "15")            # touching bands are fine
        LP.add_range(self.conn, self.clinic, 1, tid, "male", "0", "", "13", "17")               # another sex never overlaps
        other = LT.save_test(self.conn, self.other, 1, None, "HB", "Haemoglobin", "blood", "g/dL", "12", "16", "0")
        self.refused("lab_test_ranges", LP.add_range, self.conn, self.clinic, 1, other, "any", "0", "", "1", "2")
        self.refused("lab_test_ranges", LP.remove_range, self.conn, self.clinic, 1, 9999)
        theirs = LP.add_range(self.conn, self.other, 1, other, "any", "0", "", "1", "2")
        self.refused("lab_test_ranges", LP.remove_range, self.conn, self.clinic, 1, theirs)
        self.assertEqual([r["sex"] for r in LP.ranges(self.conn, 1, tid)], ["female", "female", "male"])


class Critical(Svc):
    def test_a_critical_result_raises_an_alert_until_someone_records_who_was_told(self):
        tid = self.crit()
        oid = self.resulted("6.8", tid=tid)
        o = LT.get_order(self.conn, 1, oid)
        self.assertEqual((o["flag"], o["critical"], o["crit_high"]), ("H", 1, "6.5"))
        a = LP.alerts(self.conn, 1)
        self.assertEqual([(x["order_id"], x["value"], x["patient_id"]) for x in a], [(oid, "6.8", 1)])
        self.assertEqual(self.count("audit_log", "action = 'lab.critical'"), 1)
        for bad in ("", "  ", "ok", None, "x" * 201):
            self.refused("lab_alerts", LP.acknowledge, self.conn, self.clinic, self.user("asst"), a[0]["id"], bad)
            self.assertEqual(len(LP.alerts(self.conn, 1)), 1)
        LP.acknowledge(self.conn, self.clinic, self.user("asst"), a[0]["id"], "  Rang   Dr Asante at 14:05  ")
        self.assertEqual(LP.alerts(self.conn, 1), [])
        done = LP.alerts(self.conn, 1, 1, open_only=False)[0]
        self.assertEqual(done["told"], "Rang Dr Asante at 14:05")
        log = self.conn.execute("SELECT detail FROM audit_log WHERE action = 'lab.alert_ack'").fetchone()[0]
        self.assertIsNone(log)                                                                   # the note never goes in the log
        with self.assertRaises(LT.LabError):
            LP.acknowledge(self.conn, self.clinic, self.user("asst"), a[0]["id"], "Again")
        with self.assertRaises(LT.LabError):
            LP.acknowledge(self.conn, self.other, self.user("asst"), a[0]["id"], "Wrong clinic")

    def test_the_limits_themselves_count_and_normal_and_low_results_do_not(self):
        tid = self.crit()
        for value, critical in (("6.5", 1), ("2.5", 1), ("2.6", 0), ("3.0", 0), ("6.4", 0), ("4.2", 0)):
            oid = self.resulted(value, tid=tid)
            self.assertEqual(LT.get_order(self.conn, 1, oid)["critical"], critical, value)
            LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
        self.assertEqual(len(LP.alerts(self.conn, 1)), 2)

    def test_a_correction_into_the_critical_zone_raises_a_new_alert(self):
        tid = self.crit()
        oid = self.resulted("5.2", tid=tid)
        self.assertEqual(LP.alerts(self.conn, 1), [])
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "7.1", "Typed the wrong line")
        self.assertEqual(LT.get_order(self.conn, 1, oid)["critical"], 1)
        self.assertEqual([x["value"] for x in LP.alerts(self.conn, 1)], ["7.1"])
        self.assertEqual(self.count("audit_log", "action = 'lab.critical'"), 1)
        LT.correct(self.conn, self.clinic, self.user("mgr"), oid, "4.1", "Machine re-run")
        self.assertEqual(LT.get_order(self.conn, 1, oid)["critical"], 0)
        self.assertEqual(len(LP.alerts(self.conn, 1)), 1)                                      # the open alert stays until passed on

    def test_critical_limits_must_sit_outside_the_reference_limits(self):
        for lo, hi in (("4", ""), ("", "4.5"), ("x", ""), ("", "1e9"), ("3.5", ""), ("6", "5.5")):
            if (lo, hi) == ("3.5", ""):
                LT.save_test(self.conn, self.clinic, 1, None, "OK", "Edge", "blood", "", "3.5", "5", "0", crit_low=lo, crit_high=hi)
                continue
            with self.assertRaises(LT.LabError):
                LT.save_test(self.conn, self.clinic, 1, None, "C" + str(len(lo + hi)), "Bad", "blood", "", "3.5", "5", "0", crit_low=lo, crit_high=hi)
        for lo, hi in (("5", "5"), ("6", "5")):
            with self.assertRaises(LT.LabError):
                LT.save_test(self.conn, self.clinic, 1, None, "BAD", "No limits", "blood", "", "", "", "0", crit_low=lo, crit_high=hi)
        tid = LT.save_test(self.conn, self.clinic, 1, None, "NOLIM", "No limits", "blood", "", "", "", "0", crit_high="100")
        oid = self.resulted("150", tid=tid)
        self.assertEqual(LT.get_order(self.conn, 1, oid)["critical"], 1)
        self.assertTrue(LT.beyond(None, "100", "100"))
        self.assertFalse(LT.beyond(None, "100", "positive"))

    def test_merging_and_anonymising_keep_alerts_with_the_right_person(self):
        oid = self.resulted("6.8", tid=LT.save_test(self.conn, self.clinic, 1, None, "K", "Potassium", "blood", "mmol/L", "3.5", "5.0", "0", crit_high="6.5"), pid=2)
        aid = LP.alerts(self.conn, 1)[0]["id"]
        LP.acknowledge(self.conn, self.clinic, self.user("asst"), aid, "Told Kofi's mother by phone")
        self.assertIn("lab_alerts", merge._patient_tables())
        LT.verify(self.conn, self.clinic, self.user("mgr"), oid)
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 2, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.assertEqual(self.conn.execute("SELECT told FROM lab_alerts WHERE id = ?", (aid,)).fetchone()[0], "(removed)")


class Panels(Svc):
    def three(self):
        a = self.mk("HB", "Haemoglobin")
        b = self.mk("WBC", "White cells", low="4", high="11")
        c = self.mk("PLT", "Platelets", low="150", high="400", price="0")
        return a, b, c

    def test_a_panel_orders_each_of_its_tests_once(self):
        a, b, c = self.three()
        pid = LP.save_panel(self.conn, self.clinic, 1, None, "fbc", " Full blood count ", [str(a), b, c, a])
        p = LP.panels(self.conn, 1)[0]
        self.assertEqual((p["code"], p["name"], [t["id"] for t in p["tests"]]), ("FBC", "Full blood count", [a, b, c]))
        ids = LP.order_panel(self.conn, self.clinic, self.user(), 1, pid, "urgent")
        rows = [LT.get_order(self.conn, 1, i) for i in ids]
        self.assertEqual([(r["test_id"], r["panel_id"], r["priority"]) for r in rows], [(a, pid, "urgent"), (b, pid, "urgent"), (c, pid, "urgent")])
        self.assertEqual(self.count("audit_log", "action = 'lab.panel.order'"), 1)

    def test_a_panel_is_all_or_nothing(self):
        a, b, c = self.three()
        pid = LP.save_panel(self.conn, self.clinic, 1, None, "FBC", "Full blood count", [a, b, c])
        self.order(tid=b)
        self.conn.commit()
        msg = self.refused("lab_orders", LP.order_panel, self.conn, self.clinic, self.user(), 1, pid)
        self.assertEqual(msg, "A test in this panel is already waiting for this person, so the panel was not ordered.")
        LT.save_test(self.conn, self.clinic, 1, b, "WBC", "White cells", "blood", "", "4", "11", "0", active=False)
        self.assertEqual(len(LP.order_panel(self.conn, self.clinic, self.user(), 2, pid)), 2)         # a test out of use is left out

    def test_bad_panels_are_refused(self):
        a, b, c = self.three()
        other = LT.save_test(self.conn, self.other, 1, None, "X", "Other clinic test", "blood", "", "", "", "0")
        for code, name, ids in (("", "N", [a, b]), ("X" * 21, "N", [a, b]), ("P", "", [a, b]), ("P", "N" * 81, [a, b]), ("P", "N", [a]),
                                ("P", "N", [a, a]), ("P", "N", [a, "x"]), ("P", "N", [a, other]), ("P", "N", None)):
            self.refused("lab_panels", LP.save_panel, self.conn, self.clinic, 1, None, code, name, ids)
        pid = LP.save_panel(self.conn, self.clinic, 1, None, "P1", "One", [a, b])
        self.refused("lab_panels", LP.save_panel, self.conn, self.clinic, 1, None, "P1", "Same code", [a, b])
        LP.save_panel(self.conn, self.clinic, 1, pid, "P1", "One renamed", [c, a])
        self.assertEqual([t["id"] for t in LP.panels(self.conn, 1)[0]["tests"]], [c, a])
        LP.save_panel(self.conn, self.clinic, 1, pid, "P1", "One renamed", [c, a], active=False)
        self.refused("lab_orders", LP.order_panel, self.conn, self.clinic, self.user(), 1, pid)
        self.refused("lab_orders", LP.order_panel, self.conn, self.clinic, self.user(), 1, 9999)
        self.refused("lab_panels", LP.save_panel, self.conn, self.clinic, 1, 9999, "P9", "Nine", [a, b])
        self.assertEqual(LP.panels(self.conn, 2), [])


class Pages(Svc):
    def test_setup_ordering_and_passing_on_through_the_pages(self):
        a = self.mk("HB", "Haemoglobin")
        b = self.mk("WBC", "White cells", low="4", high="11")
        self.conn.commit()
        mgr = self.login("mgr")
        self.post(mgr, "/labtests/setup/save", {"test_id": str(b), "code": "WBC", "name": "White cells", "specimen": "blood", "unit": "",
                                                "low": "4", "high": "11", "price": "20", "active": "1", "crit_low": "1", "crit_high": "30"})
        self.post(mgr, "/labtests/setup/ranges", {"test_id": str(a), "sex": "female", "age_from": "18", "age_to": "", "low": "11.5", "high": "15.5"})
        self.post(mgr, "/labtests/setup/panels", {"code": "FBC", "name": "Full blood count", "test_id": [str(a), str(b)]})
        page = self.page(mgr, "/labtests/setup")
        self.assertIn("Full blood count", page)
        self.assertIn("11.5 - 15.5", page)
        self.assertIn('value="30"', page)
        dent = self.login("dent")
        self.assertIn("Order a panel", self.page(dent, "/labtests/patient/1"))
        panel = self.db().execute("SELECT id FROM lab_panels").fetchone()[0]
        self.post(dent, "/labtests/patient/1/panel", {"panel_id": str(panel), "priority": "routine"})
        conn = self.db()
        wbc = conn.execute("SELECT id FROM lab_orders WHERE test_id = ?", (b,)).fetchone()[0]
        conn.close()
        self.post(dent, f"/labtests/{wbc}/collect", {})
        self.post(dent, f"/labtests/{wbc}/result", {"value": "35"})
        page = self.page(dent, "/labtests")
        self.assertIn("Critical results not yet passed on", page)
        aid = self.db().execute("SELECT id FROM lab_alerts").fetchone()[0]
        self.post(dent, f"/labtests/alerts/{aid}/told", {"told": "Told Dr Mensah in person", "from": "patient"})
        self.assertNotIn("Critical results not yet passed on", self.page(dent, "/labtests"))
        self.assertIn("Told Dr Mensah in person", self.page(dent, "/labtests/patient/1"))
        self.assertEqual(self.post(dent, "/labtests/setup/panels", {"code": "X", "name": "X", "test_id": [str(a), str(b)]}).status_code, 403)
        mgr2 = self.login("mgr2")
        self.assertEqual(self.post(mgr2, f"/labtests/alerts/{aid}/told", {"told": "Someone else"}).status_code, 404)
        self.assertIsNotNone(re.search(r"Passed on", self.page(dent, "/labtests/patient/1")))


class Tightened95(Svc):
    """0.97: gaps found by breaking the 0.95 code on purpose (limits at their exact edge, audit lines, an all-or-nothing panel that must
    undo itself, and who may use each new page)."""

    def audit(self, action):
        return [dict(r) for r in self.conn.execute("SELECT object_type, object_id, detail FROM audit_log WHERE action = ? ORDER BY id", (action,))]

    def test_ages_of_130_and_131_are_the_highest_allowed_and_a_range_may_have_equal_limits(self):
        tid = self.mk()
        LP.add_range(self.conn, self.clinic, 1, tid, "male", "130", "", "5", "5")             # the lowest age may be 130; one limit equal to the other
        LP.add_range(self.conn, self.clinic, 1, tid, "female", "0", "131", "11", "15")        # the upper age may be 131
        self.assertEqual([(r["sex"], r["age_from"], r["age_to"], r["ref_low"], r["ref_high"]) for r in LP.ranges(self.conn, 1, tid)],
                         [("female", 0, 131, "11", "15"), ("male", 130, None, "5", "5")])

    def test_adding_and_removing_a_range_are_written_to_the_audit_trail(self):
        tid = self.mk()
        rid = LP.add_range(self.conn, self.clinic, 1, tid, "any", "0", "", "1", "2")
        LP.remove_range(self.conn, self.clinic, 1, rid)
        self.assertEqual(self.audit("lab.range.add"), [{"object_type": "lab_test", "object_id": tid, "detail": None}])
        self.assertEqual(self.audit("lab.range.remove"), [{"object_type": "lab_test", "object_id": tid, "detail": None}])

    def test_a_panel_code_of_20_and_a_name_of_80_and_40_tests_are_fine_and_one_more_is_not(self):
        ids = [self.mk(f"T{i}", f"Test {i}") for i in range(41)]
        pid = LP.save_panel(self.conn, self.clinic, 1, None, "C" * 20, "N" * 80, ids[:40])
        self.assertEqual(len(LP.panels(self.conn, 1)[0]["tests"]), 40)
        self.refused("lab_panels", LP.save_panel, self.conn, self.clinic, 1, None, "BIG", "Too many", ids)
        self.assertEqual(self.audit("lab.panel.save"), [{"object_type": "lab_panel", "object_id": pid, "detail": None}])

    def test_a_panel_whose_tests_are_all_out_of_use_cannot_be_ordered(self):
        a, b = self.mk("A1", "One"), self.mk("A2", "Two")
        pid = LP.save_panel(self.conn, self.clinic, 1, None, "AB", "Both", [a, b])
        for t, code in ((a, "A1"), (b, "A2")):
            LT.save_test(self.conn, self.clinic, 1, t, code, "Name", "blood", "", "1", "2", "0", active=False)
        self.conn.commit()
        self.assertIn("in use", self.refused("lab_orders", LP.order_panel, self.conn, self.clinic, self.user(), 1, pid))
        self.assertEqual(self.audit("lab.panel.order"), [])

    def test_a_panel_that_fails_part_way_undoes_itself_without_help(self):
        a, b, c = self.mk("A1", "One"), self.mk("A2", "Two"), self.mk("A3", "Three")
        pid = LP.save_panel(self.conn, self.clinic, 1, None, "ABC", "All", [a, b, c])
        self.order(tid=b)
        self.conn.commit()
        before = self.count("lab_orders")
        with self.assertRaises(LT.LabError):
            LP.order_panel(self.conn, self.clinic, self.user(), 1, pid)
        self.assertEqual(self.count("lab_orders"), before)          # the first test of the panel was placed and has been taken back
        self.assertEqual(self.count("lab_orders", "panel_id IS NOT NULL"), 0)

    def test_who_was_told_may_be_three_letters_up_to_200(self):
        tid = self.crit()
        oid = self.resulted("6.8", tid=tid)
        aid = LP.alerts(self.conn, 1)[0]["id"]
        self.assertEqual(oid, LP.alerts(self.conn, 1)[0]["order_id"])
        LP.acknowledge(self.conn, self.clinic, self.user("asst"), aid, "x" * 200)
        oid2 = self.resulted("6.9", tid=tid, pid=2)
        aid2 = [a for a in LP.alerts(self.conn, 1) if a["order_id"] == oid2][0]["id"]
        LP.acknowledge(self.conn, self.clinic, self.user("asst"), aid2, " abc ")
        self.assertEqual(sorted(a["told"] for a in LP.alerts(self.conn, 1, open_only=False)), ["abc", "x" * 200])

    def test_only_the_right_people_may_use_the_new_pages(self):
        a, b = self.mk("A1", "One"), self.mk("A2", "Two")
        pid = LP.save_panel(self.conn, self.clinic, 1, None, "AB", "Both", [a, b])
        rid = LP.add_range(self.conn, self.clinic, 1, a, "any", "0", "", "1", "2")
        tid = self.crit()
        self.resulted("6.8", tid=tid)
        aid = LP.alerts(self.conn, 1)[0]["id"]
        self.conn.commit()
        before = (self.count("lab_orders"), self.count("lab_test_ranges"))
        desk, dent = self.login("desk"), self.login("dent")
        self.assertEqual(self.post(desk, "/labtests/patient/1/panel", {"panel_id": str(pid)}).status_code, 403)
        self.assertEqual(self.post(desk, f"/labtests/alerts/{aid}/told", {"told": "Told someone"}).status_code, 403)
        self.assertEqual(self.post(dent, "/labtests/setup/ranges", {"test_id": str(a), "sex": "any", "age_from": "5", "age_to": "9", "low": "1", "high": "2"}).status_code, 403)
        self.assertEqual(self.post(dent, f"/labtests/setup/ranges/{rid}/remove", {}).status_code, 403)
        self.assertEqual(self.post(dent, "/labtests/patient/99999/panel", {"panel_id": str(pid)}).status_code, 404)
        self.assertEqual(self.post(self.login("mgr2"), "/labtests/patient/1/panel", {"panel_id": str(pid)}).status_code, 404)
        conn = self.db()
        self.assertEqual((conn.execute("SELECT COUNT(*) FROM lab_orders").fetchone()[0], conn.execute("SELECT COUNT(*) FROM lab_test_ranges").fetchone()[0]), before)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM lab_alerts WHERE acknowledged_at IS NULL").fetchone()[0], 1)
        conn.close()

    def test_a_panel_that_cannot_be_ordered_from_the_page_leaves_no_orders_behind(self):
        a, b = self.mk("A1", "One"), self.mk("A2", "Two")
        pid = LP.save_panel(self.conn, self.clinic, 1, None, "AB", "Both", [a, b])
        self.order(tid=b)
        self.conn.commit()
        dent = self.login("dent")
        page = self.post(dent, "/labtests/patient/1/panel", {"panel_id": str(pid)}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("already waiting for this person, so the panel was not ordered.", page)
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM lab_orders WHERE panel_id IS NOT NULL").fetchone()[0], 0)
        conn.close()
