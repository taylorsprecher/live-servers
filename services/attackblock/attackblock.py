#!/usr/bin/env python3
"""Attack blocker — Taylor's direction, Dec 8, 2026:
"Build script to permanently block those attacks", refined the same
day: "Only block after probe."

WHAT IT DOES
------------
Every pass (5 minutes on the fleet host):
  1. Reads the fleet's own nginx access logs (the docker json logs of
     every container with "nginx" in its name — in practice
     audited-stack-nginx-1, whose combined-format access log is the
     fleet's observed-probe record, and live-gateway, which keeps no
     access log and simply yields nothing).
  2. Tracks per-IP behaviour: total requests, successful (2xx/3xx)
     responses, and hits on scanner/probe path signatures.
  3. Blocks an IP ONLY when it was observed probing THIS host in THESE
     logs: at least PROBE_THRESHOLD probe-signature requests AND zero
     successful responses (all-404 behaviour). No external threat
     feeds, no preemptive lists, no blocking on suspicion.
  4. Applies the blocklist at the host packet filter: a dedicated
     iptables chain ATTACKBLOCK (DROP per blocked IP), jumped to from
     INPUT and FORWARD, re-rendered from the persisted blocklist every
     pass — so blocks survive container restarts and host reboots
     (the container restarts with the fleet and its first pass
     re-renders the chain from /data/blocklist.json).
  5. Logs every block to /data/attackblock.log.jsonl with timestamp,
     IP, and the observed probe that triggered it (paths + counts).

HARD ALLOWLIST — never blocked, whatever the logs show:
  loopback, RFC1918 (10/8, 172.16/12, 192.168/16 — includes the home
  LAN 192.168.0.0/24 and the docker bridges), the tailnet range
  100.64.0.0/10, and link-local. Independently of the allowlist, any
  IP with even one successful (2xx/3xx) response in the observed logs
  is never blocked: mixed traffic is not a prober.

WHY IPTABLES AND NOT AN NGINX DENY INCLUDE
------------------------------------------
The probing is observed at audited-stack-nginx-1 (host port 80), a
separate stack that is not part of this repo, and the member fleet
sits behind live-gateway, whose stream layer forwards TLS to loopback
— an nginx `deny` there would only ever see 127.0.0.1. The host packet
filter is the one point that sits in front of ALL of the host's web
traffic, both stacks. (Precedent for a NET_ADMIN host-network service
managing iptables on this host: live-vpn and live-vpn-dns.)

SEEDS
-----
Four IPs are seeded from the Dec 8, 2026 analysis of Taylor's own
audited nginx log (each was observed probing this host; the observed
paths and counts are recorded in SEEDS below and in each seed's block
log line). New blocks after install follow the same observed-probe
rule from the live logs.

State (all on the attackblock-data volume, /data):
  blocklist.json        {ip: {blocked_at, trigger{...}}}
  state.json            log offsets + per-IP behaviour stats
  attackblock.log.jsonl one JSON line per pass + one per BLOCK event

Python 3 standard library only. iptables is invoked as a subprocess
(the image installs the iptables package; the script itself is pure
stdlib). ATTACKBLOCK_NO_IPTABLES=1 skips the apply step (local tests).
ATTACKBLOCK_LOG_FILES=path[,path...] parses plain combined-format log
files instead of the docker json logs (local tests).
"""

import ipaddress
import json
import os
import re
import subprocess
import sys
import time

DATA = os.environ.get("ATTACKBLOCK_DATA", "/data")
DOCKER_LOGS = os.environ.get("ATTACKBLOCK_DOCKER_LOGS", "/host-docker-logs")
THRESHOLD = int(os.environ.get("ATTACKBLOCK_PROBE_THRESHOLD", "3"))
NO_IPTABLES = os.environ.get("ATTACKBLOCK_NO_IPTABLES", "") == "1"
LOG_FILES_ENV = os.environ.get("ATTACKBLOCK_LOG_FILES", "")

BLOCKLIST_PATH = os.path.join(DATA, "blocklist.json")
STATE_PATH = os.path.join(DATA, "state.json")
LOG_PATH = os.path.join(DATA, "attackblock.log.jsonl")

# Probe signatures: substrings matched case-insensitively against the
# request path. Scanner vocabulary only — normal member/app paths
# contain none of these.
PROBE_SIGNATURES = [
    "wlwmanifest", "wp-admin", "wp-login", "wp-includes", "xmlrpc",
    "json2.js", "/cgi-bin/", ".env", "phpmyadmin", "livewire",
    "admin/login", "/.git", "/vendor/phpunit", ".php", "/boaform",
    "/hnap1", "/actuator", "/..;", "%2e%2e", "/etc/passwd",
    "/manager/html", "/solr/", "/.aws", "/config.php", "/shell",
    "/evox/", "/sdk/", "nmap",
]

ALLOWLIST = [
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12",
        "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16",
        "fe80::/10",
    )
]

