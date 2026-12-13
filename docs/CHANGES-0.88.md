# Changes in 0.88: safety checks at dispensing

Prescriptions (existing) are checked against the person's allergies and medicines when a dentist writes them. Pharmacy dispensing (0.83) then
handed the medicine over without looking again. An allergy recorded after the prescription was written, or a new medicine such as warfarin, was
never seen at the moment it mattered most. Now every medicine is checked again when it is handed over. This closes one of the gaps 0.83 listed
("no drug interaction or allergy check at dispensing").

## What a clinic can do

- **See the warnings before dispensing.** The pharmacy queue shows, under each medicine, any "Stop" or "Take care" warning for that person as the
  record stands now, with the source where the check has one.
- **Go ahead past a stop, with a reason.** A dentist or a manager writes why it is right to hand the medicine over. The reason is kept on the
  dispense and shown in "Dispensed lately" with a "Warning overridden" mark.
- **An assistant cannot go past a stop.** The queue tells them to ask a dentist or a manager, and the server refuses it even if the form is sent.
  With no stop, an assistant dispenses as before.

## Rules the code keeps

- The checks are the same ones used when writing a prescription (`prescriptions.checks`): allergy words for the medicine's group, the medicine's
  own name in the allergy, and the two SDCEP interactions (metronidazole or azole antifungals with warfarin, azole antifungals with statins).
  They read active allergy alerts, the medical history's allergies and medicines, blood thinners and pregnancy.
- Only a "Stop" blocks. "Take care" warnings (blood thinners with an anti-inflammatory painkiller, a possible pregnancy) are shown and do not block.
- The controlled-drug note is left out at dispensing, because the queue already marks a controlled medicine and only a manager can dispense one.
- A reason must be at least 3 characters and is cut to 300. With no stop, a reason sent is not stored.
- The number of stops found is stored on the dispense (`safety_stops`) with the reason (`safety_reason`).
- The older rules still come first: the quantity, a cancelled prescription, a second dispense, an unlinked medicine and a controlled medicine are
  checked before the safety check.
- Audit trail: `pharmacy.dispense` now says ", safety warning overridden" when it was. It never carries the reason typed.
- The reason is shown as plain text, never as HTML.

## Privacy and records

- Two new columns on `dispenses`, added to older databases on start-up: `safety_stops` (default 0) and `safety_reason`.
- Anonymising a person clears the reason and keeps the count.

## Not in this version

- The checks still look for plain words. A misspelt or missing allergy will not be caught. They are a safety net, not a replacement for the
  dentist's or pharmacist's judgement or for a licensed drug database.
- No full drug interaction database. Only the two SDCEP interactions already used for prescribing.
- No second-person sign-off for an override, and no report of overrides yet.
- Tests: `tests/test_v88.py`.
