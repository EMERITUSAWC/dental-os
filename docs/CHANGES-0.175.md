# Changes in 0.175: ward safety board

The safety checks built from 0.166 to 0.174 each have their own board. A ward team at its safety huddle needs them together, for the people in
its beds. This version adds one page for that.

## What changes

- **Ward safety board** (`/safety`, linked from the wards page), for clinical staff, for all wards or one: one row per person in a bed, with
  the bed, the person and their age, and a cell for each check:
  - NEWS2: the latest score and level, from the readings not struck out;
  - sepsis: an open screen, red when its band is high or moderate;
  - VTE: the latest assessment, amber when the risk is increased;
  - pressure ulcers: the latest risk;
  - falls: whether assessed, and the falls this stay;
  - nutrition: the latest 'MUST' risk;
  - delirium: the latest 4AT band, or the clinical assessment's outcome once recorded.
- A check is marked missing only where it is due for the person's age: NEWS2 and VTE from 16, pressure ulcers and 'MUST' from 18, falls and
  delirium from 65. Each ward shows how many people are missing each check.
- Nothing new is stored; the page reads what the other pages recorded.

## Sources

- The ages follow the guidance behind each check: NICE NG89 and NG253 (16 and over), NICE CG179 and CG32 (adults), NICE NG249 and CG103 (65 and
  over).

## Not in this version

- No safety cross or day-by-day tally, no printing, no huddle notes, and no check for children.

Tests: `tests/test_v175.py` (5). Run alone, and with `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. All 32 deliberate breaks of
the new code are caught. Not yet run on PostgreSQL or in a browser.
