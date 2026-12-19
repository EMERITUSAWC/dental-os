# Changes in 0.117: immunisations

Children's clinics, outpatient departments and community health work all need an immunisation record. This version adds one, with the clinic's own
schedule, each person's card and a list of everyone with a dose due.

## What a clinic can do

- **Keep the clinic's schedule** (managers, Immunisations due > Immunisation schedule): each dose of each vaccine, such as "Polio, dose 2", and the
  age it is due at, typed as days, weeks, months or years. A dose can be taken out of use without losing its records.
- **Import the schedule from a CSV file** with three columns: vaccine, dose and age (such as `6 weeks`, `9 months` or `birth`). The check lists every
  line it cannot read and saves nothing; the import saves only when every line was read. Up to 200 doses. An import updates doses already there.
- **Record a dose given** (clinical staff, not front desk) from the person's new Immunisations tab: the dose, the day (today if left empty), the batch
  number and where it was given.
- **Strike out a wrong record** with a reason. It is kept and shown as struck out, and the dose can then be recorded again.
- **See the person's card**: every dose in use with its due date and whether it is given, due (with how many days) or to come.
- **See everyone with a dose due** (Immunisations due), up to an age you choose (5 years by default), the longest due first.

## Rules the code keeps

- No schedule is shipped. National schedules differ and change, so each clinic enters the one its health service publishes.
- A dose is due on the date of birth plus its age; a month counts as 30 days and a year as 365. A person with no date of birth has no due dates.
- One standing record per dose per person. A dose date cannot be in the future or before the person was born.
- Only the person who recorded a dose, a dentist or a manager can strike it out.
- The database itself refuses a second standing record of the same dose for a person, an unknown site or reason, and a struck-out record with no date.
- The activity log says what happened (`immunise.give`, `immunise.strike` with the reason, `immunise.schedule`), never a batch number or a date.
- Records are in the person's record copy and move with a record merge. A merge is refused when both records have the same dose recorded.
- This is a record and a prompt. Whether to give a dose is the clinician's decision.

## Not in this version

- No minimum gap between doses, no catch-up rules and no upper age limits per dose.
- No reminders by text message, no vaccine stock link and no adverse event record.
- No report to a national register (such as DHIMS2 in Ghana).

Source read on 19 December 2026: WHO, "WHO recommendations for routine immunization - summary tables": "The tables are updated as soon as any new WHO
recommendation is published." (https://who.int/teams/immunization-vaccines-and-biologicals/policies/who-recommendations-for-routine-immunization---summary-tables)

Tests: `tests/test_v117.py`.
