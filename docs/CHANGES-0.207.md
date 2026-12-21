# Dental OS 0.207: when a ward was out of use, and why

0.206 dated the times a bed is out of use. A whole ward taken out of use, for a deep clean or for lack of staff, still counted as out on every past day. This step keeps those times too, the same way.

## What it does

- Taking a ward out of use (Wards, Set up) now asks why, from the same list as a bed (repair or maintenance, deep cleaning, infection control, not enough staff, another reason). The time is kept to the minute, and putting the ward back closes it (never before it began). The set-up page shows since when and why.
- Somebody still in a bed on the ward is still refused first, as before.
- The bed occupancy report counts a ward's beds as out only at the midnights the ward was out. A ward taken out before 0.207, with no time kept, still counts as out on every past day. A bed out inside a ward that is out counts once.
- Ward data, not patient data. The audit trail still says `ward.active` with on or off.

## Database

- `ward_closures`: one row per time out of use; the reason from the list; a time put back never before the time taken out; one open time per ward.

## Tests

`tests.test_v207` (5 tests).

What was run: see the pull request.
