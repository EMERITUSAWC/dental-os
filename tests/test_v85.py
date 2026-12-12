"""v0.85: imaging orders and reports. A manager keeps a list of imaging exams (X-ray, panoramic, cone beam CT, CT, MRI, ultrasound) with a price.
A clinician orders an exam for a person and can say why. Doing the exam puts the price on the person's account and can link the picture that was
uploaded. Someone writes the report (findings and impression). A different person checks it before it is final. A manager can correct a report,
and the report it replaced is kept. The rules are tested on their own (service level) and then through the pages."""
import unittest

from tests.test_v04 import Base
from dental_os.services import billing, imagingorders as IO, money, periodlock


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.nfile = 0

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="dent"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def count(self, table, where="1=1"):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]

    def price(self, text):
        return money.parse_money(text, self.clinic["currency"])

    def balance(self, pid=1):
        return billing.totals(self.conn, 1, pid)["balance"]

    def mk(self, code="OPG", name="Panoramic X-ray", modality="opg", price="80", clinic=None):
        clinic = clinic or self.clinic
        return IO.save_exam(self.conn, clinic, 1, None, code, name, modality, price)

    def default_exam(self):
        row = self.conn.execute("SELECT id FROM imaging_exams WHERE clinic_id = 1 AND code = 'OPG'").fetchone()
        return row[0] if row else self.mk()

    def mkfile(self, pid=1, kind="xray", archived=0, clinic=1):
        self.nfile += 1
        return self.conn.execute(
            "INSERT INTO patient_files(clinic_id, patient_id, kind, original_name, stored_name, mime, size_bytes, archived) VALUES (?,?,?,?,?,?,?,?)",
            (clinic, pid, kind, f"scan{self.nfile}.jpg", f"stored-{self.nfile}-{kind}.jpg", "image/jpeg", 10, archived)).lastrowid

    def order(self, eid=None, pid=1, priority="routine", indication="", user="dent"):
        eid = eid or self.default_exam()
        return IO.place(self.conn, self.clinic, self.user(user), pid, eid, priority, indication)

    def performed(self, file_id=None, **kw):
        oid = self.order(**kw)
        IO.perform(self.conn, self.clinic, self.user("asst"), oid, file_id)
        return oid

    def reported(self, findings="No bone loss seen.", impression="Normal panoramic view.", **kw):
        oid = self.performed(**kw)
        IO.report(self.conn, self.clinic, self.user("dent"), oid, findings, impression)
        return oid

    def verified(self, **kw):
        oid = self.reported(**kw)
        IO.verify(self.conn, self.clinic, self.user("mgr"), oid)
        return oid

    def row(self, oid):
        return self.conn.execute("SELECT * FROM imaging_orders WHERE id = ?", (oid,)).fetchone()

    def refused(self, fn, *a, tables=("imaging_orders", "imaging_exams", "imaging_report_changes", "procedures"), **kw):
        before = {t: self.count(t) for t in tables}
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM imaging_orders ORDER BY id").fetchall()]
        with self.assertRaises(IO.ImagingOrderError) as cm:
            fn(*a, **kw)
        self.assertEqual({t: self.count(t) for t in tables}, before, "a refused request must store nothing")
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM imaging_orders ORDER BY id").fetchall()], snap,
                         "a refused request must change nothing")
        return str(cm.exception)


class Catalogue(Svc):
    def test_an_exam_is_kept_with_its_code_type_and_price(self):
        eid = self.mk(code="  opg ", price="80.5")
        e = IO.get_exam(self.conn, 1, eid)
        self.assertEqual((e["code"], e["name"], e["modality"], e["price_p"], e["active"]), ("OPG", "Panoramic X-ray", "opg", self.price("80.5"), 1))

    def test_a_price_of_zero_is_allowed(self):
        eid = self.mk(code="US1", name="Scan", modality="ultrasound", price="0")
        self.assertEqual(IO.get_exam(self.conn, 1, eid)["price_p"], 0)

    def test_every_listed_type_is_accepted(self):
        for n, kind in enumerate(IO.MODALITIES):
            self.mk(code=f"C{n}", name=f"Exam {n}", modality=kind)
        self.assertEqual(self.count("imaging_exams"), len(IO.MODALITIES))

    def test_editing_an_exam_keeps_one_row_and_changes_it(self):
        eid = self.mk()
        IO.save_exam(self.conn, self.clinic, 1, eid, "OPG", "Panoramic (OPG)", "opg", "90", active=False)
        self.assertEqual(self.count("imaging_exams"), 1)
        e = IO.get_exam(self.conn, 1, eid)
        self.assertEqual((e["name"], e["price_p"], e["active"]), ("Panoramic (OPG)", self.price("90"), 0))

    def test_a_code_cannot_be_used_twice_even_in_another_case(self):
        self.mk(code="OPG")
        self.assertEqual(self.refused(IO.save_exam, self.conn, self.clinic, 1, None, "opg", "Other", "opg", "5"), "That code is already used.")

    def test_two_clinics_can_use_the_same_code(self):
        self.mk(code="OPG")
        self.mk(code="OPG", clinic=self.other)
        self.assertEqual(self.count("imaging_exams"), 2)

    def test_a_bad_exam_is_refused_with_its_reason(self):
        save = lambda *a: IO.save_exam(self.conn, self.clinic, 1, None, *a)
        self.assertEqual(self.refused(save, "", "Name", "opg", "5"), "Enter a short code for the exam.")
        self.assertEqual(self.refused(save, "X" * 21, "Name", "opg", "5"), "Enter a short code for the exam.")
        self.assertEqual(self.refused(save, "A", "", "opg", "5"), "Enter the exam name.")
        self.assertEqual(self.refused(save, "A", "N" * 81, "opg", "5"), "Enter the exam name.")
        self.assertEqual(self.refused(save, "A", "Name", "pet", "5"), "Pick a type of exam.")
        self.assertEqual(self.refused(save, "A", "Name", None, "5"), "Pick a type of exam.")
        for bad in ("", "abc", "-5", "1e3"):
            with self.assertRaises(IO.ImagingOrderError, msg=bad):
                IO.save_exam(self.conn, self.clinic, 1, None, "A", "Name", "opg", bad)
        self.assertEqual(self.count("imaging_exams"), 0)

    def test_an_exam_of_another_clinic_cannot_be_edited(self):
        eid = self.mk(clinic=self.other)
        self.assertEqual(self.refused(IO.save_exam, self.conn, self.clinic, 1, eid, "OPG", "Hijack", "opg", "1"), "Pick an exam from the clinic's list.")
        self.assertEqual(IO.get_exam(self.conn, 2, eid)["name"], "Panoramic X-ray")

    def test_a_switched_off_exam_is_not_offered_but_still_listed_for_the_set_up(self):
        eid = self.mk()
        self.mk(code="CT", name="Head CT", modality="ct")
        IO.save_exam(self.conn, self.clinic, 1, eid, "OPG", "Panoramic X-ray", "opg", "80", active=False)
        self.assertEqual([e["code"] for e in IO.exams(self.conn, 1, active_only=True)], ["CT"])
        self.assertEqual(len(IO.exams(self.conn, 1)), 2)

    def test_the_list_is_in_name_order_and_never_another_clinics(self):
        self.mk(code="B", name="Beta")
        self.mk(code="A", name="Alpha")
        self.mk(code="G", name="Gamma")
        self.mk(code="Z", name="Zed", clinic=self.other)
        self.assertEqual([e["name"] for e in IO.exams(self.conn, 1)], ["Alpha", "Beta", "Gamma"])

    def test_an_unknown_or_non_numeric_exam_id_is_not_found(self):
        self.assertIsNone(IO.get_exam(self.conn, 1, 99999))
        self.assertIsNone(IO.get_exam(self.conn, 1, "1"))
        self.assertIsNone(IO.get_exam(self.conn, 1, True))


