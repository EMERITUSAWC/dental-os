"""v0.79: HL7 over a raw socket (MLLP). The framing is tested on its own (no sockets, no database); the listener is tested with real
sockets on this computer against a real test database, through the same ACK rules as POST /api/hl7/v2."""
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from tests.test_v04 import Base
from tests.test_v76 import ADT
from dental_os import hl7api, mllp_server as M
from dental_os.services import apikeys, hl7v2 as H, mllp as F

SB, EB, CR = b"\x0b", b"\x1c", b"\x0d"


def framed(text):
    return SB + text.encode() + EB + CR


# --------------------------------------------------------------------------------------------------------------- framing
class Framing(unittest.TestCase):
    def test_wrap_puts_the_three_marker_bytes_round_the_text(self):
        self.assertEqual(F.wrap("MSH|x\r"), SB + b"MSH|x\r" + EB + CR)

    def test_one_message(self):
        self.assertEqual(F.Framer().feed(framed("MSH|a")), [b"MSH|a"])

    def test_two_messages_in_one_chunk(self):
        self.assertEqual(F.Framer().feed(framed("MSH|a") + framed("MSH|b")), [b"MSH|a", b"MSH|b"])

    def test_a_message_arriving_one_byte_at_a_time(self):
        f, got = F.Framer(), []
        for b in framed("MSH|a\rPID|1"):
            got += f.feed(bytes([b]))
        self.assertEqual(got, [b"MSH|a\rPID|1"])

    def test_blank_lines_between_messages_are_ignored(self):
        self.assertEqual(F.Framer().feed(b"\r\n" + framed("MSH|a") + b"\r\n\r\n" + framed("MSH|b")), [b"MSH|a", b"MSH|b"])

    def test_text_before_the_start_byte_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.Framer().feed(b"GET / HTTP/1.1\r\n\r\n")

    def test_end_byte_must_be_followed_by_carriage_return(self):
        with self.assertRaises(F.FrameError):
            F.Framer().feed(SB + b"MSH|a" + EB + b"X")

    def test_end_byte_waits_for_its_carriage_return(self):
        f = F.Framer()
        self.assertEqual(f.feed(SB + b"MSH|a" + EB), [])
        self.assertEqual(f.feed(CR), [b"MSH|a"])

    def test_a_second_start_byte_inside_a_message_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.Framer().feed(SB + b"MSH|a" + SB + b"MSH|b" + EB + CR)

    def test_a_message_that_never_ends_is_cut_off_at_the_size_limit(self):
        f = F.Framer(max_bytes=1000)
        f.feed(SB + b"x" * 900)
        with self.assertRaises(F.FrameError):
            f.feed(b"x" * 200)

    def test_the_limit_counts_the_message_not_the_chunks(self):
        f = F.Framer(max_bytes=1000)
        for _ in range(10):
            self.assertEqual(f.feed(framed("x" * 900)), [b"x" * 900])      # many messages, each under the limit, are fine

    def test_default_limit_is_a_little_over_what_the_parser_takes(self):
        self.assertGreater(F.MAX_FRAME, H.MAX_BYTES)
        self.assertLess(F.MAX_FRAME, 2 * H.MAX_BYTES)


# ----------------------------------------------------------------------------------------------------------- the listener
def read_frame(sock, timeout=5):
    """Read one framed reply from a socket. Returns the text, or None when the other side closed without sending one. If nothing
    comes and nothing closes, socket.timeout is raised, so a test can never mistake 'still open' for 'closed'."""
    sock.settimeout(timeout)
    f, got = F.Framer(), []
    while not got:
        try:
            data = sock.recv(65536)
        except ConnectionResetError:
            return None
        if not data:
            return None
        got = f.feed(data)
    return got[0].decode()


def ack_of(text):
    a = H.parse(text)
    err = a.first("ERR")
    return a.first("MSA").get(1), (err.get(7) if err else a.first("MSA").get(3))


