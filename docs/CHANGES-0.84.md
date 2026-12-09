# Changes in 0.84: lab orders and results

Dental OS already received outside lab results over HL7 (0.78) and tracked jobs sent to a dental laboratory. It had no lab of its own. Now a clinic can
run tests itself: keep a list of tests with prices and reference limits, order a test for a person, take the specimen, enter the result, and have a
second person check it. This is the fifth step from a dental clinic towards a hospital.

## What a clinic can do

- **Keep a list of tests** (managers only), on the new Lab test set-up page: a short code, a name, the kind of specimen (blood, urine, stool, swab, saliva,
  other), a unit, optional low and high limits, a price, and whether the test is in use. A price of 0 means "no charge".
- **Order a test for a person** (clinical staff), from the person's new Lab tests tab, as routine or urgent. The same test cannot wait twice for the same person.
- **Take the specimen.** The test's price is copied onto the order. When it is above 0 it becomes finished work called "Laboratory test" on the person's
  account, so it appears in their balance and statement and can go on an invoice.
- **Enter the result.** A test with limits needs a number, and a number below the low limit is flagged Low, above the high limit High, otherwise Normal.
  A test with no limits takes free text and has no flag. The limits and unit in force are copied onto the order.
- **Check the result.** A different person from the one who entered it must check it. Then it is final.
- **Correct a result** (managers only, with a reason). The old value, its flag, the new value and the reason are kept as a row, every time.
- **Cancel a test that has no result.** Anyone clinical can cancel before the specimen is taken. After it, only a manager, with a reason, and the charge is voided.
- **See the worklist**, on the new Lab tests page: everything waiting for a specimen, a result or a check, urgent first and then oldest.

## Rules the code keeps

- Order of steps: ordered, collected, resulted, verified. A step cannot be skipped or done twice. A test with a result cannot be cancelled, only corrected.
- The person who entered a result cannot check it, even if they are a manager.
- The price is taken when the specimen is taken. The limits and unit are taken when the result is entered. Later changes to the list never change finished work or an old flag.
- A correction uses the limits copied onto the order, not today's.
- The charge is dated the day the specimen is taken. A closed accounting period refuses a priced collection, and a cancel that would have to void a charge dated inside it. Nothing is stored when it refuses.
- Another clinic's tests, orders and people are never found. Front desk staff cannot open the pages or use any of the actions.
- The database refuses a bad status, priority, flag, specimen or negative price, and a second open order for the same person and test (a unique index on open orders).
- Audit trail: `lab.test.save`, `lab.order`, `lab.collect`, `lab.result`, `lab.verify`, `lab.correct`, `lab.cancel`. They say what happened, never words typed by anyone.
  One exception that already existed: voiding a charge writes the standard `procedure.void` entry, which keeps the first 80 characters of the typed reason, as it does for every other void.

## Privacy and records

- `lab_tests` is the clinic's own list and holds nothing about any patient (listed in `privacy.NOT_RECORDS`).
- `lab_orders` is part of the full copy of a person's record (`privacy.DIRECT`), and `lab_result_changes` follows it as a child table (`privacy.CHILD`).
- Anonymising a person clears the reasons typed for corrections and keeps the clinical results, as for other clinical history. A person with a lab test not yet
  resulted and checked cannot be anonymised until it is finished or cancelled.

## Not in this version

- One test per order. No panels or profiles, no reflex tests.
- No link to analysers, no barcode or sample labels, no sample receipt step in a separate lab.
- Limits are the same for everyone. No limits by age or sex, and no critical-value alert or call-back record.
- Result entry is one value. No several parts to one result, no attached files, no comments on a result, no printed report or patient copy yet.
- Only a number or free text can be entered. A free-text result on a test with limits is refused.
- Results from outside labs still arrive through the HL7 inbox (Results tab) and are not merged into these orders.
- "Laboratory test" is a procedure code created the first time it is needed (code LABTEST, category Laboratory, not offered in the dental pick lists).
- Tests: `tests/test_v84.py`.
