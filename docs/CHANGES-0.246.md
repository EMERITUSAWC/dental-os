# Dental OS 0.246: wound charts

Nurses can now keep a chart for each wound a person has, review it at every dressing change, and close it when it heals.

## What it adds

- A wound has a site (for example left heel) and a kind: surgical wound, burn, leg ulcer, diabetic foot ulcer, cut, tear or graze, or other. Pressure ulcers stay on the pressure ulcer care page, which has its own categories.
- Each review records the length, width and, if measured, the depth in whole millimetres; the tissue seen (epithelial, granulation, slough, necrotic, bone or tendon, over-granulation); how much the wound weeps (nil, low, moderate, high); any signs of infection (heat, redness, more pain, more exudate); a short note on the edges and surrounding skin; the dressing put on; and when the next change is due.
- Each review shows the area (length by width) and its change in per cent from the first review. No healing target or alert is set: that stays with the clinic's own policy.
- A Wound charts board, linked from the Wards page, lists every open wound: overdue dressing changes first, then by when the change is due, then wounds with no review yet. A Wounds tab on the patient shows their wounds (a hospital page, so a dental clinic only sees it with the hospital pages on).
- A wound closed as healed takes no more reviews; one that breaks down again is opened as a new wound.
- The database checks the sizes, the lists, the order of times and that a healed wound says who closed it. Typed words stay with the record, never in the activity log, which keeps only the kind, the size and the exudate. Merging two records moves the wounds, and anonymising a person clears the site, the note and the dressing.

## Sources

- The TIME approach (tissue, infection or inflammation, moisture, edges, surrounding skin) and reviewing surface area and depth over time: Oxford Health NHS Foundation Trust, Tissue viability: wounds (read 26 December 2026).
- The tissue types, the amounts of exudate and the signs of infection: Gloucestershire Hospitals NHS Foundation Trust, Wound Care Dressing Guide 2025 (read the same day).

## Clinical review

- No clinician has reviewed this chart yet. A nurse or doctor has to check its words, choices and pages against the clinic's own practice before it is used with patients. Only made-up data has been used.

## Not built

- Photographs on a review, wound tracing, a dressing formulary with stock, and a link to infection alerts.

## Tests

`tests.test_v246` (6 tests). What was run: see the pull request.
