"""Version 0.79: the MLLP listener. Hospital and lab systems that send HL7 over a plain network connection (not over the web address)
connect here. Run it with `flask --app wsgi mllp` (see docs/CHANGES-0.79.md).

One listener serves one clinic, because MLLP has no place for a key: the listener is started with one read and write API key (from the
environment, never the command line) and every message is handled as that key, in that key's clinic, through the same rules and the same
rate limit as POST /api/hl7/v2. The key is checked again for every message, so revoking it stops the feed at once. Run one listener on
one port for each clinic or each sending system.

Safety, because there is no login on a socket:
  - It listens on this computer only unless told otherwise, and it will not start on a network address without TLS or an allow list.
  - An address not on the allow list is closed without a word. Over the connection limit is closed without a word.
  - An idle connection, a message that drips in too slowly, a message over the size limit and anything that is not MLLP are closed.
  - Nothing about a patient is written to the log: only the sender's address, the message's control id, the size and the ACK code."""
import ipaddress
import logging
import socket
import socketserver
import ssl
import threading
import time

from . import db as dbmod, hl7api
from .services import apikeys, hl7inbound, hl7v2 as H, mllp as F

log = logging.getLogger("dental_os.mllp")
KEY_ENV = "DENTAL_OS_MLLP_KEY"
IDLE_SECONDS = 60
MESSAGE_SECONDS = 30
MAX_CONNECTIONS = 20


class Refused(Exception):
    """The listener will not start, and the text says why."""


def parse_allow(items):
    """A list of address or network strings turned into networks, or None when no list was given. ValueError for one that is not an address."""
    if not items:
        return None
    return [ipaddress.ip_network(str(i).strip(), strict=False) for i in items]


def _is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_exposure(host, tls, allow):
    """Plain text on a network address, open to everyone, would put patient records on the wire for anyone to read or add to."""
    if _is_loopback(host) or tls or allow:
        return
    raise Refused(f"Not starting on {host}: that address can be reached from the network, and this listener takes patient records. "
                  "Use --tls-cert and --tls-key, or --allow with the addresses of the sending systems (or both). "
                  "For a test on this computer alone, use --host 127.0.0.1.")


def read_key(env):
    key = (env.get(KEY_ENV) or "").strip()
    if not key:
        raise Refused(f"Set {KEY_ENV} to a read and write API key (make one under Tools, API and webhooks). It is not taken on the command line, "
                      "so it never shows in a process list or a shell history.")
    if not key.startswith(apikeys.PREFIX):
        raise Refused(f"{KEY_ENV} does not look like an API key from this system (they start with {apikeys.PREFIX}).")
    return key


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        server = self.server
        sock = self.request
        peer = self.client_address[0]
        try:
            sock.settimeout(server.idle_seconds)
            if server.tls_context is not None:
                try:
                    sock = server.tls_context.wrap_socket(sock, server_side=True)
                except (ssl.SSLError, OSError):
                    log.info("%s: TLS handshake failed", peer)
                    return
            self.talk(sock, peer)
        except OSError:
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def talk(self, sock, peer):
        framer = F.Framer()
        started = None
        while True:
            try:
                data = sock.recv(65536)
            except (socket.timeout, OSError):
                return
            if not data:
                return
            try:
                messages = framer.feed(data)
            except F.FrameError as exc:
                log.info("%s: refused: %s", peer, exc)
                self.refuse(sock, str(exc))
                return
            for raw in messages:
                reply, keep = self.server.process(raw, peer)
                sock.sendall(F.wrap(reply))
                if not keep:
                    self.finish_gently(sock)
                    return
            if framer.error:
                log.info("%s: refused: %s", peer, framer.error)
                self.refuse(sock, str(framer.error))
                return
            if framer.in_progress:
                started = started or time.monotonic()
                if time.monotonic() - started > self.server.message_seconds:
                    log.info("%s: message too slow", peer)
                    self.refuse(sock, "The message took too long to arrive.")
                    return
            else:
                started = None

    @staticmethod
    def finish_gently(sock):
        """Close politely: stop sending, then read what is still coming for a moment. Closing with unread data makes the computer reset
        the connection, and the sender may then never see the reply we just sent."""
        try:
            sock.shutdown(socket.SHUT_WR)
            sock.settimeout(1.0)
            left, until = 256 * 1024, time.monotonic() + 1.0
            while left > 0 and time.monotonic() < until:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                left -= len(chunk)
        except OSError:
            pass

    @staticmethod
    def refuse(sock, text):
        try:
            sock.sendall(F.wrap(H.nack(text, "AR")))
        except OSError:
            return
        Handler.finish_gently(sock)


