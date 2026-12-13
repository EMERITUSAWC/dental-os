# Changes in 0.97: clinic sessions and slots for the specialty clinics

In 0.96 an accepted referral was booked at any day and time typed in, so two people could be booked into the same time and nothing showed
how full a clinic was. This version adds sessions: the times a clinic actually sits, split into slots.

## What a clinic can do

- **Add sessions** (managers) from the new Clinic sessions page: a clinic, the weekdays, a first and last day (up to 92 days at a
  time), a start and end time, a slot length from 5 to 240 minutes and, if wanted, the clinician. A session is split into
  equal slots; a part slot at the end is not given.
- **See the sessions** (clinical staff) for four weeks from any day, for one clinic or all, with each slot and who holds it, and how many
  of its slots are taken.
- **Book a referral into a free slot** from the waiting list or the person's page. The planned outpatient visit is made for that day and
  time, with the session's clinician. Booking at another time, as in 0.96, is still there for a clinic with no sessions.
- **Cancel a session** (managers) with a reason from a fixed list. Its planned visits are cancelled and the referrals in it show
  "Book again".

## Rules the code keeps

- A slot is held by one booked referral. The database refuses a second one in the same slot.
- A slot whose visit was cancelled or missed is free again, and the old booking gives it up when someone else takes it.
- A slot that has already started cannot be booked, and a referral can only be booked into a session of the clinic it was sent to.
- Two open sessions of the same clinic cannot overlap on the same day. If any day asked for would overlap, nothing is added.
- A session with someone already at the clinic or seen cannot be cancelled; the others are then cancelled one by one.
- A person who was seen keeps showing in their slot.
- Audit entries say what happened (`specialty.sessions.add` with the number made, `specialty.session.cancel` with the reason code and the
  number of visits cancelled) and never carry anything typed.

## Not in this version

- No repeating templates that run on by themselves: sessions are added for a stretch of days at a time.
- No overbooking allowance, no slots of different lengths in one session, and no new-patient or follow-up slot types.
- Sessions are not linked to the diary's chairs and appointments, so a clinician's dental diary is not checked for clashes.
- Tests: `tests/test_v97.py`.
