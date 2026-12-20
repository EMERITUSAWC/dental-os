# Dental OS 0.167: part supply and owings

Pharmacy could only hand over a prescription item once, in one go. When the shelf held less than the person needed, the clinic had to either hand over nothing or lose track of what was still owed. This step adds part supply with an owing.

## What it does

- On the pharmacy page, each dispense takes an optional Owed number. A clinician hands over what there is and records how many are owed. The first part is dispensed and charged as before.
- Open owings are listed on the pharmacy page, the soonest last day first, with how much in-date stock there is and a mark when there is not enough or the time has passed.
- Handing over the rest is part of the same dispense: stock comes out of the soonest-expiring batches in date (as since 0.107), each batch is kept on the owing, the dispense's quantity and amount go up, and a separate charge for the rest goes on the account at the unit price the first part was charged at. A later price change does not alter it.
- The medicines are checked again against the person's allergies and medicines. A stop needs a dentist or a manager to write why. A controlled medicine needs a manager, as for any dispense.
- An owing can be closed as not needed, with a reason (for example, the person got it elsewhere).
- Taking the dispense back (a manager, as before) returns every batch of both parts to stock, voids both charges, and closes an open owing.
- Nothing is handed over for a person with a standing death record, or when the prescription or the dispense is no longer live.
- Time limits, UK rules as a safe default: a controlled medicine within 28 days of the prescription date, counting the prescription day as day 1 (the stricter reading); any other medicine within six months beginning with the prescription date.
- The audit trail says `pharmacy.owe`, `pharmacy.owing_supplied` and `pharmacy.owing_closed`, with numbers only.

## Database

- `dispense_owings`: one per dispense (`dispense_id UNIQUE`); owed quantity above 0; status open, supplied or cancelled; a close time exactly when it is not open; a reason when cancelled; a charge only when supplied.
- `owing_batches`: the batches the rest came from (`UNIQUE (owing_id, batch_move_id)`).
- The existing rule of one live dispense per item is unchanged.
- Privacy: `dispense_owings` is in `DIRECT`, `owing_batches` is its child. Anonymising clears the safety reason and replaces the close reason with `[removed]`.

## Not built

- The limits are the UK's. A country setting for other limits is not built; Ghana's Pharmacy Council rules on owings were not checked.
- An owing is handed over in one go; the rest cannot itself be split again.
- No printed owing slip for the person yet.
- Repeat issues (0.166) and owings work together only through the pharmacy page; the repeat page does not show owings.

## Sources

- Community Pharmacy England, Dispensing controlled drugs: Schedule 2, 3 and 4 owings "must be dispensed within 28 days of the appropriate date". https://cpe.org.uk/dispensing-supply/dispensing-controlled-drugs/
- The Human Medicines Regulations 2012, regulation 217: a prescription is not dispensed after "six months beginning with the appropriate date". https://legislation.gov.uk/uksi/2012/1916/regulation/217
- Irish Pharmacy Union, Managing owings in community pharmacy settings (good practice: tell the person what is owed, review owings, an item with an open owing is not dispensed again until it is supplied). https://ipu.ie/ipu-review-article/managing-owings-in-community-pharmacy-settings/

## Tests

`tests.test_v167` (18 tests). Run on SQLite with the nearby modules (`test_v09`, `test_v83`, `test_v88`, `test_v107`, `test_v166`): 261 tests OK. The same modules on PostgreSQL 16: 261 tests OK.

59 deliberate breaks of the new code were tried. The first round caught 55; tests were added for a closed accounting period, the last day itself and the order of the list, and on the second round 58 of 59 are caught. The one left drops the check that the dispense is still live, which changes nothing: taking a dispense back always closes its open owing first.
