"""v0.118: a record of its own for each baby born alive. From the delivery, a clinician makes a patient record for a live-born baby: born on the day of
the delivery, with the sex recorded at birth, the mother's phone, address and language, and the mother (or her own family head) as family head. The
first name is "Baby" until one is given. The baby's immunisations then start from birth. All data here is made up."""
from tests.test_v116 import Svc as DeliverySvc, baby
from tests.test_v117 import SCHEDULE
from dental_os.services import immunise as I, maternity as M, merge, patients as P
from tests.test_v115 import day, iso


class Svc(DeliverySvc):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE patients SET address = '12 Palm Road', language = 'fr', preferred_contact = 'call' WHERE id = 1")
        self.conn.commit()

    def twins(self, at="2026-12-07 23:40"):
        self.book(weeks=38)
        d = self.deliver([baby(sex="female"), baby(sex="male", outcome="stillbirth", apgar1=None, apgar5=None), baby(sex="unknown")], at=at)
        return [r[0] for r in self.conn.execute("SELECT id FROM births WHERE delivery_id = ? ORDER BY baby_order", (d,))]

    def register(self, bid, first="", last="", user="dent"):
        pid = M.register_baby(self.conn, self.clinic, self.user(user), bid, first, last)
        self.conn.commit()
        return pid

    def brefused(self, *a, **kw):
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("patients", "births")}
        with self.assertRaises(M.MaternityError) as cm:
            self.register(*a, **kw)
        self.conn.rollback()
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("patients", "births")}, snap)
        return str(cm.exception)


class Register(Svc):
    def test_the_record_takes_the_birth_and_the_mother(self):
        first, _, third = self.twins()
        pid = self.register(first)
        p = P.get(self.conn, 1, pid)
        mother = P.get(self.conn, 1, 1)
        self.assertEqual((p["first_name"], p["last_name"], p["dob"], p["gender"], p["phone"], p["address"], p["guarantor_id"], p["language"],
                          p["preferred_contact"], p["reminders_ok"], p["offers_ok"]),
                         ("Baby", "Mensah", "2026-12-07", "Female", mother["phone"], "12 Palm Road", 1, "fr", "call", 0, 0))
        self.assertEqual(self.conn.execute("SELECT baby_patient_id FROM births WHERE id = ?", (first,)).fetchone()[0], pid)
        self.assertEqual(self.conn.execute("SELECT object_id FROM audit_log WHERE action = 'maternity.baby_record'").fetchone()[0], first)
        other = self.register(third, " Esi ", " Owusu ")
        p = P.get(self.conn, 1, other)
        self.assertEqual((p["first_name"], p["last_name"], p["gender"]), ("Esi", "Owusu", ""))

    def test_the_mothers_own_family_head_stays_the_head(self):
        self.conn.execute("UPDATE patients SET guarantor_id = 2 WHERE id = 1")
        self.conn.commit()
        first = self.twins()[0]
        self.assertEqual(P.get(self.conn, 1, self.register(first))["guarantor_id"], 2)

    def test_refusals(self):
        first, still, _ = self.twins()
        self.assertIn("born alive", self.brefused(still))
        self.assertIn("was not found", self.brefused(9999))
        self.assertIn("was not found", self.brefused(str(first)))
        self.assertIn("was not found", self.brefused(True))
        self.assertIn("60 characters", self.brefused(first, "x" * 61))
        self.assertIn("60 characters", self.brefused(first, "", "x" * 61))
        with self.assertRaises(M.MaternityError):
            M.register_baby(self.conn, dict(self.other), self.user(), first)
        self.conn.rollback()
        self.register(first, "x" * 60, "y" * 60)
        self.assertIn("already has a record", self.brefused(first))
        self.conn.execute("UPDATE patients SET anonymised_on = '2026-12-08' WHERE id = 1")
        self.conn.commit()
        self.assertIn("anonymised", self.brefused(self.conn.execute("SELECT id FROM births WHERE baby_order = 3").fetchone()[0]))

    def test_the_database_keeps_one_record_per_baby(self):
        first, _, third = self.twins()
        pid = self.register(first)
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE births SET baby_patient_id = ? WHERE id = ?", (pid, third))
        self.conn.rollback()


