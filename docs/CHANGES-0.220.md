# Dental OS 0.220: a payer's price for a medicine

Payers set their own prices for medicines. Ghana's NHIS pays medicines from its own Medicines List prices, and insurers and company schemes often do the same. Until now a medicine on a claim could only be priced through the payer's single price for "Medicine", whatever the medicine was. This step lets a manager give each medicine its own price for each payer.

## What it does

- On Pharmacy set-up, under each linked medicine, a manager can add a payer's price for one unit from a given day. The same payer and day again changes that price, and a payer's price can be removed. Only active payers are offered.
- On a claim to that payer, a medicine line is allowed at the payer's price in force on the day it was handed over, times the quantity. This works for a whole dispense and for the rest of one handed over later, each with its own quantity.
- A contracted payer's difference from the clinic's price is written off as for any treatment. A second payer works out what the person still owes from the main payer's medicine price.
- With no price for that payer and medicine on that day, the claim uses the payer's usual price, as before.
- The person's account is still charged the clinic's own price. Nothing already claimed changes.
- Each change and removal is in the activity log with the payer number and the day only.

## Not done yet

- An upload of a payer's whole medicine price list (for example the NHIS Medicines List) from a file.
- Estimates before a dispense do not show the payer's medicine price, since a medicine is charged only when it is handed over.

## Tests

`tests.test_v220` (11 tests): prices by payer and day, refusals storing nothing, removal and the activity log, claims to the main payer, a payer with no price, the rest handed over later, a second payer before and after the main claim, and the set-up page in English and French.

What was run: see the pull request.
