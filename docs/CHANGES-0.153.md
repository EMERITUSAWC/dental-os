# Changes in 0.153: blood groups and the blood fridge

The first part of safe transfusion. Before a hospital can give blood it needs to know the person's group for certain and what is in its fridge.
Heavy bleeding after birth is a leading cause of maternal death, so this sits next to the maternity work of the last few versions.

## What changes

- **Blood tab** on each person's record: every grouping sample with its ABO group, RhD type, date and sample reference. The page says whether the
  group is confirmed, from one sample only, or in conflict, and when it is confirmed it lists the units in stock that suit the person for each
  product, best choice first.
- **Blood fridge** (`/blood`, linked from Registers): units in stock with their unit number, product, group and expiry, soonest expiry first;
  expired units still in stock and units expiring within three days are marked. Units are taken into stock with one form and discarded with a
  reason (expired, damaged, out of the cold chain, returned too late, other).

## Rules the code keeps

- A group is confirmed only when two standing groupings from samples taken on different days agree. Two results from the same day count as one
  sample. If any two standing groupings disagree, no unit is matched until the wrong one is struck out (by a dentist or a manager).
- Matching follows Australian Red Cross Lifeblood's component compatibility tables. Red cells: O gets O; A gets A then O; B gets B then O; AB gets
  AB then O, A or B. Plasma and cryoprecipitate: O gets O, A, B or AB; A gets A then AB; B gets B then AB; AB gets AB. Platelets: any ABO group,
  the same group first. Whole blood: the same ABO group only. An RhD negative person gets RhD negative red cells, whole blood and platelets only.
  Lifeblood allows RhD positive red cells for some RhD negative patients; this version leaves that decision outside the system, so it never
  offers them.
- Expired units are never offered. A unit number is used once per clinic.
- Merging two records with different blood groups is refused until the wrong grouping is struck out.
- The audit trail records what happened, never the sample reference. Anonymising clears the sample reference.

## Source

- Australian Red Cross Lifeblood, Component compatibility (lifeblood.com.au, health professionals, products).

## Not in this version

- Issuing a unit, the bedside check, observations during the transfusion and reactions come in 0.154.
- No antibody screen or crossmatch result, Kell status, irradiated or CMV-negative flags, or low-titre group A plasma.
- No emergency O RhD negative release before the group is known.

Tests: `tests/test_v153.py` (8). All 50 deliberate breaks of the new code are caught (six only after tests were added for the edges: a sample on the day of birth, a unit expiring today, the three-day mark, a unit no longer in stock, and two records with the same ABO but different RhD).
