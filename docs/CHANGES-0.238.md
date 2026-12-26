# Changes in 0.238: HL7 visit messages name the doctor and say how the person left

0.221 made Dental OS tell other systems when a visit begins, when a bed is given or changed and when a visit ends (HL7 ADT A01, A02, A03
and A04). Those messages did not say who was responsible for the person, or how the person left. A lab or a hospital system running beside
Dental OS needs both. This step adds them.

## What a clinic gets

- **The doctor.** Every visit message (A01, A02, A03 and A04) names the doctor on the visit in PV1-7, written the same way as the doctor in an
  appointment message. The name comes from the clinic's own list of doctors. A visit with no doctor leaves the field empty.
- **How the person left.** A discharge (A03) carries how the visit ended in PV1-36, as an HL7 table 0112 code: 01 went home, 02 transferred,
  05 referred on, 07 left against advice, 09 admitted, 20 died. Leaving without being seen and leaving early have no honest code, so they go
  out empty rather than as a wrong one. An emergency visit that is admitted to the wards sends an A03 with 09.
- **JSON addresses** get the doctor's number (`provider_id`) in the visit events. They never get the name. The name is looked up only when an
  HL7 message is written.

## What goes out, and what never does

- Out, new: the doctor's name (from this clinic's own list) and the way the visit ended, as a code.
- Never out, still: the reason for the visit, the place typed on it, its note, the triage level or any clinical words.
- A doctor number that belongs to another clinic is never looked up, so its name never goes out. A doctor who has gone from the list leaves the
  field empty.

## Rules the code keeps

- `hl7v2.adt_visit` takes the doctor's name as `provider` and the way of leaving as `disposition`. A name with HL7 separators or a line break
  adds nothing to the message (the builder escapes it, as for every other field).
- `visitevents.notify` adds `provider_id` to the payload. The payload is read when the message is written, so a doctor added to a visit after
  it began shows on the discharge.
- No new table, no new setting, no new screen, no new French (no page words changed).
- One existing test changed: `tests.test_v221` lists the exact keys of the JSON payload, and `provider_id` is now one of them.

## Why this is 0.238 and not 0.220

A first build of the same job was made as 0.220 (pull request 96) while main moved on to 0.233. Main's 0.221 already sends the three events
and A04, so 0.220 was not merged. Two differences from it were worth keeping, and this step carries them over: the doctor in PV1-7 and the
way of leaving in PV1-36. Its tests were not copied as they were; this step has its own, written first.

## Not in this version

- No A11, A12 or A13 (cancel an admit, a transfer or a discharge) and no A08 for a corrected stay.
- No receiver-specific profile or mapping of the table 0112 codes. A receiver that needs other codes needs a mapping for that site.
- Nothing has been read by a third party's HL7 engine. The messages are read back by our own HL7 reader only.
- The webhook set-up page was not looked at in a real browser (it did not change).
- Nothing here is clinician-reviewed.

## What was checked

- Tests first: `tests.test_v238` was run before any code was written and 8 of its first 14 tests failed because the feature was missing. It now has 21 tests.
- Whole suite on SQLite, on the tree before main's 0.234 to 0.237 were merged in: 221 modules, 4,111 tests, none failed.
- Whole suite on PostgreSQL, same tree: 221 modules, 4,111 tests. The one failing module is `tests.test_v14` (28 tests, 1 failure), the failure `CLAUDE.md` says to expect on a server built without ICU. This server's ICU build was not checked, so that reason is not confirmed here.
- After merging main (0.234 to 0.237, pull request 98) the whole suite was NOT run again. These modules were run again on the merged tree, on SQLite and on PostgreSQL, and all passed: `test_v238`, `test_v221`, `test_v77`, `test_v234`, `test_v235`, `test_v236`, `test_v237`, `test_v76`, `test_v67`. On SQLite only: `test_v03`, `test_v04`, `test_v09`, `test_v66`. These cover the new HL7 code, the two docs and version checks, the label lists and the French and other words.
- Deliberate breaks: 58 changes were made on purpose to the HL7 builder, the outbound renderer, the visit events and the hooks that raise them. 46 were caught by the tests as first written. 11 more were caught after tests were added for the gaps they showed. 1 was not caught and is equivalent (a new open stay is always the latest, so the flag it changes makes no difference).
- One existing test changed: `tests.test_v221`, one key added to the exact list of JSON keys.
- Not checked: messages read by any other HL7 engine, the set-up page in a real browser, GitHub Actions (the account is locked for billing, so CI has never started a job), and nothing is clinician-reviewed.
