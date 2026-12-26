"""Child process for tests/test_crash.py. Does real writes, prints a line after each one is committed, and is killed by the parent.

    python -m tests.crash_worker pay    DATABASE        # records payments one by one
    python -m tests.crash_worker import DATABASE SIZE   # stages and confirms one patient import of SIZE people
"""
import sys
import time

from dental_os import db as dbmod
from dental_os.services import audit, billing, dataio


def main(mode, path, size="600"):
    db = dbmod.connect(path)
    clinic = db.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
    print("ready", flush=True)
    if mode == "pay":
        pid = db.execute("SELECT id FROM patients WHERE clinic_id = 1 ORDER BY id LIMIT 1").fetchone()[0]
        i = 0
        while True:
            i += 1
            billing.record_payment(db, clinic, 1, pid, 1000 + i, "cash")
            db.commit()
            print("paid", i, flush=True)                       # shown only after the commit returned, like a receipt on the desk
    else:
        n, b = int(size), int(sys.argv[4]) if len(sys.argv) > 4 else 0
        text = "first name,last name,phone\n" + "".join(f"Crash{b}x{i},Test,+23355{b % 10}{i:06d}\n" for i in range(n))
        real = dataio.P.create

        def slow(*a, **k):                                 # stretch the confirm to about a second so a kill lands in the middle of it
            time.sleep(0.002)
            return real(*a, **k)
        dataio.P.create = slow
        batch = dataio.stage(db, clinic, 1, text)
        db.commit()
        print("staged", flush=True)
        added, _ = dataio.commit(db, clinic, 1, batch)
        db.commit()
        print("done", added, flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
