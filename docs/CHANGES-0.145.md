# Changes in 0.145: kangaroo mother care

Being born early is now the leading cause of death in children under five. In November 2022 WHO advised that every baby born before 37 weeks or
under 2.5 kg should have skin-to-skin care with a parent straight after birth, with no first period in an incubator, for as many hours a day as
possible. This version lets a ward see which small babies are getting it and which are not.

## What changes

- **Kangaroo care**, linked from each qualifying baby on the delivery record: spells of skin-to-skin care with their start, end and carer (mother,
  father, or another family member or carer). The page shows the minutes from birth to the first spell, the hours in the last 24 hours and the
  spell going on now.
- **Kangaroo care board** (`/antenatal/kmc`, linked from the maternity board): babies born early or small in the last 28 days, with the first
  spell and the hours in the last 24 hours, and for any dates how many such babies there were, how many had any kangaroo care and the median
  minutes from birth to the first spell.

## Rules the code keeps

- A baby qualifies when born alive at under 2500 g or under 37 weeks (259 days) of gestation.
- One spell can be open at a time, a spell cannot start before the birth or overlap the one before it, and an end comes after its start. The
  database refuses a second open spell too.
- Striking out a spell needs a dentist or a manager; front desk staff cannot record anything here.
- WHO sets no minimum number of hours, so none is enforced; the hours are shown so that teams can push them up.

## Source

- WHO, WHO advises immediate skin to skin care for survival of small and preterm babies (news release, 15 November 2022), on the WHO
  recommendations for care of the preterm or low birth weight infant.

## Not in this version

- No feeding, weight gain or discharge criteria for small babies yet.
- A baby's own record is not linked to the birth, so kangaroo care sits on the mother's record with the baby's number.

Tests: `tests/test_v145.py` (13). Of 34 deliberate breaks of the new code, all 34 are caught.
