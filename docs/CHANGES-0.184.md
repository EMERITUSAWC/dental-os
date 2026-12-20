# Dental OS 0.184: theatre sessions and how much of them was used

Until now a theatre had cases but no opening hours, so nobody could say how full a list was. This step adds sessions, the blocks of time a theatre is open and staffed, and works out how much of each session was used.

## What it does

- A Theatre sessions page (`/theatre/sessions`), a week at a time, linked from the theatre list. Clinical staff can see it. A manager plans and cancels sessions.
- A session is a theatre, a day, a start and an end, and the surgeon whose list it is, or a shared list. It can be planned for one day or for the same day each week, for up to 12 weeks. If any of those days clashes with a planned session in the same theatre, none is planned.
- A session can be cancelled with a reason from a fixed list: no surgeon, no anaesthetist, not enough theatre staff, theatre or equipment not ready, public holiday or closure, no cases to book, or another reason. A cancelled session leaves the time free.
- The theatre list shows each theatre's sessions for the day.
- For each planned session, from the cases done in that theatre (0.87):
  - the touch time of a case runs from when the person was brought in to when they left the theatre;
  - capped use is touch time inside the session, as a share of the session's planned time, so an overrun does not make a list look fuller;
  - uncapped use is the whole touch time of the cases that fell in the session;
  - a late start is a first person brought in more than 15 minutes after the session began, an early finish a last person out more than 15 minutes before it ended (the same 15 minutes the theatre report uses for a late case), and an overrun a last person out after the end.
- The theatre report adds the sessions in the range: planned time, capped and uncapped use, late starts, early finishes, overruns, sessions with no case done, and cancelled sessions by reason.
- The audit trail says `theatre.session_add` (with the number of sessions) and `theatre.session_cancel` (with the reason code), with nothing typed.

## Sources

- Capped utilisation: "Capped theatre utilisation refers to total touchtime being calculated only within the planned session time" (Anaesthesiology and Perioperative Science, 2024, on PubMed Central). https://pmc.ncbi.nlm.nih.gov/articles/PMC11488670
- NHS England's theatres guidance names capped touch time utilisation as a measure but does not define it. https://www.england.nhs.uk/long-read/theatres-surgery-and-perioperative-care/

## Database

- `theatre_sessions`: theatre, day, start and end as 08:30, surgeon (empty for a shared list), planned or cancelled with a reason. The database refuses an end not after the start, a cancelled session with no reason or time, and a planned one with them.
- Privacy: a session holds no patient data, so nothing is added to `privacy.py`.

## Not built

- The paper measures touch time from the start of anaesthesia. Here it runs from when the person was brought into the theatre, because that is the time every case has. The anaesthetic record's own times (0.162) are not used.
- Sessions are not used when a case is booked: a case can still be booked outside any session.
- No session templates beyond weekly repeats, no change to a session's times once planned (cancel it and plan it again), and no staff rota.
- The late-start and early-finish limit is 15 minutes for every clinic.

## Tests

`tests.test_v184` (10 tests).
