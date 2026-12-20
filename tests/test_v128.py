"""v0.128: TB contact tracing: household contacts, screening, and preventive treatment, with children under 5 marked when it is due and watched
for a year when they cannot take it. All data here is made up."""
from tests.test_v127 import Svc as Base
from tests.test_v115 import day, iso
from dental_os.services import merge, privacy, tb as TB


class Svc(Base):
    def contact(self, case, name="Abena Test", age=3, pid=None, user="dent"):
        x = TB.add_contact(self.conn, self.clinic, self.user(user), case, name, age, contact_patient_id=pid, now=day())
        self.conn.commit()
        return x

    def screen(self, x, screen="no_signs", on=None):
        TB.screen_contact(self.conn, self.clinic, self.user(), x, screen, screened_on=on, now=day())
        self.conn.commit()

    def prev(self, x, p="started", on=None):
        TB.set_preventive(self.conn, self.clinic, self.user(), x, p, on=on, now=day())
        self.conn.commit()

    def rows(self, pid=1):
        return TB.for_patient(self.conn, self.clinic, pid, now=day())["cases"][0]["contacts"]

    def crefused(self, fn, *a, **kw):
        snap = [tuple(r) for r in self.conn.execute("SELECT * FROM tb_contacts ORDER BY id")]
        with self.assertRaises(TB.TBError) as cm:
            fn(*a, **kw)
        self.conn.rollback()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM tb_contacts ORDER BY id")], snap)
        return str(cm.exception)


