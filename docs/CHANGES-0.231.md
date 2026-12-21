# Dental OS 0.231: Ghana Card, NHIS and other numbers on a person

Until now a person's record had no place for a Ghana Card number or an NHIS membership number, except the member number on an insurance cover. A hospital registers people by these numbers, and the import plan (`docs/IMPORT-HEALTHOS-PLAN.md`) asks that a number already here decides who a person is.

## What it does

- On a person's page, any member of staff can add a Ghana Card number, an NHIS membership number, a passport number or another number, and remove one. A number is kept in capitals with single spaces: 3 to 40 letters and digits, with spaces, dashes and slashes kept.
- A number belongs to one person in the clinic. Adding a number that is on another person's record is refused, with a pointer to the merge tool if they are the same person. A person has at most one Ghana Card, NHIS and passport number; "other" numbers can repeat.
- The patient search finds a person by any of their numbers, typed in capitals or not.
- Anonymising a record removes its numbers.
- The move-in tool reads Ghana Card and NHIS columns (and, from a FHIR export, an identifier whose system or type names the NIA, Ghana, the NHIS or the NHIA). A number already here decides who the person is: the same name links to that record; a different name is not brought in and is listed as a line to check. A number that cannot be read, or would clash, is left off the person.
- The activity log says `identifier.add` or `identifier.remove` with the kind of number, never the number.

## Not checked

- The format of a Ghana Card number is not checked. The National Identification Authority's FAQ page and the Ghana Revenue Authority's notice on the Ghana Card PIN (both read on 21 December 2026) do not set out the format, so no rule is built in.
- The NHIS member number on an insurance cover (since 0.8) is not joined to the NHIS number on the person.

## Tests

`tests.test_v231` (8 tests): how a number is kept, adding and removing with every refusal, the database's one-owner rule, search, anonymising, the move-in tool with CSV columns, a FHIR identifier, and the person's page.

What was run: see the pull request.
