"""The patient list import, fed the kind of file a real Ghanaian clinic has.

Families share one phone, Excel drops the leading zero, numbers come with spaces, brackets and dashes, dates arrive day
first, and some rows are simply wrong. The import must keep every real person, say plainly which rows it could not read,
and show a preview that matches what confirming then does.
"""
import json
import tempfile
import time
import unittest
from pathlib import Path

from dental_os import create_app, db as dbmod
from dental_os.services import dataio


class MessyImport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "DATABASE": str(Path(self.tmp.name) / "t.sqlite"), "SECRET_KEY": "test"})
        self.db = dbmod.connect(self.app.config["DATABASE"])
        self.db.execute("INSERT INTO clinics(name, whatsapp, country, currency, timezone, payment_methods) VALUES "
                        "('C', '+233500000000', 'GH', 'GHS', 'Africa/Accra', 'cash')")
        self.db.execute("INSERT INTO users(clinic_id, username, display_name, role, password_hash) VALUES (1, 'm', 'M', 'manager', 'x')")
        self.db.commit()
        self.clinic = self.db.execute("SELECT * FROM clinics WHERE id = 1").fetchone()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def run_import(self, text):
        batch = dataio.stage(self.db, self.clinic, 1, text)
        self.db.commit()
        _row, payload = dataio.get_batch(self.db, 1, batch)
        counts = (len(payload["rows"]), len(payload["errors"]), len(payload["duplicates"]))
        added, skipped = dataio.commit(self.db, self.clinic, 1, batch)
        self.db.commit()
        return batch, counts, (added, skipped)

    def names(self):
        return sorted(f"{r['first_name']} {r['last_name']}" for r in self.db.execute("SELECT * FROM patients"))

    # -- families -------------------------------------------------------------------------------------------------
    def test_a_family_sharing_one_phone_is_all_imported(self):
        text = ("First Name,Last Name,Phone\nAma,Mensah,0244123456\nKofi,Mensah,0244123456\nEsi,Mensah,024 412 3456\n")
        _b, counts, result = self.run_import(text)
        self.assertEqual(counts, (3, 0, 0))
        self.assertEqual(result, (3, 0))
        self.assertEqual(self.names(), ["Ama Mensah", "Esi Mensah", "Kofi Mensah"])

    def test_a_new_relative_of_an_existing_patient_is_not_a_duplicate(self):
        self.db.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Ama', 'Mensah', '+233244123456')")
        self.db.commit()
        text = "First Name,Last Name,Phone\nKofi,Mensah,0244123456\nAma,Mensah,0244123456\n"
        _b, counts, result = self.run_import(text)
        self.assertEqual(counts, (1, 0, 1), "Kofi is new, Ama is already on file")
        self.assertEqual(result, (1, 0))
        self.assertEqual(self.names(), ["Ama Mensah", "Kofi Mensah"])

    def test_the_same_person_twice_in_the_file_is_added_once_and_reported(self):
        text = "First Name,Last Name,Phone\nAma,Mensah,0244123456\nama ,MENSAH,244123456\n"
        _b, counts, result = self.run_import(text)
        self.assertEqual(counts, (1, 0, 1))
        self.assertEqual(result, (1, 0))

    def test_same_name_and_birth_date_on_a_new_number_is_the_same_person(self):
        self.db.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES "
                        "(1, 'Ama', 'Mensah', '+233244123456', '1990-04-23')")
        self.db.commit()
        text = "First Name,Last Name,Phone,DOB\nAma,Mensah,0501234567,23/04/1990\n"
        _b, counts, result = self.run_import(text)
        self.assertEqual(counts, (0, 0, 1))

    def test_two_people_with_a_common_name_and_different_phones_are_both_kept(self):
        text = "First Name,Last Name,Phone\nKwame,Asante,0244000001\nKwame,Asante,0244000002\n"
        _b, counts, result = self.run_import(text)
        self.assertEqual(counts, (2, 0, 0))
        self.assertEqual(result, (2, 0))

    # -- messy numbers and dates ----------------------------------------------------------------------------------
    def test_every_way_of_writing_a_ghana_number_ends_up_the_same(self):
        shapes = ["0244123456", "244123456", "024 412 3456", "024-412-3456", "(024) 412 3456", "+233 24 412 3456",
                  "233244123456", "00233244123456"]
        for i, shape in enumerate(shapes):
            text = f"First Name,Last Name,Phone\nP{i},Same,\"{shape}\"\n"
            result = dataio.analyse(self.db, self.clinic, text)
            self.assertEqual([r["data"]["phone"] for r in result["rows"]], ["+233244123456"], shape)

    def test_unreadable_rows_are_listed_by_line_and_do_not_stop_the_good_ones(self):
        text = ("First Name,Last Name,Phone,DOB\n"
                "Good,One,0244000001,23/04/1990\n"
                "No,Phone,,\n"
                "Letter,Oh,0244 123 4OO,\n"
                "Short,Number,0244123,\n"
                ",NoFirst,0244000002,\n"
                "Bad,Date,0244000003,31/02/1990\n"
                "Two,Digit,0244000004,23/04/90\n"
                "Good,Two,0244000005,\n")
        result = dataio.analyse(self.db, self.clinic, text)
        self.assertEqual([r["data"]["first_name"] for r in result["rows"]], ["Good", "Good"])
        self.assertEqual([e["line"] for e in result["errors"]], [3, 4, 5, 6, 7, 8])
        for e in result["errors"]:
            self.assertTrue(e["problems"], e)

    def test_a_day_first_date_is_read_day_first(self):
        result = dataio.analyse(self.db, self.clinic, "First Name,Last Name,Phone,DOB\nA,B,0244000001,03/04/1990\n")
        self.assertEqual(result["rows"][0]["data"]["dob"], "1990-04-03")

    # -- file shapes ----------------------------------------------------------------------------------------------
    def test_semicolon_tab_and_byte_order_mark_files_are_read(self):
        for sep in (";", "\t", ","):
            text = "﻿" + sep.join(["Given Name", "Surname", "Mobile"]) + "\n" + sep.join(["Ama", "Mensah", "0244123456"]) + "\n"
            result = dataio.analyse(self.db, self.clinic, text)
            self.assertEqual(len(result["rows"]), 1, repr(sep))

    def test_extra_columns_short_rows_and_blank_lines_are_tolerated(self):
        text = ("First Name,Last Name,Phone,Insurance No,Notes\n"
                "Ama,Mensah,0244123456,ABC123,\"Likes mornings, no pain\"\n"
                "\n"
                "Kofi,Mensah,0244123457\n"
                ",,,,\n")
        result = dataio.analyse(self.db, self.clinic, text)
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(result["rows"][0]["data"]["notes"], "Likes mornings, no pain")
        self.assertEqual(result["errors"], [])

    def test_names_keep_their_spelling_apostrophes_and_hyphens(self):
        text = "First Name,Last Name,Phone\nNana Yaa,Owusu-Ansah,0244000001\nKofi,D'Souza,0244000002\nEsé,Añor,0244000003\n"
        _b, counts, result = self.run_import(text)
        self.assertEqual(self.names(), ["Esé Añor", "Kofi D'Souza", "Nana Yaa Owusu-Ansah"])

    # -- safety ---------------------------------------------------------------------------------------------------
    def test_permission_to_message_is_never_imported(self):
        self.run_import("First Name,Last Name,Phone\nAma,Mensah,0244123456\n")
        row = self.db.execute("SELECT reminders_ok, offers_ok FROM patients").fetchone()
        self.assertEqual((row[0], row[1]), (0, 0))

    def test_an_import_can_be_confirmed_only_once_and_the_list_is_wiped_afterwards(self):
        batch, _c, _r = self.run_import("First Name,Last Name,Phone\nAma,Mensah,0244123456\n")
        with self.assertRaises(ValueError):
            dataio.commit(self.db, self.clinic, 1, batch)
        self.db.rollback()
        payload = self.db.execute("SELECT payload FROM import_batches WHERE id = ?", (batch,)).fetchone()[0]
        self.assertNotIn("0244123456", payload)
        self.assertNotIn("233244123456", payload)
        self.assertNotIn("Mensah", payload)

    def test_a_cancelled_import_adds_nothing(self):
        batch = dataio.stage(self.db, self.clinic, 1, "First Name,Last Name,Phone\nAma,Mensah,0244123456\n")
        self.db.commit()
        dataio.cancel(self.db, self.clinic, 1, batch)
        self.db.commit()
        self.assertEqual(self.names(), [])

    def test_spreadsheet_formulas_in_names_are_stored_as_text_and_neutralised_on_export(self):
        self.run_import("First Name,Last Name,Phone\n=HYPERLINK(\"http://evil.example\"),Test,0244123456\n")
        stored = self.db.execute("SELECT first_name FROM patients").fetchone()[0]
        self.assertTrue(stored.startswith("="))
        self.assertFalse(dataio._safe_cell(stored).startswith("="))

    # -- a whole clinic's list ------------------------------------------------------------------------------------
    def test_five_hundred_messy_rows_preview_and_confirm_agree_and_finish_quickly(self):
        lines = ["First Name,Last Name,Mobile Number,Date of Birth,Sex"]
        shapes = ["0244{:06d}", "244{:06d}", "024 4{:06d}", "+233 24 4{:06d}", "(024) 4{:06d}", "0244-{:06d}"]
        families = 0
        for i in range(450):
            family = i // 3                        # three people share every phone: 150 phones, 450 people
            phone = shapes[family % len(shapes)].format(family)
            lines.append(f"Person{i},Family{family},{phone},{(i % 28) + 1:02d}/{(i % 12) + 1:02d}/{1950 + i % 60},{'F' if i % 2 else 'M'}")
        for i in range(30):
            lines.append(f"Broken{i},Row{i},not a number,,")
        for i in range(20):
            lines.append(f"Person{i},Family{i // 3},{shapes[(i // 3) % len(shapes)].format(i // 3)},,")      # 20 repeats of people above
        started = time.time()
        _b, counts, result = self.run_import("\n".join(lines) + "\n")
        took = time.time() - started
        self.assertEqual(counts, (450, 30, 20))
        self.assertEqual(result, (450, 0))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM patients").fetchone()[0], 450)
        self.assertLess(took, 10, f"500 rows took {took:.1f}s")


if __name__ == "__main__":
    unittest.main()
