"""v0.91: import tools. Excel workbooks, a copy of Open Dental's own database, duplicate checks against the records already here,
a count that accounts for every row, an error report to download, and the uploaded file's fingerprint in the activity log.
All the people and numbers here are made up."""
import datetime
import gzip
import io
import re
import zipfile
from unittest import mock

from tests.test_v04 import Base
from tests.test_v48 import OPEN_DENTAL, PLAIN, zipped
from dental_os.services import migrate as MI

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def serial(day, base=datetime.date(1899, 12, 30)):
    return (datetime.date.fromisoformat(day) - base).days


def xlsx(sheets, date1904=False, extra=None):
    """A small real workbook. sheets: {name: [[cell, ...], ...]}. A cell is a str (shared string), ("n", value),
    ("d", serial) with the built-in date style, ("c", serial) with a custom dd/mm/yyyy style, ("i", text) inline, or None."""
    shared = []
    def sst(text):
        if text not in shared:
            shared.append(text)
        return shared.index(text)
    parts = {}
    rels, sheet_tags = [], []
    for n, (name, rows) in enumerate(sheets.items(), start=1):
        xml_rows = []
        for r, row in enumerate(rows, start=1):
            cells = []
            for c, v in enumerate(row):
                ref = (chr(65 + c) if c < 26 else "A" + chr(65 + c - 26)) + str(r)
                if v is None:
                    continue
                if isinstance(v, str):
                    cells.append(f'<c r="{ref}" t="s"><v>{sst(v)}</v></c>')
                elif v[0] == "n":
                    cells.append(f'<c r="{ref}"><v>{v[1]}</v></c>')
                elif v[0] == "d":
                    cells.append(f'<c r="{ref}" s="1"><v>{v[1]}</v></c>')
                elif v[0] == "c":
                    cells.append(f'<c r="{ref}" s="2"><v>{v[1]}</v></c>')
                elif v[0] == "i":
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{v[1]}</t></is></c>')
            xml_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
        parts[f"xl/worksheets/sheet{n}.xml"] = f'<?xml version="1.0" encoding="UTF-8"?><worksheet {NS}><sheetData>{"".join(xml_rows)}</sheetData></worksheet>'
        rels.append(f'<Relationship Id="rId{n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{n}.xml"/>')
        sheet_tags.append(f'<sheet name="{name}" sheetId="{n}" r:id="rId{n}"/>')
    pr = '<workbookPr date1904="1"/>' if date1904 else ""
    parts["xl/workbook.xml"] = f'<?xml version="1.0" encoding="UTF-8"?><workbook {NS}>{pr}<sheets>{"".join(sheet_tags)}</sheets></workbook>'
    parts["xl/_rels/workbook.xml.rels"] = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                           + "".join(rels) + "</Relationships>")
    parts["xl/sharedStrings.xml"] = (f'<?xml version="1.0" encoding="UTF-8"?><sst {NS}>'
                                     + "".join(f"<si><t>{t}</t></si>" for t in shared) + "</sst>")
    parts["xl/styles.xml"] = (f'<?xml version="1.0" encoding="UTF-8"?><styleSheet {NS}><numFmts count="1"><numFmt numFmtId="164" formatCode="dd/mm/yyyy"/></numFmts>'
                              '<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/></cellXfs></styleSheet>')
    parts["[Content_Types].xml"] = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
    parts.update(extra or {})
    return zipped(parts)


BOOK = {
    "Patients": [["Chart Number", "Surname", "First Name", "Mobile", "Date of Birth", "Medical alert"],
                 [("n", 7), "Owusu", "Esi", ("i", "0277001122"), ("d", serial("1988-04-12")), "Latex allergy"],
                 [("n", 8), "Tetteh", "Nii", None, ("c", serial("2001-12-31")), None]],
    "Treatment": [["Patient ID", "Procedure Code", "Description", "Status", "Date", "Fee"],
                  [("n", 7), "EXT", "Extraction", "Done", ("d", serial("2026-10-01")), ("n", 250.5)],
                  [("n", 8), "SCALE", "Scale and polish", "Planned", None, ("n", 180)]],
}

