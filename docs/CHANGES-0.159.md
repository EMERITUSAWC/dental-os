# Changes in 0.159: ambulance pre-alerts and handovers

The emergency department (0.86) records that a person came by ambulance, but not the ambulance itself: when the crew rang ahead, when it arrived
outside, or how long the crew waited to hand the person over. Long handover waits keep ambulances off the road. This version records each
ambulance from the pre-alert to the handover and measures the wait against the limits NHS England set in a letter of 15 November 2017.

## What changes

- **Ambulances** page (`/ed/ambulances`, linked from the emergency department board), for clinical staff:
  - a **pre-alert**: the ambulance service, the call sign, when it is expected and what the crew said (for example age, time, mechanism,
    injuries, signs and treatment);
  - the **arrival** outside the department, which starts the clock, for an expected ambulance or for one that came without a pre-alert;
  - the **handover**: a clinician accepts the person from a named crew member onto the emergency visit of a person registered as arriving by
    ambulance;
  - an expected ambulance that does not come is taken off with a reason: taken to another hospital, not brought in, entered twice, other.
- Ambulances waiting to hand over are shown longest first, with the minutes waited marked within 15 minutes, past 15, past 30 (escalate) and
  past 60 (serious incident).
- **Handover report** for up to a year: ambulances arrived, how many had a pre-alert, how many were handed over, the median minutes to
  handover, the share within 15 minutes, how many went past 30 and past 60, and how many have not been handed over.

## Rules the code keeps

- An arrival cannot be before its pre-alert, a handover cannot be before the arrival, and no time can be in the future.
- A handover needs an emergency visit that is going on, for a person registered as arriving by ambulance; each visit takes one ambulance.
- Only an expected ambulance can arrive from a pre-alert or be cancelled; a handed over ambulance cannot be handed over again.
- The database refuses the same visit on two ambulances, a handover without a person, a visit, a crew member or an accepting clinician, a
  handover before the arrival, an arrival before the pre-alert, a pre-alert without an expected time, and a cancel without a reason or after
  an arrival.
- The activity log says what happened (and the cancel reason), never the crew's words or the crew member's name. Anonymising a person clears
  both.

## Sources

- NHS England, letter on ambulance handovers from Professor Keith Willett, Professor Jonathan Benger and Pauline Philip, 15 November 2017:
  hospitals must always accept handover within 15 minutes of an ambulance arriving at the emergency department, must enact an escalation
  protocol when handover passes 30 minutes, and must raise a serious incident for any handover longer than 60 minutes.

## Not in this version

- No link to an ambulance service's own system, no automatic arrival time from a vehicle, no escalation message to a manager, no crew
  turnaround (clear) time, and the limits are the same for every clinic.

Tests: `tests/test_v159.py` (12). 60 deliberate breaks of the new code: all caught, after 2 tests were added for the 7 that first got through.
