"""Live DNS authentication checks for the Mailboxes page
(level 3) — MX / SPF / DKIM / DMARC for the site's mail domain,
looked up fresh at page load. Taylor, 2027-01-01: "Stack all
levels" — the DNS level is always checked live, never stored,
so the page cannot show a status DNS no longer agrees with.

Stdlib only, like the rest of the member site: a minimal DNS
client over UDP (wire-format query builder + response parser,
compression pointers included) talking to the nameservers in
/etc/resolv.conf. TXT character-strings are concatenated, as
RFC 1035 requires — Google's 2048-bit DKIM value arrives split
across several strings.

Display discipline: check details show only the first
characters of a record (see preview()); the full DKIM public
key is never rendered. Results are cached in-process for a few
minutes so the page stays fast.
"""

import os
import socket
import struct
import threading
import time

RTYPE_MX = 15
RTYPE_TXT = 16

_CACHE_TTL = 300
_cache = {"at": 0.0, "checks": None}
_cache_lock = threading.Lock()

_PREVIEW_CHARS = 42
_DKIM_PREVIEW_CHARS = 24


def preview(value, limit=_PREVIEW_CHARS):
    """First `limit` characters of a record value, with an
    ellipsis when truncated — the page shows record beginnings,
    never a full key."""
    value = value or ""
    if len(value) <= limit:
        return value
    return value[:limit] + "…"


def _encode_name(name):
    out = b""
    for label in name.rstrip(".").split("."):
        raw = label.encode("ascii")
        out += struct.pack("!B", len(raw)) + raw
    return out + b"\x00"


def build_query(name, rtype, qid=0x2A41):
    """One-question DNS query packet (recursion desired)."""
    header = struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    return header + _encode_name(name) + struct.pack("!HH", rtype, 1)


def _read_name(data, offset):
    """Read a possibly-compressed domain name at `offset`.
    Returns (name, offset_after_name_in_stream)."""
    labels = []
    jumped = False
    after = None
    hops = 0
    while True:
        if offset >= len(data):
            raise ValueError("name runs past packet end")
        length = data[offset]
        if length == 0:
            if not jumped:
                after = offset + 1
            break
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(data):
                raise ValueError("truncated compression pointer")
            pointer = ((length & 0x3F) << 8) | data[offset + 1]
            if not jumped:
                after = offset + 2
            offset = pointer
            jumped = True
            hops += 1
            if hops > 20:
                raise ValueError("compression pointer loop")
            continue
        offset += 1
        labels.append(
            data[offset:offset + length].decode("ascii", "replace"))
        offset += length
    return ".".join(labels), after


def parse_response(data):
    """Parse a DNS response packet into a list of (rtype, value)
    for the record types the Mailboxes page cares about: MX
    values come back as (preference, exchange) tuples, TXT
    values as the concatenated character-strings. Other record
    types are skipped."""
    if len(data) < 12:
        raise ValueError("short DNS packet")
    _qid, _flags, qdcount, ancount, _ns, _ar = struct.unpack(
        "!HHHHHH", data[:12])
    offset = 12
    for _ in range(qdcount):
        _name, offset = _read_name(data, offset)
        offset += 4  # qtype + qclass
    records = []
    for _ in range(ancount):
        _name, offset = _read_name(data, offset)
        if offset + 10 > len(data):
            raise ValueError("truncated answer")
        rtype, _rclass, _ttl, rdlength = struct.unpack(
            "!HHIH", data[offset:offset + 10])
        offset += 10
        rdata = data[offset:offset + rdlength]
        if len(rdata) < rdlength:
            raise ValueError("truncated rdata")
        if rtype == RTYPE_TXT:
            parts = []
            i = 0
            while i < len(rdata):
                slen = rdata[i]
                i += 1
                parts.append(
                    rdata[i:i + slen].decode("utf-8", "replace"))
                i += slen
            records.append((rtype, "".join(parts)))
        elif rtype == RTYPE_MX:
            if rdlength >= 3:
                (pref,) = struct.unpack("!H", rdata[:2])
                exchange, _ = _read_name(data, offset + 2)
                records.append((rtype, (pref, exchange)))
        offset += rdlength
    return records


