"""v0.116: the delivery and birth record. The delivery of the pregnancy that is going on is recorded with its time, how the baby was born, blood loss,
the perineum, an attendant and a note, and each baby with sex, whether born alive, weight, Apgar scores and whether help to breathe was needed. Recording
it ends the pregnancy. Marks: blood loss 500 ml or more (WHO), weight under 2500 g (WHO), five-minute Apgar below 7. A report gives the figures."""
import datetime

from tests.test_v115 import Svc as AncSvc, TODAY, day, iso
from dental_os.services import maternity as M, privacy

BABY = {"sex": "female", "outcome": "live", "weight_g": 3200, "apgar1": 8, "apgar5": 9, "resuscitated": False}


def baby(**over):
    b = dict(BABY)
    b.update(over)
    return b


class Svc(AncSvc):
    def deliver(self, babies=None, mode="vaginal", loss=300, at=None, pid=1, now=0, **kw):
        d = M.record_delivery(self.conn, self.clinic, self.user(), pid, mode, loss, [baby()] if babies is None else babies, delivered_at=at, now=day(now), **kw)
        self.conn.commit()
        return d

    def drefused(self, *a, **kw):
        snap = {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("pregnancies", "deliveries", "births")}
        with self.assertRaises(M.MaternityError) as cm:
            self.deliver(*a, **kw)
        self.conn.rollback()
        self.assertEqual({t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("pregnancies", "deliveries", "births")}, snap)
        return str(cm.exception)


class Recording(Svc):
    def test_a_delivery_is_stored_with_its_babies_and_ends_the_pregnancy(self):
        g = self.book(weeks=39)
        d = self.deliver([baby(), baby(sex="male", weight_g=2400, apgar1=6, apgar5=8, resuscitated=True)], mode="caesarean_emergency", loss=650,
                         at="2026-12-08 06:30", perineum="intact", attendant_id=1, note="Twins, well.")
        r = self.conn.execute("SELECT * FROM deliveries WHERE id = ?", (d,)).fetchone()
        self.assertEqual((r["pregnancy_id"], r["delivered_at"], r["gestation_days"], r["mode"], r["blood_loss_ml"], r["perineum"], r["attendant_provider_id"], r["note"]),
                         (g, "2026-12-08 06:30", 273, "caesarean_emergency", 650, "intact", 1, "Twins, well."))
        bs = [tuple(x) for x in self.conn.execute("SELECT baby_order, sex, outcome, weight_g, apgar1, apgar5, resuscitated FROM births ORDER BY baby_order")]
        self.assertEqual(bs, [(1, "female", "live", 3200, 8, 9, 0), (2, "male", "live", 2400, 6, 8, 1)])
        p = M.get(self.conn, 1, g)
        self.assertEqual((p["status"], p["outcome"], p["ended_on"]), ("ended", "live_birth", "2026-12-08"))
        self.assertEqual(self.conn.execute("SELECT detail FROM audit_log WHERE action = 'maternity.delivery'").fetchone()[0], "caesarean_emergency:2")

    def test_only_stillbirths_end_it_as_a_stillbirth(self):
        g = self.book(weeks=30)
        self.deliver([baby(outcome="stillbirth", apgar1=None, apgar5=None, weight_g=1200)])
        self.assertEqual(M.get(self.conn, 1, g)["outcome"], "stillbirth")

    def test_one_live_baby_makes_it_a_live_birth(self):
        g = self.book(weeks=36)
        self.deliver([baby(outcome="stillbirth", apgar1=None, apgar5=None), baby()])
        self.assertEqual(M.get(self.conn, 1, g)["outcome"], "live_birth")

    def test_a_delivery_typed_in_later_ends_the_pregnancy_on_its_own_day(self):
        g = self.book(weeks=39)
        self.deliver(at="2026-12-06 22:15")
        self.assertEqual(M.get(self.conn, 1, g)["ended_on"], "2026-12-06")

    def test_without_a_time_it_is_now(self):
        self.book(weeks=39)
        d = self.deliver()
        self.assertEqual(self.conn.execute("SELECT delivered_at FROM deliveries WHERE id = ?", (d,)).fetchone()[0], "2026-12-08 10:00")

    def test_bad_deliveries_are_refused(self):
        self.assertEqual(self.drefused(), "This person has no pregnancy that is going on. Book it first.")
        self.book(weeks=39)
        self.assertEqual(self.drefused(at="2026-12-08 10:01"), "The time cannot be in the future.")
        self.assertEqual(self.drefused(at="8 Dec 10am"), "Give the time as 2026-12-31 14:30.")
        self.assertEqual(self.drefused(at=iso(-39 * 7 + 139) + " 10:00"), "Before 20 weeks, end the pregnancy as a miscarriage instead.")
        self.assertEqual(self.drefused(mode="water"), "Pick how the baby was born, from the list.")
        self.assertEqual(self.drefused(loss=-1), "Give the blood loss as a whole number of millilitres from 0 to 10000.")
        self.assertEqual(self.drefused(loss=10001), "Give the blood loss as a whole number of millilitres from 0 to 10000.")
        self.assertEqual(self.drefused(perineum="torn"), "Pick the state of the perineum, from the list.")
        self.assertEqual(self.drefused(mode="caesarean_planned", perineum="second"), "A caesarean birth leaves the perineum intact.")
        self.assertEqual(self.drefused(attendant_id=2), "That attendant was not found in this clinic.")
        self.assertEqual(self.drefused(babies=[]), "Give between one and six babies.")
        self.assertEqual(self.drefused(babies=[baby()] * 7), "Give between one and six babies.")
        self.assertEqual(self.drefused(note="x" * 501), "Keep the note to 500 characters or fewer.")
        self.deliver(at=iso(-39 * 7 + 140) + " 10:00", loss=10000)                  # 20+0 and 10000 ml are allowed

    def test_bad_babies_are_refused(self):
        self.book(weeks=39)
        for b, msg in ((baby(sex="other"), "Pick the baby's sex, from the list."),
                       (baby(outcome="died"), "Say whether the baby was born alive."),
                       (baby(weight_g=299), "Give the baby's weight as a whole number of grams from 300 to 7000."),
                       (baby(weight_g=7001), "Give the baby's weight as a whole number of grams from 300 to 7000."),
                       (baby(apgar1=None), "Give both Apgar scores, at one and five minutes, as whole numbers from 0 to 10."),
                       (baby(apgar5=11), "Give both Apgar scores, at one and five minutes, as whole numbers from 0 to 10."),
                       (baby(outcome="stillbirth", apgar1=None, apgar5=0), "A stillborn baby has no Apgar score."),
                       (baby(resuscitated="yes"), "Say whether the baby needed help to breathe."),
                       ("baby", "Give the details of each baby.")):
            with self.subTest(b=b):
                self.assertEqual(self.drefused(babies=[b]), msg)
        self.deliver([baby(weight_g=300, apgar1=0, apgar5=0), baby(weight_g=7000, apgar1=10, apgar5=10)])

    def test_a_male_record_is_refused(self):
        self.book(weeks=39)
        self.conn.execute("UPDATE patients SET gender = 'Male' WHERE id = 1")
        self.conn.commit()
        self.assertEqual(self.drefused(), "This record is marked as male. Correct the record first if that is wrong.")


