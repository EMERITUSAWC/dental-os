# Changes in 0.157: antibiotic stewardship by WHO AWaRe group

Prescriptions (0.62) keep every antibiotic a clinic writes, but nothing showed whether the clinic leans on the antibiotics that drive
resistance. This version adds an antibiotic stewardship page built on the WHO AWaRe classification (Access, Watch, Reserve) and the target that
world leaders set at the UN General Assembly in September 2024: at least 70% of antibiotics used for human health should come from Access.

## What changes

- A manager marks each drug in the clinic's own drug list as Access, Watch, Reserve or not an antibiotic (`/stewardship`, linked from the
  registers page and the drug list).
- **Antibiotic stewardship report** for up to a year: antibiotic lines on issued prescriptions by group, the Access share against the 70% line
  with a mark when it is below, each Reserve line (date, person, prescriber, drug) for review, and how many active drugs nobody has marked yet.
- The report uses each drug's group as marked now, so marking a drug later also sorts its earlier prescriptions.

## Rules the code keeps

- Only a manager marks groups; anyone on the staff who can see clinical records can read the report; front desk cannot.
- The database refuses any group other than Access, Watch, Reserve, not an antibiotic, or blank (not marked yet).
- Cancelled prescriptions are left out, and so are drugs marked as not an antibiotic or not marked.
- The activity log says a group was set and which group, never a person or a medicine name.

## Sources

- World Health Organization, news release of 26 September 2024 on the UN General Assembly political declaration on antimicrobial resistance:
  "at least 70% of antibiotics used for human health globally should belong to the WHO Access group".
- WHO AWaRe classification of antibiotics: Access, Watch and Reserve groups.

## Not in this version

- No AWaRe list is shipped: WHO updates it, and a group typed from memory would be wrong, so each clinic marks its own list.
- No days of therapy or defined daily doses, no per-prescriber league table, no ward or diagnosis breakdown, no alerts when a Reserve drug is
  written, and no link to lab culture results.

## Tests

`tests.test_v157` (5).

Tests near the change (217) passed on SQLite. 26 deliberate breaks of the new code: all caught, after one test was added for the one that first got through (rounding of the Access share).
