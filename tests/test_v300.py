"""v0.300: the demo move-in pack (tools/demo_move_in.py, docs/demo-move-in) comes in whole: every row is accounted for, the two people
still on a ward land in their beds, and the files kept in docs are the ones the tool writes. All data here is made up."""
import sys
from pathlib import Path

from tests.test_v91 import Move
from dental_os.services import migrate as MI

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import demo_move_in as D  # noqa: E402


class DemoPack(Move):
    def test_the_files_in_docs_match_the_tool(self):
        for name, rows in D.pack().items():
            kept = (ROOT / "docs" / "demo-move-in" / name).read_text(encoding="utf-8")
            self.assertEqual(kept, "".join(__import__("json").dumps(r, ensure_ascii=False) + "\n" for r in rows), name)
        self.assertEqual(sorted(p.name for p in (ROOT / "docs" / "demo-move-in").glob("*.ndjson")), sorted(D.pack()))

    def demo_clinic(self):
        self.app.test_cli_runner().invoke(args=["create-clinic", "--name", "Demo Hospital", "--country", "GH"])
        return self.conn.execute("SELECT id FROM clinics WHERE name = 'Demo Hospital'").fetchone()[0]

    def test_the_pack_never_goes_into_a_clinic_with_real_patients(self):
        before = self.count("patients")
        self.assertGreater(before, 0)
        for keep in (False, True):
            with self.assertRaises(MI.MigrateError) as cm:
                MI.run(self.conn, self.c(), 1, MI.files_in("demo.zip", D.zipped()), keep=keep)
            self.assertIn("demo pack", str(cm.exception))
        self.conn.rollback()
        self.assertEqual(self.count("patients"), before)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM patient_identifiers WHERE upper(value) LIKE 'DEMO-%'").fetchone()[0], 0)
        demo = self.demo_clinic()
        MI.run(self.conn, self.c(demo), 1, MI.files_in("demo.zip", D.zipped()), keep=True)
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (?, 'Real', 'Person', '0200000099')", (demo,))
        self.conn.commit()
        with self.assertRaises(MI.MigrateError):                                     # once a real person is there, never again
            MI.run(self.conn, self.c(demo), 1, MI.files_in("demo.zip", D.zipped()), keep=True)
        self.conn.rollback()
        self.assertFalse(MI.is_demo_pack(MI.files_in("p.csv", b"id,first name,last name,nhis\n1,Ama,Real,NHIS-123\n")))
        self.assertTrue(MI.is_demo_pack(MI.files_in("patients.csv", b"id,first name,last name,nhis number\n1,Ama,Test,demo-1\n")))

    def test_the_whole_pack_comes_in(self):
        demo = self.demo_clinic()
        res = MI.run(self.conn, self.c(demo), 1, MI.files_in("demo.zip", D.zipped()), keep=True)
        self.balanced(res)
        self.assertEqual(res["problems"], [])
        c = res["counts"]
        self.assertEqual((c["patients"], c["providers"], c["beds"], c["visits"], c["allergies"], c["diagnoses"], c["medicines"],
                          c["results"], c["vitals"], c["imaging"], c["covers"], c["claims"]), (6, 3, 7, 5, 2, 3, 2, 3, 6, 2, 1, 1))
        self.assertEqual(res["skipped"], {"Emergency visits with no triage level from 1 to 5": 1})
        self.assertEqual(res["no_bed"], 0)
        beds = sorted(tuple(r) for r in self.conn.execute("""SELECT p.first_name, w.name, b.label FROM bed_stays s JOIN beds b ON b.id = s.bed_id
                                                              JOIN wards w ON w.id = b.ward_id JOIN visits v ON v.id = s.visit_id
                                                              JOIN patients p ON p.id = v.patient_id WHERE s.ended_at IS NULL AND s.clinic_id = ?""", (demo,)))
        self.assertEqual(beds, [("Adjoa", "Children's Ward", "C1"), ("Yaw", "Medical Ward", "M2")])
        self.assertEqual(self.conn.execute("""SELECT COUNT(*) FROM patient_identifiers i JOIN patients p ON p.id = i.patient_id
                                              WHERE p.last_name LIKE 'Demo-%'""").fetchone()[0], 12)
        claim = self.conn.execute("SELECT c.status, c.estimate_p, c.paid_p, p.name FROM claims c JOIN payers p ON p.id = c.payer_id WHERE c.payer_ref = 'DEMO-CLAIM-0001'").fetchone()
        self.assertEqual(tuple(claim), ("partly_paid", 65000, 20000, "NHIS"))
        cover = self.conn.execute("SELECT c.member_no, c.coverage_pct, c.id FROM patient_cover c WHERE c.clinic_id = ? AND c.member_no = 'DEMO-NHIS-0002'", (demo,)).fetchone()
        self.assertEqual(tuple(cover)[:2], ("DEMO-NHIS-0002", 100))
        self.assertEqual(self.conn.execute("SELECT cover_id FROM claims WHERE payer_ref = 'DEMO-CLAIM-0001'").fetchone()[0], cover["id"])
        again = MI.run(self.conn, self.c(demo), 1, MI.files_in("demo.zip", D.zipped()), keep=True)
        self.balanced(again)
        self.assertEqual(sum(again["counts"].values()), 0)

    def test_the_demo_script_is_there(self):
        text = (ROOT / "docs" / "DEMO-MOVE-IN.md").read_text(encoding="utf-8")
        for words in ("made up", "Medical Ward", "python tools/demo_move_in.py --zip", "NHIS claim"):
            self.assertIn(words, text)
