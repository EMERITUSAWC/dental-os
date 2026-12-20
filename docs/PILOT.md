# Pilot pack: running Dental OS in one real clinic

This is for the first supervised pilot at one friendly clinic. It is a plan, not a promise of results. Dental OS has passed its
own tests (1,101 passing on 20 December 2026) but has not yet run in a real clinic. The pilot exists to find out what breaks.

## 1. What the clinic is agreeing to

- Free use for 30 days, with the old system kept running beside it. Nothing is switched off.
- One named person at the clinic (the manager) who types the old system's daily figures for ten working days.
- A short call each week to report what was slow, wrong or missing.
- Real patient data stays on the clinic's own computer. Nothing is sent abroad unless the manager switches a service on.
- Either side can stop at any time. The clinic can export all its data as spreadsheets whenever it likes (Tools, Export).

## 2. Before the first visit (about 1 hour)

1. Install on a spare computer or a small mini PC: follow `deploy/README.md`. Run `deploy/dos doctor` and clear what it lists.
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
- Import the patient list from CSV (Tools, Import). Imported patients never start with permission to message them.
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
4. No patient saw another patient's data, and no clinic could see another clinic's.
5. The manager would pay for it, and says what price.

If any of these fail, the pilot did its job: it found the next thing to fix. Do not count a partial pass as a pass.

## 6. What the clinic should be told plainly

- This is early software, tested by its builder, not yet reviewed by an independent security firm.
- The French wording has not been checked by a native speaker.
- The privacy periods and wording are starting points. A Ghanaian lawyer must confirm them against the Data Protection Act before the clinic relies on them.
- The helper (suggested replies, who may not come) uses fixed pattern rules, not an outside AI service. It suggests and a person decides.
- Procedure codes are Dental OS's own short codes, not licensed code sets.

## 7. Before a second clinic

- Make this repository private. It is public today and holds the full source.
- Get a lawyer's view on data protection and on the clinic agreement.
- Get an independent security review (see `docs/SECURITY.md` for the evidence pack to hand over).
- Fix whatever the first clinic found.

## 8. One-page pitch (for the first clinic owner)

Dental OS is a dental practice system built for clinics in Ghana and West Africa that keeps working when the internet drops.
It runs on a small computer in your clinic, so the diary, patient records, charts and billing carry on during an outage, and
locked copies leave the building every night. It handles bookings, WhatsApp reminders (a person presses send), treatment plans,
payments by cash, mobile money and card, insurance claims and daily figures for the manager. We would like to run it beside your
current system for 30 days, free, and learn from your team what to fix before any other clinic sees it.