class Ordering(Svc):
    def test_an_order_starts_at_ordered_with_the_name_type_priority_and_who_ordered(self):
        oid = self.order(priority="urgent", indication="Pain lower right")
        r = self.row(oid)
        self.assertEqual((r["status"], r["exam_name"], r["modality"], r["priority"], r["ordered_by"], r["indication"], r["price_p"]),
                         ("ordered", "Panoramic X-ray", "opg", "urgent", self.user("dent")["id"], "Pain lower right", 0))
        self.assertIsNone(r["procedure_id"])

    def test_the_priority_defaults_to_routine_and_only_two_are_allowed(self):
        self.assertEqual(self.row(self.order())["priority"], "routine")
        self.assertEqual(self.refused(self.order, pid=2, priority="whenever"), "Pick routine or urgent.")

    def test_the_reason_is_trimmed_optional_and_not_too_long(self):
        self.assertEqual(self.row(self.order(indication="  Swelling  "))["indication"], "Swelling")
        self.assertEqual(self.row(self.order(pid=2, indication=""))["indication"], "")
        self.assertEqual(self.refused(IO.place, self.conn, self.clinic, self.user("dent"), 1, self.mk(code="B", name="B"), "routine", "x" * 201),
                         "The reason for the exam is too long.")

    def test_a_switched_off_or_unknown_exam_cannot_be_ordered(self):
        eid = self.mk()
        IO.save_exam(self.conn, self.clinic, 1, eid, "OPG", "Panoramic X-ray", "opg", "80", active=False)
        msg = "Pick an exam from the clinic's list."
        self.assertEqual(self.refused(IO.place, self.conn, self.clinic, self.user("dent"), 1, eid), msg)
        self.assertEqual(self.refused(IO.place, self.conn, self.clinic, self.user("dent"), 1, 99999), msg)
        self.assertEqual(self.refused(IO.place, self.conn, self.clinic, self.user("dent"), 1, None), msg)

    def test_an_exam_of_another_clinic_cannot_be_ordered(self):
        eid = self.mk(clinic=self.other)
        self.assertEqual(self.refused(IO.place, self.conn, self.clinic, self.user("dent"), 1, eid), "Pick an exam from the clinic's list.")

    def test_a_person_of_another_clinic_or_unknown_cannot_have_an_order(self):
        eid = self.default_exam()
        for pid in (3, 99999, None, "1", True):
            self.assertEqual(self.refused(IO.place, self.conn, self.clinic, self.user("dent"), pid, eid), "That person was not found.", pid)

    def test_the_same_exam_cannot_wait_twice_for_one_person(self):
        eid = self.default_exam()
        self.order(eid)
        self.assertEqual(self.refused(self.order, eid), "That exam is already waiting for this person.")
        IO.perform(self.conn, self.clinic, self.user("asst"), self.conn.execute("SELECT id FROM imaging_orders").fetchone()[0])
        self.assertEqual(self.refused(self.order, eid), "That exam is already waiting for this person.")

    def test_the_same_exam_can_be_ordered_for_someone_else_or_after_a_report_exists(self):
        eid = self.default_exam()
        self.order(eid)
        done = self.order(eid, pid=2)                                # someone else can have the same exam at the same time
        IO.perform(self.conn, self.clinic, self.user("asst"), done)
        IO.report(self.conn, self.clinic, self.user("dent"), done, "Findings", "Impression")
        self.order(eid, pid=2)                                       # a reported one no longer blocks
        self.assertEqual(self.count("imaging_orders", "patient_id = 2"), 2)

    def test_a_cancelled_order_does_not_block_a_new_one(self):
        eid = self.default_exam()
        oid = self.order(eid)
        IO.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.order(eid)
        self.assertEqual(self.count("imaging_orders"), 2)


class Doing(Svc):
    def test_doing_the_exam_puts_the_price_on_the_account_as_finished_work(self):
        oid = self.order(self.mk(price="80"))
        self.assertEqual(self.balance(), 0)
        IO.perform(self.conn, self.clinic, self.user("asst"), oid)
        r = self.row(oid)
        self.assertEqual((r["status"], r["price_p"], r["performed_by"]), ("performed", self.price("80"), self.user("asst")["id"]))
        self.assertEqual(self.balance(), self.price("80"))
        proc = self.conn.execute("SELECT * FROM procedures WHERE id = ?", (r["procedure_id"],)).fetchone()
        self.assertEqual((proc["status"], proc["fee_p"], proc["patient_id"]), ("done", self.price("80"), 1))

    def test_a_free_exam_is_done_without_a_charge(self):
        oid = self.order(self.mk(price="0"))
        before = self.count("procedures")
        IO.perform(self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.count("procedures"), before)
        self.assertIsNone(self.row(oid)["procedure_id"])
        self.assertEqual(self.balance(), 0)

    def test_the_price_is_copied_so_a_later_price_change_changes_nothing(self):
        eid = self.mk(price="80")
        oid = self.order(eid)
        IO.save_exam(self.conn, self.clinic, 1, eid, "OPG", "Panoramic X-ray", "opg", "999")
        IO.perform(self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.row(oid)["price_p"], self.price("999"))      # the price in force the day it is done
        eid2 = self.mk(code="CT", name="Head CT", modality="ct", price="300")
        done = self.performed(eid=eid2)
        IO.save_exam(self.conn, self.clinic, 1, eid2, "CT", "Head CT", "ct", "1")
        self.assertEqual(self.row(done)["price_p"], self.price("300"))

    def test_the_charge_goes_to_the_right_person(self):
        self.performed(eid=self.mk(price="50"), pid=2)
        self.assertEqual(self.balance(2), self.price("50"))
        self.assertEqual(self.balance(1), 0)

    def test_an_order_can_only_be_done_once(self):
        oid = self.performed()
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid), "That exam has already been done or is closed.")

    def test_a_cancelled_order_cannot_be_done(self):
        oid = self.order()
        IO.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid), "That exam has already been done or is closed.")

    def test_an_order_of_another_clinic_or_unknown_is_not_found(self):
        oid = self.order()
        self.assertEqual(self.refused(IO.perform, self.conn, self.other, self.user("mgr2"), oid), "That order was not found.")
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), 99999), "That order was not found.")
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), None), "That order was not found.")

    def test_a_closed_accounting_period_refuses_a_priced_exam_and_stores_nothing(self):
        oid = self.order(self.mk(price="80"))
        today = IO._today(self.clinic).isoformat()
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to, created_by) VALUES (1, ?, 1)", (today,))
        self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.row(oid)["status"], "ordered")
        self.assertEqual(self.balance(), 0)

    def test_a_closed_period_does_not_stop_a_free_exam(self):
        oid = self.order(self.mk(price="0"))
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to, created_by) VALUES (1, ?, 1)", (IO._today(self.clinic).isoformat(),))
        IO.perform(self.conn, self.clinic, self.user("asst"), oid)
        self.assertEqual(self.row(oid)["status"], "performed")

    def test_the_imaging_code_is_not_offered_in_the_dental_pick_lists(self):
        self.performed()
        row = self.conn.execute("SELECT active, category FROM procedure_codes WHERE clinic_id = 1 AND code = 'IMGEXAM'").fetchone()
        self.assertEqual((row["active"], row["category"]), (0, "Imaging"))

    def test_the_imaging_code_is_made_once_and_reused(self):
        self.performed()
        self.performed(pid=2)
        self.assertEqual(self.count("procedure_codes", "code = 'IMGEXAM' AND clinic_id = 1"), 1)


