# Changes in 0.152: alerts for critical, urgent and significant unexpected imaging findings

Imaging orders (0.85) keep the report, but a finding that needs someone to act could sit unread in the record. Lab results have had critical
alerts since 0.95; imaging had none. This version adds fail-safe alerts on imaging reports, built on the Royal College of Radiologists (RCR)
standards for communicating reports and alert notification (2016), as quoted by the Health Services Safety Investigations Body (HSSIB).

## What changes

- On a person's imaging page, a clinician can raise one alert on a written report (checked or not): **critical or urgent** (action needed at
  once, or a medical review within 24 hours) or **significant unexpected finding** (the reporter judges it important; no set time).
- **Imaging alerts** page (`/imagingorders/alerts`, linked from the imaging worklist with the number open): every open alert, critical first,
  with how long it has been open; a critical or urgent alert open more than 24 hours is marked. A different clinician takes responsibility by
  saying who told them and how, and what happens next. The last 20 acknowledged alerts are listed.
- **Alerts report** for up to a year: alerts raised by kind, how many acknowledged, the median hours to acknowledgement, the share of critical or
  urgent alerts acknowledged within 24 hours, and how many are still open past 24 hours.

## Rules the code keeps

- Only clinical staff raise or acknowledge alerts; front desk cannot see the page.
- One alert per exam, and only once a report is written.
- The person who raised an alert cannot acknowledge it (the RCR asks for a record of who took responsibility for acting on the report).
- The database refuses a second alert on an exam, another kind of alert, an acknowledgement by the person who raised it, an acknowledgement
  without who told them or the next step, and an acknowledgement dated before the alert.
- The activity log says an alert was raised (with its kind) or acknowledged, never the words typed. Anonymising a person clears them.

## Sources

- Health Services Safety Investigations Body, "Failures in communication or follow-up of unexpected significant radiological findings",
  investigation report, quoting the RCR standards for the communication of radiological reports and fail-safe alert notification (2016):
  critical and urgent findings need emergency action as soon as possible or medical evaluation within 24 hours; significant unexpected
  findings have no set time frame; IT systems should keep a permanent audit trail of who has read the report and who has taken responsibility
  for acting upon it.

## Not in this version

- No text message, email or page to the referrer; no escalation to a second person when the 24 hours pass; no read receipts (the HSSIB found
  opening a report is not a reliable acknowledgement); no alert raised by the reporting screen itself; no link to the lab alerts list.

Tests: `tests/test_v152.py` (9). Tests near the change (1,490) passed on SQLite. 53 deliberate breaks of the new code: 52 caught after 2 tests were added for 6 that first got through. The one left (dropping the guard for an empty list of exams) changes nothing on SQLite, which accepts an empty `IN ()`; PostgreSQL refuses it, and the test of an empty list covers that there.
