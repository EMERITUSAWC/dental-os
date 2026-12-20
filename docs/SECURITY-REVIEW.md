# Security review, 20 December 2026

Scanner: Bandit 1.9.4 on `dental_os`, run as `bandit -r dental_os -s B105`. The built-in `seccheck` still reports 0 findings. This is an automated scan plus my own reading. It is not an independent security review.

## Fixed in this pass

| Finding | Where | Fix |
| --- | --- | --- |
| The database password appeared on the `pg_dump` command line, visible to anyone on the server | `flask backup` and the off-site copy | `dbpg.run_pg_dump` moves the password into `PGPASSWORD`. No other code starts `pg_dump` (a test checks this). |
| A web address that was not checked before opening | off-site WebDAV and S3 helper, platform billing helper | Both refuse anything that is not `https://` |
| MD5 used for test schema names, flagged HIGH | test mode only | marked `usedforsecurity=False` |

## Read and left as is

**96 notes, B608 (SQL built from text).** I read every one. In each, the parts joined into the SQL are fixed text or names taken from a list in the code (table names, column names, `AND active = 1`, a run of `?` marks). Every value a person can type goes in as a `?` parameter. The ones that deserved a closer look:

- `reportbuilder.py`: columns, sort and measure must be keys of the dataset list, and filter operators come from a fixed map.
- `fhir.py`: the search operator comes from a map, ids go through `int()`, everything else is a parameter.
- `hqviews.py`: the table comes from `EDIT[kind]` and an unknown kind returns 404.
- `merge.py`, `labs.py`, `team.py`, `edi.py`: column names come from constant tuples or dict keys built in the same function.
- `views.py`, `scheduling.py`, `treatment.py`: the table is chosen from two or three fixed names.

The baseline is 96. If a later scan shows more, read the new ones before accepting them.

**B110 (try, then pass), 2.** A rollback with nothing to undo, and test-server cleanup. Both are meant.

**B105 (hard-coded password), 11, skipped.** All are labels such as "Paid by" or "Username", or a day count. No secrets.

**B406 and B404, 2.** An import line and the one place `pg_dump` is started.

## Not checked

No test against a running server, no check of the web layer for cross-site or access holes beyond the existing tests, no check of the dependencies beyond the earlier pip-audit, no independent review.

## Web-layer access tests (added 20 December 2026, `tests/test_v83.py`)

For the lab, pharmacy and patient-link screens: signed-out visitors are sent to log in on every route; the front desk gets 403 on every route; assistants cannot sign, share, withdraw, correct, set up calibrations, QC targets, reagents or the catalogue; dentists cannot open the manager-only screens; a manager from another clinic gets 404 on every order and result by id and changes nothing; posts without the form token are refused; a patient link shows only its own patient's shared results, drops a withdrawn one, is not cached and is not indexed. I broke the share guard on purpose and the tests failed, then restored it. These are tests on the app as built, not a penetration test.
