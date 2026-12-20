# Changes in 0.151: stillbirths and newborn deaths are reviewed

The maternal death review (0.144) asks what went wrong when a mother dies. Far more often it is the baby who dies: before birth, during labour,
or in the first four weeks. WHO asks every facility to review these deaths the same way, with the cause sorted into ICD-PM groups so that the
figures can be compared between clinics and countries. Until now Dental OS recorded a stillbirth (0.116) and a newborn's death (0.142) but had
nowhere to review them.

## What changes

- **Perinatal death review**: one review for each stillbirth recorded with a delivery, and for each death in the death register of a baby under
  28 days old. A review holds the meeting date, a short summary, when the baby died (before labour, during labour, or after birth), the ICD-PM
  cause group, the mother's condition (M1 to M5), the three delays, whether the death was avoidable, the factors that contributed, and the
  actions agreed with an owner and a due date.
- **Perinatal reviews list** (`/antenatal/perinatal`): the stillbirths and newborn deaths waiting for review, the open actions with the overdue
  ones marked, and a summary of the reviews held between two dates: how many, by timing, by cause group, by mother's condition, the delays and
  how many were avoidable.
- **Links**: from a stillbirth on the delivery record, from a newborn death on the Death tab, from the maternity board and from the maternal
  death reviews page.

## Rules the code keeps

- The cause group must belong to the timing: A1 to A6 for a stillbirth before labour, I1 to I7 during labour, N1 to N11 for a newborn death. A
  stillbirth cannot be given the newborn timing, and a newborn death cannot be given a stillbirth timing. The database refuses a mismatch too.
- One standing review per stillbirth and per newborn death. A wrong review is struck out with a reason from the list, and the case goes back on
  the waiting list.
- A review cannot be dated before the death or in the future.
- Only a dentist or a manager records, strikes out or closes actions.
- A newborn death whose only mark is "neonatal" is no longer on the maternal death review list (0.144): it is reviewed here instead. A maternal
  death still waits on that list.
- The audit trail records the cause group, never the summary, the factors or an action's words. Anonymising clears the summary and the factors.

## Sources

- The ICD-PM groups and the mother's conditions as set out by WHO, The WHO application of ICD-10 to deaths during the perinatal period: ICD-PM
  (2016), and as used in Allanson and others, Applying the international classification of diseases to perinatal mortality data, South Africa,
  Bulletin of the World Health Organization 2018 (table 2).
- The three delays: Thaddeus and Maine, Too far to walk, Social Science and Medicine 1994.

## Not in this version

- No printed review form and no national return.
- Stillbirth reviews are not part of the record copy (the stillbirth belongs to the mother's delivery record).
- No link between a stillbirth review and a later death record for a twin; each is reviewed on its own.

Tests: `tests/test_v151.py` (9). All 55 deliberate breaks of the new code are caught (four only after tests were added: a struck newborn review done again, an unknown delay, a live birth and an adult death kept off the list).
