# Changes in 0.123: family planning

Family planning is part of every maternal and child health service and of the monthly return. This version records it.

## What a clinic can do

- **Record a family planning visit** (clinical staff, not front desk) from the person's new Family planning tab: the date (today if left empty),
  whether the client is new to family planning here, continuing or restarting after a gap, the method, the amount given (packs, doses or pieces),
  the date to come back by, and a note. The methods are the combined pill, the progestogen-only pill, the injectable, the implant, the patch, the
  vaginal ring, the copper and hormonal IUD, male and female condoms, emergency contraception, the breastfeeding method (LAM), fertility
  awareness, withdrawal, female sterilisation and vasectomy.
- **Record a method being stopped**, with a reason: side effects, wants a pregnancy, pregnant, switching method, other.
- **See the method in use** and whether the return date has passed.
- **See who is late** (Family planning, linked from Antenatal care): everyone whose return date has passed with no visit since, the longest
  overdue first.
- **See the method mix** on the Mother and child summary (0.122) for the same dates: per method, new clients, clients seen (each person once) and
  stops.
- A wrong visit is struck out with a reason and kept.

## Rules the code keeps

- The return date is the clinician's: no interval is built in, because it depends on the product and the person. It must be after the visit and
  within ten years.
- A stopped method has no supply and no return date, and a reason to stop is only for a method being stopped. The database itself refuses both,
  and any value not on the lists.
- A visit cannot be in the future. Only the person who recorded a visit, a dentist or a manager can strike it out.
- The activity log says a visit or a stop and the method's code, never an amount, a date or a note.
- Visits are in the person's record copy and move with a record merge. Anonymising clears the note.

## Not in this version

- No link to stock: supplies given are not taken from the stock list.
- No eligibility check (such as the WHO medical eligibility criteria) and no reminder message for a return date.

Source read on 19 December 2026: WHO fact sheet "Family planning/contraception methods" (3 July 2025), which names implants, intrauterine devices,
sterilization, pills, injections, patches, vaginal rings, barrier methods like condoms, fertility awareness-based methods and withdrawal
(https://who.int/mediacentre/factsheets/fs351/en/).

Tests: `tests/test_v123.py`.
