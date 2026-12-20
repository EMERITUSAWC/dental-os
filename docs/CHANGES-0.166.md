# Changes in 0.166: nutrition screening with 'MUST'

Malnutrition in hospital is common and often missed. Nursing (0.90) had weights in the readings but no screen for malnutrition risk. This
version adds screening on admission and each week with BAPEN's Malnutrition Universal Screening Tool ('MUST').

## What changes

- **Nutrition screening** pages (`/nutrition`, linked from the wards page), for clinical staff:
  - on an inpatient stay or day case for a person aged 18 or over, a clinician records each screen: today's weight and the height (the body
    mass index is worked out to one decimal place), the usual weight 3 to 6 months ago if known (the weight loss is worked out), and the acute
    disease effect (acutely ill with no intake for more than 5 days, or likely);
  - the 'MUST' score: body mass index above 20 scores 0, 18.5 to 20 scores 1, below 18.5 scores 2; weight loss under 5% scores 0, 5 to 10%
    scores 1, over 10% scores 2; the acute disease effect adds 2. A total of 0 is low risk, 1 medium, 2 or more high;
  - when neither the body mass index nor the weight loss can be found, the clinician picks the risk judged;
  - each screen shows the next step: routine care and screen again weekly; record food intake for 3 days and screen again weekly; refer to a
    dietitian or the nutrition support team. A clinician marks the referral for a person at high risk.
- **Board**: adults on a stay not screened yet, screens more than 7 days old, and people whose latest screen is high risk with no referral.
- **Report** for up to a year: stays started for adults, the share screened, the risk at the latest screen, and the share at high risk referred.

## Rules the code keeps

- Weights from 2 to 400 kg with at most one decimal place, kept as written; heights in whole centimetres from 50 to 250; the usual weight only
  with today's weight; a judged risk only when nothing can be worked out; no screen before the stay began or the last screen; the first on a
  stay is the admission one; a referral only for high risk, once, not before the screen.
- The database refuses a risk that does not match the total, a measured screen with nothing measured, a judged screen with a total or a
  measurement, a body mass index without the weight and height, a weight loss without both weights, a referral for anything but high risk or
  before the screen, and a second admission screen on a stay.
- The activity log says the risk, never the weights.

## Sources

- NICE guideline CG32, Nutrition support for adults: all hospital inpatients screened on admission, and screening repeated weekly for
  inpatients.
- BAPEN, A Guide to the 'Malnutrition Universal Screening Tool' ('MUST') for Adults, and the 'MUST' flowchart: the three steps, their scores,
  the risk bands and the management in hospital.

## Not in this version

- No food and fluid chart for the 3 days of intake, no dietitian worklist or care plan, no screening for children, no use of the weight readings
  already in nursing, and the subjective criteria are not asked one by one.

Tests: `tests/test_v166.py` (11). Run alone, and with `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. Of 78 deliberate breaks of
the new code, 75 are caught. The 3 left change nothing: the database already refuses a referral for anything but high risk, an empty weight
and no weight are the same, and the other checks already refuse any method but the two.
Not yet run on PostgreSQL or in a browser.
