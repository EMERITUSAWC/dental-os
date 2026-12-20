# Changes in 0.140: the maternity early warning score (MEWS)

A woman who is pregnant or has just given birth can become very ill quickly, and the usual adult score (NEWS2, 0.90) is not made for her, because
pregnancy changes the normal breathing rate, pulse and blood pressure. This version adds a score made for maternity.

## What a clinic can do

- **Record a set of readings** for a woman with a pregnancy going on, or up to 42 days after a birth recorded here: breathing rate, oxygen level,
  temperature, pulse, and top and lower blood pressure, and whether a midwife or clinician is concerned. The time can be given, or left as now.
- **See the score** (0 to 12) with the part each reading adds, and the prompt that goes with it.
- **See every woman whose latest score asks for action** in the last 24 hours, highest score first, on Maternity early warning scores (linked from
  Antenatal care).
- **Strike out a wrong set**, with a reason from the list.

## Where the numbers come from

The bands are the national maternity early warning score for England: Edwards et al., "Development of a national maternity early warning score:
centile based score development and Delphi informed escalation pathways", BMJ Medicine 2024 (tables 2 and 3). Each reading scores 0, 1 or 2; oxygen
scores only when low; after birth the pulse has its own bands (58 to 98 scores 0, against 71 to 112 in pregnancy).

The prompts follow the same paper's agreed escalation: any score other than 0, or a concern, means contacting the midwife; from 2, a clinician, more
senior as the score rises; the readings are repeated hourly for 0 with a concern, every 30 minutes from 1, every 15 minutes from 5, and continuously
from 8. The prompts are shown, never acted on: the response belongs to the team.

## Rules the code keeps

- Readings are whole numbers in the same ranges as the nursing observations (0.90); the temperature has at most one decimal; the lower blood
  pressure must be below the top one; the time cannot be in the future.
- The period (pregnancy or after birth) is worked out from the record, never typed, and the database refuses a score outside 0 to 12.
- Only the person who recorded a set, a dentist or a manager can strike it out. Struck sets stay on the page, marked.
- Audit entries say what happened and the score, never a reading.

## Not in this version

- No consciousness reading or single-reading red triggers: the paper's text gives neither, so none is invented here.
- No link to the nursing observations of a woman on a ward, no chart of the readings over time, and no reminder when the next set is due.
- The bands are England's. A country with its own maternity chart would need its own bands.

Tests: `tests/test_v140.py` (16). Of 51 deliberate breaks of the new code, 50 are caught; the one that gets through stops cutting seconds off the clock, which changes nothing because times are stored to the minute.
