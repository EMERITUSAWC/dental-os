# Changes in 0.150: the anaesthetic record

Theatre (0.87) records the WHO surgical safety steps and the times of each case, but not the anaesthetic itself. This version adds an anaesthetic
record for each theatre case, built on the WHO-WFSA International Standards for a Safe Practice of Anaesthesia (2018).

## What changes

- **Anaesthetic record** for each case, linked from the theatre day list and the person's theatre page (clinical staff only):
  - the pre-anaesthesia assessment: ASA class 1 to 6, an emergency mark, a difficult airway mark, consent, the plan (general, spinal, epidural,
    regional block, sedation, local with monitoring) and a short note; it can be changed until the anaesthetic starts;
  - the check of the equipment and medicines;
  - the start of the anaesthetic;
  - readings: oxygen saturation and heart rate every time, blood pressure, end-tidal carbon dioxide and temperature when taken;
  - drugs given, with the dose;
  - the end of the anaesthetic with any complications;
  - the handover to a named member of clinical staff, with a pain score from 0 to 10.
- The record shows what is still missing and every gap of more than five minutes without a blood pressure, from the start to the end (or to now
  while the anaesthetic goes on).
- **Anaesthetic records report** (`/theatre/anaesthesia-report`): for cases done in a period, how many have a record, a start and end, no blood
  pressure gap, a handover, and a complication.

## Rules the code keeps

- The anaesthetic cannot start without an assessment with consent and a check, nor before both, nor before the person came into theatre.
- Readings and drugs only between the start and the end; one reading a minute; both blood pressure numbers or neither, diastolic below systolic.
- The end cannot come before the last reading or drug; the handover only after the end, once, to someone else on the clinical staff.
- The database refuses a start without a check, an end without a start, a handover without an end, and a record without consent.
- The activity log says what happened, never a reading, a drug, a note or a complication (it only marks that there were complications).
  Anonymising a person clears the assessment note and the complications.

## Sources

- Gelb AW and others, World Health Organization-World Federation of Societies of Anaesthesiologists (WHO-WFSA) International Standards for a
  Safe Practice of Anesthesia, Canadian Journal of Anesthesia 2018 (doi 10.1007/s12630-018-1111-5): assessment, plan and consent before the
  anaesthetic; checks of equipment and medicines; continuous pulse oximetry and heart rate; blood pressure usually at least every five minutes;
  a record of each anaesthetic with the assessment, plan and complications; handover in recovery; postoperative pain addressed.

## Not in this version

- No link from drugs to the pharmacy stock or prescriptions, no fluids or blood loss on the anaesthetic chart (the fluid balance and the
  transfusion pages hold those), no recovery-room scores or discharge criteria, no device feed from monitors.

Tests: `tests/test_v150.py` (13). Tests near the change (186) passed on SQLite. 61 deliberate breaks of the new code: all caught, after 5 tests were added for the 9 that first got through.
