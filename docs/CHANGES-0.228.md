# Dental OS 0.228: ward rotas (copy a week, swap shifts)

Since 0.192 a manager puts staff on a ward one shift at a time. A ward rota repeats from week to week, so planning one shift at a time is slow. This step adds the two moves a ward manager makes most often.

## What it does

- Copy a week: a manager picks a ward, the first day of a week and 1 to 4 weeks. Each live shift on that ward that starts in those 7 days is copied a week on (and two, three or four weeks on), with the same person, role and times.
- A copy is left out, and counted, when the person already has a shift at that time, or when it would start more than 62 days ahead (the same limit as adding a shift). The page says how many were copied and how many were left out for each reason.
- Swap: a manager picks two shifts to come of the same role, held by two different people, and the people change places. The swap is refused when either shift is cancelled or has ended, when the roles differ, or when either person would then be on two shifts at once. Each swap is kept (which shifts, who was on each before, who made it and when) and the last ten are listed on the page.
- A refusal stores nothing. The activity log says `wardstaff.copy_week` with the counts, or `wardstaff.swap` with the role. Nothing typed is logged.

## Not done yet

- Staff asking for a swap themselves, with a manager approving it.
- Rota patterns longer than a week, and leave planning.

## Tests

`tests.test_v228` (6 tests): copying a week to two weeks, clashes and the 62-day limit, refusals, a swap and the swap list per clinic, swap refusals storing nothing, and the page for a manager and an assistant.

What was run: see the pull request.
