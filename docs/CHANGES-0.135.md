# Changes in 0.135: charge what is clear

Finished visits, theatre cases and bed stays wait on the Not yet charged page until someone opens each person and charges it. Most of them have
one obvious answer. This version adds one button that does those, and lists the rest with the reason, so a manager only has to look at the ones
that need a decision.

## What a clinic can do

- **Check the list first** (managers). On the Not yet charged page, the Charge what is clear form with Charge for real left unticked shows what
  would be charged and what would be left, and saves nothing. The page says "Preview: nothing has been charged".
- **Charge for real.** Tick Charge for real and run it again. The same items are charged, and the page says what was charged and what was left.
- **Choose how many.** "Most to charge of each kind" (default 200, from 1 to 1000) limits visits, theatre cases and bed stays separately. Oldest
  first. If more are waiting the page says so, and running it again carries on.

## What counts as clear

- **A visit or a theatre case** is clear when the clinic's diagnosis rules point to exactly one tariff group for the person. It is charged with
  that group and the diagnosis the rule matched. A group that was only suggested because it was used before does not count.
- **Not clear** when no rule points to a group ("No diagnosis rule points to a group for this one.") or more than one does ("More than one group
  fits. Choose one on the person's page."). These stay on the list for a person to choose.
- **A bed stay** is charged when its ward has a daily rate. A ward with no rate is left with the existing reason.
- A charge that is refused for another reason (for example the period is locked, or no price applies) is left with that reason.

## Rules the code keeps

- Each item is charged on its own savepoint. If one is refused, only that one is undone and the rest carry on. Nothing half-written stays.
- Without Charge for real the whole run is rolled back, so a preview changes nothing, not even the audit trail.
- Only managers can run it (others get 403). It works on the clinic's own items only.
- A bad limit (0, below 0, above 1000, not a whole number) is refused in the service. On the page a bad limit falls back to 200.
- The audit trail says `hospital.charge_clear` with the counts, for example "2 charged, 1 left". The charges themselves audit as they always did.
- No new table, so no privacy entry. The test data uses made-up names only.

## What it does not do

- It never picks between groups, and never guesses a diagnosis.
- It does not charge medicines, emergency visits' extras or anything outside visits, theatre cases and bed stays.
- A stay is charged as it is in 0.132, at the rate in force, not split at a change of rate.
- The diagnosis rules are the clinic's own and are not clinician-reviewed here.

## What was checked

- Tests: 39 in `tests/test_v135.py`, written first and watched fail.
- The whole suite was run once, on the top of the stack (0.135, which holds 0.130 to 0.135 on top of main at 0.115). SQLite: 113 modules, 2,951 tests, all passed. PostgreSQL 16: 113 modules, 2,951 tests, all passed except `tests.test_v14` (the case-blind user names need ICU, which this PostgreSQL build does not have; the known expected failure).
- Break tests: the new code was broken on purpose in 40 places (what counts as clear, the limit, the savepoints, the preview rollback, the audit line, the page route and its access, the form, the result card). 14 got past the first tests. Three of those were my script breaking the wrong block, and were caught once aimed right. The other 11 were real gaps and each was closed by a new or stronger test: an exact rule beating a category rule, a true or false as a limit, every stay charged in one run, an unexpected failure undoing the whole run, a limit counting theatre cases, the messages after a real run and after a preview, the tick box, the "more are waiting" line, the hint, the name in the left list, and the page route guard. That last one also needed a small code change: the page route now draws the page itself and no longer calls the guarded page view. After that all 40 were caught.
- Not checked: the new screens have not been looked at in a real browser. GitHub Actions has never started a job (billing lock), so CI has not run on this.
