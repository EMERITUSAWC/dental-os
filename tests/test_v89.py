"""v0.89: ready for clinics outside Ghana. More countries and currencies; every page that shows a patient's record leaves a line in the
access log (who looked, at whose record, on which page); and the privacy page says where the server keeps its data."""
import os
import unittest
from zoneinfo import ZoneInfo

from dental_os.services import money, phone, regions
from tests.test_v04 import Base

NEW = ("ES", "PT", "NL", "BE", "CH", "MX", "BR", "AU", "NZ", "IN", "PK", "SG", "MY", "PH", "JP", "AE", "SA", "QA", "EG", "MA",
       "RW", "ET", "ZM", "CM", "TG", "BF", "ML", "GM", "SL")


class Countries(unittest.TestCase):
    def test_the_new_countries_are_in_the_table_with_a_real_timezone_and_currency(self):
        for code in NEW:
            row = regions.country(code)
            self.assertIsNotNone(row, code)
            ZoneInfo(row[4])
            self.assertIn(row[5], regions.CURRENCIES, code)

    def test_the_first_countries_are_still_there(self):
        for code in ("GH", "NG", "KE", "UG", "TZ", "ZA", "SN", "CI", "GB", "IE", "DE", "FR", "US", "CA"):
            self.assertIsNotNone(regions.country(code), code)

    def test_no_calling_code_is_the_start_of_another(self):
        codes = sorted({row[1] for row in regions.COUNTRIES.values()})
        for a in codes:
            for b in codes:
                if a != b:
                    self.assertFalse(b.startswith(a), f"{a} is the start of {b}")

    def test_local_numbers_become_international_numbers(self):
        cases = [("AU", "0412 345 678", "+61412345678"), ("IN", "098765 43210", "+919876543210"), ("JP", "090-1234-5678", "+819012345678"),
                 ("MX", "55 1234 5678", "+525512345678"), ("BR", "(11) 91234-5678", "+5511912345678"), ("AE", "050 123 4567", "+971501234567"),
                 ("SG", "9123 4567", "+6591234567"), ("PH", "0917 123 4567", "+639171234567"), ("RW", "0788 123 456", "+250788123456"),
                 ("CM", "6 71 23 45 67", "+237671234567"), ("SA", "050 123 4567", "+966501234567"), ("ES", "612 34 56 78", "+34612345678"),
                 ("GH", "024 123 4567", "+233241234567"), ("GB", "07700 900123", "+447700900123")]
        for code, raw, want in cases:
            self.assertEqual(phone.normalise_phone(raw, code), want, code)

    def test_an_international_number_of_the_wrong_length_is_refused(self):
        with self.assertRaises(ValueError):
            phone.normalise_phone("+61 412 345 67")          # Australia, one digit short
        self.assertEqual(phone.normalise_phone("+65 9123 4567"), "+6591234567")

    def test_money_uses_each_currencys_own_decimals(self):
        self.assertEqual(money.fmt(123456, "JPY"), "¥123,456")
        self.assertEqual(money.fmt(123456, "INR"), "₹1,234.56")
        self.assertEqual(money.fmt(5000, "XAF"), "FCFA 5,000")
        self.assertEqual(money.parse_money("1,500", "JPY"), 1500)

    def test_mobile_money_is_offered_where_it_is_common_and_not_elsewhere(self):
        self.assertIn("mobile_money", regions.defaults_for("RW")["payment_methods"])
        self.assertNotIn("mobile_money", regions.defaults_for("JP")["payment_methods"])

    def test_a_clinic_in_a_new_country_starts_with_its_settings(self):
        d = regions.defaults_for("au")
        self.assertEqual((d["country"], d["timezone"], d["currency"]), ("AU", "Australia/Sydney", "AUD"))


class NewClinic(Base):
    def test_the_command_line_makes_a_clinic_in_japan(self):
        r = self.app.test_cli_runner().invoke(args=["create-clinic", "--name", "Tokyo Clinic", "--country", "JP"])
        self.assertEqual(r.exit_code, 0, r.output)
        row = self.db().execute("SELECT country, currency, timezone FROM clinics WHERE name = 'Tokyo Clinic'").fetchone()
        self.assertEqual(tuple(row), ("JP", "JPY", "Asia/Tokyo"))


