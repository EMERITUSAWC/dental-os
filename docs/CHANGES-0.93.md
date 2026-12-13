# Changes in 0.93: import tools, tighter tests and one fix

0.91 added the import tools. This step checks them harder and fixes the one real fault that turned up. No new screens.

## What was done

To see whether the 0.91 tests would notice a mistake, the import code (`dental_os/services/migrate.py` and `dental_os/migrateviews.py`)
was broken on purpose in 62 places, one at a time, and the tests were run after each break.

- 30 of the 62 breaks were caught by the 0.91 tests.
- 32 got through. Two of those change nothing a person can see. Two sat on the Excel time code that is fixed below. The other 28
  were real gaps, and each now has a test that fails when the break is put back.
- One of the 28 matters for patient safety: two records with the same name and no date of birth on either must never be joined as
  one person. That case is now tested for a date of birth that is missing and for one that is an empty string.

## The fix

- Times in Excel cells are rounded to the nearest minute first, then split into day and time. Before, 23:59:59.9 gave "24:00" or
  the wrong day. Now it reads as midnight of the next day.

## What did not change

- No schema change, no new words in the screens, no new patient table.
- The import rules, the duplicate rule and the file fingerprint are as in 0.91.

## Tests

- The new tests are in `tests/test_v91.py` with the others for the import tools, which went from 22 to 38.
