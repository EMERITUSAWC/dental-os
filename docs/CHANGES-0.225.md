# Dental OS 0.225: the WHO checklist questions can be required

Since 0.182 the WHO Surgical Safety Checklist questions can be answered at sign in, time out and sign out, but the steps could still be done with one button, and the theatre report only counted how often that happened (listed as a gap in docs/GAPS-2026-12.md). Many hospitals require the questions every time.

## What it does

- On Set up theatres, a manager can turn on "Sign in, time out and sign out are done only by answering the checklist questions". It is off until turned on.
- When it is on, the single button for those three steps is refused with a plain message, and the theatre list shows a link to answer the checklist for that step instead. The other steps (bring in, start, end, person out) are unchanged.
- Answering the questions does the step, as since 0.182, with the same checks (a "no" that must be "yes" stops the step, the antibiotic time, the surgical counts).
- Turning it off brings the button back. The activity log says the rule was made required or optional.

## Tests

`tests.test_v225` (5 tests): off by default, on (the button refused at each of the three steps and the questions doing them, the other steps untouched), turning it off, the setting, and the pages.

What was run: see the pull request.
