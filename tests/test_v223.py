"""v0.223: transfer requests between wards. A clinician asks for a person to go to another ward with a reason from a list; the receiving
ward moves them into one of its free beds (the ordinary bed move), declines with a reason from a list, or the asker cancels. One open
request per person, and it closes when the visit ends. Nothing typed is kept. All data here is made up."""
import datetime

from tests.test_v81 import Service, NOW
from dental_os.services import bedclean as BCL, transfers as TR, visits as V, wards as W


def _ready(self):
    Service.setUp(self)
    self.wa, self.wb = self.ward("Ward A"), self.ward("Ward B", "intensive_care")
    self.a1, self.a2 = self.bed(self.wa, "A1"), self.bed(self.wa, "A2")
    self.b1 = self.bed(self.wb, "B1")
    self.conn.commit()


class Transfers(Service):
    setUp = _ready

    def user(self, name):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def ask(self, vid, ward=None, reason="step_up", user="dent", now=NOW):
        tid = TR.request(self.conn, self.clinic, self.user(user), vid, ward or self.wb, reason, now=now)
        self.conn.commit()
        return tid

    def no(self, fn, *a, **kw):
        self.conn.commit()
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM ward_transfers ORDER BY id")]
        stays = self.count("bed_stays")
        with self.assertRaises(TR.TransferError) as cm:
            fn(self.conn, self.clinic, *a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM ward_transfers ORDER BY id")], snap)
        self.assertEqual(self.count("bed_stays"), stays)
        return str(cm.exception)

    def test_ask_and_move(self):
        vid = self.stay()
        self.assign(vid, self.a1)
        tid = self.ask(vid)
        row = TR.get(self.conn, 1, tid)
        self.assertEqual((row["status"], row["from_ward_id"], row["to_ward_id"], row["reason"], row["patient_id"]), ("requested", self.wa, self.wb, "step_up", 1))
        waiting = TR.waiting(self.conn, self.clinic, now=NOW + datetime.timedelta(minutes=42))
        self.assertEqual([(w["id"], w["from_ward"], w["to_ward"], w["waiting_min"], w["name"]) for w in waiting],
                         [(tid, "Ward A", "Ward B", 42, "Ama Mensah")])
        later = NOW + datetime.timedelta(minutes=30)
        TR.accept(self.conn, self.clinic, self.user("asst"), tid, self.b1, now=later)
        self.conn.commit()
        row = TR.get(self.conn, 1, tid)
        self.assertEqual((row["status"], row["bed_id"], row["closed_at"]), ("done", self.b1, "2026-12-08 10:30"))
        self.assertEqual(W.current(self.conn, 1, vid)["bed_id"], self.b1)
        self.assertEqual([s["bed_id"] for s in self.stays(vid)], [self.a1, self.b1])
        self.assertEqual(TR.waiting(self.conn, self.clinic, now=later), [])
        acts = [(r[0], r[1]) for r in self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'transfer.%' ORDER BY id")]
        self.assertEqual(acts, [("transfer.request", "step_up"), ("transfer.accept", "step_up")])

    def test_a_person_waiting_for_a_bed_can_be_sent_to_a_ward(self):
        vid = self.stay()
        tid = self.ask(vid, ward=self.wa, reason="specialty")
        self.assertIsNone(TR.get(self.conn, 1, tid)["from_ward_id"])
        TR.accept(self.conn, self.clinic, self.user("dent"), tid, self.a2, now=NOW)
        self.assertEqual(W.current(self.conn, 1, vid)["bed_id"], self.a2)

    def test_asking_is_checked(self):
        vid = self.stay()
        self.assign(vid, self.a1)
        out = self.stay(pid=2, kind="outpatient")
        dent = self.user("dent")
        self.assertIn("Only clinical staff", self.no(TR.request, self.user("desk"), vid, self.wb, "step_up"))
        self.assertIn("Only clinical staff", self.no(TR.request, None, vid, self.wb, "step_up"))
        for bad in (None, True, 99999, "1"):
            self.assertIn("visit was not found", self.no(TR.request, dent, bad, self.wb, "step_up"))
        self.assertIn("Only a person who is here", self.no(TR.request, dent, out, self.wb, "step_up"))
        for bad in (None, True, 99999):
            self.assertIn("ward that is in use", self.no(TR.request, dent, vid, bad, "step_up"))
        self.assertIn("on that ward already", self.no(TR.request, dent, vid, self.wa, "step_up"))
        for bad in ("", None, "promotion"):
            self.assertIn("reason for the transfer", self.no(TR.request, dent, vid, self.wb, bad))
        other_ward = W.add_ward(self.conn, self.other, 5, "Their Ward", "general")
        self.conn.commit()
        self.assertIn("ward that is in use", self.no(TR.request, dent, vid, other_ward, "step_up"))
        W.set_ward_active(self.conn, self.clinic, 1, self.wb, False, now=NOW)
        self.conn.commit()
        self.assertIn("ward that is in use", self.no(TR.request, dent, vid, self.wb, "step_up"))
        W.set_ward_active(self.conn, self.clinic, 1, self.wb, True, now=NOW)
        self.conn.commit()
        self.ask(vid)
        self.assertIn("already has a transfer waiting", self.no(TR.request, dent, vid, self.wb, "isolation"))
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW)
        self.conn.commit()
        self.assertIn("Only a person who is here", self.no(TR.request, dent, vid, self.wb, "step_up"))

    def test_accepting_is_checked(self):
        vid = self.stay()
        self.assign(vid, self.a1)
        tid = self.ask(vid)
        dent = self.user("dent")
        self.assertIn("Only clinical staff", self.no(TR.accept, self.user("desk"), tid, self.b1, now=NOW))
        for bad in (None, True, 99999):
            self.assertIn("transfer was not found", self.no(TR.accept, dent, bad, self.b1, now=NOW))
        for bad in (None, True, 99999, self.a2):                                                         # a bed on another ward
            self.assertIn("free bed on the ward", self.no(TR.accept, dent, tid, bad, now=NOW))
        other = self.stay(pid=2)
        self.assign(other, self.b1)
        self.assertIn("taken", self.no(TR.accept, dent, tid, self.b1, now=NOW))                           # the ward's own refusal
        with self.assertRaises(TR.TransferError):
            TR.accept(self.conn, self.other, dent, tid, self.b1, now=NOW)                                # another clinic cannot see it
        self.conn.rollback()
        self.assertEqual(TR.get(self.conn, 1, tid)["status"], "requested")

    def test_a_bed_waiting_to_be_cleaned_is_refused(self):
        BCL.set_on(self.conn, self.clinic, self.user("mgr"), True, now=NOW)
        x = self.stay(pid=2)
        self.assign(x, self.b1)
        W.release(self.conn, self.clinic, 1, x, now=NOW)
        vid = self.stay()
        self.assign(vid, self.a1)
        tid = self.ask(vid)
        self.assertIn("waiting to be cleaned", self.no(TR.accept, self.user("dent"), tid, self.b1, now=NOW))

    def test_decline_and_cancel(self):
        vid = self.stay()
        self.assign(vid, self.a1)
        tid = self.ask(vid)
        dent = self.user("dent")
        for bad in ("", None, "busy"):
            self.assertIn("why the transfer is declined", self.no(TR.decline, dent, tid, bad, now=NOW))
        self.assertIn("Only clinical staff", self.no(TR.decline, self.user("desk"), tid, "no_bed", now=NOW))
        self.assertIsNone(TR.get(self.conn, 2, tid))                                                     # another clinic cannot see it
        for fn, args in ((TR.decline, ("no_bed",)), (TR.cancel, ())):
            with self.assertRaises(TR.TransferError) as cm:
                fn(self.conn, self.other, dent, tid, *args, now=NOW)
            self.assertIn("not found", str(cm.exception))
            self.conn.rollback()
        self.assertEqual(TR.get(self.conn, 1, tid)["status"], "requested")
        TR.decline(self.conn, self.clinic, dent, tid, "no_bed", now=NOW + datetime.timedelta(minutes=5))
        self.conn.commit()
        row = TR.get(self.conn, 1, tid)
        self.assertEqual((row["status"], row["decline_reason"], row["closed_by"]), ("declined", "no_bed", dent["id"]))
        for fn, args in ((TR.decline, ("no_bed",)), (TR.cancel, ()), (TR.accept, (self.b1,))):
            self.assertIn("already closed", self.no(fn, dent, tid, *args, now=NOW))
        tid2 = self.ask(vid, reason="isolation")                                                         # a new one can be asked now
        self.assertIn("Only clinical staff", self.no(TR.cancel, self.user("desk"), tid2, now=NOW))
        TR.cancel(self.conn, self.clinic, dent, tid2, now=NOW - datetime.timedelta(hours=1))           # never closed before it was asked
        self.conn.commit()
        row = TR.get(self.conn, 1, tid2)
        self.assertEqual((row["status"], row["closed_at"]), ("cancelled", row["requested_at"]))
        acts = [(r[0], r[1]) for r in self.conn.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'transfer.%' ORDER BY id")]
        self.assertEqual(acts, [("transfer.request", "step_up"), ("transfer.decline", "no_bed"), ("transfer.request", "isolation"),
                                ("transfer.cancel", None)])

    def test_the_visit_ending_closes_a_waiting_request(self):
        vid = self.stay()
        self.assign(vid, self.a1)
        tid = self.ask(vid)
        ed = self.stay(pid=2, kind="emergency")
        self.assign(ed, self.a2)
        tid2 = self.ask(ed)
        V.finish(self.conn, self.clinic, 1, vid, "home", now=NOW)
        V.admit_from_emergency(self.conn, self.clinic, 1, ed, now=NOW)
        self.conn.commit()
        for t in (tid, tid2):
            row = TR.get(self.conn, 1, t)
            self.assertEqual((row["status"], row["closed_by"], row["closed_at"]), ("cancelled", None, "2026-12-08 10:00"))
        self.assertEqual(TR.waiting(self.conn, self.clinic, now=NOW), [])

    def test_the_database_keeps_one_open_request_per_person(self):
        vid = self.stay()
        self.ask(vid)
        with self.assertRaises(Exception):
            self.conn.execute("""INSERT INTO ward_transfers(clinic_id, visit_id, patient_id, to_ward_id, reason, requested_by, requested_at)
                                 VALUES (1, ?, 1, ?, 'other', 1, '2026-12-08 10:00')""", (vid, self.wa))
        self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE ward_transfers SET status = 'declined', closed_at = '2026-12-08 11:00'")   # declined needs a reason
        self.conn.rollback()

    def test_for_visit(self):
        vid = self.stay()
        self.assign(vid, self.a1)
        tid = self.ask(vid)
        TR.cancel(self.conn, self.clinic, self.user("dent"), tid, now=NOW)
        self.ask(vid, reason="other")
        self.assertEqual([(r["status"], r["to_ward"], r["from_ward"]) for r in TR.for_visit(self.conn, 1, vid)],
                         [("cancelled", "Ward B", "Ward A"), ("requested", "Ward B", "Ward A")])


class Pages(Service):
    setUp = _ready

    def test_the_board(self):
        dent, desk = self.login("dent"), self.login("desk")
        vid = self.stay()
        self.assign(vid, self.a1)
        self.conn.commit()
        page = self.page(dent, "/wards")
        self.assertIn("Ask for a transfer", page)
        self.assertEqual(self.post(desk, "/wards/transfers", {"visit_id": vid, "ward_id": self.wb, "reason": "step_up"}).status_code, 403)
        r = self.post(dent, "/wards/transfers", {"visit_id": vid, "ward_id": self.wb, "reason": "nonsense"}, follow_redirects=True)
        self.assertIn("Pick a reason for the transfer from the list.", r.get_data(as_text=True))
        r = self.post(dent, "/wards/transfers", {"visit_id": str(vid), "ward_id": str(self.wb), "reason": "step_up"}, follow_redirects=True)
        page = r.get_data(as_text=True)
        self.assertIn("The transfer is asked for.", page)
        self.assertIn("Transfer requests (1)", page)
        self.assertIn("Transfer asked for", page)
        tid = self.conn.execute("SELECT id FROM ward_transfers").fetchone()[0]
        self.assertIn(f"/wards/transfers/{tid}/accept", page)
        r = self.post(dent, f"/wards/transfers/{tid}/accept", {"bed_id": str(self.b1)}, follow_redirects=True)
        self.assertIn("The person is moved.", r.get_data(as_text=True))
        self.assertEqual(W.current(self.conn, 1, vid)["bed_id"], self.b1)
        self.ask = Transfers.ask.__get__(self)
        self.user = Transfers.user.__get__(self)
        tid = self.ask(vid, ward=self.wa)
        r = self.post(dent, f"/wards/transfers/{tid}/decline", {"reason": "staffing"}, follow_redirects=True)
        self.assertIn("The transfer is declined.", r.get_data(as_text=True))
        tid = self.ask(vid, ward=self.wa)
        r = self.post(dent, f"/wards/transfers/{tid}/cancel", follow_redirects=True)
        self.assertIn("The transfer is cancelled.", r.get_data(as_text=True))
        self.conn.execute("UPDATE users SET language = 'fr' WHERE username = 'dent'")
        self.conn.commit()
        self.assertIn("Demander un transfert", self.page(self.login("dent"), "/wards"))
