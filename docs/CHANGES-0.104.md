# Changes in 0.104: tariff group suggestions from diagnoses (for NHIS G-DRG charging)

Version 0.94 lets staff charge a finished visit or theatre case with one tariff group, picked by hand, and import the group list (for
example the NHIA's G-DRG tariff list) from a file. The NHIA's new claims manual groups every service a facility provides under the Ghana
Diagnosis Related Groupings (G-DRGs). Picking the right group from memory is slow and is where claims go wrong. This version suggests it.

## What a clinic can do

- **Keep diagnosis rules** (managers), on the new Diagnosis rules page linked from Tariff groups: a rule points a diagnosis to a tariff
  group. The diagnosis can be a full ICD-10 code (E11.9) or its three-character category (E11). Rules are added one at a time or imported
  from a CSV or Excel file with a diagnosis column and a group code column, with a preview first, as for the tariff list.
- **See a suggested group when charging.** On a person's hospital charges page, each finished visit and theatre case that is not charged
  shows up to three suggested groups, and the best one is already picked in the list, with a matching diagnosis. Staff still press
  Charge, and can pick another group.

## How a group is suggested

1. The diagnoses looked at are the person's open problems (0.99) and the diagnoses on their planned or done treatments dated from the day
   the visit began to the day it ended (for a theatre case, the day the person left theatre).
2. Only groups that apply to that kind of visit, or to theatre cases, count.
3. A clinic rule for the exact code comes first, then a rule for its category, then groups the clinic has charged before with the same
   diagnoses, most used first.

## Rules the code keeps

- No rules come with the code. The official grouping belongs to the NHIA and changes, so the clinic imports or types the one it uses.
- Only managers change the rules. A rule can only point to a group on the clinic's own tariff list, and the same rule cannot be added twice.
- A suggestion is never charged by itself.
- The activity log says which diagnosis a rule was added or removed for, and how many rows an import brought in.

## Not in this version

- No official G-DRG grouper. The NHIA's grouping logic and its electronic claim format were not read from here, so the suggestion comes
  from the clinic's rules and its own history, not from the NHIA.
- Diagnoses typed only in notes are not read.

Source read on 14 December 2026: the NHIA news page on the new claims manual (1 December 2025),
https://nhis.gov.gh/News/nhia-urges-service-providers-to-familiarize-themselves-with-new-claims-manual-6036

Tests: `tests/test_v104.py`.
