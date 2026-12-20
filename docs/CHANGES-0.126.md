# Changes in 0.126: the TB treatment register

District hospitals and many clinics in Ghana and across Africa run a TB treatment unit and report each cohort's outcomes to the national programme.
This version keeps that register.

## What a clinic can do

- **Register a TB case** (clinical staff, not front desk) from the person's new TB tab: the date treatment started, the date registered (today if
  left empty), the site (pulmonary or extrapulmonary), whether a test confirmed it, the history of TB treatment before (new; relapse; treatment
  after failure; treatment after loss to follow-up; other previously treated) and HIV status. One case without an outcome per person at a time.
- **Record bacteriological tests** on the case: microscopy, molecular test, culture, and urine LF-LAM for a person living with HIV, each positive or
  negative. A positive test on or before the start day marks an unconfirmed case as confirmed.
- **Record the outcome** from the WHO list: cured, treatment completed, treatment failed, died, lost to follow-up, not evaluated. The page shows when
  a case meets the definition of cured.
- **Take a wrong outcome off** (a dentist or a manager), and strike out a wrong case or test with a reason, kept.
- **See the register** (TB treatment register, linked from Disease registers): every open case, longest on treatment first, with months on treatment
  and the latest test.
- **See the cohort report** for the cases registered in any dates up to two years: each outcome, no outcome yet, and treatment success (cured plus
  completed) as a share of the cohort; and the cohort by history, site and confirmation, and HIV status.

## Rules the code keeps

- Cured needs pulmonary TB confirmed by a test, a negative test after treatment started and no positive test after it. Treatment completed is refused
  when the case meets the definition of cured. The database itself refuses cured for an unconfirmed or extrapulmonary case.
- Lost to follow-up is refused less than 2 calendar months after the start, because it means treatment stopped for at least 2 months in a row.
- Dates are not in the future; treatment starts on or before registration and within three years of it; tests are at most 90 days before the start.
- A record merge is refused while both records have a case without an outcome. Cases and their tests move with a merge and are in the record copy.
  Anonymising clears the note.
- The activity log says what happened and a code (the site, the kind of test, the outcome), never a test result, the HIV status or a note.

## Not in this version

- No drug regimens, doses or daily treatment cards (directly observed treatment), no drug-resistant TB register, no contact tracing, no test
  schedule reminders, and no national programme export. These are later steps.

Sources read on 19 December 2026: MSF Tuberculosis guideline, chapter 7 (7.2 bacteriological status, 7.4 anatomical site, 7.5 history of previous
treatment: https://medicalguidelines.msf.org/en/viewport/TUB/english/chapter-7-case-definitions-for-registration-20321474.html) and table 17.6, the
treatment outcome definitions adapted from the WHO expert consultation on drug-resistant TB treatment outcome definitions, 2020
(https://medicalguidelines.msf.org/viewport/TUB/english/17-4-reporting-20323664.html). Treatment success as cured plus completed is from the same page.

Tests: `tests/test_v126.py` (18). Of 64 deliberate breaks of the new service, 63 are caught; the one that gets through counts "HIV status not known" as "not negative", which gives the same number because a person living with HIV is counted first.
