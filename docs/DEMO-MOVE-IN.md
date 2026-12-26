# Demo: moving a hospital in from its old system (10 minutes)

This is a script for showing a hospital how HealthOS brings its records across. Everything in the demo pack is made up: the hospital, the six people, their Ghana Card and NHIS numbers (all start with DEMO), the staff, the readings and the reports. Never use a real patient's record in a demo.

## Before the meeting

1. Make the pack as one file to upload: `python tools/demo_move_in.py --zip demo-hospital.zip`. The same files, one for each kind of record, are in `docs/demo-move-in/`.
2. Use an empty demo clinic, so the counts on screen match this script.
3. Sign in as a manager. If Claims is not in the menu, switch on Insurance under Settings.

## The demo

1. **The worry (1 minute).** Ask what stops them changing system. It is nearly always the records: years of patients, results and people on the wards today. Say: "Let me show you what happens to your records."
2. **Upload (1 minute).** Open Tools, then Move in from another system (`/tools/move-in`). Upload `demo-hospital.zip`. It is a FHIR R4 bulk export, the format hospital systems export to.
3. **The preview (3 minutes).** The preview is the real import, run and then undone, so its numbers are exactly what will happen. Walk through them:
   - 6 people, with their Ghana Card and NHIS numbers kept as numbers, not guessed from names.
   - 3 staff, 2 wards and 5 beds (the Medical Ward with M1 to M3, the Children's Ward with C1 and C2).
   - 5 visits, 2 allergies, 3 diagnoses with ICD-10 codes, 2 current medicines, 3 lab results, 6 sets of vital signs and 2 imaging reports.
   - 1 booked appointment (Akosua Demo-Mensah's follow-up on 5 January 2027 at 9:30), and 1 cancelled one, left out and counted.
   - 1 NHIS cover (Kwabena Demo-Owusu's card, the NHIS paying all of what it covers) and 1 NHIS claim still waiting for payment: his ward stay, 650 claimed and 200 paid so far.
   - One emergency visit is left out on purpose and counted, because it has no triage level from 1 to 5. Point out that nothing is dropped quietly: every row is new, already here, left out with a reason, or listed to check.
4. **Import for real (30 seconds).** Press Import for real. Say that running the same file again adds nothing new.
5. **The ward board (2 minutes).** Open Wards (`/wards`). Yaw Demo-Boakye is in bed M2 on the Medical Ward and Adjoa Demo-Quaye in C1 on the Children's Ward, as they were in the old system. Their bed stays start at the move, so the nights before stay on the old system's bill.
6. **One person's record (2 minutes).** Open Yaw Demo-Boakye: his sulfonamide allergy, his diabetes, his metformin, his glucose result, his blood pressure readings, and the CT head report on his imaging page, marked as from the old system.
7. **Bookings (30 seconds).** Open the appointment book for 5 January 2027. Akosua's follow-up is there at 9:30 with Dr Ama Demo-Physician, so nobody booked before the move is forgotten.
8. **The NHIS claim (1 minute).** Open Claims. Kwabena's claim is there as part paid, with 450 still to come. When the NHIS pays, the money is recorded against this claim, so no claim from before the move is lost. His NHIS card is on his record too, so the next claim can be raised straight away.
9. **Close.** "Your records come with you on day one, and your staff can check every line before anything is kept."

## After the demo

- Set the Children's Ward's kind to paediatric on the ward set-up page. New wards come in as general wards.
- Delete the demo clinic, or keep it only for demos.

## What to say if asked

- **Our system is not FHIR.** CSV and Excel exports work too, with the column matching on the same page.
- **Bills and deposits.** A balances file brings them in: a positive balance is money owed, a negative one is credit held, such as a deposit.
- **Pictures (DICOM).** Not brought in yet. Only the words of imaging reports come across.