# Seeds: observed probing THIS host in Taylor's own audited nginx log,
# Dec 8, 2026 analysis of the Dec 1-8 collection (audited-stack-nginx-1).
SEEDS = {
    "45.138.12.172": {
        "observed_requests": 23, "observed_404": 21,
        "probe_paths": ["/livewire/update", "/login/livewire/update",
                        "/admin/login", "/admin/login/livewire/update"],
        "note": "Livewire/admin-login probe run",
    },
    "34.172.86.183": {
        "observed_requests": 21, "observed_404": 20,
        "probe_paths": ["/wp/wp-includes/wlwmanifest.xml",
                        "/wp1/wp-includes/wlwmanifest.xml",
                        "/wp2/wp-includes/wlwmanifest.xml",
                        "/xmlrpc.php?rsd"],
        "note": "WordPress wlwmanifest probe run",
    },
    "104.248.146.197": {
        "observed_requests": 7, "observed_404": 7,
        "probe_paths": ["/wp-includes/js/json2.js",
                        "/wp/wp-includes/js/json2.js",
                        "/wordpress/wp-includes/js/json2.js"],
        "note": "WordPress json2.js probe run",
    },
    "104.248.170.106": {
        "observed_requests": 1, "observed_404": 1,
        "probe_paths": ["/cgi-bin/luci/;stok=/locale"],
        "note": "LuCI /cgi-bin probe",
    },
}

LINE_RE = re.compile(
    r'^(\S+) \S+ \S+ \[[^\]]+\] "\S+ ([^"]*) HTTP[^"]*" (\d{3}) '
)


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def is_allowlisted(ip):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True  # unparseable: never block what we cannot identify
    return any(addr in net for net in ALLOWLIST)


def is_probe(path):
    p = path.lower()
    return any(sig in p for sig in PROBE_SIGNATURES)


def load_json(path, default):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=2, sort_keys=True)
    os.replace(tmp, path)


def emit(obj):
    obj = {"ts": now_iso(), **obj}
    with open(LOG_PATH, "a") as fh:
        fh.write(json.dumps(obj, sort_keys=True) + "\n")
    print(json.dumps(obj, sort_keys=True), flush=True)


# ---------------------------------------------------------------- logs

def discover_nginx_logs():
    """Paths of *-json.log files for containers with 'nginx' in the
    container name, found by scanning the docker containers dir."""
    found = []
    if not os.path.isdir(DOCKER_LOGS):
        return found
    for cid in sorted(os.listdir(DOCKER_LOGS)):
        cdir = os.path.join(DOCKER_LOGS, cid)
        cfg = os.path.join(cdir, "config.v2.json")
        log = os.path.join(cdir, cid + "-json.log")
        if not (os.path.isfile(cfg) and os.path.isfile(log)):
            continue
        try:
            with open(cfg) as fh:
                name = json.load(fh).get("Name", "")
        except (OSError, ValueError):
            continue
        if "nginx" in name.lower():
            found.append(log)
    return found


def read_new_lines(path, st):
    """Yield combined-format request lines added since the last pass.
    Handles both docker json logs ({"log": ...}) and plain files."""
    try:
        info = os.stat(path)
    except OSError:
        return
    key = path
    entry = st.setdefault(key, {"inode": None, "offset": 0, "pending": ""})
    if entry["inode"] not in (None, info.st_ino) or info.st_size < entry["offset"]:
        entry["offset"] = 0
        entry["pending"] = ""
    entry["inode"] = info.st_ino
    with open(path, "rb") as fh:
        fh.seek(entry["offset"])
        raw = fh.read()
        entry["offset"] = fh.tell()
    text = entry["pending"] + raw.decode("utf-8", "replace")
    lines = text.split("\n")
    entry["pending"] = lines.pop()  # trailing partial line
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith('{"log":'):
            try:
                line = json.loads(line).get("log", "").strip()
            except ValueError:
                continue
        if line:
            yield line


def parse_pass(state):
    """Fold every new log line into the per-IP stats. Returns the
    number of request lines parsed."""
    stats = state.setdefault("ips", {})
    offsets = state.setdefault("files", {})
    if LOG_FILES_ENV:
        sources = [p for p in LOG_FILES_ENV.split(",") if p]
    else:
        sources = discover_nginx_logs()
    parsed = 0
    for path in sources:
        for line in read_new_lines(path, offsets):
            m = LINE_RE.match(line)
            if not m:
                continue
            ip, path_req, status = m.group(1), m.group(2), int(m.group(3))
            parsed += 1
            s = stats.setdefault(ip, {
                "total": 0, "success": 0, "probe_hits": 0,
                "probe_paths": {}, "first_seen": now_iso(),
                "last_seen": now_iso(),
            })
            s["total"] += 1
            s["last_seen"] = now_iso()
            if 200 <= status < 400:
                s["success"] += 1
            if is_probe(path_req):
                s["probe_hits"] += 1
                pp = s["probe_paths"]
                pp[path_req] = pp.get(path_req, 0) + 1
                if len(pp) > 10:  # keep the record bounded: top paths
                    top = sorted(pp.items(), key=lambda kv: -kv[1])[:10]
                    s["probe_paths"] = dict(top)
    return parsed, sources


