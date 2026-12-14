# Changes in 0.101: the disease registers linked to the rest of the record

Versions 0.99 and 0.100 built a coded problem list and four disease registers with review readings. But a blood pressure taken on the
Vitals page did not show on the registers, and a diagnosis already recorded on a treatment (0.52) did not put anyone on a register. This
version links the two.

## What a clinic can do

- **See blood pressure from the Vitals page on the registers.** The newest blood pressure for a person is now the newest from either a
  register review or the Vitals page. When both are from the same day, the review counts. The register says which it came from, and
  targets (0.100) are checked against it.
- **Get suggestions for the problem list.** On a person's problem list, any ICD-10 diagnosis recorded on one of their treatments that
  belongs to a register (diabetes, high blood pressure, asthma or COPD) and is not open on the list is shown as a suggestion, with the day
  it was first recorded. A clinician adds it with one press. Nothing is added without a clinician.
- **Find people missing from a register.** Each register lists possible members: people with one of its diagnoses on a treatment who
  are not on the register. The summary counts them.

## Rules the code keeps

- Only planned and done treatments count. Cancelled and voided treatments do not suggest anything.
- Archived people are never suggested or listed.
- A person already on a register by another of its codes is not a possible member, but the code itself is still suggested for their
  problem list.
- Front desk staff still cannot see the problem list or the registers.

## Not in this version

- Blood pressure from nursing observations is not yet counted, only the Vitals page.
- HbA1c from lab results is not yet counted. Lab results would need the test to be matched to HbA1c in mmol/mol first.
- Suggestions come only from diagnoses on treatments, not from typed notes.

Tests: `tests/test_v101.py`.
