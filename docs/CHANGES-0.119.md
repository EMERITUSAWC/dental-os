# Changes in 0.119: postnatal care

Antenatal care (0.115) and the delivery record (0.116) stopped at the birth. This version follows the mother for the six weeks after it.

## What a clinic can do

- **Record a postnatal check** (clinical staff, not front desk) on the mother's Pregnancy page, for the six weeks after her latest delivery recorded
  here: the date (today if left empty), blood pressure, and when taken the temperature, whether bleeding is normal or heavy, how the baby is fed
  (breast milk only, breast milk and formula, formula only, not feeding), whether there is a concern about her mood, and a short note.
- **See the WHO schedule**: a check in the first 24 hours, then between 48 and 72 hours, between 7 and 14 days, and in week six (days 35 to 41).
  Each window shows as kept, due now, missed or to come, with the dates it runs.
- **See marks** on a check: blood pressure 140/90 or more, a temperature of 38.0 C or more, heavy bleeding, and a mood concern.
- **See the postnatal list** (linked from Antenatal care): everyone who gave birth here in the last six weeks, the most recent first, with checks
  kept and missed, the next check and the marks on the latest one.
- A wrong check is struck out with a reason and kept.

## Rules the code keeps

- A check needs a delivery recorded here, and must fall between the day of birth and day 42. It cannot be in the future.
- Only the person who recorded a check, a dentist or a manager can strike it out. Struck-out checks do not count towards the schedule.
- The database itself refuses a check after day 42, a lower blood pressure not below the top one, a temperature outside 34.0 to 43.0, values not on
  the lists, and a struck-out check with no date.
- The activity log says whether a check was marked (`flag` or `ok`), never a reading or a note.
- Checks are in the mother's record copy and move with a record merge. Anonymising clears the note.

## Not in this version

- The checks are the mother's. The baby's own newborn checks (weight, feeding, jaundice, cord) are not recorded yet.
- No depression screening score (such as the Edinburgh scale), no family planning record, and no home-visit planning.

Source read on 19 December 2026: WHO news release of 30 March 2022 on the postnatal guidelines: "Additional postnatal contacts are recommended for
healthy women and newborns between 48 and 72 hours, between seven and 14 days, and during week six after birth", and care in a health facility for
at least 24 hours after birth
(https://www.who.int/news/item/30-03-2022-who-urges-quality-care-for-women-and-newborns-in-critical-first-weeks-after-childbirth).

Tests: `tests/test_v119.py`.
