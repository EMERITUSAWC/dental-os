# Dental OS 0.244: neurological observations

Nurses on a ward or in the emergency department can now record neurological observations: the Glasgow Coma Scale and the pupils, set after set, for people with a head injury, a stroke or anything else where a change in consciousness matters.

## What it adds

- A chart for each stay (inpatient or day case) or emergency visit that is going on, on its own page from the new Neurological observations board, linked from the Wards page.
- Each set records eye opening, verbal response and motor response, with the scale's own words and numbers: eye spontaneous 4, to sound 3, to pressure 2, none 1; verbal orientated 5, confused 4, words 3, sounds 2, none 1; motor obeys commands 6, localising 5, normal flexion 4, abnormal flexion 3, extension 2, none 1. It is shown in short as, for example, E4V5M6 = 15.
- A response that cannot be tested (for example with a tube in the airway) is recorded as NT, with a short reason, and then no total is given.
- Each pupil's reaction to light (brisk, sluggish, none, or not testable) and, if measured, its size in millimetres.
- The GCS-P: the total less the number of pupils with no reaction to light, given only when there is a total and both pupils were tested.
- Each set shows its change from the last set that had a total, a fall in red. No limit is set for when a fall needs a doctor: that stays with the clinic's own policy.
- The board lists everyone on a stay or in the emergency department now, the lowest totals first, then sets with no total, then people with no set yet.
- The database itself checks the total, the GCS-P, the reason and the pupil sizes. The reason stays with the set, never in the activity log, which records only the short form (for example E3VNTM6). Merging two records moves the sets, and anonymising a person clears the reason.

## Sources

- The Glasgow Coma Scale's own site, glasgowcomascale.org (read 26 December 2026): the responses in rank order, the short form, the total from 3 to 15, and the GCS-P as the total less the number of unreactive pupils.
- The numbers for each response, and recording a response that cannot be tested as NT with no total: StatPearls, Glasgow Coma Scale, NCBI Bookshelf NBK513298 (read the same day).

## Not built

- Limb power, blood pressure and heart rate on the same chart (they are on the vital signs page), how often sets are due, and an alert when the total falls.

## Tests

`tests.test_v244` (7 tests). What was run: see the pull request.
