"""v0.199: infection prevention summary by month. For each month in a range of up to twelve: new infection alerts and those that began in
hospital, operations and wound infections, line days and CLABSI, catheter days and CAUTI, and hand hygiene compliance, each taken from its
own report, with the whole range on the last row and a spreadsheet copy. All data here is made up."""
import datetime

from tests.test_v197 import Svc as WoundBase
from tests.test_v198 import Svc as DeviceBase, NOW
from dental_os.services import devices as D, deviceinfections as DI, handhygiene as H, infection as I, ipcsummary as S, visits as V

NOV = datetime.datetime(2026, 11, 20, 9, 0)


class Svc(DeviceBase):
    def setUp(self):
        super().setUp()
        u = self.user()
        wid = self.ward()
        # November: patient 2 in from the 20th, a central line in at 09:30, a CLABSI on the 23rd, an alert found on the 25th (in hospital)
        nov = V.arrive(self.conn, self.clinic, 1, 2, "inpatient", now=NOV)
        self.conn.commit()
        line = D.insert(self.conn, self.clinic, u, nov, "central_line", "", at="2026-11-20 09:30", now=NOW)
        DI.record(self.conn, self.clinic, u, line, "2026-11-23", now=NOW)
        cond = I.add_condition(self.conn, self.clinic, self.user("mgr"), "MRSA", "contact", now=NOW)
        I.raise_alert(self.conn, self.clinic, u, 2, cond, "2026-11-25", "lab", now=NOW)
        s = H.start(self.conn, self.clinic, u, wid, at="2026-11-21 10:00", now=NOW)
        for action in ("rub", "rub", "missed"):
            H.record(self.conn, self.clinic, u, s, "nurse_midwife", [1], action, False, now=NOW)
        H.close(self.conn, self.clinic, u, s, now=NOW)
        self.conn.commit()
        # December: patient 1 in from the 8th with a urinary catheter, a CAUTI on the 11th, an alert found on the day of admission
        dec = self.visit()
        cath = self.put(dec, "urinary_catheter")
        DI.record(self.conn, self.clinic, u, cath, "2026-12-11", now=NOW + datetime.timedelta(days=5))
        flu = I.add_condition(self.conn, self.clinic, self.user("mgr"), "Influenza", "droplet", now=NOW)
        I.raise_alert(self.conn, self.clinic, u, 1, flu, "2026-12-08", "clinical", now=NOW)
        s = H.start(self.conn, self.clinic, u, wid, at="2026-12-08 09:00", now=NOW)
        H.record(self.conn, self.clinic, u, s, "doctor", [4], "wash", False, now=NOW)
        self.conn.commit()

    def srefused(self, *a):
        with self.assertRaises(S.SummaryError) as cm:
            S.summary(self.conn, self.clinic, *a)
        return str(cm.exception)