def _nameservers():
    """IPv4 nameservers from /etc/resolv.conf, in order."""
    servers = []
    try:
        with open("/etc/resolv.conf", "r", encoding="ascii") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) == 2 and parts[0] == "nameserver":
                    try:
                        socket.inet_aton(parts[1])
                        servers.append(parts[1])
                    except OSError:
                        continue  # IPv6 or malformed — skip
    except OSError:
        pass
    return servers


def lookup(name, rtype, timeout=3.0):
    """Resolve `name`/`rtype` via the system nameservers.
    Returns the parsed (rtype, value) list; raises OSError when
    no nameserver answers."""
    packet = build_query(name, rtype, qid=os.getpid() & 0xFFFF)
    last_error = None
    for server in _nameservers():
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.settimeout(timeout)
                sock.sendto(packet, (server, 53))
                data, _addr = sock.recvfrom(4096)
            finally:
                sock.close()
            return parse_response(data)
        except (OSError, ValueError) as exc:
            last_error = exc
            continue
    raise OSError(f"no nameserver answered for {name}: {last_error}")


def _find_txt(records, prefix):
    for rtype, value in records:
        if rtype == RTYPE_TXT and value.startswith(prefix):
            return value
    return None


def dns_auth_checks(domain, resolver=None):
    """The four level-3 checks for `domain`, as a list of
    {key, label, ok, detail}. `resolver(name, rtype)` is
    injectable for tests; the live path is lookup(). A lookup
    failure reports MISSING with the reason — the page never
    claims OK on a check that did not actually run."""
    resolve = resolver if resolver is not None else lookup

    def txt_at(name):
        return resolve(name, RTYPE_TXT)

    checks = []

    try:
        mx = [v for t, v in resolve(domain, RTYPE_MX) if t == RTYPE_MX]
    except Exception:
        mx = None
    if mx is None:
        checks.append({"key": "mx", "label": "MX — mail routing",
                       "ok": False,
                       "detail": "lookup failed — could not check"})
    else:
        google = [v for v in mx
                  if v[1].rstrip(".").lower().endswith("smtp.google.com")]
        if google:
            pref, exchange = sorted(google)[0]
            checks.append({"key": "mx", "label": "MX — mail routing",
                           "ok": True,
                           "detail": preview(f"{pref} {exchange}")})
        elif mx:
            pref, exchange = sorted(mx)[0]
            checks.append({"key": "mx", "label": "MX — mail routing",
                           "ok": False,
                           "detail": "points elsewhere: "
                                     + preview(f"{pref} {exchange}")})
        else:
            checks.append({"key": "mx", "label": "MX — mail routing",
                           "ok": False, "detail": "no MX record found"})

    def txt_check(key, label, name, prefix, limit=_PREVIEW_CHARS):
        try:
            value = _find_txt(txt_at(name), prefix)
        except Exception:
            return {"key": key, "label": label, "ok": False,
                    "detail": "lookup failed — could not check"}
        if value is None:
            return {"key": key, "label": label, "ok": False,
                    "detail": "record not found"}
        return {"key": key, "label": label, "ok": True,
                "detail": preview(value, limit)}

    checks.append(txt_check("spf", "SPF — sender policy", domain, "v=spf1"))
    checks.append(txt_check(
        "dkim", "DKIM — message signing",
        "google._domainkey." + domain, "v=DKIM1",
        limit=_DKIM_PREVIEW_CHARS))
    checks.append(txt_check(
        "dmarc", "DMARC — enforcement policy", "_dmarc." + domain,
        "v=DMARC1"))
    return checks


def dns_auth_checks_cached(domain):
    """dns_auth_checks() with a short in-process cache, so the
    page stays fast and does not hammer DNS on every load."""
    now = time.monotonic()
    with _cache_lock:
        if _cache["checks"] is not None and now - _cache["at"] < _CACHE_TTL:
            return _cache["checks"]
    checks = dns_auth_checks(domain)
    with _cache_lock:
        _cache["at"] = time.monotonic()
        _cache["checks"] = checks
    return checks
