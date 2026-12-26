"""Opens every page a manager can reach, on the demo data, and fails on any server error.

A pilot clinic should never be the first to find a page that crashes. This does not check that a page is right, only that
none of them raises, and that none takes over a second on a small demo clinic.
"""
import re
import tempfile
import time
import unittest
from pathlib import Path

from werkzeug.security import generate_password_hash

from dental_os import create_app, db as dbmod
from dental_os.demo import seed
from dental_os.demolab import seed_lab

# Pages that leave the session, send files or change data when opened with GET.
SKIP = re.compile(r"logout|download|export|delete|reset|restore|backup|offsite|shutdown")
EXPECTED_ABSENT = {"/.well-known/security.txt", "/group", "/patients/merge", "/signup"}
SLOW_SECONDS = 1.0


class EveryPageOpens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = create_app({"TESTING": True, "DATABASE": str(Path(cls.tmp.name) / "t.sqlite"), "SECRET_KEY": "test"})
        conn = dbmod.connect(cls.app.config["DATABASE"])
        conn.execute("INSERT INTO clinics(name, whatsapp, country, currency, timezone, payment_methods) VALUES "
                     "('Pilot Clinic', '+233500000000', 'GH', 'GHS', 'Africa/Accra', 'cash,mobile_money,card,bank_transfer,insurance')")
        conn.execute("INSERT INTO providers(clinic_id, name) VALUES (1, 'Dr One')")
        conn.execute("INSERT INTO chairs(clinic_id, name) VALUES (1, 'Chair 1')")
        conn.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (1, 'manager', 'Manager', 'manager', ?)",
                     (generate_password_hash("correct-horse-battery"),))
        conn.commit()
        seed(conn, 1)
        conn.close()
        cls.client = cls.app.test_client()
        html = cls.client.get("/login").get_data(as_text=True)
        token = re.search(r'name="_csrf" value="([^"]+)"', html).group(1)
        r = cls.client.post("/login", data={"username": "manager", "password": "correct-horse-battery", "_csrf": token})
        assert r.status_code == 302, "the demo manager could not sign in, so the crawl would prove nothing"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _paths(self, with_args):
        for rule in self.app.url_map.iter_rules():
            if "GET" not in rule.methods or rule.rule.startswith("/static") or bool(rule.arguments) != with_args:
                continue
            if with_args:
                if re.search(r"<[^>]*(?:string|path|uuid)[^>]*>", rule.rule):
                    continue
                path = re.sub(r"<(?:int:)?[^>]+>", "1", rule.rule)
            else:
                path = rule.rule
            if not SKIP.search(path):
                yield path

    def _crawl(self, with_args):
        errors, slow, count = [], [], 0
        for path in sorted(set(self._paths(with_args))):
            started = time.time()
            try:
                status = self.client.get(path).status_code
            except Exception as exc:  # a page that raises is the failure this test exists to catch
                errors.append((path, repr(exc)[:150]))
                continue
            count += 1
            took = time.time() - started
            if status >= 500:
                errors.append((path, status))
            elif status == 404 and not with_args and path not in EXPECTED_ABSENT:
                errors.append((path, status))
            if took > SLOW_SECONDS:
                slow.append((path, round(took, 2)))
        self.assertGreater(count, 100 if not with_args else 50, "the crawl found far fewer pages than expected")
        self.assertEqual(errors, [])
        self.assertEqual(slow, [])

    def test_every_page_without_an_id_opens(self):
        self._crawl(with_args=False)

    def test_every_page_with_an_id_opens(self):
        self._crawl(with_args=True)


if __name__ == "__main__":
    unittest.main()
