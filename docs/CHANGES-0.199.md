# Dental OS 0.199: antibiotic reviews on the ward

An antibiotic started on the ward is often started before the results are in. Once they are back, someone should decide whether it is still needed, can be narrowed, can move from a drip to tablets, or can stop. The CDC calls this an antibiotic time-out. The stewardship page already counted antibiotics prescribed by WHO AWaRe group; this step adds the review of each antibiotic on the ward round.

## What it does

- An antibiotic here is a ward medicine (on the ward round) whose drug is marked with a WHO AWaRe group (Access, Watch or Reserve) on the stewardship page. A drug not marked, or marked as not an antibiotic, is left out.
- A new page, Antibiotics on the ward (`/stewardship/ward`, linked from the stewardship page and the ward medicine round), lists every antibiotic on the round for people who are here, with the group, when it started, the hours on it, the last review and a mark when a review is due.
- Clinical staff record a review: continue as it is, narrow to another antibiotic, change from a drip to tablets, or stop, now or at a time typed (not before the antibiotic started, not in the future). The review records the decision; the change itself is made on the ward medicines page by the prescriber.
- A manager sets after how many hours a review is due, from 1 to 168. No number is built in; the page says the CDC suggests 48 to 72 hours. After a review the time counts again from the review. Without a setting, nothing is marked due.
- A dentist or a manager strikes out a review recorded by mistake, with a reason from a fixed list. It stays on the record, struck out, and no longer counts.
- The report gives, for a range of up to a year: the antibiotics started on the ward, how many were reviewed, how many had their first review within the set hours (and the share), and the reviews by decision.
- `abx_reviews` is patient data: it is in the privacy lists and moves with a merge.
- The audit trail says `abx.review` with the decision, `abx.strike` with the reason and `abx.hours` with the hours. Never anything typed.

## Database

- `abx_reviews`: the database refuses a decision or a reason not on the list.
- `abx_review_settings`: one row per clinic; the database refuses hours outside 1 to 168.

## Not built

- No link to lab results or cultures, no automatic stop date, no review of antibiotics given outside the ward round, and no report by prescriber or ward.

## Tests

`tests.test_v199` (8 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v66 tests.test_v199`, 155 tests, OK (2 skipped), before the last checks were added to `tests.test_v199`; it was run again alone after (8 tests): OK.
- Deliberate breaks: 50 changes to the new code, one at a time. All 50 are caught, 4 of them only after checks were added (a blank time, the newest review counting as the last, and the reason and hours posted from the page).
- PostgreSQL 16: see the pull request. It has not been tried in a real browser.

Source: CDC, Core Elements of Hospital Antibiotic Stewardship Programs (2019): an antibiotic time-out, a review of each antibiotic 48 to 72 hours after it starts.