class AccessLog(Base):
    """Every page that shows something from one patient's record writes a view line for that patient."""
    SKIP_BLUEPRINTS = ("hq", "api", "fhir", "operator")

    def views(self, pid=1):
        return self.db().execute("SELECT action, detail FROM audit_log WHERE object_type = 'patient' AND object_id = ? AND action LIKE '%view'",
                                 (pid,)).fetchall()

    def patient_pages(self):
        out = []
        for rule in self.app.url_map.iter_rules():
            args = set(rule.arguments)
            if "GET" not in rule.methods or not args or not args <= {"pid", "patient_id"}:
                continue
            if rule.endpoint.split(".")[0] in self.SKIP_BLUEPRINTS:
                continue
            out.append(rule)
        return out

    def test_there_are_many_patient_pages_to_check(self):
        self.assertGreater(len(self.patient_pages()), 30)

    def test_every_patient_page_that_opens_leaves_a_view_line(self):
        c = self.login("mgr")
        opened, missing = 0, []
        for rule in self.patient_pages():
            url = rule.build({a: 1 for a in rule.arguments})[1]
            before = len(self.views())
            r = c.get(url)
            if r.status_code != 200:
                continue
            opened += 1
            if len(self.views()) <= before:
                missing.append(rule.endpoint)
        self.assertGreater(opened, 25)
        self.assertEqual(missing, [])

    def test_a_page_that_logs_its_own_view_is_not_logged_twice(self):
        c = self.login("mgr")
        before = len(self.views())
        self.assertEqual(c.get("/patients/1").status_code, 200)
        self.assertEqual(len(self.views()) - before, 1)

    def test_the_new_line_names_the_page_and_the_person_who_looked(self):
        c = self.login("dent")
        rule = next(r for r in self.patient_pages() if r.endpoint == "visits.patient")
        self.assertEqual(c.get(rule.build({a: 1 for a in rule.arguments})[1]).status_code, 200)
        row = self.db().execute("""SELECT a.action, a.detail, u.username FROM audit_log a JOIN users u ON u.id = a.user_id
                                   WHERE a.object_type = 'patient' AND a.object_id = 1 ORDER BY a.id DESC LIMIT 1""").fetchone()
        self.assertEqual(tuple(row), ("record.view", "visits.patient", "dent"))

    def test_another_clinics_patient_is_not_logged_against_this_clinic(self):
        c = self.login("mgr")
        rule = next(r for r in self.patient_pages() if r.endpoint == "visits.patient")
        c.get(rule.build({a: 3 for a in rule.arguments})[1])
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM audit_log WHERE object_type = 'patient' AND object_id = 3").fetchone()[0], 0)

    def test_a_refused_page_leaves_no_view_line(self):
        c = self.login("desk")
        before = len(self.views())
        rule = next(r for r in self.patient_pages() if r.endpoint == "labtests.patient")
        self.assertEqual(c.get(rule.build({a: 1 for a in rule.arguments})[1]).status_code, 403)
        self.assertEqual(len(self.views()), before)

    def test_the_new_lines_show_in_the_patients_access_log(self):
        c = self.login("mgr")
        rule = next(r for r in self.patient_pages() if r.endpoint == "visits.patient")
        c.get(rule.build({a: 1 for a in rule.arguments})[1])
        from dental_os.services import privacy
        rows = privacy.access_log(self.db(), 1, 1)
        self.assertTrue(any(r["action"] == "record.view" for r in rows))


class PageViewRules(Base):
    """The rules of log_page_view on their own, with a made-up request."""
    def run_view(self, endpoint, view_args, method="GET", clinic_id=1, user="mgr"):
        from types import SimpleNamespace
        from dental_os.services import audit
        conn = self.db()
        clinic = conn.execute("SELECT * FROM clinics WHERE id = ?", (clinic_id,)).fetchone()
        u = conn.execute("SELECT * FROM users WHERE username = ?", (user,)).fetchone()
        with self.app.test_request_context():
            audit.log_page_view(conn, SimpleNamespace(method=method, endpoint=endpoint, view_args=view_args), u, clinic)
        conn.commit()
        rows = conn.execute("SELECT object_id, detail FROM audit_log WHERE action = 'record.view'").fetchall()
        conn.close()
        return [tuple(r) for r in rows]

    def test_a_patient_id_argument_counts_as_well_as_pid(self):
        self.assertEqual(self.run_view("care.vitals", {"patient_id": 1}), [(1, "care.vitals")])

    def test_a_form_shown_again_after_a_post_counts(self):
        self.assertEqual(self.run_view("care.vitals", {"pid": 1}, method="POST"), [(1, "care.vitals")])

    def test_pages_where_pid_is_not_a_patient_are_left_out(self):
        for endpoint in ("hq.project_view", "api.patient_get", "fhir.everything", "operator.clinic"):
            self.assertEqual(self.run_view(endpoint, {"pid": 1}), [], endpoint)

    def test_a_patient_of_another_clinic_is_never_logged(self):
        self.assertEqual(self.run_view("care.vitals", {"pid": 3}), [])
        self.assertEqual(self.run_view("care.vitals", {"pid": 1}, clinic_id=2, user="mgr2"), [])

    def test_an_id_that_is_not_a_whole_number_is_left_out(self):
        for bad in ("1", None, True, 1.0):
            self.assertEqual(self.run_view("care.vitals", {"pid": bad}), [], repr(bad))

    def test_no_signed_in_person_means_no_line(self):
        from types import SimpleNamespace
        from dental_os.services import audit
        conn = self.db()
        clinic = conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        with self.app.test_request_context():
            audit.log_page_view(conn, SimpleNamespace(method="GET", endpoint="care.vitals", view_args={"pid": 1}), None, clinic)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'record.view'").fetchone()[0], 0)
        conn.close()


class DataRegion(Base):
    def page(self):
        r = self.login("mgr").get("/privacy")
        self.assertEqual(r.status_code, 200)
        return r.get_data(as_text=True)

    def test_the_privacy_page_says_where_the_data_is_kept(self):
        self.app.config["DATA_REGION"] = "AWS eu-west-2 (London)"
        self.assertIn("AWS eu-west-2 (London)", self.page())

    def test_the_privacy_page_says_when_nobody_has_set_it(self):
        self.app.config["DATA_REGION"] = ""
        self.assertIn("DATA_REGION", self.page())

    def test_the_setting_is_read_from_the_environment(self):
        os.environ["DATA_REGION"] = "Accra, Ghana"
        try:
            from dental_os import create_app
            app = create_app({"TESTING": True, "DATABASE": self.app.config["DATABASE"], "SECRET_KEY": "test"})
            self.assertEqual(app.config["DATA_REGION"], "Accra, Ghana")
        finally:
            del os.environ["DATA_REGION"]

    def test_text_typed_into_the_setting_is_shown_as_plain_text(self):
        self.app.config["DATA_REGION"] = "<b>London</b>"
        self.assertIn("&lt;b&gt;London&lt;/b&gt;", self.page())


if __name__ == "__main__":
    unittest.main()
