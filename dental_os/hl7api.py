"""Version 0.76: the HL7 v2 door, POST /api/hl7/v2. The body is one HL7 message as plain text; the reply is the HL7 ACK as plain text,
which is what hospital systems and interface engines wait for. A key is needed, and it must be a read and write key (not a FHIR key),
because a message can add or change a patient. Every message taken or refused for a reason in the message is answered with HTTP 200
and an ACK; a missing or wrong key, a key that cannot write, or too many requests are HTTP errors, as for the rest of the API."""
from flask import Blueprint, Response, request

from .db import get_db
from .services import apikeys, hl7inbound, throttle

bp = Blueprint("hl7", __name__, url_prefix="/api/hl7")
RATE_PER_MINUTE = 300
MIME = "application/hl7-v2"


def _text(body, status=200):
    return Response(body, status=status, mimetype="text/plain")


@bp.post("/v2")
def receive():
    db = get_db()
    key = apikeys.authenticate(db, request.headers.get("Authorization"))
    if not key:
        resp = _text("Send a valid key as 'Authorization: Bearer <key>'.\n", 401)
        resp.headers["WWW-Authenticate"] = "Bearer"
        return resp
    if key["access"] != "write" or key["fhir"]:
        return _text("This key cannot add or change patients. Make a read and write key under Tools, API and webhooks.\n", 403)
    if not throttle.allow(db, f"hl7:{key['id']}", RATE_PER_MINUTE, 1):
        resp = _text("Too many requests. The limit is 300 a minute for each key.\n", 429)
        resp.headers["Retry-After"] = "60"
        return resp
    db.commit()                                              # the count must survive a refused message, or a flood of bad ones is never slowed
    clinic = db.execute("SELECT * FROM clinics WHERE id = ?", (key["clinic_id"],)).fetchone()
    ack, taken = hl7inbound.receive(db, clinic, key, request.get_data(cache=False))
    if not taken:
        db.rollback()
    return Response(ack, mimetype=MIME)
