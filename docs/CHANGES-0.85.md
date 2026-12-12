# Changes in 0.85: imaging orders and reports

Dental OS already took, stored and showed pictures: images on the record, DICOM viewing, the imaging bridge on the X-ray computer, the picture quality
check, the AI second look and comparing pictures over time. It had no way to order an exam, charge for it or write and check a report on it. Now a
clinic can keep a list of imaging exams, order one for a person, record that it was done, and have the report written and checked. This is the sixth
step from a dental clinic towards a hospital, and it follows the same path as lab orders in 0.84.

## What a clinic can do

- **Keep a list of exams** (managers only), on the new Imaging exam set-up page: a short code, a name, the type (X-ray, panoramic, cone beam CT, CT,
  MRI, ultrasound, other), a price, and whether the exam is in use. A price of 0 means "no charge".
- **Order an exam for a person** (clinical staff), from the person's new Imaging orders tab, as routine or urgent, with an optional reason. The same exam
  cannot wait twice for the same person.
- **Record that the exam is done.** The price is copied onto the order. When it is above 0 it becomes finished work called "Imaging exam" on the person's
  account, so it appears in their balance and statement and can go on an invoice. A picture already uploaded for that person can be linked.
- **Write the report** as findings and an impression.
- **Check the report.** A different person from the one who wrote it must check it. Then it is final.
- **Correct a report** (managers only, with a reason). The old findings and impression, the new ones and the reason are kept as a row, every time.
- **Cancel an exam that has no report.** Anyone clinical can cancel before it is done. After it, only a manager, with a reason, and the charge is voided.
- **See the worklist**, on the new Imaging orders page: everything waiting to be done, reported or checked, urgent first and then oldest. It can be cut
  down to one type of exam.

## Rules the code keeps

- Order of steps: ordered, performed, reported, verified. A step cannot be skipped or done twice. An exam with a report cannot be cancelled, only corrected.
- The person who wrote a report cannot check it, even if they are a manager. The person who did the exam may check a report someone else wrote.
- The price is taken when the exam is done. Later changes to the list never change finished work.
- The charge is dated the day the exam is done. A closed accounting period refuses a priced exam, and a cancel that would have to void a charge dated
  inside it. Nothing is stored when it refuses.
- A linked picture must be the same person's, in the same clinic, not archived, and a picture, photo or document (not a consent form or referral). One
  picture cannot be linked to two live exams. A cancelled exam frees its picture.
- Another clinic's exams, orders, pictures and people are never found. Front desk staff cannot open the pages or use any of the actions.
- The database refuses a bad status, priority, type or negative price, and a second open order for the same person and exam (a unique index on open orders).
- Audit trail: `radiology.exam.save`, `radiology.order`, `radiology.perform`, `radiology.report`, `radiology.verify`, `radiology.correct`,
  `radiology.cancel`. They say what happened, never words typed by anyone. One exception that already existed: voiding a charge writes the standard
  `procedure.void` entry, which keeps the first 80 characters of the typed reason, as it does for every other void.

## Privacy and records

- `imaging_exams` is the clinic's own list and holds nothing about any patient (listed in `privacy.NOT_RECORDS`).
- `imaging_orders` is part of the full copy of a person's record (`privacy.DIRECT`), and `imaging_report_changes` follows it as a child table (`privacy.CHILD`).
- Anonymising a person clears the reason typed for the exam and the reasons typed for corrections, and keeps the report (findings and impression), as for
  other clinical history. A person with an imaging exam not yet reported and checked cannot be anonymised until it is finished or cancelled.

## Not in this version

- One exam per order. No several exams in one order, no protocols or contrast questions, no pregnancy check.
- No reading list by radiologist, no assigning a report to a named reader, no standard wording or templates for reports.
- No critical-finding alert or call-back record. No second opinion or addendum after a report is final, other than a manager's correction.
- The picture is linked by hand when the exam is done. It is not matched automatically to the study that arrives from the X-ray computer or the DICOM
  Study ID, and it cannot be linked later.
- No printed report or copy for the patient yet. Only plain text in the report. Line breaks are kept.
- "Imaging exam" is a procedure code created the first time it is needed (code IMGEXAM, category Imaging, not offered in the dental pick lists).
- Tests: `tests/test_v85.py`.
