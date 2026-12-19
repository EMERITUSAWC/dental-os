# Changes in 0.118: a record of its own for each baby born alive

The delivery and birth record (0.116) kept each baby only as a line under the mother. Immunisations (0.117) need a person with a date of birth. This
version joins them: a baby born alive here gets a patient record of its own in one step.

## What a clinic can do

- **Make the baby's record** (clinical staff, not front desk) from the delivery on the mother's Pregnancy page, for each baby born alive. A first
  and last name can be typed; left empty, the first name is "Baby" and the last name is the mother's. The page then opens the new record.
- The record is born on the day of the delivery, with the sex recorded at birth (left empty when it was not known), the mother's phone, address,
  contact choice and language, and the mother as family head (or the mother's own family head, if she has one). It does not take her consent to
  reminders or offers.
- **See where the baby came from:** the baby's Immunisations page says when the baby was born here, at how many weeks and what weight, and links to
  the mother's pregnancy page. The delivery shows a link to each baby's record.
- With a schedule set up (0.117), the baby's doses are due from the day of birth.

## Rules the code keeps

- One record per baby, for a baby born alive only. The database itself refuses two births pointing at one record.
- Nothing is made when the mother's record has been anonymised.
- A record merge keeps the link from the birth to the baby's record, and refuses to merge the records of two babies born here.
- The activity log says `maternity.baby_record` and the birth, never a name.

## Not in this version

- No newborn examination or feeding record, and no birth notification or certificate for the registry.
- The default first name "Baby" is stored in English whatever the clinic's language.

Tests: `tests/test_v118.py`.
