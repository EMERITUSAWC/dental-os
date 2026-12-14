# Changes in 0.103: tighter tests for 0.97 to 0.100 (checked again on top of 0.102)

0.97 (clinic sessions and slots), 0.98 (referral letters), 0.99 (a coded problem list and disease registers) and 0.100 (readings at register
reviews, targets and review reminders) were merged without their code being broken on purpose. This step does what 0.101 did for 0.94 to 0.96.
No new screens, no schema change and no change to how the program behaves. It was first built on 0.100. While it was being checked, 0.102 (registers
linked to the Vitals page and to treatment diagnoses) was merged and changed `services/problems.py` and `problemviews.py`, so it was rebuilt on
0.102 and the problem and register code was broken again.

## What was done

- **The code was broken on purpose in 151 places**, one line at a time. For `services/specialty.py` and `specialtyviews.py` only the lines
  added since 0.96 were broken (0.101 did the rest). The other files were `services/problems.py` and `problemviews.py`. A break either switches a check
  off, turns it round, moves a limit by one, removes an audit line, or removes a role check from a page. After each break the tests for those releases
  were run (`test_v96` to `test_v98` for specialty, `test_v99` and `test_v100` for problems and registers).
  - 124 breaks were caught by the tests as they were.
  - 27 got through. They were mostly:
    - **Limits at their exact edge**: a session that starts today, a slot of 5 minutes, a session exactly one slot long, a slot that starts this minute,
      the limit of the free-slot list, a letter of exactly 20 characters, a problem title of 200 characters, a problem resolved on the day it began.
    - **Who may open a page.** Five problem and register routes could lose their clinical-only check without a test failing, and so could the
      book-a-slot route, the add-sessions route (managers only) and the missing-person check on the problem pages.
    - **An audit line** not checked: `register.interval`.
    - **A repeated guard**: the register check in `review()` (the same check is made again in `members()`, with the same message).
- **11 tests were added**: 5 in `tests/test_v97.py` (class `Tightened97`), 1 in `tests/test_v98.py` (`Tightened98`) and 5 in `tests/test_v99.py`
  (4 in `Tightened99`, 1 in `Tightened99Pages`). Every one of them passed on the unchanged code first. One of them (a review for a register that does not
  exist says so) pins down a message but cannot catch the repeated guard described below.
- **The 27 breaks that got through were run again against the new tests.** The specialty ones and the problem ones were run separately:
  - Specialty (0.97 and 0.98 lines): 13 had got through, 10 are now caught, 3 still get through.
  - Problems and registers: after 0.102 was merged, all 86 breaks of `problems.py` and `problemviews.py` were run again against `test_v99`, `test_v100` and
    `test_v102` and the new tests. 81 are caught and 5 get through. The lines 0.102 added (blood pressure from the Vitals page, suggestions, possible
    members) have no break that gets through.
- That leaves 8 that still get through; see below.

## The 8 that still get through

Five make no difference to what a user sees. Three I could not show to be harmless.

- `specialty.py:404`, the "is this a whole number" check in `get_session`: on SQLite a wrong value simply finds nothing. On PostgreSQL a text value there
  would be refused by the database with an error instead, so the check is kept as a guard (the same case as in 0.101).
- `problems.py:285`, the register check in `review()`: `members()` makes the same check with the same message straight after it.
- `db.commit()` in the `_do` helpers (`specialtyviews.py:225`, `problemviews.py:19`, and `problemviews.py:117` in the remind route): the application
  commits every request that did not fail in `after_request`, so the page's own commit repeats it.
- `db.rollback()` after a refused change in `specialtyviews.py:229` (the letter page), `problemviews.py:22` (`_do`) and `problemviews.py:121` (the remind
  route): I could not find a refusal in these that comes after something was written, but I have not shown that none can exist. They are kept as a
  safety net.

## Not in this version

- No change to the code that the releases added. Only tests and the version lines.
- The break tests of `services/specialty.py` and `specialtyviews.py` cover the lines added in 0.97 and 0.98. The 0.96 lines were done in 0.101.
- The registers' code groups and the starter wording of the reminder were not checked clinically. That is for the clinic.
- `tests.test_v19`'s Monday-morning failure is not fixed.
- Nothing has run in GitHub Actions (the account is locked for billing), and none of the new pages has been looked at in a real browser.
- Tests: `tests/test_v97.py`, `tests/test_v98.py`, `tests/test_v99.py`.
