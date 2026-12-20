# Changes in 0.161: cervical cancer screening register

Cervical cancer is one of the most common cancers among women in Ghana, and WHO's plan to eliminate it rests on screening and treating
pre-cancer early. This version adds a cervical screening register: each screen, any triage result, the treatment of a positive screen, and what
is due next for each woman, from WHO's guideline for screening and treatment of cervical pre-cancer lesions (second edition, 2021).

## What changes

- **Cervical screening tab** on each woman's record (clinical staff only; not shown for a man): record a screen (HPV DNA test, VIA or cytology)
  with its result (negative, positive, or suspected cancer for VIA or cytology) and, for a positive HPV DNA test, a triage result; record the
  treatment of a positive screen (thermal ablation, cryotherapy, large loop excision, or referral elsewhere).
- **What is due**, from the date of birth and the screens: the first screen from 30, or from 25 for a woman on the HIV register (0.160); the next
  routine screen after a negative one (HPV DNA in 5 years, or 3 for a woman living with HIV; VIA or cytology in 3); treatment after a positive
  screen, or referral when cancer is suspected; a retest 12 months after treatment; a retest 24 months after a positive HPV DNA test with a
  negative triage (12 months for a woman living with HIV); and nothing more after 50 once the last two screens in a row were negative.
- **Cervical screening board** (`/cervical`, linked from Disease registers): women with something due now, treatment and referral first, then the
  longest overdue, with how many women of 30 to 49 were screened in the last five years; and screens over any dates by test and result, how many
  needed treatment, how many were treated and how many on the day of the screen.

## Rules the code keeps

- One screen a day per woman; no date in the future or before the date of birth. A triage result goes only with a positive HPV DNA test, and an
  HPV DNA test cannot show suspected cancer.
- Treatment only for a positive screen without a negative triage, once, not before the screen. Struck-out screens count for nothing.
- Striking out a screen needs a dentist or a manager. Merging two records with a screen on the same day is refused.
- The activity log says what happened and the test or treatment picked, never a result.

## Sources

- WHO, WHO guideline for screening and treatment of cervical pre-cancer lesions for cervical cancer prevention, second edition, 2021 (and WHO's
  news release of 6 July 2021): HPV DNA testing from 30, every 5 to 10 years; for women living with HIV from 25, every 3 to 5 years; every 3 years
  where VIA or cytology is the primary test; after 50, stop after two consecutive negative screens; retest at 12 months after treatment; retest
  at 24 months after a positive HPV test with a negative triage.

## Not in this version

- WHO gives a shorter retest after a negative triage for women living with HIV without a figure in the parts read; the register uses 12 months.
- No HPV vaccination record (the immunisation register can hold it), no self-sampling kit tracking, no colposcopy or histology results, and no
  invitation messages to women who are due.
- The intervals use the shorter end of WHO's ranges; a national programme may set its own.

Tests: `tests/test_v161.py` (13). Of 53 deliberate breaks of the new code, 51 are caught; the two that got through removed checks that could never fail (a negative screen has no triage or treatment), and those checks are now gone.