class AfterBirth(Svc):
    def test_immunisations_start_from_birth_and_the_card_names_the_mother(self):
        I.import_schedule(self.conn, self.clinic, self.user("mgr"), SCHEDULE, save=True)
        first = self.twins(at=iso(-50) + " 08:00")[0]
        pid = self.register(first)
        c = I.card(self.conn, self.clinic, pid, now=day())
        self.assertEqual({(r["vaccine"], r["dose_label"]): r["state"] for r in c["rows"]},
                         {("BCG", "dose 1"): "due", ("Polio", "dose 1"): "due", ("Polio", "dose 2"): "to_come", ("Measles", "dose 1"): "to_come"})
        b = M.birth_of(self.conn, 1, pid)
        self.assertEqual((b["mother_id"], b["delivered_at"], b["weight_g"], b["gestation"]["text"]), (1, iso(-50) + " 08:00", 3200, "30+6"))
        self.assertIsNone(M.birth_of(self.conn, 1, 1))
        self.assertIsNone(M.birth_of(self.conn, 2, pid))

    def test_merge_keeps_the_link_and_refuses_two_babies(self):
        first, _, third = self.twins()
        a = self.register(first)
        b = self.register(third)
        with self.assertRaises(merge.MergeError) as cm:
            merge.merge(self.conn, self.clinic, self.user("mgr")["id"], a, b, confirm=True)
        self.assertIn("Two babies cannot be one person", str(cm.exception))
        self.conn.rollback()
        dup = P.create(self.conn, 1, self.user("mgr")["id"], {"first_name": "Baby", "last_name": "Mensah", "dob": "2026-12-07", "gender": "Female",
                       "phone": "+233200000001", "email": None, "address": None, "guarantor_id": None, "preferred_contact": "whatsapp",
                       "reminders_ok": 0, "offers_ok": 0, "notes": None}, allow_duplicates=True)
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], dup, a, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT baby_patient_id FROM births WHERE id = ?", (first,)).fetchone()[0], dup)


class Pages(Svc):
    def test_make_the_record_from_the_pregnancy_page(self):
        first, still, _ = self.twins()
        dent = self.login("dent")
        page = self.page(dent, "/antenatal/patient/1")
        self.assertIn(f"/antenatal/birth/{first}/record", page)
        self.assertNotIn(f"/antenatal/birth/{still}/record", page)
        r = self.post(dent, f"/antenatal/birth/{first}/record", {"first_name": "<i>Ama</i>", "last_name": ""})
        pid = self.conn.execute("SELECT baby_patient_id FROM births WHERE id = ?", (first,)).fetchone()[0]
        self.assertTrue(r.headers["Location"].endswith(f"/patients/{pid}"))
        page = self.page(dent, "/antenatal/patient/1")
        self.assertIn(f"/patients/{pid}", page)
        self.assertNotIn(f"/antenatal/birth/{first}/record", page)
        card = self.page(dent, f"/immunisations/patient/{pid}")
        self.assertIn("Born here on 2026-12-07 23:40", card)
        self.assertIn("&lt;i&gt;Ama&lt;/i&gt;", card)
        r = self.post(dent, f"/antenatal/birth/{still}/record", {}, follow_redirects=True)
        self.assertIn("Only a baby born alive gets a record of its own.", r.get_data(as_text=True))

    def test_who_is_kept_out(self):
        first = self.twins()[0]
        self.post(self.login("desk"), f"/antenatal/birth/{first}/record", {})
        self.assertIsNone(self.conn.execute("SELECT baby_patient_id FROM births WHERE id = ?", (first,)).fetchone()[0])
        self.assertEqual(self.post(self.login("dent"), "/antenatal/birth/9999/record", {}).status_code, 404)
