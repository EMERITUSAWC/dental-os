"""Version 0.79: MLLP, the way hospital and lab systems send HL7 over a plain network connection. No sockets and no web framework in
this file, so the framing is tested on its own.

A message is sent as: start byte 0x0B, the HL7 text, end byte 0x1C, carriage return 0x0D. The reply is framed the same way. Many
messages may follow one another on one connection, one may arrive in several pieces, and several may arrive in one piece.

What the reader refuses: anything before a start byte that is not a blank line (a web browser or a port scanner), a second start byte
inside a message, an end byte not followed by a carriage return, and a message that grows past the size limit without ending. After
a refusal the connection is closed, because after a framing error nobody can say where the next message starts."""
from .hl7v2 import MAX_BYTES

SB, EB, CR = 0x0B, 0x1C, 0x0D
MAX_FRAME = MAX_BYTES + 64 * 1024                       # a little over what the HL7 reader takes, so its own "too large" reply is what the sender sees
BLANKS = b"\r\n \t"


class FrameError(Exception):
    pass


def wrap(text):
    """HL7 text (or bytes) wrapped for sending."""
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    return bytes([SB]) + data + bytes([EB, CR])


class Framer:
    """Cuts a stream of bytes into messages. feed() takes whatever arrived and returns the messages that are now complete.
    A framing error found after some complete messages in the same piece does not lose them: they are returned, and the error is
    in .error (and raised by the next feed)."""

    def __init__(self, max_bytes=MAX_FRAME):
        self.max_bytes = max_bytes
        self.buf = bytearray()
        self.inside = False
        self.error = None

    @property
    def in_progress(self):
        """True while part of a message has arrived but not the end of it."""
        return self.inside

    def feed(self, data):
        if self.error:
            raise self.error
        self.buf += data
        out = []
        try:
            self._cut(out)
        except FrameError as exc:
            if not out:
                raise
            self.error = exc
        return out

    def _cut(self, out):
        buf = self.buf
        while True:
            if not self.inside:
                while buf and buf[0] in BLANKS:
                    del buf[0]
                if not buf:
                    return
                if buf[0] != SB:
                    raise FrameError("This is not MLLP. Each message must start with the byte 0x0B.")
                del buf[0]
                self.inside = True
            end = buf.find(EB)
            if end == -1:
                if len(buf) > self.max_bytes:
                    raise FrameError("The message is too large.")
                return
            if end > self.max_bytes:
                raise FrameError("The message is too large.")
            if SB in buf[:end]:
                raise FrameError("A new message started before the last one ended.")
            if len(buf) <= end + 1:
                return                                    # the end byte has come but not the carriage return after it
            if buf[end + 1] != CR:
                raise FrameError("The end byte 0x1C must be followed by a carriage return.")
            out.append(bytes(buf[:end]))
            del buf[:end + 2]
            self.inside = False
