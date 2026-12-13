# Changes in 0.96: specialty clinics, referrals and waiting lists

A hospital runs outpatient clinics for one specialty each, such as eye, ear, nose and throat, or antenatal. People are sent to them by
other clinicians and wait for a first appointment. Until now Dental OS could only refer a person out to another practice by letter.
This version adds clinics inside the hospital, the referrals sent to them and their waiting lists.

## What a clinic can do

- **Set up specialty clinics** (managers): a code, a name, one specialty from a fixed list of 14, and two targets in days from referral to
  being seen, one for routine referrals and a shorter or equal one for urgent referrals. A clinic can be taken out of use.
- **Refer a person** (clinical staff) from the person's new Specialty clinics page, with a priority (routine or urgent) and a reason.
- **Accept or decline** (dentists and managers). Accepting can change the priority. Declining takes a reason from a fixed list.
- **Book** an accepted referral: a planned outpatient visit is made for the day and time picked, with a clinician if one is picked. If that
  visit is cancelled or missed, the referral can be booked again; the number of bookings is kept.
- **Record the outcome** once the person came and the visit is finished: follow-up in this clinic, discharged back to the referrer,
  admitted or referred on.
- **Cancel** a referral that is no longer needed, with a reason from a fixed list. A planned visit made for it is cancelled with it.
- **See the waiting lists** for all clinics or one: urgent first, then those waiting longest, with the days waited against the clinic's
  target and a mark on any past it.
- **See the waiting time report** (managers) for up to a year: per clinic, referrals made, urgent ones, people seen, the median days and
  the days within which nine in ten were seen, the share seen within target, declines by reason, cancellations, and how many are waiting
  and past target today.

## Rules the code keeps

- A person has at most one open referral to the same clinic. The database refuses a second one as well.
- The database refuses a booked referral without a visit, a closed one without an outcome and a time seen, an outcome on a referral that
  is not closed, and a declined or cancelled one without a reason.
- An outcome needs a finished visit. A visit that ended with the person leaving before it was finished does not count as seen.
- A referral cannot be cancelled while the person is at the clinic or after they were seen.
- Days are calendar days in the clinic's own time zone, from the day of the referral to the day the person arrived.
- An open referral holds up anonymising, as an open lab test does. Anonymising clears the typed reason.
- The visit made by a booking carries the clinic's name, not the typed reason.
- Audit entries say what happened (`specialty.clinic.save`, `specialty.refer` with the priority, `specialty.accept`, `specialty.decline`
  with the reason code, `specialty.book`, `specialty.outcome` with the outcome, `specialty.cancel` with the reason code) and never carry
  anything typed.

## Not in this version

- No clinic sessions, templates or capacity: a booking is any day and time, and the diary is not checked for clashes.
- No referral letter or attachments, and no electronic referral from outside the hospital.
- The targets are the clinic's own. No national standard is shipped, because they differ by country and payer.
- No letter back to the referrer when the person is discharged.
- Tests: `tests/test_v94.py`.
