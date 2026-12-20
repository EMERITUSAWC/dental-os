# Dental OS 0.203: bed occupancy and length of stay

A hospital director asks two things first: how full are the wards, and how long do people stay. The beds and bed stays were already kept (0.81), but nothing added them up. This step is a report that does, and stores nothing new.

## What it does

- A new page, Bed occupancy (`/wards/occupancy`, linked from the ward board), for a range of up to a year (from the first of the month to today unless another range is given).
- For each ward: the available bed days and occupied bed days, the occupancy (occupied as a share of available), the average beds available and occupied per day, and the bed stays begun in the range (moves included). A row for all wards adds them up.
- Beds are counted the way NHS England counts overnight beds for its KH03 return: a bed is occupied on a day when somebody is in it at midnight at the end of that day. A stay that ends exactly at midnight does not count for that midnight; one that begins exactly at midnight does. A day is counted only once its midnight has passed, so today is never counted, and the page says to which day it counted.
- A bed is available on a day when it and its ward are in use now and the bed was set up on or before that day. A bed somebody was in at midnight always counts as available too, so a ward is never more than full. Day units are left out of the midnight count (KH03 counts day-only beds another way) and named on the page.
- For inpatient stays: how many began in the range (cancelled ones left out), how many ended, how many of those ended with a death, and the length of stay of those that ended, in whole days from the day of arrival to the day of leaving (a stay that ends the day it began is 0 days), as the average and the median.
- The audit trail is not touched, because nothing is changed.

## Not built

- Bed closures are not dated: a bed or ward taken out of use counts as out of use on every past day. No count of day-only beds, no figures by specialty, no bed turnover, no stays that are long by a clinic's own rule, and no chart.

## Tests

`tests.test_v203` (6 tests).

What was run: see the pull request.