class Summary(Svc):
    def test_each_month_and_the_range(self):
        out = S.summary(self.conn, self.clinic, " 2026-11 ", "2026-12")
        self.assertEqual((out["first"], out["last"], [m["month"] for m in out["months"]]), ("2026-11", "2026-12", ["2026-11", "2026-12"]))
        cols = ("alerts", "hospital_onset", "operations", "ssi", "ssi_rate", "line_days", "clabsi", "clabsi_rate", "catheter_days", "cauti",
                "cauti_rate", "hh_opportunities", "hh_compliance")
        self.assertEqual(S.COLUMNS, cols)
        nov, dec = out["months"]
        self.assertEqual((nov["start"], nov["end"], dec["start"], dec["end"]), ("2026-11-01", "2026-11-30", "2026-12-01", "2026-12-31"))
        self.assertEqual(tuple(nov[c] for c in cols), (1, 1, 0, 0, None, 11, 1, 90.91, 0, 0, None, 3, 66.7))
        self.assertEqual(tuple(dec[c] for c in cols), (1, 0, 0, 0, None, 31, 0, 0.0, 24, 1, 41.67, 1, 100.0))
        total = out["total"]
        self.assertEqual((total["start"], total["end"]), ("2026-11-01", "2026-12-31"))
        self.assertEqual(tuple(total[c] for c in cols), (2, 1, 0, 0, None, 42, 1, 23.81, 24, 1, 41.67, 4, 75.0))
        one = S.summary(self.conn, self.clinic, "2026-12", "2026-12")
        self.assertEqual(one["total"]["hh_compliance"], 100.0)
        self.assertEqual([m["month"] for m in S.summary(self.conn, self.clinic, "2025-12", "2026-01")["months"]], ["2025-12", "2026-01"])
        year = S.summary(self.conn, self.clinic, "2026-01", "2026-12")
        self.assertEqual((len(year["months"]), year["total"]["alerts"], year["total"]["start"]), (12, 2, "2026-01-01"))
        self.assertEqual(S.summary(self.conn, self.other, "2026-11", "2026-12")["total"]["alerts"], 0)

    def test_months_are_checked(self):
        for bad in ("2026-1", "26-11", "2026-13", "2026-00", "2026/11", "2026-11-01", "1899-12", None, 202611, "２０２６-11"):
            self.assertIn("2026-12", self.srefused(bad, "2026-12"))
            self.assertIn("2026-12", self.srefused("2026-11", bad))
        self.assertIn("comes after", self.srefused("2026-12", "2026-11"))
        self.assertIn("twelve months", self.srefused("2025-12", "2026-12"))
        self.assertIn("twelve months", self.srefused("2024-01", "2026-12"))

    def test_the_spreadsheet(self):
        text = S.as_csv(S.summary(self.conn, self.clinic, "2026-11", "2026-12"))
        lines = text.splitlines()
        self.assertEqual(lines[0], "month," + ",".join(S.COLUMNS))
        self.assertEqual(lines[1], "2026-11,1,1,0,0,,11,1,90.91,0,0,,3,66.7")
        self.assertEqual(lines[2], "2026-12,1,0,0,0,,31,0,0.0,24,1,41.67,1,100.0")
        self.assertEqual(lines[3], "all,2,1,0,0,,42,1,23.81,24,1,41.67,4,75.0")
        self.assertEqual(len(lines), 4)


class Wounds(WoundBase):
    def test_operations_and_wound_infections(self):
        a = self.out()
        self.check(a, kind="deep")
        b = self.out(pid=2, start=200)
        self.check(b, kind="none")
        third = self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Esi', 'Made-up', '+233201112299')").lastrowid
        self.conn.commit()
        self.out(pid=third, start=340)                                              # not checked yet, still an operation
        out = S.summary(self.conn, self.clinic, "2026-12", "2026-12")
        dec = out["months"][0]
        self.assertEqual((dec["operations"], dec["ssi"], dec["ssi_rate"]), (3, 1, 33.3))
        self.assertEqual((out["total"]["operations"], out["total"]["ssi"], out["total"]["ssi_rate"]), (3, 1, 33.3))


class Pages(Svc):
    def test_pages(self):
        asst, desk = self.login("asst"), self.login("desk")
        self.assertNotEqual(desk.get("/infection/summary").status_code, 200)
        page = self.page(asst, "/infection/summary?first=2026-11&last=2026-12")
        for word in ("Infection prevention summary", "90.91", "41.67", "66.7", "Per 1,000 line days", "/infection/summary.csv?first=2026-11&amp;last=2026-12"):
            self.assertIn(word, page)
        from dental_os.services.timeutil import now_local
        today = now_local(self.clinic["timezone"]).date()
        y, m = (today.year, today.month - 11) if today.month > 11 else (today.year - 1, today.month + 1)
        default = self.page(asst, "/infection/summary")                              # the last twelve months, this one included
        self.assertIn('value="%04d-%02d"' % (y, m), default)
        self.assertIn('value="%04d-%02d"' % (today.year, today.month), default)
        self.assertEqual(default.count("<tr"), 14)                                   # heading, twelve months, all
        out = asst.get("/infection/summary?first=2026-13&last=2026-12", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Give the months as 2026-12.", out)
        r = asst.get("/infection/summary.csv?first=2026-11&last=2026-12")
        self.assertEqual((r.status_code, r.mimetype), (200, "text/csv"))
        self.assertIn('filename="infection-summary-2026-11-to-2026-12.csv"', r.headers["Content-Disposition"])
        self.assertIn("all,2,1,0,0,,42,1,23.81,24,1,41.67,4,75.0", r.get_data(as_text=True))
        bad = asst.get("/infection/summary.csv?first=2026-12&last=2026-11")
        self.assertEqual(bad.status_code, 302)
        self.assertNotEqual(desk.get("/infection/summary.csv?first=2026-11&last=2026-12").status_code, 200)
        self.assertIn('href="/infection/summary"', self.page(asst, "/infection"))
