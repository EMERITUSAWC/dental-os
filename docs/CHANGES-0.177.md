# Dental OS 0.177: surgeon preference cards

Since 0.175 each implant and consumable used in a case is recorded on its own. For an operation done often, the same ten or twenty items are typed every time. This step adds preference cards: the consumables usually opened for an operation, so they are recorded in one go and the bill is complete with less typing.

## What it does

- A list of cards (`/theatre/cards`), linked from the theatre list and the items page. Clinical staff can see the cards. A dentist or a manager adds and changes them.
- A card is for one operation, named as it is booked, and for one surgeon or for any surgeon. One card per operation and surgeon, and one for any surgeon. The name is matched without regard to case or extra spaces.
- Each item on a card is a consumable from the theatre price list (0.175), with how many and whether it is opened for every case or held and opened only if needed. A quantity of 0 takes an item off. Implants stay off cards, because each one is picked by its lot.
- A card can be stopped and started again.
- On a case's items page, while the person is in theatre, the card for the case is shown: the surgeon's own card first, then the card for any surgeon. The quantities are filled from the card, with held items at 0. The clinician changes them to what was used and records them in one go. Each item goes through the 0.175 item use, so stock goes down and the price goes on the account in the same way. One refusal, for example not enough stock of one item, records none of them.
- The card page shows, for each item, in how many of the last 20 cases of that operation (and that surgeon, for a surgeon's card) that are over it was used, counting only uses not taken back. A rarely used item can then be moved to hold.
- The audit trail says `theatre.pref_card`, `theatre.pref_item` and `theatre.pref_card_use` (with the number of items), with no names typed.

## Sources

- American College of Surgeons, "7 steps to optimize a preference card": a card led by the surgeon for each procedure, a review of each item for ongoing need, rarely used items moved from opened for every case to available if needed, and tracking what was opened. https://www.facs.org/media/ev4bwr0n/7-steps-to-optimize-a-preference-card.pdf

## Database

- `theatre_pref_cards`: the operation's name, its matching key, the surgeon (empty for any surgeon) and whether it is in use. `UNIQUE (clinic_id, procedure_key, surgeon_provider_id)`, and a unique index for the one card for any surgeon.
- `theatre_pref_items`: an item, a quantity from 1 to 999 and open or hold, one row per item on a card (`UNIQUE (card_id, item_id)`).
- Privacy: a card holds no patient data, so nothing is added to `privacy.py`. The uses recorded from a card are 0.175 item uses, already covered.

## Not built

- Items opened but not used (waste) are not recorded. The usage figure counts what was used, not what was opened.
- Gloves, instruments, trays and the surgeon's notes (position, prep, special requests) are not on the card.
- The usage figure looks at all of the clinic's cases to find the matching ones. A clinic with many thousands of cases would want this kept as a summary.
- Copying a card to another surgeon is not built.

## Tests

`tests.test_v177` (10 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v87 tests.test_v174 tests.test_v175 tests.test_v176 tests.test_v177`, 287 tests, OK (2 skipped).
- PostgreSQL 16: the same modules, 287 tests, OK (6 skipped). After the last test changes, `tests.test_v177` again on PostgreSQL, 10 tests, OK.
- Deliberate breaks: 55 changes to the new code, one at a time. 54 are caught. The one that survives is the clinical staff check when the card is used: the 0.175 item use refuses anyone else with the same words, so nothing a user can see changes.
- The whole suite was not run for this step, and it has not been tried in a real browser.
