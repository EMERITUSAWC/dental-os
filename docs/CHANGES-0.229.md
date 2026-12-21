# Dental OS 0.229: the controlled drugs register

Since 0.83 a controlled medicine can only be dispensed by a manager, and since 0.108 a controlled ward dose needs a witness. There was no register: no running balance for each controlled item, no second person on each movement, and no record of stock checks. This step adds one, built on the stock moves that already exist, so nothing is entered twice.

## What it does

- A manager puts a stock item on the register. The register page lists items linked to a medicine marked controlled that are not on it yet.
- Every stock move of an item on the register is a line, whichever screen made it: received, dispensed, used in theatre, wasted, corrected or counted. Each line shows the date, what happened, the quantity, the running balance and who made it. A line that supplied a person (a dispense, an owed rest handed over, or a theatre use) shows who it was for, linked to their record.
- Lines from before the item was put on the register are shown, with the balance, marked "Before the register", and need no witness, so an item with a long history does not fill the list of lines waiting for a witness. (Added on the 0.233 branch.)
- A second member of the clinical staff witnesses a line, signed in as themselves. The person who made the move cannot witness it, and a line is witnessed once. The register shows how many lines wait for a witness.
- A stock check: one person counts what is on the shelf; the book balance is kept beside it; a second person, signed in as themselves, confirms it. A difference is shown on the check. A check never changes the stock: a manager corrects the stock in the usual way, and that correction becomes a line too.
- A manager can set how often each item should be checked (1 to 31 days). An item not confirmed within that time shows "Check due". No interval is built in.
- The register keeps no typed words. The activity log says `cd.add`, `cd.witness` (with the kind of move), `cd.check` and `cd.confirm` (with "match" or "differs"), and `cd.interval` ("set" or "off").
- The database refuses a check confirmed by the person who counted, a second open check of the same item, an item put on the register twice, and an interval outside 1 to 31 days.

## Sources

Read on 21 December 2026:

- NICE NG46, Controlled drugs: safe use and management, recommendations. 1.1.12: stock checks of all controlled drugs entered into the register, checking the balance in the register against current stock, recording the date and signature of the person checking; "for most organisations stock checks should be at least once a week", more or less often depending on circumstances; two people present if possible. 1.7.4: the witness to administration is recorded. 1.8.4: the person witnessing destruction signs.
- The Misuse of Drugs Regulations 2001, Schedule 6 (form of register, Part II: entries for supply).

## Not done yet

- The person's address is on their record, not on the line. Only the dispense of one person is tested for who it was for; the owed rest and theatre use are joined the same way but not tested with real data yet.
- No separate witness for destruction of stock, and no record of the authorised person for Schedule 2 destruction.
- Ghana's own rules (Narcotics Control Commission) were not checked for this step.

## Tests

`tests.test_v229` (9 tests): putting an item on the register, items that should be on it, lines and the running balance, a dispense becoming a line, witnessing, a stock check with its confirmation, the database rules, the check interval, and the pages.

What was run: see the pull request.
