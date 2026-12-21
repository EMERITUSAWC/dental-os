# Changes in 0.196: a daily rate for one bed

Since 0.82 a stay in a bed is charged at the daily rate of its ward, and since 0.132 that rate can start on a day. A ward has one rate, so
every bed in it costs the same. A private room, a bed with a monitor or a side room costs more than the bed next to it. This version lets a
manager give a single bed its own rate, with a start day.

Intensive care needed no change: an intensive care ward already has its own rate. The gap was a different price for one bed inside a ward.

## What a clinic can do

- **Give a bed its own daily rate from a day** (managers, on the ward setup page, under the bed). The same day again changes that rate.
- **A stay is charged at its bed's rate in force on the day the stay ended.** A bed with no rate of its own, or a day before its first one,
  uses the ward's rate, as before. A late charge for an old stay still gets the rate of the day it ended.
- **A bed with its own rate does not follow a later change to the ward's rate.** Its own latest rate stays until a manager gives it another
  or removes it. This is deliberate: a private room is priced on its own.
- **A zero rate on a bed is real.** It means the stay cannot be charged, the same as a ward with no rate (the same error is shown). Removing
  the bed's rate puts the bed back on the ward's rate.
- **A rate in the future** is shown with a Not yet label and changes nothing until its day.
- **Moving between beds** works: each stay is charged at the rate of the bed it was in.
- The setup page shows, for each bed, the rate today or "Uses the ward's rate", the bed's own rate list and a form.

## Rules the code keeps

- Managers only. A dentist, assistant or front desk gets 403. A bed or rate of another clinic, or one that does not exist, is a 404.
- A charge already made never changes. The rate and days are copied when charged (0.82).
- The day is checked as in 0.131: a real calendar day from 2000-01-01 to 2100-12-31. The amount may be zero but not negative.
- The database refuses a negative rate and refuses two rates for the same bed on the same day.
- The audit trail says `bed.rate_change` (new or changed) and `bed.rate_change_remove`, against the bed. It never holds an amount or words
  typed by anyone.
- The new table `bed_rate_changes` holds no patient data and is listed in `privacy.NOT_RECORDS`. It has a `clinic_id` and code filters by it.
- Charging many stays at once (`hospitalbill.charge_clear`) uses `bedcharges.charge`, so it prices stays by bed too.
- New French file `i18n_fr_staff196.py`.

## What it does not do

- A bed cannot be given a class or a category name, only a price. There is no list of bed types.
- The ward's rate list and the bed's rate list are separate. Changing the ward's rate does not change a bed that has its own rate.
- There is no way to copy one rate to several beds at once.
- It does not look at the day of the week or the hour, or at what the person's payer covers for a bed.

## What was checked

- Tests: 47 in `tests/test_v196.py` (first written as `test_v151`; renumbered, see below). 44 were written first and watched fail (7 failures and
  35 errors on the first run, from the missing table, functions and routes). 3 more were added after the break tests and were not watched fail
  first; each was shown to catch the break it was written for. One of the first 44 had the apostrophe wrong in my own test (the page writes
  it as `&#39;`); I fixed the test, not the code.
- Break tests: the new code was broken on purpose in 36 places (ordering and the on-or-before rule, zero as a real rate, the ward fallback,
  the audit lines, the clinic filter, the manager-only routes, the 404s, the page text and the table's own checks). 28 were caught at once.
  Of the 8 that got past the first tests, 2 changed nothing, 2 were my own mutations that hit the ward's copy of the same line and not the bed's
  (rewritten to hit the bed's, then caught), and 4 were real gaps (the list order, a rate starting today shown as Not yet, a zero rate shown as
  the ward's, and a remove audit line naming the rate's id where it must name the bed; in my data the two ids were equal). Each now has a test
  that catches it.
- Whole suite on the final merged code (main at 0.195 plus this version, 184 modules). SQLite: 3,788 tests, all passed except `tests.test_v188`.
  PostgreSQL 16: all modules passed except `tests.test_v14` (fails by design on a server built without ICU) and `tests.test_v188`. Five
  modules (`test_v95` to `test_v99`) failed in the first PostgreSQL pass only because my test machine's disk filled up; after I cleared old
  test schemas I ran them again and all five passed.
- `tests.test_v188` (the other build's theatre urgency work, 0.188 on main): its page test looks for "Moved for an urgent case" on the theatre day
  page and does not find it. I ran it on untouched main (e6881fb, no change of mine) and it fails the same way, so it is not from this version.
  I have not found the cause.
- Numbering: first built as 0.151. While it was being tested, another build merged its own 0.151 to 0.195 into main (PR #89), so this is
  renumbered 0.196 (test file, change note and French file `i18n_fr_staff196.py`). A first whole-suite run on the earlier merge (main at
  0.145 and 0.150) also passed on both databases, 3,344 tests on SQLite; the numbers above are from the final run.
- Not checked: the changed ward setup page has not been looked at in a real browser. GitHub Actions has never started a job (billing lock), so
  CI has not run on this. The bed rate has been tried only with made-up data.
