"""v0.207: turnaround times for lab tests and imaging exams. For the orders placed in a range, by test or exam and by priority: the orders,
the cancelled ones, those with a checked result, and for each step the median minutes and the 90th centile (nearest rank), counting only the
orders that reached the step. Nothing is stored. All data here is made up."""
from tests.test_v85 import Svc as Base
from dental_os.services import labtests as LT, turnaround as TA


class Svc(Base):
    def setUp(self):
        super().setUp()
        self.hb = LT.save_test(self.conn, self.clinic, 1, None, "HB", "Haemoglobin", "blood", "g/dL", "12", "16", "0")
        self.gl = LT.save_test(self.conn, self.clinic, 1, None, "GLU", "glucose", "blood", "mmol/L", "4", "7", "0")
        self.opg = self.mk()
        self.conn.commit()

    def lab(self, test, name, status, priority, ordered, collected=None, result=None, verified=None, pid=1, clinic=1):
        self.conn.execute("""INSERT INTO lab_orders(clinic_id, patient_id, test_id, test_name, status, priority, ordered_at, collected_at, result_at,
                             verified_at) VALUES (?,?,?,?,?,?,?,?,?,?)""", (clinic, pid, test, name, status, priority, ordered, collected, result, verified))

    def img(self, status, priority, ordered, performed=None, reported=None, verified=None, pid=1, name="Panoramic X-ray"):
        self.conn.execute("""INSERT INTO imaging_orders(clinic_id, patient_id, exam_id, exam_name, modality, status, priority, ordered_at, performed_at,
                             reported_at, verified_at) VALUES (1,?,?,?,'opg',?,?,?,?,?,?)""",
                          (pid, self.opg, name, status, priority, ordered, performed, reported, verified))


