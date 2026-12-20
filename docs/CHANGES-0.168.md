# Changes in 0.168: pressure ulcer prevention and care

Pressure ulcers (bed sores) that start in hospital are a common measure of nursing care. Wards (0.81) and nursing (0.90) had no record of pressure
ulcer risk, turning or ulcers. This version adds one, built on NICE guideline CG179 (pressure ulcers: prevention and management) and the
international classification of pressure injuries (NPIAP, EPUAP and PPPIA, 2019).

## What changes

- **Pressure ulcer care** page for each inpatient stay or day case going on, for adults aged 18 or over:
  - risk assessments: not at risk, at risk or high risk, by clinical judgement or with a scale (Braden, Waterlow or Norton) and its score, and
    whether the skin was assessed by a trained professional; the first is on admission and later ones are reassessments;
  - each change of position, with the hours since the last one against the limit (at least every 6 hours at risk, every 4 hours at high risk);
  - pressure ulcers: where (a word or two), the category (1 to 4, unstageable, deep tissue injury, or a mucous membrane ulcer without a
    category), whether it was there on admission, and whether a medical device caused it; an ulcer can be marked healed.
- **Pressure ulcer care** board (`/pressure`, linked from the wards page): changes of position overdue, stays not assessed yet, and high risk with
  no skin assessment.
- **Pressure ulcer report** for up to a year: stays started for adults, the share assessed, how many were at risk and high risk at their
  highest, the share of high risk with a skin assessment, and the ulcers by category, present on admission or acquired during the stay.

## Rules the code keeps

- Only clinical staff; only on an inpatient stay or day case going on; only for adults with a date of birth.
- A score only with a scale, and a scale always with a score (a whole number from 0 to 99); clinical judgement alone has no score.
- An assessment cannot be before the stay began or the last assessment; a change of position needs an assessment, cannot be before the last
  change or the assessment, and only one a minute; an ulcer cannot be found before the stay began, nor heal before it was found.
- The database refuses a score without a scale (and the other way round), a second assessment on admission, two changes of position at the same
  minute, an unknown category, an empty site and a healing time before the ulcer was found.
- The activity log gives the risk and the category, never where the ulcer is. Anonymising a person clears where.

## Sources

- NICE CG179: assess and document pressure ulcer risk for adults admitted to secondary care; consider a validated scale (Braden, Waterlow or
  Norton) to support clinical judgement; reassess when clinical status changes; offer adults at high risk a skin assessment by a trained
  healthcare professional; change the position of adults at risk at least every 6 hours and at high risk at least every 4 hours.
- NPIAP, EPUAP and PPPIA international guideline (2019) classification: category or stage 1 to 4, unstageable, and suspected deep tissue injury;
  mucosal membrane pressure injuries are recorded but not categorised; device-related injuries are categorised in the same way.

## Not in this version

- The scales' questions are not built in (each clinic records the result of the scale it uses); no wound photographs, dressings, mattress or
  equipment record; no children's assessment; no link to the incident reports.

Tests: `tests/test_v168.py` (10). Run alone, and with `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. Of 74 deliberate breaks of the new code, 73 are caught. The one left changes nothing: a blank score already becomes no score. Not yet run on PostgreSQL or in a browser.
