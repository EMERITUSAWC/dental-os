# Dental OS 0.222: beds marked clean between patients

Since 0.81 a bed that is let go is free at once. Many hospitals clean a bed between patients and want the bed held until that is done, so nobody is put in a bed that has not been cleaned, and so the board shows which beds are waiting.

## What it does

- On Set up wards and beds, a manager can turn on "A bed that is let go must be marked clean before it is given again". It is off until turned on, so nothing changes for a clinic that does not use it.
- When it is on, a bed is let go in four ways: a person moves to another bed, a bed is released, a visit ends, or an emergency visit ends with the person admitted. Each time, the bed shows as waiting to be cleaned. It is not offered as a free bed, and giving it to someone is refused with a plain message.
- On the ward board, a bed waiting to be cleaned has a "Mark clean" button for clinical staff, and each ward's line counts the beds waiting.
- Each cleaning keeps when the bed was let go and when it was marked clean (never earlier than when it was let go), for a later report on how long beds wait.
- Turning the step off marks every waiting bed clean at that moment, so no bed is left stuck.
- The activity log says the step was turned on or off and that a bed was cleaned. It never carries anything typed.

## Not done yet

- A report of cleaning times per ward.
- Separate cleaning for an infection (a deep clean) with its own time. Taking a bed out of use for infection control (0.206) still covers that.
- Transfer requests between wards (item 4 in docs/GAPS-2026-12.md), planned next.

## Tests

`tests.test_v222` (7 tests): nothing changes when the step is off; each way of letting a bed go; a bed waiting cannot be given or moved into; the board counts; marking clean, who may and the times; the setting and turning it off; and the pages.

What was run: see the pull request.
