# Changes in 0.120: newborn checks

Postnatal care (0.119) covered the mother. This version records checks of the baby in its first 28 days.

## What a clinic can do

- **Record a newborn check** (clinical staff, not front desk) for any baby with a date of birth, in its first 28 days of life: the date (today if
  left empty), weight in grams, temperature, breathing rate a minute, feeding (feeding well, difficulty feeding, not feeding), jaundice (none, face
  and eyes only, below the face), the cord (clean and dry, red or with pus), whether there were convulsions, whether the baby moves only when
  stimulated, whether there is severe chest indrawing, and a note.
- **See the signs of severe illness** on each check. A check is marked for urgent review when any of the seven signs used in WHO guidance is present:
  difficulty feeding, convulsions, moving only when stimulated, breathing 60 a minute or more, severe chest indrawing, a temperature of 37.5 C or
  more, or below 35.5 C. The mark is a prompt; what to do is the clinician's decision.
- **See the weight against the birth weight** for a baby born here with a record of its own (0.118), in grams and per cent.
- **See the newborn list** (linked from Antenatal care and Postnatal care): every baby born here in the last 28 days with a record of its own, with
  the latest check and its signs, and the babies not checked yet.
- The delivery and the baby's Immunisations page link to the baby's checks. A wrong check is struck out with a reason and kept.

## Rules the code keeps

- A check needs the baby's date of birth and must fall between the day of birth and day 28. It cannot be in the future.
- Only the person who recorded a check, a dentist or a manager can strike it out.
- The database itself refuses a check after day 28, a weight outside 300 to 7000 g, a breathing rate outside 10 to 150, a temperature outside 34.0 to
  43.0, values not on the lists, and a struck-out check with no date.
- The activity log says whether a check was marked (`danger` or `ok`), never a reading or a note.
- Checks are in the baby's record copy and move with a record merge. Anonymising clears the note.

## Not in this version

- No weight-for-age chart or growth standard, no jaundice reading in numbers, and no newborn examination checklist (eyes, hips, heart).
- No alert beyond the mark on the page and the list.

Source read on 19 December 2026: the seven clinical signs of severe illness in young infants, PLoS Medicine 2010;7(3):e1000213, table 1 ("History of
difficulty feeding", "History of convulsions", "Movement only when stimulated", "Respiratory rate ≥60 breaths per minute", "Severe chest indrawing",
"Axillary temperature ≥37.5°C", "Axillary temperature <35.5°C") (https://pmc.ncbi.nlm.nih.gov/articles/PMC2834705/table/pmed-1000213-t001).

Tests: `tests/test_v120.py`.
