"""Version 0.220: telling another system about a stay in hospital. When a person is admitted, moved to another bed or ward, or sent home, a
webhook message is queued for every address that asked for it. An address set to HL7 v2 gets it as ADT A01, A02 or A03 (see hl7outbound).

Only names, places, times and how the person left go out: the ward name, the bed label, the times, the kind of visit, the doctor and the
way they left. Never the reason for the visit, the note, the place staff typed, or the triage level. An outpatient visit sends nothing.
Nothing here uses the network: messages are queued with the rest of the webhook queue and sent by the deliver command."""
from . import webhooks

EVENTS = ("visit.admitted", "visit.transferred", "visit.discharged")
STAY_TYPES = ("inpatient", "day_case", "emergency")


def place(db, cid, vid):
    """Where the person is now, as (ward name, bed label), or ('', '') with no bed."""
    row = db.execute("""SELECT w.name AS ward, b.label AS bed FROM bed_stays s JOIN beds b ON b.id = s.bed_id JOIN wards w ON w.id = b.ward_id
                        WHERE s.clinic_id = ? AND s.visit_id = ? AND s.ended_at IS NULL""", (cid, vid)).fetchone()
    return (row["ward"], row["bed"]) if row else ("", "")


def emit(db, cid, event, vid, at, here=None, prior=None, ended_at=None, disposition=None):
    """Queue one stay message. `here` is where the person is for the message (default: where they are now), `prior` where they were."""
    if event not in EVENTS:
        raise ValueError("Not a stay event.")
    v = db.execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (vid, cid)).fetchone()
    if not v or v["visit_type"] not in STAY_TYPES:
        return
    ward, bed = here if here is not None else place(db, cid, vid)
    data = {"visit_id": v["id"], "patient_id": v["patient_id"], "visit_type": v["visit_type"], "arrived_at": v["arrived_at"],
            "provider_id": v["provider_id"], "ward": ward, "bed": bed, "at": at}
    if event == "visit.transferred":
        data["prior_ward"], data["prior_bed"] = prior or ("", "")
    if event == "visit.discharged":
        data["ended_at"], data["disposition"] = ended_at, disposition
    webhooks.emit(db, cid, event, data)
