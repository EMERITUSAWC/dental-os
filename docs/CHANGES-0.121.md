# Changes in 0.121: immunisation reminders

Immunisations (0.117) listed everyone with a dose due, but someone had to phone each family. This version puts a reminder on the clinic's send list.

## What a clinic can do

- **Put reminders on the send list** (clinical staff, not front desk) from Immunisations due, for the same age range the list shows. A message is
  queued for each person on the list whose record agrees to care messages.
- The message reads "Hello, this is {clinic}. An immunisation is due for {first_name}. Reply to this message and we will find a time that suits
  you." It names the person and the clinic, never a vaccine or a dose. It goes to the phone on the person's record, which for a baby made from a
  delivery here (0.118) is the mother's. Like every message kind, a clinic can change the wording, and it comes in French, Spanish, Portuguese
  and Arabic for records in those languages.
- Messages are sent the way the clinic already sends: a person opens WhatsApp from the send list, or the WhatsApp Business connection sends it.

## Rules the code keeps

- One message per person for the dose that has been due longest. Running it again queues nothing new for that dose.
- When that dose is recorded, the dose is taken out of use, or the record stops agreeing to messages, the waiting message is dropped from the list
  ("Already handled"). The next run can then queue one for the next dose due.
- Records that do not agree to messages are left out and counted.
- The activity log says how many were queued, never who or which dose.

## Not in this version

- No automatic daily run: a person presses the button.
- No reminder before a dose is due, only once it is due.
- The record made for a baby does not take the mother's agreement to messages; staff tick it on the baby's record with the family's word.

Tests: `tests/test_v121.py`.
