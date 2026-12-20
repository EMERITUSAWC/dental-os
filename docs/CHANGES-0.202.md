# Dental OS 0.202: medicines reconciliation on admission

When a person is admitted, the medicines they were taking at home have to be listed and checked against what is charted on the ward, so that nothing is left out, given twice or given at the wrong dose. NICE quality standard QS120 (statement 4, from guideline NG5) asks that inpatients in an acute setting have a reconciled list of their medicines within 24 hours of admission, with the sources used, each medicine's name, dose, how often and route, and any differences found and changes made. Until now there was nowhere to record this.

## What it does

- A new page, Medicines reconciliation (`/ward-medicines/reconciliation`, linked from the ward medicine round), lists every inpatient who is here with the hours since admission, the state of the list (not started, started, finished) and a "Reconciliation due" mark.
- One page per stay (`/ward-medicines/reconciliation/visit/<id>`). Clinical staff start the list while the person is here as an inpatient, then:
  - tick the sources used: the medicines the person brought in, the family doctor's record, a repeat prescription slip, earlier hospital records, the community pharmacy's history, a care home medicines chart, or asking the person or family;
  - add each medicine with its dose and how often (typed, up to 120 and 60 characters), a route from a list, what is to happen to it in hospital (continue, continue with a change, hold for now, stop) and whether a difference was found between sources or with the ward chart. A line can be taken off while the list is open (60 lines at most);
  - finish the list, with a time (blank is now; not in the future, not before admission). It needs at least one source, and medicines or a tick that the person takes none, never both. A list can be finished after the person has left.
- A finished list cannot be changed. A dentist or a manager strikes out a list made by mistake (wrong person, entered in error); it is kept, and a new list can then be started for the stay. One list that is not struck out per stay, kept by the database.
- A manager sets within how many hours of admission a list is due, from 1 to 168. No number is built in: NICE says 24 hours, and the page says so. Without a time, nothing is marked due.
- The report gives, for a range of up to a year: inpatient stays that began (cancelled ones left out), how many have a finished list, how many were finished within the set time and the share of all stays, the medicines by what is to happen to them, and the differences found. Struck-out lists are left out.
- The change on the ward chart itself is still made on the ward medicines page by the prescriber.
- The draft discharge summary (0.109) gains a section, Medicines before admission, just before the medicines given on the ward: each medicine from the finished list with its dose, how often, route and what was decided, and whether a difference was found. It says when no list was made, when it was not finished, or that the person took no medicines. Struck-out lists are left out. The family doctor can then see what was stopped or changed.
- Medicine names, doses and how often are typed by staff and shown as plain text. The audit trail says `medrec.start` (the stay), `medrec.sources` (how many), `medrec.item` and `medrec.item_remove` (the decision), `medrec.done` (how many medicines), `medrec.strike` (the reason) and `medrec.hours`. Never anything typed.
- Both new patient tables are in `privacy.DIRECT` and move with a merge.
- Also fixed: the schema comment for 0.196 surgical site infection checks still said 0.191.

## Database

- `med_reconciliations`: one per stay that is not struck out; the database refuses a finished list with no source or no time, a "no medicines" tick on an open list, and a status or strike reason outside the lists.
- `med_rec_items`: the lines, with the route and decision from fixed lists and the lengths limited.
- `med_rec_settings`: one row per clinic; hours 1 to 168.

## Not built

- No link to the drug list or the ward chart (lines are typed), no check of the list against what is charted, no pharmacist role, no reconciliation at discharge or transfer, and no print of the list for the family doctor.

## Tests

`tests.test_v202` (17 tests).

What was run: see the pull request.
