"""What each job can open and change, checked across every page and form, with clinical details planted to see who can read them.

Four roles: manager, dentist, assistant, front desk. The front desk is the one that matters most for a pilot: the person at the
desk must not read clinical notes or medical history, and must not reach settings, staff, exports, imports, refunds or voids.

The two lists below are the pages and forms the front desk can reach TODAY. If a new page or form becomes reachable by the front
desk, the test fails and says which one. Look at it, decide it is right for a front desk job, then add it to the list.
"""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from werkzeug.security import generate_password_hash

from dental_os import create_app, db as dbmod
from dental_os.demo import seed
from dental_os.demolab import seed_lab

ROLES = ["manager", "dentist", "assistant", "front_desk"]
PW = "correct-horse-battery"
SKIP_GET = re.compile(r"logout|download|export|delete|reset|restore|backup|offsite|shutdown")
SKIP_POST = ("/static", "/api/", "/operator", "/signup", "/login", "/logout", "/kiosk")
MARKERS = ["ZZCONDITION", "ZZMEDS", "ZZALLERGY", "ZZHISTNOTE", "ZZNOTETITLE", "ZZNOTEBODY", "ZZDRAFTTITLE", "ZZDRAFTBODY", "ZZTOOTHNOTE"]

# Pages and forms the front desk can reach today. Reviewed 26 December 2026.
FRONT_DESK_CAN_OPEN = [
    "/", "/account/password", "/account/security", "/account/security/setup", "/api/fhir/R4/metadata",
    "/appointments/1", "/appointments/1/reschedule", "/assistant", "/billing/paused", "/board", "/calls",
    "/calls/live", "/cashup", "/claims", "/claims/batches", "/claims/electronic", "/claims/electronic/import",
    "/cpd/mine", "/diary", "/diary/setup/blocks", "/diary/setup/time-off", "/diary/week", "/equipment",
    "/forms/review", "/governance/complaints/new", "/governance/incidents/new", "/health", "/help", "/help/whats-new",
    "/huddle", "/lab", "/memberships", "/messages", "/messages/replies", "/messages/requests", "/notifications",
    "/operator/login", "/patients", "/patients/1", "/patients/1/account", "/patients/1/contacts", "/patients/1/edit",
    "/patients/1/family-book", "/patients/1/forms", "/patients/1/instalments", "/patients/1/insurance",
    "/patients/1/invoices", "/patients/1/lab", "/patients/1/letters", "/patients/1/membership",
    "/patients/1/messages", "/patients/1/pay-links", "/patients/1/plans", "/patients/1/statement",
    "/patients/1/treatment", "/patients/new", "/pay-links", "/payer-payments", "/payments/1/receipt", "/plans",
    "/problems", "/reactivation", "/recalls", "/reports/day", "/reports/missed", "/reports/saved",
    "/reports/unscheduled", "/statements", "/tasks", "/team", "/tools/referrers",
]

FRONT_DESK_CAN_SUBMIT = [
    "/account/language", "/account/password", "/account/security/setup", "/appointments/1/confirmation",
    "/appointments/1/reschedule", "/appointments/1/stage", "/appointments/1/status", "/appointments/1/whatsapp",
    "/appointments/1/whatsapp-api", "/assistant", "/cashup", "/claims/batches", "/claims/electronic",
    "/claims/electronic/fetch", "/claims/electronic/import", "/claims/electronic/send", "/clock", "/cpd/mine",
    "/diary/setup/blocks", "/diary/setup/time-off", "/governance/complaints/new", "/governance/incidents/new",
    "/lab/new", "/messages/queue/email-all", "/messages/queue/send-all", "/messages/queue/sms-all",
    "/patients/1/call", "/patients/1/claims", "/patients/1/contacts", "/patients/1/edit",
    "/patients/1/family-book", "/patients/1/forms", "/patients/1/instalments", "/patients/1/insurance",
    "/patients/1/invoices", "/patients/1/letters", "/patients/1/membership", "/patients/1/messages",
    "/patients/1/pay-links", "/patients/1/payments", "/patients/1/plans", "/patients/1/referral-source",
    "/patients/new", "/payer-payments/new", "/problems", "/reactivation",
    "/recalls/1/disable", "/recalls/1/snooze", "/recalls/1/whatsapp", "/statements", "/statements/items/1/whatsapp",
    "/tasks", "/team", "/tools/referrers", "/tours/again",
]

