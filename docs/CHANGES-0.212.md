# Dental OS 0.212: the after-birth pulse bands from 48 hours after the birth

The maternity early warning score (0.141) scored the pulse on the after-birth bands from the moment of the birth. The national MEWS chart for England says: "The section pulse (from 48 hours after birth) cut-offs should be used for all women from 48 hours after birth." So in the first 48 hours a fast pulse scored too low and a slow one too high. This step follows the chart.

## What it does

- A set taken in pregnancy, or less than 48 hours after a birth recorded here, scores the pulse on the pregnancy bands. From 48 hours after the birth it uses the after-birth bands. The other five readings are unchanged.
- Each set keeps the pulse bands it was scored on (`mews_readings.pulse_chart`, added to older databases by `COLUMN_UPGRADES`). A set recorded before 0.212 keeps the score it was given, and its parts are shown on its period's bands as before.
- The page says which rule is used, and a set after birth scored on the pregnancy bands says so in the list.

## Sources and what was not checked

- The 48-hour rule is quoted from the text of the national MEWS chart published on the e-Learning for Healthcare site (National MEWS Final version).
- The score bands are still those of the BMJ Medicine 2024 paper (0.141). The text taken from the national chart suggests its temperature bands differ from the paper's, but its blood pressure bands could not be read reliably, and the chart itself could not be downloaded from this machine. So no other band was changed. A clinic should check its printed chart; making the bands the clinic's own setting is the proposed next step.

## Tests

`tests.test_v212` (5 tests): the first 48 hours, pregnancy, the bands kept per set and an older set, the database check and upgrade, and the page.

What was run: see the pull request.
