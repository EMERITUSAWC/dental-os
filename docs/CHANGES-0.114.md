# Changes in 0.114: the waiting list for surgery

Theatre (0.87) booked a case straight away, with no list of the people still waiting for an operation. This version adds that list.

## What a clinic can do

- **Put a person on the waiting list** (clinical staff), from their theatre page: the procedure, a priority, a surgeon if one is chosen, and a
  short note.
- **Use the surgical priorities** of the Federation of Surgical Specialty Associations' clinical guide to surgical prioritisation (2020):
  P1a within 24 hours, P1b within 72 hours, P2 within a month (counted here as 30 days), P3 within three months (counted as 90 days), and P4,
  which can wait longer than three months and has no target here.
- **See the whole list** on the new Waiting list for surgery page, linked from the theatre day list: everyone waiting, soonest target first
  (P4 last, longest waiting first), with the days waited, the target date, how many days past it, and counts per priority. It can be narrowed
  to one priority.
- **Change a priority.** The target then counts from the day of the change, as NHS England counts P2. The day the person was listed stays.
- **Book from the list,** with a theatre, a start, a length, the entry's surgeon or another, and an anaesthetist if there is one. The case gets
  the entry's procedure and a theatre priority that follows the list priority (P1a emergency, P1b and P2 urgent, P3 and P4 elective). If the case
  is later cancelled, the person goes back on the list with the place and priority they had.
- **Take a person off the list** with a reason: done another way, no longer needed, the person declined, treated elsewhere, the person died,
  or other.

## Rules the code keeps

- One live entry per person and procedure (the same words, whatever the case).
- Every theatre rule still holds when booking from the list (clashes, times, lengths). A refused booking leaves the entry as it was.
- A booked entry must have its case cancelled before the person can be taken off the list.
- The database itself refuses an unknown priority, a priority set before the listing day, and an entry whose status does not match its case,
  booking or removal fields.
- The activity log says what happened (a priority, a change such as `p3:p2`, a reason or a case number), never the procedure, the note or a name.
- The table is in the person's record copy and moves with a record merge. Anonymising clears the note.

## Not in this version

- No list of clinic-made priorities or targets, and no pausing of the clock when a person asks to wait.
- No pre-operative assessment step, and no letters to the person about their place.
- No report of waits over time.

Source read on 14 December 2026: the FSSA clinical guide to surgical prioritisation (master, 16 April 2020), as hosted by the British Association of Oral
and Maxillofacial Surgeons: https://www.baoms.org.uk/_userfiles/pages/files/professionals/covid_19/fssa_surgery_prioritisation__master_160420.pdf ; and
NHS England's questions and answers on surgical prioritisation (P2 counted from the date the code was assigned):
https://www.england.nhs.uk/coronavirus/secondary-care/other-resources/clinical-prioritisation-programme/frequently-asked-questions-about-surgical-prioritisation/

Tests: `tests/test_v114.py`.
