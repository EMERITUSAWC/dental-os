# Changes in 0.153: sickle cell register

Sickle cell disease is common in Ghana and across West Africa, and newborn screening is growing. Until now a haemoglobin result had nowhere to
live, and nothing said what a child with sickle cell anaemia was due. This version adds a sickle cell register: test results, follow-up reviews
and what is due, built on the 2014 NHLBI Expert Panel Report as summarised by the American Academy of Family Physicians.

## What changes

- **Sickle cell tab** on each person's record (clinical staff only): record a haemoglobin test (newborn screen, electrophoresis, HPLC or a
  point-of-care test) with its result picked from a fixed list (HbAA, HbAS, HbAC, HbSS, HbSC, HbS beta-zero, HbS beta-plus, another variant) and an
  optional sample reference. The page shows whether the result is confirmed, rests on one test, or the tests disagree.
- **Reviews** for people whose tests show sickle cell disease: penicillin (taking, not taking, stopped), hydroxyurea (taking, offered, declined, not
  offered yet), any transcranial Doppler (TCD) speed in cm a second, and a short note.
- **What is due**, worked out on the day: a second test to confirm a disease result seen once; for HbSS, penicillin until the fifth birthday (with
  the dose, 125 mg twice a day under three and 250 mg from three), a TCD screen in the last year from the second birthday to the sixteenth, and
  hydroxyurea offered from nine months; and a referral to a specialist after a conditional (170 to 199) or elevated (200 or more) TCD result.
- **Sickle cell register** (`/sickle`, linked from Disease registers): everyone with sickle cell disease or tests that disagree, the most due first,
  how many people carry a trait, how many HbSS patients are up to date on each of the three measures, and tests and reviews over any dates.

## Rules the code keeps

- A result is confirmed only when two standing tests on different days agree. Any standing tests that disagree show a conflict and nothing is
  worked out until the wrong one is struck out.
- One test by the same method a day; one review a day; no date in the future or before the date of birth.
- Reviews only for a person whose agreed result is HbSS, HbSC, HbS beta-zero or HbS beta-plus.
- The three HbSS measures apply to HbSS only, as the AAFP summary words them. HbS beta-zero thalassaemia is not treated as sickle cell anaemia here;
  that is for the clinic's specialist to decide.
- Striking out a test or a review needs a dentist or a manager. Merging two records with different standing results is refused.
- Anonymising a person clears sample references and review notes. The activity log says what happened, never a result or a note.

## Sources

- Yawn BP, John-Sowah J. Management of sickle cell disease: recommendations from the 2014 Expert Panel Report. Am Fam Physician.
  2015;92(12):1069-1076: penicillin 125 mg twice daily under three years and 250 mg from three, through at least five years, for HbSS; yearly TCD
  from 2 to at least 16 for sickle cell anaemia, not for HbSC or HbS beta-plus, with conditional 170 to 199 and elevated 200 or more cm a second
  and referral; hydroxyurea for children 9 months and older with sickle cell anaemia.

## Not in this version

- No newborn screening programme workflow (sample cards, lab dispatch, tracing families who were not told).
- No fever or pain-crisis record, no transfusion plan, no vaccines specific to sickle cell (the immunisation register holds those).
- The penicillin and hydroxyurea status comes from the review, not from prescriptions.

Tests: `tests/test_v153.py` (14). Of 59 deliberate breaks of the new code, all 59 are caught.
