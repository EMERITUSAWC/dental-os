# Changes in 0.108: as needed doses and every few hours on the ward round

The ward round of 0.106 only took doses at set times of day. Real medicine charts also have doses given as needed (often written PRN), such as
pain relief or a medicine for feeling sick, and doses written as "every 6 hours". This version adds both.

## What a clinic can do

- **Put a medicine on the round as needed** (dentists and managers): choose "As needed" and give the most doses in any 24 hours (1 to 24)
  and the least time between two doses (from 15 minutes to 24 hours; the page asks for whole hours).
- **Give an as-needed dose** (clinical staff), with why it was given: pain, feeling sick, fever, agitation, breathlessness, to help sleep, or
  other. The time defaults to now and can be set earlier. A controlled medicine still needs a witness.
- **See when the next dose may be given.** The person's page and the round list show, for each as-needed medicine, how many doses were
  given in the last 24 hours, the last one, and when the next is allowed.
- **Make set times from "every so many hours".** Instead of typing the times, pick every 4, 6, 8, 12 or 24 hours and a first time: every
  6 hours from 08:00 gives 02:00, 08:00, 14:00 and 20:00.

## Rules the code keeps

- A dose is refused when it is less than the least gap before or after another dose of the same medicine, so a dose written up late cannot
  slip in between two others.
- A dose is refused when it would make more than the limit in any 24 hours, before or after it. A dose exactly 24 hours after another starts
  a new 24 hours.
- An as-needed medicine has no set times and is never "overdue". A medicine with set times has no limit per day or gap.
- A struck-out dose no longer counts towards the gap or the limit.
- The database refuses a mix of the two kinds, an as-needed medicine without its limits, and an unknown reason.
- The activity log gives the reason a dose was given as a code, never the medicine.

## Changed from 0.106

The `ward_med_orders` and `ward_med_doses` tables are changed in `schema.sql` itself (new columns `schedule`, `max_per_day`,
`min_gap_minutes` and `prn_reason`, and `times` may be empty for an as-needed medicine). 0.106 was merged only hours earlier and has not been
installed anywhere, so no database needs an upgrade step. A test database made with 0.106 must be made again.

## Not in this version

- No dose range (for example one or two tablets) or a different amount per dose: the dose is the one on the prescription.
- No pain score with the dose, and no check later that the medicine worked.
- Intervals that do not divide a day (every 5 hours) are not offered.

Tests: `tests/test_v108.py`.
