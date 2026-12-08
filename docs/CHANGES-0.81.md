# Changes in 0.81: wards and beds

The visit types of 0.80 had a typed "ward or bed" word and nothing behind it. Now a clinic sets up wards and beds, and a person who is here
as an inpatient, a day case or an emergency is put in a real bed that cannot be given to anyone else. This is the second step from a dental
clinic towards a hospital.

## What a clinic can do

- **Set up wards** (managers only): a name, and a kind (general, surgical, maternity, paediatric, intensive care, day unit, emergency).
  A ward name is used once in a clinic whatever the letter case.
- **Set up beds** in a ward, one at a time or several at once (a start such as "Bed " and a number from 1 to 100 gives Bed 1, Bed 2 and so on).
  A bed label is used once in a ward. If any label in a batch is already taken, none of the batch is added.
- **Take a bed or a ward out of use**, and put it back. This is refused while somebody is in the bed (or in any bed of the ward).
- **Give a bed** to a person who is here (inpatient, day case or emergency). **Move** them to another free bed, or **release** the bed
  (optionally giving the earlier time they left it).
- **The board** (Wards in the menu, clinical staff): every ward with its beds and who is in each, how many beds are in use and free, the
  inpatients who are here with no bed yet (longest wait first), and the day cases and emergencies who have no bed.

## Rules the code keeps

- A bed holds one person at a time, and a person has one bed at a time. The database refuses a broken case even if the code were bypassed
  (two partial unique indexes on open bed stays).
- Only a person whose visit is going on can be given a bed. An outpatient visit does not use a bed.
- A bed that is out of use, or on a ward that is out of use, cannot be given. Another clinic's wards, beds and visits are never found.
- A move ends the old bed and starts the new one at the same minute. A move or release cannot be dated before the person went into the bed,
  and a release cannot be dated in the future.
- **A finished visit never keeps a bed.** Finishing a visit (any ending) releases its bed at the minute the person left, and never earlier than
  the minute they went into it. Admitting an emergency to an inpatient stay frees the emergency bay; the new stay then waits for a bed.
  This changes `visits.finish` and `visits.admit_from_emergency` from 0.80.
- Audit trail: `ward.add`, `ward.update`, `ward.active`, `bed.add`, `bed.active`, `bed.assign`, `bed.move`, `bed.release`. They say what happened
  (and the kind of ward or visit), never the names that were typed.

## Privacy and records

- A bed stay holds no words typed by anyone. It is part of the full copy of a person's record through its visit, and follows the visit in a
  patient merge. Anonymising needs nothing new: a person with an open visit cannot be anonymised, and a finished visit's bed stays carry no identity.

## Not in this version

- The visit's typed "room, bay or ward" word is still there and is not filled in from the bed. The board shows the real bed.
- No "needs cleaning" step between one person leaving and the next arriving: a released bed is free at once.
- No sex or age rules for wards, no bed reservation ahead of time, no transfer request between wards, no capacity report over time.
- The patient's Visits tab does not show the bed, and no screen lists a person's earlier beds yet. `services/wards.history` has them for when one is built.
- Front desk staff cannot open the ward board.
- No HL7 ADT^A02 (transfer) message is sent when a person is moved.
- Tests: `tests/test_v81.py`.