# ------------------------------------------------------------- blocking

def ensure_seeds(blocklist):
    added = []
    for ip, evidence in SEEDS.items():
        if ip not in blocklist and not is_allowlisted(ip):
            blocklist[ip] = {
                "blocked_at": now_iso(),
                "trigger": {"kind": "seed-observed-probe", **evidence},
            }
            added.append(ip)
    return added


def evaluate_new_blocks(blocklist, stats):
    """The strict rule: observed probe signatures at/over threshold
    AND zero successful responses AND not allowlisted."""
    added = []
    for ip, s in stats.items():
        if ip in blocklist or is_allowlisted(ip):
            continue
        if s["probe_hits"] >= THRESHOLD and s["success"] == 0:
            blocklist[ip] = {
                "blocked_at": now_iso(),
                "trigger": {
                    "kind": "observed-probe",
                    "probe_hits": s["probe_hits"],
                    "probe_paths": s["probe_paths"],
                    "total_requests": s["total"],
                    "success_responses": 0,
                    "first_seen": s["first_seen"],
                    "last_seen": s["last_seen"],
                },
            }
            added.append(ip)
    return added


def run_iptables(binary, *args):
    return subprocess.run([binary, *args], capture_output=True, text=True)


def apply_blocklist(blocklist):
    """Re-render the ATTACKBLOCK chain(s) from the blocklist. Returns
    (applied_v4, applied_v6, errors)."""
    errors = []
    v4 = sorted(ip for ip in blocklist
                if ipaddress.ip_address(ip).version == 4)
    v6 = sorted(ip for ip in blocklist
                if ipaddress.ip_address(ip).version == 6)
    if NO_IPTABLES:
        return v4, v6, errors
    for binary, chain, ips in (
        ("iptables", "ATTACKBLOCK", v4),
        ("ip6tables", "ATTACKBLOCK6", v6),
    ):
        if binary == "ip6tables" and not ips:
            # Still set up v6 jumps only if the binary exists; with no
            # v6 blocks there is nothing to enforce yet.
            continue
        r = run_iptables(binary, "-N", chain)
        if r.returncode != 0 and "already exists" not in r.stderr:
            errors.append(f"{binary} -N {chain}: {r.stderr.strip()}")
            continue
        run_iptables(binary, "-F", chain)
        for ip in ips:
            r = run_iptables(binary, "-A", chain, "-s", ip, "-j", "DROP")
            if r.returncode != 0:
                errors.append(f"{binary} add {ip}: {r.stderr.strip()}")
        for table_chain in ("INPUT", "FORWARD"):
            r = run_iptables(binary, "-C", table_chain, "-j", chain)
            if r.returncode != 0:
                r = run_iptables(binary, "-I", table_chain, "1",
                                 "-j", chain)
                if r.returncode != 0:
                    errors.append(
                        f"{binary} jump {table_chain}: {r.stderr.strip()}")
    return v4, v6, errors


def prune_stats(stats, blocklist):
    """Drop stale non-prober stats so state stays bounded. Blocked and
    probing IPs are kept forever — the record is the point."""
    cutoff = time.time() - 14 * 86400
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    for ip in list(stats):
        if ip in blocklist or stats[ip]["probe_hits"] > 0:
            continue
        try:
            seen = time.mktime(time.strptime(stats[ip]["last_seen"], fmt))
        except (ValueError, OverflowError):
            continue
        # last_seen is UTC; mktime is local — the container runs UTC,
        # and the 14-day horizon makes the offset immaterial.
        if seen < cutoff:
            del stats[ip]


def one_pass():
    os.makedirs(DATA, exist_ok=True)
    blocklist = load_json(BLOCKLIST_PATH, {})
    state = load_json(STATE_PATH, {})

    for ip in ensure_seeds(blocklist):
        emit({"event": "block", "ip": ip,
              "trigger": blocklist[ip]["trigger"]})

    parsed, sources = parse_pass(state)
    for ip in evaluate_new_blocks(blocklist, state.get("ips", {})):
        emit({"event": "block", "ip": ip,
              "trigger": blocklist[ip]["trigger"]})

    prune_stats(state.get("ips", {}), blocklist)
    save_json(BLOCKLIST_PATH, blocklist)
    save_json(STATE_PATH, state)

    v4, v6, errors = apply_blocklist(blocklist)
    emit({"event": "pass", "parsed_lines": parsed,
          "sources": [os.path.basename(os.path.dirname(p)) for p in sources],
          "blocked_total": len(blocklist), "applied_v4": len(v4),
          "applied_v6": len(v6), "apply_errors": errors})
    return 0


if __name__ == "__main__":
    sys.exit(one_pass())
