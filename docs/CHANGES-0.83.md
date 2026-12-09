# Changes in 0.83: pharmacy dispensing

Prescriptions (existing) say what a person should take. Now the clinic can hand the medicine over. Dispensing takes the stock down and puts the price
on the person's account. This is the fourth step from a dental clinic towards a hospital, and the first one that joins prescriptions, stock and money.

## What a clinic can do

- **Link each medicine to a stock item and set a price for one unit** (managers only), on the new Pharmacy set-up page. A price of 0 means "no charge".
- **See what is waiting** (clinical staff), on the new Pharmacy page: medicines prescribed in the last 30 days that have not been handed over, with the
  quantity wanted, the price and how many are in stock.
- **Dispense one prescription item** (clinical staff). Stock goes down by the quantity handed over. When the price is above 0, the amount becomes
  finished work called "Medicine" on the person's account, so it appears in their balance and statement and can go on an invoice.
- **Take a dispense back** (managers only, with a reason). The stock comes back, the charge is voided, and the item can be dispensed again.
- **Controlled medicines** can only be dispensed by a manager.

## Rules the code keeps

- A prescription item has one live dispense at a time. A second try is refused, and the database refuses it too (a unique index on live dispenses).
- A cancelled prescription cannot be dispensed. A medicine that is not linked to a stock item cannot be dispensed.
- The quantity must be a whole number above 0. If the stock holds fewer than that, the dispense is refused and nothing changes.
- The quantity, the unit price and the amount are copied onto the dispense. Changing the price later never changes a dispense already made. The database
  refuses an amount that is not quantity times price.
- The charge is dated the day of dispensing. A closed accounting period refuses a dispense that carries a charge, like any other work.
- If the charge was already voided on the treatment screen, taking the dispense back still returns the stock and does not void it twice.
- Another clinic's prescriptions, stock, links and dispenses are never found. Front desk staff cannot open the pages or dispense.
- Audit trail: `pharmacy.link`, `pharmacy.dispense`, `pharmacy.return`. They say what happened (and the number of units), never words typed by anyone.

## Privacy and records

- `drug_stock` holds which stock item each medicine comes from and its price, and nothing about any patient (listed in `privacy.NOT_RECORDS`).
- `dispenses` is part of the full copy of a person's record (`privacy.DIRECT`). The money itself is the finished work on the account, which was
  already covered.

## Not in this version

- One dispense per prescription item, with the quantity the clinic types in. No part-dispensing, no repeats or refills.
- The unit text on a prescription quantity is not read. The number handed over is entered by the person dispensing.
- No batch or expiry picking. Stock comes off the item as a whole.
- One flat price per unit. No price by payer, by NHIS tariff or by time of year.
- No giving of medicine on the ward (administration records), and no drug interaction or allergy check at dispensing.
- "Medicine" is a procedure code created the first time it is needed (code MEDICINE, category Pharmacy, not offered in the dental pick lists).
- Tests: `tests/test_v83.py`.
