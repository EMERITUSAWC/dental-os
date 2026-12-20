# Changes in 0.143: bleeding after birth, caught early and treated as a bundle

Postpartum haemorrhage is the commonest direct cause of maternal death worldwide. In 2023 the E-MOTIVE trial showed that measuring blood loss with
a calibrated drape and giving a bundle of treatments together, as soon as a threshold is reached, cut severe bleeding, surgery for bleeding and
death from bleeding by more than half. On 5 October 2025 WHO, FIGO and ICM made that the standard in their consolidated guidelines.

## What changes

- **Blood loss after birth**, linked from each delivery: readings of the total loss so far, each with how it was measured (calibrated drape,
  weighed pads and swabs, or a visual estimate) and whether an observation was abnormal.
- **A haemorrhage record opens by itself** at the first reading of 500 mL or more, or 300 mL or more with an abnormal observation. A clinician can
  open one earlier on judgement.
- **The MOTIVE bundle**: the time each part was given (massage of the uterus, an oxytocic drug, tranexamic acid, intravenous fluids,
  examination of the vagina and genital tract, and escalation of care), with the minutes from recognition. The record closes with the outcome and
  the final measured loss; 1000 mL or more is marked severe.
- **Bleeding after birth** (`/antenatal/pph`, linked from the maternity board): open records with the core parts not yet given and the minutes
  since recognition, and for any dates the births, how many were measured with a drape, haemorrhages by trigger, how many got all five core
  parts, the median minutes to tranexamic acid and the severe ones.

## Rules the code keeps

- Readings are taken from the birth to 24 hours after it. A time cannot be in the future, before the birth, or before recognition.
- One standing haemorrhage record per birth; a second trigger while one stands opens nothing new.
- Each part of the bundle is recorded once. A closed record takes no more parts.
- The final loss cannot be less than a loss already measured (struck readings aside).
- Striking out a record or a reading needs a dentist or a manager. Front desk staff cannot record anything here.
- The guidelines set no minute target for the bundle, so none is enforced; the minutes are shown so that teams can see their own times.

## Sources

- WHO, FIGO and ICM, Consolidated guidelines for the prevention, diagnosis and treatment of postpartum haemorrhage, 5 October 2025 (WHO news
  release): act when blood loss reaches 300 mL with abnormal vital signs; use calibrated drapes; the MOTIVE bundle.
- Gallos and others, Randomized trial of early detection and treatment of postpartum hemorrhage, New England Journal of Medicine 2023 (E-MOTIVE):
  triggers of 500 mL, 300 mL with one abnormal observation, or clinical judgement; severe as 1000 mL or more.

## Not in this version

- The abnormal observation is ticked by the midwife; it is not read from the maternity early warning score (0.134) yet.
- No drug doses or stock: the oxytocic and tranexamic acid given are recorded on the prescription as before.
- After a caesarean the same readings work, but this version does not separate the two in the report.

Tests: `tests/test_v143.py` (10). All 53 deliberate breaks of the new code are caught (eleven only after tests were added, among them the abnormal mark kept, a final loss equal to the largest reading, struck records left out of the board and the report, a birth measured only by eye, and the counts of complete bundles and open records).
