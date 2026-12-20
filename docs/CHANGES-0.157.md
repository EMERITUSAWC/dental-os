# Changes in 0.157: nursing shift handover

Handover between shifts is where information is most often lost. Nursing (0.90) had readings, notes and care items, but no signed handover. This
version adds a structured shift handover for each ward.

## What changes

- **Shift handover** pages (`/handover`, linked from the wards page), for clinical staff:
  - the person going off shift starts a handover for a ward and writes an entry for everyone in a bed there, in a set order: the person and the
    bed identify them, then the situation, the background (optional), the assessment and the recommendation for the next shift;
  - the handover can be given only when everyone in a bed on the ward has an entry;
  - a different member of clinical staff accepts it, and from then it cannot change;
  - each ward page shows the handover being written or waiting, and the last one accepted.
- **Handover report** for up to a year: handovers given, accepted, the median minutes from giving to accepting, and how many still wait.

## Rules the code keeps

- One open handover per ward at a time: a new one starts only once the last one is accepted, and the database refuses a second. Only the person who started it can write or give it; only someone else can accept it.
- An entry only for a person in a bed on that ward whose visit is going on; situation, assessment and recommendation are needed, each part up to
  300 characters; writing an entry again replaces it.
- The database refuses a second handover being written on a ward, a given or accepted handover without its time, acceptance by the person who
  started it, times out of order, and an entry without its situation, assessment or recommendation.
- The activity log says what happened, never the words written. Anonymising a person clears their entries.

## Sources

- Eggins S and Slade D, "Communication in clinical handover: improving the safety and quality of the patient experience", Journal of Public
  Health Research 2015: the World Health Organization lists improved communication in handover among its top five patient safety solutions, and
  SBAR and its variants (iSBAR, iSoBAR) are the tools most often recommended.
- Australian Commission on Safety and Quality in Health Care, OSSIE guide to clinical handover improvement.

## Not in this version

- No shift times or rota, no handover for one person moving between wards, no medical handover, no reminder when a handover waits, and no
  printing.

Tests: `tests/test_v157.py` (11). Run alone, and with `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. Of 59 deliberate breaks of the new code, 58 are caught. The one left changes nothing: with one open handover per ward, the order of the open ones does not matter. Not yet run on PostgreSQL or in a browser.
