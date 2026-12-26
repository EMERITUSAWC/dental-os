"""Visit events for other systems (version 0.221). When a visit begins, when a person is given a bed or moved to another, and when a visit
ends, a message is queued for every web address that asked for it. An address set to HL7 v2 receives them as ADT messages: A01 (admit)
for an inpatient or day case, A04 (register) for an emergency or outpatient visit, A02 (transfer) for a bed given or changed, and A03
(discharge) when the visit ends. A lab, pharmacy or hospital system then knows who is in, where they are and when they left.
When the last bed step is taken back (0.239) an HL7 address gets A12 (cancel transfer) with the bed the person went back to, and a
receiver that asked for moves hears it too.

Only fixed facts go out: the visit number, the person's record number, the kind of visit, the ward and bed, the times, the number of the
doctor responsible (an HL7 address gets the doctor's name from the clinic's own list, 0.238) and how the visit ended (as one of the fixed
choices). Never the reason for the visit, the place typed on it, its note or any clinical words.
Letting a bed go without a new one sends nothing: the person is still here, and the A03 at the end says they left. No web framework here."""
from . import webhooks

EVENTS = ("visit.started", "visit.moved", "visit.finished", "visit.move_cancelled")


def _place(db, cid, vid, open_only):
    sql = ("""SELECT w.name AS ward, b.label AS bed FROM bed_stays s JOIN beds b ON b.id = s.bed_id JOIN wards w ON w.id = b.ward_id
              WHERE s.clinic_id = ? AND s.visit_id = ?""" + (" AND s.ended_at IS NULL" if open_only else "") + " ORDER BY s.started_at DESC, s.id DESC LIMIT 1")
    return db.execute(sql, (cid, vid)).fetchone()


def notify(db, cid, vid, event, at, prior=None):
    """Queue one visit event. prior is the (ward, bed) the person was moved from, for a move."""
    if event not in EVENTS:
        raise ValueError("unknown visit event")
    v = db.execute("SELECT id, patient_id, visit_type, status, arrived_at, ended_at, disposition, provider_id FROM visits WHERE id = ? AND clinic_id = ?",
                   (vid, cid)).fetchone()
    if not v:
        return
    place = _place(db, cid, vid, open_only=event != "visit.finished")      # at the end: where they were last
    webhooks.emit(db, cid, event, {
        "id": v["id"], "patient_id": v["patient_id"], "visit_type": v["visit_type"], "status": v["status"], "at": at,
        "arrived_at": v["arrived_at"], "ended_at": v["ended_at"], "provider_id": v["provider_id"],
        "disposition": v["disposition"] if event == "visit.finished" else None,
        "ward": place["ward"] if place else None, "bed": place["bed"] if place else None,
        "prior_ward": prior[0] if prior else None, "prior_bed": prior[1] if prior else None})
