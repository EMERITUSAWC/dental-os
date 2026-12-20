# Changes in 0.139: malaria prevention in pregnancy (IPTp-SP)

Malaria in pregnancy harms mothers and babies, and WHO recommends a preventive dose of sulfadoxine-pyrimethamine (SP) at antenatal visits in areas
where malaria is common, as it is across Ghana. This version adds those doses to antenatal care (0.115).

## What a clinic can do

- **Record an SP dose** on an ongoing pregnancy, on the pregnancy page (today if no date is given). The weeks of pregnancy on the day are kept.
- **Mark a woman as on co-trimoxazole prophylaxis** (and take the mark off): no SP is then given, and none is offered.
- **See whether a dose can be given at this visit**: on the pregnancy page and on the antenatal list, when the pregnancy has reached 13 weeks, she is
  not on co-trimoxazole, and the last dose was at least a month ago (or there is none). Otherwise the page shows the first day the next dose can be given.
- **See the figures** on the Mother and child summary: SP doses given in the dates, and women who delivered in the dates by how many doses they
  received in that pregnancy (0, 1, 2, 3 or more).
- Strike out a wrong dose with a reason, kept.

## Rules the code keeps

- No dose before 13 weeks (the first trimester), in the future, before the pregnancy was booked, past 45 weeks, in a pregnancy that has ended, or
  for a woman marked as on co-trimoxazole.
- Doses at least one calendar month apart, whichever order they are recorded in. Struck-out doses do not count.
- No number of doses is built in as a target, because the WHO brief deliberately sets none.
- The activity log says a dose was given and whether co-trimoxazole was turned on or off, nothing else.

## Not in this version

- No stock link for SP tablets, no check that a malaria test was negative, and no insecticide-treated net record.

Source read on 19 December 2026: WHO policy brief for the implementation of IPTp-SP (WHO/HTM/GMP/2014.4, April 2013, revised January 2014)
(https://www.afro.who.int/sites/default/files/2017-06/iptp-sp-updated-policy-brief-24jan2014.pdf): "Starting as early as possible in the second
trimester, IPTp-SP is recommended for all pregnant women at each scheduled antenatal care (ANC) visit until the time of delivery, provided that the
doses are given at least one month apart"; "SP should not be given during the first trimester of pregnancy"; "SP should not be administered to
women receiving co-trimoxazole prophylaxis". The second trimester is taken here as from 13 weeks.

Tests: `tests/test_v139.py` (12). Of 26 deliberate breaks of the new service, 25 are caught; the one that gets through drops the 13-week floor from the next dose date, which a dose already given always passes.
