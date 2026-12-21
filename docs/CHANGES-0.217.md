# Dental OS 0.217: twelve months of hospital figures

A board or an owner wants to see whether things are getting better, not one month alone. This step lays twelve months side by side.

## What it does

- A new page, Twelve months of hospital figures (`/hospital/year?to=2026-12`), for managers, dentists and assistants, reached from The month's figures. It opens on the twelve months up to this month.
- One row per figure, one column per month, oldest first: bed occupancy, stays begun, deaths in a stay, median length of stay, emergency arrivals, the share finished within four hours, theatre cases done and the share started on time, deliveries and the caesarean share, and the median minutes to a checked lab result and imaging report. Each month's heading opens that month's page. A dash means there was nothing to count.
- Every value is the one the month's own page gives (0.211, 0.216). Nothing is stored and no rule is added. Months before 2000 are left out.
- A spreadsheet of every figure of the twelve months, one figure a row with the month in its own column, so it can be filtered or charted.

## Tests

`tests.test_v217` (4 tests): twelve months in order with each month equal to its own figures, blanks, another clinic apart, the start of 2000, bad months, the spreadsheet, and the page with its links and download.

What was run: see the pull request.
