# Changes in 0.115: antenatal care

HealthOS had no maternity record. Antenatal care is one of the busiest services in a Ghanaian hospital or clinic, so this version adds the pregnancy
record and the antenatal contacts.

## What a clinic can do

- **Book a pregnancy** (clinical staff), from the person's new Pregnancy tab: the first day of the last period, or the date of delivery from a scan
  (which is used instead when both are given), the number of pregnancies including this one (gravida), the births before it (para), and risks to
  watch. The expected date of delivery is the last period plus 280 days (Naegele's rule) unless a scan gave it.
- **Record antenatal contacts:** the date, blood pressure (always), and when taken the weight, fundal height, the baby's heart rate and protein in
  the urine, with a note. The gestation (weeks and days) at each contact is worked out from the expected date of delivery.
- **Follow the WHO schedule.** The World Health Organization's 2016 model of eight contacts: by 12 weeks, then at 20, 26, 30, 34, 36, 38 and 40 weeks,
  with a return for delivery at 41 weeks. Each contact has a window, up to 12 weeks for the first and after the previous contact's week up to the end
  of its own week for the others. The page shows each contact as kept, missed (its window closed with none) or to come, and the next one.
- **See marks for a clinician:** blood pressure of 140 over 90 or more, and urine protein of 1+ or more, are marked on the contact and on the list.
- **Strike a wrong contact out** with a reason. It is kept and no longer counts.
- **End a pregnancy** with its outcome (live birth, stillbirth, miscarriage, termination, ectopic pregnancy, other) and date. Earlier pregnancies stay
  on the page with their contacts.
- **See the antenatal list** (linked from Nursing): every pregnancy going on, soonest delivery first, with the gestation, contacts kept and missed,
  the next contact, a mark on the latest reading, and who is past 41 weeks.

## Rules the code keeps

- One pregnancy going on per person. A record marked male cannot have one. Two records that each have one cannot be merged until the wrong one ends.
- A booking that gives a pregnancy of more than 42 weeks, or one that has not started, is refused, and so is a last period in the future.
- A contact cannot be in the future, before the pregnancy started, or more than 45 weeks into it.
- The database itself refuses para at or above gravida, an LMP-based date with no LMP, and an ended pregnancy with no outcome or date.
- The activity log says what happened (the date source, an outcome, a reason, or whether a contact was marked), never readings, dates or notes.
- Both tables are in the person's record copy and move with a record merge. Anonymising clears the risk note and contact notes.
- The marks and the schedule are a record and a prompt. What to do about them is the clinician's decision.

## Not in this version

- No delivery (labour) record, partograph, or baby record.
- No tests in pregnancy (blood group, haemoglobin, HIV, syphilis, malaria) beyond what the lab already does.
- No reminders to the woman before a contact.
- No print of the antenatal card.

Sources read on 15 December 2026: the WHO 2016 ANC model of eight contacts (12, 20, 26, 30, 34, 36, 38 and 40 weeks, return at 41 weeks), as set out
in the MCSP briefer on the WHO recommendations: https://www.mcsprogram.org/wp-content/uploads/2018/03/ANC-OverviewBriefer-A4-1.pdf ; and the WHO
announcement of the guidelines: https://www.who.int/news/item/07-11-2016-new-guidelines-on-antenatal-care-for-a-positive-pregnancy-experience

Tests: `tests/test_v115.py`.
