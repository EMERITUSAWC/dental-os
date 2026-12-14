"""v0.113: imaging report templates. A manager keeps wording per exam (a name, findings and an impression). Whoever writes a report can open it on
its own page and start from one of the exam's templates that is in use; the report is still typed, saved and checked by someone else as before.
Service rules first, then the pages."""
from tests.test_v04 import Base
from dental_os.services import imagingorders as IO

FIND, IMP = "No fracture. Bone height normal for age.", "Normal study."


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        self.other = self.conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        self.opg = IO.save_exam(self.conn, self.clinic, 1, None, "OPG", "Panoramic X-ray", "opg", "0")
        self.pa = IO.save_exam(self.conn, self.clinic, 1, None, "PA", "Periapical X-ray", "xray", "0")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name="mgr"):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def tpl(self, name="Normal OPG", exam=None, findings=FIND, impression=IMP, tid=None, active=True, user="mgr", clinic=None):
        t = IO.save_template(self.conn, clinic or self.clinic, self.user(user), tid, exam or self.opg, name, findings, impression, active=active)
        self.conn.commit()
        return t

    def refused(self, *a, **kw):
        before = [tuple(r) for r in self.conn.execute("SELECT * FROM imaging_report_templates ORDER BY id")]
        with self.assertRaises(IO.ImagingOrderError) as cm:
            self.tpl(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM imaging_report_templates ORDER BY id")], before)
        return str(cm.exception)

    def done(self, exam=None, pid=1):
        oid = IO.place(self.conn, self.clinic, self.user("dent"), pid, exam or self.opg)
        IO.perform(self.conn, self.clinic, self.user("dent"), oid)
        self.conn.commit()
        return oid


class Templates(Svc):
    def test_a_manager_adds_and_changes_a_template(self):
        t = self.tpl()
        r = self.conn.execute("SELECT * FROM imaging_report_templates WHERE id = ?", (t,)).fetchone()
        self.assertEqual((r["clinic_id"], r["exam_id"], r["name"], r["findings"], r["impression"], r["active"]), (1, self.opg, "Normal OPG", FIND, IMP, 1))
        self.tpl(" Normal panoramic ", findings="Changed.", impression="Still normal.", tid=t, active=False, exam=self.pa)
        r = self.conn.execute("SELECT * FROM imaging_report_templates WHERE id = ?", (t,)).fetchone()
        self.assertEqual((r["exam_id"], r["name"], r["findings"], r["impression"], r["active"]), (self.opg, "Normal panoramic", "Changed.", "Still normal.", 0))
        log = [tuple(x) for x in self.conn.execute("SELECT action, object_type, object_id FROM audit_log WHERE action LIKE 'radiology.template.%' ORDER BY id")]
        self.assertEqual(log, [("radiology.template.add", "imaging_report_template", t), ("radiology.template.save", "imaging_report_template", t)])

    def test_the_audit_trail_never_carries_the_wording(self):
        self.tpl(findings="Unique wording xyz", impression="Another phrase qrs")
        details = " ".join(str(r[0]) for r in self.conn.execute("SELECT detail FROM audit_log"))
        self.assertNotIn("xyz", details)
        self.assertNotIn("qrs", details)

    def test_only_a_manager(self):
        self.assertEqual(self.refused(user="dent"), "Only a manager can change report templates.")

    def test_bad_input_is_refused(self):
        self.assertEqual(self.refused(exam=99999), "Pick an exam from the clinic's list.")
        self.assertEqual(self.refused(name="  "), "Give the template a name of up to 80 characters.")
        self.assertEqual(self.refused(name="x" * 81), "Give the template a name of up to 80 characters.")
        self.assertEqual(self.refused(findings=""), "Enter the findings.")
        self.assertEqual(self.refused(findings="x" * 2001), "The findings are too long.")
        self.assertEqual(self.refused(impression=" "), "Enter the impression.")
        self.assertEqual(self.refused(impression="x" * 501), "The impression is too long.")
        self.assertEqual(self.refused(tid=99999), "That template was not found.")
        self.tpl(name="x" * 80, findings="x" * 2000, impression="x" * 500)

    def test_names_are_unique_per_exam_whatever_the_case(self):
        t = self.tpl("Normal")
        self.assertEqual(self.refused("NORMAL"), "That exam already has a template with that name.")
        self.tpl("Normal", exam=self.pa)
        self.tpl("Normal", tid=t, findings="Saved again under its own name.")

    def test_a_changed_template_keeps_its_own_exam_for_the_name_check(self):
        mine = self.tpl("Normal")
        self.tpl("Normal", exam=self.pa)
        self.tpl("Normal", tid=mine, exam=self.pa, findings="Saved again.")           # the exam passed is ignored: the template stays on its own
        self.assertEqual(self.conn.execute("SELECT exam_id FROM imaging_report_templates WHERE id = ?", (mine,)).fetchone()[0], self.opg)

    def test_another_clinics_exam_or_template_is_not_found(self):
        t = self.tpl()
        mgr2 = self.user("mgr2")
        with self.assertRaises(IO.ImagingOrderError) as cm:
            IO.save_template(self.conn, self.other, mgr2, None, self.opg, "Mine", FIND, IMP)
        self.assertEqual(str(cm.exception), "Pick an exam from the clinic's list.")
        with self.assertRaises(IO.ImagingOrderError) as cm:
            IO.save_template(self.conn, self.other, mgr2, t, None, "Mine", FIND, IMP)
        self.assertEqual(str(cm.exception), "That template was not found.")
        self.assertEqual(IO.templates(self.conn, 2), [])

    def test_the_list_by_exam_and_in_use(self):
        a = self.tpl("B normal")
        b = self.tpl("A caries", exam=self.pa)
        c = self.tpl("A fracture", active=False)
        self.assertEqual([t["id"] for t in IO.templates(self.conn, 1)], [c, a, b])          # Panoramic before Periapical, then by name
        self.assertEqual([t["id"] for t in IO.templates(self.conn, 1, self.opg)], [c, a])
        self.assertEqual([t["id"] for t in IO.templates(self.conn, 1, self.opg, active_only=True)], [a])


class StartFrom(Svc):
    def test_a_template_of_the_orders_exam_fills_the_report(self):
        t = self.tpl()
        order = IO.get_order(self.conn, 1, self.done())
        s = IO.start_from(self.conn, 1, order, t)
        self.assertEqual((s["findings"], s["impression"], s["template"]["id"]), (FIND, IMP, t))

    def test_another_exams_or_unused_or_unknown_template_gives_an_empty_report(self):
        other_exam = self.tpl(exam=self.pa)
        unused = self.tpl("Old", active=False)
        order = IO.get_order(self.conn, 1, self.done())
        for t in (other_exam, unused, 99999, None, "1"):
            self.assertEqual(IO.start_from(self.conn, 1, order, t), {"findings": "", "impression": "", "template": None}, t)

    def test_another_clinic_cannot_use_the_template(self):
        t = self.tpl()
        order = dict(IO.get_order(self.conn, 1, self.done()))
        self.assertIsNone(IO.start_from(self.conn, 2, order, t)["template"])


class Pages(Svc):
    def test_a_manager_adds_a_template_from_the_page(self):
        mgr = self.login("mgr")
        self.post(mgr, "/imagingorders/templates/save", {"exam_id": str(self.opg), "name": "Normal OPG", "findings": FIND, "impression": IMP})
        page = self.page(mgr, "/imagingorders/templates")
        for word in ("Report templates", "Normal OPG", FIND, "Panoramic X-ray"):
            self.assertIn(word, page)
        self.assertIn("/imagingorders/templates", self.page(mgr, "/imagingorders/setup"))

    def test_others_cannot_open_or_save_templates(self):
        dent = self.login("dent")
        self.assertNotEqual(dent.get("/imagingorders/templates").status_code, 200)
        self.post(dent, "/imagingorders/templates/save", {"exam_id": str(self.opg), "name": "X", "findings": FIND, "impression": IMP})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM imaging_report_templates").fetchone()[0], 0)

    def test_the_report_is_written_from_a_template_and_saved(self):
        t = self.tpl()
        oid = self.done()
        dent = self.login("dent")
        self.assertIn(f"/imagingorders/{oid}/write", self.page(dent, "/imagingorders/patient/1"))
        page = self.page(dent, f"/imagingorders/{oid}/write?template={t}&from=patient")
        self.assertIn(FIND, page)
        self.assertIn("The words below come from the template.", page)
        self.post(dent, f"/imagingorders/{oid}/report", {"from": "patient", "findings": FIND + " Small cyst at 36.", "impression": IMP})
        r = IO.get_order(self.conn, 1, oid)
        self.assertEqual((r["status"], r["findings"]), ("reported", FIND + " Small cyst at 36."))

    def test_the_write_page_without_a_template_is_empty(self):
        oid = self.done()
        page = self.page(self.login("dent"), f"/imagingorders/{oid}/write")
        self.assertNotIn(FIND, page)
        self.assertIn("This exam has no report templates.", page)

    def test_the_write_page_needs_a_done_exam(self):
        oid = IO.place(self.conn, self.clinic, self.user("dent"), 1, self.opg)
        self.conn.commit()
        r = self.login("dent").get(f"/imagingorders/{oid}/write", follow_redirects=True)
        self.assertIn("The exam must be done before a report is written.", r.get_data(as_text=True))

    def test_another_clinics_order_is_not_found(self):
        oid = self.done()
        self.conn.execute("UPDATE imaging_orders SET clinic_id = 2 WHERE id = ?", (oid,))
        self.conn.commit()
        self.assertEqual(self.login("dent").get(f"/imagingorders/{oid}/write").status_code, 404)
