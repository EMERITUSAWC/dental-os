# Changes in 0.133: a tariff list imported with a start day

A payer such as the NHIA publishes a whole new list that begins on a day. Until now the import overwrote each group's one price, so a visit
from before the day that was charged late got the new price. 0.131 added prices that start on a day. This version lets the import carry the
day, so a whole list can be loaded in one go.

## What a clinic can do

- **Give the import a start day** (managers). The Import a list form has an optional Prices start on date. Leave it empty and the import works
  exactly as before.
- **With a day**, each group already here keeps its own price for earlier days and gets the new price as a dated price (0.131) from that day.
  A visit or a theatre case that ended before the day is still charged the old price, even when it is charged after the import.
- **A group that is new** has no earlier price, so it takes the price at once and gets no dated price.
- **The preview** says which day the prices start on and how many groups got a dated price. A preview saves nothing.
- Loading the same list again with the same day changes those dated prices and does not add rows. A later list with a later day stacks on the
  first.
- Names and what a group applies to change as they always did.

## Rules the code and the database keep

- The day is checked as in 0.131: a real calendar day from 2000-01-01 to 2100-12-31. A bad day refuses the whole import and saves nothing.
- A start day with a payer's list is refused: a payer's price has no start day yet.
- A row that cannot be read makes no price and is listed with its line number, as before.
- A failure part way through an import keeps nothing.
- The audit entry `tariff.import` gains ", starts <day>" when a day is given. It still holds only counts and the day, never typed words.

## What it does not do

- One start day for the whole file. There is no start day column, so a list that mixes days is loaded as one file per day.
- A payer's own price (the payer price list) has no start day. Estimates and claims still use the payer's single price.
- A group that is on the clinic's list but missing from the file is left as it is. Nothing is switched off at the day.
- A group created by a dated import has no earlier price, so a visit from before the day would be charged the new price too.
- No tariff is shipped.

Tests: `tests/test_v133.py`. French is in `i18n_fr_staff86.py`.

## What was checked

- Tests: 26 in `tests/test_v133.py`, written first and watched fail (5 failures and 19 errors before the code).
- The whole suite was run once, on the top of the stack (0.135, which holds 0.130 to 0.135 on top of main at 0.115). SQLite: 113 modules, 2,951 tests, all passed. PostgreSQL 16: 113 modules, 2,951 tests, all passed except `tests.test_v14` (the case-blind user names need ICU, which this PostgreSQL build does not have; the known expected failure).
- Break tests: the new code was broken on purpose in 19 places (the dated write, the start day check, the payer refusal, the result, the audit line, the view and the form). 17 were caught at once. One got past: the result did not carry the day for the preview, and that now has a test. One is equivalent and left: the preview counts groups with a new dated price from the changed count instead of the dated count, and with a start day they are always the same number.
- Not checked: the new screens have not been looked at in a real browser. GitHub Actions has never started a job (billing lock), so CI has not run on this.