class Marks(Svc):
    def flags(self, loss=300, **b):
        return M.delivery_flags({"blood_loss_ml": loss}, [baby(**b)])

    def test_the_marks_and_their_edges(self):
        self.assertEqual(self.flags(), [])
        self.assertEqual(self.flags(loss=499), [])
        self.assertEqual(self.flags(loss=500), ["pph"])
        self.assertEqual(self.flags(weight_g=2500), [])
        self.assertEqual(self.flags(weight_g=2499), ["low_weight"])
        self.assertEqual(self.flags(apgar5=7), [])
        self.assertEqual(self.flags(apgar5=6), ["low_apgar"])
        self.assertEqual(self.flags(outcome="stillbirth", apgar1=None, apgar5=None), ["stillbirth"])

    def test_the_pregnancy_page_shows_the_delivery(self):
        g = self.book(weeks=39)
        self.deliver(loss=800)
        past = M.for_patient(self.conn, self.clinic, 1, now=day())["past"][0]
        self.assertEqual((past["id"], past["delivery"]["flags"], past["delivery"]["gestation"]["text"], len(past["delivery"]["babies"])), (g, ["pph"], "39+0", 1))


class Report(Svc):
    def test_the_births_report(self):
        self.conn.execute("UPDATE patients SET gender = 'Female' WHERE id = 2")
        self.conn.commit()
        self.book(weeks=39)
        self.deliver([baby(weight_g=2000, apgar5=6), baby()], mode="caesarean_planned", loss=900)
        self.book(weeks=40, pid=2)
        self.deliver([baby(outcome="stillbirth", apgar1=None, apgar5=None)], pid=2, loss=200, at=iso(-40) + " 10:00")      # earlier than the range
        r = M.births_report(self.conn, self.clinic, iso(-1), iso(0))
        self.assertEqual((r["deliveries"], r["babies"], r["live"], r["stillbirths"], r["caesareans"], r["caesarean_pct"], r["pph"], r["low_weight"],
                          r["low_weight_pct"], r["low_apgar"], r["low_apgar_pct"]), (1, 2, 2, 0, 1, 100.0, 1, 1, 50.0, 1, 50.0))
        r = M.births_report(self.conn, self.clinic, iso(-60), iso(0))
        self.assertEqual((r["deliveries"], r["babies"], r["stillbirths"], r["by_mode"]["caesarean_planned"], r["by_mode"]["vaginal"]), (2, 3, 1, 1, 1))
        self.assertEqual((r["low_apgar"], r["low_apgar_pct"], r["low_weight_pct"]), (1, 50.0, 33.3))        # Apgar shares are of babies born alive
        self.assertEqual(M.births_report(self.conn, self.clinic, iso(-40), iso(-40))["deliveries"], 1)          # both days are included
        empty = M.births_report(self.conn, self.other, iso(-60), iso(0))
        self.assertEqual((empty["deliveries"], empty["caesarean_pct"]), (0, None))
        with self.assertRaises(M.MaternityError):
            M.births_report(self.conn, self.clinic, iso(0), iso(-1))


