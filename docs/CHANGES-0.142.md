# Changes in 0.142: the death register

A hospital has to certify every death, report deaths to the national system, and review every maternal and newborn death. Until now Dental OS had
"died" as an outcome in a few places (a visit, the TB register, the surgery list) but no record of the death itself.

## What a clinic can do

- **Record a death** on the person's new Death tab, laid out as the WHO international form of medical certificate of cause of death:
  - the time of death and where it happened (this facility, another facility, home, somewhere else);
  - Part 1, the chain of events from the immediate cause on line a down to the underlying cause on the lowest line filled, each with the time from
    onset to death; Part 2, other significant conditions that contributed;
  - the manner of death, and for an accident, self-harm, assault, legal intervention or war, how and when it happened and the kind of place;
  - surgery in the four weeks before, and whether an autopsy was requested and its findings used;
  - for a woman, whether she was pregnant or had been in the year before, when, and whether the pregnancy contributed;
  - for a baby who died before age one, multiple pregnancy, birth weight, weeks of pregnancy and the mother's age, when known.
- **Print the certificate** from the Death tab.
- **See the death register** for any dates (Disease registers, Death register): counts by manner and place, the underlying causes as written, and the
  deaths marked for review.
- **Strike out a wrong record** with a reason, then record the right one.

## Where the fields come from

The questions and their answers follow WHO's DORIS death certificate exchange format (icd.who.int/docs/doris/en/json-format), which carries the
international form: Part 1 lines with intervals, Part 2, surgery, autopsy, manner of death, place of occurrence of an external cause, the maternal
death questions and the fetal or infant death questions.

## Rules the code keeps

- Only a dentist or a manager can certify a death or strike one out. One standing death per person, also in the database.
- Part 1 is filled from line a with no gaps; a time from onset needs a cause on its line. The time of death cannot be in the future or before the
  date of birth. Surgery must be in the four weeks before the death.
- The pregnancy question is required for women aged 10 to 54 (or with no date of birth). This age band is a clinic choice, not WHO's. If the record
  shows a pregnancy going on or a birth in the 42 days before the death, "not pregnant" is refused.
- Marks for review: a possible maternal death (pregnant at death or within 42 days, the pregnancy not marked as unrelated, and not an external
  cause), a possible late maternal death (43 days to a year), and a death in the first 28 days of life. They are prompts for the maternal and
  perinatal death review, not a coded cause.
- Merging refuses two records that both have a death. Anonymising clears the external cause description and the reason for surgery, which may
  name other people; the causes stay, because the record of a death has to be kept.
- Audit entries say what happened and the manner of death, never a cause.

## Not in this version

- No ICD coding of the causes and no automatic choice of the underlying cause (that is DORIS's own job, by trained coders).
- No stillbirth record (a stillborn baby has no record of their own here), no link to the Births and Deaths Registry, and no report in the
  national DHIMS2 format.
- A death does not yet close the person's open visit, ward stay or appointments; staff close them as now.

Tests: `tests/test_v142.py` (19). All 63 deliberate breaks of the new code are caught.
