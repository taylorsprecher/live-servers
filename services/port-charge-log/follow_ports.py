#!/usr/bin/env python3
"""follow_ports.py - Follow every port out.

Each run snapshots ALL currently established outbound TCP+UDP connections
on this host and APPENDS one JSON line per connection to
ports_out.log.jsonl. No deduplication, no filtering - every connection,
every run (Taylor's standing scanner rule: log every advertisement
timestamped with no dedup, dump every field, print every error in full).

Primary source: `ss -tunap` (unfiltered; only ESTAB rows are kept —
a state filter on the call makes ss drop its State column).
Fallback (if ss is missing or returns nothing): parse /proc/net/tcp,
/proc/net/tcp6, /proc/net/udp, /proc/net/udp6.

Each run also appends a one-line marker (timestamp + count) to runs.log,
and prints the count (and any error, in full) to stdout.

Python 3, standard library only.
"""

import json
import os
import re
import socket
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
JSONL_PATH = os.path.join(HERE, "ports_out.log.jsonl")
RUNS_PATH = os.path.join(HERE, "runs.log")

TCP_STATES = {
    "01": "ESTABLISHED", "02": "SYN_SENT", "03": "SYN_RECV",
    "04": "FIN_WAIT1", "05": "FIN_WAIT2", "06": "TIME_WAIT",
    "07": "CLOSE", "08": "CLOSE_WAIT", "09": "LAST_ACK",
    "0A": "LISTEN", "0B": "CLOSING",
}


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def split_addr(token):
    """Split an 'addr:port' token from ss output (handles IPv6 brackets)."""
    token = token.strip()
    if token.startswith("["):
        end = token.rfind("]")
        addr = token[1:end]
        port = token[end + 2:] if token[end + 1:end + 2] == ":" else ""
        return addr, port
    if ":" in token:
        addr, port = token.rsplit(":", 1)
        return addr, port
    return token, ""


def parse_ss(text):
    conns = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("Netid"):
            continue
        parts = line.split()
        if len(parts) < 6:
            continue
        proto = parts[0].lower()
        state = parts[1]
        if state != "ESTAB":
            continue  # established only (the ss call below is unfiltered)
        local_addr, local_port = split_addr(parts[4])
        remote_addr, remote_port = split_addr(parts[5])
        proc_name = None
        proc_pid = None
        m = re.search(r'users:\(\("([^"]+)",pid=(\d+)', line)
        if m:
            proc_name = m.group(1)
            proc_pid = int(m.group(2))
        conns.append({
            "protocol": proto,
            "state": state,
            "local_address": local_addr,
            "local_port": local_port,
            "remote_address": remote_addr,
            "remote_port": remote_port,
            "process": proc_name,
            "pid": proc_pid,
            "source": "ss",
        })
    return conns


def hex_ip_to_str(hexip, ipv6):
    if ipv6:
        raw = bytes.fromhex(hexip)
        # /proc stores IPv6 as four little-endian 32-bit words.
        fixed = b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4))
        return socket.inet_ntop(socket.AF_INET6, fixed)
    raw = bytes.fromhex(hexip)[::-1]
    return socket.inet_ntop(socket.AF_INET, raw)


def inode_to_process():
    """Best-effort map of socket inode -> (process name, pid) via /proc."""
    mapping = {}
    try:
        pids = [d for d in os.listdir("/proc") if d.isdigit()]
    except OSError:
        return mapping
    for pid in pids:
        fd_dir = os.path.join("/proc", pid, "fd")
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        name = None
        for fd in fds:
            try:
                target = os.readlink(os.path.join(fd_dir, fd))
            except OSError:
                continue
            m = re.match(r"socket:\[(\d+)\]", target)
            if m:
                if name is None:
                    try:
                        with open(os.path.join("/proc", pid, "comm")) as fh:
                            name = fh.read().strip()
                    except OSError:
                        name = None
                mapping[m.group(1)] = (name, int(pid))
    return mapping


def parse_proc_file(path, proto, ipv6, procmap):
    conns = []
    try:
        with open(path) as fh:
            lines = fh.readlines()[1:]
    except OSError as exc:
        print("error reading {}: {}".format(path, exc), file=sys.stderr)
        return conns
    for line in lines:
        fields = line.split()
        if len(fields) < 10:
            continue
        local_hex, remote_hex, state_hex, inode = (
            fields[1], fields[2], fields[3], fields[9])
        state = TCP_STATES.get(state_hex.upper(), state_hex)
        if proto == "tcp":
            if state != "ESTABLISHED":
                continue
        else:  # udp: only connected sockets have a real remote endpoint
            raddr_hex, rport_hex = remote_hex.split(":")
            if int(rport_hex, 16) == 0 and set(raddr_hex) == {"0"}:
                continue
        laddr_hex, lport_hex = local_hex.split(":")
        raddr_hex, rport_hex = remote_hex.split(":")
        proc_name, proc_pid = procmap.get(inode, (None, None))
        conns.append({
            "protocol": proto + ("6" if ipv6 else ""),
            "state": state,
            "local_address": hex_ip_to_str(laddr_hex, ipv6),
            "local_port": str(int(lport_hex, 16)),
            "remote_address": hex_ip_to_str(raddr_hex, ipv6),
            "remote_port": str(int(rport_hex, 16)),
            "process": proc_name,
            "pid": proc_pid,
            "source": "proc",
        })
    return conns


def collect():
    """Return (connections, error_string_or_None)."""
    try:
        # NOTE: no `state established` filter on the ss call itself — with
        # a state filter ss OMITS the State column from its output, which
        # shifts every column parse_ss relies on. Call unfiltered and let
        # parse_ss keep only ESTAB rows.
        proc = subprocess.run(
            ["ss", "-tunap"],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                "ss exited {}: {}".format(proc.returncode, proc.stderr.strip()))
        conns = parse_ss(proc.stdout)
        if conns:
            return conns, None
        print("ss returned 0 established connections; "
              "trying /proc fallback", file=sys.stderr)
    except FileNotFoundError:
        pass  # ss missing -> /proc fallback below
    except Exception as exc:  # print in full, then still try the fallback
        print("ss failed: {!r}".format(exc), file=sys.stderr)
    procmap = inode_to_process()
    conns = []
    conns += parse_proc_file("/proc/net/tcp", "tcp", False, procmap)
    conns += parse_proc_file("/proc/net/tcp6", "tcp", True, procmap)
    conns += parse_proc_file("/proc/net/udp", "udp", False, procmap)
    conns += parse_proc_file("/proc/net/udp6", "udp", True, procmap)
    return conns, None


def main():
    ts = now_iso()
    conns, _ = collect()
    try:
        with open(JSONL_PATH, "a") as fh:
            for c in conns:
                row = {"timestamp": ts}
                row.update(c)
                fh.write(json.dumps(row) + "\n")
        with open(RUNS_PATH, "a") as fh:
            fh.write("{} count={}\n".format(ts, len(conns)))
    except OSError as exc:
        print("error writing logs: {}".format(exc), file=sys.stderr)
        return 1
    print("{} connections logged at {}".format(len(conns), ts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
