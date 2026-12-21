"""Version 0.76: HL7 v2 messages, the pipe-and-hat format that hospital systems, laboratory machines and pharmacy systems use to talk
to each other. This module only reads and writes the text; it touches no database and no network, so it is easy to test.

What it does: reads any v2.3 to v2.8 message (the separators it declares are honoured, the escape sequences are undone, repeats and
components are kept), builds messages with the escapes done for you, answers with an ACK, turns an inbound ADT message (a patient
registered or updated) into the fields Dental OS keeps, and builds the messages Dental OS sends out: ADT^A04 for a patient,
SIU^S12 for an appointment, and ORU^R01 for results.

What it does not do: it does not decide who may send a message or store anything. The caller does that. Messages from the wild
are strange, so every limit is checked: size, number of segments, a missing MSH, an unknown version. A bad message raises
Hl7Error with a code that maps to the ACK a sender expects (AE for an error in the message, AR for a message we will not take)."""
import datetime
import re

SUPPORTED_VERSIONS = ("2.3", "2.3.1", "2.4", "2.5", "2.5.1", "2.6", "2.7", "2.7.1", "2.8")
OUR_VERSION = "2.5.1"
MAX_BYTES = 256 * 1024
MAX_SEGMENTS = 2000
PATIENT_EVENTS = ("A01", "A04", "A08", "A28", "A31")      # admit, register, update, add person, update person
SEGMENT_NAME = re.compile(r"^[A-Z][A-Z0-9]{2}$")


class Hl7Error(Exception):
    """code is the ACK code to send back: 'AE' (error in the message) or 'AR' (rejected, not something we take)."""

    def __init__(self, text, code="AE"):
        super().__init__(text)
        self.text, self.code = text, code


class Separators:
    def __init__(self, field="|", comp="^", rep="~", esc="\\", sub="&"):
        self.field, self.comp, self.rep, self.esc, self.sub = field, comp, rep, esc, sub

    @property
    def encoding(self):
        return self.comp + self.rep + self.esc + self.sub


# ---------------------------------------------------------------------------------------------------------- escapes
def unescape(text, sep):
    """Undo \\F\\ \\S\\ \\T\\ \\R\\ \\E\\ (the separators themselves), \\.br\\ (a line break) and \\Xhh..\\ (hex bytes). Other escapes
    (highlighting, character sets) are dropped, as the standard allows a receiver to do."""
    if sep.esc not in text:
        return text
    table = {"F": sep.field, "S": sep.comp, "T": sep.sub, "R": sep.rep, "E": sep.esc}
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch != sep.esc:
            out.append(ch)
            i += 1
            continue
        j = text.find(sep.esc, i + 1)
        if j < 0:                                           # an escape that never closes: keep the text, do not guess
            out.append(text[i:])
            break
        code = text[i + 1:j]
        if code in table:
            out.append(table[code])
        elif code == ".br":
            out.append("\n")
        elif code[:1] == "X" and len(code) > 1 and len(code) % 2 == 1:
            try:
                out.append(bytes.fromhex(code[1:]).decode("utf-8", "replace"))
            except ValueError:
                pass
        i = j + 1
    return "".join(out)


def escape(text, sep=None):
    """Make a value safe to put in a field: the separators and line breaks are written as escape sequences."""
    sep = sep or Separators()
    s = "" if text is None else str(text)
    s = s.replace(sep.esc, sep.esc + "E" + sep.esc)
    for ch, code in ((sep.field, "F"), (sep.comp, "S"), (sep.sub, "T"), (sep.rep, "R")):
        s = s.replace(ch, sep.esc + code + sep.esc)
    return s.replace("\r\n", sep.esc + ".br" + sep.esc).replace("\n", sep.esc + ".br" + sep.esc).replace("\r", sep.esc + ".br" + sep.esc)


