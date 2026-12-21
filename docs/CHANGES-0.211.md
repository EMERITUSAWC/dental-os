# Dental OS 0.211: the month's hospital figures

A hospital reports its figures once a month, to its board, its owner and often the health authority. Until now somebody had to open five reports and copy the numbers by hand. This step puts them on one printable page.

## What it does

- A new page, The month's figures (`/hospital/month`), for managers, dentists and assistants. It opens on this month, takes any month as `?month=2026-12`, and has links to the month before and after and a Print button.
- It shows, for that month: bed occupancy over the days counted, the stays that began and ended, the deaths and the length of stay (0.204); emergency arrivals, the share seen within the triage target, the share finished within four hours, those who left without being seen and those admitted (0.86); theatre cases booked, done and cancelled, the share started on time and the share over their planned time (0.87); inpatient stays and finished medicines reconciliations, and how many were finished within the clinic's hours (0.203); and lab tests and imaging exams ordered and checked, with the median and 90th centile from order to checked result and how many met the target (0.208, 0.209).
- Every figure is the one its own report gives for the same days. The page stores nothing and adds no rule. Lab and imaging times are kept in UTC, so their month is a UTC month, and the page says so.
- A month before 2000 or in the wrong form is refused with "Give the month as 2026-12."
- The hospital at a glance page links to it.

## Tests

`tests.test_v211` (4 tests): each figure equals its own report for the month, another clinic and the month before are apart, January and December roll over, February in a leap year, bad months refused, the clinic's clock used when no time is given, and the page, its links, the refusal and the link from the hospital at a glance.

What was run: see the pull request.
