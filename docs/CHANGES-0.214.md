# Dental OS 0.214: the clinic's own maternity early warning chart

The maternity early warning score (0.141) scores six readings on the bands of a research paper (Edwards et al., BMJ Medicine 2024). The national MEWS chart that hospitals print may not match it in every band: the text taken from the national chart on the e-Learning for Healthcare site suggests different temperature bands, and its blood pressure bands could not be read reliably. Other countries and hospitals use other charts. Rather than guess, this step lets a clinic copy the chart it actually uses.

## What it does

- A new page, The maternity early warning chart (`/antenatal/mews/chart`), linked from each woman's score page. Clinical staff can see it; only a manager can change it.
- For each of seven readings (breathing rate, oxygen level, temperature, pulse in pregnancy and the first 48 hours after birth, pulse from 48 hours after birth, top and lower blood pressure) the manager adds bands: a low and a high value, both included, either end open, and 1 or 2 points. A value outside every band scores 0. Bands for one reading cannot overlap.
- The clinic's chart is used only when the manager switches it on, and it can be switched on only when every reading has at least one band. While it is in use, the last band of a reading cannot be removed. Switching it off goes back to the built-in bands.
- Each set of readings now keeps the chart it was scored on and the points of each reading (`mews_readings.chart` and `parts`, added to older databases by `COLUMN_UPGRADES`). A change to the chart never changes a score already taken. A set from before 0.214 is shown as before.
- The contact and repeat prompts are unchanged.

## What was not checked

- No band of the national chart is built in or suggested here, because the chart could not be read reliably from this machine. A clinic should copy the bands from its own printed chart and have a midwife check them before switching it on.

## Tests

`tests.test_v214` (6 tests): the band checks, overlaps, who may change it, switching on only with every reading, the last band kept while in use, scores on the chart in use with each set kept as scored, the pulse bands after birth on the clinic's chart, the database checks and upgrades, and the page.

What was run: see the pull request.