# ---------------------------------------------------------------------------------------------------------- reading
class Segment:
    def __init__(self, name, fields, sep):
        self.name, self._f, self.sep = name, fields, sep    # fields are raw text, 1-based through get()

    def raw(self, n):
        return self._f[n - 1] if 1 <= n <= len(self._f) else ""

    def reps(self, n):
        """The repeats of field n, each a list of components (still with sub-components joined, as text, unescaped)."""
        raw = self.raw(n)
        if raw == "":
            return []
        return [[unescape(c, self.sep) for c in rep.split(self.sep.comp)] for rep in raw.split(self.sep.rep)]

    def comps(self, n):
        r = self.reps(n)
        return r[0] if r else []

    def get(self, n, comp=1):
        c = self.comps(n)
        return c[comp - 1] if 1 <= comp <= len(c) else ""


class Message:
    def __init__(self, segments, sep):
        self.segments, self.sep = segments, sep

    def first(self, name):
        for s in self.segments:
            if s.name == name:
                return s
        return None

    def all(self, name):
        return [s for s in self.segments if s.name == name]

    @property
    def msh(self):
        return self.segments[0]

    @property
    def type(self):
        return self.msh.get(9, 1)

    @property
    def event(self):
        return self.msh.get(9, 2)

    @property
    def control_id(self):
        return self.msh.get(10)

    @property
    def version(self):
        return self.msh.get(12)


def parse(data):
    """Read one HL7 v2 message from bytes or text. Raises Hl7Error when it is not a usable message."""
    if isinstance(data, bytes):
        if len(data) > MAX_BYTES:
            raise Hl7Error("The message is too large.", "AR")
        data = data.decode("utf-8", "replace")
    elif len(data) > MAX_BYTES:
        raise Hl7Error("The message is too large.", "AR")
    text = data.strip("\x0b\x1c \t\r\n")                    # drop MLLP framing bytes and surrounding blanks
    lines = [ln for ln in re.split(r"\r\n|\r|\n", text) if ln.strip()]
    if not lines or not lines[0].startswith("MSH") or len(lines[0]) < 8:
        raise Hl7Error("The message must start with an MSH segment.")
    if len(lines) > MAX_SEGMENTS:
        raise Hl7Error("The message has too many segments.", "AR")
    fs = lines[0][3]
    if fs.isalnum() or fs in "\r\n":
        raise Hl7Error("The MSH segment does not declare a field separator.")
    head = lines[0].split(fs)
    enc = head[1] if len(head) > 1 else ""
    if len(enc) < 4 or fs in enc or len(set(enc[:4])) < 4:
        raise Hl7Error("The MSH encoding characters are missing or repeat each other.")
    sep = Separators(fs, enc[0], enc[1], enc[2], enc[3])
    segs = []
    for i, ln in enumerate(lines):
        parts = ln.split(fs)
        name = parts[0]
        if not SEGMENT_NAME.match(name):
            raise Hl7Error(f"Segment {i + 1} has no valid name.")
        if i == 0:                                          # MSH-1 is the separator itself, so the numbering shifts by one
            fields = [fs] + parts[1:]
        else:
            fields = parts[1:]
        segs.append(Segment(name, fields, sep))
    msg = Message(segs, sep)
    if msg.type == "":
        raise Hl7Error("MSH-9, the message type, is missing.")
    ver = msg.version
    if ver and ver not in SUPPORTED_VERSIONS:
        raise Hl7Error(f"HL7 version {ver} is not supported here.", "AR")
    if not msg.control_id:
        raise Hl7Error("MSH-10, the message control id, is missing.")
    return msg


# ---------------------------------------------------------------------------------------------------------- times
def to_iso_date(ts):
    """HL7 date 'YYYYMMDD' (or longer) to 'YYYY-MM-DD'. Returns None for empty, raises Hl7Error for nonsense."""
    t = (ts or "").strip()
    if not t:
        return None
    if not re.match(r"^\d{8}", t):
        raise Hl7Error(f"'{ts}' is not a date with year, month and day.")
    d = t[:8]
    try:
        datetime.date(int(d[:4]), int(d[4:6]), int(d[6:8]))
    except ValueError:
        raise Hl7Error(f"'{ts}' is not a real date.") from None
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def to_hl7_ts(iso, seconds=False):
    """'2026-11-03 09:30' or '2026-11-03T09:30:00' to '202611030930' (or with seconds)."""
    t = re.sub(r"[-:T ]", "", (iso or "").strip())[:14]
    if len(t) < 8:
        return ""
    t = t.ljust(14, "0") if seconds else t[:12].ljust(12, "0")
    return t


