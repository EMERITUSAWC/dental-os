# Changes in 0.130: readings at emergency triage

The emergency board (0.86) showed the triage level and the wait, but not how sick a person looks by their readings. Nursing readings with the
NEWS2 early warning score (0.90) could already be recorded for anyone in the emergency department. This version brings the two together.

## What a clinic can do

- **See the early warning score on the emergency board**: for each person, the NEWS2 score and risk level of the latest readings recorded on the
  nursing page for this visit, with the time they were taken, and a link to record readings.
- **See who has no readings yet**: an adult waiting with no readings is marked, and the board counts them.
- **See a prompt to look at the triage level again** when the latest score is high (7 or more, which under NEWS2 calls for an emergency response)
  while the triage level is 3, 4 or 5. The board counts these, waiting or seen. The prompt never changes the level: re-triage stays the clinician's.
- **See readings in the waiting time report**: how many arrivals had at least one set of readings, as a share of arrivals, and the median minutes
  from arrival to the first set.

## Rules the code keeps

- Readings struck out on the nursing page are left out everywhere.
- NEWS2 is for adults (16 and over), as in 0.90, so children get no score, no mark and no link.
- Nothing new is stored: the board and the report read the readings already kept by nursing.

## Not in this version

- No paediatric score (PEWS) for children, no readings typed on the emergency page itself, and no target time for the first readings, because no
  source for one was read for this step.

Source: the NEWS2 bands and responses of the Royal College of Physicians (2017), already built into `services/nursing.py` in 0.90.

Tests: `tests/test_v130.py` (8). Of 12 deliberate breaks of the new code, all 12 are caught.
