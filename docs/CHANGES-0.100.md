# Changes in 0.100: readings at register reviews, clinic targets and review reminders

Version 0.99 gave each person a coded problem list and four disease registers with who is due a review. A review was only a date. This
version adds what is measured at a review, lets the clinic set its own targets, and lets the clinic remind people who are due.

The version after 0.99 is 0.100, not 1.0. Calling a release 1.0 is a business decision for Tell, not a step in the code.

## What a clinic can do

- **Record readings with a review** (clinical staff): blood pressure (top and bottom number), HbA1c in mmol/mol on the diabetes
  register, and peak flow in litres a minute on the asthma and COPD registers. Every reading is optional.
- **See the newest readings** on each register: the last blood pressure and its date for everyone, the last HbA1c on the diabetes
  register and the last peak flow on the asthma and COPD registers. Readings belong to the person, so a blood pressure taken at a
  diabetes review also shows on the high blood pressure register.
- **Set targets** (managers) per register: a blood pressure target, and on the diabetes register an HbA1c target. A target is the
  highest reading the clinic counts as on target, so 140/90 means a top number over 140 or a bottom number over 90 is above target.
  The register page marks who is above target and the summary counts them. No targets are built in: until a manager sets one, nobody
  is marked.
- **Add review reminders to the send list** from a register: one message to each person who is due a review and agreed to
  appointment messages. The message says it is time for a regular health review and never names the condition. It goes through the
  same send list as other reminders, is one per person per due date, and is dropped from the list if the person is reviewed before it
  is sent. The wording is a message template the clinic can change, with starters in English, French, Spanish, Portuguese and Arabic.

## Rules the code keeps

- Blood pressure needs both numbers, and the top number must be higher than the bottom one. The database holds both rules too.
- Readings must be whole numbers within wide limits that only catch typing mistakes (blood pressure 50 to 300 over 20 to 200, HbA1c
  15 to 250 mmol/mol, peak flow 30 to 1000 litres a minute). They are not clinical limits.
- Only managers set targets, and an HbA1c target is only accepted on the diabetes register.
- Front desk staff cannot record reviews or add review reminders, as they cannot see the registers.
- The activity log says what happened (`register.targets` with the register, `register.remind` with the register and how many were
  queued), never readings.

## Not in this version

- HbA1c is in mmol/mol only. Clinics that use percent (DCCT) need to convert before typing.
- No targets by age or other conditions, no default targets from a guideline, and no chart of readings over time.
- Readings typed at a review are not yet shared with the Vitals page or with nursing observations.
- The reminder message is a starter wording. Checking that it suits each clinic's patients is for the clinic.

Tests: `tests/test_v100.py`.