def now_ts(now=None):
    return (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y%m%d%H%M%S")


# ---------------------------------------------------------------------------------------------------------- writing
def _field(value, sep):
    """A value in a field: a list is components, a tuple of lists is repeats. Everything is escaped."""
    if isinstance(value, tuple):
        return sep.rep.join(_field(v, sep) for v in value)
    if isinstance(value, list):
        return sep.comp.join(_field(v, sep) for v in value)
    return escape(value, sep)


def segment(name, *fields, sep=None):
    """segment('PID', '', '', ['123', '', '', 'KS', 'MR'], ...) -> 'PID|||123^^^KS^MR|...'. Trailing blanks are trimmed."""
    sep = sep or Separators()
    vals = [_field(f, sep) for f in fields]
    while vals and vals[-1] == "":
        vals.pop()
    return sep.field.join([name] + vals)


def segment_at(name, positions, sep=None):
    """Like segment(), but by field number: segment_at('SCH', {2: '17', 9: '30'}). Safer than counting commas in a long segment."""
    top = max(positions) if positions else 0
    return segment(name, *[positions.get(i, "") for i in range(1, top + 1)], sep=sep)


def _msh(sender, receiver, mtype, event, control_id, now=None, version=OUR_VERSION, processing="P"):
    s = Separators()
    return (f"MSH|{s.encoding}|{escape(sender[0])}|{escape(sender[1])}|{escape(receiver[0])}|{escape(receiver[1])}|{now_ts(now)}||"
            f"{mtype}^{event}^{mtype}_{event}|{escape(control_id)}|{processing}|{version}||||||UNICODE UTF-8")      # MSH-18: the text is UTF-8


def join(segments):
    return "\r".join(segments) + "\r"


ERR_CODES = {"AE": ("207", "Application internal error"), "AR": ("200", "Unsupported message type")}     # HL7 table 0357


def _err(code, text):
    """The ERR segment (HL7 2.5.1 layout) that carries the whole explanation; MSA-3 is only 80 characters long."""
    if code == "AA" or not text:
        return []
    num, name = ERR_CODES[code]
    return [segment_at("ERR", {3: [num, name, "HL70357"], 4: "E", 7: text[:300]})]


def ack(msg, code="AA", text="", sender=("DENTALOS", "DENTALOS"), now=None, control_id=None):
    """The reply a sender waits for. code: AA accepted, AE error in the message, AR rejected. Echoes the sender's control id in MSA-2.
    The text goes in MSA-3 (cut to 80 characters) and, for AE and AR, in full in ERR-7."""
    if code not in ("AA", "AE", "AR"):
        raise ValueError("code must be AA, AE or AR")
    m = msg.msh
    return join([
        _msh(sender, (m.get(3), m.get(4)), "ACK", msg.event or "", control_id or f"ACK{msg.control_id}"[:20], now),
        segment("MSA", code, msg.control_id, text[:80]),
    ] + _err(code, text))


def nack(text, code="AR", sender=("DENTALOS", "DENTALOS"), now=None):
    """An ACK for a message we could not even read (so there is no control id to echo)."""
    return join([_msh(sender, ("", ""), "ACK", "", "NACK", now), segment("MSA", code, "", text[:80])] + _err(code, text))


# ---------------------------------------------------------------------------------------------------------- inbound ADT
def patient_from_adt(msg):
    """Fields of a registered or updated patient from an ADT message: mrn, family, given, dob, gender, phone, email, address.
    Only the events in PATIENT_EVENTS are taken. Names are required; the rest are optional."""
    if msg.type != "ADT" or msg.event not in PATIENT_EVENTS:
        raise Hl7Error(f"{msg.type}^{msg.event} is not a message this system takes. It takes ADT {', '.join(PATIENT_EVENTS)}.", "AR")
    pid = msg.first("PID")
    if pid is None:
        raise Hl7Error("The PID segment (the patient) is missing.")
    ids = pid.reps(3) or pid.reps(2)
    mrn = ids[0][0] if ids and ids[0] else ""
    names = pid.reps(5)
    family = names[0][0] if names and names[0] else ""
    given = names[0][1] if names and len(names[0]) > 1 else ""
    if not family.strip() or not given.strip():
        raise Hl7Error("The patient's family and given names (PID-5) are both needed.")
    sex = pid.get(8).strip().upper()
    gender = {"F": "Female", "M": "Male"}.get(sex, "")
    phone = ""
    for rep in pid.reps(13):
        if rep and rep[0].strip():
            phone = rep[0].strip()
            break
    email = ""
    for rep in pid.reps(13):
        if len(rep) > 3 and "@" in rep[3]:
            email = rep[3].strip()
            break
    addr = pid.reps(11)
    address = ", ".join(p.strip() for p in (addr[0][:4] if addr else []) if p.strip())
    return {
        "mrn": mrn.strip(), "family": family.strip(), "given": given.strip(), "dob": to_iso_date(pid.get(7)), "gender": gender,
        "phone": phone, "email": email, "address": address, "event": msg.event,
    }


# ---------------------------------------------------------------------------------------------------------- inbound ORU, ORM, SIU
MAX_VALUE = 2000
RESULT_STATUS = {"F": "final", "C": "corrected", "P": "preliminary", "R": "preliminary", "X": "cancelled"}
ORDER_CONTROLS = ("NW", "CA", "XO", "DC")
APPOINTMENT_EVENTS = ("S12", "S14", "S15", "S26")
PRIORITIES = {"S": "urgent", "STAT": "urgent", "A": "high", "T": "high"}       # table 0485: R routine and everything else is normal
TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof", "professor", "doctor"}
_TS = re.compile(r"^(\d{4})(\d{2})(\d{2})(?:(\d{2})(?:(\d{2})(?:(\d{2})(?:\.\d+)?)?)?)?\s*(?:([+-])(\d{2})(\d{2}))?$")


def parse_ts(ts):
    """HL7 date and time to ('YYYY-MM-DD HH:MM', offset in minutes or None). Empty gives (None, None). The time zone is returned,
    not applied, because only the caller knows the clinic's own."""
    t = (ts or "").strip()
    if not t:
        return None, None
    m = _TS.match(t)
    if not m:
        raise Hl7Error(f"'{ts}' is not a date and time.")
    y, mo, d, h, mi, _s, sign, oh, om = m.groups()
    try:
        datetime.datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0))
    except ValueError:
        raise Hl7Error(f"'{ts}' is not a real date and time.") from None
    off = None
    if sign:
        off = (int(oh) * 60 + int(om)) * (1 if sign == "+" else -1)
    return f"{y}-{mo}-{d} {h or '00'}:{mi or '00'}", off


