# Dental OS 0.241: the terms of covers from the old system

0.240 brought patients' covers across with the member number, share and dates. A payer's other terms still had to be typed in by hand. This step brings them across too.

## What it adds

- A covers file can now also give a cover's yearly maximum, excess, orthodontic limit, the month the benefit year starts (a number from 1 to 12 or a month's name), the date waiting periods count from, and waiting periods per treatment category, written as category=months and separated by ;, for example `Restorative=6; Orthodontics=12`.
- From FHIR R4 `Coverage`, the excess is read from `costToBeneficiary` with type `deductible` (a money amount). FHIR has no element for a payer's yearly maximum or waiting periods, so those come only from a file.
- They are saved as the cover's benefit terms, the same as on the cover's own page. A waiting period keeps the cover's general share for that category.
- Nothing is guessed. A term the file leaves out stays as a cover added by hand starts: no yearly maximum, no excess, no orthodontic limit, the benefit year from January and no waiting periods.
- A row with a term that cannot be used is not brought in at all, so no cover comes in half done. The reasons: an amount that is not a number, a limit of zero or less, an excess below zero, a month that is not 1 to 12, a date that cannot be read, a waiting period not written as category=months from 0 to 60, a category not used here, and another currency.

Sources: hl7.org/fhir/R4/coverage.html and valueset-coverage-copay-type.html, read 26 December 2026.

## Not built

- Visit limits (so many times in so many months) and the excess on check-ups and cleaning do not come across. Set them on the cover by hand.

## Tests

`tests.test_v241` (3 tests). What was run: see the pull request.