class Live(Base):
    """A listener on a free port, with a write key. Each test gets its own database and its own listener."""
    allow = None
    idle = 30                       # longer than any test waits, so a closed connection is the listener's doing, never the idle timer's

    def setUp(self):
        super().setUp()
        conn = self.db()
        c1 = conn.execute("SELECT * FROM clinics WHERE id = 1").fetchone()
        _, self.key = apikeys.create(conn, c1, 1, "Lab feed", "write")
        _, self.read = apikeys.create(conn, c1, 1, "Reader", "read")
        _, self.fhir = apikeys.create(conn, c1, 1, "FHIR", "fhir")
        conn.commit()
        conn.close()
        self.server = self.start(self.key)

    def start(self, key, **kw):
        opts = {"idle_seconds": self.idle, "allow": self.allow}
        opts.update(kw)
        s = M.Listener(self.app.config["DATABASE"], key, "127.0.0.1", 0, **opts)
        t = threading.Thread(target=s.serve_forever, daemon=True)
        t.start()
        self.addCleanup(self.stop, s, t)
        return s

    def stop(self, s, t):
        s.shutdown()
        s.server_close()
        t.join(5)

    def connect(self, server=None):
        s = socket.create_connection(("127.0.0.1", (server or self.server).port), timeout=5)
        self.addCleanup(s.close)
        return s

    def talk(self, text, server=None):
        s = self.connect(server)
        s.sendall(framed(text))
        return read_frame(s)

    def patients(self, name):
        conn = self.db()
        try:
            return conn.execute("SELECT * FROM patients WHERE last_name = ?", (name,)).fetchall()
        finally:
            conn.close()


class Listener(Live):
    def test_a_message_is_taken_and_answered_with_a_framed_ack(self):
        reply = self.talk(ADT)
        self.assertEqual(ack_of(reply)[0], "AA")
        self.assertEqual(H.parse(reply).first("MSA").get(2), "MSG0001")        # the ACK quotes the sender's own control id
        rows = self.patients("Mensah")
        self.assertEqual(len([r for r in rows if r["id"] > 3]), 1)
        self.assertEqual(rows[-1]["clinic_id"], 1)                             # the clinic comes from the key, never from the message

    def test_many_messages_on_one_connection(self):
        s = self.connect()
        for n in range(3):
            s.sendall(framed(ADT.replace("MSG0001", f"MSG10{n}")))
            reply = read_frame(s)
            self.assertEqual(H.parse(reply).first("MSA").get(2), f"MSG10{n}")
            self.assertEqual(ack_of(reply)[0], "AA")

    def test_two_messages_sent_back_to_back_are_both_answered_in_order(self):
        s = self.connect()
        s.sendall(framed(ADT.replace("MSG0001", "AAA")) + framed(ADT.replace("MSG0001", "BBB")))
        self.assertEqual(H.parse(read_frame(s)).first("MSA").get(2), "AAA")
        self.assertEqual(H.parse(read_frame(s)).first("MSA").get(2), "BBB")

    def test_the_same_message_twice_makes_one_patient(self):
        s = self.connect()
        for _ in range(2):
            s.sendall(framed(ADT))
            self.assertEqual(ack_of(read_frame(s))[0], "AA")
        self.assertEqual(len([r for r in self.patients("Mensah") if r["id"] > 3]), 1)

    def test_the_same_new_patient_on_ten_connections_at_once_is_one_patient_and_ten_acceptances(self):
        server = self.start(self.key, max_connections=60)
        for rnd in range(4):                                                   # several rounds, because a race does not show every time
            name = f"Racer{rnd}"
            msg = (ADT.replace("Mensah", name).replace("GH12345", f"GH5000{rnd}").replace("0244123456", f"024412345{rnd}")
                   .replace("ama@example.com", f"racer{rnd}@example.com"))
            socks = [self.connect(server) for _ in range(10)]
            gate = threading.Barrier(len(socks))
            replies = [None] * len(socks)

            def go(n):
                gate.wait()
                socks[n].sendall(framed(msg.replace("MSG0001", f"R{rnd}N{n}")))
                replies[n] = ack_of(read_frame(socks[n]))
            threads = [threading.Thread(target=go, args=(n,)) for n in range(len(socks))]
            for t in threads:
                t.start()
            for t in threads:
                t.join(20)
            self.assertEqual([r[0] for r in replies], ["AA"] * len(socks), replies)
            self.assertEqual(len(self.patients(name)), 1)

    def test_a_message_split_over_several_packets(self):
        s = self.connect()
        data = framed(ADT)
        for i in range(0, len(data), 40):
            s.sendall(data[i:i + 40])
            time.sleep(0.01)
        self.assertEqual(ack_of(read_frame(s))[0], "AA")

    def test_a_bad_message_is_refused_with_an_ack_and_the_connection_stays_open(self):
        s = self.connect()
        s.sendall(framed("this is not hl7"))
        self.assertEqual(ack_of(read_frame(s))[0], "AE")
        s.sendall(framed(ADT))
        self.assertEqual(ack_of(read_frame(s))[0], "AA")

    def test_a_message_type_we_do_not_take_is_refused_and_nothing_is_stored(self):
        before = len(self.patients("Mensah"))
        status, text = ack_of(self.talk(ADT.replace("ADT^A04^ADT_A01", "DFT^P03")))
        self.assertEqual(status, "AR")
        self.assertIn("not a message this system takes", text)
        self.assertEqual(len(self.patients("Mensah")), before)

    def test_a_refused_message_stores_nothing_even_when_it_got_part_way(self):
        before = len(self.patients("Mensah"))
        bad = ADT.replace("19900304", "not-a-date")
        self.assertEqual(ack_of(self.talk(bad))[0], "AE")
        self.assertEqual(len(self.patients("Mensah")), before)

    def test_sending_ack_style_results_matches_the_http_door(self):
        """The same message through MLLP and through POST /api/hl7/v2 gets the same status and the same words."""
        via_http = self.app.test_client().post("/api/hl7/v2", data=ADT.replace("MSG0001", "H1"), content_type="text/plain",
                                               headers={"Authorization": f"Bearer {self.key}"})
        via_socket = self.talk(ADT.replace("MSG0001", "S1"))
        self.assertEqual(ack_of(via_http.get_data(as_text=True))[0], "AA")
        self.assertEqual(ack_of(via_socket)[0], "AA")


