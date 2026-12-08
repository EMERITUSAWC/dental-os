# Changes in 0.79: HL7 over a socket (MLLP)

Hospital and lab systems usually send HL7 over a plain network connection called MLLP, not to a web address. Until now Dental OS only
took HL7 at `POST /api/hl7/v2`. From 0.79 it also listens for MLLP, and every message goes through the same rules as before: the same
reader, the same ACK words, the same rate limit, the same safety rules for patients, results, orders and appointments.

## How to run it

    DENTAL_OS_MLLP_KEY=dos_...  flask --app wsgi mllp --port 2575

- **The key.** MLLP has no place for a key, so the listener is started with one read and write API key (make it under Tools, API and
  webhooks). Every message is handled as that key, in that key's clinic. The key is read from the environment, never the command line,
  so it does not show in a process list. It is checked again for every message: revoke it and the feed stops at the next message.
  One listener serves one clinic. Run one listener, on its own port, for each clinic or each sending system.
- **Where it listens.** On this computer only (`127.0.0.1`) unless told otherwise. It will not start on a network address unless there
  is TLS (`--tls-cert` and `--tls-key`), an allow list (`--allow 10.1.2.3 --allow 192.168.50.0/24`), or both. Plain text with no
  allow list on a network is refused at start, because it would put patient records on the wire for anyone to read or add to.
- **Many connections, many messages.** A sender may keep one connection open and send many messages. Each gets its own framed ACK, in
  order. A message may arrive in pieces; several may arrive in one piece.

## What is checked

- **Framing.** A message is `0x0B`, the HL7 text, `0x1C`, `0x0D`. Blank lines between messages are ignored. Anything else before a start
  byte (a web browser, a port scanner), a second start byte inside a message, an end byte not followed by a carriage return, or a
  message over 320 KB is answered with one AR ACK and the connection is closed, because after a framing error nobody can say where the
  next message starts.
- **Replies.** AA taken. AE the message has a problem the sender can fix, or "too many requests, try again", or a problem on our side
  (nothing half-done is kept). AR refused: not a message type this system takes, a key that cannot write, or a key that was revoked.
  After a key problem the connection is closed. The reply quotes the sender's own control id.
- **Limits.** 20 connections at once (over that, closed without a word). An address not on the allow list is closed without a word. A
  connection silent for 60 seconds is closed (`--idle-seconds`). A message that takes more than 30 seconds to arrive is closed.
- **One message at a time.** A listener handles one message at a time, in the order they are taken off the connections, as an interface
  engine delivers them. Without this, two connections sending the same new patient together could both try to add it, and one would be
  told to send again for no reason.
- **Rate.** The same 300 a minute for each key as the web address, counted together: a sender using both is still held to 300.
- **Log.** Only the sender's address, the message type and control id, the size and the result. Nothing about a patient.

## Code

- `dental_os/services/mllp.py`: the framing, no sockets (`Framer`, `wrap`).
- `dental_os/mllp_server.py`: the listener (threaded, optional TLS), `parse_allow`, `check_exposure`, `read_key`.
- `dental_os/services/hl7inbound.py`: `gate()`, the key and rate check, now shared by both doors. The web address behaves exactly as before.
- `dental_os/__init__.py`: the `mllp` command.
- `deploy/dental-os-mllp.service`: a service file to run it all the time.

## Not in this version

- Not tried with a live sender: a real lab or hospital system. It is tested with real sockets on one computer only.
- Enhanced acknowledgement mode (MSH-15 and MSH-16, with a separate accept ACK) is not used: every message gets one ordinary ACK. A sender
  that insists on enhanced mode is untried.
- Sending HL7 out is still by web address (0.77); outgoing MLLP is not built.
- One key, so one clinic, for each listener. A listener that picks the clinic from the sending application's name is not built.
- Tests: `tests/test_v79.py` (48).