def _when(ts):
    return parse_ts(ts)[0]


def name_tokens(text):
    """The words of a person's name without titles, lower case, so 'Dr Kofi Boateng' and 'Boateng^Kofi' compare equal."""
    return frozenset(w for w in re.split(r"[^\w]+", (text or "").casefold()) if w and w not in TITLES)


def _patient_ref(msg):
    """Who the message is about: the id the sender uses (PID-3), the assigning authority, the names and the birthday. The names and
    birthday are not stored; the caller checks them against the record the id points to, so a wrong id never lands on someone else."""
    pid = msg.first("PID")
    if pid is None:
        raise Hl7Error("The PID segment (the patient) is missing.")
    ids = pid.reps(3) or pid.reps(2)
    first = ids[0] if ids else []
    mrn = first[0].strip() if first else ""
    if not mrn:
        raise Hl7Error("The patient's id (PID-3) is needed so the right patient is found.")
    names = pid.reps(5)
    family = names[0][0].strip() if names and names[0] else ""
    given = names[0][1].strip() if names and len(names[0]) > 1 else ""
    if not family:
        raise Hl7Error("The patient's family name (PID-5) is needed so we can check it is the right patient.")
    return {"mrn": mrn, "authority": first[3].strip() if len(first) > 3 else "", "family": family, "given": given,
            "dob": to_iso_date(pid.get(7))}


