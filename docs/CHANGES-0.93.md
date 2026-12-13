# Changes in 0.93: lab panels, ranges by sex and age, and critical result alerts

Lab tests (0.84) were ordered one at a time, every person was judged against the same limits, and a dangerous result looked the same on
the screen as any other high or low one. This version adds the three things a hospital lab needs next.

## What a clinic can do

- **Give a test ranges by sex and age** (managers): for anyone, men or women, from one age in whole years to another (or with no upper
  age), with a low limit, a high limit or both. When a result is entered, the range that fits the person is used: one for their own sex
  before one for anyone, then the narrowest age band. A person with no date of birth only gets a range that covers every age. When no
  range fits, the test's own limits are used, as before. The limits used are copied onto the order, so a later change to a range never
  moves an old flag.
- **Set critical limits on a test** (managers): a critical low at or below the low limit and a critical high at or above the high limit.
- **Get an alert for a critical result.** A result at or beyond a critical limit is marked Critical and raises an alert. The alert stays
  at the top of the lab worklist and on the person's lab page until a clinician records who was told and how. A correction that moves a
  result into the critical zone raises a new alert.
- **Keep panels** (managers): a code, a name and 2 to 40 of the clinic's tests, such as a full blood count.
- **Order a panel** (clinical staff) from the person's lab page. One order is placed for each test in use, at the same priority, marked
  with the panel. Each test keeps its own price, result, check and correction. If any of its tests is already waiting for the person,
  nothing is ordered.

## Rules the code keeps

- Two ranges for the same test and the same people may not overlap, so there is never doubt which one applies.
- Ages are whole years from 0 to 130. Limits and critical limits must be numbers. A value that is not a number is never critical.
- An alert is closed once, with a note of 3 to 200 characters. The database refuses an alert marked closed with no note.
- The note on who was told is kept with the alert and never goes in the activity log. Anonymising a person clears it.
- Audit entries say what happened (`lab.critical`, `lab.alert_ack`, `lab.panel.order`, `lab.range.add`, `lab.range.remove`,
  `lab.panel.save`) and never carry anything typed.

## Not in this version

- No analyser link, no printed report, one value per result, and outside HL7 results are still not merged into orders.
- Alerts are shown on screen only. No text message or call is sent, and there is no escalation when nobody records who was told.
- Ranges by pregnancy or by days of age for newborns are not built.
- No reference ranges or critical limits are shipped. They differ by laboratory and method, so each clinic enters its own.
- Tests: `tests/test_v93.py`.
