# Dental OS 0.216: births on the month's hospital figures

The month's hospital figures (0.211) left out the labour ward. A hospital's monthly return almost always asks for deliveries and births, so the records officer still had to open the births report.

## What it does

- A Births card on The month's figures page: deliveries, babies born alive and stillborn, caesareans and their share, blood loss of 500 ml or more, low birth weight and a five-minute Apgar score below 7. The heading links to the births report for the same days, and a link opens the mother and child summary (0.122) for the month.
- The same nine figures go in the spreadsheet (0.213), in a births section.
- Each figure is the one the births report (0.116) gives for those days, with the same WHO cut-offs it already uses. Nothing is stored and no rule is added.

## Tests

`tests.test_v216` (2 tests): the figures equal the births report, a caesarean with heavy blood loss and a stillbirth counted, another month and another clinic apart, blanks in the spreadsheet where nothing is counted, and the page. `tests.test_v213` now expects the births section too.

What was run: see the pull request.
