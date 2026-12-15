# Changes in 0.107: medicine batches

Stock has kept expiry dates since 0.8, and counts the stock that expires first as used first. But nothing stopped expired stock from being handed
over at the pharmacy (0.83), the supplier's batch (lot) number was not kept, and when a supplier or the regulator recalled a batch there was no
way to find who had received it. This version closes those three gaps.

## What a clinic can do

- **Keep the batch number** of each delivery, typed on the stock item page with the expiry date. It is kept in capitals and shown on the
  batch list and in the history.
- **Hand over only good stock.** Dispensing takes medicine from batches that are in date and not recalled, the one that expires first
  first. If only expired or recalled stock would cover it, the dispense is refused and nothing changes. Stock with no expiry date counts as
  in date. Stock expiring today is still in date.
- **See which batches a dispense came from.** Each dispense keeps its batches, with the batch number and expiry copied, so a later change
  cannot alter the record. A dispense that took the end of one batch and the start of the next has two rows.
- **Take a dispense back** (managers): each part goes back to the batch it came from.
- **Write a batch off** (managers): what is left of it is recorded as wasted, for example when it has expired.
- **Recall a batch** (managers): it is never handed over again. What is left still counts in the level until it is written off.
- **See who received a batch**: the new "Who received it" page for each batch lists every person handed medicine from it, how many, when,
  and whether it was taken back. Nothing is sent from that page.
- **See stock in date** on the pharmacy queue, when some of the stock is out of date.

## Rules the code keeps

- A move taken from one batch (a dispense, a write-off, a dispense taken back) counts against that batch only. Every other move going out is
  still taken from the batch that expires first, as before.
- A batch cannot go below zero, and more cannot be put back into a batch than was taken out of it.
- A batch number goes only with stock coming in: letters, digits, dashes, dots, slashes and spaces, up to 40 characters.
- The activity log says a batch was recalled and which delivery, never the batch number typed.

## Not in this version

- The recall list is per batch; there is no search across items by batch number, and no message is sent to the people on it.
- The ward round (0.106) does not take stock when a dose is given.
- Hand use from the stock page (Used, Wasted) is still counted soonest expiry first and is not stopped for expired stock.
- Recalling marks the delivery itself, the one place where a stock row is changed after it is written (the date and who did it).

Tests: `tests/test_v107.py`.
