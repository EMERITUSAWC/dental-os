# Changes in 0.174: food and drink chart

The 'MUST' screen (0.171) tells staff, for a person at medium risk, to record food intake for 3 days and then decide whether intake is adequate.
There was nowhere to record it. This version adds the chart and its review.

## What changes

- **Food and drink chart** for each stay (`/food/visit/<id>`, linked from the nutrition pages), for clinical staff:
  - each meal or snack (breakfast, mid-morning, lunch, afternoon, supper, evening, other) with how much was eaten (none, a quarter, half,
    three quarters, all), whether a nutritional supplement was taken, and drinks in millilitres;
  - an entry put in by mistake is struck out with a reason and stays on the chart, crossed out;
  - the chart by day, newest first, with the drinks total and the share of meals with half or more eaten.
- **Review after 3 days**: once 3 days have passed since a medium-risk screen, a clinician records whether intake was adequate. The software
  does not decide that; the clinician does.
- **Board** (`/food`): people on a 3-day chart, with the day they are on or "review due", and people whose latest review found intake
  inadequate.

## Rules the code keeps

- A meal needs how much was eaten, and the other way round; a supplement goes with a meal; drinks are whole millilitres from 1 to 3000; an
  entry needs a meal or a drink; no entry before the stay began; one review per medium-risk screen, not before 3 days have passed.
- The database refuses a meal without its portion, an empty entry, a supplement with no meal, drinks out of range, a struck entry without its
  reason, time and person, and a second review of the same screen.

## Source

- BAPEN, 'MUST' flowchart and guide: in hospital, medium risk means observe by documenting dietary intake for 3 days; if adequate, little
  concern and repeat screening; if inadequate, clinical concern: follow local policy, set goals, improve and increase overall intake.

## Not in this version

- No energy or protein counts, no menu or ward kitchen link, no fluid targets (fluid balance is 0.111 and stays separate), and no chart for
  people who are not on a stay.

Tests: `tests/test_v174.py` (8). Run alone, and with `tests.test_v09`, `tests.test_v57` and `tests.test_v171`, on SQLite: all passed. All 65
deliberate breaks of the new code are caught. Not yet run on PostgreSQL or in a browser.
