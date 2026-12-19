"""v0.135: charge what is clear. A hospital has a pile of finished visits, theatre cases and bed stays that nobody has charged yet. A manager
can charge, in one go, the ones where the answer is not in doubt: a visit or a case where exactly one tariff group is pointed to by the
clinic's diagnosis rules, and a bed stay whose ward has a rate. Everything else is listed with the reason, for a person to choose. A preview
saves nothing. One item that cannot be charged never stops or spoils the others. Names, codes and prices here are made up."""
import datetime
from unittest import mock
import re

from tests import test_v94 as T94
from dental_os.services import bedcharges as BC, drg as DRG, hospitalbill as HB, periodlock, privacy, visits as V, wards as W

NOW = T94.NOW
DAY = 1440                       # minutes
NO_RULE = "No diagnosis rule points to a group for this one."
SEVERAL = "More than one group fits. Choose one on the person's page."
NO_RATE = "This ward has no daily rate. Ask a manager to set one first."


def day_of(minutes):
    return (NOW + datetime.timedelta(minutes=minutes)).date().isoformat()


class Svc(T94.Svc):
    def setUp(self):
        super().setUp()
        HB.save_group(self.conn, self.clinic, 1, "OPD-T2", "Second outpatient group", "outpatient", "55")
        self.conn.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (1, 'D0120', 'Check up', 'Dental', 1000, 1)")
        self.g = {r["code"]: r["code_id"] for r in HB.groups(self.conn, 1)}
        self.plain = self.conn.execute("SELECT id FROM procedure_codes WHERE code = 'D0120'").fetchone()[0]
        self.conn.commit()

    def refused(self, fn, *a, tables=("procedures", "visit_charges", "theatre_case_charges", "bed_stay_charges"), **kw):
        return super().refused(fn, *a, tables=tables, **kw)

    def rule(self, dx, code):
        DRG.add_rule(self.conn, self.clinic, self.user("mgr"), dx, self.g[code])
        self.conn.commit()

    def dx_on(self, minutes, dx, pid=1):
        """A treatment of the person on that day that carries the diagnosis. It is an ordinary treatment, not a tariff group."""
        day = day_of(minutes)
        self.conn.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, planned_on, done_on, dx_code)
                             VALUES (1, ?, ?, 'done', ?, ?, ?)""", (pid, self.plain, day, day, dx))
        self.conn.commit()

    def clear_visit(self, minutes=0, dx="K04.7", pid=1, kind="outpatient"):
        """A finished visit with a diagnosis on its day."""
        vid = self.finished(kind=kind, pid=pid, at=minutes)
        if dx:
            self.dx_on(minutes, dx, pid)
        return vid

    def ward_with_rate(self, rate="150", name="Ward A"):
        wid = W.add_ward(self.conn, self.clinic, 1, name, "general")
        if rate:
            BC.set_rate(self.conn, self.clinic, 1, wid, rate)
        return wid

    def stay_done(self, pid=2, rate="150", hours=26, wid=None, bed="B1"):
        """A person who was in a bed for the given hours, then left. Returns the stay id."""
        wid = wid or self.ward_with_rate(rate)
        bid = W.add_bed(self.conn, self.clinic, 1, wid, bed)
        vid = V.arrive(self.conn, self.clinic, 1, pid, "inpatient", now=NOW)
        W.assign(self.conn, self.clinic, 1, vid, bid, now=NOW)
        W.release(self.conn, self.clinic, 1, vid, now=NOW + datetime.timedelta(hours=hours))
        self.conn.commit()
        return self.conn.execute("SELECT id FROM bed_stays WHERE visit_id = ?", (vid,)).fetchone()[0]

    def sweep(self, keep=True, **kw):
        res = HB.charge_clear(self.conn, self.clinic, 1, keep=keep, **kw)
        self.conn.commit()
        return res

    def charged_of(self, res):
        return {(c["kind"], c["id"]): c for c in res["charged"]}

    def left_of(self, res):
        return {(c["kind"], c["id"]): c["why"] for c in res["left"]}


class Visits(Svc):
    def test_a_visit_with_one_group_pointed_to_by_a_rule_is_charged_with_it_and_its_diagnosis(self):
        self.rule("K04.7", "OPD-T1")
        vid = self.clear_visit()
        res = self.sweep()
        got = self.charged_of(res)[("visit", vid)]
        self.assertEqual((got["code"], got["dx"], got["amount_p"], got["patient_id"], got["name"]), ("OPD-T1", "K04.7", 4000, 1, "Ama Mensah"))
        row = self.conn.execute("SELECT code_id, amount_p FROM visit_charges WHERE visit_id = ?", (vid,)).fetchone()
        self.assertEqual((row["code_id"], row["amount_p"]), (self.g["OPD-T1"], 4000))
        proc = self.conn.execute("""SELECT p.status, p.fee_p, p.dx_code, p.done_on FROM procedures p JOIN visit_charges c ON c.procedure_id = p.id
                                    WHERE c.visit_id = ?""", (vid,)).fetchone()
        self.assertEqual((proc["status"], proc["fee_p"], proc["dx_code"], proc["done_on"]), ("done", 4000, "K04.7", day_of(0)))
        self.assertEqual(self.balance(), 4000)
        self.assertEqual(res["left"], [])

    def test_a_category_rule_counts_and_the_diagnosis_charged_is_the_persons_own(self):
        self.rule("K04", "OPD-T1")
        vid = self.clear_visit(dx="K04.7")
        self.assertEqual(self.charged_of(self.sweep())[("visit", vid)]["dx"], "K04.7")

    def test_two_diagnoses_pointing_to_the_same_group_are_still_clear_and_the_first_is_charged(self):
        self.rule("K04.7", "OPD-T1")
        self.rule("K04.0", "OPD-T1")
        vid = self.clear_visit(dx="K04.7")
        self.dx_on(0, "K04.0")
        got = self.charged_of(self.sweep())[("visit", vid)]
        self.assertEqual((got["code"], got["dx"]), ("OPD-T1", "K04.0"))

    def test_an_exact_rule_beats_a_category_rule_for_the_diagnosis_charged(self):
        self.rule("K04", "OPD-T1")
        self.rule("K04.9", "OPD-T1")
        vid = self.clear_visit(dx="K04.1")
        self.dx_on(0, "K04.9")
        got = self.charged_of(self.sweep())[("visit", vid)]
        self.assertEqual((got["code"], got["dx"]), ("OPD-T1", "K04.9"))

    def test_a_visit_with_no_diagnosis_is_left_with_the_reason_and_not_charged(self):
        self.rule("K04.7", "OPD-T1")
        vid = self.clear_visit(dx=None)
        res = self.sweep()
        self.assertEqual(self.left_of(res), {("visit", vid): NO_RULE})
        self.assertEqual((res["charged"], self.count("visit_charges"), self.count("procedures")), ([], 0, 0))

    def test_a_visit_whose_diagnoses_point_to_two_groups_is_left_for_a_person_to_choose(self):
        self.rule("K04.7", "OPD-T1")
        self.rule("K05.1", "OPD-T2")
        vid = self.clear_visit(dx="K04.7")
        self.dx_on(0, "K05.1")
        res = self.sweep()
        self.assertEqual(self.left_of(res), {("visit", vid): SEVERAL})
        self.assertEqual(self.count("visit_charges"), 0)

    def test_a_group_suggested_only_because_it_was_used_before_is_not_clear(self):
        earlier = self.clear_visit(dx="K04.7")
        HB.charge_visit(self.conn, self.clinic, 1, earlier, self.g["OPD-T2"], dx="K04.7")
        self.conn.commit()
        vid = self.clear_visit(minutes=DAY, dx="K04.7")
        res = self.sweep()
        self.assertEqual(self.left_of(res), {("visit", vid): NO_RULE})

    def test_a_rule_for_a_group_that_is_for_another_kind_of_visit_does_not_count(self):
        self.rule("K04.7", "IPD-T1")
        vid = self.clear_visit(dx="K04.7")
        self.assertEqual(self.left_of(self.sweep()), {("visit", vid): NO_RULE})

    def test_a_visit_already_charged_is_not_offered_and_a_second_run_charges_nothing(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        first = self.sweep()
        second = self.sweep()
        self.assertEqual((len(first["charged"]), second["charged"], second["left"]), (1, [], []))
        self.assertEqual(self.count("visit_charges"), 1)

    def test_a_voided_charge_puts_the_visit_back_in_line(self):
        self.rule("K04.7", "OPD-T1")
        vid = self.clear_visit()
        self.sweep()
        HB.void_charge(self.conn, self.clinic, 1, "visit", self.conn.execute("SELECT id FROM visit_charges").fetchone()[0], "Wrong group chosen")
        self.conn.commit()
        self.assertIn(("visit", vid), self.charged_of(self.sweep()))

    def test_the_price_is_the_one_in_force_on_the_day_the_visit_ended(self):
        self.rule("K04.7", "OPD-T1")
        HB.schedule_price(self.conn, self.clinic, 1, self.g["OPD-T1"], "55", day_of(DAY))
        old, new = self.clear_visit(dx="K04.7"), self.clear_visit(minutes=DAY, dx="K04.7")
        res = self.charged_of(self.sweep())
        self.assertEqual((res[("visit", old)]["amount_p"], res[("visit", new)]["amount_p"]), (4000, 5500))

    def test_a_visit_still_going_on_is_not_touched(self):
        self.rule("K04.7", "OPD-T1")
        V.arrive(self.conn, self.clinic, 1, 1, "outpatient", now=NOW)
        self.conn.commit()
        res = self.sweep()
        self.assertEqual((res["charged"], res["left"]), ([], []))


class Cases(Svc):
    def test_a_theatre_case_with_one_group_pointed_to_by_a_rule_is_charged_with_it(self):
        self.rule("K04.7", "THR-T1")
        cid, _ = self.done_case()
        self.dx_on(70, "K04.7")
        res = self.sweep()
        got = self.charged_of(res)[("case", cid)]
        self.assertEqual((got["code"], got["dx"], got["amount_p"]), ("THR-T1", "K04.7", 150000))
        self.assertEqual(self.count("theatre_case_charges"), 1)

    def test_a_theatre_case_with_no_rule_is_left_with_the_reason(self):
        cid, _ = self.done_case()
        self.assertEqual(self.left_of(self.sweep()), {("case", cid): NO_RULE})
        self.assertEqual(self.count("theatre_case_charges"), 0)

    def test_a_limit_counts_theatre_cases_too_and_says_more_are_waiting(self):
        self.rule("K04.7", "THR-T1")
        first, _ = self.done_case(pid=1)
        second, _ = self.done_case(pid=2)
        self.dx_on(70, "K04.7", pid=1)
        self.dx_on(70, "K04.7", pid=2)
        res = self.sweep(limit=1)
        self.assertEqual([(c["kind"], c["id"]) for c in res["charged"]], [("case", first)])
        self.assertTrue(res["more"])
        self.assertEqual([(c["kind"], c["id"]) for c in self.sweep(limit=1)["charged"]], [("case", second)])

    def test_a_visit_rule_does_not_charge_a_theatre_case(self):
        self.rule("K04.7", "OPD-T1")
        cid, _ = self.done_case()
        self.dx_on(70, "K04.7")
        self.assertEqual(self.left_of(self.sweep()), {("case", cid): NO_RULE})


class Stays(Svc):
    def test_a_finished_stay_in_a_ward_with_a_rate_is_charged_for_its_days(self):
        sid = self.stay_done(rate="150", hours=26)
        res = self.sweep()
        got = self.charged_of(res)[("stay", sid)]
        self.assertEqual((got["amount_p"], got["code"], got["dx"], got["name"]), (BC.bed_days("2026-12-08 10:00", "2026-12-09 12:00") * 15000, None, None, "Kofi Young"))
        row = self.conn.execute("SELECT days, rate_p, amount_p FROM bed_stay_charges WHERE bed_stay_id = ?", (sid,)).fetchone()
        self.assertEqual((row["rate_p"], row["amount_p"]), (15000, got["amount_p"]))

    def test_every_finished_stay_is_charged_in_one_run_and_not_just_the_first(self):
        ward = self.ward_with_rate()
        first = self.stay_done(pid=2, wid=ward, bed="B1")
        second = self.stay_done(pid=1, wid=ward, bed="B2")
        res = self.sweep()
        self.assertEqual(set(self.charged_of(res)), {("stay", first), ("stay", second)})
        self.assertEqual(self.count("bed_stay_charges"), 2)

    def test_a_stay_in_a_ward_with_no_rate_is_left_with_that_reason(self):
        sid = self.stay_done(rate=None)
        res = self.sweep()
        self.assertEqual(self.left_of(res), {("stay", sid): NO_RATE})
        self.assertEqual(self.count("bed_stay_charges"), 0)

    def test_a_stay_already_charged_is_not_charged_twice(self):
        self.stay_done()
        self.sweep()
        self.assertEqual((self.sweep()["charged"], self.count("bed_stay_charges")), ([], 1))

    def test_a_stay_still_in_the_bed_is_not_touched(self):
        wid = self.ward_with_rate()
        bid = W.add_bed(self.conn, self.clinic, 1, wid, "B9")
        vid = V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=NOW)
        W.assign(self.conn, self.clinic, 1, vid, bid, now=NOW)
        self.conn.commit()
        self.assertEqual(self.sweep(), {"charged": [], "left": [], "kept": True, "more": False})

    def test_the_rate_in_force_on_the_day_the_stay_ended_is_used(self):
        wid = self.ward_with_rate("150")
        BC.schedule_rate(self.conn, self.clinic, 1, wid, "200", "2026-12-09")
        sid = self.stay_done(wid=wid, hours=26)           # ends on 2026-12-09
        self.assertEqual(self.charged_of(self.sweep())[("stay", sid)]["amount_p"], BC.bed_days("2026-12-08 10:00", "2026-12-09 12:00") * 20000)


class Safety(Svc):
    def test_one_item_that_cannot_be_charged_does_not_stop_or_spoil_the_others(self):
        self.rule("K04.7", "OPD-T1")
        self.rule("E11.9", "OPD-T1")                      # E11.9 is not on the clinic's diagnosis list, so charging with it is refused
        good1 = self.clear_visit(minutes=0, dx="K04.7")
        bad = self.clear_visit(minutes=DAY, dx="E11.9")
        good2 = self.clear_visit(minutes=2 * DAY, dx="K04.7")
        res = self.sweep()
        self.assertEqual(sorted(k for k in self.charged_of(res)), [("visit", good1), ("visit", good2)])
        self.assertIn("diagnosis", self.left_of(res)[("visit", bad)])
        self.assertEqual(self.count("visit_charges"), 2)
        self.assertEqual(self.count("procedures", "code_id != %d" % self.plain), 2, "the refused one must leave no work on the account")
        self.assertEqual(self.balance(), 8000)

    def test_a_closed_period_leaves_that_visit_and_charges_the_later_one(self):
        self.rule("K04.7", "OPD-T1")
        locked = self.clear_visit(minutes=0)
        later = self.clear_visit(minutes=4 * DAY)
        periodlock.set_lock(self.conn, self.clinic, 1, day_of(DAY), "Closed", today=NOW.date().replace(day=13))
        self.conn.commit()
        res = self.sweep()
        self.assertEqual(list(self.charged_of(res)), [("visit", later)])
        self.assertIn("closed", self.left_of(res)[("visit", locked)].lower())

    def test_a_preview_saves_nothing_and_says_what_a_real_run_would_do(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        self.clear_visit(minutes=DAY, dx=None)
        self.stay_done()
        before = (self.count("procedures"), self.count("visit_charges"), self.count("bed_stay_charges"), self.count("audit_log"))
        preview = self.sweep(keep=False)
        self.assertEqual((self.count("procedures"), self.count("visit_charges"), self.count("bed_stay_charges"), self.count("audit_log")), before)
        self.assertFalse(preview["kept"])
        real = self.sweep(keep=True)
        self.assertTrue(real["kept"])
        self.assertEqual([(c["kind"], c["id"], c["amount_p"]) for c in preview["charged"]], [(c["kind"], c["id"], c["amount_p"]) for c in real["charged"]])
        self.assertEqual(preview["left"], real["left"])
        self.assertEqual(len(real["charged"]), 2)

    def test_other_clinics_work_is_never_touched(self):
        self.rule("K04.7", "OPD-T1")
        vid = V.arrive(self.conn, self.other, 1, 3, "outpatient", now=NOW)
        V.finish(self.conn, self.other, 1, vid, "home", now=NOW + datetime.timedelta(minutes=30))
        self.conn.commit()
        res = self.sweep()
        self.assertEqual((res["charged"], res["left"], self.count("visit_charges")), ([], [], 0))

    def test_the_oldest_are_charged_first_and_a_limit_says_there_is_more(self):
        self.rule("K04.7", "OPD-T1")
        a, b, c = (self.clear_visit(minutes=i * DAY) for i in range(3))
        first = self.sweep(limit=2)
        self.assertEqual([x["id"] for x in first["charged"]], [a, b])
        self.assertTrue(first["more"])
        second = self.sweep(limit=2)
        self.assertEqual(([x["id"] for x in second["charged"]], second["more"]), ([c], False))

    def test_a_limit_that_is_exactly_met_does_not_claim_there_is_more(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        self.clear_visit(minutes=DAY)
        res = self.sweep(limit=2)
        self.assertEqual((len(res["charged"]), res["more"]), (2, False))

    def test_the_audit_trail_counts_and_never_holds_names_or_amounts(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        self.clear_visit(minutes=DAY)
        self.clear_visit(minutes=2 * DAY, dx=None)
        self.sweep(keep=False)
        self.assertEqual(self.count("audit_log", "action = 'hospital.charge_clear'"), 0)
        self.sweep()
        rows = self.conn.execute("SELECT detail, object_type FROM audit_log WHERE action = 'hospital.charge_clear'").fetchall()
        self.assertEqual([(r["detail"], r["object_type"]) for r in rows], [("2 charged, 1 left", None)])

    def test_a_failure_nobody_expected_undoes_the_whole_run_and_is_not_hidden(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        self.stay_done()
        before = (self.count("procedures"), self.count("visit_charges"), self.count("bed_stay_charges"))
        with mock.patch.object(HB.bedcharges, "charge", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                HB.charge_clear(self.conn, self.clinic, 1, keep=True)
        self.assertEqual((self.count("procedures"), self.count("visit_charges"), self.count("bed_stay_charges")), before)
        self.assertEqual(self.count("audit_log", "action = 'hospital.charge_clear'"), 0)

    def test_a_bad_limit_is_refused(self):
        for bad in (0, -1, "x", None, 1.5, 100000, True):
            self.refused(HB.charge_clear, self.conn, self.clinic, 1, keep=True, limit=bad)


class Pages(Svc):
    def csrf(self, c, url="/hospital/unbilled"):
        return re.search(r'name="_csrf" value="([^"]+)"', self.page(c, url)).group(1)

    def go(self, c, **data):
        data = {"_csrf": self.csrf(c), **data}
        return c.post("/hospital/unbilled/charge-clear", data=data)

    def test_only_a_manager_may_charge_in_bulk(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        self.conn.commit()
        for who in ("dent", "asst", "desk"):
            c = self.login(who)
            self.assertEqual(c.post("/hospital/unbilled/charge-clear", data={"_csrf": self.csrf(c, "/"), "keep": "1"}).status_code, 403, who)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM visit_charges").fetchone()[0], 0)

    def test_the_page_has_the_button_and_says_what_it_does(self):
        self.conn.commit()
        page = self.page(self.login("mgr"), "/hospital/unbilled")
        form = re.search(r'<form[^>]*charge-clear"[^>]*>.*?</form>', page, re.S).group(0)
        self.assertIn('name="keep" value="1"', form)
        self.assertIn("Charge what is clear", page)

    def test_a_preview_lists_what_would_happen_and_saves_nothing(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        self.clear_visit(minutes=DAY, dx=None, pid=2)
        mgr = self.login("mgr")
        html = self.go(mgr).get_data(as_text=True)
        self.assertIn("Preview: nothing has been charged", html)
        self.assertIn("Ama Mensah", html)
        self.assertIn("Visit: Kofi Young. " + NO_RULE, html)
        self.assertIn("OPD-T1", html)
        self.assertIn("40.00", html)
        self.assertIn(NO_RULE, html)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM visit_charges").fetchone()[0], 0)

    def test_a_real_run_charges_and_says_so(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        mgr = self.login("mgr")
        html = self.go(mgr, keep="1").get_data(as_text=True)
        self.assertIn("Charges made.", html)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM visit_charges").fetchone()[0], 1)

    def test_a_real_run_with_nothing_clear_says_so_and_a_preview_says_nothing_was_charged(self):
        self.clear_visit(dx=None)
        mgr = self.login("mgr")
        html = self.go(mgr, keep="1").get_data(as_text=True)
        self.assertIn("Nothing was clear enough to charge.", html)
        self.assertNotIn("Charges made.", html)
        self.assertNotIn("To charge, tick Charge for real", html)
        self.rule("K04.7", "OPD-T1")
        self.clear_visit(minutes=DAY)
        preview = self.go(mgr).get_data(as_text=True)
        self.assertNotIn("Charges made.", preview)
        self.assertNotIn("Nothing was clear enough to charge.", preview)
        self.assertIn("To charge, tick Charge for real", preview)

    def test_the_page_says_when_more_are_waiting_and_only_then(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        self.clear_visit(minutes=DAY)
        mgr = self.login("mgr")
        self.assertIn("More are waiting.", self.go(mgr, limit="1").get_data(as_text=True))
        self.assertNotIn("More are waiting.", self.go(mgr, limit="2").get_data(as_text=True))

    def test_a_bad_limit_in_the_form_is_not_taken(self):
        self.rule("K04.7", "OPD-T1")
        self.clear_visit()
        mgr = self.login("mgr")
        self.go(mgr, keep="1", limit="-5")
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM visit_charges").fetchone()[0], 1)     # the default limit is used


class Records(Svc):
    def test_the_code_adds_no_table_so_nothing_new_to_list_for_privacy(self):
        self.assertNotIn("charge_clear", privacy.DIRECT)
