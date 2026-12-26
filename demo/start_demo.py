"""Starts Dental OS on this computer with made-up patients, for showing it to a clinic. Not for real patients.

Every start makes a brand new clinic, because the made-up visits are for "today" and "tomorrow". It also does the steps a person
would otherwise do by hand before the demo: one patient with an allergy, one insurer, one claim sent, and the pop-up tips closed.

It answers only on this computer (127.0.0.1). The first page signs in by itself with a key that works once.
Run it with: python demo/start_demo.py     On Windows, double-click "Start Demo.bat" (see demo/README.md)."""
import json
import logging
import os
import secrets
import socket
import sys
import threading
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

CLINIC = "Demo Dental Clinic"
USERNAME = "demo"
PERSON = "Clinic Owner"
INSURER = "Demo Insurance"
GUARD_PORT = 50917
FILES = ("demo.sqlite", "demo.sqlite-wal", "demo.sqlite-shm", "demo.sqlite-journal")      # all this program ever deletes


class AlreadyOpen(Exception):
    """The last demo is still running in another window."""


def data_folder():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    folder = Path(base) / "DentalOSDemo"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def remembered(folder):
    try:
        return json.loads((folder / "settings.json").read_text(encoding="utf-8")).get("phone")
    except (OSError, ValueError, AttributeError):
        return None


def remember(folder, phone):
    (folder / "settings.json").write_text(json.dumps({"phone": phone}), encoding="utf-8")


def ask_phone(last, ask=input, say=print):
    """The one number every made-up patient gets, so a reminder can only ever reach the phone the presenter chose."""
    from dental_os.services.phone import local_display, normalise_phone
    say("Which phone should get the WhatsApp reminder in the demo?")
    say("Use a second number of yours, or a friend's who has agreed.")
    while True:
        hint = f" (press Enter for {local_display(last, 'GH')})" if last else ""
        raw = ask(f"Phone number{hint}: ").strip()
        if not raw and last:
            return last
        try:
            phone = normalise_phone(raw, "GH")
        except ValueError as exc:
            say(str(exc))
            continue
        if ask(f"Reminders will go to {local_display(phone, 'GH')}. Is that right? (y/n): ").strip().lower() in ("y", "yes"):
            return phone


def prepare(database, phone):
    """A fresh database with the made-up clinic, ready for the script. Returns the signed-in person's id."""
    from werkzeug.security import generate_password_hash
    from dental_os import db as dbmod
    from dental_os.demo import seed
    from dental_os.services import insurance, medical, platform, timeutil, tours

    conn = dbmod.connect(database)
    try:
        cid, _d = platform.setup_clinic(conn, CLINIC, "GH")
        # Nobody signs in with this password: it is random and never shown.
        uid = conn.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (?,?,?,'manager',?)",
                           (cid, USERNAME, PERSON, generate_password_hash(secrets.token_urlsafe(32)))).lastrowid
        conn.commit()
        seed(conn, cid)
        conn.execute("UPDATE patients SET phone = ? WHERE clinic_id = ?", (phone, cid))     # the seeded numbers could be somebody's
        clinic = conn.execute("SELECT * FROM clinics WHERE id = ?", (cid,)).fetchone()
        today = timeutil.now_local(clinic["timezone"]).date()
        who = {r["first_name"]: r["id"] for r in conn.execute("SELECT id, first_name FROM patients WHERE clinic_id = ?", (cid,))}

        medical.save_history(conn, clinic, uid, who["Alex"], {"allergies": "Penicillin", "reviewed": "1"}, today.isoformat())

        insurance.save_payer(conn, clinic, uid, None, INSURER, "insurer", False, None, None, None, True)
        payer = conn.execute("SELECT id FROM payers WHERE clinic_id = ? AND name = ?", (cid, INSURER)).fetchone()["id"]
        insurance.add_cover(conn, clinic, uid, who["Sam"], payer, "DEMO-1", None, 80, None, None, None)
        cover = conn.execute("SELECT id FROM patient_cover WHERE clinic_id = ? AND patient_id = ?", (cid, who["Sam"])).fetchone()["id"]
        work = [r["id"] for r in insurance.unclaimed(conn, cid, who["Sam"], "claim", cover)]
        claim = insurance.create_claim(conn, clinic, uid, who["Sam"], cover, work)
        insurance.submit(conn, clinic, uid, claim, today.isoformat())

        for key in tours.TOURS:
            tours.done(conn, {"id": uid}, key)
        conn.commit()
        return uid
    finally:
        conn.close()


def make_app(folder, phone):
    """Throws away the last demo and builds a new one. Returns the app and the one-time address path that signs in."""
    for name in FILES:
        path = folder / name
        if path.exists():
            try:
                path.unlink()
            except PermissionError:                                      # Windows keeps an open file locked
                raise AlreadyOpen from None
    for name in ("DATABASE_URL", "OFFSITE_TARGET", "HQ_HOST", "HQ_URL", "READ_ONLY"):       # nothing from another set-up leaks in
        os.environ.pop(name, None)
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    from flask import request
    from dental_os import create_app
    from dental_os.auth import _sign_in
    from dental_os.db import get_db
    database = str(folder / "demo.sqlite")
    app = create_app({"DATABASE": database, "SECRET_KEY": os.environ["SECRET_KEY"], "FILES_PATH": str(folder / "files"),
                      "SESSION_IDLE_MINUTES": 0})
    uid = prepare(database, phone)
    path = "/demo-start/" + secrets.token_urlsafe(24)
    unused = [path]

    def demo_start():
        """Signs in on the first visit to the secret address, and never again. Runs before the app asks for a login."""
        if unused and secrets.compare_digest(request.path.encode(), unused[0].encode()):
            unused.clear()
            return _sign_in(get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone(), None)
        return None

    app.before_request_funcs.setdefault(None, []).insert(0, demo_start)
    return app, path


def only_copy(port=GUARD_PORT):
    """Held for as long as this window is open. A second start can't take the same port, so it stops before it touches the first one's clinic."""
    guard = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):                          # Windows
        guard.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        guard.bind(("127.0.0.1", port))
        guard.listen(1)
    except OSError:
        guard.close()
        raise AlreadyOpen from None
    return guard


def free_port():
    for port in list(range(5000, 5020)) + [0]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise SystemExit("No free port was found on this computer.")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    print("\nDental OS demo. Every patient is made up.\n")
    try:
        with only_copy():
            return run(argv)
    except AlreadyOpen:
        print("The demo is already open in another window. Close that window first, then start this again.")
        return 1


def run(argv):
    from werkzeug.serving import make_server
    folder = data_folder()
    phone = ask_phone(remembered(folder))
    remember(folder, phone)
    print("\nMaking today's clinic. This takes a few seconds...")
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app, path = make_app(folder, phone)
    port = free_port()
    server = make_server("127.0.0.1", port, app, threaded=True)
    address = f"http://127.0.0.1:{port}"
    print("\nReady. Your browser opens by itself on the Today page.")
    print("Keep this window open during the demo. Close it when you have finished.")
    print("If you close the browser tab, open this address again: " + address)
    if "--no-browser" in argv:
        print("START " + address + path, flush=True)
    else:
        threading.Timer(1.0, webbrowser.open, (address + path,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