def _text(seg, n):
    """Field n as plain text: repeats on separate lines, components joined by a space."""
    return "\n".join(" ".join(c for c in rep if c) for rep in seg.reps(n)).strip()


def _obx_value(obx):
    kind = obx.get(2).strip().upper()
    if kind in ("ED", "RP"):
        return f"({kind} attachment not stored)"
    reps = obx.reps(5)
    if kind in ("CE", "CWE", "CNE", "CF"):
        out = [(r[1] if len(r) > 1 and r[1] else (r[0] if r else "")) for r in reps]
    elif kind == "SN":
        out = ["".join(r) for r in reps]
    else:
        out = [r[0] if r else "" for r in reps]
    return "\n".join(out).strip()[:MAX_VALUE]


def result_from_oru(msg):
    """Results from an ORU^R01 message: {'patient': {...}, 'results': [one dict per OBX]}. Each result carries the order numbers
    (placer, filler), the panel (OBR-4), the test code and name, the value, units, range, flag, and its status. A NTE segment belongs
    to the result above it. Every result needs a code and a known status, because the status decides whether it may replace one."""
    if msg.type != "ORU" or msg.event != "R01":
        raise Hl7Error(f"{msg.type}^{msg.event} is not a message this system takes here. It takes ORU^R01.", "AR")
    patient = _patient_ref(msg)
    results, obr, last = [], {"placer": "", "filler": "", "panel_code": "", "panel_name": "", "at": None}, None
    for s in msg.segments:
        if s.name == "OBR":
            panel = s.comps(4)
            code = panel[0].strip() if panel else ""
            name = panel[1].strip() if len(panel) > 1 else ""
            obr = {"placer": s.get(2).strip(), "filler": s.get(3).strip(), "panel_code": code[:60], "panel_name": (name or code)[:120],
                   "at": _when(s.get(7))}
            last = None
        elif s.name == "OBX":
            ident = s.comps(3)
            code = ident[0].strip() if ident else ""
            if not code:
                raise Hl7Error(f"OBX {s.get(1) or len(results) + 1}: the test code (OBX-3) is needed.")
            letter = s.get(11).strip().upper()
            if not letter:
                raise Hl7Error(f"OBX {s.get(1) or len(results) + 1}: the result status (OBX-11) is needed: F, C, P or X.")
            if letter not in RESULT_STATUS:
                raise Hl7Error(f"OBX {s.get(1) or len(results) + 1}: '{letter}' is not a result status this system knows. Use F, C, P or X.")
            units = s.comps(6)
            last = {
                "placer": obr["placer"][:60], "filler": obr["filler"][:60], "panel_code": obr["panel_code"], "panel_name": obr["panel_name"],
                "set_id": s.get(1).strip()[:10], "code": code[:60], "name": (ident[1].strip() if len(ident) > 1 and ident[1].strip() else code)[:120],
                "value": _obx_value(s), "units": ((units[0] or (units[1] if len(units) > 1 else "")).strip() if units else "")[:30],
                "range": s.get(7).strip()[:60], "flag": s.get(8).strip().upper()[:10], "status": letter, "status_word": RESULT_STATUS[letter],
                "observed_at": _when(s.get(14)) or _when(s.get(19)) or obr["at"], "note": "",
            }
            results.append(last)
        elif s.name == "NTE" and last is not None:
            text = _text(s, 3)
            if text:
                last["note"] = (last["note"] + " " + text).strip()[:MAX_VALUE]
    if not results:
        raise Hl7Error("The message has no results in it (no OBX segments).")
    return {"patient": patient, "results": results}


