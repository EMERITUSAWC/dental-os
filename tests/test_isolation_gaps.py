"""Clinic isolation, the parts the page crawl in test_v56 does not reach.

That crawl signs in as another clinic's manager and opens pages. These checks go the other ways in: the keyed programs API,
the FHIR feed, patient files and X-ray previews, and a signed-in person of the same clinic with the wrong job. Pilot rule 4:
no clinic sees another clinic's data. One leak ends a pilot.
"""
import base64
import json
import re
import unittest

from tests.test_v04 import Base, PW
from dental_os.services import apikeys, files as F

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


class Leaks(Base):
    def setUp(self):
        super().setUp()
        self.app.test_cli_runner().invoke(args=["seed-demo", "--clinic-id", "1"])
        conn = self.db()
        rows = conn.execute("SELECT id, last_name, phone FROM patients WHERE clinic_id = 1").fetchall()
        self.c1_ids = [r["id"] for r in rows]
        self.markers = sorted({r["last_name"] for r in rows if len(r["last_name"] or "") >= 5} | {r["phone"] for r in rows})
        self.assertGreater(len(self.c1_ids), 5)
        clinic1 = conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        clinic2 = conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        mgr1 = conn.execute("SELECT id FROM users WHERE username = 'mgr'").fetchone()[0]
        mgr2 = conn.execute("SELECT id FROM users WHERE username = 'mgr2'").fetchone()[0]
        _id, self.key_write2 = apikeys.create(conn, clinic2, mgr2, "two write", "write")
        _id, self.key_fhir2 = apikeys.create(conn, clinic2, mgr2, "two fhir", "fhir")
        _id, self.key_write1 = apikeys.create(conn, clinic1, mgr1, "one write", "write")
        _id, self.key_fhir1 = apikeys.create(conn, clinic1, mgr1, "one fhir", "fhir")
        self.root = self.app.config["FILES_PATH"]
        self.fid = F.save_bytes(conn, clinic1, mgr1, self.c1_ids[0], PNG, "secret-xray.png", "xray", "clinic one only", None, self.root)
        self.fid = self.fid if isinstance(self.fid, int) else self.fid["id"] if hasattr(self.fid, "keys") else self.fid
        conn.commit()
        conn.close()

    def api(self, client, key, method, url, body=None):
        headers = {"Authorization": f"Bearer {key}"}
        if body is not None:
            return getattr(client, method)(url, data=json.dumps(body), headers=headers, content_type="application/json")
        return getattr(client, method)(url, headers=headers)

    def has_marker(self, text):
        return next((m for m in self.markers if m in text), None)

    # -- the keyed programs API ---------------------------------------------------------------------------------------
    def test_a_clinic_two_key_never_sees_clinic_one_through_the_programs_api(self):
        c = self.app.test_client()
        control = self.api(c, self.key_write1, "get", f"/api/v1/patients/{self.c1_ids[0]}")
        self.assertEqual(control.status_code, 200, "clinic one's own key must see its own patient, or this proves nothing")
        leaks = []
        for pid in self.c1_ids:
            for path in (f"/api/v1/patients/{pid}", f"/api/v1/patients/{pid}/balance"):
                r = self.api(c, self.key_write2, "get", path)
                if r.status_code != 404 or self.has_marker(r.get_data(as_text=True)):
                    leaks.append((path, r.status_code))
        listing = self.api(c, self.key_write2, "get", "/api/v1/patients?limit=200")
        self.assertEqual(listing.status_code, 200)
        if self.has_marker(listing.get_data(as_text=True)):
            leaks.append(("/api/v1/patients", "listed clinic one"))
        for path in ("/api/v1/appointments", "/api/v1/appointments?limit=200", "/api/v1/clinic", "/api/v1/providers", "/api/v1/chairs"):
            r = self.api(c, self.key_write2, "get", path)
            if self.has_marker(r.get_data(as_text=True)):
                leaks.append((path, "marker"))
        conn = self.db()
        appts = [r[0] for r in conn.execute("SELECT id FROM appointments WHERE clinic_id = 1")]
        conn.close()
        self.assertTrue(appts)
        for aid in appts:
            r = self.api(c, self.key_write2, "get", f"/api/v1/appointments/{aid}")
            if r.status_code != 404:
                leaks.append((f"/api/v1/appointments/{aid}", r.status_code))
        self.assertEqual(leaks, [])

    def test_a_clinic_two_write_key_cannot_change_clinic_one(self):
        c = self.app.test_client()
        conn = self.db()
        before = [tuple(r) for r in conn.execute("SELECT id, first_name, last_name, phone, notes, status FROM patients WHERE clinic_id = 1 ORDER BY id")]
        appts_before = [tuple(r) for r in conn.execute("SELECT id, status, start_at FROM appointments WHERE clinic_id = 1 ORDER BY id")]
        conn.close()
        for aid in [a[0] for a in appts_before]:
            self.api(c, self.key_write2, "post", f"/api/v1/appointments/{aid}/status", {"status": "complete"})
            self.api(c, self.key_write2, "post", f"/api/v1/appointments/{aid}/status", {"status": "broken", "reason": "cancelled"})
        for pid in self.c1_ids:
            for method in ("post", "put", "patch"):
                self.api(c, self.key_write2, method, f"/api/v1/patients/{pid}", {"notes": "HACKED", "first_name": "Hacked"})
        # a new appointment for a clinic one patient, using clinic two's key
        self.api(c, self.key_write2, "post", "/api/v1/appointments", {"patient_id": self.c1_ids[0], "start": "2030-01-01 09:00", "provider_id": 1, "chair_id": 1})
        conn = self.db()
        after = [tuple(r) for r in conn.execute("SELECT id, first_name, last_name, phone, notes, status FROM patients WHERE clinic_id = 1 ORDER BY id")]
        appts_after = [tuple(r) for r in conn.execute("SELECT id, status, start_at FROM appointments WHERE clinic_id = 1 ORDER BY id")]
        conn.close()
        self.assertEqual(after, before)
        self.assertEqual(appts_after, appts_before)

    def test_a_clinic_two_key_cannot_file_an_image_on_a_clinic_one_patient(self):
        c = self.app.test_client()
        conn = self.db()
        n = conn.execute("SELECT COUNT(*) FROM patient_files WHERE clinic_id = 1").fetchone()[0]
        conn.close()
        for pid in self.c1_ids:
            self.api(c, self.key_write2, "post", "/api/v1/imaging/files",
                     {"station": "1", "file_name": f"p{pid}.png", "data_base64": base64.b64encode(PNG).decode(), "request_id": f"r{pid}"})
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM patient_files WHERE clinic_id = 1").fetchone()[0], n)
        conn.close()

    # -- the FHIR feed ------------------------------------------------------------------------------------------------
    def test_a_clinic_two_fhir_key_never_sees_clinic_one_records(self):
        c = self.app.test_client()
        control = self.api(c, self.key_fhir1, "get", "/api/fhir/R4/Patient?_count=200")
        self.assertEqual(control.status_code, 200)
        self.assertTrue(self.has_marker(control.get_data(as_text=True)), "clinic one's own FHIR key must see its patients")
        leaks = []
        for kind in ("Patient", "Appointment", "Procedure", "AllergyIntolerance", "MedicationRequest", "Coverage", "Practitioner", "Organization"):
            r = self.api(c, self.key_fhir2, "get", f"/api/fhir/R4/{kind}?_count=200")
            if self.has_marker(r.get_data(as_text=True)):
                leaks.append(f"search {kind}")
            for pid in self.c1_ids[:6]:
                r = self.api(c, self.key_fhir2, "get", f"/api/fhir/R4/{kind}/{pid}")
                if r.status_code == 200 and self.has_marker(r.get_data(as_text=True)):
                    leaks.append(f"read {kind}/{pid}")
        for pid in self.c1_ids:
            r = self.api(c, self.key_fhir2, "get", f"/api/fhir/R4/Patient/{pid}/$everything")
            if r.status_code == 200 and self.has_marker(r.get_data(as_text=True)):
                leaks.append(f"everything {pid}")
        r = self.api(c, self.key_fhir2, "get", "/api/fhir/R4/Patient?family=Mensah&_count=200")
        found = json.loads(r.get_data(as_text=True)).get("entry", [])          # the page address echoes the search, so look at the results only
        if self.has_marker(json.dumps(found)):
            leaks.append("search by surname")
        self.assertEqual(leaks, [])

    def test_keys_stay_in_their_lane(self):
        c = self.app.test_client()
        self.assertEqual(self.api(c, self.key_write1, "get", "/api/fhir/R4/Patient").status_code, 403, "a normal key must not read clinical FHIR")
        self.assertEqual(self.api(c, self.key_fhir1, "post", "/api/fhir/R4/Patient", {}).status_code, 405)
        self.assertIn(self.api(c, "dos_notakey", "get", "/api/v1/patients").status_code, (401, 403))
        self.assertEqual(self.api(c, "", "get", "/api/v1/patients").status_code, 401)

    # -- files and X-rays ---------------------------------------------------------------------------------------------
    def test_clinic_two_cannot_open_clinic_one_files_or_x_rays(self):
        own = self.login("mgr").get(f"/files/{self.fid}")
        self.assertEqual(own.status_code, 200, "clinic one must open its own file, or this proves nothing")
        self.assertEqual(own.data[:4], PNG[:4])
        two = self.login("mgr2")
        for path in (f"/files/{self.fid}", f"/files/{self.fid}/preview.png", f"/files/{self.fid}/viewer"):
            r = two.get(path)
            self.assertIn(r.status_code, (403, 404), path)
            self.assertNotIn(PNG[:8], r.data, path)
        for path in (f"/files/{self.fid}/archive", f"/files/{self.fid}/ai-read", f"/files/{self.fid}/details"):
            r = self.post(two, path, {"note": "HACKED", "kind": "photo"})
            self.assertIn(r.status_code, (302, 403, 404), path)
        conn = self.db()
        row = conn.execute("SELECT archived_at, note, kind FROM patient_files WHERE id = ?", (self.fid,)).fetchone() \
            if "archived_at" in [c[1] for c in conn.execute("PRAGMA table_info(patient_files)")] \
            else conn.execute("SELECT note, kind FROM patient_files WHERE id = ?", (self.fid,)).fetchone()
        conn.close()
        self.assertNotIn("HACKED", [str(x) for x in tuple(row)])
        self.assertIsNone(row[0] if "archived_at" in row.keys() else None)

    def test_a_patient_files_page_of_another_clinic_is_not_found(self):
        two = self.login("mgr2")
        for pid in self.c1_ids:
            self.assertEqual(two.get(f"/patients/{pid}/files").status_code, 404, pid)


class SameClinicWrongJob(Base):
    """Staff of one clinic have different jobs. The front desk must not reach manager-only pages by typing the address."""

    def setUp(self):
        super().setUp()
        self.app.test_cli_runner().invoke(args=["seed-demo", "--clinic-id", "1"])

    def test_the_front_desk_cannot_open_manager_only_pages_or_clinical_records(self):
        mgr, desk = self.login("mgr"), self.login("desk")
        manager_only = []
        for path in ("/reports/takings", "/reports", "/catalogue", "/settings/side-by-side", "/tools/import", "/staff/groups"):
            m = mgr.get(path)
            d = desk.get(path)
            if m.status_code == 200 and d.status_code == 200:
                manager_only.append(path)
        self.assertEqual(manager_only, [], "the front desk opened pages that need a manager")

    def test_the_front_desk_cannot_void_a_payment_or_add_a_discount(self):
        desk = self.login("desk")
        r = self.post(desk, "/payments/1/void", {"reason": "no reason"})
        self.assertEqual(r.status_code, 403)
        r = self.post(desk, "/patients/1/adjustments", {"amount": "50", "direction": "discount", "reason": "discount", "note": "x"})
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
