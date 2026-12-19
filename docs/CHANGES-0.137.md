# Changes in 0.137: maternal and perinatal death review

Every maternal death, and every newborn death, should be reviewed by the team that cared for the woman or baby, so that the same death does not
happen again. Ghana runs this as maternal and perinatal death surveillance and response (MPDSR). The death register (0.135) already marks the
deaths that need review. This version records the review itself and follows up what was agreed.

## What a clinic can do

- **Record the review of a death** on the person's Death tab: the date of the review meeting, what happened, and:
  - for a woman who was pregnant, the cause group from WHO's ICD-MM (required for a death marked as possibly maternal or late maternal);
  - the three delays: in deciding to seek care, in reaching care, and in receiving adequate care;
  - whether the death was avoidable, and the factors that contributed.
- **Agree actions**, each with who owns it and when it is due, and mark each as done or dropped.
- **See the review list** (Death register, Death reviews): deaths marked for review with no review yet, open actions with the overdue ones
  marked, and a summary of the reviews held between two dates (by cause group, delays found, deaths judged avoidable, actions done).
- **Strike out a wrong review**, then record the right one.

## Where the groups come from

- The cause groups are those of the WHO application of ICD-10 to deaths during pregnancy, childbirth and the puerperium (ICD-MM, WHO 2012), as
  tabulated in BJOG (PMC5069449, table 1): direct deaths 1 pregnancy with abortive outcome, 2 hypertensive disorders, 3 obstetric haemorrhage,
  4 pregnancy-related infection, 5 other obstetric complications, 6 unanticipated complications of management; indirect 7 non-obstetric
  complications; 8 unknown or undetermined; 9 coincidental causes (a death in pregnancy that is not a maternal death).
- The three delays are those of Thaddeus and Maine, "Too far to walk: maternal mortality in context", Social Science and Medicine, 1994
  (PubMed 8042057).

## Rules the code keeps

- Only a dentist or a manager can record, strike out, or add and close actions. One standing review per death, also in the database. A struck-out
  death cannot be reviewed, and a struck-out review takes no new actions and drops out of the lists.
- The review cannot be in the future or before the death; an action cannot be due before the review.
- Anonymising replaces the summary with "Removed" and clears the factors, which may name staff or relatives.
- Audit entries say what happened and whether the death was judged avoidable, never the summary, factors or an action's words.

## Not in this version

- No perinatal cause classification (such as ICD-PM) for stillbirths and newborn deaths, and no stillbirth review, because a stillbirth has no
  death record here yet.
- No notification of a maternal death within 24 hours to the district, and no export in the national MPDSR form.

Tests: `tests/test_v137.py` (11). All 43 deliberate breaks of the new code are caught.
