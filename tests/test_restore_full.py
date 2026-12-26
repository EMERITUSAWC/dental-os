"""Pilot rule 3, the hard way: take the locked copy, restore it, and compare EVERY table with the live database.

The built-in drill only counts four tables (clinics, patients, appointments, payments). These tests compare the content
of every table, open the restored database with the app, and check a few bad copies are refused.
"""
import hashlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from tests.dbmeta import ON_PG
from tests.test_v04 import Base
from dental_os import create_app
from dental_os.services import offsite as OS

PASS = "correct horse battery staple"
# written by the copy job itself, after the copy was cut, so they are allowed to differ
AFTER_COPY = {"offsite_log", "restore_drills"}


def fingerprint(path):
    """{table: (row count, hash of every row)} for every table in a SQLite file."""
    conn = sqlite3.connect(path)
    try:
        out = {}
        for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
            h, n = hashlib.sha256(), 0
            for row in conn.execute(f'SELECT * FROM "{t}" ORDER BY 1'):
                h.update(repr(row).encode())
                n += 1
            out[t] = (n, h.hexdigest())
        return out
    finally:
        conn.close()


def differences(a, b):
    return sorted(t for t in set(a) | set(b) if t not in AFTER_COPY and a.get(t) != b.get(t))


@unittest.skipIf(ON_PG, "copies the SQLite file; a PostgreSQL copy is made with pg_dump")
class RestoreEverything(Base):
    def setUp(self):
        super().setUp()
        self.files = Path(self.app.config["FILES_PATH"])
        (self.files / "1").mkdir(parents=True, exist_ok=True)
        (self.files / "1" / "xray.png").write_bytes(b"\x89PNG fake")
        self.conn = self.db()
        self.cfg = {"OFFSITE_PASSPHRASE": PASS}

    def tearDown(self):
        self.conn.close()

    def copy(self, folder):
        self.cfg["OFFSITE_TARGET"] = folder
        where, _ = OS.make_and_send(self.cfg, self.app.config["DATABASE"], str(self.files), self.conn)
        return Path(where).read_bytes()

    def test_every_table_comes_back_the_same(self):
        with tempfile.TemporaryDirectory() as off, tempfile.TemporaryDirectory() as out:
            blob = self.copy(off)
            db_path, _ = OS.restore_to(blob, PASS, out)
            live = fingerprint(self.app.config["DATABASE"])
            self.assertGreater(len(live), 50)                                       # a real schema, not an empty one
            self.assertEqual(differences(live, fingerprint(db_path)), [])
            self.assertEqual((Path(out) / "files" / "1" / "xray.png").read_bytes(), b"\x89PNG fake")

    def test_restored_database_runs_the_app_and_the_same_money(self):
        with tempfile.TemporaryDirectory() as off, tempfile.TemporaryDirectory() as out:
            blob = self.copy(off)
            db_path, _ = OS.restore_to(blob, PASS, out)
            app2 = create_app({"DATABASE": str(db_path), "SECRET_KEY": "restored", "TESTING": True})
            live = self.conn.execute("SELECT COUNT(*), COALESCE(SUM(amount_p),0) FROM payments").fetchone()
            conn2 = sqlite3.connect(db_path)
            back = conn2.execute("SELECT COUNT(*), COALESCE(SUM(amount_p),0) FROM payments").fetchone()
            conn2.close()
            self.assertEqual(tuple(live), tuple(back))
            self.assertEqual(app2.test_client().get("/login").status_code, 200)

    def test_a_write_during_the_copy_cannot_tear_it(self):
        """Keep adding patients from another connection while the copy is cut: the copy must still open and pass its own check."""
        stop = threading.Event()
        errors = []

        def writer():
            c = sqlite3.connect(self.app.config["DATABASE"], timeout=10)
            i = 0
            try:
                while not stop.is_set():
                    c.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, ?, 'Writer', ?)", (f"W{i}", f"0500{i:06d}"))
                    c.commit()
                    i += 1
                    stop.wait(0.01)                                                  # about 100 saves a second, far busier than a clinic
            except Exception as e:                                                   # a busy lock is fine, a torn file is not
                errors.append(e)
            finally:
                c.close()
        t = threading.Thread(target=writer)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as off:
                blob = self.copy(off)
        finally:
            stop.set()
            t.join()
        info = OS.drill(blob, PASS)                                                  # integrity_check runs inside
        self.assertGreaterEqual(info["patients"], 3)

    def test_bad_copies_are_refused(self):
        with tempfile.TemporaryDirectory() as off:
            blob = self.copy(off)
        with self.assertRaises(OS.OffsiteError):
            OS.drill(blob, "not the right passphrase")
        with self.assertRaises(OS.OffsiteError):
            OS.drill(blob[:len(blob) // 2], PASS)                                    # cut short
        flipped = bytearray(blob)
        flipped[len(flipped) // 2] ^= 0xFF
        with self.assertRaises(OS.OffsiteError):
            OS.drill(bytes(flipped), PASS)                                           # one damaged byte
        with self.assertRaises(OS.OffsiteError):
            OS.drill(b"", PASS)

    def test_the_drill_misses_a_table_the_full_compare_catches(self):
        """The built-in drill counts four tables. Prove the full compare sees a loss it would not."""
        with tempfile.TemporaryDirectory() as off, tempfile.TemporaryDirectory() as out:
            blob = self.copy(off)
            db_path, _ = OS.restore_to(blob, PASS, out)
            counted = {"clinics", "patients", "appointments", "payments"}
            c = sqlite3.connect(db_path)
            tables = [t for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            lose = None
            for t in tables:
                if t in counted or t in AFTER_COPY:
                    continue
                try:
                    if c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] and c.execute(f'DELETE FROM "{t}" WHERE rowid = (SELECT MIN(rowid) FROM "{t}")').rowcount:
                        lose = t
                        break
                except sqlite3.DatabaseError:                                        # a table that refuses deletes (payments-style trigger)
                    continue
            c.commit()
            c.close()
            self.assertIsNotNone(lose, "no uncounted table with rows to lose")
            self.assertEqual(OS.drill(blob, PASS)["patients"], 3)                     # the built-in drill still says the copy is fine
            live = fingerprint(self.app.config["DATABASE"])
            self.assertIn(lose, differences(live, fingerprint(db_path)))


if __name__ == "__main__":
    unittest.main()