DUMP = r"""-- MySQL dump 10.13  Distrib 5.6.51, for Win64 (x86_64)
-- Host: localhost    Database: opendental
DROP TABLE IF EXISTS `patient`;
CREATE TABLE `patient` (
  `PatNum` bigint(20) NOT NULL AUTO_INCREMENT,
  `LName` varchar(100) DEFAULT '',
  `FName` varchar(100) DEFAULT '',
  `PatStatus` tinyint(4) NOT NULL DEFAULT '0',
  `Birthdate` date NOT NULL DEFAULT '0001-01-01',
  `WirelessPhone` varchar(30) DEFAULT '',
  `MedUrgNote` text,
  PRIMARY KEY (`PatNum`),
  KEY `LName` (`LName`(10))
) ENGINE=MyISAM AUTO_INCREMENT=203 DEFAULT CHARSET=utf8;
LOCK TABLES `patient` WRITE;
INSERT INTO `patient` VALUES (200,'O\'Neil','Kwesi',0,'1979-01-20','0209998877','Takes warfarin; check INR'),(201,'Adjei','Ama ''Maa''',0,'0001-01-01','',NULL),(202,'Gone','Old',4,'0001-01-01','',NULL);
UNLOCK TABLES;
CREATE TABLE `securitylog` (
  `SecurityLogNum` bigint(20) NOT NULL AUTO_INCREMENT,
  `LogText` text,
  PRIMARY KEY (`SecurityLogNum`)
) ENGINE=MyISAM DEFAULT CHARSET=utf8;
INSERT INTO `securitylog` VALUES (1,'Edited; INSERT INTO `patient` VALUES (999,\'Fake\',\'Row\',0,\'2000-01-01\',\'\',NULL); (done)'),(2,_binary 'x');
CREATE TABLE `procedurelog` (
  `ProcNum` bigint(20) NOT NULL AUTO_INCREMENT,
  `PatNum` bigint(20) NOT NULL,
  `ProcDate` date NOT NULL DEFAULT '0001-01-01',
  `ProcFee` double NOT NULL DEFAULT '0',
  `ProcStatus` tinyint(4) NOT NULL DEFAULT '0',
  `CodeNum` bigint(20) NOT NULL,
  `ToothNum` varchar(2) DEFAULT '',
  PRIMARY KEY (`ProcNum`)
) ENGINE=MyISAM DEFAULT CHARSET=utf8;
INSERT INTO `procedurelog` VALUES (5000,200,'2026-09-01',350,2,10,'19'),(5001,201,'2026-10-02',120,1,11,'');
INSERT INTO `procedurelog` VALUES (5002,999,'2026-10-02',120,1,11,'');
INSERT INTO `commlog` (`CommlogNum`,`PatNum`,`CommDateTime`,`Note`) VALUES (70,200,'2026-08-01 11:00:00','Called; left a message (no answer)'),(71,200,'2026-08-02 11:00:00','');
"""


class Move(Base):
    def setUp(self):
        super().setUp()
        self.conn = self.db()

    def tearDown(self):
        self.conn.close()

    def c(self, cid=1):
        return dict(self.conn.execute("SELECT * FROM clinics WHERE id = ?", (cid,)).fetchone())

    def count(self, table, cid=1):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE clinic_id = ?", (cid,)).fetchone()[0]

    def balanced(self, res):
        for c in res["count"]:
            self.assertEqual(c["unaccounted"], 0, c)
            self.assertEqual(c["read"], c["new"] + c["already"] + c["matched"] + c["left_out"] + c["problems"], c)
            self.assertEqual(c["left_out"], sum(c["reasons"].values()))


class ExcelTests(Move):
    def test_a_workbook_is_read_sheet_by_sheet_with_dates(self):
        files = MI.files_in("clinic.xlsx", xlsx(BOOK))
        self.assertEqual([f[0] for f in files], ["Patients (clinic)", "Treatment (clinic)"])
        name, header, rows = files[0]
        self.assertEqual(header, ["Chart Number", "Surname", "First Name", "Mobile", "Date of Birth", "Medical alert"])
        self.assertEqual(rows[0], ["7", "Owusu", "Esi", "0277001122", "1988-04-12", "Latex allergy"])
        self.assertEqual(rows[1][:5], ["8", "Tetteh", "Nii", "", "2001-12-31"])               # the gap where the phone was is kept
        self.assertEqual(files[1][2][0][4:], ["2026-10-01", "250.5"])
        self.assertEqual({f["name"]: f["kind"] for f in MI.describe(files)}, {"Patients (clinic)": "patients", "Treatment (clinic)": "treatment"})
        res = MI.run(self.conn, self.c(), 1, files, notation="fdi", keep=True)
        esi = self.conn.execute("SELECT * FROM patients WHERE first_name = 'Esi'").fetchone()
        self.assertEqual((esi["dob"], esi["phone"]), ("1988-04-12", "+233277001122"))
        self.assertEqual(self.conn.execute("SELECT text FROM patient_alerts WHERE patient_id = ?", (esi["id"],)).fetchone()[0], "Latex allergy")
        nii = self.conn.execute("SELECT * FROM patients WHERE first_name = 'Nii'").fetchone()
        self.assertEqual(nii["dob"], "2001-12-31")                                              # a custom dd/mm/yyyy format is a date too
        self.assertEqual(self.conn.execute("SELECT fee_p FROM procedures WHERE patient_id = ?", (esi["id"],)).fetchone()[0], 25050)
        self.assertEqual(res["counts"]["treatment"], 2)
        self.balanced(res)

    def test_a_sheet_named_sheet1_is_known_by_the_book_name_and_1904_dates(self):
        book = {"Sheet1": [["Patient ID", "First name", "Last name", "Date of birth"], [("n", 1), "Abena", "Ofori", ("d", serial("1995-06-30", datetime.date(1904, 1, 1)))]]}
        files = MI.files_in("patients.xlsx", xlsx(book, date1904=True))
        self.assertEqual(files[0][0], "Sheet1 (patients)")
        self.assertEqual(MI.describe(files)[0]["kind"], "patients")
        self.assertEqual(files[0][2][0][3], "1995-06-30")

    def test_times_and_whole_numbers(self):
        self.assertEqual(MI._serial("45000.5", "date", datetime.date(1899, 12, 30)), "2023-03-15 12:00")
        self.assertEqual(MI._serial("0.375", "time", datetime.date(1899, 12, 30)), "09:00")
        self.assertEqual(MI._number("244556677.0"), "244556677")
        self.assertEqual(MI._number("12.75"), "12.75")
        self.assertEqual(MI._date_style('[$-409]h:mm AM/PM'), "time")
        self.assertEqual(MI._date_style('0.00 "days"'), None)
        self.assertEqual(MI._date_style("yyyy-mm-dd"), "date")
        self.assertEqual(MI._col("AB12"), 27)

    def test_an_empty_sheet_is_passed_over(self):
        files = MI.files_in("clinic.xlsx", xlsx({"Notes": [], "Patients": BOOK["Patients"], "Blank": [[None, ("i", "")]]}))
        self.assertEqual([f[0] for f in files], ["Patients (clinic)"])

    def test_a_workbook_inside_a_zip_with_csv_files(self):
        files = MI.files_in("all.zip", zipped({"book.xlsx": xlsx({"Patients": BOOK["Patients"]}), "balances.csv": "Patient ID,Balance\n7,40\n"}))
        self.assertEqual(sorted(f[0] for f in files), ["Patients (book)", "balances.csv"])
        res = MI.run(self.conn, self.c(), 1, files)
        self.assertEqual((res["counts"]["patients"], res["counts"]["balances"]), (2, 1))

    def test_entity_tricks_and_broken_workbooks_are_refused(self):
        bomb = ('<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
                f'<sst {NS}><si><t>&lol2;</t></si></sst>')
        with self.assertRaises(MI.MigrateError):
            MI.files_in("x.xlsx", xlsx(BOOK, extra={"xl/sharedStrings.xml": bomb}))
        with self.assertRaises(MI.MigrateError):
            MI.files_in("x.xlsx", xlsx(BOOK, extra={"xl/workbook.xml": "<workbook"}))
        with self.assertRaises(MI.MigrateError):
            MI.files_in("x.zip", zipped({"inner.xlsx": "not a zip"}))