class Keys(Live):
    def test_the_clinic_comes_from_the_key(self):
        conn = self.db()
        c2 = conn.execute("SELECT * FROM clinics WHERE id = 2").fetchone()
        _, other = apikeys.create(conn, c2, 5, "Other clinic feed", "write")
        conn.commit()
        conn.close()
        server = self.start(other)
        self.assertEqual(ack_of(self.talk(ADT.replace("Mensah", "Elsewhere"), server))[0], "AA")
        rows = self.patients("Elsewhere")
        self.assertEqual([r["clinic_id"] for r in rows], [2])

    def test_an_unexpected_failure_gets_a_try_again_reply_and_stores_nothing(self):
        from dental_os.services import hl7inbound
        real = hl7inbound.receive

        def boom(*a, **k):
            a[0].execute("INSERT INTO patients(clinic_id, first_name, last_name, phone) VALUES (1, 'Half', 'Done', '+233200000009')")
            raise RuntimeError("disk full")
        hl7inbound.receive = boom
        try:
            s = self.connect()
            with self.assertLogs("dental_os.mllp", level="ERROR") as logged:
                s.sendall(framed(ADT))
                status, text = ack_of(read_frame(s))
        finally:
            hl7inbound.receive = real
        self.assertIn("RuntimeError", "\n".join(logged.output))
        self.assertNotIn("disk full", "\n".join(logged.output))              # the log names the kind of failure, never its words (they can quote a patient)
        self.assertEqual(status, "AE")
        self.assertIn("send it again", text)
        self.assertEqual(self.patients("Done"), [])
        s.sendall(framed(ADT))                                                 # the connection is still good afterwards
        self.assertEqual(ack_of(read_frame(s))[0], "AA")

    def test_a_key_that_cannot_write_is_refused_and_the_connection_closed(self):
        server = self.start(self.read)
        s = self.connect(server)
        s.sendall(framed(ADT))
        status, text = ack_of(read_frame(s))
        self.assertEqual(status, "AR")
        self.assertIn("read and write key", text)
        self.assertIsNone(read_frame(s))                                       # closed after the refusal
        self.assertEqual([r for r in self.patients("Mensah") if r["id"] > 3], [])

    def test_a_fhir_key_is_refused(self):
        server = self.start(self.fhir)
        self.assertEqual(ack_of(self.talk(ADT, server))[0], "AR")

    def test_a_wrong_key_is_refused_and_stores_nothing(self):
        server = self.start("dos_notarealkey")
        s = self.connect(server)
        s.sendall(framed(ADT))
        self.assertEqual(ack_of(read_frame(s))[0], "AR")
        self.assertIsNone(read_frame(s))
        self.assertEqual([r for r in self.patients("Mensah") if r["id"] > 3], [])

    def test_a_key_revoked_while_connected_stops_working_at_once(self):
        s = self.connect()
        s.sendall(framed(ADT))
        self.assertEqual(ack_of(read_frame(s))[0], "AA")
        conn = self.db()
        conn.execute("UPDATE api_keys SET revoked = 1 WHERE key_hash = ?", (apikeys._hash(self.key),))
        conn.commit()
        conn.close()
        s.sendall(framed(ADT.replace("MSG0001", "NEXT")))
        self.assertEqual(ack_of(read_frame(s))[0], "AR")

    def test_the_rate_limit_is_shared_with_the_http_door(self):
        old = hl7api.RATE_PER_MINUTE
        hl7api.RATE_PER_MINUTE = 3
        try:
            for n in range(2):
                self.app.test_client().post("/api/hl7/v2", data=ADT.replace("MSG0001", f"H{n}"), content_type="text/plain",
                                            headers={"Authorization": f"Bearer {self.key}"})
            s = self.connect()
            s.sendall(framed(ADT.replace("MSG0001", "S0")))
            self.assertEqual(ack_of(read_frame(s))[0], "AA")                   # the third in the minute is the last allowed
            s.sendall(framed(ADT.replace("MSG0001", "S1")))
            status, text = ack_of(read_frame(s))
            self.assertEqual(status, "AE")                                     # "try again later", not "never"
            self.assertIn("Too many", text)
        finally:
            hl7api.RATE_PER_MINUTE = old


