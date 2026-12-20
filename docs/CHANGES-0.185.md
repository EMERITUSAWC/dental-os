# Dental OS 0.185: readings for children, against the clinic's own limits

The nursing readings (0.90) use NEWS2, which is for adults, so a set for anyone under 16 was refused and children's readings had nowhere to go. Children's early warning charts (the UK's National PEWS, the WHO's ETAT signs and many hospitals' own charts) differ by country, by hospital and by age. So this step ships no limits: the clinic copies its own.

## What it does

- A manager sets age bands (Children's limits, `/children/limits`): a name and an age range in months, from birth up to 16 years. Bands in use cannot overlap. A band can be taken out of use.
- For each band, the manager types the low and high limit of each reading: breathing rate, pulse, oxygen level, top blood pressure and temperature. Either limit may be blank.
- Clinical staff record a set of readings for a child who is here (an inpatient, a day case or an emergency) on the child's page (`/children/patient/<id>`): breathing rate, pulse, oxygen level, temperature, how awake (alert, voice, pain, unresponsive, as AVPU), and if taken the top blood pressure, whether on oxygen and whether staff or family are worried.
- The set is checked against the band for the child's age on that day. A reading below the low limit or above the high one is flagged, and so is a child who is not alert and a worry from staff or family. With no band for the age, only the last two are flagged.
- A flagged set needs a response: who was told or what was called, from the same list as the adult readings, recorded once with its time. A wrong set is struck out with a reason and kept.
- The children's board (`/children/readings`, linked from the nursing board) lists every child here with their latest set, its flags, and "Response needed" when one is due.
- The audit trail says `childobs.record` (clear or flagged), `childobs.respond`, `childobs.strike`, and the band and limit changes, never the readings.

## What it is not

It is a record and a prompt, not a score. What a flag means and what to do is the clinician's decision. It gives no total and no monitoring frequency.

## Database

- `child_obs_bands` and `child_obs_limits`: the clinic's setting. The database refuses a band whose end is not after its start, an age over 192 months, a limit pair whose low is not below its high, and a reading not on the list.
- `child_observations`: the readings, with the band used and the flags. Patient data (privacy.DIRECT).

## Not built

- No score or chart of the readings over time (the adult chart is 0.167).
- No capillary refill time, no pain score and no weight.
- No reminder when a set is due.

## Tests

`tests.test_v185` (10 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v90 tests.test_v185`, 294 tests, OK (2 skipped). `tests.test_v185` was run again alone after the last changes: OK.
- Deliberate breaks: 59 changes to the new code, one at a time. Two of them found code that nothing used (a filter no caller asked for, and limits passed to a page that did not show them), which was removed. Of the 57 left, 56 are caught. The one left changes nothing a user can see: on the children's board, dropping the outer check for struck-out sets, which the inner choice of the latest set already makes.
- PostgreSQL 16: not yet run for this step. The whole suite has not been run for this step yet. It has not been tried in a real browser.
