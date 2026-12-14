# Changes in 0.110: lab results on the disease registers

The diabetes register (0.99, 0.100) took HbA1c only from a register review, so a clinic that tested HbA1c in its own lab (0.84) had to type the
same number twice. This version lets a checked lab result count.

## What a clinic can do

- **Mark a lab test as HbA1c** (managers), on the lab test set-up page, under "Lab results on the disease registers": the result is in
  mmol/mol, or in percent and turned into mmol/mol. A test can be unmarked again.
- **See the lab HbA1c on the register.** A checked (verified) result of a marked test counts as the person's newest HbA1c on the diabetes
  register and on their problem page, marked as from the lab, and counts against the clinic's HbA1c target.

## How a reading is chosen

1. Only checked results count, never one waiting to be checked.
2. Of the person's checked results of marked tests, the newest one that is a plain number in the range a person can have (15 to 250 mmol/mol)
   counts. A result that is not a number, such as a note that the sample was spoilt, is skipped.
3. The lab result counts if it is newer than the newest review that has an HbA1c. A review on the same day wins.
4. A result in percent is turned into mmol/mol with mmol/mol = (percent - 2.15) x 10.929, rounded to a whole number, as in the Exeter
   diabetes handbook from the Royal Devon University Healthcare NHS Foundation Trust.

## Rules the code keeps

- Only managers mark a test. The activity log says which kind was set, or none.
- The day of a lab reading is the day it was checked.

## Not in this version

- Only HbA1c. Cholesterol, kidney function and urine tests are not read onto the registers.
- Blood pressure and peak flow still come from reviews and the Vitals page only.

Source read on 14 December 2026: https://www.royaldevon.nhs.uk/media/b53pafwc/exeter-diabetes-handbook-hba1c-new-units.pdf

Tests: `tests/test_v110.py`.