def workbook(rows_xml, shared="", styles=None, book_pr=""):
    """A one-sheet workbook with hand-written rows, for the cell types the simple helper above does not make."""
    parts = {"xl/worksheets/sheet1.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet {NS}><sheetData>{rows_xml}</sheetData></worksheet>',
             "xl/sharedStrings.xml": f'<?xml version="1.0" encoding="UTF-8"?><sst {NS}>{shared}</sst>',
             "xl/workbook.xml": (f'<?xml version="1.0" encoding="UTF-8"?><workbook {NS}>{book_pr}<sheets><sheet name="Patients" sheetId="1" r:id="rId1"/></sheets></workbook>')}
    if styles:
        parts["xl/styles.xml"] = styles
    return xlsx({"Patients": [["x"]]}, extra=parts)


class ExcelDetailTests(Move):
    def read(self, data):
        name, header, rows = MI.files_in("b.xlsx", data)[0]
        return header, rows

    def test_rich_text_booleans_errors_missing_strings_and_blank_rows(self):
        shared = "<si><t>Name</t></si><si><t>Flag</t></si><si><r><t>Ama </t></r><r><t>Maa</t></r></si>"
        rows = ('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
                '<row r="4"><c r="A4" t="s"><v>2</v></c><c r="B4" t="b"><v>1</v></c><c r="C4" t="b"><v>0</v></c>'
                '<c r="D4" t="e"><v>#N/A</v></c><c r="E4" t="s"><v>99</v></c></row>')
        header, body = self.read(workbook(rows, shared))
        self.assertEqual(header, ["Name", "Flag"])
        self.assertEqual(body, [[], [], ["Ama Maa", "TRUE", "FALSE", "", ""]])          # two blank rows kept, so line numbers match Excel

    def test_date_and_time_formats_and_numbers_too_big_to_be_whole(self):
        styles = (f'<?xml version="1.0" encoding="UTF-8"?><styleSheet {NS}><numFmts count="2"><numFmt numFmtId="164" formatCode="d mmm"/>'
                  '<numFmt numFmtId="165" formatCode="h:mm"/></numFmts>'
                  '<cellXfs count="4"><xf numFmtId="0"/><xf numFmtId="22"/><xf numFmtId="164"/><xf numFmtId="165"/></cellXfs></styleSheet>')
        rows = ('<row r="1"><c r="A1" t="inlineStr"><is><t>a</t></is></c></row>'
                '<row r="2"><c r="A2" s="1"><v>45000</v></c><c r="B2" s="2"><v>45000</v></c><c r="C2" s="3"><v>0.375</v></c><c r="D2"><v>1E+20</v></c></row>')
        header, body = self.read(workbook(rows, styles=styles))
        self.assertEqual(body, [["2023-03-15", "2023-03-15", "09:00", "1E+20"]])

    def test_a_1904_workbook_may_say_true(self):
        book = {"Sheet1": [["Patient ID", "First name", "Last name", "Date of birth"],
                           [("n", 1), "Abena", "Ofori", ("d", serial("1995-06-30", datetime.date(1904, 1, 1)))]]}
        pr = f'<?xml version="1.0" encoding="UTF-8"?><workbook {NS}><workbookPr date1904="true"/><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>'
        files = MI.files_in("patients.xlsx", xlsx(book, extra={"xl/workbook.xml": pr}))
        self.assertEqual(files[0][2][0][3], "1995-06-30")

    def test_serial_numbers_round_to_the_minute_and_never_say_24_00(self):
        base = datetime.date(1899, 12, 30)
        self.assertEqual(MI._serial("0.5", "date", base), "12:00")                       # a time in a date column has no day
        self.assertEqual(MI._serial("0.3333333333", "time", base), "08:00")              # 479.99999 minutes is 08:00, not 07:59
        self.assertEqual(MI._serial("0.9999999", "time", base), "00:00")
        self.assertEqual(MI._serial("45000.9999999", "date", base), "2023-03-16")        # rounding up to midnight goes to the next day
        self.assertEqual(MI._date_style("d mmm"), "date")
        self.assertEqual(MI._number("1E+20"), "1E+20")

    def test_a_doctype_alone_is_refused(self):
        dtd = f'<?xml version="1.0"?><!DOCTYPE sst SYSTEM "http://example.invalid/x.dtd"><sst {NS}><si><t>x</t></si></sst>'
        with self.assertRaises(MI.MigrateError):
            MI.files_in("x.xlsx", xlsx(BOOK, extra={"xl/sharedStrings.xml": dtd}))

    def test_a_zip_that_unpacks_to_far_more_than_it_weighs_is_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("patients.csv", "ID,First name,Last name\n" + "1,A,B\n" * 20000)
        big = buf.getvalue()
        with mock.patch.object(MI, "MAX_BYTES", 5000):
            self.assertLess(len(big), 5000)
            with self.assertRaisesRegex(MI.MigrateError, "too large once unpacked"):
                MI.files_in("all.zip", big)

    def test_mac_junk_folders_in_a_zip_are_ignored(self):
        csv = "Patient ID,First name,Last name\n1,A,B\n"
        files = MI.files_in("all.zip", zipped({"patients.csv": csv, "__MACOSX/patients.csv": csv.replace("1,A,B", "9,Z,Y")}))
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0][2], [["1", "A", "B"]])


