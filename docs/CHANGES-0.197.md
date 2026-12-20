# Dental OS 0.197: infections linked to lines and catheters

Bloodstream infections from central lines (CLABSI) and urinary tract infections from catheters (CAUTI) are two of the infections hospitals are asked to count most, as a rate per 1,000 days the devices are in. Lines and catheters and their days in place were already recorded (0.194). This step lets staff record the infection against the device, and gives the rate.

## What it does

- On a visit's lines and catheters page, clinical staff record an infection on a central line or a PICC line (counted as a central line-associated bloodstream infection) or on a urinary catheter (counted as a catheter-associated urinary tract infection), with the date of the event. A peripheral cannula or another device is not counted.
- The clinician decides whether the infection meets the clinical definition. The code keeps only the NHSN timing rule for an infection linked to a device: on the date of the event the device had been in for more than two days in a row (the day it went in is day 1), and it was still in on that day or the day before. The date cannot be before the device went in or in the future.
- One record per device. A dentist or a manager can strike out a mistake with a reason from a fixed list (wrong device, entered in error, not confirmed); it stays on the record, struck out, and a new record can then be made.
- The infections show on the visit's page and on the person's page of lines and catheters.
- The lines and catheters board reports, for the same dates as the days in place: infections, device days and the rate per 1,000 device days (infections times 1,000 divided by device days, to two decimal places), with central lines and PICC lines counted together, and urinary catheters. Device days come from the 0.194 report: a day counts when the device was in for any part of it.
- `device_infections` is patient data: it is in the privacy lists and moves with a merge.
- The audit trail says `dai.record` with the kind and `dai.strike` with the reason. Never anything typed.

## Database

- `device_infections`: the database refuses a kind or a reason not on the list, and a second live record on one device.

## Not built

- No check of the clinical criteria (organisms, cultures, symptoms), no repeat infection timeframe, no ventilator events, no rates by ward or month, and device days are counted per calendar day, not at a set time each day as NHSN counts them.

## Tests

`tests.test_v197` (8 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v66 tests.test_v197`, 155 tests, OK (2 skipped).
- Deliberate breaks: 41 changes to the new code, one at a time. All 41 are caught.
- PostgreSQL 16: see the pull request. It has not been tried in a real browser.

Source: CDC, NHSN Patient Safety Component Manual, January 2024: chapter 2 (device-associated infection: device in place more than two consecutive days on the date of event, day of placement being day 1, and in place on that day or the day before), chapter 4 (CLABSI) and chapter 7 (CAUTI), with rates per 1,000 central line days and urinary catheter days.
