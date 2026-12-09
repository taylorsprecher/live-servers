# Attack blocker (live-attackblock)

Taylor's direction, Dec 8, 2026: "Build script to permanently block
those attacks" — refined the same day: **"Only block after probe."**

## The rule

An IP is blocked **only after it is observed probing this host in
Taylor's own logs**: at least 3 probe-signature requests (wlwmanifest,
wp-admin/wp-login/wp-includes, xmlrpc, json2.js, /cgi-bin/, .env,
phpmyadmin, Livewire, admin/login, .php, /.git, and similar scanner
paths) **and zero successful (2xx/3xx) responses** — all-404
behaviour. No external threat feeds, no preemptive blocklists, no
blocking on suspicion. Mixed traffic is never blocked.

Hard allowlist, never blocked whatever the logs show: loopback,
RFC1918 (10/8, 172.16/12, 192.168/16 — the home LAN and the docker
bridges), the tailnet range 100.64.0.0/10, link-local.

## Enforcement point: the host packet filter

The probing is observed at `audited-stack-nginx-1` (host port 80) — a
separate stack that is not part of this repo — and the member fleet
sits behind `live-gateway`, whose stream layer forwards TLS to
loopback ports, so an nginx `deny` there would only ever see
127.0.0.1. The host firewall is the one point in front of **all** of
the host's web traffic, both stacks. The container runs with host
networking + NET_ADMIN (precedent: live-vpn, live-vpn-dns) and
maintains a dedicated chain:

- `ATTACKBLOCK` (IPv4) / `ATTACKBLOCK6` (IPv6), one DROP rule per
  blocked IP, jumped to from INPUT and FORWARD position 1.
- The chain is **re-rendered from the persisted blocklist every
  pass**, so blocks survive container restarts and host reboots: the
  container restarts with the fleet and its first pass rebuilds the
  chain from `/data/blocklist.json`.

## Log source

The docker json logs of every container with "nginx" in its name,
read read-only from `/var/lib/docker/containers` (mounted at
`/host-docker-logs`). In practice that is `audited-stack-nginx-1`,
whose combined-format access log is the fleet's observed-probe record
(the same log the daily INTERPOL bundles carry); `live-gateway` keeps
no access log and yields nothing. Parsing is incremental — byte
offsets live in `/data/state.json`.

## Seeds

Four IPs seeded from the Dec 8, 2026 analysis of Taylor's own audited
nginx log, each observed probing this host (recorded in the block log
with its observed paths and counts): 45.138.12.172 (Livewire /
admin-login, 23 requests), 34.172.86.183 (wlwmanifest, 21),
104.248.146.197 (json2.js, 7), 104.248.170.106 (/cgi-bin/luci, 1).
On its first pass against the retained logs the blocker also derived
13 further blocks under the same rule — every one with zero
successful responses in the logs.

## Files on the attackblock-data volume (/data)

- `blocklist.json` — {ip: {blocked_at, trigger{...}}}; the trigger
  records the observed probe (paths + counts) for every block.
- `attackblock.log.jsonl` — one JSON line per pass, one per BLOCK.
- `state.json` — log offsets + per-IP behaviour stats.

## Operations

- Watch it work: `docker exec live-attackblock sh -c 'tail -f /data/attackblock.log.jsonl'`
- One-shot pass: `docker exec live-attackblock python3 /app/attackblock.py`
- See the live rules: `docker exec live-attackblock iptables -S ATTACKBLOCK`
- Unblock an IP (Taylor only): remove its entry from
  `/data/blocklist.json` in the volume; the next pass re-renders the
  chain without it. Note the IP's stats are kept, so if it probes
  again it will be re-blocked under the rule.
