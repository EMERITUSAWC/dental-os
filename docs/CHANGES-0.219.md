# Dental OS 0.219: a medicine's price from a given day

Since 0.83 each medicine linked to a stock item has one price per unit, and a new price applies at once. Hospitals and pharmacies change prices on a set day, often after a supplier's new list or a tariff review, so this step lets a manager enter the new price ahead of time.

## What it does

- On Pharmacy set-up, under each linked medicine, a manager can add a price that starts on a given day. A price for a day that is already there is changed, not added twice. A dated price can be removed.
- A dispense is charged at the latest dated price that started on or before the day it is handed over. Before the first dated price, the price on the link is used, as before.
- The pharmacy queue shows the price in force today. A price that has not started yet is marked "Not yet" on the set-up page.
- The price of a dispense already made never changes, and a part supply still owed keeps the price of its dispense.
- Each change and removal is in the activity log with the day only, never an amount typed or anything about a person.

## Not done yet

- Prices per payer (for example NHIS or a company scheme) for medicines. Planned next.
- A price list upload (CSV) for many medicines at once.

## Tests

`tests.test_v219` (7 tests): the price on a day before, on and after each dated price, changing the same day, refusals storing nothing, dispensing at today's price, the queue, removal and the activity log, and the set-up page in English and French.

What was run: see the pull request.