def order_from_orm(msg):
    """An order from an ORM^O01 message: the control (NW new, CA cancel, XO change, DC discontinue), the order numbers, what is
    wanted (OBR-4), how urgent (ORC-7, table 0485), who ordered it, why, and any comments. A cancellation does not need to say what
    the order was."""
    if msg.type != "ORM" or msg.event != "O01":
        raise Hl7Error(f"{msg.type}^{msg.event} is not a message this system takes here. It takes ORM^O01.", "AR")
    patient = _patient_ref(msg)
    orc, obr = msg.first("ORC"), msg.first("OBR")
    if orc is None:
        raise Hl7Error("The ORC segment (the order) is missing.")
    control = orc.get(1).strip().upper()
    if control not in ORDER_CONTROLS:
        raise Hl7Error(f"'{control}' is not an order control this system takes. Use {', '.join(ORDER_CONTROLS)}.")
    placer = orc.get(2).strip() or (obr.get(2).strip() if obr is not None else "")
    if not placer:
        raise Hl7Error("The order number (ORC-2) is needed so the same order is found next time.")
    service = obr.comps(4) if obr is not None else []
    code = service[0].strip() if service else ""
    name = (service[1].strip() if len(service) > 1 else "") or code
    if not code and not name and control in ("NW", "XO"):
        raise Hl7Error("What is being ordered (OBR-4) is needed.")
    letter = orc.get(7, 6).strip().upper() or (obr.get(27, 6).strip().upper() if obr is not None else "")
    by = orc.comps(12)
    ordered_by = " ".join(p.strip() for p in by[1:3] if p.strip()) or (by[0].strip() if by else "")
    reason = ""
    if obr is not None:
        r = obr.comps(31)
        reason = ((r[1] if len(r) > 1 and r[1] else (r[0] if r else "")) or "").strip()
    notes = " ".join(t for t in (_text(n, 3) for n in msg.all("NTE")) if t)
    return {"patient": patient, "control": control, "placer": placer[:60], "filler": (orc.get(3).strip())[:60], "service_code": code[:60],
            "service_name": name[:120], "priority": PRIORITIES.get(letter, "normal"), "ordered_by": ordered_by[:120],
            "reason": reason[:300], "note": notes[:1000], "ordered_at": _when(orc.get(9)), "requested_for": _when(orc.get(7, 4))}


def _duration(s, units_field, length_field):
    raw = s.get(length_field).strip()
    if not raw:
        return None
    try:
        n = float(raw)
    except ValueError:
        raise Hl7Error(f"'{raw}' is not a length of time in minutes.") from None
    unit = s.get(units_field).strip().upper()
    mult = 60 if unit in ("H", "HR", "HRS", "HOUR", "HOURS") else 1
    return int(round(n * mult))


def appointment_from_siu(msg):
    """An appointment from an SIU message (S12 new, S14 changed, S15 cancelled, S26 patient did not come). For S12 and S14: the
    sender's appointment id, the start (and its time zone offset if it had one), the length in minutes, the dentist, the chair, and
    why. For S15 and S26 only the id is needed. The dentist and chair are returned as the sender wrote them; the caller matches
    them to this clinic's own."""
    if msg.type != "SIU" or msg.event not in APPOINTMENT_EVENTS:
        raise Hl7Error(f"{msg.type}^{msg.event} is not a message this system takes here. It takes SIU {', '.join(APPOINTMENT_EVENTS)}.", "AR")
    patient = _patient_ref(msg)
    sch = msg.first("SCH")
    if sch is None:
        raise Hl7Error("The SCH segment (the appointment) is missing.")
    appt_id = sch.get(2).strip() or sch.get(1).strip()
    if not appt_id:
        raise Hl7Error("The appointment id (SCH-1 or SCH-2) is needed so the same appointment is found next time.")
    out = {"patient": patient, "event": msg.event, "appt_id": appt_id[:80], "start": None, "utc_offset": None, "duration": None,
           "provider": "", "chair": "", "category": "", "note": ""}
    if msg.event in ("S15", "S26"):
        return out
    resources = [s for s in msg.segments if s.name in ("AIS", "AIG", "AIP", "AIL")]
    ts = sch.get(11, 4).strip()
    if not ts:
        for s in resources:
            ts = s.get({"AIS": 4, "AIG": 6, "AIP": 6, "AIL": 6}[s.name]).strip()
            if ts:
                break
    out["start"], out["utc_offset"] = parse_ts(ts)
    if not out["start"]:
        raise Hl7Error("The start time (SCH-11) is needed.")
    out["duration"] = _duration(sch, 10, 9)
    if out["duration"] is None:
        for s in resources:
            if s.name in ("AIP", "AIG"):
                out["duration"] = _duration(s, 10, 9)
            elif s.name == "AIS":
                out["duration"] = _duration(s, 9, 8)
            if out["duration"] is not None:
                break
    if not out["duration"] or out["duration"] <= 0:
        raise Hl7Error("The length of the appointment (SCH-9, in minutes) is needed.")
    aip = msg.first("AIP")
    who = aip.comps(3) if aip is not None else []
    out["provider"] = " ".join(p.strip() for p in who[1:4] if p.strip()) or (who[0].strip() if who else "")
    if not out["provider"]:
        raise Hl7Error("The dentist (AIP-3) is needed.")
    ail = msg.first("AIL")
    where = ail.comps(3) if ail is not None else []
    out["chair"] = next((p.strip() for p in where[:3] if p.strip()), "")
    why = sch.comps(7)
    out["category"] = ((why[1] if len(why) > 1 and why[1] else (why[0] if why else "")) or "").strip()[:60]
    out["note"] = " ".join(t for t in (_text(n, 3) for n in msg.all("NTE")) if t)[:500]
    return out