class DatabaseAndPrivacy(Svc):
    def test_the_database_refuses_bad_rows(self):
        g = self.book(weeks=39)
        self.deliver()
        d = self.conn.execute("SELECT id FROM deliveries").fetchone()[0]
        for sql, args in (("INSERT INTO deliveries(clinic_id, patient_id, pregnancy_id, delivered_at, gestation_days, mode, blood_loss_ml) VALUES (1,1,?,'x',273,'vaginal',0)", (g,)),
                          ("INSERT INTO births(clinic_id, patient_id, delivery_id, baby_order, sex, outcome, weight_g, apgar1, apgar5) VALUES (1,1,?,1,'male','live',3000,8,9)", (d,)),
                          ("INSERT INTO births(clinic_id, patient_id, delivery_id, baby_order, sex, outcome, weight_g) VALUES (1,1,?,2,'male','live',3000)", (d,)),
                          ("INSERT INTO births(clinic_id, patient_id, delivery_id, baby_order, sex, outcome, weight_g, apgar1, apgar5) VALUES (1,1,?,2,'male','stillbirth',3000,0,0)", (d,)),
                          ("UPDATE deliveries SET mode = 'caesarean_planned', perineum = 'third'", ())):
            with self.subTest(sql=sql[:60]):
                with self.assertRaises(Exception):
                    self.conn.execute(sql, args)
                self.conn.rollback()

    def test_privacy(self):
        for t in ("deliveries", "births"):
            self.assertIn(t, privacy.DIRECT)
        self.book(weeks=39)
        self.deliver(note="Husband Kofi present.")
        d = privacy.record_data(self.conn, 1, 1)
        self.assertEqual((len(d["deliveries"]), len(d["births"])), (1, 1))


class Pages(Svc):
    def test_record_a_delivery_from_the_page_and_see_the_report(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        g = M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=(today - datetime.timedelta(days=273)).isoformat())
        self.conn.commit()
        dent = self.login("dent")
        page = self.page(dent, "/antenatal/patient/1")
        self.assertIn("Record the delivery", page)
        self.post(dent, "/antenatal/patient/1/delivery", {"delivered_at": "", "mode": "vaginal", "blood_loss": "550", "perineum": "second", "attendant_id": "",
                                                          "b1_sex": "male", "b1_outcome": "live", "b1_weight": "2350", "b1_apgar1": "5", "b1_apgar5": "6",
                                                          "b1_resus": "1", "b2_weight": "", "b3_weight": "", "note": ""})
        self.assertEqual(M.get(self.conn, 1, g)["outcome"], "live_birth")
        page = self.page(dent, "/antenatal/patient/1")
        for word in ("Second-degree tear", "500 ml or more", "Low birth weight", "Below 7 at 5 minutes", "Needed help to breathe"):
            self.assertIn(word, page)
        report = self.page(dent, "/antenatal/births")
        self.assertIn("Births report", report)
        self.assertIn("/antenatal/births", self.page(dent, "/antenatal"))

    def test_a_bad_delivery_shows_the_reason(self):
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        M.book(self.conn, self.clinic, self.user(), 1, 1, 0, lmp=(today - datetime.timedelta(days=273)).isoformat())
        self.conn.commit()
        r = self.post(self.login("dent"), "/antenatal/patient/1/delivery", {"mode": "vaginal", "blood_loss": "300", "b1_sex": "male", "b1_outcome": "live",
                                                                           "b1_weight": "3000", "b1_apgar1": "", "b1_apgar5": ""}, follow_redirects=True)
        self.assertIn("Give both Apgar scores, at one and five minutes, as whole numbers from 0 to 10.", r.get_data(as_text=True))
        self.assertEqual(self.count("deliveries"), 0)
