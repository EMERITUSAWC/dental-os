# Changes in 0.92: early warning score (NEWS2) on vital signs

A step towards nursing in Aukhenz HealthOS. Vital signs (0.17) took blood pressure, pulse, oxygen, temperature and blood sugar. Now they also
take the breathing rate, whether the person is on oxygen, and how awake they are (ACVPU), and when all seven NEWS2 readings are there the
page works out the National Early Warning Score 2 of the Royal College of Physicians (2017).

## What a clinic can do

- Take the three new readings on a person's Vital signs page.
- See the NEWS2 score and its risk on every full set of readings. A set without all seven readings says so and has no score.
- Get a warning straight after saving when a set needs a quicker response: one reading scoring 3 (urgent ward review), 5 or 6 (medium,
  urgent response) or 7 or more (high, emergency response).

## The scoring (Royal College of Physicians, NEWS2, 2017)

There is one scoring table. It lives in `dental_os/services/nursing.py` (0.90). The Vital signs page calls it, so the chairside page and the ward board
can never give two different scores for the same readings. An earlier draft of this step had its own copy of the bands; that copy was removed.

- Breathing rate: 8 or less 3; 9 to 11 1; 12 to 20 0; 21 to 24 2; 25 or more 3.
- Oxygen saturation, scale 1: 91 or less 3; 92 to 93 2; 94 to 95 1; 96 or more 0.
- Air 0, oxygen 2.
- Top blood pressure number: 90 or less 3; 91 to 100 2; 101 to 110 1; 111 to 219 0; 220 or more 3.
- Pulse: 40 or less 3; 41 to 50 1; 51 to 90 0; 91 to 110 1; 111 to 130 2; 131 or more 3.
- Awake and aware: Alert 0; new confusion, voice, pain or unresponsive 3.
- Temperature: 35.0 or less 3; 35.1 to 36.0 1; 36.1 to 38.0 0; 38.1 to 39.0 1; 39.1 or more 2.
- Risk: 0 to 4 low; a 3 in any one reading needs an urgent ward review; 5 or 6 medium; 7 or more high. Medium and high win over a single 3.

## Rules the code keeps

- NEWS2 is for adults. For a person under 16 the readings are kept but no score is worked out, and the page says why (the same rule as nursing,
  `nursing.is_adult`; a person with no usable date of birth is treated as an adult, as nursing does).
- The score is worked out and stored only when all seven readings are there (columns `vitals.news2`, `vitals.news2_red`).
- A breathing rate must be from 2 to 80. Consciousness must be one of A, C, V, P, U. Air or oxygen must be one of the two.
- The audit trail is unchanged (`vitals.record`).
- `latest_news2` gives the newest scored set for a person, for boards to use next.

## Not in this version

- No pregnancy check. NEWS2 is not validated in pregnancy and there is no pregnancy flag to read; staff must use their own judgement.
- SpO2 scale 2 (for people with hypercapnic respiratory failure, on a clinician's direction) is not built.
- The score is not yet shown on the ward board or the emergency department board, and there is no observation chart over time or
  reminder of when the next set is due.
- Source checked: the RCP NEWS2 executive summary (rcp.ac.uk), read on 13 December 2026.
- A set taken on this page is not the same record as a ward observation (0.90). Nothing on the ward board reads it, and the other way round.
- Tests: `tests/test_v92.py`. Two of them check that this page asks nursing for the score and that the two agree on every band edge.
