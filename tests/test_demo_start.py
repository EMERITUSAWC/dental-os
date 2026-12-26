"""The Windows demo (demo/start_demo.py): a fresh made-up clinic, and the 5-minute script walked from start to finish by pressing the same
links and buttons a person would press. All data here is made up."""
import importlib.util
import json
import re
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("start_demo", ROOT / "demo" / "start_demo.py")
D = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(D)
PHONE = "+233240000000"


class Page(HTMLParser):
    """What is on a page: its text, its links and its forms with their buttons."""

    def __init__(self, html):
        super().__init__()
        self.links, self.forms, self.words = [], [], []
        self._a = self._b = self._form = self._sel = None
        self._quiet = 0
        self.feed(html)
        self.text = re.sub(r"\s+", " ", " ".join(self.words))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "title"):
            self._quiet += 1
        elif tag == "a":
            self._a = {"href": a.get("href"), "words": []}
        elif tag == "form":
            self._form = {"action": a.get("action") or "", "method": (a.get("method") or "get").lower(), "target": a.get("target"), "fields": {},
                          "names": set(), "buttons": [], "row": " ".join(self.words[-12:])}
            self.forms.append(self._form)
        elif self._form is not None and tag == "input":
            kind = a.get("type", "text")
            self._form["names"].add(a.get("name"))
            if kind in ("checkbox", "radio"):
                if "checked" in a:
                    self._form["fields"][a["name"]] = a.get("value", "on")
            elif a.get("name"):
                self._form["fields"][a["name"]] = a.get("value", "")
        elif self._form is not None and tag == "select":
            self._sel = a.get("name")
            self._form["names"].add(self._sel)
        elif self._form is not None and tag == "option" and self._sel:
            if self._sel not in self._form["fields"] or "selected" in a:
                self._form["fields"][self._sel] = a.get("value", "")
        elif self._form is not None and tag == "button":
            self._b = {"name": a.get("name"), "value": a.get("value"), "words": []}

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title"):
            self._quiet -= 1
        elif tag == "a" and self._a:
            self.links.append((re.sub(r"\s+", " ", " ".join(self._a["words"])).strip(), self._a["href"]))
            self._a = None
        elif tag == "button" and self._b:
            self._form["buttons"].append((re.sub(r"\s+", " ", " ".join(self._b["words"])).strip(), self._b))
            self._b = None
        elif tag == "select":
            self._sel = None
        elif tag == "form":
            self._form = None

    def handle_data(self, data):
        if self._quiet or not data.strip():
            return
        self.words.append(data.strip())
        for x in (self._a, self._b):
            if x:
                x["words"].append(data.strip())


class Visitor:
    """Presses links and buttons by the words on them. `send(method, path, data)` returns (status, address it moved to, html)."""

    def __init__(self, send):
        self.send = send
        self.page = None

    def go(self, path, method="GET", data=None):
        for _ in range(5):
            status, to, html = self.send(method, path, data)
            if status in (301, 302, 303):
                if to.startswith("https://"):
                    return to                                   # WhatsApp: another tab, this page stays as it was
                path, method, data = to, "GET", None
                continue
            if status != 200:
                raise AssertionError(f"{path} answered {status}")
            self.page, self.path = Page(html), path
            return path
        raise AssertionError("too many moves")

    def link(self, words):
        found = [h for w, h in self.page.links if w == words]
        if not found:
            raise AssertionError(f"No link '{words}' on {self.path}")
        return self.go(found[0])

    def button(self, words, near=None, **typed):
        for f in self.page.forms:
            for w, b in f["buttons"]:
                if w == words and (near is None or near in f["row"]):
                    missing = set(typed) - f["names"]
                    if missing:
                        raise AssertionError(f"No box {missing} beside '{words}'")
                    data = {**f["fields"], **typed}
                    if b["name"]:
                        data[b["name"]] = b["value"]
                    return self.go(f["action"] or self.path, f["method"].upper(), data)
        raise AssertionError(f"No button '{words}' on {self.path}")

    def see(self, *words):
        for w in words:
            if w not in self.page.text:
                raise AssertionError(f"'{w}' is not on {self.path}: {self.page.text[:3000]}")


