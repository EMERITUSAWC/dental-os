"""v0.121: immunisation reminders. From the list of doses due, a clinician puts an "immunisation due" message on the send list for everyone whose
record agrees to care messages. The message names the person and the clinic, never a vaccine. One message per person for the longest-due dose;
it is dropped if that dose is recorded first. All data here is made up."""
from tests.test_v117 import Svc as ImmSvc
from tests.test_v115 import day, iso
from dental_os.services import i18n_ar, i18n_es, i18n_fr, i18n_pt, immunise as I, msgtemplates as MT, outbox


class Svc(ImmSvc):
    def setUp(self):
        super().setUp()
        self.ids = self.sched()
        self.conn.execute("UPDATE patients SET reminders_ok = 1 WHERE id = 1")
        self.set_dob(2, iso(-300))
        self.conn.execute("UPDATE patients SET reminders_ok = 0 WHERE id = 2")
        self.conn.commit()

    def remind(self, user="dent", **kw):
        r = I.queue_reminders(self.conn, self.clinic, self.user(user), now=day(), **kw)
        self.conn.commit()
        return r

    def queued(self):
        return [tuple(r) for r in self.conn.execute("SELECT patient_id, kind, purpose, dedupe_key, due_on, status FROM outbox ORDER BY id")]


class Reminders(Svc):
    def test_queues_with_consent_only_and_once(self):
        self.assertEqual(self.remind(), {"queued": 1, "no_consent": 1, "already": 0})
        self.assertEqual(self.queued(), [(1, "immunisation_due", "care", f"imm:1:{self.ids[('BCG', 'dose 1')]}", iso(0), "queued")])
        self.assertEqual(self.remind(), {"queued": 0, "no_consent": 1, "already": 1})
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'immunise.remind' ORDER BY id DESC").fetchone()[0], "0 queued")

    def test_the_longest_due_dose_is_the_key_and_the_next_one_follows(self):
        self.remind()
        self.give(self.ids[("BCG", "dose 1")])
        self.assertEqual(outbox.refresh(self.conn, self.clinic), 1)
        self.assertEqual(self.conn.execute("SELECT status, skip_reason FROM outbox").fetchone()[:], ("skipped", "Already handled"))
        self.remind()
        self.assertEqual(self.queued()[-1][3], f"imm:1:{self.ids[('Polio', 'dose 1')]}")

    def test_same_age_doses_pick_the_lowest_id(self):
        extra = I.save_dose(self.conn, self.clinic, self.user("mgr"), None, "Hep B", "birth dose", 0)
        self.conn.commit()
        self.remind()
        self.assertEqual(self.queued()[0][3], f"imm:1:{min(self.ids[('BCG', 'dose 1')], extra)}")

    def test_still_due_reads_only_its_own_keys(self):
        bcg = self.ids[("BCG", "dose 1")]
        self.assertTrue(I.still_due(self.conn, self.clinic, 1, f"imm:1:{bcg}", now=day()))
        for key in (f"imm:2:{bcg}", f"imm:1:{self.ids[('Measles', 'dose 1')]}", "imm:1", f"regrev:1:{bcg}", f"imm:1:x{bcg}", "", None, f"imm:1:{bcg}:9"):
            self.assertFalse(I.still_due(self.conn, self.clinic, 1, key, now=day()), key)
        I.save_dose(self.conn, self.clinic, self.user("mgr"), bcg, "BCG", "dose 1", 0, active=False)
        self.assertFalse(I.still_due(self.conn, self.clinic, 1, f"imm:1:{bcg}", now=day()))

    def test_withdrawn_consent_and_front_desk(self):
        self.remind()
        self.conn.execute("UPDATE patients SET reminders_ok = 0 WHERE id = 1")
        self.conn.commit()
        outbox.refresh(self.conn, self.clinic)
        self.assertEqual(self.queued()[0][5], "skipped")
        with self.assertRaises(I.ImmuniseError):
            I.queue_reminders(self.conn, self.clinic, self.user("desk"), now=day())

    def test_archived_records_get_no_message(self):
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 1")
        self.conn.commit()
        self.assertEqual(self.remind(), {"queued": 0, "no_consent": 2, "already": 0})

    def test_the_message_names_no_vaccine_in_any_language(self):
        self.remind()
        o = self.conn.execute("SELECT * FROM outbox").fetchone()
        _p, text = outbox.text_for(self.conn, self.clinic, o)
        self.assertIn("An immunisation is due for Ama.", text)
        for word in ("BCG", "Polio", "Measles", "dose"):
            self.assertNotIn(word, text)
        for mod in (i18n_fr, i18n_es, i18n_pt, i18n_ar):
            msg = [v for k, v in vars(mod).items() if isinstance(v, dict) and "immunisation_due" in v]
            self.assertTrue(msg, mod.__name__)
            self.assertIn("{first_name}", msg[0]["immunisation_due"])
            self.assertIn("{clinic}", msg[0]["immunisation_due"])
        self.assertIn("immunisation_due", MT.KINDS)
        self.assertIn("immunisation_due", outbox.KINDS)

    def test_the_due_list_carries_the_first_dose(self):
        rows = I.due_list(self.conn, self.clinic, now=day())["rows"]
        self.assertEqual({r["patient_id"]: r["first_dose_id"] for r in rows}, {2: self.ids[("BCG", "dose 1")], 1: self.ids[("BCG", "dose 1")]})


class Pages(Svc):
    def test_remind_from_the_page(self):
        from dental_os.services.timeutil import now_local
        import datetime
        self.set_dob(1, (now_local(self.clinic["timezone"]).date() - datetime.timedelta(days=50)).isoformat())
        dent = self.login("dent")
        self.assertIn("/immunisations/remind", self.page(dent, "/immunisations"))
        r = self.post(dent, "/immunisations/remind", {"years": "5"}, follow_redirects=True)
        self.assertIn("Messages added to the send list.", r.get_data(as_text=True))
        self.assertEqual(len(self.queued()), 1)
        r = self.post(dent, "/immunisations/remind", {"years": "5"}, follow_redirects=True)
        self.assertIn("Nobody new to message", r.get_data(as_text=True))
        self.assertNotEqual(self.post(self.login("desk"), "/immunisations/remind", {}).status_code, 200)
        self.assertEqual(len(self.queued()), 1)
