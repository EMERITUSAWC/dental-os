# Changes in 0.113: imaging report templates

Imaging orders (0.85) took a report typed from nothing each time. Most reports of a common exam start from the same wording, so this version lets a
clinic keep that wording as templates.

## What a clinic can do

- **Keep report templates** (managers), on the new Report templates page linked from Imaging exam set-up: for an exam on the clinic's list, a
  name, findings and an impression. A template can be changed or taken out of use. Its exam cannot change.
- **Write a report on its own page,** from the new "Write from a template" link beside a done exam (worklist or the person's page). The page shows
  who it is for and why the exam was asked for, a list of the exam's templates in use, and the findings and impression boxes. Picking a template
  fills the boxes with its wording, and the person writing changes it to fit what was seen. Saving works as before: the report then needs a check
  by someone else.

## Rules the code keeps

- Only managers add or change templates. Names are unique per exam, whatever the case. The limits are the same as a report's: findings up to 2000
  characters and an impression up to 500.
- A template only fills a report on an order for its own exam, and only while it is in use. Another clinic's template is never found.
- The activity log says a template was added or saved, never its wording.
- Templates hold no patient details, so they are not part of a person's record copy.

## Not in this version

- No fields to fill inside a template (such as a tooth number); the wording is plain text.
- No template for the correction of a report.
- No templates shared between clinics.

Tests: `tests/test_v113.py`.
