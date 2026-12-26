# Pilot pack: running Dental OS in one real clinic

This is for the first supervised pilot at one friendly clinic. It is a plan, not a promise of results. Dental OS has passed its
own tests (1,384 passing, 9 skipped, on 20 December 2026, on the branch that holds the lab and pharmacy work) but has not yet run in a real clinic. The pilot exists to find out what breaks.

## 1. What the clinic is agreeing to

- Free use for 30 days, with the old system kept running beside it. Nothing is switched off.
- One named person at the clinic (the manager) who types the old system's daily figures for ten working days.
- A short call each week to report what was slow, wrong or missing.
- Real patient data stays on the clinic's own computer. Nothing is sent abroad unless the manager switches a service on.
- Either side can stop at any time. The clinic can export all its data as spreadsheets whenever it likes (Tools, Export).

## 2. Before the first visit (about 1 hour)

1. Install on a spare computer or a small mini PC: follow `deploy/README.md`. Run `deploy/dos doctor` and clear what it lists.
   Speed was timed on 26 December 2026 with one clinic holding 20,000 made-up patients, 100,000 appointments and 200,000 audit rows, pinned to a single processor core: all 335 pages opened in under 0.6 seconds each, slowest `/settings/compliance` at 0.56 s. That is a development machine with made-up data, not a clinic mini PC, so time the clinic's own machine with `python tools/bigclinic.py /tmp/speed.sqlite` before the first day.
2. Create the clinic and the first manager. These commands were run end to end on 20 December 2026:

   ```
   python -m flask create-clinic --name "Clinic name" --country GH
   python -m flask create-user --username manager --name "Manager's name" --role manager --clinic-id 1 --password "a long password"
   python -m flask seed-demo --clinic-id 1        # optional, made-up patients for training only
   ```

   The password may not contain the person's name, and the rules refuse short or common ones.
3. Do not load the demo data on the live clinic. Use a second, separate clinic for training so no made-up patient ever appears on a real day.
4. Set opening hours, dentists, chairs and prices (Settings, Procedures and prices). The starting hours are Monday to Saturday, 8 am to 5 pm.
5. Set `OFFSITE_TARGET` and `OFFSITE_PASSPHRASE` in `/etc/dental-os.env` so nightly copies leave the machine. Keep the passphrase on paper.
6. Turn on two-step login for every manager.

## 3. The first day

- Walk the manager through Today, the Diary, a patient, the tooth chart and billing. The guided tours start by themselves the first time each screen opens.
- Import the patient list from CSV (Tools, Import). Imported patients never start with permission to message them. Family members who share one phone are all imported; a row counts as already on file only when the name matches and either the phone or the birth date does too. The preview shows unreadable rows by line number, and the count it shows is the count that confirming adds.
- Book three real appointments together and take one real payment, with a receipt.

## 4. The ten working days

Each evening the manager types the old system's takings, appointments and new patients under Settings, Ready to go live, Side by side. Dental OS shows its own figures next to them.

Write down, every day, in one line each:

| What to record | Why |
|---|---|
| Any figure that does not match the old system | The most important result of the pilot |
| Any screen that took more than three clicks for a daily job | Speed of daily work |
| Any message, tooth number or word that looked wrong | Local fit |
| Any time the system was slow or stopped | Reliability |
| Anything staff asked for that was missing | What to build next |

## 5. How the pilot is judged

The pilot passes only if all of these are true after ten working days:

1. Takings, appointments and new patients matched the old system on every one of the ten days, or each difference is explained and fixed.
2. Staff did their daily work in Dental OS without going back to the old system.
3. The nightly copy and the monthly restore drill both worked (Settings, Copies).
   The built-in drill counts four tables. `tests/test_restore_full.py` compares every table row by row after a restore. On 26 December 2026 it was run on 20,000 made-up patients: 227 tables and 445,071 rows came back identical, the copy was 15.4 MB, made in about 2 seconds and restored in about 1 second on one core. It also proved that copying the raw database file instead of using the backup call loses recent saves.
   The monthly drill (`flask offsite-drill`) now fails a copy that is missing any table the live system has, not only one short of patients. It does not compare row counts table by table, because a copy is cut before the day's work and fewer rows than live is normal.
   Crash test: `tests/test_crash.py` kills the program with no warning in the middle of taking payments (12 times) and in the middle of confirming a 600-person import (10 times). Every time the database passed its own check, receipt numbers had no gaps, every payment had its audit line, and the import was all 600 people or none. Every payment the desk had been told about was still there. This proves a program crash, not a power cut: the app asks the disk to flush every save (SQLite `synchronous` is FULL), but a cheap disk or USB drive that ignores that request can still lose the last few saves, so use a decent SSD and a small battery backup (UPS).
   Job test: `tests/test_roles_matrix.py` logs in as each of the four jobs and opens every page and posts every form. Nothing failed for any job. Clinical details planted on a patient (conditions, medicines, allergies, signed and draft notes, a tooth note) never showed on any front desk page. The pages and forms the front desk can reach are written down in that file, so a new one forces someone to look at it. Archiving a patient and adding planned treatment (where a mistyped fee reaches the estimate) are for the dentist and manager only; the front desk and assistants are refused, and the buttons are hidden from them. Fees are not hidden from the front desk: it takes payments and prints invoices and statements, so it must see amounts, and it can still read the fee on the treatment plan page. Tell the owner this up front. Only the dentist and manager can set or change a fee on a planned treatment; the desk and assistants are refused. Marking a treatment done or dropping it stays open to clinical staff and the desk, and only the manager can void.
4. No patient saw another patient's data, and no clinic could see another clinic's.
5. The manager would pay for it, and says what price.

If any of these fail, the pilot did its job: it found the next thing to fix. Do not count a partial pass as a pass.

## 6. What the clinic should be told plainly

- This is early software, tested by its builder, not yet reviewed by an independent security firm.
- The French wording has not been checked by a native speaker.
- The privacy periods and wording are starting points. A Ghanaian lawyer must confirm them against the Data Protection Act before the clinic relies on them.
- The helper (suggested replies, who may not come) uses fixed pattern rules, not an outside AI service. It suggests and a person decides.
- Procedure codes are Dental OS's own short codes, not licensed code sets.

### Tested with the internet cut off (26 December 2026)

Run inside a sandbox with no network at all (not even a route out). Result: the internet check reported "no internet" at once
instead of hanging, every page a manager can reach opened without error, and the money-day, role-rule and full-restore tests passed
(28 tests). The app loads no outside scripts, fonts or images, so screens do not wait on the web.

Not tested: a real browser on a real clinic network with the router or Wi-Fi switched off. If the staff screens reach the clinic
computer over Wi-Fi, switching Wi-Fi off cuts them from it too. Use a wired link or a router that stays on. Rehearse this once on
site before the pilot starts.

## 7. Lab, pharmacy and results on the phone (only for a clinic with its own lab or dispensary)

These parts are built on separate, unmerged branches (the newest is `feat/security-pass-2026-12-20`, which holds all of them). Install
that branch for this pilot. None of it has run in a real lab or dispensary, and there is no live link to an analyser: results come
in by typing them or by loading the analyser's CSV file, with a preview before anything is saved.

Set-up (about 2 hours, with the lab lead):

