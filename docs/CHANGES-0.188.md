# Dental OS 0.188: infection alerts and isolation

A hospital has to know who carries an infection that can spread, and keep them in a room that stops it spreading. Until now nothing on a person's record said so, and the bed board could not show whether a person who needs isolation was in a suitable room. This step adds infection alerts and isolation rooms.

## What it does

- A manager keeps the clinic's own list of alert conditions (`/infection/conditions`), each with the precautions it needs: contact, droplet or airborne, the three transmission-based precautions of the CDC's Isolation Precautions guideline. No conditions are built in, because which organisms a hospital flags, and for how long, is set by each country's and hospital's own infection prevention policy. A condition can be taken out of use and put back.
- A manager marks the beds that are single rooms or airborne infection isolation rooms (`/infection/rooms`).
- Clinical staff raise an alert on a person (`/infection/patient/<id>`): the condition, the day it was identified (not in the future) and how it is known (a laboratory result, a clinical diagnosis, or known from another facility). A person has one open alert per condition; the database refuses a second. An alert raised during an inpatient stay is linked to that stay.
- A dentist or a manager clears an alert with a reason (clearance tests negative, treatment finished, the time set by the clinic's policy has passed, or other), or strikes out one raised by mistake (wrong person, entered in error, duplicate). Both are kept. A new alert for the same condition can be raised once the old one is cleared or struck out.
- The isolation board (`/infection`, linked from the bed board) lists everyone in a bed now with an open alert, their conditions, the precautions needed and the room, with "Room does not suit" when it does not. As the CDC's guidance says, a person on contact or droplet precautions goes in a single room where one is available, and a person on airborne precautions in an airborne infection isolation room. Rooms that do not suit are listed first.
- The bed board marks a person with an open alert, with a link to their alerts.
- The same page reports new alerts identified in a range of up to a year, by condition: how many, how many present on admission, how many hospital onset, how many not during a stay, and how many are cleared. The split follows the US National Healthcare Safety Network (NHSN): identified before calendar day 3 of the stay is present on admission, and on day 3 or later is hospital onset, the day of admission being day 1. Struck-out alerts are not counted.
- Two records that both have an open alert for the same condition cannot be merged until one is cleared or struck out.
- The audit trail says `infection.condition` with the precautions, `infection.alert` with the precautions and the source, `infection.clear` and `infection.strike` with the reason, and `infection.room` with the kind of room. Never anything typed, so not the condition's name either.

## Database

- `infection_conditions`: the clinic's list. The database refuses precautions not on the list and the same name twice in a clinic (matched without regard to case).
- `infection_alerts`: patient data, listed in `privacy.DIRECT` and indexed by patient. The database refuses a source or reason not on the list, a cleared alert without its reason (or a reason without the clearing), and a second open alert for the same person and condition.
- `isolation_rooms`: one row per bed marked as a single room or an airborne infection isolation room.

## Not built

- No link from a laboratory result to an alert: staff raise it. No outbreak view, no contact tracing, no hand hygiene audits, no device-associated infection rates (line days, catheter days), and no alert in other parts of the record beyond the bed board and this page.
- No cohort bays: a bay where several people with the same condition are kept together counts as an ordinary bed.

## Tests

`tests.test_v188` (15 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v66 tests.test_v68 tests.test_v81 tests.test_v187 tests.test_v188`, 242 tests, OK (2 skipped).
- Deliberate breaks: 58 changes to the new code, one at a time. 56 are caught (4 of them only after tests were added for them). The other 2 change nothing a user can see: the order of two status checks that can never both be true, and the clinic filter on the beds for the board, whose alerts are already filtered by clinic.
- PostgreSQL 16: `tests.test_v188` (15 tests) and `tests.test_v57`, each in its own run, OK, on the branch with 0.188 to 0.190. The whole suite has not been run for this step yet. It has not been tried in a real browser.

Sources: CDC, Transmission-Based Precautions (https://www.cdc.gov/infection-control/hcp/basics/transmission-based-precautions.html); CDC NHSN Patient Safety Component Manual, chapter 2, Identifying Healthcare-associated Infections (https://www.cdc.gov/nhsn/pdfs/pscmanual/2psc_identifyinghais_nhsncurrent.pdf).
