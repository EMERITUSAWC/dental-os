# Dental OS 0.172: repeat prescriptions

Pharmacy had no repeats. A person on a long-term medicine needed a new prescription written every month. This step adds repeat prescriptions, laid out like NHS England's electronic repeat dispensing (eRD).

## What it does

- A dentist or a manager opens a written prescription and authorises it as a repeat: the number of issues (2 to 13, this prescription being issue 1) and the days between issues (7 to 91, 28 by default). A repeat covers at most a year (issues times days, 366 at most). NHS England: a batch covers "up to 12 months", at most 13 issues, usually 28 days apart.
- A prescription with a controlled medicine cannot be repeated. NHS England says eRD "should not be used" for controlled drugs.
- Before each later issue a clinician asks the person two questions and ticks both: they still take each medicine as written, and there is no reason not to supply it. Without both ticks no issue is made, and the page says to put the repeat on hold for the prescriber instead. NHS England: dispensers "must ask patients if they require all items on their prescription before each issue" and check the medicines are "still safe and appropriate"; Community Pharmacy England asks teams to identify concerns that need referral back to the prescriber.
- Medicines the person does not need this time can be left out of that issue. The count left out is kept on the issue.
- Each medicine is checked again against the person's allergies and medicines (the same checks as writing a prescription). A stop warning means no issue is made. A medicine that has left the clinic's list, or has become controlled, also stops the issue.
- An issue is due one interval after the one before. It can be made from seven days before its due day (the Spine sends the next issue to the pharmacy seven days ahead), and earlier only with a reason, such as a holiday.
- Each issue is a new prescription, copied from the authorising one, so printing, the pharmacy check code, dispensing, stock and charges work as for any prescription, and the rule of one live dispense per item still holds.
- A clinician can put a repeat on hold with what the prescriber needs to look at. Only a dentist or a manager can take it off hold or cancel the rest of it, with a reason.
- Cancelling the authorising prescription cancels the rest of the repeat. Cancelling one issue's prescription does not.
- No repeat is authorised, and no issue is made, for a person with a standing death record or an archived record.
- After the last issue the repeat is finished, and the pages say the person needs a new prescription.
- Pages: Repeats due (`/repeats`, linked from Pharmacy), a person's repeats (`/patients/<id>/repeats`, linked from Prescriptions), one repeat with its issues (`/repeats/<id>`), and the authorise page (`/prescriptions/<id>/repeat`, a Repeat link beside each prescription).
- The audit trail says `repeat.authorise`, `repeat.issue`, `repeat.hold`, `repeat.resume` and `repeat.cancel` with numbers only, never the words typed.

## A fault fixed on the way

`rx_patient.html` (since 0.58) read `x.items`, which in Jinja is the dictionary's own `items` method, not the list of medicines. So a person's Prescriptions page failed with a server error as soon as they had one prescription. No test opened that page with a prescription on it. It now reads `x['items']`, and `tests.test_v172` opens it with one.

## Database

- `repeat_series`: one per authorising prescription (`UNIQUE (clinic_id, prescription_id)`); issues 2 to 13; interval 7 to 91; issues times interval at most 366; status active, on hold, finished or cancelled; a hold reason exactly when on hold; an end reason when cancelled.
- `repeat_issues`: one row per issue (`UNIQUE (series_id, issue_no)`), and each issue's prescription belongs to one repeat only (`UNIQUE (prescription_id)`); both questions must be 1.
- Privacy: `repeat_series` is in `DIRECT`, `repeat_issues` is its child. Merging two records moves the repeat with the person. Anonymising the person replaces the hold reason, the cancel reason and any early reason with `[removed]`.

## Not built

- No link to a national prescription service: there is no Spine, nomination or electronic claim here.
- Leaving a medicine out applies to that issue only. In eRD a pharmacy can mark an item "Not dispensed" so that it is cancelled from later issues; here the prescriber cancels the repeat and writes a new one.
- The prescriber cannot set a different interval per medicine, or specific dates.
- Two issues cannot be made together; each needs its own step.

## Sources

- NHS England, Electronic repeat dispensing (eRD): https://england.nhs.uk/long-read/electronic-repeat-dispensing-erd
- Community Pharmacy England, Repeat Dispensing and eRD: https://cpe.org.uk/services-commissioning/essential-services/repeat-dispensing/

## Tests

`tests.test_v172` (17 tests). Run on SQLite with the nearby modules (`test_v09`, `test_v17`, `test_v83`, `test_v88`, `test_v106`, `test_v144`): 314 tests OK. The same modules on PostgreSQL 16: 314 tests OK.

76 deliberate breaks of the new code were tried. The first round caught 66; tests were added for the rest (who made issue 1, the ended message, a held repeat that is not ready, the due day, the first question on the page, the hold button, each unique rule on issues, a held repeat ended by cancelling its prescription), and on the second round 75 of 76 are caught. The one left copies the item's controlled mark as 0, which changes nothing: a repeat cannot hold a controlled item, and an issue is refused if its medicine has become controlled.
