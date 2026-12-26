"""Kill the program in the middle of real writes, then look at what is left.

Not a power cut (a test process cannot pull the plug on the operating system), but the same question: after the program
dies between two statements, is the database sound, is anything half-written, and is everything the desk was told about
still there? The worker prints a line only after a commit returns, like a receipt shown on the desk.
"""
import re
import os
import random
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.dbmeta import ON_PG
from dental_os import create_app, db as dbmod

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipIf(ON_PG, "kills a process holding a SQLite file")
class CrashTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "crash.sqlite")
        create_app({"DATABASE": self.path, "SECRET_KEY": "crash"})
        c = dbmod.connect(self.path)
        c.execute("INSERT INTO clinics(name, whatsapp, country, currency, timezone, payment_methods) VALUES "
                  "('C', '+233500000000', 'GH', 'GHS', 'Africa/Accra', 'cash')")
        c.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (1, 'm', 'M', 'manager', 'x')")
        c.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Ama', 'Payer', '+233500000001')")
        c.commit()
        c.close()
        self.rng = random.Random(7)

    def tearDown(self):
        self.tmp.cleanup()

    def run_and_kill(self, args, wait):
        """Start the worker, let it work for `wait` seconds after it says ready, kill it dead (no cleanup). Returns what it printed."""
        p = subprocess.Popen([sys.executable, "-W", "ignore", "-m", "tests.crash_worker", *args], cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        assert p.stdout.readline().strip() == "ready"
        seen = []
        if wait is None:                                      # let it finish its job first, then kill it a moment later
            for line in p.stdout:
                seen.append(line.strip())
                if line.startswith("done"):
                    break
        else:
            time.sleep(wait)
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
        return seen + p.stdout.read().split("\n")

    def sound(self):
        c = sqlite3.connect(self.path)
        try:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            c.close()

    def test_kill_while_taking_payments(self):
        told = 0                                              # the highest payment the desk was told about, across all rounds
        for rnd in range(12):
            out = self.run_and_kill(["pay", self.path], self.rng.uniform(0.02, 0.5))
            paid = [int(l.split()[1]) for l in out if re.fullmatch(r"paid \d+", l.strip())]   # a kill can cut the last line short
            if paid:
                told += len(paid)
            self.sound()
            c = sqlite3.connect(self.path)
            n = c.execute("SELECT COUNT(*) FROM payments").fetchone()[0]
            receipts = [r[0] for r in c.execute("SELECT receipt_no FROM payments ORDER BY receipt_no")]
            audited = c.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'payment.record'").fetchone()[0]
            orphans = c.execute("""SELECT COUNT(*) FROM audit_log a WHERE a.action = 'payment.record'
                                   AND NOT EXISTS (SELECT 1 FROM payments p WHERE p.id = a.object_id)""").fetchone()[0]
            bare = c.execute("""SELECT COUNT(*) FROM payments p
                                WHERE NOT EXISTS (SELECT 1 FROM audit_log a WHERE a.action = 'payment.record' AND a.object_id = p.id)""").fetchone()[0]
            c.close()
            self.assertGreaterEqual(n, told, f"round {rnd}: a payment the desk was told about is gone")
            self.assertEqual(receipts, list(range(1, n + 1)), f"round {rnd}: receipt numbers have a gap or a repeat")
            self.assertEqual((audited, orphans, bare), (n, 0, 0), f"round {rnd}: payments and their audit lines disagree")
            told = n                                          # a payment saved but not told about is still real; it just was not shown
        self.assertGreater(told, 20, "the worker barely ran; the test proved little")

    def test_kill_while_confirming_an_import_is_all_or_nothing(self):
        size, landed, lost = 600, 0, 0
        for rnd in range(10):
            before = self.count_patients()
            wait = None if rnd % 3 == 0 else self.rng.uniform(0.1, 0.9)       # a third run to the end, the rest are cut off part way
            out = self.run_and_kill(["import", self.path, str(size), str(rnd)], wait)
            self.sound()
            added = self.count_patients() - before
            self.assertIn(added, (0, size), f"round {rnd}: {added} of {size} people landed, a half import")
            landed, lost = landed + (added == size), lost + (added == 0)
            c = sqlite3.connect(self.path)
            done = c.execute("SELECT COUNT(*) FROM import_batches WHERE status = 'done'").fetchone()[0]
            c.close()
            if any(l.startswith("done ") for l in out):
                self.assertEqual(added, size, "the desk was told it was done but the people are not there")
            self.assertEqual(done, self.done_batches(), "batch count")
        self.assertGreater(landed, 0, "no round let the import finish; the kill came too early to prove all-or-nothing")
        self.assertGreater(lost, 0, "no round killed the import before it finished; the kill came too late to prove anything")
        # the same file can still be imported after the crashes: nothing was left locked or stuck
        out = subprocess.run([sys.executable, "-W", "ignore", "-m", "tests.crash_worker", "import", self.path, "50", "99"], cwd=ROOT,
                             capture_output=True, text=True, timeout=120).stdout
        self.assertIn("done 50", out)

    def count_patients(self):
        c = sqlite3.connect(self.path)
        try:
            return c.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
        finally:
            c.close()

    def done_batches(self):
        c = sqlite3.connect(self.path)
        try:
            return c.execute("SELECT COUNT(*) FROM import_batches WHERE status = 'done'").fetchone()[0]
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