class Pictures(Svc):
    def test_a_picture_of_the_person_can_be_linked_when_the_exam_is_done(self):
        fid = self.mkfile()
        oid = self.performed(file_id=fid)
        self.assertEqual(self.row(oid)["file_id"], fid)

    def test_the_picture_is_optional(self):
        self.assertIsNone(self.row(self.performed())["file_id"])

    def test_a_picture_of_someone_else_or_another_clinic_cannot_be_linked(self):
        oid = self.order()
        msg = "That picture was not found for this person."
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid, self.mkfile(pid=2)), msg)
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid, self.mkfile(pid=3, clinic=2)), msg)
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid, self.mkfile(pid=1, clinic=2)), msg)
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid, 99999), msg)
        self.assertEqual(self.row(oid)["status"], "ordered")

    def test_an_archived_picture_or_a_consent_form_cannot_be_linked(self):
        oid = self.order()
        msg = "That picture was not found for this person."
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid, self.mkfile(archived=1)), msg)
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid, self.mkfile(kind="consent")), msg)
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid, self.mkfile(kind="referral")), msg)

    def test_photos_and_documents_can_be_linked_too(self):
        for kind in ("xray", "photo", "document"):
            oid = self.order(eid=self.mk(code=kind, name=kind, modality="other"))
            IO.perform(self.conn, self.clinic, self.user("asst"), oid, self.mkfile(kind=kind))
            self.assertEqual(self.row(oid)["status"], "performed")

    def test_a_picture_cannot_be_linked_to_two_exams(self):
        fid = self.mkfile()
        self.performed(file_id=fid)
        oid = self.order(eid=self.mk(code="CT", name="Head CT", modality="ct"))
        self.assertEqual(self.refused(IO.perform, self.conn, self.clinic, self.user("asst"), oid, fid), "That picture is already linked to another exam.")

    def test_a_picture_freed_by_a_cancelled_exam_can_be_linked_again(self):
        fid = self.mkfile()
        first = self.performed(file_id=fid)
        IO.cancel(self.conn, self.clinic, self.user("mgr"), first, "Wrong person")
        oid = self.order(eid=self.mk(code="CT", name="Head CT", modality="ct"))
        IO.perform(self.conn, self.clinic, self.user("asst"), oid, fid)
        self.assertEqual(self.row(oid)["file_id"], fid)

    def test_the_pictures_offered_are_the_persons_own_unarchived_images_not_yet_linked(self):
        a, b = self.mkfile(), self.mkfile()
        self.mkfile(pid=2)
        self.mkfile(archived=1)
        self.mkfile(kind="consent")
        self.performed(file_id=a)
        self.assertEqual([f["id"] for f in IO.files_for(self.conn, 1, 1)], [b])


class Reporting(Svc):
    def test_writing_the_report_keeps_it_and_moves_the_order_on(self):
        oid = self.performed()
        IO.report(self.conn, self.clinic, self.user("dent"), oid, "  Bone levels normal.  ", " Normal. ")
        r = self.row(oid)
        self.assertEqual((r["status"], r["findings"], r["impression"], r["reported_by"]), ("reported", "Bone levels normal.", "Normal.", self.user("dent")["id"]))

    def test_a_report_must_wait_for_the_exam(self):
        oid = self.order()
        self.assertEqual(self.refused(IO.report, self.conn, self.clinic, self.user("dent"), oid, "F", "I"), "The exam must be done before a report is written.")

    def test_a_report_cannot_be_written_twice(self):
        oid = self.reported()
        self.assertEqual(self.refused(IO.report, self.conn, self.clinic, self.user("dent"), oid, "F", "I"), "The exam must be done before a report is written.")

    def test_a_bad_report_is_refused_and_the_order_stays_performed(self):
        oid = self.performed()
        rep = lambda f, i: IO.report(self.conn, self.clinic, self.user("dent"), oid, f, i)
        self.assertEqual(self.refused(rep, "", "I"), "Enter the findings.")
        self.assertEqual(self.refused(rep, "   ", "I"), "Enter the findings.")
        self.assertEqual(self.refused(rep, None, "I"), "Enter the findings.")
        self.assertEqual(self.refused(rep, "F", ""), "Enter the impression.")
        self.assertEqual(self.refused(rep, "F", None), "Enter the impression.")
        self.assertEqual(self.refused(rep, "F" * 2001, "I"), "The findings are too long.")
        self.assertEqual(self.refused(rep, "F", "I" * 501), "The impression is too long.")
        self.assertEqual(self.row(oid)["status"], "performed")

    def test_the_longest_allowed_report_is_kept_whole(self):
        oid = self.performed()
        IO.report(self.conn, self.clinic, self.user("dent"), oid, "F" * 2000, "I" * 500)
        r = self.row(oid)
        self.assertEqual((len(r["findings"]), len(r["impression"])), (2000, 500))

    def test_line_breaks_in_a_report_are_kept(self):
        oid = self.performed()
        IO.report(self.conn, self.clinic, self.user("dent"), oid, "Line one\nLine two", "Impression")
        self.assertEqual(self.row(oid)["findings"], "Line one\nLine two")

    def test_an_order_of_another_clinic_is_not_found_for_a_report(self):
        oid = self.performed()
        self.assertEqual(self.refused(IO.report, self.conn, self.other, self.user("mgr2"), oid, "F", "I"), "That order was not found.")


class Checking(Svc):
    def test_a_different_person_checks_the_report_and_it_becomes_final(self):
        oid = self.reported()
        IO.verify(self.conn, self.clinic, self.user("mgr"), oid)
        r = self.row(oid)
        self.assertEqual((r["status"], r["verified_by"]), ("verified", self.user("mgr")["id"]))

    def test_the_person_who_wrote_the_report_cannot_check_it(self):
        oid = self.reported()
        self.assertEqual(self.refused(IO.verify, self.conn, self.clinic, self.user("dent"), oid), "A different person must check the report.")

    def test_a_manager_who_wrote_the_report_cannot_check_it_either(self):
        oid = self.performed()
        IO.report(self.conn, self.clinic, self.user("mgr"), oid, "F", "I")
        self.assertEqual(self.refused(IO.verify, self.conn, self.clinic, self.user("mgr"), oid), "A different person must check the report.")

    def test_the_person_who_did_the_exam_may_check_a_report_someone_else_wrote(self):
        oid = self.reported()
        IO.verify(self.conn, self.clinic, self.user("asst"), oid)                 # asst did the exam, dent wrote the report
        self.assertEqual(self.row(oid)["status"], "verified")

    def test_there_must_be_a_report_to_check_and_it_is_checked_once(self):
        msg = "There is no report waiting to be checked."
        self.assertEqual(self.refused(IO.verify, self.conn, self.clinic, self.user("mgr"), self.order()), msg)
        self.assertEqual(self.refused(IO.verify, self.conn, self.clinic, self.user("mgr"), self.performed(pid=2)), msg)
        self.assertEqual(self.refused(IO.verify, self.conn, self.clinic, self.user("mgr"), self.verified(eid=self.mk(code="CT", name="CT", modality="ct"))), msg)

    def test_an_order_of_another_clinic_is_not_found_for_a_check(self):
        oid = self.reported()
        self.assertEqual(self.refused(IO.verify, self.conn, self.other, self.user("mgr2"), oid), "That order was not found.")