class Report(Svc):
    def scene(self):
        d = "2026-12-08 "
        self.lab(self.hb, "Haemoglobin", "verified", "routine", d + "08:00:59", d + "08:30:00", d + "09:30:00", d + "10:00:00")
        self.lab(self.hb, "Haemoglobin", "verified", "routine", d + "09:00:00", d + "09:10:00", d + "10:10:00", d + "13:00:00", pid=2)
        self.lab(self.hb, "Haemoglobin", "collected", "routine", d + "10:00:00", d + "10:20:00", pid=2)
        self.lab(self.hb, "Haemoglobin", "cancelled", "routine", d + "11:00:00", d + "11:05:00")
        self.lab(self.hb, "Haemoglobin", "verified", "urgent", d + "12:00:00", d + "12:05:00", d + "12:35:00", d + "12:40:00")
        self.lab(self.gl, "glucose", "ordered", "urgent", "2026-12-09 08:00:00")
        self.lab(self.gl, "glucose", "verified", "routine", "2026-12-07 23:50:00", "2026-12-08 00:10:00", "2026-12-08 01:00:00", "2026-12-08 02:00:00")
        self.img("verified", "routine", d + "08:00:00", d + "08:20:00", d + "09:20:00", d + "09:50:00")
        self.img("performed", "urgent", d + "09:00:00", d + "09:15:00", pid=2)
        self.img("cancelled", "routine", d + "10:00:00", d + "10:05:00", name="Old name")
        self.conn.commit()

    def test_lab_steps_by_test_and_priority(self):
        self.scene()
        r = TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-09")
        lab = r["lab"]
        self.assertEqual([g["name"] for g in lab["rows"]], ["glucose", "Haemoglobin"])                   # by name, case ignored
        hb = lab["rows"][1]
        self.assertEqual((hb["all"]["orders"], hb["all"]["cancelled"], hb["all"]["checked"]), (5, 1, 3))
        self.assertEqual([(s["done"], s["median"], s["p90"]) for s in hb["all"]["steps"]],
                         [(4, 15, 30), (3, 60, 60), (3, 30, 170), (3, 120, 240)])
        self.assertEqual((hb["routine"]["orders"], hb["routine"]["cancelled"], hb["routine"]["checked"]), (4, 1, 2))
        self.assertEqual([(s["done"], s["median"], s["p90"]) for s in hb["routine"]["steps"]],
                         [(3, 20, 30), (2, 60, 60), (2, 100, 170), (2, 180, 240)])
        self.assertEqual([(s["done"], s["median"], s["p90"]) for s in hb["urgent"]["steps"]], [(1, 5, 5), (1, 30, 30), (1, 5, 5), (1, 40, 40)])
        gl = lab["rows"][0]
        self.assertEqual((gl["all"]["orders"], gl["urgent"]["orders"], gl["routine"]["orders"]), (1, 1, 0))
        self.assertEqual([s["done"] for s in gl["all"]["steps"]], [0, 0, 0, 0])
        self.assertEqual([s["median"] for s in gl["all"]["steps"]], [None, None, None, None])
        self.assertEqual((lab["all"]["orders"], lab["routine"]["orders"], lab["urgent"]["orders"]), (6, 4, 2))
        self.assertEqual(lab["all"]["steps"][0]["done"], 4)

    def test_imaging_steps(self):
        self.scene()
        im = TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["imaging"]
        self.assertEqual([g["name"] for g in im["rows"]], ["Old name", "Panoramic X-ray"])               # the name on the order
        self.assertEqual((im["all"]["orders"], im["all"]["cancelled"], im["all"]["checked"]), (3, 1, 1))
        self.assertEqual([(s["done"], s["median"], s["p90"]) for s in im["all"]["steps"]], [(2, 17.5, 20), (1, 60, 60), (1, 30, 30), (1, 110, 110)])

    def test_the_range_and_the_clinic(self):
        self.scene()
        self.assertEqual(TA.report(self.conn, self.clinic, "2026-12-07", "2026-12-07")["lab"]["all"]["orders"], 1)
        self.img("ordered", "routine", "2026-12-09 08:00:00", pid=1, name="Later exam")
        self.conn.commit()
        self.assertEqual(TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["imaging"]["all"]["orders"], 3)
        self.assertEqual(TA.report(self.conn, self.clinic, "2026-12-09", "2026-12-09")["imaging"]["all"]["orders"], 1)
        self.assertEqual(TA.report(self.conn, self.clinic, "2026-12-10", "2026-12-31")["lab"]["rows"], [])
        other = LT.save_test(self.conn, self.other, 1, None, "HB", "Haemoglobin", "blood", "g/dL", "12", "16", "0")
        self.lab(other, "Haemoglobin", "verified", "routine", "2026-12-08 08:00:00", "2026-12-08 08:01:00", "2026-12-08 08:02:00",
                 "2026-12-08 08:03:00", pid=3, clinic=2)
        self.conn.commit()
        self.assertEqual(TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["lab"]["all"]["orders"], 5)
        self.assertEqual(TA.report(self.conn, self.other, "2026-12-08", "2026-12-08")["lab"]["all"]["orders"], 1)
        self.assertEqual(TA.report(self.conn, self.other, "2026-12-08", "2026-12-08")["imaging"]["rows"], [])
        for bad in (("2026-12-01", "2026-12-1"), ("2026-12-9", "2026-12-10"), ("soon", "2026-12-10"), (None, "2026-12-10")):
            with self.assertRaises(TA.TurnaroundError) as cm:
                TA.report(self.conn, self.clinic, *bad)
            self.assertIn("2026-12-31", str(cm.exception))
        with self.assertRaises(TA.TurnaroundError) as cm:
            TA.report(self.conn, self.clinic, "2026-12-09", "2026-12-08")
        self.assertIn("comes after", str(cm.exception))
        with self.assertRaises(TA.TurnaroundError) as cm:
            TA.report(self.conn, self.clinic, "2026-01-01", "2027-01-02")
        self.assertIn("one year", str(cm.exception))
        self.assertEqual(TA.report(self.conn, self.clinic, "2026-01-01", "2027-01-01")["lab"]["all"]["orders"], 7)

    def test_a_step_dated_before_the_one_before_counts_as_no_time(self):
        self.lab(self.hb, "Haemoglobin", "collected", "routine", "2026-12-08 10:00:00", "2026-12-08 09:55:00")
        self.conn.commit()
        step = TA.report(self.conn, self.clinic, "2026-12-08", "2026-12-08")["lab"]["all"]["steps"][0]
        self.assertEqual((step["done"], step["median"]), (1, 0))

    def test_the_90th_centile(self):
        self.assertIsNone(TA.centile_90([]))
        self.assertEqual(TA.centile_90([7]), 7)
        self.assertEqual(TA.centile_90(list(range(1, 11))), 9)
        self.assertEqual(TA.centile_90(list(range(1, 12))), 10)
        self.assertEqual(TA.centile_90([5, 1, 3]), 5)


class Pages(Svc):
    def test_the_page(self):
        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).date().isoformat()
        self.lab(self.hb, "Haemoglobin", "verified", "routine", today + " 08:00:00", today + " 08:30:00", today + " 09:30:00", today + " 10:00:00")
        self.conn.commit()
        asst, desk = self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/labtests/turnaround").status_code, 200)
        page = self.page(asst, f"/labtests/turnaround?start={today}&end={today}")
        self.assertIn("<td>Haemoglobin</td><td>All</td><td>1</td><td>0</td><td>1</td>", page)
        self.assertIn('<td class="nw">30 / 30</td><td class="nw">60 / 60</td><td class="nw">30 / 30</td><td class="nw">120 / 120</td>', page)
        self.assertIn("No orders were placed in this range.", page)                                     # no imaging
        self.assertNotIn("<td>Urgent</td>", page)                                                        # a priority with no orders: no row
        self.assertIn("The first date comes after the last.", self.page(asst, "/labtests/turnaround?start=2026-12-09&end=2026-12-08"))
        self.assertIn('href="/labtests/turnaround"', self.page(asst, "/labtests"))
        self.assertIn('href="/labtests/turnaround"', self.page(asst, "/imagingorders"))