class DatabaseCopyTests(Move):
    def test_open_dental_tables_come_straight_from_the_dump(self):
        files = MI.files_in("opendental.sql", DUMP.encode())
        names = sorted(f[0] for f in files)
        self.assertEqual(names, ["commlog (opendental.sql)", "patient (opendental.sql)", "procedurelog (opendental.sql)"])  # securitylog passed over
        pat = next(f for f in files if f[0].startswith("patient"))
        self.assertEqual(pat[1], ["PatNum", "LName", "FName", "PatStatus", "Birthdate", "WirelessPhone", "MedUrgNote"])
        self.assertEqual(len(pat[2]), 3)                                                     # the fake row inside the log text is not a row
        self.assertEqual(pat[2][0][1], "O'Neil")
        self.assertEqual(pat[2][1][2], "Ama 'Maa'")
        self.assertEqual(pat[2][1][6], "")                                                   # NULL
        self.assertTrue(all(f["source"] == "opendental" and not f["missing"] for f in MI.describe(files)))
        res = MI.run(self.conn, self.c(), 1, files, notation="universal", keep=True)
        kwesi = self.conn.execute("SELECT * FROM patients WHERE last_name = 'O''Neil'").fetchone()
        self.assertEqual((kwesi["dob"], kwesi["phone"]), ("1979-01-20", "+233209998877"))
        self.assertEqual(self.conn.execute("SELECT tooth FROM procedures WHERE patient_id = ? AND status = 'done'", (kwesi["id"],)).fetchone()[0], 36)
        self.assertEqual(res["counts"]["patients"], 2)
        self.assertEqual(res["skipped"]["Deleted in the old system"], 1)
        self.assertEqual(res["counts"]["notes"], 1)
        self.assertEqual(res["skipped"]["Notes with no words in them"], 1)
        self.assertEqual(res["problem_total"], 1)                                            # the procedure for patient 999
        self.balanced(res)

    def test_compressed_copy_and_a_copy_in_a_zip(self):
        a = MI.files_in("od.sql.gz", gzip.compress(DUMP.encode()))
        b = MI.files_in("od.zip", zipped({"backup/opendental.sql": DUMP}))
        self.assertEqual([f[1:] for f in sorted(a)], [f[1:] for f in sorted(b)])

    def test_insert_ignore_null_in_any_case_and_character_set_introducers(self):
        dump = ("CREATE TABLE `patient` (\n  `PatNum` bigint(20) NOT NULL,\n  `LName` varchar(100) DEFAULT '',\n  `FName` varchar(100) DEFAULT ''\n) ENGINE=MyISAM;\n"
                "INSERT IGNORE INTO `patient` VALUES (1,'Mensah','Ama');\n"
                "INSERT INTO `patient` VALUES (2,_utf8mb4'Boadu',null);\n")
        files = MI.files_in("c.sql", dump.encode())
        self.assertEqual(files, [("patient (c.sql)", ["PatNum", "LName", "FName"], [["1", "Mensah", "Ama"], ["2", "Boadu", ""]])])

    def test_a_copy_with_none_of_the_tables_is_refused(self):
        with self.assertRaisesRegex(MI.MigrateError, "No Open Dental tables"):
            MI.files_in("c.sql", b"CREATE TABLE `other` (\n  `a` int\n);\nINSERT INTO `other` VALUES (1);\n")

    def test_a_compressed_copy_is_known_by_its_first_bytes_not_its_name(self):
        files = MI.files_in("copy.bin", gzip.compress(DUMP.encode()))
        self.assertIn("patient (copy.bin)", [f[0] for f in files])

    def test_a_compressed_copy_is_read_with_a_limit_and_refused_when_too_big(self):
        reads = []
        real = gzip.GzipFile

        class Spy(real):
            def read(self, size=-1):
                reads.append(size)
                return super().read(size)
        with mock.patch.object(MI.gzip, "GzipFile", Spy):
            MI.files_in("c.sql.gz", gzip.compress(DUMP.encode()))
        self.assertEqual(reads, [MI.MAX_BYTES * 3 + 1])
        bomb = gzip.compress(b"-- padding\n" * 20000)
        with mock.patch.object(MI, "MAX_BYTES", 5000):
            self.assertLess(len(bomb), 5000)
            with self.assertRaisesRegex(MI.MigrateError, "too large once unpacked"):
                MI.files_in("c.sql.gz", bomb)

    def test_damaged_copies_are_refused(self):
        with self.assertRaises(MI.MigrateError):
            MI.files_in("od.sql", DUMP[:DUMP.index("(201,")].encode())                       # stops part way
        with self.assertRaises(MI.MigrateError):
            MI.files_in("od.sql", b"CREATE TABLE `other` (\n  `x` int\n) ENGINE=MyISAM;\nINSERT INTO `other` VALUES (1);\n")
        with self.assertRaises(MI.MigrateError):
            MI.files_in("od.sql", b"INSERT INTO `patient` VALUES (1,'a' 'b');")
        with self.assertRaises(MI.MigrateError):
            MI.files_in("od.sql.gz", b"\x1f\x8b broken")
        with self.assertRaises(MI.MigrateError):                                         # a quote that never closes
            MI.files_in("od.sql", b"CREATE TABLE `patient` (\n  `PatNum` int,\n  `LName` text\n) ENGINE=MyISAM;\nINSERT INTO `patient` VALUES (1,'abc);\n")
        other = MI.files_in("od.sql", DUMP.encode() + b"INSERT INTO `claim` (`ClaimNum`,`PatNum`) VALUES (1,200);\n")
        self.assertFalse(any(f[0].startswith("claim") for f in other))                      # a table Open Dental has but we do not read
        self.assertEqual(MI._sql_value("'a\\nb\\\\c'"), "a\nb\\c")
        self.assertEqual(MI._sql_value("NULL"), "")


