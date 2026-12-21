# Dental OS 0.221: visit events for other systems (HL7 ADT A01, A02, A03)

Until now Dental OS told other systems only that a patient was added or changed (ADT A04 and A08) and about appointments (SIU). A lab, a pharmacy or a hospital system running beside it heard nothing when someone was admitted, moved to another bed or went home. This step sends those events.

## What it does

- Three new events for web addresses: a visit began (a person arrived, or was admitted from the emergency department), a person was given a bed or moved to another, and a visit ended.
- An address set to HL7 v2 receives them as ADT messages: A01 when an inpatient stay or a day case begins, A04 when an emergency or outpatient visit begins, A02 when a bed is given or changed (with the bed before in PV1-6), and A03 when the visit ends. The patient class in PV1-2 is I for inpatients and day cases, E for emergencies and O for outpatients (HL7 table 0004). PV1-3 holds the ward and the bed, PV1-19 the visit number, PV1-44 the arrival time and PV1-45 the time the visit ended.
- An admission from the emergency department sends an A03 for the emergency visit and an A01 for the new stay.
- A JSON address that takes all events, or ticks these, receives the same facts as JSON.
- Only fixed facts go out: the visit number, the record number, the kind of visit, the ward and bed, the times and, at the end, how the visit ended as one of the fixed choices. Never the reason for the visit, the place typed on it, its note or any clinical words.
- A new HL7 address with nothing ticked takes these events too. An HL7 address set up before 0.221 keeps the events it had; a manager can add an address again to take them.

## Not done yet

- Letting a bed go without a new one sends nothing (the person is still here; the A03 at the end says they left).
- Times are the clinic's local time with no offset written, as for the other HL7 messages.
- No A11, A12 or A13 (cancelling an admission, a transfer or a discharge), since Dental OS does not undo these steps.

## Tests

`tests.test_v221` (9 tests): a whole stay as A01, A02, A02 and A03 with the right ward and bed in each, an emergency admission as A04, A03 and A01, the class for each kind of visit, the JSON facts with nothing typed, only addresses that asked and only this clinic, an HL7 address with nothing ticked, a released bed and refused steps sending nothing, a record no longer on file, and the message builder with a hostile ward name.

What was run: see the pull request.
