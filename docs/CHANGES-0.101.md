# Changes in 0.101: tighter tests for 0.94 to 0.96

0.94 (hospital billing by tariff group), 0.95 (lab panels, ranges and critical alerts) and 0.96 (specialty clinics) were merged together. This step
checks them the way 0.93 checked the import tools. It was built on version 0.96 and put on top of 0.100 when 0.97 to 0.100 were merged first. No new screens, no schema change and no change to how the program behaves.

## What was done

- **The whole suite was run on main (version 0.96) before anything was changed.** On SQLite 90 of 91 modules passed (2,341 tests). On PostgreSQL 89 of 91
  passed. The two that failed are not about the new code:
  - `tests.test_v14` on PostgreSQL: the known case-blind user names failure on a server built without ICU.
  - `tests.test_v19` (`ClockTests.test_in_out_and_week`): it clocks a person in 8 hours 30 minutes before now and then reads the current week. Early on
    a Monday that time falls in last week, so the week is empty. It failed at 03:37 UTC on Monday 14 December 2026 on both databases. It is the same kind of
    fault as the known `tests.test_v16` one. It has not been fixed here.
  - `tests.test_all` and `tests.test_v02` also returned nothing on PostgreSQL in the first run, because they started at the same moment as the SQLite
    run. Run on their own they passed.
- **The new code was broken on purpose in 237 places**, one line at a time: `dental_os/services/hospitalbill.py`, `hospitalbillviews.py`,
  `services/labpanels.py`, `labtestviews.py`, `services/specialty.py` and `specialtyviews.py`. A break either switches a check off, turns it round, moves a
  limit by one, removes an audit line, or removes a role check from a page. After each break the tests for that release were run.
  - 163 breaks were caught by the tests as they were.
  - 74 got through. They were mostly:
    - **Who may open a page.** 27 breaks removed the manager-only or clinical-only check from a route and the tests for that release did not fail (the tariff list and its
      import, the hospital charges page, charging a visit or a theatre case, the attendance code, the lab pages, which the 0.84 tests also cover, and the specialty
      pages). The checks are in the code as it stands, so nobody could do what they should not. But nothing would have noticed if one had been lost.
    - **Audit lines** not checked: `tariff.save`, `theatre.charge`, `lab.range.add`, `lab.range.remove`, `lab.panel.save`, `specialty.decline`,
      `specialty.cancel`.
    - **Limits at their exact edge**: a group name of 120 characters, 5,000 rows in an import, a 3-letter voiding reason, ages of 130 and 131, a panel of
      40 tests, a code of 20 and a name of 80, who-was-told of 3 and of 200 characters, a clinic target of 1 day, a reason of 500 characters, a report of one
      day and a report of 366 days.
    - **Undoing a half-finished job.** A charge that fails after the work was made (a diagnosis not on the list) and a panel that fails after its first
      test was placed. In the real program the page undoes both. No test checked it.
    - **No file sent** to the tariff import page.
- **24 tests were added**: 10 in `tests/test_v94.py` (class `Tightened`), 8 in `tests/test_v95.py` (`Tightened95`) and 6 in `tests/test_v96.py`
  (`Tightened96`). Every one of them passed on the unchanged code first.
- **The 74 breaks that got through were run again against the new tests.** 63 are now caught. 11 still get through; see below.

## The 11 that still get through

Eight of them make no difference to what a user sees. Three I could not show to be harmless.

- `hospitalbill.py:68`, `if v in APPLIES`: every word in that list is also in the next list that is checked, so the result is the same.
- `hospitalbill.py:297`, the 3-letter check on a voiding reason: the treatment code that does the voiding checks the same thing, so the first check is a
  second guard.
- `labpanels.py:93`, `specialty.py:67` and `specialty.py:110`, the "is this a whole number" check before looking a record up: on SQLite a wrong value
  simply finds nothing. The pages already turn what is typed into a whole number or nothing first. On PostgreSQL a text value there would be refused by the
  database with an error instead, so the check is kept as a guard.
- `db.commit()` in the `_do` helper of the billing, lab and specialty pages (`hospitalbillviews.py:20`, `labtestviews.py:17`, `specialtyviews.py:22`): the
  application commits every request that did not fail in `after_request`, so the page's own commit repeats it.
- `db.rollback()` after a refused change in `hospitalbillviews.py:63` (the import page), `labtestviews.py:20` (the `_do` helper for lab pages) and
  `specialtyviews.py:25` (the `_do` helper for specialty pages): I could not find a refusal in these that comes after something was written, and there is
  a test for the one that I found in the billing page (the bad diagnosis), but I have not shown that none can exist. They are kept as a safety net.

## Not in this version

- No change to the code that the three releases added. Only tests, the version lines and one wrong file name in `docs/CHANGES-0.94.md` (it named
  `tests/test_v92.py`; it is `tests/test_v94.py`).
- `tests.test_v19`'s Monday-morning failure is not fixed.
- 0.97 to 0.100 were merged while this was being built. Their code (clinic sessions, letters, problem lists and registers) was not broken on
  purpose here. The change to `services/specialty.py` and `specialtyviews.py` in 0.97 and 0.98 is covered only by the tests that were added with it.
- Nothing has run in GitHub Actions (the account is locked for billing), and none of the new pages has been looked at in a real browser.
- Tests: `tests/test_v94.py`, `tests/test_v95.py`, `tests/test_v96.py`.
