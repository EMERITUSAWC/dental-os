# Changes in 0.146: treatment for child wasting

The child welfare clinic (0.125) marks a child whose arm measurement or oedema shows severe acute malnutrition. Until now nothing followed the child
through treatment. This version is the outpatient (and inpatient) treatment register for children of 6 to 59 months, built on WHO's 2023
guideline on the prevention and management of wasting and nutritional oedema.

## What changes

- **Treatment for wasting**, linked from the child's child welfare page: open a case from a first treatment visit, then record each visit with the
  arm measurement (MUAC), any weight-for-height z-score the clinic worked out, oedema (none, +, ++, +++), the weight and the sachets of
  ready-to-use therapeutic food given. Each visit is marked severe, moderate or as meeting the recovery measures.
- **Closing a case**: recovered, stopped coming, referred elsewhere, died, or not responding to treatment.
- **Treatment for wasting board** (`/child-welfare/wasting`, linked from the child welfare board): open cases, the longest since a visit first,
  with the cases opened (by category and care) and closed (by outcome) over any dates, and the share of closed cases that recovered.

## Rules the code keeps

- Severe: a MUAC below 115 mm, a z-score below -3, or any oedema. Moderate: otherwise a MUAC below 125 mm or a z-score below -2. A case can only
  be opened from measurements that show one of these, for a child aged 6 to 59 months (180 to 1799 days, months counted as 30 days as elsewhere).
- Recovered can be chosen only when the last two visits both have a MUAC of 125 mm or more, no oedema, and any recorded z-score at -2 or more.
- One case going on per child; one visit a day; a visit cannot be dated before the last one or in the future; a case cannot close before its last
  visit. Merging two records that both have a case going on is refused.
- Striking out a visit or a case needs a dentist or a manager. Front desk staff cannot record anything here.
- The weight-for-height z-score is typed, because the WHO growth tables are not built in yet.

## Sources

- WHO, Guideline on the prevention and management of wasting and nutritional oedema (acute malnutrition) in infants and children under 5 years,
  2023 (NCBI Bookshelf NBK601658): exit after MUAC 125 mm or more and z-score -2 or more at two consecutive visits, and no oedema at two
  consecutive visits.
- WHO, Guideline: updates on the management of severe acute malnutrition in infants and children, 2013 (NCBI Bookshelf): MUAC below 115 mm as a
  criterion for severe acute malnutrition, from the 2009 WHO and UNICEF joint statement.

## Not in this version

- No WHO growth tables, so no z-score is worked out; no appetite test or list of complications for choosing inpatient care.
- No link from the therapeutic food given to stock.

Tests: `tests/test_v146.py` (13). Of 47 deliberate breaks of the new code, all 47 are caught.