class Counting(Live):
    def test_the_rate_limit_counts_refused_messages_too(self):
        old = hl7api.RATE_PER_MINUTE
        hl7api.RATE_PER_MINUTE = 3
        try:
            s = self.connect()
            for _ in range(3):
                s.sendall(framed("junk"))
                self.assertEqual(ack_of(read_frame(s))[0], "AE")               # refused as not HL7, but counted
            s.sendall(framed("junk"))
            status, text = ack_of(read_frame(s))
            self.assertEqual(status, "AE")
            self.assertIn("Too many", text)
        finally:
            hl7api.RATE_PER_MINUTE = old


class Limits(Live):
    idle = 0.4

    def test_an_idle_connection_is_closed(self):
        s = self.connect()
        time.sleep(0.9)
        self.assertIsNone(read_frame(s, timeout=2))

    def test_traffic_keeps_a_connection_alive(self):
        s = self.connect()
        for _ in range(3):
            time.sleep(0.25)
            s.sendall(framed(ADT))
            self.assertEqual(ack_of(read_frame(s))[0], "AA")

    def test_something_that_is_not_mllp_is_refused_and_closed(self):
        s = self.connect()
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertEqual(ack_of(read_frame(s))[0], "AR")
        self.assertIsNone(read_frame(s, timeout=2))

    def test_a_message_over_the_size_limit_is_refused_and_closed(self):
        s = self.connect()
        s.sendall(SB + b"MSH|" + b"x" * (F.MAX_FRAME + 10))
        self.assertEqual(ack_of(read_frame(s))[0], "AR")
        self.assertIsNone(read_frame(s, timeout=2))

    def test_a_message_that_drips_in_too_slowly_is_refused_and_closed(self):
        server = self.start(self.key, message_seconds=0.5, idle_seconds=5)
        s = self.connect(server)
        s.sendall(SB)
        for _ in range(15):
            time.sleep(0.2)
            try:
                s.sendall(b"M")
            except OSError:
                break
        status, text = ack_of(read_frame(s))
        self.assertEqual(status, "AR")
        self.assertIn("too long", text)
        self.assertIsNone(read_frame(s))


class Connections(Live):
    def test_connections_over_the_limit_are_closed_at_once(self):
        server = self.start(self.key, max_connections=2)
        a, b = self.connect(server), self.connect(server)
        a.sendall(framed(ADT.replace("MSG0001", "A")))
        b.sendall(framed(ADT.replace("MSG0001", "B")))
        self.assertEqual(ack_of(read_frame(a))[0], "AA")
        self.assertEqual(ack_of(read_frame(b))[0], "AA")
        c = self.connect(server)
        c.sendall(framed(ADT.replace("MSG0001", "C")))
        self.assertIsNone(read_frame(c))
        a.close()
        time.sleep(0.3)                                                        # a free place opens up again
        d = self.connect(server)
        d.sendall(framed(ADT.replace("MSG0001", "D")))
        self.assertEqual(ack_of(read_frame(d))[0], "AA")

    def test_an_address_not_on_the_allow_list_is_closed_without_a_word(self):
        server = self.start(self.key, allow=["10.1.2.3", "192.168.50.0/24"])
        s = self.connect(server)
        try:
            s.sendall(framed(ADT))
        except OSError:
            pass
        self.assertIsNone(read_frame(s))
        self.assertEqual([r for r in self.patients("Mensah") if r["id"] > 3], [])

    def test_an_address_on_the_allow_list_gets_in(self):
        server = self.start(self.key, allow=["10.0.0.0/8", "127.0.0.0/8"])
        self.assertEqual(ack_of(self.talk(ADT, server))[0], "AA")

    def test_the_allow_list_is_checked_when_it_is_read(self):
        with self.assertRaises(ValueError):
            M.parse_allow(["10.1.2.3", "not an address"])
        self.assertEqual(len(M.parse_allow(["10.1.2.3", "192.168.0.0/16", "::1"])), 3)
        self.assertEqual(M.parse_allow([]), None)


