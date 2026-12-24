# Dental OS 0.226: a prompt to consider a sepsis screen from a high NEWS2

Since 0.189 a sepsis screen can take its score from a set of nursing readings, but nothing prompted a screen when a high score was recorded (listed as a gap in docs/GAPS-2026-12.md). This step adds that prompt, with the number left to the clinic.

## What it does

- On the sepsis board, a manager can set a NEWS2 score from which a screen is prompted, from 1 to 20. Blank means no prompt. No number is built in.
- The page gives two sources as reference, without choosing for the clinic. The Royal College of Physicians' NEWS2 executive summary (2017, read on 21 December 2026) calls a score of 5 or more "the key trigger threshold for urgent clinical review and action" and says to think sepsis at that score in a person with a known or suspected infection (its recommendations 22 and 23). NICE NG253 uses NEWS2 5 or 6 for moderate risk and 7 or more for high risk when an infection is suspected (as quoted since 0.166).
- A new "May need a sepsis screen" section lists people aged 16 or over on a visit going on whose latest set of readings (not struck out) reaches the clinic's score, when the visit has no open screen and no screen was made after that set. Highest score first.
- A clinician can make the screen from there, or mark the set as needing no screen with a reason from a fixed list (no infection suspected, another cause already known and treated, care at the end of life, another reason). A later set that reaches the score prompts again.
- The prompt is not a diagnosis. Whether an infection is suspected stays the clinician's judgement.
- Nothing typed is kept. The activity log has the score set and the fixed reason. A mark is part of the person's record for a copy or anonymising.

## Tests

`tests.test_v226` (6 tests): no number no prompt; the latest set listed until a screen, an open screen covering it, a closed screen before the set not covering it, a later set prompting again; who is left out (below the score, struck out, visit ended, under 16); marking no screen needed; the setting; and the board.

What was run: see the pull request.