class Contacts(Svc):
    def test_a_contact_is_stored_and_logged_without_the_name(self):
        c = self.case()
        x = self.contact(c, "  Abena   Test ", 3)
        self.contact(c, "Kojo Test", 5, pid=2)
        r = self.conn.execute("SELECT * FROM tb_contacts WHERE id = ?", (x,)).fetchone()
        self.assertEqual((r["name"], r["age_years"], r["screen"], r["preventive"], r["contact_patient_id"]), ("Abena Test", 3, "", "", None))
        self.assertEqual([d[0] for d in self.conn.execute("SELECT detail FROM audit_log WHERE action = 'tb.contact' ORDER BY id")], ["under_5", "5_up"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit_log WHERE detail LIKE '%Abena%' OR detail LIKE '%Kojo%'").fetchone()[0], 0)

    def test_bad_contacts_are_refused(self):
        c = self.case()
        for kw, words in (({"name": " "}, "name"), ({"name": None}, "name"), ({"name": "x" * 101}, "100"), ({"age": -1}, "0 to 120"),
                          ({"age": 121}, "0 to 120"), ({"age": "3"}, "0 to 120"), ({"age": True}, "0 to 120"), ({"pid": 1}, "own contact"),
                          ({"pid": 3}, "not found"), ({"pid": 9999}, "not found")):
            a = {"name": "Abena Test", "age": 3, "pid": None}
            a.update(kw)
            self.assertIn(words, self.crefused(TB.add_contact, self.conn, self.clinic, self.user(), c, a["name"], a["age"], contact_patient_id=a["pid"], now=day()))
        self.contact(c, "x" * 100, 0)
        self.contact(c, "Old", 120)
        self.assertIn("not found", self.crefused(TB.add_contact, self.conn, self.clinic, self.user(), 9999, "A", 3, now=day()))
        self.conn.execute("UPDATE patients SET anonymised_on = ? WHERE id = 2", (iso(0),))
        self.assertIn("not found", self.crefused(TB.add_contact, self.conn, self.clinic, self.user(), c, "A", 3, contact_patient_id=2, now=day()))


class Screening(Svc):
    def test_screen_and_preventive(self):
        c = self.case()
        x = self.contact(c)
        self.assertIn("Screen the contact first", self.crefused(TB.set_preventive, self.conn, self.clinic, self.user(), x, "started", now=day()))
        for kw, words in (({"screen": "fine"}, "screening result"), ({"on": iso(1)}, "future")):
            a = {"screen": "no_signs", "on": None}
            a.update(kw)
            self.assertIn(words, self.crefused(TB.screen_contact, self.conn, self.clinic, self.user(), x, a["screen"], screened_on=a["on"], now=day()))
        self.screen(x, on=iso(-5))
        self.assertIn("already screened", self.crefused(TB.screen_contact, self.conn, self.clinic, self.user(), x, "no_signs", now=day()))
        for kw, words in (({"p": "maybe"}, "from the list"), ({"on": iso(1)}, "future"), ({"on": iso(-6)}, "before the screening"),
                          ({"p": "completed", "on": None}, None)):
            if words is None:
                continue
            a = {"p": "started", "on": None}
            a.update(kw)
            self.assertIn(words, self.crefused(TB.set_preventive, self.conn, self.clinic, self.user(), x, a["p"], on=a["on"], now=day()))
        self.prev(x, "started", on=iso(-5))
        self.assertIn("started to completed", self.crefused(TB.set_preventive, self.conn, self.clinic, self.user(), x, "declined", now=day()))
        self.prev(x, "completed")
        self.assertIn("started to completed", self.crefused(TB.set_preventive, self.conn, self.clinic, self.user(), x, "completed", now=day()))
        self.assertEqual([d[0] for d in self.conn.execute("SELECT detail FROM audit_log WHERE action LIKE 'tb.contact_%' ORDER BY id")],
                         ["no_signs", "started", "completed"])
        y = self.contact(c, age=30)
        self.screen(y, "signs_referred")
        self.assertIn("no signs of TB", self.crefused(TB.set_preventive, self.conn, self.clinic, self.user(), y, "started", now=day()))
        self.assertIn("no signs of TB", self.crefused(TB.set_preventive, self.conn, self.clinic, self.user(), y, "completed", now=day()))
        self.prev(y, "not_given")
        z = self.contact(c, age=40)
        self.screen(z)
        self.prev(z, "completed")                                    # recorded late, straight to completed

    def test_marks_for_children_under_five(self):
        c = self.case()
        a = self.contact(c, "A", 4)
        b = self.contact(c, "B", 5)
        d = self.contact(c, "D", 2)
        e = self.contact(c, "E", 1)
        k = {r["id"]: (r["mark"], r["watch_until"]) for r in self.rows()["rows"]}
        self.assertEqual(k[a], ("screen", None))
        for x in (a, b, d, e):
            self.screen(x, on="2025-12-08")
        k = {r["id"]: (r["mark"], r["watch_until"]) for r in self.rows()["rows"]}
        self.assertEqual((k[a], k[b]), (("preventive", None), (None, None)))
        self.prev(a, "started")
        self.prev(d, "declined", on="2025-12-08")
        self.prev(e, "contraindicated", on="2025-12-08")
        k = {r["id"]: (r["mark"], r["watch_until"]) for r in self.rows()["rows"]}
        self.assertEqual((k[a], k[d], k[e]), ((None, None), ("watch", "2026-12-08"), ("watch", "2026-12-08")))
        self.conn.execute("UPDATE tb_contacts SET screened_on = '2025-12-07' WHERE id = ?", (d,))
        self.conn.commit()
        k = {r["id"]: (r["mark"], r["watch_until"]) for r in self.rows()["rows"]}
        self.assertEqual(k[d], (None, None))                          # the year ended yesterday
        f = self.contact(c, "F", 3)
        self.screen(f, "active_tb")
        g = self.contact(c, "G", 3)
        self.screen(g)
        self.prev(g, "not_given")
        s = self.rows()
        self.assertEqual({r["id"]: r["mark"] for r in s["rows"]}[f], None)
        self.assertEqual({r["id"]: r["mark"] for r in s["rows"]}[g], "watch")
        self.assertEqual((s["count"], s["screened"], s["under_5"], s["under_5_preventive"], s["to_do"]), (6, 6, 5, 1, 0))

    def test_counts_and_strike(self):
        c = self.case(user="asst")
        x = self.contact(c, "A", 3, user="asst")
        self.contact(c, "B", 30)
        y = self.contact(c, "C", 2)
        self.screen(y)
        s = self.rows()
        self.assertEqual((s["count"], s["screened"], s["under_5"], s["to_do"]), (3, 1, 2, 3))
        self.assertIn("Only the person", self.crefused(TB.strike_contact, self.conn, self.clinic, self.user("desk"), x, "duplicate", now=day()))
        self.assertIn("Pick why", self.crefused(TB.strike_contact, self.conn, self.clinic, self.user("asst"), x, "x", now=day()))
        TB.strike_contact(self.conn, self.clinic, self.user("asst"), x, "duplicate", now=day())
        self.conn.commit()
        s = self.rows()
        self.assertEqual((s["count"], s["under_5"], s["to_do"], [r["mark"] for r in s["rows"]][0]), (2, 1, 2, None))
        self.assertIn("not found", self.crefused(TB.screen_contact, self.conn, self.clinic, self.user(), x, "no_signs", now=day()))
        b = TB.board(self.conn, self.clinic, now=day())["rows"][0]["contacts"]
        self.assertEqual((b["to_do"], b["count"]), (2, 2))
        TB.strike_case(self.conn, self.clinic, self.user(), c, "duplicate", now=day())
        self.conn.commit()
        self.assertIn("not found", self.crefused(TB.screen_contact, self.conn, self.clinic, self.user(), y + 1, "no_signs", now=day()))
        self.assertIn("not found", self.crefused(TB.set_preventive, self.conn, self.clinic, self.user(), y, "started", now=day()))


class PrivacyMerge(Svc):
    def test_names_are_cleared_and_links_follow_a_merge(self):
        self.conn.execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1,'Esi','Four','+233201112299')")
        c = self.case(pid=1)
        self.contact(c, "Kofi Young", 30, pid=2)
        self.assertEqual(privacy.CHILD["tb_contacts"], ("case_id", "tb_cases"))
        merge.merge(self.conn, self.clinic, self.user("mgr")["id"], 4, 2, confirm=True)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT contact_patient_id FROM tb_contacts").fetchone()[0], 4)
        d = self.case(pid=4)
        self.contact(d, "Ama Mensah", 40, pid=1)
        privacy.anonymise(self.conn, self.clinic, self.user("mgr")["id"], 4, "Asked to be forgotten", privacy.ANONYMISE_WORD)
        self.conn.commit()
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT name, contact_patient_id FROM tb_contacts ORDER BY id")],
                         [("Contact", None), ("Contact", None)])

    def test_the_database_refuses_bad_rows(self):
        c = self.case()
        base = f"INSERT INTO tb_contacts(clinic_id, case_id, name, age_years"
        for sql in (f"{base}) VALUES (1,{c},'',3)", f"{base}) VALUES (1,{c},'A',121)", f"{base}, screen) VALUES (1,{c},'A',3,'no_signs')",
                    f"{base}, preventive, preventive_on) VALUES (1,{c},'A',3,'declined','x')",
                    f"{base}, screen, screened_on, preventive, preventive_on) VALUES (1,{c},'A',3,'active_tb','x','started','x')",
                    f"{base}, void_reason) VALUES (1,{c},'A',3,'duplicate')"):
            with self.subTest(sql=sql[-50:]):
                with self.assertRaises(Exception):
                    self.conn.execute(sql)
                self.conn.rollback()