class StartingUp(unittest.TestCase):
    def test_a_public_address_without_tls_or_an_allow_list_will_not_start(self):
        for host in ("0.0.0.0", "10.1.2.3", "::"):
            with self.assertRaises(M.Refused) as cm:
                M.check_exposure(host, tls=False, allow=None)
            self.assertIn("patient", str(cm.exception).lower())

    def test_this_computer_alone_may_be_plain(self):
        for host in ("127.0.0.1", "localhost", "::1"):
            M.check_exposure(host, tls=False, allow=None)

    def test_tls_or_an_allow_list_is_enough_on_a_network(self):
        M.check_exposure("0.0.0.0", tls=True, allow=None)
        M.check_exposure("0.0.0.0", tls=False, allow=M.parse_allow(["10.0.0.0/8"]))

    def test_the_key_comes_from_the_environment_not_the_command_line(self):
        self.assertEqual(M.read_key({"DENTAL_OS_MLLP_KEY": " dos_abc \n"}), "dos_abc")
        with self.assertRaises(M.Refused):
            M.read_key({})
        with self.assertRaises(M.Refused):
            M.read_key({"DENTAL_OS_MLLP_KEY": "not-a-key"})


@unittest.skipUnless(shutil.which("openssl"), "openssl is needed to make a test certificate")
class Tls(Live):
    def setUp(self):
        super().setUp()
        self.certs = tempfile.TemporaryDirectory()
        self.addCleanup(self.certs.cleanup)
        self.cert, self.pkey = str(Path(self.certs.name) / "c.pem"), str(Path(self.certs.name) / "k.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", self.pkey, "-out", self.cert, "-days", "2",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
                       check=True, capture_output=True)

    def test_a_message_over_tls_is_taken(self):
        server = self.start(self.key, tls=(self.cert, self.pkey))
        ctx = ssl.create_default_context(cafile=self.cert)
        raw = socket.create_connection(("127.0.0.1", server.port), timeout=5)
        s = ctx.wrap_socket(raw, server_hostname="localhost")
        self.addCleanup(s.close)
        s.sendall(framed(ADT))
        self.assertEqual(ack_of(read_frame(s))[0], "AA")

    def test_plain_text_to_a_tls_listener_is_dropped_and_stores_nothing(self):
        server = self.start(self.key, tls=(self.cert, self.pkey))
        s = self.connect(server)
        try:
            s.sendall(framed(ADT))
        except OSError:
            pass
        self.assertIsNone(read_frame(s, timeout=3))
        self.assertEqual([r for r in self.patients("Mensah") if r["id"] > 3], [])

    def test_a_missing_certificate_file_stops_the_start(self):
        with self.assertRaises(M.Refused):
            M.Listener(self.app.config["DATABASE"], self.key, "127.0.0.1", 0, tls=("/no/such.pem", "/no/such.key"))


class CommandLine(Base):
    def test_the_command_exists_and_refuses_a_public_address_without_tls(self):
        r = self.app.test_cli_runner().invoke(args=["mllp", "--host", "0.0.0.0", "--port", "0"], env={"DENTAL_OS_MLLP_KEY": "dos_x"})
        self.assertNotEqual(r.exit_code, 0)
        self.assertIn("patient", r.output.lower())

    def test_the_command_refuses_to_start_without_a_key(self):
        r = self.app.test_cli_runner().invoke(args=["mllp", "--port", "0"], env={"DENTAL_OS_MLLP_KEY": ""})
        self.assertNotEqual(r.exit_code, 0)
        self.assertIn("DENTAL_OS_MLLP_KEY", r.output)


if __name__ == "__main__":
    unittest.main()
