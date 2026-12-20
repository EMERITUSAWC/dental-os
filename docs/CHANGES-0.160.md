# Changes in 0.160: HIV care and treatment register

The TB register (0.126) keeps each TB patient's HIV status, but nothing followed a person living with HIV through treatment. This version adds an
HIV care and treatment register: diagnosis, the start of antiretroviral therapy (ART), the regimen, viral loads, adherence counselling and how
care ended, with what is due worked out from WHO's information note on treatment monitoring (WHO/HIV/2017.22, July 2017).

## What changes

- **HIV care tab** on each person's record (clinical staff only): add the person to the register with the date of diagnosis and, if known, the
  start of ART and the regimen. Then record the start of ART, change the regimen, record viral loads (copies a millilitre, 0 if not detected),
  record adherence counselling, and close the case (transferred to another clinic, lost to follow-up, died, stopped treatment).
- **What is due**, worked out on the day: the start of ART until it is recorded; routine viral loads at 6 and 12 months after the start and then
  every 12 months; after a result over 1,000 copies a millilitre, adherence counselling until it is recorded and a repeat test from 3 months,
  shown as late after 6 months; and, after two results over 1,000 in a row at least three months apart with counselling between them, a review
  for a change of treatment (WHO's definition of treatment failure).
- **HIV care register** (`/hiv`, linked from Disease registers): everyone in care, the most due first, with how many are on ART, how many had a
  viral load in the last year and how many were suppressed at that test, and diagnoses, ART starts, viral loads (suppressed or not) and closed
  cases over any dates.

## Rules the code keeps

- One case going on per person. ART cannot start before the diagnosis; a viral load cannot be before the start of ART; one viral load and one
  counselling session a day; no date in the future or more than 50 years back.
- A viral load of 1,000 copies a millilitre or fewer counts as suppressed, as in the WHO note.
- When the first test came within 60 days of the 12-month mark, it counts as the 12-month test and the next falls a year after it.
- Striking out a case, a result or a session needs a dentist or a manager. Front desk staff cannot open any of it. Merging two records that both
  have a case going on is refused.
- The activity log says what happened, never a result, a regimen or a note. Anonymising a person clears the regimen and counselling notes.
- The register never changes treatment. A review for a change is shown as due; the decision is the clinician's.

## Sources

- WHO, HIV treatment and care information note: what's new in treatment monitoring: viral load and CD4 testing, update July 2017
  (WHO/HIV/2017.22): routine viral load at 6 and 12 months after ART initiation and every 12 months thereafter; viral load 1,000 copies/ml or
  fewer counted as suppressed; evaluate adherence and repeat after 3 to 6 months; treatment failure as a viral load above 1,000 copies/ml on two
  consecutive measurements 3 months apart with adherence support after the first.
- WHO has advised ART for everyone living with HIV, whatever the CD4 count, since 2015.

## Not in this version

- WHO's later papers (2021 and 2023) add an "undetectable" level below 1,000 copies; this version keeps the 2017 two-level line. Ghana's
  national guideline should be checked by the clinic's HIV lead before use.
- No HIV testing services (testing, linkage), no PrEP, no prevention of mother-to-child transmission steps, no CD4, no TB preventive treatment
  link, no drug pick-ups or appointment spacing, and no national report.

Tests: `tests/test_v160.py` (20). Of 61 deliberate breaks of the new code, 60 are caught; the one that got through changed dead code in the page (a blank viral load sent as -1), which is now removed.
