# Changes in 0.161: charts of nursing readings

Nursing (0.90) records each set of readings with its NEWS2 score, but shows them only as a table, so a slow change is easy to miss. This version
adds charts.

## What changes

- On a person's nursing page, while a stay is going on, a **Charts** section shows a line for each reading set that has not been struck out:
  breathing rate, oxygen saturation, systolic blood pressure, pulse, temperature and the NEWS2 total.
- The window can be 24 hours, 3 days (the default) or 7 days.
- On each chart the band where that part of NEWS2 scores 0 is shaded (oxygen saturation on scale 1), and the NEWS2 chart marks the totals of 5
  and 7. A value outside the chart's range is drawn at its edge in red. Each point shows its time and value when pointed at, and each chart has
  a text label for screen readers with the number of readings and the latest value.
- Nothing new is stored; the table of readings stays the record.

## Source

- Royal College of Physicians, National Early Warning Score (NEWS) 2, 2017: the chart, the score bands of each reading and the response
  triggers at totals of 5 and 7.

## Not in this version

- No scale 2 band for oxygen saturation, no diastolic line, no pain line, no printing, and no chart for people under 16 (readings are adults
  only).

Tests: `tests/test_v161.py` (4), plus `tests.test_v90`, `tests.test_v111`, `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. All 27
deliberate breaks of the new code are caught. Not yet run on PostgreSQL or in a browser.