class Correcting(Svc):
    def test_a_manager_corrects_a_checked_report_and_the_old_one_is_kept(self):
        oid = self.verified()
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "Small cyst at 46.", "Cyst at 46.", "Missed on first read")
        r = self.row(oid)
        self.assertEqual((r["status"], r["findings"], r["impression"]), ("verified", "Small cyst at 46.", "Cyst at 46."))
        ch = IO.changes(self.conn, 1, oid)
        self.assertEqual(len(ch), 1)
        self.assertEqual((ch[0]["old_findings"], ch[0]["old_impression"], ch[0]["new_findings"], ch[0]["new_impression"], ch[0]["reason"], ch[0]["changed_by"]),
                         ("No bone loss seen.", "Normal panoramic view.", "Small cyst at 46.", "Cyst at 46.", "Missed on first read", self.user("mgr")["id"]))

    def test_every_correction_keeps_its_own_row_oldest_first(self):
        oid = self.verified()
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "Second findings", "Second", "First change")
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "Third findings", "Third", "Second change")
        ch = IO.changes(self.conn, 1, oid)
        self.assertEqual([c["new_impression"] for c in ch], ["Second", "Third"])
        self.assertEqual(ch[1]["old_impression"], "Second")

    def test_a_report_not_yet_checked_can_be_corrected_and_stays_waiting_for_its_check(self):
        oid = self.reported()
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "Better findings", "Better", "Typing mistake")
        self.assertEqual(self.row(oid)["status"], "reported")

    def test_who_wrote_and_who_checked_do_not_change_when_a_report_is_corrected(self):
        oid = self.verified()
        before = self.row(oid)
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "New", "New", "Reason")
        after = self.row(oid)
        self.assertEqual((after["reported_by"], after["verified_by"], after["status"]), (before["reported_by"], before["verified_by"], "verified"))

    def test_only_a_manager_can_correct(self):
        oid = self.verified()
        self.assertEqual(self.refused(IO.correct, self.conn, self.clinic, self.user("dent"), oid, "N", "N", "Because"), "Only a manager can correct a report.")

    def test_a_correction_needs_a_reason_and_a_valid_report(self):
        oid = self.verified()
        fix = lambda f, i, r: IO.correct(self.conn, self.clinic, self.user("mgr"), oid, f, i, r)
        self.assertEqual(self.refused(fix, "N", "N", ""), "Say why it is being corrected.")
        self.assertEqual(self.refused(fix, "N", "N", " x "), "Say why it is being corrected.")
        self.assertEqual(self.refused(fix, "N", "N", None), "Say why it is being corrected.")
        self.assertEqual(self.refused(fix, "N", "N", "r" * 201), "The reason is too long.")
        self.assertEqual(self.refused(fix, "", "N", "Because"), "Enter the findings.")
        self.assertEqual(self.refused(fix, "N", "", "Because"), "Enter the impression.")
        self.assertEqual(self.count("imaging_report_changes"), 0)

    def test_only_a_report_that_exists_can_be_corrected(self):
        msg = "Only a report that has been written can be corrected."
        for oid in (self.order(), self.performed(pid=2)):
            self.assertEqual(self.refused(IO.correct, self.conn, self.clinic, self.user("mgr"), oid, "N", "N", "Because"), msg)

    def test_a_cancelled_order_cannot_be_corrected(self):
        oid = self.order()
        IO.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.assertEqual(self.refused(IO.correct, self.conn, self.clinic, self.user("mgr"), oid, "N", "N", "Because"),
                         "Only a report that has been written can be corrected.")

    def test_an_order_of_another_clinic_is_not_found_for_a_correction(self):
        oid = self.verified()
        self.assertEqual(self.refused(IO.correct, self.conn, self.other, self.user("mgr2"), oid, "N", "N", "Because"), "That order was not found.")

    def test_changes_never_show_another_clinics_rows(self):
        oid = self.verified()
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "N", "N", "Because")
        self.assertEqual(IO.changes(self.conn, 2, oid), [])


class Cancelling(Svc):
    def test_anyone_clinical_can_cancel_an_order_before_the_exam_is_done(self):
        oid = self.order()
        IO.cancel(self.conn, self.clinic, self.user("asst"), oid)
        r = self.row(oid)
        self.assertEqual((r["status"], r["cancelled_by"]), ("cancelled", self.user("asst")["id"]))

    def test_cancelling_after_the_exam_voids_the_charge_and_needs_a_manager_and_a_reason(self):
        oid = self.performed(eid=self.mk(price="80"))
        self.assertEqual(self.balance(), self.price("80"))
        self.assertEqual(self.refused(IO.cancel, self.conn, self.clinic, self.user("dent"), oid, "Wrong person"), "Only a manager can cancel an exam after it is done.")
        self.assertEqual(self.refused(IO.cancel, self.conn, self.clinic, self.user("mgr"), oid, " x "), "Say why it is being cancelled.")
        self.assertEqual(self.refused(IO.cancel, self.conn, self.clinic, self.user("mgr"), oid, ""), "Say why it is being cancelled.")
        IO.cancel(self.conn, self.clinic, self.user("mgr"), oid, "Wrong person")
        self.assertEqual(self.row(oid)["status"], "cancelled")
        self.assertEqual(self.balance(), 0)
        self.assertEqual(self.conn.execute("SELECT status FROM procedures WHERE id = ?", (self.row(oid)["procedure_id"],)).fetchone()[0], "voided")

    def test_a_closed_period_refuses_a_cancel_that_would_void_a_charge_and_changes_nothing(self):
        oid = self.performed(eid=self.mk(price="80"))
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to, created_by) VALUES (1, ?, 1)", (IO._today(self.clinic).isoformat(),))
        self.refused(IO.cancel, self.conn, self.clinic, self.user("mgr"), oid, "Wrong person")
        self.assertEqual(self.row(oid)["status"], "performed")
        self.assertEqual(self.balance(), self.price("80"))

    def test_cancelling_a_free_exam_after_it_is_done_needs_no_void(self):
        oid = self.performed(eid=self.mk(price="0"))
        IO.cancel(self.conn, self.clinic, self.user("mgr"), oid, "Wrong person")
        self.assertEqual(self.row(oid)["status"], "cancelled")

    def test_an_exam_with_a_report_cannot_be_cancelled(self):
        for oid in (self.reported(), self.verified(pid=2)):
            self.assertEqual(self.refused(IO.cancel, self.conn, self.clinic, self.user("mgr"), oid, "Because"),
                             "An exam with a report cannot be cancelled. Correct the report instead.")

    def test_a_cancelled_order_cannot_be_cancelled_again(self):
        oid = self.order()
        IO.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.assertEqual(self.refused(IO.cancel, self.conn, self.clinic, self.user("mgr"), oid, "Because"), "That exam is already cancelled.")

    def test_cancelling_after_the_charge_was_already_voided_elsewhere_does_not_void_it_twice(self):
        from dental_os.services import treatment
        oid = self.performed(eid=self.mk(price="80"))
        treatment.void(self.conn, 1, 1, self.row(oid)["procedure_id"], "Charged by mistake")
        IO.cancel(self.conn, self.clinic, self.user("mgr"), oid, "Wrong person")
        self.assertEqual(self.row(oid)["status"], "cancelled")
        self.assertEqual(self.balance(), 0)

    def test_a_cancel_that_cannot_void_stores_nothing(self):
        oid = self.performed(eid=self.mk(price="80"))
        self.conn.execute("INSERT INTO period_locks(clinic_id, locked_to, created_by) VALUES (1, ?, 1)", (IO._today(self.clinic).isoformat(),))
        self.refused(IO.cancel, self.conn, self.clinic, self.user("mgr"), oid, "Wrong person")
        self.assertEqual(self.row(oid)["status"], "performed")
        self.assertEqual(self.balance(), self.price("80"))

    def test_an_order_of_another_clinic_is_not_found_for_a_cancel(self):
        oid = self.order()
        self.assertEqual(self.refused(IO.cancel, self.conn, self.other, self.user("mgr2"), oid), "That order was not found.")