class DuplicateTests(Move):
    def people(self, rows):
        text = "Patient ID,First name,Last name,Mobile,Date of birth,Medical alert\n" + "".join(",".join(r) + "\n" for r in rows)
        return MI.files_in("patients.csv", text.encode())

    def test_the_same_person_is_linked_not_doubled(self):
        files = self.people([("P1", "AMA", "mensah", "0201112223", "01/05/1990", "Asthma")])
        files += MI.files_in("treatment.csv", b"Patient ID,Code,Description,Status,Date,Fee\nP1,EXAM,Check-up,Done,01/10/2026,50\n")
        before = self.count("patients")
        res = MI.run(self.conn, self.c(), 1, files, keep=True)
        self.assertEqual(self.count("patients"), before)
        self.assertEqual((res["matched"], res["counts"]["patients"], res["possible"]), (1, 0, []))
        self.assertEqual(self.conn.execute("SELECT patient_id FROM procedures WHERE clinic_id = 1").fetchone()[0], 1)  # on Ama's own record
        self.assertEqual(self.conn.execute("SELECT text FROM patient_alerts WHERE patient_id = 1").fetchone()[0], "Asthma")
        self.balanced(res)
        again = MI.run(self.conn, self.c(), 1, self.people([("P1", "Ama", "Mensah", "0201112223", "01/05/1990", "Asthma")]), keep=True)
        self.assertEqual((again["already"]["patients"], again["matched"]), (1, 0))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM patient_alerts WHERE patient_id = 1").fetchone()[0], 1)

    def test_a_blank_phone_on_either_side_still_matches(self):
        res = MI.run(self.conn, self.c(), 1, self.people([("P1", "Ama", "Mensah", "", "01/05/1990", "")]))
        self.assertEqual(res["matched"], 1)
        self.conn.execute("UPDATE patients SET phone = '' WHERE id = 1")
        res = MI.run(self.conn, self.c(), 1, self.people([("P1", "Ama", "Mensah", "0559990000", "01/05/1990", "")]))
        self.assertEqual(res["matched"], 1)

    def test_less_certain_matches_are_new_records_listed_for_the_merge_tool(self):
        res = MI.run(self.conn, self.c(), 1, self.people([
            ("P1", "Ama", "Mensah", "0559990000", "01/05/1990", ""),        # same name and birthday, another phone
            ("P2", "Kofi", "Yeboah", "0201112224", "", ""),                  # same phone and first name as patient 2
            ("P3", "Akos", "Young", "0201112224", "", ""),                   # same phone, another first name: family, not flagged
            ("P4", "Ama", "Mensah", "", "", "")]), keep=True)               # no birthday: not matched, not flagged
        self.assertEqual((res["matched"], res["counts"]["patients"]), (0, 4))
        pairs = {(self.conn.execute("SELECT first_name || ' ' || last_name FROM patients WHERE id = ?", (p["new"],)).fetchone()[0], p["here"]) for p in res["possible"]}
        self.assertEqual(pairs, {("Ama Mensah", 1), ("Kofi Yeboah", 2)})
        self.assertEqual({(p["file"], p["line"]) for p in res["possible"]}, {("patients.csv", 2), ("patients.csv", 3)})
        self.balanced(res)

    def test_two_records_already_here_or_two_rows_in_the_file_are_never_linked(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Ama', 'Mensah', '', '1990-05-01')")
        res = MI.run(self.conn, self.c(), 1, self.people([("P1", "Ama", "Mensah", "", "01/05/1990", "")]))
        self.assertEqual((res["matched"], res["counts"]["patients"], len(res["possible"])), (0, 1, 2))
        self.conn.execute("DELETE FROM patients WHERE id > 3")
        res = MI.run(self.conn, self.c(), 1, self.people([("Q1", "Yaw", "Boadu", "0244000111", "02/02/1980", ""),
                                                          ("Q2", "Yaw", "Boadu", "0244000111", "02/02/1980", "")]))
        self.assertEqual((res["matched"], res["counts"]["patients"]), (0, 2))                 # two old records for one person: the merge tool decides
        self.assertEqual(len(res["possible"]), 1)

    def test_same_name_and_phone_with_no_birthday_is_flagged_never_linked(self):
        for n, blank in enumerate(("NULL", "''")):
            self.conn.execute("DELETE FROM patients WHERE id > 3")
            self.conn.execute(f"INSERT INTO patients(clinic_id, first_name, last_name, phone, dob) VALUES (1, 'Kojo', 'Bekoe', '+233244000999', {blank})")
            res = MI.run(self.conn, self.c(), 1, self.people([(f"K{n}", "Kojo", "Bekoe", "0244000999", "", "")]), keep=True)
            self.assertEqual((res["matched"], res["counts"]["patients"], len(res["possible"])), (0, 1, 1), blank)

    def test_an_alert_is_cut_at_500_and_never_added_twice(self):
        long_alert = "x" * 600
        MI.run(self.conn, self.c(), 1, self.people([("P1", "Ama", "Mensah", "0201112223", "01/05/1990", long_alert)]), keep=True)
        self.assertEqual(self.conn.execute("SELECT LENGTH(text) FROM patient_alerts WHERE patient_id = 1").fetchone()[0], 500)
        MI.run(self.conn, self.c(), 1, self.people([("P9", "Ama", "Mensah", "0201112223", "01/05/1990", long_alert)]), keep=True)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM patient_alerts WHERE patient_id = 1").fetchone()[0], 1)

    def test_the_other_clinics_and_archived_records_are_never_matched(self):
        self.conn.execute("UPDATE patients SET dob = '1970-01-01' WHERE id = 3")
        res = MI.run(self.conn, self.c(), 1, self.people([("Z", "Zed", "Other", "+12025550147", "01/01/1970", "")]))
        self.assertEqual((res["matched"], res["possible"]), (0, []))
        self.conn.execute("UPDATE patients SET status = 'archived' WHERE id = 1")
        res = MI.run(self.conn, self.c(), 1, self.people([("P1", "Ama", "Mensah", "0201112223", "01/05/1990", "")]))
        self.assertEqual((res["matched"], res["possible"]), (0, []))


class CountTests(Move):
    def test_every_row_is_accounted_for_in_the_old_samples(self):
        for sample in (OPEN_DENTAL, PLAIN):
            res = MI.run(self.conn, self.c(), 1, MI.files_in("x.zip", zipped(sample)))
            self.balanced(res)
        od = {c["kind"]: c for c in MI.run(self.conn, self.c(), 1, MI.files_in("x.zip", zipped(OPEN_DENTAL)))["count"]}
        self.assertEqual((od["patients"]["read"], od["patients"]["new"], od["patients"]["left_out"]), (3, 2, 1))
        self.assertEqual((od["treatment"]["read"], od["treatment"]["left_out"]), (4, 2))
        self.assertEqual(od["appointments"]["reasons"], {"Appointment notes, not visits": 1})
        plain = MI.run(self.conn, self.c(), 1, MI.files_in("x.zip", zipped(PLAIN)))
        self.assertEqual(plain["left_files"], [{"name": "mystery.csv", "rows": 1, "why": "unknown", "missing": []}])

    def test_only_the_kinds_that_were_read_have_a_count_line(self):
        res = MI.run(self.conn, self.c(), 1, MI.files_in("patients.csv", b"ID,First name,Last name\nP1,Zed,Other\n"))
        self.assertEqual([c["kind"] for c in res["count"]], ["patients"])

    def test_a_messy_file_still_adds_up(self):
        files = MI.files_in("x.zip", zipped({
            "patients.csv": "ID,First name,Last name,Status\nA,Efua,Ansah,active\nB,,Nameless,active\nC,Gone,Away,deleted\n,,,\n",
            "appointments.csv": "Patient ID,Date,Status\nA,05/01/2027,Scheduled\nX,05/01/2027,Scheduled\nA,,Scheduled\nA,06/01/2027,ptnote\n",
            "payments.csv": "Patient ID,Amount,Date\nA,0,01/01/2026\nA,abc,01/01/2026\nA,10,01/01/2026\nA,-5,02/01/2026\n",
            "recalls.csv": "Patient ID,Due\nA,01/06/2027\nA,01/07/2027\nA,\n",
            "balances.csv": "Patient ID,Balance\nA,20\nA,25\nA,x\n",
            "notes.csv": "Patient ID,Note\nA,\nA,Hello\nQ,Hi\n",
            "adjustments.csv": "Patient ID,Amount,Date\nA,,01/01/2026\n",
            "providers.csv": "ID,Abbr\n9,\n",
        }))
        res = MI.run(self.conn, self.c(), 1, files)
        self.balanced(res)
        by = {c["kind"]: c for c in res["count"]}
        self.assertEqual(by["patients"]["read"], 3)                                          # the blank line is not a row
        self.assertEqual((by["appointments"]["problems"], by["appointments"]["left_out"]), (2, 1))
        self.assertEqual((by["recalls"]["new"], by["recalls"]["left_out"], by["recalls"]["problems"]), (1, 1, 1))
        self.assertEqual((by["balances"]["new"], by["balances"]["already"]), (1, 2))          # one balance a patient; later rows are already here
        self.assertEqual(sum(c["problems"] for c in res["count"]), res["problem_total"])
        self.assertTrue(all(p["kind"] for p in res["problems"]))

    def test_the_error_report_keeps_2000_lines_and_counts_the_rest(self):
        text = "Patient ID,Amount,Date\n" + "NOBODY,10,01/01/2026\n" * 2100
        res = MI.run(self.conn, self.c(), 1, MI.files_in("payments.csv", text.encode()))
        self.assertEqual((len(res["problems"]), res["problem_total"]), (2000, 2100))
        lines = MI.problems_csv(res).splitlines()
        self.assertEqual(lines[0], "file,line,what,problem")
        self.assertEqual(lines[1], "payments.csv,2,Payments,The patient is not in the patient file.")
        self.assertEqual(lines[-1], ",,,100 more lines are not listed")
        self.assertNotIn("NOBODY", "\n".join(lines))                                       # line numbers, never the row
        self.assertEqual(MI._cell("=cmd|' /C calc'!A0"), "'=cmd|' /C calc'!A0")


class ErrorReportTests(Move):
    def test_cells_that_could_run_as_formulas_are_defused(self):
        for lead in "=+-@\t\r":
            self.assertEqual(MI._cell(lead + "SUM(1)"), "'" + lead + "SUM(1)")
        self.assertEqual((MI._cell("plain"), MI._cell(None)), ("plain", ""))


class FileAndLogTests(Move):
    def test_the_fingerprint_is_kept_logged_and_checked(self):
        import hashlib, tempfile
        data = zipped(OPEN_DENTAL)
        with tempfile.TemporaryDirectory() as d:
            rid = MI.stage(self.conn, self.c(), 1, d, "od.zip", data)
            run = MI.get_run(self.conn, 1, rid)
            self.assertEqual((run["file_sha256"], run["file_bytes"]), (hashlib.sha256(data).hexdigest(), len(data)))
            log = self.conn.execute("SELECT * FROM audit_log WHERE action = 'migrate.upload'").fetchone()
            self.assertEqual((log["object_type"], log["object_id"]), ("migration_run", rid))
            self.assertIn(hashlib.sha256(data).hexdigest(), log["detail"])
            self.assertEqual(len(MI.load(d, 1, run)), len(OPEN_DENTAL))
            path = MI.folder(d) / f"1-{rid}.bin"
            self.assertEqual(path.read_bytes(), data)                                       # kept exactly as uploaded
            path.write_bytes(data + b" ")
            with self.assertRaises(MI.MigrateError):
                MI.load(d, 1, run)
            path.write_bytes(data)
            res = MI.run(self.conn, self.c(), 1, MI.load(d, 1, run), keep=True, rid=rid)
            imp = self.conn.execute("SELECT * FROM audit_log WHERE action = 'migrate.import'").fetchone()
            self.assertEqual((imp["object_type"], imp["object_id"]), ("migration_run", rid))
            self.assertIn('"matched to records already here": 0', imp["detail"])
            self.assertIn('"lines that could not be read": 0', imp["detail"])
            self.assertNotIn("Boateng", imp["detail"])
            MI.finish(self.conn, d, 1, rid, "done", res)
            self.assertFalse(path.exists())
            rid2 = MI.stage(self.conn, self.c(), 1, d, "od.zip", data)
            MI.finish(self.conn, d, 1, rid2, "cancelled", user_id=1)
            cancel = self.conn.execute("SELECT * FROM audit_log WHERE action = 'migrate.cancel'").fetchone()
            self.assertEqual((cancel["object_id"], cancel["user_id"]), (rid2, 1))
            self.assertEqual(MI.runs(self.conn, 1)[0]["by_name"], "Mgr")


class ScreenTests(Move):
    def upload(self, c, data, name):
        tok = re.search(r'name="_csrf" value="([^"]+)"', self.page(c, "/tools/move-in")).group(1)
        r = c.post("/tools/move-in", data={"_csrf": tok, "file": (io.BytesIO(data), name)}, content_type="multipart/form-data")
        return r.headers["Location"]

    def test_excel_upload_count_error_report_and_finished_page(self):
        mgr = self.login("mgr")
        home = self.page(mgr, "/tools/move-in")
        self.assertIn("Excel", home)
        self.assertIn(".xlsx", home)
        book = {"Patients": BOOK["Patients"] + [[("n", 9), "", "Nobody", None, None, None]], "Treatment": BOOK["Treatment"]}
        url = self.upload(mgr, xlsx(book), "clinic.xlsx")
        rid = int(url.rstrip("/").split("/")[-1])
        page = self.page(mgr, url)
        self.assertIn("Every row accounted for", page)
        self.assertIn("SHA-256", page)
        self.assertIn("Download the error report", page)
        self.assertIn("Consent to messages and offers is never brought across.", page)
        r = mgr.get(f"/tools/move-in/{rid}/problems.csv")
        self.assertEqual(r.mimetype, "text/csv")
        body = r.get_data(as_text=True)
        self.assertIn("Patients (clinic),4,Patients,A first name and a last name are both needed.", body)
        self.assertNotIn("Nobody", body)
        self.assertEqual(self.login("dent").get(f"/tools/move-in/{rid}/problems.csv").status_code, 403)
        self.assertEqual(self.login("mgr2").get(f"/tools/move-in/{rid}/problems.csv").status_code, 404)
        page = self.post(mgr, url, {"what": "import", "notation": "fdi"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Imported.", page)
        self.assertIn("Every row accounted for", page)
        self.assertIn("By Mgr.", page)
        self.assertIn("Download the error report", page)
        self.assertIn("A first name and a last name", mgr.get(f"/tools/move-in/{rid}/problems.csv").get_data(as_text=True))
        self.assertIn("Mgr", self.page(mgr, "/tools/move-in"))

    def test_the_report_downloads_as_a_file_and_the_import_is_logged_against_its_run(self):
        mgr = self.login("mgr")
        url = self.upload(mgr, b"ID,First name,Last name\nP1,Ama,\n", "patients.csv")
        rid = int(url.rstrip("/").split("/")[-1])
        r = mgr.get(f"/tools/move-in/{rid}/problems.csv")
        self.assertEqual(r.headers["Content-Disposition"], f"attachment; filename=move-in-{rid}-problems.csv")
        self.post(mgr, url, {"what": "import", "notation": "fdi"}, follow_redirects=True)
        conn = self.db()
        imp = conn.execute("SELECT * FROM audit_log WHERE action = 'migrate.import'").fetchone()
        conn.close()
        self.assertEqual((imp["object_type"], imp["object_id"]), ("migration_run", rid))

    def test_possible_duplicates_link_to_the_merge_tool(self):
        mgr = self.login("mgr")
        url = self.upload(mgr, b"ID,First name,Last name,Mobile,Date of birth\nP1,Ama,Mensah,0559990000,01/05/1990\nP2,Kofi,Young,0201112224,01/05/2016\n",
                          "patients.csv")
        page = self.page(mgr, url)
        self.assertIn("patients are already here with the same name and date of birth", page)
        self.assertIn("look like someone already here", page)
        self.assertIn("/patients/duplicates", page)

    def test_a_database_copy_through_the_screen_and_a_cancel_is_logged(self):
        mgr = self.login("mgr")
        url = self.upload(mgr, DUMP.encode(), "opendental.sql")
        page = self.page(mgr, url)
        self.assertIn("patient (opendental.sql)", page)
        self.assertIn("Open Dental layout", page)
        self.post(mgr, url, {"what": "cancel"}, follow_redirects=True)
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'migrate.cancel'").fetchone()[0], 1)
        conn.close()


class CommandTests(Move):
    def test_the_command_line_prints_the_count(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "clinic.xlsx")
            with open(path, "wb") as fh:
                fh.write(xlsx(BOOK))
            out = self.app.test_cli_runner().invoke(args=["move-in", "--clinic", "1", "--user", "mgr", "--file", path]).output
        self.assertIn("Count, Patients: 2 rows read, 2 new, 0 already here, 0 matched, 0 left out, 0 could not be read, 0 not accounted for", out)
        self.assertIn("Preview only", out)
