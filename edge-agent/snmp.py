"""A small, dependency-free SNMP v2c reader (GET and WALK) — enough to watch OLTs.

Only reads: it never sends SET. Values are decoded to Python ints/strings. Used by apps.ops.olt.
"""
import random
import socket

TIMEOUT = 3.0


# ----------------------------------------------------------------------------------------------- BER encoding
def _len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag, body):
    return bytes([tag]) + _len(len(body)) + body


def _int(v):
    b = v.to_bytes(max(1, (v.bit_length() + 8) // 8), "big", signed=True)
    return _tlv(0x02, b)


def _oid(oid):
    parts = [int(x) for x in oid.strip(".").split(".")]
    if len(parts) < 2:
        raise ValueError(f"Bad OID: {oid}")
    out = bytearray([40 * parts[0] + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.insert(0, 0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(chunk)
    return _tlv(0x06, bytes(out))


def build_request(community, oids, pdu=0xA0, request_id=None):
    rid = request_id if request_id is not None else random.randint(1, 2**30)
    binds = b"".join(_tlv(0x30, _oid(o) + b"\x05\x00") for o in oids)
    pdu_body = _int(rid) + _int(0) + _int(0) + _tlv(0x30, binds)
    msg = _int(1) + _tlv(0x04, community.encode()) + _tlv(pdu, pdu_body)  # version 1 = SNMPv2c
    return _tlv(0x30, msg), rid


# ----------------------------------------------------------------------------------------------- BER decoding
def _read(buf, i):
    tag = buf[i]
    i += 1
    n = buf[i]
    i += 1
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(buf[i:i + k], "big")
        i += k
    return tag, buf[i:i + n], i + n


def _decode_oid(b):
    parts = [b[0] // 40, b[0] % 40]
    v = 0
    for x in b[1:]:
        v = (v << 7) | (x & 0x7F)
        if not x & 0x80:
            parts.append(v)
            v = 0
    return ".".join(map(str, parts))


def _value(tag, body):
    if tag == 0x02:
        return int.from_bytes(body, "big", signed=True) if body else 0
    if tag in (0x41, 0x42, 0x43, 0x46):  # Counter32, Gauge32, TimeTicks, Counter64
        return int.from_bytes(body, "big")
    if tag == 0x04:
        try:
            return body.decode()
        except UnicodeDecodeError:
            return body.hex(":")
    if tag == 0x06:
        return _decode_oid(body)
    if tag == 0x40:
        return ".".join(str(x) for x in body)
    if tag in (0x80, 0x81, 0x82):  # noSuchObject / noSuchInstance / endOfMibView
        return None
    return None


def parse_response(data, request_id=None):
    """Returns [(oid, value, end_of_mib)]; raises SnmpError on SNMP errors."""
    tag, msg, _ = _read(data, 0)
    if tag != 0x30:
        raise SnmpError("Not an SNMP answer")
    i = 0
    _, _ver, i = _read(msg, i)
    _, _comm, i = _read(msg, i)
    ptag, pdu, _ = _read(msg, i)
    if ptag != 0xA2:
        raise SnmpError("Unexpected SNMP answer")
    j = 0
    _, rid, j = _read(pdu, j)
    if request_id is not None and int.from_bytes(rid, "big", signed=True) != request_id:
        raise SnmpError("Answer to a different request")
    _, err, j = _read(pdu, j)
    _, _idx, j = _read(pdu, j)
    if int.from_bytes(err, "big") != 0:
        raise SnmpError(f"The OLT answered with SNMP error {int.from_bytes(err, 'big')}")
    _, binds, _ = _read(pdu, j)
    out, k = [], 0
    while k < len(binds):
        _, vb, k = _read(binds, k)
        _, oid, m = _read(vb, 0)
        vtag, vbody, _ = _read(vb, m)
        out.append((_decode_oid(oid), _value(vtag, vbody), vtag == 0x82))
    return out


class SnmpError(Exception):
    pass


# ----------------------------------------------------------------------------------------------- client
class SnmpClient:
    def __init__(self, host, port=161, community="public", timeout=TIMEOUT, retries=1):
        self.addr = (host, int(port))
        self.community = community
        self.timeout = timeout
        self.retries = retries

    def _ask(self, oids, pdu):
        msg, rid = build_request(self.community, oids, pdu)
        last = None
        for _ in range(self.retries + 1):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(self.timeout)
            try:
                s.sendto(msg, self.addr)
                data, _ = s.recvfrom(65535)
                return parse_response(data, rid)
            except socket.timeout as exc:
                last = exc
            except OSError as exc:
                raise SnmpError(f"Can't reach {self.addr[0]}:{self.addr[1]} ({exc})") from exc
            finally:
                s.close()
        raise SnmpError(f"No answer from {self.addr[0]}:{self.addr[1]} — check the port forward and SNMP community") from last

    def get(self, *oids):
        return {o: v for o, v, _ in self._ask(list(oids), 0xA0)}

    def walk(self, base, limit=4096):
        base = base.strip(".")
        cur, out = base, []
        while len(out) < limit:
            rows = self._ask([cur], 0xA1)
            if not rows:
                break
            oid, val, end = rows[0]
            if end or not (oid == base or oid.startswith(base + ".")):
                break
            out.append((oid, val))
            cur = oid
        return out
