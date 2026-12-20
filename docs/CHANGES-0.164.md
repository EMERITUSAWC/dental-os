# Changes in 0.164: the falls assessment uses the 4AT

The falls assessment (0.158) has a part for a delirium screen, and the 4AT (0.160) records that screen, but the two did not know about each
other.

## What changes

- On a stay's falls page, the delirium part of the assessment form shows the stay's latest 4AT (its score and time), linked to the delirium
  page.
- When that 4AT is newer than the last falls assessment, the delirium part is offered already ticked. Staff can still untick it; nothing is
  ticked or saved for them.

## Not in this version

- The other parts (lying and standing blood pressure, medicines review) are not yet drawn from other records.

Tests: `tests/test_v164.py` (2), plus `tests.test_v158`, `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. All 6 deliberate breaks
of the new code are caught. Not yet run on PostgreSQL or in a browser.
