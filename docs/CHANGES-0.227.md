# Dental OS 0.227: anaesthetic drugs taken from stock

Since 0.162 the anaesthetic record keeps each drug given as typed words, with no link to stock (listed as a gap in docs/GAPS-2026-12.md). Theatre consumables have been taken from stock since 0.181. This step joins the two.

## What it does

- When recording a drug on the anaesthetic record, a clinician can also pick a consumable from the theatre price list and how many. The use is recorded exactly as any theatre item: stock goes down from the soonest-expiring batch in date, each batch is kept, and any price goes on the account (0 when it is part of the operation's price).
- The drug line keeps the use and shows "2 of Propofol 200 mg ampoule from stock", and "taken back" if a manager takes the use back, which returns the stock and voids the charge.
- A drug without stock is recorded as before. An implant, an item off the list or one switched off is refused, and so is a quantity that is not a whole number from 1 to 999 or more than is in stock. A refusal stores nothing.
- The activity log is unchanged: it never carries a drug or a dose.

## Not done yet

- A controlled drug register for theatre (who drew up, who witnessed, what was wasted).

## Tests

`tests.test_v227` (4 tests): a drug from stock with the account and taking it back, a drug without stock, refusals storing nothing, and the page.

What was run: see the pull request.