def walk(v, start, phone=PHONE):
    """The script in "Dental OS: clinic pitch and 5-minute demo", step by step."""
    v.go(start)
    # 1. Today
    v.see("Today's patients", "To chase for tomorrow", "Casey Demo", "Alex Demo")
    # 2. Send a reminder
    to = v.button("WhatsApp", near="Casey Demo")
    parts = urlsplit(to)
    text = parse_qs(parts.query)["text"][0]
    if (parts.netloc, parts.path) != ("wa.me", "/" + phone.lstrip("+")):
        raise AssertionError(f"The reminder would go to {to}")
    for w in ("Hello Casey", "Demo Dental Clinic", "Dr Demo One", "at 2 pm", "Please reply YES to confirm."):
        if w not in text:
            raise AssertionError(f"'{w}' is not in the reminder: {text}")
    if "ooth" in text or "canal" in text:
        raise AssertionError("The reminder names the treatment")
    v.link("Casey Demo")
    v.see("Asked, no reply")
    v.button("They confirmed")
    v.see("Confirmed")
    # 3. Open a patient
    v.link("Today")
    v.link("Alex Demo")
    v.see("Penicillin")
    v.link("Alex Demo")
    v.see("Allergy:", "Penicillin", "Overview")
    v.link("Tooth chart")
    v.see("Allergy:", "Penicillin")
    tooth = [h for _w, h in v.page.links if h and re.search(r"tooth=36\b", h)]
    v.go(tooth[0].split("#")[0])
    v.see("Tooth 36", "Planned", "Crown")
    # 4. Take a MoMo payment
    v.link("Account")
    v.see("GH₵ 150.00", "owed")
    v.button("Save and show receipt", amount="150", method="mobile_money", reference="")
    v.see("Enter the transaction or reference number")
    v.button("Save and show receipt", amount="150", method="mobile_money", reference="DEMO123")
    v.see("Receipt", "Mobile money", "DEMO123", "Balance now GH₵ 0.00")
    # 5. What insurers owe
    v.link("Claims")
    v.see("Demo Insurance", "GH₵ 200.00", "still owed by payers on sent claims", "0 to 30 days", "Over 90")
    # 6. The owner's page
    v.link("Reports")
    v.see("Paid, Cash GH₵ 200.00", "Paid, Mobile money GH₵ 150.00", "Paid, Card GH₵ 100.00", "Who owes the most Sam Demo GH₵ 150.00")
    v.link("Activity")
    v.see("Who did what", "Clinic Owner payment.record")
    return text


class TestDemoStart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def visitor(self, app):
        client = app.test_client()

        def send(method, path, data):
            r = client.open(path, method=method, data=data)
            return r.status_code, r.headers.get("Location", ""), r.get_data(as_text=True)
        return Visitor(send)

    def test_the_whole_script_works_from_the_first_page(self):
        app, start = D.make_app(self.folder, PHONE)
        walk(self.visitor(app), start)

    def test_a_second_start_is_a_fresh_clinic_and_the_script_works_again(self):
        app, start = D.make_app(self.folder, PHONE)
        walk(self.visitor(app), start)
        app, start = D.make_app(self.folder, PHONE)
        walk(self.visitor(app), start)

    def test_every_made_up_patient_has_the_number_that_was_typed(self):
        D.make_app(self.folder, PHONE)
        from dental_os import db
        conn = db.connect(str(self.folder / "demo.sqlite"))
        self.addCleanup(conn.close)
        self.assertEqual({r["phone"] for r in conn.execute("SELECT phone FROM patients")}, {PHONE})

    def test_the_first_address_works_once_and_nothing_opens_without_it(self):
        app, start = D.make_app(self.folder, PHONE)
        other = app.test_client()
        self.assertIn("/login", other.get("/").headers["Location"])
        self.assertIn("/login", other.get("/demo-start/guess").headers["Location"])
        self.assertEqual(app.test_client().get(start).status_code, 302)
        late = app.test_client()
        late.get(start)
        self.assertIn("/login", late.get("/").headers["Location"])

    def test_it_deletes_only_its_own_last_demo(self):
        (self.folder / "keep.txt").write_text("mine")
        D.remember(self.folder, PHONE)
        D.make_app(self.folder, PHONE)
        self.assertEqual((self.folder / "keep.txt").read_text(), "mine")
        self.assertEqual(D.remembered(self.folder), PHONE)

    def test_a_demo_still_open_elsewhere_is_said_plainly(self):
        (self.folder / "demo.sqlite").write_text("x")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError):
            with self.assertRaises(D.AlreadyOpen):
                D.make_app(self.folder, PHONE)

    def test_a_second_window_stops_before_it_touches_the_first_one(self):
        with D.only_copy(0) as first:
            with self.assertRaises(D.AlreadyOpen):
                D.only_copy(first.getsockname()[1])
            with mock.patch.object(D, "only_copy", side_effect=D.AlreadyOpen), mock.patch.object(D, "run") as run, \
                    mock.patch("builtins.print") as said:
                self.assertEqual(D.main([]), 1)
            run.assert_not_called()
            self.assertIn("already open", said.call_args.args[0])

    def test_the_phone_question(self):
        said = []

        def answers(*lines):
            it = iter(lines)
            return lambda _q: next(it)
        self.assertEqual(D.ask_phone(None, answers("", "12", "024 000 0000", "n", "0240000001", "y"), said.append), "+233240000001")
        self.assertTrue(any("Enter a phone number" in s for s in said))
        self.assertEqual(D.ask_phone(PHONE, answers(""), said.append), PHONE)
        self.assertEqual(D.ask_phone(PHONE, answers("+447700900123", "Y"), said.append), "+447700900123")

    def test_a_broken_settings_file_is_ignored(self):
        for text in ("", "[]", "{", json.dumps({"other": 1})):
            (self.folder / "settings.json").write_text(text)
            self.assertIsNone(D.remembered(self.folder))


if __name__ == "__main__":
    unittest.main()
