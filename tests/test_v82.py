"""0.82 security pass: a backup must not put the database password on the command line, and the two web helpers
only ever speak https."""
import pathlib
import subprocess
import unittest
from unittest import mock

from dental_os import dbpg
from dental_os.services import offsite, platformbill

ROOT = pathlib.Path(__file__).resolve().parent.parent / "dental_os"


class PgDumpTarget(unittest.TestCase):
    def test_password_moves_to_the_environment(self):
        url, env = dbpg.pg_dump_target("postgresql://dos:s3cr%40t@db.example.com:5433/dental?sslmode=require")
        self.assertNotIn("s3cr", url)
        self.assertEqual(env["PGPASSWORD"], "s3cr@t")
        self.assertIn("dos@db.example.com:5433/dental", url)
        self.assertIn("sslmode=require", url)

    def test_no_password_leaves_environment_alone(self):
        url, env = dbpg.pg_dump_target("postgresql://dos@db.example.com/dental")
        self.assertEqual(url, "postgresql://dos@db.example.com/dental")
        self.assertNotIn("PGPASSWORD", env)

    def test_run_pg_dump_keeps_the_password_out_of_the_arguments(self):
        seen = {}

        def fake_run(args, **kw):
            seen["args"], seen["env"] = args, kw.get("env") or {}
            return subprocess.CompletedProcess(args, 0, "", "")

        with mock.patch("dental_os.dbpg.subprocess.run", fake_run):
            dbpg.run_pg_dump("postgresql://dos:topsecret@db.example.com/dental", "/tmp/x.dump")
        self.assertNotIn("topsecret", " ".join(map(str, seen["args"])))
        self.assertEqual(seen["env"]["PGPASSWORD"], "topsecret")
        self.assertEqual(seen["args"][0], "pg_dump")

    def test_no_other_code_calls_pg_dump_directly(self):
        for path in ROOT.rglob("*.py"):
            if path.name == "dbpg.py":
                continue
            self.assertNotIn('["pg_dump"', path.read_text(), "%s calls pg_dump itself" % path.name)


class HttpsOnly(unittest.TestCase):
    def test_offsite_refuses_other_schemes(self):
        for url in ("http://example.com/x", "file:///etc/passwd", "ftp://example.com/x"):
            with self.assertRaises(offsite.OffsiteError):
                offsite._http("GET", url, {})

    def test_platform_billing_refuses_other_schemes(self):
        for url in ("http://example.com/x", "file:///etc/passwd"):
            with self.assertRaises(platformbill.BillError):
                platformbill._http("GET", url, {})


if __name__ == "__main__":
    unittest.main()
