# Changes in 0.134: payer prices that start on a day

A payer such as the NHIA sets the price it pays for a tariff group, and changes it on a day. 0.131 gave the clinic's own price a start day and
0.133 let an import carry one, but a payer's price still had one value for all time. This version gives the payer's price a start day too, so
a claim for a visit from before a change is still worked out at the old price.

## What a clinic can do

- **Give a payer a price from a day** (managers). Choose a payer on the tariff page and a Payer price changes section appears: pick a group, a
  start day and a price. The same payer, group and day again changes that price instead of adding a second one.
- **See what a payer pays today.** With a payer chosen, the list shows the payer's price in force today, and the changes below it, with a
  Not yet label on one that has not started.
- **Remove a change.** The earlier price is back at once.
- **Import a payer's list with a start day.** In 0.133 this was refused. Now each group already here gets a dated payer price from that day and
  keeps its single price for earlier days. A group that is new takes the payer's price at once.

## How a price is picked

For one payer, group and day: the latest dated price that started on or before the day; if none, the payer's single price (`payer_fees`); if
the payer has none, the clinic's own price. `benefits.line`, through `insurance.allowed_fee`, passes the day: for a claim for finished work that is the day the treatment was done, for an
estimate or a pre-authorisation it is today. Without a
day, `allowed_fee` works exactly as before, so nothing that called it before changes.

## Rules the code and the database keep

- The day is checked as in 0.131: a real calendar day from 2000-01-01 to 2100-12-31.
- The payer must be one of the clinic's own and the group must be a tariff group of the clinic. Another clinic's payer or group is "not found".
- One row per payer, group and day (the database enforces it). A negative price is refused by the database as well as the code.
- Only managers can add or remove a change. A change of another clinic cannot be removed (404).
- The audit trail says `tariff.payer_price` (new or changed), `tariff.payer_price_remove` and, for an import, `tariff.import` with the day.
  It never holds the price or typed words.
- The table `payer_fee_changes` carries `clinic_id`, holds no patient data and is listed in `privacy.NOT_RECORDS`.

## What it does not do

- Claims already made never change, and nothing here re-prices them.
- A pre-authorisation, and the estimate on a plan, are worked out for today, so they use the price in force today. Only a claim for finished
  work uses the day the treatment was done.
- The payer's own Price list page (`/finance/payers/<id>/fees`) and the CSV download of a payer's tariff list still show the payer's single
  price, not the price in force today. Dated prices are on the tariff page.
- One start day for a whole import file. There is no start day column.
- A group that is new has no earlier price, so a visit from before the day would be worked out at the new price too.
- No tariff is shipped.

Tests: `tests/test_v134.py`. French is in `i18n_fr_staff87.py`. The 0.133 test that expected a payer's list with a start day to be refused was
removed, because that is now allowed.

## What was checked

- Tests: 47 in `tests/test_v134.py`, written first and watched fail (41 at the time: 3 failures and 37 errors, all because the new code was missing).
- The whole suite was run once, on the top of the stack (0.135, which holds 0.130 to 0.135 on top of main at 0.115). SQLite: 113 modules, 2,951 tests, all passed. PostgreSQL 16: 113 modules, 2,951 tests, all passed except `tests.test_v14` (the case-blind user names need ICU, which this PostgreSQL build does not have; the known expected failure).
- Break tests: the new code was broken on purpose in 46 places (the price lookup, the day, the claim, the scheduling checks, the import, the views and access, the template, the schema, privacy). 43 were caught at once. Three got past: one is equivalent and left (cutting the day to ten characters or not, which gives the same answer), and two were real gaps that now have tests (the payer picker kept on the form, and who made a change on the import path). A payer price of zero being treated as no price also has its own test. All 45 that are not equivalent are now caught.
- Not checked: the new screens have not been looked at in a real browser. GitHub Actions has never started a job (billing lock), so CI has not run on this.
