# Changes in 0.106: ward medicine rounds

Version 0.83 hands medicines over from the pharmacy and 0.90 records nursing observations. What was missing was the ward's own record of each
dose: which medicine is due when, and whether each dose was given, held, refused or missed, by whom. This version adds it.

## What a clinic can do

- **Put a medicine on the round** (dentists and managers). On a person's new Ward medicines page, pick a medicine from one of their issued
  prescriptions and type the times of day it is due, for example 08:00 14:00 20:00 (one to six times). The round can start now, later
  today, or from an earlier time after the person arrived. The person must be here as an inpatient, a day case or an emergency.
- **Record each dose** (any clinical staff). Each due dose is recorded once as given, held, refused or missed. Held, refused and missed
  need a reason from a list (nil by mouth, asleep, away from the ward, too unwell or being sick, medicine not available, held on clinical
  advice, the person declined, other). The time defaults to now and can be set earlier.
- **Controlled medicines need a witness.** A controlled medicine (marked on the drug list) can only be recorded as given with a second
  member of the clinical staff named as witness. A witness can be named for any medicine given.
- **Strike out a wrong dose** with a reason (wrong person, wrong value, duplicate, other). The person who recorded it, a dentist or a
  manager may. The entry stays, shown struck out, and the dose can be recorded again.
- **Take a medicine off the round** (dentists and managers) with a reason (course finished, dose or medicine changed, stopped by the
  prescriber, reaction or side effect, entered wrongly).
- **See the round.** The Ward medicine round page, linked from the nursing board, lists every dose for people in a bed from a day ago to
  the end of today, in time order, by ward and bed, with counts of what is due now, overdue, recorded and later. It can show one ward.

## Rules the code keeps

- A dose can be given up to an hour before it is due, and is overdue an hour after. A dose that is not one of the round's times, or is
  before the round started, is refused.
- One live record per dose. The database refuses a second one, and refuses a second active round for the same prescribed medicine.
- The time given cannot be in the future or more than an hour before the dose was due.
- A round ends by itself when the visit ends (going home, or an emergency admitted as an inpatient) and when the prescription is
  cancelled. An emergency admitted needs its medicines put on the round again for the inpatient stay.
- Nothing typed is stored. The activity log says what happened (given, held and so on, or the reason) and never the medicine.
- Both tables are part of the person's record copy and of a merge. They hold no typed words, so anonymising clears nothing in them.

## Not in this version

- No link to the pharmacy: giving a dose does not take stock or check that the medicine was dispensed.
- No safety check at the bedside. The allergy and interaction check runs when a prescription is written and when it is dispensed (0.88), not
  at each dose.
- Doses are by time of day only: no "as needed" doses, no doses every so many hours, no days of the week, no weight-based doses, and no
  dose amount that differs from the prescription.
- No printed medicine chart, no barcode scanning, and no handover summary of missed doses.
- The early and late limits are one hour for every clinic and every medicine.
- The main menu has no link of its own; the round is reached from the nursing board and the person's tabs. This keeps the layout file
  untouched while the design system is being built on another branch.

Tests: `tests/test_v106.py`.
