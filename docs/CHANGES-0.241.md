# Dental OS 0.241: patients' insurance covers from the old system

0.240 brought across claims still waiting for payment, but not the patients' covers, so staff had to add each NHIS card by hand before raising a new claim. This step brings the covers across.

## What it adds

- A new kind of file on the Move in page: insurance covers. A covers file (CSV or Excel, columns such as patient ID, payer, member number, share, valid from, valid to, holder, status) or FHIR R4 `Coverage` resources, with `Organization` for the payer's name.
- A cover in force comes in as the patient's cover with that payer: the member number, the share the payer pays, the dates and the holder. It goes through the same checks as a cover added by hand.
- Covers come in before claims, so a claim brought in with them is tied to the cover.
- The payer is found as 0.240 finds it: by name whatever the case, with NHIS, NHIA and National Health Insurance (Scheme) all meaning the NHIS.
- A cover the patient already has here, with the same payer and member number, is not added twice.
- The share is never guessed. A file gives it as a whole number from 0 to 100 (a % sign is fine). From FHIR it is 100 less the person's copay percentage (`costToBeneficiary` with type `copaypct`), and only when that is a whole number. A cover with no share is left out and counted, to add by hand.
- Left out and counted: covers ended, cancelled or entered in error; covers not yet in force (draft); covers that have run out; covers paid by the person themselves (FHIR payor is the patient); covers with no share. Not read, with the reason: a status not known, no payer, a date that cannot be read, an end before the start, a share that is not a whole number from 0 to 100, and an archived patient.
- The demo pack now has Kwabena Demo-Owusu's NHIS card, and his claim is tied to it.

Sources: hl7.org/fhir/R4/coverage.html and valueset-coverage-copay-type.html, read 26 December 2026.

## Not built

- The yearly maximum, excess (deductible) and waiting periods do not come across. Set them on the cover by hand where the payer has them.
- A cover that has run out is left out, so an old claim from that time comes in without a cover.

## Tests

`tests.test_v241` (4 tests), and `tests.test_v239` for the demo pack's cover. What was run: see the pull request.
