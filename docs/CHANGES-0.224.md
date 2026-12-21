# Dental OS 0.224: charging a bed stay over a rate change, as a setting

Since 0.132 a stay is charged wholly at the daily rate in force on the day it ended. A stay that crosses a price rise is then charged the new price for every night. Some hospitals and payers want each night at the price of that night. This was left as a policy choice (item 3 in docs/GAPS-2026-12.md), so it is now a setting.

## What it does

- On Set up wards and beds, a manager can turn on "Charge each night at the rate in force that night". It is off until turned on, so the rule since 0.132 stays the default.
- When it is on, each night is charged at the rate in force on the evening it began: the bed's own rate (0.196), else the ward's. Nights in a row at the same rate are kept together. A stay of no night is still one day at the rate of the day it ended.
- A split charge is still one piece of work on the account, with one line for each rate under it. Voiding any line voids the whole charge, and the stay can be charged again.
- The bed charges page shows how a stay not yet charged would be split, for example "2 at 100.00" and "1 at 150.00".
- "Charge what is clear" reports the whole amount of a split charge.
- If any night has no rate, the stay cannot be charged and the page says the ward has no rate, as before.
- Charges already made never change. The activity log says which rule was chosen.

## Tests

`tests.test_v224` (8 tests): the default rule, the split rule with the lines, the account and voiding, one rate all through, a stay of no night and a bed with its own rate, a night with no rate, the setting, charging what is clear, and the pages.

What was run: see the pull request.
