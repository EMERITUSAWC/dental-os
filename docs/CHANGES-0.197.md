# Changes in 0.197: medicine prices by day and by payer

Since 0.83 a medicine has one price for a unit. It could not start on a day, so a rise on the first of the month had to be typed in at
midnight, and a payer such as the NHIA could not have its own price for a medicine. This version adds both, using the same pattern that
treatment, bed and tariff prices already use (0.131, 0.132, 0.134, 0.196).

## What a clinic can do

- **Give the clinic's price for a medicine a start day** (managers, on the pharmacy set-up page, under the medicine). The same day again changes
  that price. A price in the future is shown with a Not yet label and changes nothing until its day.
- **Give a payer its own price for a medicine from a day.** Pick the payer, the day and the price for one unit. The same day again changes it.
- **A person is charged the clinic's price in force on the day the medicine is handed over.** Before the first dated price, the single price
  of the set-up is used, as before. The dispense copies the price, so a later rise never changes it.
- **A payer's price is used only when claiming.** A claim for a dispensed medicine allows the payer's price on the day it was handed over times
  the number of units handed over. With no payer price on that day, the claim uses the clinic's price as before. A contracted payer's
  difference is written off by the same rule as for any treatment. A second payer is worked out from the first payer's own price as well.
- A zero price (clinic or payer) is a real price. A clinic price of zero means no charge and no procedure on the account.
- The waiting list in the pharmacy shows the clinic's price in force today.

## Rules the code keeps

- Managers only. Another role gets 403. A price that does not exist, or belongs to another clinic, is a 404 on the page and refused in the service.
- The medicine must be linked to a stock item first (the single price lives on that link). The payer must be an active payer of the clinic.
- The day is checked as in 0.131: a real calendar day from 2000-01-01 to 2100-12-31. The price may be zero but not negative.
- The database refuses a negative price and two prices for the same medicine (or payer and medicine) on the same day.
- The audit trail says `pharmacy.price_change`, `pharmacy.price_remove`, `pharmacy.payer_price` and `pharmacy.payer_price_remove` with new or
  changed. It never holds a price or any words typed by anyone.
- The new tables `drug_price_changes` and `payer_drug_prices` hold no patient data and are in `privacy.NOT_RECORDS`. Both have `clinic_id` and
  code filters by it.
- A claim for ordinary treatment is untouched: it still works from the payer's price for the procedure code.
- New French file `i18n_fr_staff197.py`. Service code: `services/drugprices.py`. `benefits.line` takes an optional `allowed_p`.

## Not in this version

- A payer's price is by medicine, not by a tariff list for medicines. There is no import of a payer's medicine list (for example the NHIA medicines
  list) and no medicine price list is shipped.
- An estimate for planned work does not know medicine prices, because a planned medicine does not exist until it is dispensed.
- A payer's price is per unit as stocked. Part-dispensing and owings (0.179) claim for the units actually handed over in each dispense.
- The clinic's price is not by payer. The person is charged the clinic's price; only the claim differs.

## What was checked

See the pull request for what was run and what printed. This note is written before the whole suite has been run; the pull request says what
was and was not verified.
