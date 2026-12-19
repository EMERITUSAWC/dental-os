# Changes in 0.116: the delivery and birth record

Antenatal care (0.115) ended a pregnancy with only an outcome. This version records the delivery itself and each baby born.

## What a clinic can do

- **Record the delivery** (clinical staff), from the person's Pregnancy page once the pregnancy is 20 weeks or more: the time of birth, how the
  baby was born (vaginal, vacuum, forceps, vaginal breech, planned or emergency caesarean), blood loss in ml, the state of the perineum, the
  attendant and a note. The gestation at birth is worked out from the expected date of delivery.
- **Record each baby** (up to six; the page offers three): sex, born alive or stillborn, weight in grams, the Apgar scores at one and five minutes
  for a baby born alive, and whether the baby needed help to breathe.
- **End the pregnancy with it.** Recording the delivery ends the pregnancy on the day of birth: a live birth when any baby was born alive, otherwise a
  stillbirth. A loss before 20 weeks is still ended as a miscarriage, as before.
- **See marks for a clinician:** blood loss of 500 ml or more, a baby under 2500 g, a five-minute Apgar score below 7, and a stillbirth.
- **See the births report** (linked from Antenatal care) for any dates: deliveries, babies, born alive and stillborn, caesareans and their share,
  blood loss of 500 ml or more, low birth weight and a five-minute Apgar below 7, with shares, and a row per way of birth.

## Rules the code keeps

- One delivery per pregnancy, for a pregnancy going on. Nothing is stored when any part is refused, the babies included.
- A caesarean leaves the perineum intact. A stillborn baby has no Apgar score; a baby born alive has both.
- The database itself refuses a second delivery for a pregnancy, a baby number used twice, Apgar scores that do not match the outcome, and a torn
  perineum on a caesarean.
- The activity log says the way of birth and the number of babies (for example `vaginal:2`), never weights, scores, times or notes.
- Both tables are in the mother's record copy and move with a record merge. Anonymising clears the delivery note.

## Not in this version

- No partograph or labour timings, no third stage details, no medicines given at birth.
- A baby is not made into a patient record of its own yet.
- No birth notification or certificate for the registry.

Sources read on 19 December 2026: WHO, postpartum haemorrhage "commonly defined as a blood loss of 500 ml or more within 24 hours after birth"
(https://www.who.int/teams/sexual-and-reproductive-health-and-research-(srh)/areas-of-work/maternal-and-perinatal-health/postpartum-haemorrhage-definition);
WHO, low birth weight is "weight at birth of < 2500 grams" (https://who.int/data/nutrition/nlis/info/low-birth-weight); MSD Manual, "A total score of
7-10 at 5 minutes is considered normal" (https://www.msdmanuals.com/professional/multimedia/table/apgar-score).

Tests: `tests/test_v116.py`.