class Pages(Svc):
    def test_contacts_on_the_page(self):
        c = TB.register(self.conn, self.clinic, self.user(), 1, iso(-10), "pulmonary", True, "new")
        self.conn.commit()
        dent = self.login("dent")
        self.post(dent, f"/tb/case/{c}/contact", {"name": "<b>Baby</b> Test", "age": "2", "contact_patient_id": ""})
        x = self.conn.execute("SELECT id FROM tb_contacts").fetchone()[0]
        page = self.page(dent, "/tb/patient/1")
        for word in ("Household contacts", "&lt;b&gt;Baby&lt;/b&gt; Test", "To screen"):
            self.assertIn(word, page)
        self.post(dent, f"/tb/contact/{x}/screen", {"screen": "no_signs", "screened_on": ""})
        self.assertIn("Preventive treatment due", self.page(dent, "/tb/patient/1"))
        self.assertIn("Contacts to follow up", self.page(dent, "/tb"))
        self.post(dent, f"/tb/contact/{x}/preventive", {"preventive": "started", "on": ""})
        self.assertEqual(self.conn.execute("SELECT preventive FROM tb_contacts").fetchone()[0], "started")
        r = self.post(dent, f"/tb/case/{c}/contact", {"name": "A", "age": "x"}, follow_redirects=True)
        self.assertIn("Give the age as a whole number of years from 0 to 120.", r.get_data(as_text=True))
        r = self.post(dent, f"/tb/case/{c}/contact", {"name": "A", "age": ""}, follow_redirects=True)
        self.assertIn("Give the age as a whole number of years from 0 to 120.", r.get_data(as_text=True))
        self.post(dent, f"/tb/contact/{x}/strike", {"reason": "duplicate"})
        self.assertEqual(self.conn.execute("SELECT void_reason FROM tb_contacts").fetchone()[0], "duplicate")
        for url in ("/tb/case/9999/contact", "/tb/contact/9999/screen", "/tb/contact/9999/preventive", "/tb/contact/9999/strike"):
            self.assertEqual(self.post(dent, url, {"reason": "duplicate"}).status_code, 404)


class CountEdges(Svc):
    def test_struck_contacts_and_completed_treatment_count_right(self):
        c = self.case()
        x = self.contact(c, "A", 3)
        self.screen(x)
        TB.strike_contact(self.conn, self.clinic, self.user(), x, "duplicate", now=day())
        y = self.contact(c, "B", 2)
        self.screen(y)
        self.prev(y, "completed")
        s = self.rows()
        self.assertEqual((s["count"], s["screened"], s["under_5"], s["under_5_preventive"]), (1, 1, 1, 1))
