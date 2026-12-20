# Changes in 0.160: delirium screening with the 4AT

Delirium is common in older people in hospital, and often missed. The falls assessment (0.158) asks whether a delirium screen was done, but
there was nowhere to record one. This version adds the 4AT and the clinical assessment that follows a positive screen.

## What changes

- **Delirium screening** pages (`/delirium`, linked from the wards page), for clinical staff:
  - on an inpatient stay or day case for a person aged 18 or over, a clinician records a 4AT screen: alertness (normal 0, clearly abnormal 4),
    the AMT4 (no mistakes 0, one 1, two or more or untestable 2), months of the year backwards (7 or more 0, fewer or refuses 1, untestable 2)
    and an acute change or fluctuating course (no 0, yes 4), with the reason when a test could not be tried;
  - the total and its band: 0 delirium unlikely, 1 to 3 possible cognitive impairment, 4 or more possible delirium;
  - a dentist or a manager records the clinical assessment after a score of 4 or more: delirium or not.
- **Board**: people 65 or over on a stay not screened yet, screens of 4 or more waiting for the clinical assessment, and people with delirium.
- **Report** for up to a year: stays started for people 65 or over, the share screened, their screens by band, the assessments done and the
  stays with delirium.
- The pages carry the 4AT's licence line and say that this form is adapted (shortened wording).

## Rules the code keeps

- A reason is needed when the AMT4 or the months backwards could not be tried, and only then (up to 80 characters); no screen before the stay
  began or the last screen; the clinical assessment only after a score of 4 or more, once, not before the screen.
- The database refuses a total that does not match the four items, a band that does not match the total, a reason without an untestable item or
  an untestable item without a reason, an outcome without its time and assessor, and an outcome on a screen under 4 or before the screen.
- The activity log says the total and the outcome, never the reason. Anonymising a person clears the reason.

## Sources

- NICE guideline CG103, Delirium: prevention, diagnosis and management in hospital and long-term care: check people at risk on admission,
  including everyone 65 or over, and have a trained professional carry out a clinical assessment when there are signs of delirium.
- The 4AT user guide (www.the4at.com, version 1.2): the four items, their scores, the meaning of the total, and the rule for untestable items.
  4AT (c) 2011-2014 Alasdair MacLullich, Tracy Ryan and Helen Cash, CC BY 4.0. Adapted here; the published validation of the official 4AT should
  not be assumed to apply to this form.

## Not in this version

- No delirium care plan or prevention bundle, no CAM or other tools, no reminder to screen again when a change is noticed, no link from the
  falls assessment's delirium part to the screen, and no screen for children.

Tests: `tests/test_v160.py` (7). Run alone, and with `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. All 70 deliberate breaks of
the new code are caught. Not yet run on PostgreSQL or in a browser.
