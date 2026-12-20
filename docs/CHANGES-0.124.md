# Changes in 0.124: vaccines and family planning supplies from stock

Immunisations (0.117) and family planning (0.123) recorded what was given, but the stock list (0.107 batches) did not go down, and a recalled batch
could not be traced to the children who had it. This version joins them.

## What a clinic can do

- **Link a dose to a stock item** (managers, on the Immunisation schedule). Recording that dose then takes one unit from stock. With a batch number
  typed, it comes from that batch; left empty, from the batch that expires first, and that batch's number is recorded on the dose.
- **Link a family planning method to a stock item** (managers, on Family planning). A visit that gives an amount of a linked method takes that
  amount from stock, from the batches that expire first.
- **Put it back when it was not given.** Striking out a dose or a visit has a box to put what was taken back into its batch, for a record made by
  mistake. Without the box, the stock stays used (for example a dose given but recorded on the wrong person).
- **Trace a batch.** A stock batch's page now also lists everyone given a vaccine dose or a family planning supply from it, struck-out ones shown as
  such, alongside the medicines handed over from it.

## Rules the code keeps

- Expired or recalled stock is never used. If there is not enough in date, nothing is recorded and nothing is taken.
- A typed batch number must be a batch of that item that is in stock, in date and not recalled.
- Only a manager links a dose or a method to stock, and only to an item of this clinic that is in use.
- Doses and methods that are not linked work as before.
- The activity log says a link was made or removed and whether a struck-out record put its stock back, never a batch number.

## Not in this version

- No open-vial rule for multi-dose vials (one dose is one unit of stock).
- No cold chain (fridge temperature) record.

Tests: `tests/test_v124.py`.