1. Laboratory, Tests: enter the clinic's real test list with units and normal ranges. Have the lab lead check every range.
2. Laboratory, Reagents: enter the lots now in use with their expiry dates. Laboratory, Calibrations: record the last calibration.
3. Laboratory, Quality control: enter each control's target and spread. Results are held until a control has passed that day.
4. Pharmacy: receive each delivery under Pharmacy > Receive stock with the lot number from the box and the expiry date. Mark controlled drugs. Set a reorder level on each stock item; the pharmacy home lists what is running low. If a supplier recalls a lot, a manager opens it under Recalls: the system lists everyone who was given that lot, staff record who was told or brought it back, and the recall closes only when everyone is reached. Controlled drugs: mark the medicine as controlled and link it to a stock item; it then appears under Pharmacy > Controlled drugs with a running balance. Count it with a second person every week and record the check; a count that does not match needs a note and a manager must close it. Destroy stock only through that screen so a witness is recorded; waste or corrections made elsewhere still show in the register marked "Witness missing". The register can be downloaded as a spreadsheet for an inspector. Orders: under Pharmacy > Orders a manager makes an order to a supplier from the low-stock list (or by hand), edits it while it is a draft, and marks it sent once the clinic has really sent it to the supplier by phone, WhatsApp or email; this program sends nothing and pays nothing. When goods arrive, record each line on the order with the lot number and expiry; more than was ordered cannot be recorded, and a medicine needs its lot. A sent order cannot be edited, and an order with anything received cannot be cancelled. Month report: a manager can open Pharmacy > Month report for any month to see, for each medicine, what was there at the start, what came in, what was used, wasted or corrected, and what was left, with the value of waste and of expired stock; it can be printed or downloaded as a spreadsheet. It reads the stock record only, so it is only as good as the stock that was recorded. Dispenses made before lots were recorded show as "lot unknown" and must be checked by hand. A recalled lot blocks dispensing only when it is the next stock to be used; the stock ledger uses the earliest expiry first, so after writing off a recalled lot that is not the earliest, do a stock count. Stock counts: under Pharmacy > Stock counts anyone clinical starts a count, counts each medicine on the shelf and writes the number down; nothing in the stock record moves yet. A manager who did not count a difference applies it, and each difference becomes one correction with a note naming the count. A shortage is taken from the lot that expires first, so if the missing stock was really another lot, correct that lot separately. Controlled drugs are not on this count: use their register.
5. Print specimen labels and scan one with the clinic's own barcode reader before the first real tube.

Run it side by side with the paper process for ten working days. Judge it on these, besides section 5:

| Check | Pass when |
|---|---|
| Every result on paper matches the screen | All of them, or each difference explained |
| A deliberately bad control stops results | The held result cannot be released until the control passes |
| An expired reagent lot is refused | Results are held and the reason is shown |
| A dispensed medicine takes the earliest-expiry batch | Stock counts match a physical count at day 10 |
| A shared result opens on the patient's phone and a withdrawn one stops | Both checked on a real phone |

To get a demo ready in one command, on a separate training clinic (never the live one): `python -m flask seed-demo --clinic-id 2`. It
adds made-up patients, five lab orders in every stage (one critical result waiting for release, one result already shared), control runs
and reagent lots that are in order, two medicines in stock (one to reorder, one expiring soon) and two prescriptions (one dispensed, one
waiting) and one made-up recall left open so the follow-up screen has something on it. If the clinic already has the demo patients, `python -m flask seed-demo-lab --clinic-id 2` adds only the lab and pharmacy part. A clinic
with no address under Settings gets the lab part but no prescriptions, because the address is printed on them.

The demo to show an owner (5 minutes): take a sample with a scanned label, load the analyser file and read the preview, fail a
control to show results held, correct it, release, then open the patient's private link on a phone. Do not call it a certified lab system.

## 8. Before a second clinic

- Make this repository private. It is public today and holds the full source.
- Get a lawyer's view on data protection and on the clinic agreement.
- Get an independent security review (see `docs/SECURITY.md` for the evidence pack and `docs/SECURITY-REVIEW.md` for my own scan notes).
- If the lab runs: a lab professional must confirm the quality-control rules and reference ranges, and the relevant Ghana health regulator's rules on lab results and controlled drugs must be checked by someone qualified.
- Fix whatever the first clinic found.

## 9. One-page pitch (for the first clinic owner)

Dental OS is a dental practice system built for clinics in Ghana and West Africa that keeps working when the internet drops.
It runs on a small computer in your clinic, so the diary, patient records, charts and billing carry on during an outage, and
locked copies leave the building every night. It handles bookings, WhatsApp reminders (a person presses send), treatment plans,
payments by cash, mobile money and card, insurance claims and daily figures for the manager. If you run your own lab or dispensary, it also tracks specimens, quality control, reagent lots and stock by batch, and shows patients their released results on their phone. We would like to run it beside your
current system for 30 days, free, and learn from your team what to fix before any other clinic sees it.