class Listing(Svc):
    def test_the_worklist_shows_open_orders_urgent_first_then_oldest(self):
        a = self.order(self.mk(code="A", name="Alpha"))
        b = self.order(self.mk(code="B", name="Beta"), priority="urgent")
        c = self.order(self.mk(code="C", name="Gamma"), priority="urgent")
        d = self.order(self.mk(code="D", name="Delta"))
        self.assertEqual([r["id"] for r in IO.worklist(self.conn, self.clinic)], [b, c, a, d])

    def test_the_worklist_leaves_out_checked_and_cancelled_orders_and_keeps_waiting_reports(self):
        waiting = self.order(self.mk(code="A", name="Alpha"))
        doing = self.performed(eid=self.mk(code="B", name="Beta"))
        checking = self.reported(eid=self.mk(code="C", name="Gamma"))
        self.verified(eid=self.mk(code="D", name="Delta"))
        gone = self.order(self.mk(code="E", name="Eps"))
        IO.cancel(self.conn, self.clinic, self.user("dent"), gone)
        self.assertEqual([r["id"] for r in IO.worklist(self.conn, self.clinic)], [waiting, doing, checking])

    def test_the_worklist_can_be_cut_down_to_one_type_of_exam(self):
        opg = self.order(self.mk(code="A", name="Alpha", modality="opg"))
        self.order(self.mk(code="B", name="Beta", modality="ct"))
        self.assertEqual([r["id"] for r in IO.worklist(self.conn, self.clinic, "opg")], [opg])
        self.assertEqual(len(IO.worklist(self.conn, self.clinic, None)), 2)
        self.assertEqual(IO.worklist(self.conn, self.clinic, "mri"), [])
        self.assertEqual(IO.worklist(self.conn, self.clinic, "nonsense"), [])

    def test_the_worklist_carries_the_names_and_the_type(self):
        self.order(indication="Pain")
        row = IO.worklist(self.conn, self.clinic)[0]
        self.assertEqual((row["patient"], row["exam_name"], row["modality"], row["indication"]), ("Ama Mensah", "Panoramic X-ray", "opg", "Pain"))

    def test_the_worklist_never_shows_another_clinics_orders(self):
        self.order()
        self.assertEqual(IO.worklist(self.conn, self.other), [])

    def test_a_persons_orders_are_newest_first_with_every_state_and_only_theirs(self):
        first = self.order(self.mk(code="A", name="Alpha"))
        second = self.verified(eid=self.mk(code="B", name="Beta"))
        self.order(self.mk(code="C", name="Gamma"), pid=2)
        self.assertEqual([r["id"] for r in IO.for_patient(self.conn, 1, 1)], [second, first])
        self.assertEqual(IO.for_patient(self.conn, 2, 1), [])

    def test_a_persons_orders_say_whether_a_report_was_corrected(self):
        oid = self.verified()
        self.assertEqual(IO.for_patient(self.conn, 1, 1)[0]["corrections"], 0)
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "N", "N", "Because")
        self.assertEqual(IO.for_patient(self.conn, 1, 1)[0]["corrections"], 1)

    def test_a_row_filed_under_another_clinic_is_not_counted_as_a_correction(self):
        oid = self.verified()
        self.conn.execute("INSERT INTO imaging_report_changes(clinic_id, order_id, old_findings, old_impression, new_findings, new_impression) VALUES (2,?,'a','b','c','d')", (oid,))
        self.assertEqual(IO.for_patient(self.conn, 1, 1)[0]["corrections"], 0)

    def test_a_picture_filed_under_another_clinic_is_not_named_on_the_order(self):
        fid = self.mkfile()
        self.performed(file_id=fid)
        self.conn.execute("UPDATE patient_files SET clinic_id = 2 WHERE id = ?", (fid,))
        self.assertIsNone(IO.for_patient(self.conn, 1, 1)[0]["file_name"])

    def test_a_persons_orders_name_the_linked_picture(self):
        fid = self.mkfile()
        self.performed(file_id=fid)
        row = IO.for_patient(self.conn, 1, 1)[0]
        self.assertEqual((row["file_id"], row["file_name"]), (fid, "scan1.jpg"))


