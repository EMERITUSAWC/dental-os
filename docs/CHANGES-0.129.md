# Changes in 0.129: the malaria test-and-treat register

Malaria is the biggest reason people come to outpatient clinics in Ghana and much of Africa. Clinics count suspected, tested and positive cases
for the district every month, and check that cases are tested before treatment. This version keeps that register.

## What a clinic can do

- **Record a suspected malaria case** (clinical staff, not front desk) from the person's new Malaria tab: the date (today if left empty), the test
  (rapid diagnostic test, microscopy, or none), the result, how severe (uncomplicated or severe, for a positive or untested case), the treatment
  (an ACT, artesunate injection, artemether injection, rectal artesunate before referral, another antimalarial, or none), whether the person was
  referred, whether pregnant, and a note. The age in whole years on the day is kept from the date of birth.
- **See checks on each case**, as prompts for the clinic's own quality review: an antimalarial without a test; an antimalarial after a negative
  test; a confirmed uncomplicated case without an ACT; a severe case without an injection of artesunate or artemether and without a referral.
- **See the cases of the last 7 days** (Malaria, linked from Disease registers) and **the report** for any dates up to two years: suspected,
  tested (with RDT and microscopy), positive (under 5, pregnant), the share tested, the test positivity rate, severe, referred, and each check.
- Strike out a wrong case with a reason, kept.

## Rules the code keeps

- A test has a result and no test is Not tested; a negative test has no severity; one standing case per person per day. The database itself
  refuses each of these.
- A record merge is refused while both records have a case on the same day. Anonymising clears the note.
- The activity log says a case was recorded and the result code, never a note.

## Not in this version

- No species, parasite count or follow-up test, no stock link for RDT kits and ACTs, no insecticide-treated net or preventive treatment in
  pregnancy (IPTp), and no export for the district (DHIMS2) return.

Sources read on 19 December 2026: WHO Global Malaria Programme, case management ("Prompt malaria diagnosis either by microscopy or rapid
diagnostic tests is recommended by WHO for all patients"; ACT is the best available treatment, particularly for P. falciparum)
(https://www.who.int/teams/global-malaria-programme/case-management); US CDC, malaria case management (WHO recommends confirming all suspected
cases with a diagnostic test before treatment, ACTs for uncomplicated malaria, and parenteral artesunate for severe P. falciparum malaria, with
parenteral artemether preferred over quinine if artesunate is not available; some countries give pre-referral artesunate by suppository or
injection) (https://cdc.gov/malaria/php/public-health-strategy/case-diagnosis-treatment.html).

Tests: `tests/test_v129.py` (14). Of 46 deliberate breaks of the new service, all 46 are caught.
