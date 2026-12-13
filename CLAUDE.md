# Dental OS

Dental OS is practice management software for dental clinics, built by Tell (Clement Wewotah Abagna, Accra). It is the base that Aukhenz HealthOS grows from, so every step should also be a step towards a hospital system. Python 3.13, Flask, SQLite by default, PostgreSQL when `DATABASE_URL` is set.

## How to work with Tell

- Never say something is complete, connected, tested or working unless you ran it and saw it. Say what you ran and what it printed. If you could not check something, say so and say exactly what access was missing.
- Inspect before you change. Do not break what already works. Work on a branch, open a pull request, and wait for Tell's yes before merging.
- Keep an honest condition rating for anything you review: Excellent, Needs improvement, Incomplete or Critical.
- Ask a question only when the answer changes functionality, cost, security, compliance or direction. Otherwise take the best option, say which one you took, and carry on.
- Plain, spoken UK English. No em dashes. No emojis. Short sentences.
- Dental OS must be finished before Tell buys anything for it (domains, hosting, tools). Do not spend money or buy anything.
- Patient data is sensitive. Never put real patient data in tests, logs, commit messages or pull requests.

## Commands

```
pip install -r requirements.txt -r requirements-imaging.txt
export FLASK_APP=dental_os
python -m unittest discover -s tests -t .            # whole suite (what CI runs)
python -W ignore -m unittest tests.test_v80           # one module
```

PostgreSQL: install `requirements-postgres.txt`, then set `DENTAL_OS_TEST_PG=postgresql://user:pass@host:5432/db` and run the same commands. The case-blind user names need ICU in PostgreSQL. On a server built without ICU, `tests.test_v14` fails by design, and that is the only expected failure. Run SQLite and PostgreSQL both before you call a change done.

The suite is big (about 75 test modules). On a small machine run modules one at a time, not in parallel.

## Layout

- `dental_os/__init__.py`: app factory. Each area is a blueprint in `dental_os/<area>views.py`, imported and registered here.
- `dental_os/services/`: the rules. Views stay thin, services hold the logic and are what the tests hit first.
- `dental_os/templates/`: Jinja pages. Partials start with `_`.
- `dental_os/schema.sql`: every table. Uses `CREATE TABLE IF NOT EXISTS`, so a new table is appended and existing databases pick it up. Every business table has `clinic_id` and code always filters by it.
- `dental_os/auth.py`: `clinical_required` and the other access decorators. Every clinical route needs one.
- `dental_os/services/privacy.py`: lists tables that hold patient data (`DIRECT`), what anonymise clears, and what blocks it. A new patient table must be added here.
- `dental_os/version.py`: the version number.
- `docs/CHANGES-<version>.md`: one change note per release. `docs/FEATURES.md`: one row per feature. `docs/SECURITY.md` and `README.md` carry version lines too.
- `tests/test_vNN.py`: one test module per release.
- `deploy/`: install scripts, service files, AWS kit. `tools/`: helper scripts.
- `.github/workflows/tests.yml`: runs the suite on SQLite and on PostgreSQL 16 for every push to main and every pull request.

## Rules the tests enforce

- Every `_("...")` string in a template must exist in `dental_os/services/i18n_fr.py` (the `FR` dictionary). Staff screens get French in their own file (see `i18n_fr_staff41.py` for the pattern).
- A dictionary of labels used by a template (for example visit kinds) must be listed in `LABEL_DICTS` in `tests/test_v09.py`.
- Patient-facing words must also exist in the Spanish, Portuguese and Arabic `WORDS` in `i18n_es.py`, `i18n_pt.py` and `i18n_ar.py` (checked by `tests/test_v66.py`).
- Words typed by staff are shown as plain text, never as HTML.
- The audit trail says what happened (for example `visit.finish`), never the words someone typed.

## How a release step is built (0.80 visit types is the worked example)

1. Read `docs/CHANGES-0.80.md` and the files it names, then copy the pattern.
2. Write the failing tests first (`tests/test_vNN.py`), watch them fail, then write the service, the blueprint, the templates and the schema.
3. Add the nav link, the privacy entry, the French and other words, the `LABEL_DICTS` entries.
4. Add `docs/CHANGES-<version>.md`, the `FEATURES.md` row, and bump `version.py`.
5. Run the new module, then the whole suite on SQLite and on PostgreSQL. Break the new code on purpose in a few places and check a test catches each break.
6. Commit on a branch, open a pull request that says what was and was not verified, and wait for Tell.

## Where things stand