class Listener(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, db_path, key, host="127.0.0.1", port=2575, idle_seconds=IDLE_SECONDS, allow=None, tls=None,
                 max_connections=MAX_CONNECTIONS, message_seconds=MESSAGE_SECONDS):
        self.db_path = db_path
        self.key = key
        self.idle_seconds = idle_seconds
        self.message_seconds = message_seconds
        self.allow = parse_allow(allow) if allow and isinstance(allow[0], str) else (allow or None)
        self.slots = threading.BoundedSemaphore(max_connections)
        self.one_at_a_time = threading.Lock()
        self.tls_context = None
        if tls:
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                ctx.load_cert_chain(tls[0], tls[1])
            except (OSError, ssl.SSLError) as exc:
                raise Refused(f"The TLS certificate or key could not be read: {exc}") from exc
            self.tls_context = ctx
        if ":" in host:
            self.address_family = socket.AF_INET6
        super().__init__((host, port), Handler)

    @property
    def port(self):
        return self.server_address[1]

    def verify_request(self, request, client_address):
        ip = ipaddress.ip_address(client_address[0].split("%")[0])
        if self.allow and not any(ip in net or (ip.version == 6 and ip.ipv4_mapped and ip.ipv4_mapped in net) for net in self.allow):
            log.info("%s: not on the allow list", client_address[0])
            return False
        if not self.slots.acquire(blocking=False):
            log.info("%s: too many connections", client_address[0])
            return False
        return True

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    # ---------------------------------------------------------------------------------------------------- one message
    def process(self, raw, peer):
        """Handle one message. Returns (reply text, keep the connection open). One message at a time for this listener, as an interface
        engine delivers them: two connections sending the same new patient together would otherwise both try to add it, and one would
        be told to send again for no reason."""
        with self.one_at_a_time:
            return self._process(raw, peer)

    def _process(self, raw, peer):
        try:
            msg = H.parse(raw)
        except H.Hl7Error as exc:
            msg = None
            parse_error = exc
        db = dbmod.connect(self.db_path)
        try:
            key = apikeys.authenticate(db, "Bearer " + self.key)
            if not key:
                db.commit()
                return self._say(msg, "AR", "This listener's key is not accepted (it may have been revoked). Ask the clinic to check it.", peer), False
            problem = hl7inbound.gate(db, key, hl7api.RATE_PER_MINUTE)
            db.commit()                                       # the count must survive a refused message, or a flood of bad ones is never slowed
            if problem:
                throttled = problem[0] == "throttled"
                return self._say(msg, "AE" if throttled else "AR", problem[1], peer), throttled
            if msg is None:
                return self._say(None, parse_error.code, parse_error.text, peer), True
            clinic = db.execute("SELECT * FROM clinics WHERE id = ?", (key["clinic_id"],)).fetchone()
            reply, taken = hl7inbound.receive(db, clinic, key, raw)
            if taken:
                db.commit()
            else:
                db.rollback()
            log.info("%s: %s %s control id %s, %d bytes, %s", peer, msg.type, msg.event, msg.control_id, len(raw), "taken" if taken else "refused")
            return reply, True
        except Exception as exc:                              # a full disk, a locked database: the sender is told to try again, and nothing half-done is kept
            log.error("%s: could not handle a message (%s)", peer, type(exc).__name__)      # the kind only: a database error can quote a patient's value
            try:
                db.rollback()
            except Exception:
                pass
            return self._say(msg, "AE", "A problem on our side stopped this message from being handled. Please send it again later.", peer), True
        finally:
            db.close()

    @staticmethod
    def _say(msg, code, text, peer):
        log.info("%s: %s: %s", peer, code, text)
        return H.ack(msg, code, text) if msg is not None else H.nack(text, code)


def serve(db_path, key, host="127.0.0.1", port=2575, **kw):
    server = Listener(db_path, key, host, port, **kw)
    log.info("MLLP listening on %s:%s%s", host, server.port, " with TLS" if server.tls_context else "")
    try:
        server.serve_forever()
    finally:
        server.server_close()