# ---------------------------------------------------------------------------------------------------------- outbound
def _pid(patient, clinic_code):
    """PID from a patients row (anything that answers p['key'])."""
    mrn = str(patient["id"])
    phones = []
    if patient["phone"]:
        phones.append([patient["phone"], "PRN", "PH"])
    if patient["email"]:
        phones.append(["", "NET", "Internet", patient["email"]])
    sex = {"Female": "F", "Male": "M"}.get(patient["gender"], "U")
    return segment(
        "PID", "1", "", [mrn, "", "", clinic_code, "MR"], "", [patient["last_name"], patient["first_name"]], "",
        to_hl7_ts(patient["dob"] or "")[:8], sex, "", "", [patient["address"] or ""], "", tuple(phones) if phones else "")


def adt_a04(patient, clinic, control_id, now=None, event="A04", processing="P"):
    """A patient registered (ADT^A04) or updated (ADT^A08), for another system to take in. processing 'T' marks a test message,
    which receivers are told not to file (HL7 table 0103)."""
    if event not in ("A04", "A08"):
        raise ValueError("event must be A04 or A08")
    code = f"CLINIC{clinic['id']}"
    return join([
        _msh(("DENTALOS", clinic["name"]), ("", ""), "ADT", event, control_id, now, processing=processing),
        segment("EVN", event, now_ts(now)),
        _pid(patient, code),
        segment("PV1", "1", "O"),
    ])


# A stay in hospital (version 0.220). ADT^A01 admit, A02 transfer (a bed or a ward), A03 discharge.
STAY_EVENTS = {"A01": "admitted", "A02": "moved to another bed or ward", "A03": "discharged"}
PATIENT_CLASS = {"inpatient": "I", "day_case": "I", "emergency": "E"}        # HL7 table 0004 (an outpatient visit sends nothing)
# How the person left, in HL7 table 0112 (the UB-04 codes). Leaving without being seen or leaving early has no honest code, so it is left empty.
DISCHARGE_CODE = {"home": "01", "referred": "05", "transferred": "02", "admitted": "09", "left_against_advice": "07",
                  "left_without_being_seen": "", "left_early": "", "died": "20"}


def _place(ward, bed):
    return [ward or "", "", bed or ""] if (ward or bed) else ""


