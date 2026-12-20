# Changes in 0.155: blood clot (VTE) risk assessment on admission

Blood clots in the legs or lungs (venous thromboembolism, VTE) that start in hospital are a common, often preventable cause of harm. Wards (0.81)
and ward medicines (0.106) had no VTE assessment. This version adds one, built on NICE guideline NG89 (VTE in over 16s: reducing the risk of
hospital-acquired deep vein thrombosis or pulmonary embolism).

## What changes

- **VTE assessment** page for each inpatient stay or day case going on, for people aged 16 or over: a clinician records the result of the
  clinic's chosen published tool (VTE risk increased or not, bleeding risk increased or not), the plan (drug prophylaxis, mechanical, both, or
  none) and whether spoken and written information was given. The first is the assessment on admission; later ones are reassessments.
- The first dose of drug prophylaxis is recorded with its time.
- The decision to admit is the emergency department's decision time when the stay began there, otherwise the start of the stay.
- **VTE assessments** list (`/vte`, linked from the wards page): stays with no assessment yet, with the hours since the decision to admit, and
  stays where drug prophylaxis is planned but not given 14 hours after it.
- **VTE report** for up to a year: stays started for people 16 or over, the share assessed and assessed within 24 hours, how many were at
  increased risk and the share of those given information, and the share of drug prophylaxis planned at admission that started within 14 hours,
  with the median hours.

## Rules the code keeps

- Only clinical staff; only on an inpatient stay or day case going on; only for a person with a date of birth who is 16 or over.
- Prophylaxis is planned only when the VTE risk is increased, and then only after the information is given.
- An assessment cannot be before the stay began or before the last assessment. One assessment on admission per stay.
- The first dose needs a plan with drug prophylaxis, cannot be before that assessment, and is recorded once.
- The database refuses prophylaxis without increased risk, prophylaxis without information, a second assessment on admission and a second first
  dose.
- The activity log gives the result and the plan, never a note.

## Sources

- NICE NG89, recommendations 1.1.2 and 1.1.5: assess all medical, surgical and trauma patients for VTE and bleeding risk as soon as possible after
  admission or by the time of the first consultant review, using a published tool; 1.1.3 and 1.1.6: weigh VTE risk against bleeding risk; 1.1.4:
  for medical patients start drug prophylaxis as soon as possible and within 14 hours of a decision to admit; 1.1.8: reassess at consultant
  review or if the condition changes; 1.2.2: give spoken and written information before prophylaxis is offered.
- The 24 hour figure in the report is a measure for the clinic's own review, not a NICE rule.

## Not in this version

- The tool's questions are not built in (each clinic records the result of the tool it has chosen); no drug, dose or stocking type; no link to
  ward medicine rounds; no reminder at consultant review; no children's assessment.

Tests: `tests/test_v155.py` (11). 57 deliberate breaks of the new code: 56 caught after 4 tests were added for 16 that first got through. The one left drops the filter for the assessment on admission in the report, which changes nothing, because the first assessment on a stay is always the one on admission.
