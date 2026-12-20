# Changes in 0.145: after a death

A reminder or a birthday message sent to a family after their relative has died is one of the worst things a clinic can do. Until now nothing
stopped it: the death register (0.142) recorded the death, but the messages carried on.

## What changes

- **No message goes to a person who has died**, by any channel. With a standing death record, nothing is queued on the send list, anything
  already waiting is skipped with the reason "The person has died" the next time the list is refreshed, and sending is refused by WhatsApp (the
  link and the Business API), SMS, email, and the appointment and check-up message links.
- **Close the record after a death**, on the Death tab: one button cancels the visits still to come (booked from now on, or on the waiting
  list), switches off check-up recalls and skips the messages waiting. The tab says how many of each are still open first.
- **The patient's page shows the death** next to the name, linked to the Death tab.

## Rules the code keeps

- The block on messages follows the standing death record. A record struck out as the wrong person stops blocking at once.
- Closing the record is a separate step, taken by a dentist or a manager, so a death recorded for the wrong person cancels nothing until someone
  has checked it. A visit that has already begun is left alone.
- Statements of account are not blocked: an account may still need settling with the family or the estate.
- The audit trail records how many visits, recalls and messages were closed, never who they were with.

## Not in this version

- Visits cancelled this way are not restored if the death record is later struck out; they have to be booked again.
- Family members' own records are not touched.

Tests: `tests/test_v145.py` (10). All 20 deliberate breaks of the new code are caught.
