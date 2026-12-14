#!/usr/bin/env bash
# Read-only status check for VPN tunnel 2 (live-vpn2): prints
# `wg show` from the live-vpn2 container (public keys, handshake
# times, transfer counters — no private or preshared key material
# is ever printed by wg show), the vpn-dns2 filter selftest, the
# container state and the host UDP 51821 listener.
#
# Same IP masking as ops/verify-vpn.sh (Taylor's direction,
# 2026-11-18): every IPv4 address in the printed wg output is
# masked because this repo and its workflow logs are public.
# Peers are identified by their public keys, which stay printed.
set -u
cd /home/deploy/live-servers

echo "=== VPN2 CONTAINER ==="
docker compose ps vpn2

echo "=== WG SHOW TUNNEL 2 (IP addresses masked) ==="
WG_OUT="$(docker exec live-vpn2 wg show)" || WG_OUT="wg show failed — container not running?"
printf '%s\n' "$WG_OUT" | sed -E 's/[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/<ip masked>/g'

echo "=== VPN DNS FILTER TUNNEL 2 (selftest: rules, counters, report) ==="
docker exec live-vpn-dns2 python3 /app/vpn_dns_filter.py --selftest || echo "vpn-dns2 sidecar not running"

echo "=== HOST LISTENER (udp 51821) ==="
ss -ulnp 2>/dev/null | grep 51821 || echo "no udp 51821 listener in ss output"

echo "=== MEMORY ==="
free -m
echo "=== VERIFY-VPN2 DONE ==="