def adt_visit(event, patient, clinic, visit, control_id, now=None, processing="P"):
    """A person admitted (A01), moved (A02) or sent home (A03). `visit` is a dict with visit_id, visit_type, ward, bed, arrived_at, at, and for
    a move prior_ward and prior_bed, and for a discharge ended_at and disposition. Names, places and times only: never why they came,
    the note, the place a member of staff typed or the triage level."""
    if event not in STAY_EVENTS:
        raise ValueError("event must be one of " + ", ".join(STAY_EVENTS))
    cls = PATIENT_CLASS.get(visit.get("visit_type"))
    if not cls:
        raise ValueError("Only an inpatient, day case or emergency visit has a stay to report.")
    if event == "A03" and not visit.get("ended_at"):
        raise ValueError("A discharge needs the time the person left.")
    code = f"CLINIC{clinic['id']}"
    at = to_hl7_ts(visit.get("at") or visit.get("arrived_at") or "")
    left = to_hl7_ts(visit.get("ended_at") or "") if event == "A03" else ""
    fields = {1: "1", 2: cls, 3: _place(visit.get("ward"), visit.get("bed")), 19: str(visit.get("visit_id") or ""),
              44: to_hl7_ts(visit.get("arrived_at") or "")}
    if visit.get("provider"):
        fields[7] = ["", visit["provider"]]
    if event == "A02":
        fields[6] = _place(visit.get("prior_ward"), visit.get("prior_bed"))
    if event == "A03":
        fields[36] = DISCHARGE_CODE.get(visit.get("disposition") or "", "")
        fields[45] = left
    return join([
        _msh(("DENTALOS", clinic["name"]), ("", ""), "ADT", event, control_id, now, processing=processing),
        segment_at("EVN", {1: event, 2: now_ts(now), 6: left or at}),
        _pid(patient, code),
        segment_at("PV1", fields),
    ])


SIU_EVENTS = {"S12": "new booking", "S14": "changed", "S15": "cancelled", "S26": "patient did not come"}
SIU_STATUS = {"scheduled": "Booked", "complete": "Complete", "cancelled": "Cancelled", "missed": "Noshow",
              "planned": "Pending", "unscheduled": "Pending", "asap": "Waitlist"}          # HL7 table 0278 (filler status)


def siu_status(status, break_reason=None):
    """Our appointment status (and, for a broken one, why) to the HL7 filler status and the SIU event that reports it."""
    key = break_reason if status == "broken" else status
    return SIU_STATUS.get(key, "Pending"), {"cancelled": "S15", "missed": "S26"}.get(key)


def siu_s12(appt, patient, clinic, provider_name, control_id, now=None, event="S12"):
    """An appointment (SIU^S12 booked, S14 changed, S15 cancelled, S26 did not come): who, when, how long, with whom.
    appt is anything that answers a['key'] for id, duration_min, category, status, break_reason and start_at."""
    if event not in SIU_EVENTS:
        raise ValueError("event must be one of " + ", ".join(SIU_EVENTS))
    code = f"CLINIC{clinic['id']}"
    dur = str(appt["duration_min"])
    filler, _ = siu_status(appt["status"], appt["break_reason"] if "break_reason" in appt.keys() else None)
    return join([
        _msh(("DENTALOS", clinic["name"]), ("", ""), "SIU", event, control_id, now),
        segment_at("SCH", {1: [str(appt["id"])], 2: [str(appt["id"]), "DENTALOS"], 7: [appt["category"] or "Consultation"], 9: dur, 10: ["MIN"],
                           25: [filler]}),
        _pid(patient, code),
        segment_at("AIP", {1: "1", 2: "A", 3: ["", provider_name or ""], 6: to_hl7_ts(appt["start_at"] or ""), 9: dur, 10: ["MIN"]}),
    ])


def oru_r01(patient, clinic, observations, control_id, now=None):
    """Results (ORU^R01). observations: a list of dicts with code, name, value, units (optional), flag (optional), when (optional).
    A value that is a number goes out as NM, anything else as ST."""
    code = f"CLINIC{clinic['id']}"
    out = [
        _msh(("DENTALOS", clinic["name"]), ("", ""), "ORU", "R01", control_id, now),
        _pid(patient, code),
        segment("OBR", "1", "", "", ["DENTALOS", "Results"], "", "", now_ts(now)),
    ]
    for i, o in enumerate(observations, 1):
        val = o.get("value")
        vtype = "NM" if isinstance(val, (int, float)) and not isinstance(val, bool) else "ST"
        out.append(segment_at("OBX", {1: str(i), 2: vtype, 3: [o["code"], o.get("name", "")], 5: val if val is not None else "",
                                      6: o.get("units", ""), 8: o.get("flag", ""), 11: "F",
                                      14: to_hl7_ts(o.get("when", ""), seconds=True)}))
    return join(out)
