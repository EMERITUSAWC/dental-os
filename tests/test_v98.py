"""v0.98: letters for specialty referrals. A referral letter to the clinic and a letter back to the referrer once the person was seen,
each started from a draft filled from the record, changed by the clinician and kept with the person's letters. Names are made up."""
from tests.test_v96 import Svc as Base96, NOW, day
from dental_os.services import privacy, specialty as S


class Svc(Base96):
    def write(self, rid, kind, body=None, who="dent", provider=None):
        text = body if body is not None else S.draft_letter(self.conn, self.clinic, rid, kind)["body"]
        return S.save_letter(self.conn, self.clinic, self.user(who), rid, kind, text, provider)

    def letter(self, lid):
        return self.conn.execute("SELECT * FROM letters WHERE id = ?", (lid,)).fetchone()


class Letters(Svc):
    def test_the_referral_letter_starts_from_the_record_and_is_kept(self):
        rid = self.refer(priority="urgent")
        d = S.draft_letter(self.conn, self.clinic, rid, "referral")
        self.assertEqual((d["title"], d["addressee"]), ("Referral to Eye clinic", "Eye clinic"))
        for part in ("Ama Mensah, born 1990-05-01", "referred to the Eye clinic on 2026-12-08 as urgent", "Blurred vision for a month", "Asst"):
            self.assertIn(part, d["body"])
        lid = self.write(rid, "referral", d["body"].replace("Relevant history and findings: ", "Relevant history and findings: none known"), provider=1)
        l = self.letter(lid)
        self.assertEqual((l["patient_id"], l["title"], l["provider_id"]), (1, "Referral to Eye clinic", 1))
        self.assertIn("none known", l["body"])
        self.assertEqual(self.row(rid)["referral_letter_id"], lid)
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'specialty.letter'").fetchone()[0], "referral")
        self.refused("letters", self.write, rid, "referral", "A second referral letter for the same referral.")

    def test_the_letter_back_waits_for_the_outcome(self):
        rid, _ = self.booked()
        self.refused("letters", S.draft_letter, self.conn, self.clinic, rid, "outcome")
        rid, _ = self.seen(pid=2, sc=self.ent)
        S.record_outcome(self.conn, self.clinic, self.user(), rid, "follow_up", now=day(6))
        d = S.draft_letter(self.conn, self.clinic, rid, "outcome")
        self.assertEqual((d["title"], d["addressee"]), ("ENT clinic: outcome", "Asst"))
        for part in ("Dear Asst", "Kofi Young, born 2016-05-01", "seen in the ENT clinic on 2026-12-13", "Outcome: Follow-up in this clinic."):
            self.assertIn(part, d["body"])
        with self.assertRaises(S.SpecialtyError) as cm:
            S.draft_letter(self.conn, self.clinic, rid, "thanks")
        self.assertEqual(str(cm.exception), "Pick which letter to write.")
        lid = self.write(rid, "outcome")
        self.assertEqual(self.row(rid)["outcome_letter_id"], lid)
        self.refused("letters", self.write, rid, "outcome")

    def test_bad_letters_are_refused(self):
        rid = self.refer()
        for kind, body in (("thanks", "Long enough to be a letter, surely."), ("referral", "Too short"), ("referral", None), ("referral", "x" * 8001)):
            self.refused("letters", self.write, rid, kind, body if body is not None else "")
        self.refused("letters", self.write, rid, "referral", "Long enough to be a letter, surely.", who="desk")
        self.refused("letters", S.save_letter, self.conn, self.clinic, self.user(), rid, "referral", "Long enough to be a letter, surely.", 2)   # another clinic's dentist
        declined = self.refer(sc=self.ent)
        S.decline(self.conn, self.clinic, self.user(), declined, "not_needed", now=NOW)
        self.refused("letters", S.draft_letter, self.conn, self.clinic, declined, "referral")
        self.refused("letters", S.draft_letter, self.conn, self.other, rid, "referral")

    def test_anonymising_clears_the_letters(self):
        rid = self.refer(pid=2)
        lid = self.write(rid, "referral")
        S.cancel(self.conn, self.clinic, self.user(), rid, "no_longer_needed", now=NOW)
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 2, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.assertEqual((self.letter(lid)["body"], self.letter(lid)["addressee"]), ("[removed]", None))


class Pages(Svc):
    def test_write_and_print_through_the_pages(self):
        dent = self.login("dent")
        rid = self.refer()
        self.conn.commit()
        page = self.page(dent, "/specialty/patient/1")
        self.assertIn("Write the referral letter", page)
        self.assertNotIn("Write the letter back", page)
        form = self.page(dent, f"/specialty/{rid}/letter/referral")
        self.assertIn("Blurred vision for a month", form)
        r = self.post(dent, f"/specialty/{rid}/letter/referral", {"body": "Dear colleague, please see Ama about <b>her eyes</b>.", "provider_id": "1"})
        lid = self.db().execute("SELECT referral_letter_id FROM clinic_referrals").fetchone()[0]
        self.assertIn(f"/letters/{lid}", r.headers["Location"])
        printed = self.page(dent, f"/letters/{lid}")
        self.assertIn("&lt;b&gt;her eyes&lt;/b&gt;", printed)
        self.assertIn("Referral letter", self.page(dent, "/specialty/patient/1"))
        r = dent.get(f"/specialty/{rid}/letter/referral")
        self.assertEqual(r.status_code, 302)                                             # written already: back to the person's page
        self.assertEqual(dent.get(f"/specialty/{rid}/letter/nonsense").status_code, 302)
        self.assertEqual(self.login("desk").get(f"/specialty/{rid}/letter/referral").status_code, 403)
        self.assertEqual(self.login("mgr2").get(f"/specialty/{rid}/letter/referral").status_code, 404)
        self.post(dent, f"/specialty/{rid}/letter/outcome", {"body": "Not seen yet, so this must be refused by the page."})
        self.assertIsNone(self.db().execute("SELECT outcome_letter_id FROM clinic_referrals").fetchone()[0])


class Tightened98(Svc):
    """0.102: the shortest letter that is kept."""

    def test_a_letter_of_exactly_twenty_characters_is_kept(self):
        rid = self.refer()
        self.refused("letters", self.write, rid, "referral", "x" * 19)
        lid = self.write(rid, "referral", "x" * 20)
        self.assertEqual(self.letter(lid)["body"], "x" * 20)
