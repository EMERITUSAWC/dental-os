# Dental OS 0.236: wards and beds from the old system

0.234 puts a person who is still on a ward into the bed of the same name, but only when the ward and bed were already set up here. This step brings the wards and beds in too, from the FHIR export's Location resources or a plain file, so the move does not need every bed typed in first.

## What it does

- A FHIR Location with the physical type "wa" (ward) becomes a ward, and one with "bd" (bed) a bed on its ward. The ward is found by going up the bed's partOf links, so a bed inside a room inside a ward is found. Other locations (sites, buildings, rooms) are counted as not read.
- Wards are read before beds and before visits, so a person still on a ward is put in their bed in the same run, and the preview shows that too.
- A ward already here with the same name (whatever the case) is used, and so is a bed already on it, so nothing is made twice. The kind of a ward already here is not changed. A new ward is a general ward; its kind can be changed on the ward set-up page.
- A location that is inactive or suspended in the old system is left out and counted. A bed with no ward, and a ward name over 60 characters or a bed label over 20 (the limits of the ward set-up page), are listed as lines to check.
- The same columns work as a plain CSV or Excel file named wards, beds or locations, with a ward column and a bed column. A row with a ward and no bed makes the ward only.
- As always, the preview stores nothing and running the same export again adds nothing new.

## Not in this version

- Bed rates, ward kinds, theatres and clinics are not brought in.
- `tests.test_v234` was changed: its second ward now comes only from the visit's own location, so that test still covers a ward that is not set up here.

## Sources

HL7 FHIR R4 Location (status, physicalType, partOf). HL7 terminology, location-physical-type code system (terminology.hl7.org, version 5.5.0, read on 24 December 2026): wa is a ward, bd a bed; si, bu, wi, lvl, ro and the other codes are not wards or beds.

## Tests

`tests.test_v236` (7 tests): the locations read into a table with a bed's ward found through a room, wards and beds made and the person put in their bed in the same run, a ward and bed already here used and the ward's kind kept, another clinic's ward not used, the same export run twice and a preview that keeps nothing, a long name listed, and a plain CSV of wards and beds.

What was run: see the pull request.
