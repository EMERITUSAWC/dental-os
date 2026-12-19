# Changes in 0.128: TB contact tracing

Finding and protecting the people who live with a person with TB is part of every TB programme. This version adds household contacts to the TB
cases of 0.126.

## What a clinic can do

- **Add a household contact** to a case: a name and an age in years, and optionally a link to the contact's own record here.
- **Record the screening**: no signs of TB; signs of TB, referred for assessment; or active TB found.
- **Record TB preventive treatment** for a contact with no signs of TB: started, then completed. Declined, not possible (contraindicated) and not
  given can be recorded for anyone screened.
- **See what each contact still needs**: to screen; preventive treatment due (a child under 5 with no signs and nothing recorded); or watch closely
  until a date a year after the screening (a child under 5 who could not take preventive treatment).
- **See the counts** on the case (contacts, screened, under 5, under 5 on preventive treatment) and, on the TB treatment register, how many contacts
  of each case still need screening or preventive treatment.
- Strike out a wrong contact with a reason, kept.

## Rules the code keeps

- Preventive treatment only after screening, only started or completed for a contact with no signs, and only from started to completed after that.
  The database itself refuses the same combinations.
- No dates in the future, and no preventive treatment date before the screening.
- Contact names are other people's details. Anonymising the person with TB clears the names of their contacts; anonymising a person who is a
  contact clears that contact too. The activity log says only under 5 or 5 and over, the screening result and the preventive treatment code.
- A record merge moves the link of a contact to the record that is kept.

## Not in this version

- No preventive treatment regimens, no contacts outside the household, no reminder for a contact to come in, and no contact made into a patient
  record from this page.

Source read on 19 December 2026: MSF Tuberculosis guideline, 16.5, latent TB infection in household contacts
(https://medicalguidelines.msf.org/en/viewport/TUB/english/16-5-latent-tuberculosis-infection-in-household-contacts-20322896.html): a household
contact "has shared the same enclosed living space as the index case"; children under 5 "should receive LTBI treatment, regardless of their HIV and
BCG vaccination status" once active TB is excluded; older children, adolescents and adults "may receive" it; a child under 5 who cannot take it
should be monitored closely for one year.

Tests: `tests/test_v128.py` (9). Of 32 deliberate breaks of the new code, all 32 are caught.
