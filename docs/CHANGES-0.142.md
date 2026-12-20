# Changes in 0.142: transfusions

The second part of the blood bank (0.141). A wrong unit given to the wrong person is one of the oldest and most avoidable deaths in hospital
care; most of them start at the bedside, when the bag and the person are not checked against each other. This version puts the checks in the
system's way.

## What changes

- **Issue a unit** from the person's Blood tab: only units in stock, in date and suited to their confirmed group are offered, and issuing takes
  the unit out of stock.
- **Bedside check** by two staff together: the unit number is typed from the bag's own label and must match the unit issued, the second checker
  is another clinical member of staff, and the person's group and the unit are checked again.
- **Observations**: temperature, pulse, blood pressure and breathing rate. The transfusion can start only after a set taken within the hour
  before. The record marks a missing set at about 15 minutes (10 to 30 minutes in), a missing set within the hour after the end, and a unit
  running more than four hours after it left the fridge.
- **The end**: given in full, stopped for a suspected reaction (with at least one sign from the list), or stopped for another reason (with a
  note). A unit issued and not started is marked as not used and discarded.
- **Transfusions list** (`/blood/transfusions`, linked from the blood fridge): units issued and not finished, and transfusions ended in the last
  day that are missing observations.

## Rules the code keeps

- The database refuses a start without a bedside check, an end without a start, the same unit in two transfusions, one person as both checkers,
  and signs of a reaction on a transfusion that was not stopped for one.
- A unit that has left the fridge never goes back into stock. Local rules on reuse vary, and this is the safe default.
- Front desk staff cannot issue, check, observe, start or end.
- The system marks missing observations and the four-hour limit. It does not judge whether readings mean a reaction: that stays with the
  clinician.
- The audit trail records the steps and the product, never the note. Anonymising clears the note.

## Source

- NHS Lothian, Monitoring of patient during and following transfusion (2023): observations no more than 60 minutes before the start of each unit,
  at 15 minutes, and within 60 minutes of the end; every unit completed within four hours of removal from temperature-controlled storage; the
  signs of a reaction listed.

## Not in this version

- No reaction investigation, haemovigilance report or link to the lab's antibody work.
- No emergency release before the group is confirmed, and no massive transfusion pack.
- No charges: a transfusion does not reach an invoice yet.

Tests: `tests/test_v142.py` (11). All 58 deliberate breaks of the new code are caught (eight only after tests were added: the top temperature, front desk at start, end and not used, a set taken after the start, the 10-minute and 60-minute edges, a transfusion ended before 15 minutes, and the four-hour mark on a unit not used).