class Records(Svc):
    def test_the_audit_trail_says_what_happened_and_never_the_typed_words(self):
        oid = self.performed(eid=self.mk(price="80"), indication="INDICATIONSECRET")
        IO.report(self.conn, self.clinic, self.user("dent"), oid, "FINDINGSECRET", "IMPRESSIONSECRET")
        IO.verify(self.conn, self.clinic, self.user("mgr"), oid)
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "FINDINGSECRET2", "IMPRESSIONSECRET2", "REASONSECRET")
        other = self.performed(eid=self.mk(code="B", name="Beta", price="5"), pid=2)
        IO.cancel(self.conn, self.clinic, self.user("mgr"), other, "CANCELSECRET")
        rows = self.conn.execute("SELECT * FROM audit_log WHERE action LIKE 'radiology.%'").fetchall()
        self.assertEqual({r["action"] for r in rows}, {"radiology.exam.save", "radiology.order", "radiology.perform", "radiology.report", "radiology.verify",
                                                       "radiology.correct", "radiology.cancel"})
        text = " ".join(f"{r['action']} {r['detail'] or ''}" for r in rows)
        for word in ("INDICATIONSECRET", "FINDINGSECRET", "IMPRESSIONSECRET", "REASONSECRET", "Panoramic"):
            self.assertNotIn(word, text)

    def test_patient_tables_are_known_to_the_privacy_map(self):
        from dental_os.services import privacy
        self.assertIn("imaging_orders", privacy.DIRECT)
        self.assertEqual(privacy.CHILD["imaging_report_changes"], ("order_id", "imaging_orders"))
        self.assertIn("imaging_exams", privacy.NOT_RECORDS)

    def test_a_persons_copy_of_their_record_carries_their_orders_and_corrections(self):
        from dental_os.services import privacy
        oid = self.verified()
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "N", "N", "Because")
        data = privacy.record_data(self.conn, 1, 1)
        self.assertEqual([r["id"] for r in data["imaging_orders"]], [oid])
        self.assertEqual(len(data["imaging_report_changes"]), 1)
        self.assertEqual(privacy.record_data(self.conn, 1, 2)["imaging_orders"], [])

    def test_anonymising_clears_the_typed_reason_and_correction_reasons_but_keeps_the_report(self):
        from dental_os.services import privacy
        oid = self.verified(eid=self.mk(price="0"), indication="Mentions Ama Mensah")
        IO.correct(self.conn, self.clinic, self.user("mgr"), oid, "Cyst at 46", "Cyst", "Mentions Ama Mensah by name")
        self.conn.commit()
        privacy.anonymise(self.conn, self.clinic, 1, 1, "Asked to be forgotten", "ANONYMISE")
        self.assertEqual(self.conn.execute("SELECT reason FROM imaging_report_changes").fetchone()[0], "")
        r = self.row(oid)
        self.assertEqual((r["indication"], r["findings"], r["impression"]), ("", "Cyst at 46", "Cyst"))      # the clinical report is kept

    def test_a_person_with_an_open_imaging_order_cannot_be_anonymised_yet(self):
        from dental_os.services import privacy
        msg = "An imaging exam is still open (not yet reported and checked). Finish or cancel it first."
        oid = self.order()
        self.assertIn(msg, privacy.anonymise_check(self.conn, self.clinic, 1))
        IO.cancel(self.conn, self.clinic, self.user("dent"), oid)
        self.assertNotIn(msg, privacy.anonymise_check(self.conn, self.clinic, 1))

    def test_an_exam_waiting_to_be_done_reported_or_checked_each_hold_up_anonymising(self):
        from dental_os.services import privacy
        msg = "An imaging exam is still open (not yet reported and checked). Finish or cancel it first."
        for build in (self.order, self.performed, self.reported):
            self.conn.execute("DELETE FROM imaging_report_changes")
            self.conn.execute("DELETE FROM imaging_orders")
            build()
            self.assertIn(msg, privacy.anonymise_check(self.conn, self.clinic, 1), build.__name__)

    def test_another_persons_open_order_does_not_hold_up_anonymising(self):
        from dental_os.services import privacy
        self.order(pid=2)
        self.assertNotIn("An imaging exam is still open (not yet reported and checked). Finish or cancel it first.",
                         privacy.anonymise_check(self.conn, self.clinic, 1))

    def test_a_checked_order_does_not_hold_up_anonymising(self):
        from dental_os.services import privacy
        self.verified()
        self.assertNotIn("An imaging exam is still open (not yet reported and checked). Finish or cancel it first.",
                         privacy.anonymise_check(self.conn, self.clinic, 1))


class DatabaseRules(Svc):
    """The database refuses a bad row even if the code is bypassed. Each statement is wrong in one way only."""

    def insert_order(self, eid, status="ordered", priority="routine", price=0, modality="opg"):
        return ("INSERT INTO imaging_orders(clinic_id, patient_id, exam_id, exam_name, modality, status, priority, price_p, ordered_by) "
                "VALUES (1, 1, %d, 'T', '%s', '%s', '%s', %d, 1)" % (eid, modality, status, priority, price))

    def refuses(self, sql):
        with self.assertRaises(Exception):
            self.conn.execute(sql)
        self.conn.rollback()

    def test_the_database_refuses_a_bad_order(self):
        eid = self.mk()
        self.conn.commit()
        before = self.count("imaging_orders")
        self.refuses(self.insert_order(eid, status="lost"))
        self.refuses(self.insert_order(eid, priority="whenever"))
        self.refuses(self.insert_order(eid, price=-1))
        self.refuses(self.insert_order(eid, modality="pet"))
        self.assertEqual(self.count("imaging_orders"), before)

    def test_the_database_allows_only_one_open_order_per_person_and_exam(self):
        eid = self.mk()
        self.conn.commit()
        self.conn.execute(self.insert_order(eid))
        self.conn.commit()
        self.refuses(self.insert_order(eid))
        self.refuses(self.insert_order(eid, status="performed"))
        self.conn.execute(self.insert_order(eid, status="reported"))              # a reported one does not block
        self.conn.execute(self.insert_order(eid, status="verified"))
        self.conn.execute(self.insert_order(eid, status="cancelled"))

    def test_the_database_refuses_a_bad_exam(self):
        self.conn.commit()
        self.refuses("INSERT INTO imaging_exams(clinic_id, code, name, modality, price_p) VALUES (1, 'A', 'N', 'pet', 0)")
        self.refuses("INSERT INTO imaging_exams(clinic_id, code, name, modality, price_p) VALUES (1, 'A', 'N', 'opg', -1)")
        self.conn.execute("INSERT INTO imaging_exams(clinic_id, code, name, modality, price_p) VALUES (1, 'A', 'N', 'opg', 0)")
        self.conn.commit()
        self.refuses("INSERT INTO imaging_exams(clinic_id, code, name, modality, price_p) VALUES (1, 'A', 'M', 'ct', 0)")

    def test_the_database_refuses_a_correction_row_with_nothing_changed_to_say(self):
        oid = self.verified()
        self.conn.commit()
        base = "INSERT INTO imaging_report_changes(clinic_id, order_id, old_findings, old_impression, new_findings, new_impression, reason) VALUES (1, %d, 'a', 'b', %s, %s, 'r')"
        self.refuses(base % (oid, "''", "'x'"))
        self.refuses(base % (oid, "'x'", "''"))


