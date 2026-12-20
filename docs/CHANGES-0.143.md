# Changes in 0.143: the WHO Labour Care Guide

Most maternal and newborn deaths happen around the time of birth, and in Ghana most births in a facility are watched on a paper partograph. WHO
replaced the partograph with the Labour Care Guide in 2020. This version puts the Guide on screen.

## What a clinic can do

- **Start a labour record** for a woman with a pregnancy going on, from the active first stage (5 cm): the time it began, when the membranes
  ruptured, and risk factors.
- **Record observations** as the Guide lays them out, each set with whichever readings were taken:
  - supportive care: companion, pain relief, oral fluid, posture;
  - care of the baby: baseline fetal heart rate, decelerations, amniotic fluid, fetal position, caput, moulding;
  - care of the woman: pulse, blood pressure, temperature, urine protein and acetone;
  - labour progress: contractions in 10 minutes and their length, cervical dilatation and descent;
  - medication (oxytocin, medicine, IV fluids as written), and the assessment and plan.
- **See the alerts**: each reading that meets the Guide's alert criterion is marked; so is labour that has not progressed within the Guide's time
  limit at the current dilatation, and a second stage past its limit. The page shows when the next fetal heart rate is due.
- **Record when the second stage began**, and **stop** a record (transferred, not in active labour after all, wrong person, other).
- **See every woman in labour** on Women in labour, those with an alert first.
- Recording the birth on the pregnancy page (0.116) closes the labour record.

## Where the numbers come from

The WHO Labour Care Guide and its user's manual (WHO, 2020, ISBN 9789240017566), checked against the printed Guide:

- alerts: companion, pain relief or oral fluid "no"; supine; fetal heart rate under 110 or 160 and above; late decelerations; thick meconium or
  blood-stained fluid; occiput posterior or transverse; caput or moulding +++; contractions 2 or fewer, or more than 5, in 10 minutes; shorter
  than 20 or longer than 60 seconds; pulse under 60 or 120 and above; systolic under 80 or 140 and above; diastolic 90 and above; temperature
  under 35.0 or 37.5 and above; urine protein or acetone ++ and above;
- time at the same dilatation before the alert: 6 hours at 5 cm, 5 at 6 cm, 3 at 7 cm, 2.5 at 8 cm, 2 at 9 cm;
- second stage: 3 hours for a woman giving birth for the first time, 2 hours for a woman who has given birth before (from the pregnancy's para);
- fetal heart rate every 30 minutes in the first stage and every 5 minutes in the second.

The manual says these are early warnings, to be adapted to local guidelines, and do not replace clinical judgement. The page says the same.

## Rules the code keeps

- One open labour record per pregnancy, also in the database. A record is open until it is stopped or the birth is recorded.
- Times cannot be in the future, and observations and the second stage cannot come before the active first stage.
- Readings are checked against their lists and ranges; the two blood pressure numbers come together, the lower below the top.
- Only a dentist or a manager can stop a record. Observations are struck out, not deleted, by the person who recorded them, a dentist or a manager.
- Anonymising clears the risk factors, assessment and plan, which may name other people.
- Audit entries say what happened and how many readings were marked, never a reading.

## Not in this version

- No chart drawn like the paper Guide (the observations are a table), no second-stage observations every 5 minutes as a separate grid, and no
  reminder sent to staff when a reading is due.
- Pulse, blood pressure and temperature intervals are not checked, only the fetal heart rate.

Tests: `tests/test_v143.py` (17). All 66 deliberate breaks of the new code are caught.
