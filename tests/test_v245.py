"""v0.245: a dental clinic does not see the hospital pages in its menus or on a patient's tabs; a hospital does, and so does a clinic
that has not chosen. A manager of a dental clinic can switch them on. Hiding removes links only: records stay, pages still open for
the same people as before, and switching back shows the records again. All data here is made up."""
from tests.test_v04 import Base
from dental_os.services import facility as F, visits as V

HOSPITAL = {"/wards", "/wards/charges/1", "/pharmacy", "/labtests", "/labtests/patient/1", "/imagingorders", "/imagingorders/patient/1", "/ed",
            "/ed/patient/1", "/theatre", "/theatre/patient/1", "/specialty", "/specialty/patient/1", "/registers",
            "/patients/1/problems", "/nursing", "/nursing/patient/1", "/patients/1/hospital-charges", "/ward-medicines/patient/1",
            "/discharge/patient/1", "/antenatal/patient/1", "/family-planning/patient/1", "/child-welfare/patient/1", "/tb/patient/1",
            "/malaria/patient/1", "/immunisations/patient/1", "/deaths/patient/1", "/blood/patient/1", "/sickle/patient/1",
            "/hiv/patient/1", "/cervical/patient/1", "/wounds/patient/1"}


class Kind(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()
        self.clinic = self.conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def user(self, name):
        return dict(self.conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone())

    def links(self, html):
        import re
        return set(re.findall(r'href="([^"?#]+)', html))

    def nav(self, c):
        """The links of the main menu and of the patient's tabs, as one set."""
        return self.links(self.page(c, "/patients/1"))

    def test_settings_rules_and_activity(self):
        self.assertEqual(F.settings(self.conn, 1), {"kind": "hospital", "hospital_pages": True, "chosen": False})
        for who in ("dent", "asst", "desk"):
            with self.assertRaises(F.FacilityError):
                F.save(self.conn, self.clinic, self.user(who), "dental")
        for bad in ("Dental", "clinic", None, 1):
            with self.assertRaises(F.FacilityError):
                F.save(self.conn, self.clinic, self.user("mgr"), bad)
        self.assertIsNone(self.conn.execute("SELECT * FROM clinic_facility").fetchone())
        m = self.user("mgr")
        F.save(self.conn, self.clinic, m, "dental")
        self.assertEqual(F.settings(self.conn, 1), {"kind": "dental", "hospital_pages": False, "chosen": True})
        F.save(self.conn, self.clinic, m, "dental", True)
        self.assertTrue(F.hospital_on(self.conn, 1))
        F.save(self.conn, self.clinic, m, "dental", "1")                   # only a real tick from the form counts
        self.assertFalse(F.hospital_on(self.conn, 1))
        F.save(self.conn, self.clinic, m, "hospital", False)                # a hospital always has its pages
        self.assertEqual(F.settings(self.conn, 1)["hospital_pages"], True)
        self.assertTrue(F.hospital_on(self.conn, 2))                        # the other clinic is untouched
        self.conn.commit()
        self.assertEqual([r[0] for r in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'clinic.kind' ORDER BY id")],
                         ["dental, hospital pages off", "dental, hospital pages on", "dental, hospital pages off", "hospital, hospital pages on"])
        for sql in ("UPDATE clinic_facility SET hospital_pages = 0", "UPDATE clinic_facility SET kind = 'clinic'",
                    "UPDATE clinic_facility SET hospital_pages = 2"):
            with self.assertRaises(Exception, msg=sql):
                self.conn.execute(sql)
            self.conn.rollback()

    def test_a_dental_clinic_hides_the_hospital_pages_and_keeps_its_records(self):
        vid = V.arrive(self.conn, self.clinic, 1, 1, "inpatient")
        self.conn.commit()
        dent = self.login("dent")
        before = self.nav(dent)
        self.assertEqual(HOSPITAL - before, set())                                     # not chosen yet: everything shows
        mgr = self.login("mgr")
        self.assertIn("/settings/kind", self.page(mgr, "/settings"))
        self.assertIn("Not chosen yet", self.page(mgr, "/settings/kind"))
        self.post(mgr, "/settings/kind", {"kind": "dental"})
        self.assertEqual(F.settings(self.conn, 1)["kind"], "dental")
        after = self.nav(dent)
        self.assertEqual(after, before - HOSPITAL)                                     # the hospital links go, and nothing else
        for keep in ("/patients/1/medical", "/patients/1/chart", "/patients/1/ortho", "/patients/1/implants"):
            self.assertIn(keep, after)
        self.assertNotIn("/wards", self.links(self.page(dent, "/")))
        self.assertEqual(dent.get("/wards").status_code, 200)                          # the page itself still opens
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM visits WHERE id = ?", (vid,)).fetchone())
        self.assertEqual(self.login("desk").get("/hiv/patient/1").status_code, 403)    # the old checks are unchanged
        self.post(mgr, "/settings/kind", {"kind": "dental", "hospital_pages": "1"})
        self.assertEqual(self.nav(dent), before)
        self.post(mgr, "/settings/kind", {"kind": "hospital"})
        self.assertEqual(self.nav(dent), before)
        self.assertNotIn("/settings/kind", self.links(self.page(self.login("mgr2"), "/settings")) - {"/settings/kind"})
        self.assertTrue(F.hospital_on(self.conn, 2))

    def test_only_a_manager_opens_the_page_and_bad_input_is_refused(self):
        self.assertEqual(self.login("dent").get("/settings/kind").status_code, 403)
        mgr = self.login("mgr")
        r = self.post(mgr, "/settings/kind", {"kind": "<b>x</b>"}, follow_redirects=True)
        self.assertIn("Pick a dental clinic or a hospital.", r.get_data(as_text=True))
        self.assertIsNone(self.conn.execute("SELECT * FROM clinic_facility").fetchone())

    def test_the_command_line_can_set_the_kind(self):
        r = self.app.test_cli_runner().invoke(args=["create-clinic", "--name", "Demo Dental", "--country", "GH", "--kind", "dental"])
        self.assertIn("dental", r.output)
        cid = self.conn.execute("SELECT id FROM clinics WHERE name = 'Demo Dental'").fetchone()[0]
        self.assertFalse(F.hospital_on(self.conn, cid))
        r = self.app.test_cli_runner().invoke(args=["create-clinic", "--name", "Demo Hospital", "--country", "GH", "--kind", "hospital"])
        cid = self.conn.execute("SELECT id FROM clinics WHERE name = 'Demo Hospital'").fetchone()[0]
        self.assertTrue(F.hospital_on(self.conn, cid))
        self.assertNotEqual(self.app.test_cli_runner().invoke(args=["create-clinic", "--name", "X", "--country", "GH", "--kind", "spa"]).exit_code, 0)
