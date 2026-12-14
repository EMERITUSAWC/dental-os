# Changes in 0.109: discharge summaries

A hospital sends a discharge summary with each person who leaves a ward, so their family doctor knows what happened and what to do next.
Dental OS kept every part of the stay (wards and beds, diagnoses, operations, the ward medicine round, nursing scores) but nothing brought them
together. This version does.

## What a clinic can do

- **Write a discharge summary** for an inpatient stay, a day case or an emergency visit, from the person's new Discharge tab or from the
  Discharge summaries list (linked from the nursing board). The draft is filled from the record of the stay:
  - who the person is, the type of stay, when they arrived and when and how they left (or that they are still here)
  - the wards and beds, with dates
  - the diagnoses: open problems, and the diagnoses on treatments during the stay, with their names
  - operations finished in theatre during the stay
  - the medicines given on the ward round, with their times (or "as needed") and how many doses were given
  - the latest early warning score
  - empty headings for the clinical summary, the medicines to continue and the follow-up
- **Sign it off** (dentists and managers): the summary is saved as one of the person's letters, with who it is for, and prints like any letter.
  Assistants can open and read the draft.
- **See what is waiting**: the list shows stays that ended in the last 30 days with no summary yet, newest first.

## Rules the code keeps

- One summary per stay. A stay that already has one opens the person's list instead, with a note to print it from their letters.
- An emergency visit that carried on as an inpatient stay gets no summary of its own: the inpatient stay does.
- An outpatient visit, or a visit the person has not arrived for, gets none.
- A summary can be written before the person leaves.
- The summary must have words (40 characters or more). What is saved is exactly what the clinician wrote.
- The activity log says a summary was written for which visit, never its words. Anonymising a person clears it with their other letters.

## Not in this version

- The summary is not sent anywhere. It is printed, or sent the usual way.
- Lab and imaging results are not put in the draft.
- No template per clinic, and no French or other language draft (the draft is in English; the page around it is translated).

Tests: `tests/test_v109.py`.