class Pages(Svc):
    def sql(self, q, *a):
        return self.conn.execute(q, a).fetchall()

    def mk(self, *a, **kw):
        out = super().mk(*a, **kw)
        self.conn.commit()                       # the pages use their own connection, so what was set up must be saved first
        return out

    def mkfile(self, *a, **kw):
        out = super().mkfile(*a, **kw)
        self.conn.commit()
        return out

    def order(self, *a, **kw):
        out = super().order(*a, **kw)
        self.conn.commit()
        return out

    def performed(self, *a, **kw):
        out = super().performed(*a, **kw)
        self.conn.commit()
        return out

    def reported(self, *a, **kw):
        out = super().reported(*a, **kw)
        self.conn.commit()
        return out

    def verified(self, *a, **kw):
        out = super().verified(*a, **kw)
        self.conn.commit()
        return out

    def test_a_manager_adds_an_exam_through_the_set_up_page_and_it_is_listed(self):
        mgr = self.login("mgr")
        self.post(mgr, "/imagingorders/setup/save", {"code": "opg", "name": "Panoramic X-ray", "modality": "opg", "price": "80", "active": "1"})
        self.assertEqual(self.sql("SELECT code, price_p FROM imaging_exams")[0]["price_p"], 8000)
        page = self.page(mgr, "/imagingorders/setup")
        self.assertIn("Panoramic X-ray", page)
        self.assertIn('value="80.00"', page)

    def test_a_bad_exam_shows_its_reason_and_stores_nothing(self):
        r = self.post(self.login("mgr"), "/imagingorders/setup/save", {"code": "", "name": "N", "modality": "opg", "price": "1"}, follow_redirects=True)
        self.assertIn("Enter a short code for the exam.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM imaging_exams")[0]["n"], 0)

    def test_leaving_active_unticked_switches_an_exam_off(self):
        eid = self.mk()
        self.post(self.login("mgr"), "/imagingorders/setup/save", {"exam_id": str(eid), "code": "OPG", "name": "Panoramic X-ray", "modality": "opg", "price": "80"})
        self.assertEqual(self.sql("SELECT active FROM imaging_exams")[0]["active"], 0)

    def test_an_exam_added_through_the_form_is_in_use_without_ticking_anything(self):
        self.post(self.login("mgr"), "/imagingorders/setup/save", {"code": "CT", "name": "Head CT", "modality": "ct", "price": "300"})
        self.assertEqual(self.sql("SELECT active FROM imaging_exams")[0]["active"], 1)

    def test_only_a_manager_can_open_the_set_up_page_or_save(self):
        dent = self.login("dent")
        self.assertEqual(dent.get("/imagingorders/setup").status_code, 403)
        self.assertEqual(self.post(dent, "/imagingorders/setup/save", {"code": "A", "name": "N", "modality": "opg", "price": "1"}).status_code, 403)

    def test_a_dentist_orders_an_exam_from_the_persons_page_and_it_is_listed(self):
        self.mk()
        dent = self.login("dent")
        self.post(dent, "/imagingorders/patient/1/order", {"exam_id": str(self.default_exam()), "priority": "urgent", "indication": "Swelling"})
        row = self.sql("SELECT * FROM imaging_orders")[0]
        self.assertEqual((row["priority"], row["indication"], row["status"]), ("urgent", "Swelling", "ordered"))
        page = self.page(dent, "/imagingorders/patient/1")
        self.assertIn("Panoramic X-ray", page)
        self.assertIn("Swelling", page)

    def test_a_refused_order_shows_its_reason_and_stores_nothing(self):
        r = self.post(self.login("dent"), "/imagingorders/patient/1/order", {"exam_id": "99999"}, follow_redirects=True)
        self.assertIn("Pick an exam from the clinic&#39;s list.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM imaging_orders")[0]["n"], 0)

    def test_an_exam_id_that_is_not_a_number_is_refused_cleanly(self):
        for bad in ("abc", "", "1e3", "-1", "9" * 30, " ", "\u00b2", "\u0663", "1" * 12):
            r = self.post(self.login("dent"), "/imagingorders/patient/1/order", {"exam_id": bad})
            self.assertEqual(r.status_code, 302, bad)
        self.assertEqual(self.sql("SELECT COUNT(*) AS n FROM imaging_orders")[0]["n"], 0)

    def test_the_worklist_walks_an_order_from_order_to_final_report_through_the_pages(self):
        oid = self.order()
        asst, dent, mgr = self.login("asst"), self.login("dent"), self.login("mgr")
        page = self.page(asst, "/imagingorders")
        self.assertIn("Ama Mensah", page)
        self.assertIn(f"/imagingorders/{oid}/perform", page)
        self.post(asst, f"/imagingorders/{oid}/perform", {})
        self.assertEqual(self.balance(), self.price("80"))
        self.assertIn(f"/imagingorders/{oid}/report", self.page(dent, "/imagingorders"))
        self.post(dent, f"/imagingorders/{oid}/report", {"findings": "Normal.", "impression": "No change."})
        page = self.page(mgr, "/imagingorders")
        self.assertIn(f"/imagingorders/{oid}/verify", page)
        self.post(mgr, f"/imagingorders/{oid}/verify", {})
        self.assertEqual(self.sql("SELECT status FROM imaging_orders")[0]["status"], "verified")
        self.assertNotIn(f"/imagingorders/{oid}/verify", self.page(mgr, "/imagingorders"))
        final = self.page(mgr, "/imagingorders/patient/1")
        self.assertIn("Normal.", final)
        self.assertIn("No change.", final)

    def test_the_worklist_can_be_cut_down_by_type_and_a_bad_type_shows_everything(self):
        self.order(self.mk(code="A", name="Alpha", modality="opg"))
        self.order(self.mk(code="B", name="Beta", modality="ct"))
        dent = self.login("dent")
        page = self.page(dent, "/imagingorders?modality=ct")
        self.assertIn("Beta", page)
        self.assertNotIn("Alpha", page)
        both = self.page(dent, "/imagingorders?modality=nonsense")
        self.assertIn("Alpha", both)
        self.assertIn("Beta", both)

    def test_a_picture_is_linked_through_the_page_and_its_name_is_shown(self):
        oid = self.order()
        fid = self.mkfile()
        page = self.page(self.login("asst"), "/imagingorders/patient/1")
        self.assertIn(f'value="{fid}"', page)
        self.assertIn("scan1.jpg", page)                       # the picture is offered by name, before it is linked
        self.post(self.login("asst"), f"/imagingorders/{oid}/perform", {"file_id": str(fid), "from": "patient"})
        self.assertEqual(self.sql("SELECT file_id FROM imaging_orders")[0]["file_id"], fid)
        self.assertIn("scan1.jpg", self.page(self.login("dent"), "/imagingorders/patient/1"))

    def test_a_change_that_is_refused_after_writing_something_is_rolled_back(self):
        from unittest import mock
        oid = self.reported()
        real = IO.verify

        def write_then_refuse(db, clinic, user, order_id):
            db.execute("UPDATE imaging_orders SET impression = 'CHANGED' WHERE id = ?", (order_id,))
            raise IO.ImagingOrderError("Refused after writing.")
        with mock.patch("dental_os.imagingorderviews.IO.verify", write_then_refuse):
            r = self.post(self.login("mgr"), f"/imagingorders/{oid}/verify", {}, follow_redirects=True)
        self.assertIn("Refused after writing.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT impression FROM imaging_orders WHERE id = ?", oid)[0]["impression"], "Normal panoramic view.")
        self.assertIs(IO.verify, real)

    def test_the_line_breaks_of_a_report_are_kept_on_the_page(self):
        self.reported(findings="Line one\nLine two", impression="First\nSecond")
        page = self.page(self.login("dent"), "/imagingorders/patient/1")
        self.assertIn("Line one\nLine two", page)
        self.assertEqual(page.count("white-space:pre-line"), 2)         # findings and impression are both shown with their line breaks

    def test_a_picture_id_that_is_not_a_number_is_ignored_and_a_bad_one_is_refused(self):
        oid = self.order()
        asst = self.login("asst")
        self.post(asst, f"/imagingorders/{oid}/perform", {"file_id": "abc"})
        self.assertEqual(self.sql("SELECT status, file_id FROM imaging_orders")[0]["status"], "performed")
        oid2 = self.order(self.mk(code="B", name="Beta"))
        r = self.post(asst, f"/imagingorders/{oid2}/perform", {"file_id": "99999"}, follow_redirects=True)
        self.assertIn("That picture was not found for this person.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT status FROM imaging_orders WHERE id = ?", oid2)[0]["status"], "ordered")

    def test_the_person_who_wrote_a_report_is_not_offered_the_check(self):
        oid = self.reported()
        self.assertNotIn(f"/imagingorders/{oid}/verify", self.page(self.login("dent"), "/imagingorders"))
        self.assertIn("A different person must check this report.", self.page(self.login("dent"), "/imagingorders"))
        self.assertIn(f"/imagingorders/{oid}/verify", self.page(self.login("asst"), "/imagingorders"))

    def test_checking_your_own_report_through_the_page_is_refused_with_its_reason(self):
        oid = self.reported()
        r = self.post(self.login("dent"), f"/imagingorders/{oid}/verify", {}, follow_redirects=True)
        self.assertIn("A different person must check the report.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT status FROM imaging_orders")[0]["status"], "reported")

    def test_an_empty_report_shows_its_reason(self):
        oid = self.performed()
        r = self.post(self.login("dent"), f"/imagingorders/{oid}/report", {"findings": "", "impression": "X"}, follow_redirects=True)
        self.assertIn("Enter the findings.", r.get_data(as_text=True))
        self.assertEqual(self.sql("SELECT status FROM imaging_orders")[0]["status"], "performed")

    def test_a_manager_corrects_through_the_page_and_the_old_report_shows_on_the_persons_page(self):
        oid = self.verified()
        self.post(self.login("mgr"), f"/imagingorders/{oid}/correct", {"findings": "Cyst at 46", "impression": "Cyst", "reason": "Missed first time"})
        page = self.page(self.login("dent"), "/imagingorders/patient/1")
        self.assertIn("Cyst at 46", page)
        self.assertIn("No bone loss seen.", page)
        self.assertIn("Missed first time", page)

    def test_a_dentist_gets_no_correct_button_and_the_correct_route_is_closed_to_them(self):
        oid = self.verified()
        dent = self.login("dent")
        self.assertNotIn(f"/imagingorders/{oid}/correct", self.page(dent, "/imagingorders/patient/1"))
        self.assertEqual(self.post(dent, f"/imagingorders/{oid}/correct", {"findings": "N", "impression": "N", "reason": "Because"}).status_code, 403)
        self.assertEqual(self.row(oid)["findings"], "No bone loss seen.")

    def test_words_typed_by_staff_are_shown_as_plain_text(self):
        oid = self.verified(indication="<u>why</u>")
        self.post(self.login("mgr"), f"/imagingorders/{oid}/correct",
                  {"findings": "<script>x()</script>", "impression": "<b>bold</b>", "reason": "<img src=x onerror=y()>"})
        page = self.page(self.login("mgr"), "/imagingorders/patient/1")
        for raw in ("<script>x()", "<b>bold</b>", "<img src=x", "<u>why</u>"):
            self.assertNotIn(raw, page)
        self.assertIn("&lt;script&gt;", page)

    def test_an_exam_name_with_markup_is_shown_as_plain_text(self):
        self.mk(code="XS", name="<i>Odd</i> name")
        page = self.page(self.login("dent"), "/imagingorders/patient/1")
        self.assertNotIn("<i>Odd</i>", page)
        self.assertIn("&lt;i&gt;Odd&lt;/i&gt;", page)

    def test_a_cancel_through_the_page_works_and_a_done_one_needs_a_manager(self):
        oid = self.order()
        self.post(self.login("dent"), f"/imagingorders/{oid}/cancel", {"reason": ""})
        self.assertEqual(self.sql("SELECT status FROM imaging_orders")[0]["status"], "cancelled")
        oid2 = self.performed(eid=self.mk(code="B", name="Beta"), pid=2)
        r = self.post(self.login("dent"), f"/imagingorders/{oid2}/cancel", {"reason": "Wrong person"}, follow_redirects=True)
        self.assertIn("Only a manager can cancel an exam after it is done.", r.get_data(as_text=True))
        self.post(self.login("mgr"), f"/imagingorders/{oid2}/cancel", {"reason": "Wrong person"})
        self.assertEqual(self.sql("SELECT status FROM imaging_orders WHERE id = ?", oid2)[0]["status"], "cancelled")

    def test_only_a_manager_is_offered_the_cancel_form_after_the_exam_is_done(self):
        oid = self.performed()
        self.assertNotIn('name="reason"', self.page(self.login("dent"), "/imagingorders"))
        self.assertIn(f"/imagingorders/{oid}/cancel", self.page(self.login("mgr"), "/imagingorders"))

    def test_a_change_goes_back_to_where_it_was_made(self):
        a = self.order(self.mk(code="A", name="Alpha"))
        b = self.order(self.mk(code="B", name="Beta"))
        asst = self.login("asst")
        r = self.post(asst, f"/imagingorders/{a}/perform", {"from": "patient"})
        self.assertTrue(r.headers["Location"].endswith("/imagingorders/patient/1"), r.headers["Location"])
        r = self.post(asst, f"/imagingorders/{b}/perform", {})
        self.assertTrue(r.headers["Location"].endswith("/imagingorders"), r.headers["Location"])
        r = self.post(asst, "/imagingorders/patient/1/order", {"exam_id": "99999"})
        self.assertTrue(r.headers["Location"].endswith("/imagingorders/patient/1"), r.headers["Location"])
        r = self.post(self.login("mgr"), "/imagingorders/setup/save", {"code": "X", "name": "Ex", "modality": "ct", "price": "1"})
        self.assertTrue(r.headers["Location"].endswith("/imagingorders/setup"), r.headers["Location"])

    def test_a_reported_exam_shows_the_findings_and_the_impression_on_the_persons_page(self):
        self.reported(findings="Radiolucency at the apex of 36.", impression="Periapical lesion.")
        page = self.page(self.login("dent"), "/imagingorders/patient/1")
        self.assertIn("Radiolucency at the apex of 36.", page)
        self.assertIn("Periapical lesion.", page)

    def test_front_desk_cannot_open_or_use_imaging_orders(self):
        oid = self.order()
        desk = self.login("desk")
        for path in ("/imagingorders", "/imagingorders/patient/1"):
            self.assertEqual(desk.get(path).status_code, 403, path)
        for path in ("perform", "report", "verify", "correct", "cancel"):
            self.assertEqual(self.post(desk, f"/imagingorders/{oid}/{path}", {}).status_code, 403, path)
        self.assertEqual(self.post(desk, "/imagingorders/patient/1/order", {}).status_code, 403)

    def test_an_unknown_order_or_person_is_a_404_and_another_clinics_is_too(self):
        dent = self.login("dent")
        self.assertEqual(dent.get("/imagingorders/patient/99999").status_code, 404)
        self.assertEqual(dent.get("/imagingorders/patient/3").status_code, 404)
        self.assertEqual(self.post(dent, "/imagingorders/patient/3/order", {"exam_id": "1"}).status_code, 404)
        self.assertEqual(self.post(dent, "/imagingorders/99999/perform", {}).status_code, 404)
        oid = self.order()
        self.assertEqual(self.post(self.login("mgr2"), f"/imagingorders/{oid}/perform", {}).status_code, 404)

    def test_the_worklist_shows_nothing_from_another_clinic(self):
        self.order()
        self.assertNotIn("Ama Mensah", self.page(self.login("mgr2"), "/imagingorders"))

    def test_the_links_show_for_clinical_staff_only(self):
        self.assertIn('href="/imagingorders"', self.page(self.login("dent"), "/"))
        self.assertNotIn('href="/imagingorders"', self.page(self.login("desk"), "/"))
        self.assertIn("/imagingorders/patient/1", self.page(self.login("dent"), "/patients/1"))
        self.assertNotIn("/imagingorders/patient/1", self.page(self.login("desk"), "/patients/1"))

    def test_only_a_manager_is_shown_the_link_to_the_set_up_page(self):
        self.assertNotIn("/imagingorders/setup", self.page(self.login("dent"), "/imagingorders"))
        self.assertIn("/imagingorders/setup", self.page(self.login("mgr"), "/imagingorders"))


if __name__ == "__main__":
    unittest.main()
