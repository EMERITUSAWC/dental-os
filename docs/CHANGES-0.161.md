# Changes in 0.161: screens for suspected sepsis in people aged 16 or over

Sepsis kills when antibiotics come late. The emergency board (0.137) shows NEWS2 scores, but nothing timed the steps that follow a suspicion of
sepsis. This version adds sepsis screens built on the NICE guidance for suspected sepsis in people aged 16 or over in acute hospital settings
(NG253; its recommendations are dated 2024 and 2025).

## What changes

- On a person's **sepsis screens** page (linked from their emergency page), a clinician records a screen on the visit going on: the NEWS2 score
  and whether there is another high-risk criterion (or a single parameter scoring 3 caused by the infection), another moderate-risk criterion,
  or clinical concern. The band is worked out from these:
  - high risk: NEWS2 7 or more, or a high-risk criterion: antibiotics within 1 hour;
  - moderate risk: NEWS2 5 or 6, or a moderate-risk criterion: a review with the lactate result within 1 hour;
  - low risk: NEWS2 1 to 4, or 0 with concern: a review within 1 hour, and antibiotics may be held back for up to 6 hours;
  - very low risk: NEWS2 0 with no concern: no set times.
- The steps are recorded with their times: the clinical review, the lactate and the antibiotics. The screen is closed as treated for sepsis or as
  not sepsis.
- **Sepsis screens** board (`/sepsis`, linked from the emergency board): open screens, high risk first, with the minutes since the screen and
  what is overdue. **Sepsis report** for up to a year: screens by band and outcome, still open, the share of high-risk screens with antibiotics
  within 1 hour, the median minutes to antibiotics, and the share of moderate and low-risk screens reviewed within 1 hour.

## Rules the code keeps

- Only clinical staff; only on a visit that is going on; only for a person with a date of birth who is 16 or over on the day of the screen.
- One open screen per visit. Each step once, not before the screen and not in the future.
- A screen is closed only after the review; closed as treated only after the antibiotics; not before its last step.
- The database refuses a band that does not match the score and criteria, a step before the screen, an outcome without a closing time (or the
  other way round), a closed screen without a review, and a treated screen without antibiotics.
- The code does not read observations or decide that someone has sepsis: the score and the criteria are the clinician's.
- The activity log gives the band and the outcome, nothing else.

## Sources

- NICE, suspected sepsis in people aged 16 or over, "Managing suspected sepsis" (NG253), recommendations 1.8: high risk (NEWS2 7 or above, or
  below 7 with other high-risk criteria) needs broad-spectrum antibiotics within 1 hour of calculating the NEWS2 score; moderate risk (NEWS2 5 or
  6) needs a review with venous lactate results within 1 hour; low risk (NEWS2 1 to 4, or 0 with clinical concern) needs a review within 1 hour
  and antibiotics may be deferred for up to 6 hours after the first score.

## Not in this version

- The NEWS2 score is typed in, not taken from the readings on the nursing page; no list of the high and moderate-risk criteria themselves (the
  clinician ticks that one applies); no children's screen; no separate screen for pregnancy (the maternity early warning chart is 0.141); no
  fluids, blood cultures or senior review times; no alert to a manager when a step is overdue.

Tests: `tests/test_v161.py` (10). 66 deliberate breaks of the new code: all caught, after 3 tests were added for the 8 that first got through.
