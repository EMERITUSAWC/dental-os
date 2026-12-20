# Dental OS 0.194: lines and catheters

Lines and catheters are where many infections caught in hospital start, and the first step against them is knowing which ones are in, for how long, and whether each is still needed. Until now a cannula or catheter could only be written in a note. This step records them.

## What it does

- From a visit that is going on (a stay, a day case or an emergency visit, not an outpatient visit), clinical staff record a device put in (`/devices/visit/<id>`): a peripheral cannula, a central venous line, a PICC line, a urinary catheter or another device, where it is (as typed, up to 60 characters) and when it went in (blank for now). The time cannot be in the future or before the person arrived.
- Clinical staff review a device in place: still needed or not, and the site all right or not, at a time not before it went in. They record when it came out and why (no longer needed, blocked or not working, suspected infection, came out by accident, the person is leaving, or other).
- A dentist or a manager strikes out a record made by mistake. It is kept and no longer counted.
- A manager sets how often each kind of device should be reviewed, from 1 to 168 hours. No times are built in, because each hospital sets its own; without a time, nothing is marked due.
- The Lines and catheters board (`/devices`, linked from the nursing board) lists every device in place in people who are here, oldest first: the person, the device, where it is, when it went in, the days in place (the day it went in is day 1), the last review, and a mark when a review is due or when the last review said it is no longer needed.
- A person's page (`/devices/patient/<id>`) lists all their devices, with a mark for one still recorded as in when the visit ended.
- The same board reports, for a range of up to a year: devices put in by kind, days in place by kind (each calendar day on which a device was in for any part of it; one still in counts up to the last day of the range), and removals by reason.
- The audit trail says `device.insert` with the kind, `device.review` with needed or not needed, `device.remove` and `device.strike` with the reason, and `device.hours` with the kind. Never anything typed.

## Database

- `invasive_devices`: patient data, listed in `privacy.DIRECT` and indexed by patient. The database refuses a kind or reason not on the list, a removal without its reason (or a reason without the removal), and a removal before the device went in.
- `device_reviews`: kept with each device, listed in `privacy.CHILD`.
- `device_review_hours`: one row per clinic and kind, 1 to 168 hours.

## Not built

- No care bundle checklists (insertion and maintenance bundles), no link from a device to an infection alert (0.193) or to a laboratory result, and no infection rates per 1,000 device days.
- Finishing a visit does not ask about devices still in; the person's page shows them as left in.

## Tests

`tests.test_v194` (15 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v66 tests.test_v68 tests.test_v81 tests.test_v193 tests.test_v194`, 250 tests, OK (2 skipped).
- Deliberate breaks: 62 changes to the new code, one at a time. All 62 are caught (10 of them only after tests were added for them).
- PostgreSQL 16: `tests.test_v194` (15 tests) and `tests.test_v57`, each in its own run, OK, on the branch with 0.193 to 0.195. The whole suite has not been run for this step yet. It has not been tried in a real browser.