- Version 0.89 is on the branch `global-ready-0.89`, built on top of the 0.88 branch, waiting for Tell's yes (ready for clinics outside Ghana: 29 more countries and 18 more currencies, a `record.view` line in the activity log for every page that shows a patient's record, added in an `after_request` hook through `audit.log_page_view`, and a `DATA_REGION` setting shown on the Privacy page). `docs/GLOBAL.md` says what is built and what is left to the business, the host and a lawyer per market. `tests.test_v89` (26 tests).
- Version 0.88 is on the branch `pharmacy-checks-0.88`, waiting for Tell's yes. It adds safety checks at dispensing: each medicine is checked again against the person's allergies and medicines when it is handed over; a stop needs a dentist or a manager to write a reason, kept on the dispense; an assistant cannot go past a stop. It also brings the `README.md` and `docs/SECURITY.md` version lines up to date and fixes `tests/test_v77.py`, which took its clock at import and so failed in a whole-suite run. `tests.test_v88` (27 tests) passed on SQLite and PostgreSQL.
- Version 0.87 is merged to main (theatre lists, cases and sessions: a manager sets up operating theatres; a clinician books a case for a person with a procedure, a priority, a surgeon, an optional anaesthetist, a start time and a length; each case moves through seven steps, bring in, sign in, time out, start, end, sign out and patient out, in that order with times that cannot go backwards; a case can be moved or cancelled with a reason from a fixed list; there is a theatre day list, a theatre page for the person and a report with on-time starts, overruns, cancellations by reason and a row per theatre. The database itself refuses two people in one theatre, one person in two theatres, steps out of order and a cancelled case with no reason. A visit cannot be finished while the person is in theatre, and two records that are both in theatre cannot be merged). It was merged on Tell's yes while GitHub Actions could not start, so no test has run in CI on it. Locally `tests.test_v87` (118 tests) passed on SQLite and PostgreSQL; the full suite on SQLite (83 modules) and PostgreSQL (82 of 83, only the known no-ICU `tests.test_v14` failing) was run before the last 22 tests were added, and only test files changed after it started. Of 191 deliberate breaks of the new code, 186 are caught and the 5 that survive change nothing a user can see. It has not been tried in a real browser. Before it, 0.86 added emergency department depth (a clinician registers an emergency arrival with a triage level 1 to 5, how the person arrived and a short complaint; the triage level can be changed with a reason from a fixed list and every change is kept; a clinician records the first time the person was seen; a decision (go home, admit, refer on, transfer) can only come after that; there is an Emergency department board that shows who is waiting, the minutes waited against the Manchester target for the level (0, 10, 60, 120 and 240 minutes), a bed and ward if there is one, and an over-target badge; and a waiting time report for up to a year with arrivals, median wait, the share seen within target, the share finished within four hours, people who left without being seen and people admitted. A person a clinician has seen cannot be marked as left without being seen, and the decision to admit does not start the stay). It was merged on Tell's yes while GitHub Actions could not start, so no test has run in CI on it. Locally the whole suite passed on SQLite (82 modules), and on PostgreSQL 81 of 82 passed with only the known no-ICU `tests.test_v14` failure; those two full runs were made before the last few tests were added to `tests.test_v86`, which was then re-run alone (113 tests) on both databases. 115 deliberate breaks of the new code were all caught except two that change nothing a user can see. Before it, 0.85 added imaging orders and reports (a manager keeps a list of imaging exams per clinic with a modality and a price; a clinician orders an exam for a person; when it is done the price goes on the person's account as a done "Imaging exam" procedure and a picture can be linked; a report is written, a different person verifies it, and a manager can correct a verified report with the old one kept; an order can be cancelled, and cancelling after the exam voids the charge but is refused once a report exists; there is an imaging worklist and a page of imaging for the person. One open order per exam per person). It was merged on Tell's yes while GitHub Actions could not start, so no test has run in CI on it. Locally `tests.test_v85` (123 tests) passed on SQLite and PostgreSQL, and 134 deliberate breaks of the new code were all caught except one that changes nothing a user can see. Before it, 0.84 added lab orders and results: a lab test catalogue per clinic; a clinician places an order for one test for a person, the sample is marked collected, a result is entered, a second step verifies it, a verified result can be corrected with the change kept, and an order can be cancelled; there is a lab worklist and a page of lab results for the person. One open order per test per person). It was merged on Tell's yes while every GitHub Actions run was failing at once, so no test has ever run in CI on it. Before it, 0.83 added pharmacy dispensing (each medicine is linked to a stock item with a price per unit; a clinician dispenses one prescription item, stock goes down and the price goes on the person's account as a done "Medicine" procedure; one live dispense per item, controlled medicines need a manager, a manager can take a dispense back), 0.82 added bed charges (a daily rate per ward, charged once the person leaves, as a done "Bed day" procedure), 0.81 added wards and beds, and 0.80 added visit types: outpatient, day case, inpatient, emergency with Manchester triage levels.
- Next roadmap steps, not yet chosen by Tell: nursing, specialties and population health. Hospital billing is only started: bed charges use one flat daily rate and medicines one flat price per unit. Visit-type tariffs and Ghana NHIS G-DRG are not built. Lab takes one test per order, with no panels, no analyser link, the same reference limits for everyone, no critical-value alerts, one value per result, no printed report, and outside HL7 results are not merged into orders. Pharmacy has no batch or expiry picking, part-dispensing or repeats, ward medication records, or a licensed drug database behind the allergy and interaction check at dispensing (0.88 uses the prescribing word checks). Imaging takes one exam per order, with no scanner or DICOM link, no report templates, no image viewer, and no critical-finding alerts. Emergency has no ambulance service, pre-alert or handover record, no early-warning scores or vital signs at triage, only the first clinician contact and the decision (no senior review or bed request times), no pausing four-hour clock or breach reasons, and the Manchester targets cannot be changed per clinic. Theatre has no charges or tariffs (nothing reaches an invoice), no emergency pre-emption of a booked slot, no consumables, implants or anaesthetic record, no theatre sessions, templates or opening hours, no waiting list for surgery, no team beyond the surgeon and anaesthetist, and the late-start limit is 15 minutes for everyone.
- Known gaps: the version lines in `README.md` and `docs/SECURITY.md` are brought up to date on the 0.88 branch, with a short list of 0.76 to 0.88. Every GitHub Actions run so far (30 up to 12 December 2026) failed within seconds with GitHub's message "The job was not started because your account is locked due to a billing issue." No job has ever started, so the CI file is unproven. The fix is on Tell's GitHub billing page, not in the code. The real psycopg driver is only tested where PostgreSQL is available. Tell's list of 21 HealthOS modules and 10 AI agents has not been given yet, so the HealthOS gap map is provisional. `tests.test_v16` (`BoardTests.test_arrive_seat_and_leave`) makes an appointment 20 minutes in the past and fails if the suite runs in the first 20 minutes after midnight UTC.
