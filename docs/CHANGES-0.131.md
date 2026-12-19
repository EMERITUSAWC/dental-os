# Changes in 0.131: dated tariff prices

Hospital price lists change on a day. The NHIA raised its prices from August 2026. Until now a tariff group had one price, so a visit from
before a change that was charged late was charged the new price. This version gives a group prices that start on a date.

## What a clinic can do

- **Give a group a price from a day** (managers). On the Tariff groups page, the new Price changes section takes a group, the day the price
  starts and the price. A zero price is allowed. The same group and day again changes that price. A price change can be removed.
- **Charge with the price of the day.** A finished visit is charged with the price in force on the day it ended. A theatre case is charged with
  the price in force on the day the person left theatre. The price in force is the one with the latest start day on or before that day. If no
  price has started yet, the group's own price is used, as before. A group with no price changes works exactly as it did.
- **See the price you will get.** The group picker on a person's hospital charges page shows the price on the day of that visit or case. The
  Tariff groups list has a Price today column. Price changes that have not started yet are marked.
- Charges already made never change, and a charge that was voided and made again takes the price in force on the day of the visit.

## Rules the code and the database keep

- A start day is a real calendar day from 2000-01-01 to 2100-12-31. A refused request changes nothing.
- One price per group and day, kept by the database.
- A price change belongs to a clinic and to a tariff group of that clinic. Another clinic cannot see, change or remove it.
- The audit trail says `tariff.price` (new or changed) or `tariff.price_remove`, with the group, and never the price or any typed words.
- The table holds the clinic's own settings and nothing about any patient, so it is listed in `privacy.NOT_RECORDS`.

## What it does not do

- A payer's own price (the payer price list) has no start day. Estimates and claims still use the payer's single price.
- The CSV and Excel import has no start day column, so a new list is imported as the group's own price, and dated changes are entered on the page.
- Bed charges (0.82) and medicine prices (0.83) are unchanged: they still use one rate.
- No tariff is shipped.

Tests: `tests/test_v131.py`. French is in `i18n_fr_staff84.py`.

## What was checked

- Tests: 40 in `tests/test_v131.py`.
- The whole suite was run once, on the top of the stack (0.135, which holds 0.130 to 0.135 on top of main at 0.115). SQLite: 113 modules, 2,951 tests, all passed. PostgreSQL 16: 113 modules, 2,951 tests, all passed except `tests.test_v14` (the case-blind user names need ICU, which this PostgreSQL build does not have; the known expected failure).
- Break tests: the new code was broken on purpose in 37 places (price lookup, validation, charging, views, templates, schema, privacy). 8 got past the first tests, and each got a new test and is now caught. One change is equivalent and left: checking the price before the day instead of after, which refuses the same requests.
- Not checked: the new screens have not been looked at in a real browser. GitHub Actions has never started a job (billing lock), so CI has not run on this.
