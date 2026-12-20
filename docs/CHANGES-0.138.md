# Changes in 0.138: four-hour breaches in the emergency department

**Folded in at the merge (20 December 2026).** This step was first built as 0.131 on its own branch. Main already had another build's 0.130, which gives a reason for a stay over four hours from a fixed list, kept in `ed_milestones`, and counts the reasons in the waiting time report. Two ways to record the same reason would confuse staff, so at the merge this step's reason (the `breach_reason` column on `ed_episodes`, `set_breach` and its form) was taken out and 0.130's is used. The board mark for anyone over four hours, waiting or seen, and its count, are in both and stay. `tests.test_v138` now tests only the board mark. The text below is the step as first built.

The waiting time report (0.86) already gave the share of stays within four hours. Managers also need to know who is over four hours now, and why
past stays went over, so they can fix the cause. This version adds both.

## What a clinic can do

- **See who is over four hours** on the emergency board: each person in the department for more than four hours is marked, waiting or seen, and
  the board counts them.
- **Record why a stay went past four hours**, on the board or on the person's emergency page, from the clinic's list: waiting for a bed, for a
  specialist, for test results, for transport or a transfer, kept for a clinical reason, or other. The reason can be changed.
- **See the reasons in the waiting time report**: finished stays over four hours, by reason, and how many have no reason recorded yet.

## Rules the code keeps

- A reason is only for an emergency visit that has gone past four hours: to its end once finished, or to now while the person is here. A visit
  that is not an emergency visit, or not going on or finished, is refused.
- The activity log says a reason was recorded and its code.
- The reasons are this clinic's own list, for its own reviews. They are not a national list.

## Not in this version

- No clock that pauses, no senior review or bed request time, and no target other than four hours.

Tests: `tests/test_v138.py` (7). Of 13 deliberate breaks of the new code, 12 are caught; the one that gets through drops the check that a visit is finished before its end time is used, and an emergency visit that has arrived can only be going on or finished.
