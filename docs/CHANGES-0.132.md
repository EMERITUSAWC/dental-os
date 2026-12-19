# Changes in 0.132: bed day rates that start on a day

Bed prices change on a day, like the rest of a hospital price list. Until now a ward had one daily rate, so a stay from before a rise that
was charged late was charged the new rate. This version gives a ward daily rates that start on a date. It follows 0.131, which did the same
for tariff groups.

## What a clinic can do

- **Give a ward a daily rate from a day** (managers). On the Set up wards and beds page each ward has a Rate changes section: the day the rate
  starts and the new rate. A zero rate is allowed and means no charge. The same ward and day again changes that rate. A rate change can be
  removed.
- **Charge with the rate of the day.** A finished stay is charged with the rate in force on the day it ended: the rate with the latest start
  day on or before that day. If none has started, the ward's own rate is used, as before. A ward with no rate changes works exactly as it did.
- **See the rate you will get.** The list of stays to charge on a person's bed charges page shows the amount at the rate that charging would
  use. The setup page shows the rate today for each ward. Rate changes that have not started yet are marked.
- Charges already made never change. A charge that was voided and made again takes the rate in force on the day the stay ended.

## Rules the code and the database keep

- A start day is a real calendar day from 2000-01-01 to 2100-12-31. A refused request changes nothing.
- One rate per ward and day, kept by the database. A rate cannot be negative.
- A rate change belongs to a clinic and to a ward of that clinic. Another clinic cannot see, change or remove it.
- The audit trail says `ward.rate_change` (new or changed) or `ward.rate_change_remove`, with the ward, and never the rate or any typed words.
- The table holds the clinic's own settings and nothing about any patient, so it is listed in `privacy.NOT_RECORDS`.

## What it does not do

- A stay is charged as a whole at the rate on the day it ended. It is not split at a rate change, so a stay that began before a rise and ended
  after it is all charged at the new rate. Splitting would need a charge per rate, and the charge record holds one rate.
- Bed rates do not differ by bed class, room type or payer. Medicine prices (0.83) are unchanged.
- No rate is shipped.

Tests: `tests/test_v132.py`. French is in `i18n_fr_staff85.py`.

## What was checked

- Tests: 40 in `tests/test_v132.py`.
- The whole suite was run once, on the top of the stack (0.135, which holds 0.130 to 0.135 on top of main at 0.115). SQLite: 113 modules, 2,951 tests, all passed. PostgreSQL 16: 113 modules, 2,951 tests, all passed except `tests.test_v14` (the case-blind user names need ICU, which this PostgreSQL build does not have; the known expected failure).
- Break tests: the new code was broken on purpose in 36 places (the rate lookup, validation, the views, the templates, the schema, privacy). 35 were caught. One is equivalent and left.
- Not checked: the new screens have not been looked at in a real browser. GitHub Actions has never started a job (billing lock), so CI has not run on this.
