# Changes in 0.112: the printed lab report

The lab (0.84, 0.93) kept every result on screen, but a person could not be handed their results on paper. This version adds a printed report.

## What a clinic can do

- **Print a lab report** (clinical staff), from a link on the person's lab page: the clinic's letterhead, the person's name, date of birth and age,
  and every result that was checked between two dates (the last 30 days by default, up to 366 days), oldest first. Each line has the test, the
  sample and when it was taken, the value and unit, the normal range used for that result, a Low or High mark, a Critical mark when the value was
  at or beyond a critical limit, a note when the result was corrected after it was first checked, and who checked it and when.
- **In the person's language.** The report is printed in the language set for the person (English, French, Spanish, Portuguese or Arabic, right
  to left), as prescriptions and letters already are.

## Rules the code keeps

- Only checked results are printed. Tests still waiting for a specimen, a result or a check are counted on the report, never printed, because they
  are not final. Cancelled tests are neither.
- The range shown is the one copied onto the order when the result was entered, so a later change to the test's limits never changes an old report.
- Opening the report leaves a line in the access log (`record.view`, page `labtests.report`), as every page that shows a record does since 0.89.
- Front desk staff cannot open it, and a person of another clinic is not found.

## Not in this version

- No outside (HL7) results on the report, and no panel headings: each test is its own line.
- No sending the report by email or to the patient portal; it is printed or saved as a PDF from the browser.
- No signature of the person who checked the results beyond their name.

Tests: `tests/test_v112.py`.