# The front desk may not archive a patient or add planned treatment (a mistyped fee reaches the estimate): dentist and manager only.
FRONT_DESK_MUST_BE_REFUSED = ["/patients/1/archive", "/patients/1/treatment", "/procedures/1/fee"]


def _login(app, role):
    cl = app.test_client()
    token = re.search(r'name="_csrf" value="([^"]+)"', cl.get("/login").get_data(as_text=True)).group(1)
    assert cl.post("/login", data={"username": role, "password": PW, "_csrf": token}).status_code == 302, role
    return cl


def _paths(app, method):
    out = set()
    for rule in app.url_map.iter_rules():
        if method not in rule.methods or rule.rule.startswith("/static"):
            continue
        if re.search(r"<[^>]*(?:string|path|uuid)[^>]*>", rule.rule):
            continue
        path = re.sub(r"<(?:int:)?[^>]+>", "1", rule.rule) if rule.arguments else rule.rule
        if method == "GET" and SKIP_GET.search(path):
            continue
        if method == "POST" and (path.startswith(SKIP_POST) or "shutdown" in path):
            continue
        out.add(path)
    return sorted(out)


class RoleChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.template = str(Path(cls.tmp.name) / "template.sqlite")
        app = create_app({"TESTING": True, "DATABASE": cls.template, "SECRET_KEY": "test"})
        c = dbmod.connect(cls.template)
        c.execute("INSERT INTO clinics(name, whatsapp, country, currency, timezone, payment_methods) VALUES "
                  "('Pilot Clinic', '+233500000000', 'GH', 'GHS', 'Africa/Accra', 'cash,mobile_money,card,bank_transfer,insurance')")
        c.execute("INSERT INTO providers(clinic_id, name) VALUES (1, 'Dr One')")
        c.execute("INSERT INTO chairs(clinic_id, name) VALUES (1, 'Chair 1')")
        for r in ROLES:
            c.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (1, ?, ?, ?, ?)",
                      (r, r.replace("_", " ").title(), r, generate_password_hash(PW)))
        c.commit()
        seed(c, 1)
        seed_lab(c, 1)
        c.execute("INSERT OR REPLACE INTO medical_history(clinic_id, patient_id, conditions, medications, allergies, notes) VALUES (1, 1, 'ZZCONDITION', 'ZZMEDS', 'ZZALLERGY', 'ZZHISTNOTE')")
        c.execute("INSERT INTO clinical_notes(clinic_id, patient_id, title, body, status, author_id, signed_by, signed_at) VALUES (1, 1, 'ZZNOTETITLE', 'ZZNOTEBODY', 'signed', 2, 2, datetime('now'))")
        c.execute("INSERT INTO clinical_notes(clinic_id, patient_id, title, body, status, author_id) VALUES (1, 1, 'ZZDRAFTTITLE', 'ZZDRAFTBODY', 'draft', 2)")
        c.execute("INSERT INTO tooth_conditions(clinic_id, patient_id, tooth, condition, note, recorded_on) VALUES (1, 1, 16, 'caries', 'ZZTOOTHNOTE', '2026-12-01')")
        c.commit()
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        c.close()
        cls.app = app
        cls.clients = {r: _login(app, r) for r in ROLES}
        cls.get_paths = _paths(app, "GET")
        cls.post_paths = _paths(app, "POST")
        cls.get_status = {r: {} for r in ROLES}
        cls.leaks = {r: {} for r in ROLES}
        for r in ROLES:
            for p in cls.get_paths:
                resp = cls.clients[r].get(p)
                cls.get_status[r][p] = resp.status_code
                if resp.status_code == 200:
                    body = resp.get_data(as_text=True)
                    hit = [m for m in MARKERS if m in body]
                    if hit:
                        cls.leaks[r][p] = hit

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_page_fails_for_any_job(self):
        bad = {r: [p for p, s in self.get_status[r].items() if s >= 500] for r in ROLES}
        self.assertEqual(bad, {r: [] for r in ROLES})
        self.assertGreater(len(self.get_paths), 300)

    def test_nobody_opens_a_page_the_manager_cannot(self):
        """The manager can open everything another job can, apart from a few that only make sense for one job."""
        odd = sorted((p, r) for r in ROLES[1:] for p, s in self.get_status[r].items()
                     if s == 200 and self.get_status["manager"][p] != 200)
        self.assertEqual(odd, [])

    def test_front_desk_never_sees_clinical_details(self):
        self.assertEqual(self.leaks["front_desk"], {}, "clinical notes or medical history showed on a front desk page")

    def test_the_planted_details_do_show_where_they_belong(self):
        """Proves the search above can find them: a dentist reads notes and history, and the manager can too."""
        self.assertIn("/patients/1/medical", self.leaks["dentist"])
        self.assertIn("/patients/1/notes", self.leaks["dentist"])
        self.assertIn("/patients/1/medical", self.leaks["manager"])

    def test_front_desk_pages_are_the_reviewed_list(self):
        now = sorted(p for p, s in self.get_status["front_desk"].items() if s == 200)
        self.assertEqual([p for p in now if p not in FRONT_DESK_CAN_OPEN], [],
                         "the front desk can now open a page not on the reviewed list: look at it, then add it")
        self.assertEqual([p for p in FRONT_DESK_CAN_OPEN if p not in now], [],
                         "a page on the reviewed list is no longer open to the front desk (or no longer exists)")

    def test_front_desk_forms_are_the_reviewed_list(self):
        """Posts an empty form, with a valid token, to every form on a fresh copy of the clinic. Refused (403, 404) is what we want."""
        dst = str(Path(self.tmp.name) / "desk.sqlite")
        shutil.copyfile(self.template, dst)
        app = create_app({"TESTING": True, "DATABASE": dst, "SECRET_KEY": "test"})
        cl = _login(app, "front_desk")
        token = re.search(r'name="_csrf" value="([^"]+)"', cl.get("/patients").get_data(as_text=True)).group(1)
        reachable, failed = [], []
        for p in self.post_paths:
            resp = cl.post(p, data={"_csrf": token})
            if resp.status_code >= 500:
                failed.append(p)
            elif resp.status_code not in (401, 403, 404) and "/login" not in resp.headers.get("Location", ""):
                reachable.append(p)
        self.assertEqual(failed, [])
        self.assertEqual([p for p in reachable if p not in FRONT_DESK_CAN_SUBMIT], [],
                         "the front desk can now submit a form not on the reviewed list: look at it, then add it")
        self.assertEqual([p for p in FRONT_DESK_CAN_SUBMIT if p not in reachable], [],
                         "a form on the reviewed list is no longer open to the front desk (or no longer exists)")

    def test_front_desk_cannot_archive_or_plan_treatment_but_dentist_can(self):
        dst = str(Path(self.tmp.name) / "who.sqlite")
        shutil.copyfile(self.template, dst)
        app = create_app({"TESTING": True, "DATABASE": dst, "SECRET_KEY": "test"})
        for role, expected in (("front_desk", 403), ("assistant", 403), ("dentist", None), ("manager", None)):
            cl = _login(app, role)
            token = re.search(r'name="_csrf" value="([^"]+)"', cl.get("/patients").get_data(as_text=True)).group(1)
            for path in FRONT_DESK_MUST_BE_REFUSED:
                code = cl.post(path, data={"_csrf": token}).status_code
                if expected:
                    self.assertEqual(code, expected, f"{role} {path}")
                else:
                    self.assertNotEqual(code, 403, f"{role} {path}")

    def test_front_desk_cannot_mark_treatment_done_or_drop_it(self):
        dst = str(Path(self.tmp.name) / "who2.sqlite")
        shutil.copyfile(self.template, dst)
        app = create_app({"TESTING": True, "DATABASE": dst, "SECRET_KEY": "test"})
        for role, refused in (("front_desk", True), ("assistant", False), ("dentist", False), ("manager", False)):
            cl = _login(app, role)
            token = re.search(r'name="_csrf" value="([^"]+)"', cl.get("/patients").get_data(as_text=True)).group(1)
            for action in ("done", "cancel"):
                code = cl.post(f"/procedures/1/{action}", data={"_csrf": token}).status_code
                if refused:
                    self.assertEqual(code, 403, f"{role} {action}")
                else:
                    self.assertNotEqual(code, 403, f"{role} {action}")


if __name__ == "__main__":
    unittest.main()
