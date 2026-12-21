# Dental OS 0.206: when a bed was out of use, and why

The bed occupancy report (0.204) could only see whether a bed is in use now. A bed taken out for a repair last week counted as out of use on every past day, so past occupancy came out too high. This step keeps each time a bed is out of use, so the report counts it as out only on the days it was.

## What it does

- Taking a bed out of use (Wards, Set up) now asks why, from a list: repair or maintenance, deep cleaning, infection control, not enough staff, or another reason (the default when none is given). The time is kept to the minute, and putting the bed back in use closes that time (never before it began).
- The set-up page shows, beside a bed out of use, since when and why.
- Taking out a bed already out of use, or putting back one already in use, keeps no second time.
- The bed occupancy report counts a bed as out of use only at the midnights it was out. A bed somebody was in at midnight still counts as available. A bed taken out before 0.206, with no time kept, still counts as out on every past day, as before.
- Bed data, not patient data. The audit trail still says `bed.active` with on or off.

## Database

- `bed_closures`: one row per time out of use; the reason from the list; a time put back that is never before the time taken out; one open time per bed.

## Not built

- Wards taken out of use are still not dated. No planned closures ahead of time, and no report of beds out of use by reason.

## Tests

`tests.test_v206` (7 tests).

What was run: see the pull request.
