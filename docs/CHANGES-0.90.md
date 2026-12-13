# Changes in 0.90: nursing

Visit types (0.80), wards and beds (0.81), pharmacy (0.83), lab tests (0.84), imaging orders (0.85), the emergency department (0.86) and theatre (0.87) are in.
A hospital ward also runs on nursing: regular readings, a score that says who is getting worse, a note of who was told, and a plan of care. This is the ninth
step from a dental clinic towards a hospital. It does not change how any earlier visit type or screen works, apart from one hook on finishing a visit (below).
The existing chairside `vitals` page of the dental clinic is not touched. Nursing readings are a separate record tied to a visit.

## What a clinic can do

- **Record a set of readings** (clinical staff, not front desk), from the person's new Nursing tab: breathing rate, oxygen level, whether the person is on
  oxygen, top blood pressure, pulse, how awake the person is, temperature, and optionally the lower blood pressure and a pain score. The time can be typed
  (as 2026-12-31 14:30); blank means now. The score and risk level are worked out and stored with the set.
- **See the early warning score.** The score is the National Early Warning Score 2 (NEWS2, Royal College of Physicians, 2017). Total 7 or more is high, 5 or
  6 is medium, a 3 in any one reading is low to medium, anything else is low. The bands in the code were checked against the RCP tables.
- **Oxygen scale 2.** A clinician can choose scale 2 (a target of 88 to 92 percent, for people at risk of a high carbon dioxide level) for a set. The default
  is scale 1.
- **Record the response.** For a score that is not low, record once what was done: nurse in charge told, doctor told, urgent review asked for, or emergency
  team called, with its time (blank means now).
- **Know when the next set is due.** The longest gap the NEWS2 monitoring frequency allows: 12 hours for a score of 0, 6 hours for 1 to 4, 1 hour for
  low to medium and medium, and continuous monitoring for high (never "overdue"). The first set is due 60 minutes after the person arrived.
- **Write nursing notes** of five kinds: general, handover, wound, medicines, family. Up to 1000 characters.
- **Keep a care plan** per visit: a need (hygiene, moving about, pressure care, falls risk, food and drink, wound care, pain, infection control, other) and
  what is to be done (up to 300 characters). An item is stopped by hand, or automatically when the visit ends.
- **Strike out** a set or a note that was wrong, with a reason from a list (wrong person, wrong value, duplicate, other). Nothing is deleted: it stays in the
  list, marked, and is left out of the score, the due time and the report.
- **See the nursing board**: everyone who is in a bed, by ward and bed (or one ward), with the latest score, when the next set is due or how overdue it is,
  whether a response is still needed, the active care items and the latest handover note. The totals at the top say how many are overdue, waiting for a
  response, or high.
- **See the nursing report** for a range of up to one year: sets recorded, people, struck out, sets by level, sets that needed a response and the share
  answered, the average time to respond, responses by kind, notes and care items started.

## Rules the code keeps

- Readings, notes and care items can only be recorded for a person who is here as an inpatient, a day case or an emergency (a visit that is going on). The
  record is tied to that visit.
- NEWS2 is for adults. A set for a person under 16 is refused with a reason. A person with no usable date of birth is not refused. NEWS2 is not validated in
  pregnancy: a clinician has to read the score with that in mind. Notes and care items are allowed at any age.
- Every reading must be a whole number in a sensible range (the temperature may have one decimal). Odd input (words, other scripts, huge numbers, a
  decimal point where none is allowed) is refused and nothing is stored.
- The time of a set cannot be before the person arrived, nor in the future. A response cannot be before its set, nor in the future.
- A response is recorded once, only for a set that is not low and not struck out.
- Only the person who recorded a set or note, a dentist or a manager can strike it out. It can be struck out once.
- Whoever writes the notes is whoever is logged in. There is no nurse role yet: the assistant role does the nursing work, and dentists and managers can too.
- The database also refuses a score that does not match its level, a response without a time (and the reverse), a response to a low score, and a strike
  without its time (and the reverse), even if the code were bypassed.
- Audit trail: `nursing.observe` (the level), `nursing.respond` (the response code), `nursing.strike_observation` and `nursing.strike_note` (the reason code),
  `nursing.note` (the kind), `nursing.care_add` and `nursing.care_stop` (the need). They never carry readings or typed words.
- Front desk staff cannot open any nursing page or use any action. Another clinic's people, sets, notes and items are never found.
- `visits.finish` and `visits.admit_from_emergency` stop the visit's active care items at the time the person left.

## Privacy and records

- `nursing_observations`, `nursing_notes` and `nursing_care_items` are part of the full copy of a person's record (`privacy.DIRECT`).
- Anonymising a person clears the typed words (note text and care instructions) and keeps the readings, as for other clinical history.
- Merging two people moves their nursing rows with them.

## Not in this version

- No paediatric (PEWS) or obstetric (MEOWS) scores. Under 16s are refused rather than scored wrongly.
- No frequency or alert limits set by a clinician for one person. The due time follows NEWS2 and may be stricter or looser than a hospital's own policy.
- No chart or graph of the readings, only the list.
- No fluid balance, no medicine administration record, no log of each care task being done.
- No nurse role, rota, or signed shift handover. A handover is a note.
- The board lists people who are in a bed only. A person waiting in the emergency department without a bay is not on it.
- No link to bedside monitors or other devices: readings are typed.
- The 60 minutes for the first set is a fixed assumption, not a setting.
- Tests: `tests/test_v90.py`.
