# Changes in 0.133: malaria supplies from stock

RDT kits, antimalarials and SP are among the supplies a clinic in Ghana uses most, and running out is a common problem. Vaccines and family
planning supplies already come off the shelf (0.124). This version does the same for malaria.

## What a clinic can do

- **Link each malaria supply to a stock item** (a manager, on Malaria supplies from stock): the RDT kit, an ACT, artesunate injection, artemether
  injection, rectal artesunate, and SP for IPTp, each with the units one use takes (for example 3 tablets of SP for one dose).
- **Take supplies on recording**: a case tested by RDT takes one use of the RDT kit, and a case treated with a linked antimalarial takes one use of
  it; an IPTp dose takes one use of SP. Stock comes from batches in date and not recalled, soonest expiry first.
- **Put supplies back** when a wrong case or dose is struck out, unless the person striking it ticks that the supplies were used.
- **See who was given supplies from a batch** on the batch page, with vaccines and family planning, for a recall.

## Rules the code keeps

- When a linked supply is short, the case or dose is refused and nothing is stored, so the count never goes below zero.
- "Another antimalarial" and "No antimalarial", microscopy and no test take nothing.
- The moves are kept with the case or dose, are in the record copy, and are never deleted.

## Not in this version

- No reorder alert specific to malaria supplies (the stock page's own low-stock levels still apply) and no consumption report by supply.

Tests: `tests/test_v133.py` (7). Of 17 deliberate breaks of the new code, 16 are caught; the one that gets through drops a clinic check on a join where the ids already belong to one clinic.
