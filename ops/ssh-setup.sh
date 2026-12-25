#!/usr/bin/env bash
# Dual-wire SSH setup for fleet workflows (Taylor, Dec 25 2026:
# "Switch SSH TO DUEL WIRE" + "Do third wire also").
#
# Every workflow that SSHes to the audited host used to have exactly
# one path: keyscan + direct connect to the host's public address.
# When the host's sshd answers slowly under load, ssh-keyscan exits 1
# and every deploy/export dies at "Set up SSH key" (seen all day
# Dec 25 2026: deploy-files-library, ops-payment-state,
# deploy-members). This script gives the job THREE wires, tried in
# order, fastest healthy first:
#
#   wire 1  direct public   keyscan + connect to DEPLOY_HOST, exactly
#                           as before. A healthy day is unchanged.
#   wire 3  tailnet         the runner joins Taylor's tailnet with
#                           the TAILSCALE_AUTH_LEY repo secret and
#                           reaches the host at its tailnet address
#                           (the host joins as "audited-host" via
#                           ops/join-tailnet.sh). ARMED BUT WAITING:
#                           until the host's join lands (Taylor's
#                           sudo paste on the host), the peer is
#                           absent and this wire skips cleanly.
#   wire 2  bastion         ProxyJump through a second host on a
#                           different network (see BASTION_* below);
#                           the runner's deploy key authenticates to
#                           the audited host end-to-end — the bastion
#                           only forwards TCP, it holds no key for
#                           the audited host.
#
# The chosen wire is written into ~/.ssh/config as a Host block for
# DEPLOY_HOST, so every later step's plain `ssh`/`scp`/`rsync -e ssh`
# to "${DEPLOY_USER}@${DEPLOY_HOST}" rides the chosen wire with no
# further changes. Exactly one line names the wire in the log:
#   SSH_WIRE=<n> (<label>)
# Key material arrives only through environment variables populated
# from repo secrets by the calling workflow; nothing is printed.
#
# Inputs (environment):
#   DEPLOY_HOST           audited host public address (secret)
#   DEPLOY_USER           ssh user on the audited host (secret)
#   DEPLOY_SSH_KEY        private key for the audited host (secret)
#   TAILSCALE_AUTH_LEY    tailnet auth key (secret; optional —
#                         wire 3 is skipped when unset)
#   BASTION_SSH_KEY       private key for the bastion (secret;
#                         optional — when unset, the deploy key is
#                         tried on the bastion instead)
#   BASTION_HOST          bastion public address (default below)
#   BASTION_USER          ssh user on the bastion (default below)
#   SSH_SETUP_HOST_OVERRIDE  test hook: replaces DEPLOY_HOST for the
#                         wire-1 probe AND the final config, so a
#                         diagnostic run can force the fallback
#                         without touching the real direct path.
#                         Later workflow steps still dial the real
#                         DEPLOY_HOST; only use in the wire-test
#                         workflow, whose later steps are probes.
#
# Bastion default: Taylor's Google Cloud VM taylor-vm-1
# (8.229.75.177, user "bastion") — a different cloud provider and
# network from the audited host, so its path shares no failure mode
# with the direct one. The first candidate, the jasmine EC2 host
# (35.91.106.170), was probed from a GitHub runner on Dec 25 2026
# (ops-ssh-bastion-probe run 51865927022): its sshd did not answer a
# keyscan at all, so it cannot carry the wire today; it can become
# the bastion later by changing only these two defaults (plus
# installing a key there — see tools/ssh-keys/carry_keys.py).
# Override with BASTION_HOST / BASTION_USER (workflow inputs or repo
# variables) to move the bastion without editing this script.
set -u

DEPLOY_HOST="${DEPLOY_HOST:?DEPLOY_HOST is required}"
DEPLOY_USER="${DEPLOY_USER:?DEPLOY_USER is required}"
: "${DEPLOY_SSH_KEY:?DEPLOY_SSH_KEY is required}"
BASTION_HOST="${BASTION_HOST:-8.229.75.177}"
BASTION_USER="${BASTION_USER:-bastion}"
TAILNET_PEER_NAME="${TAILNET_PEER_NAME:-audited-host}"
PROBE_HOST="${SSH_SETUP_HOST_OVERRIDE:-$DEPLOY_HOST}"

mkdir -p ~/.ssh
chmod 700 ~/.ssh
printf '%s\n' "$DEPLOY_SSH_KEY" > ~/.ssh/id_deploy
chmod 600 ~/.ssh/id_deploy
: > ~/.ssh/known_hosts
SSH_CONFIG=~/.ssh/config
: > "$SSH_CONFIG"
chmod 600 "$SSH_CONFIG"

wire_done() {
  echo "SSH_WIRE=$1 ($2)"
  echo "ssh setup complete: wire $1 ($2) -> ${DEPLOY_USER}@${DEPLOY_HOST}"
  exit 0
}

keyscan_into_known_hosts() {  # host [port-target...] -> 0 if any key fetched
  ssh-keyscan -T 20 -H "$1" >> ~/.ssh/known_hosts 2>/dev/null
}

# ---------------------------------------------------------------- wire 1
echo "wire 1 (direct public): probing ${PROBE_HOST} ..."
if keyscan_into_known_hosts "$PROBE_HOST"; then
  wire_done 1 "direct public"
fi
echo "wire 1 (direct public): keyscan failed — trying next wire"

# ---------------------------------------------------------------- wire 3
echo "wire 3 (tailnet): probing (peer '${TAILNET_PEER_NAME}') ..."
if [ -n "${TAILSCALE_AUTH_LEY:-}" ]; then
  if ! command -v tailscale >/dev/null 2>&1; then
    curl -fsSL https://tailscale.com/install.sh | sh >/dev/null 2>&1 || true
  fi
  if command -v tailscale >/dev/null 2>&1; then
    sudo tailscale up --auth-key="${TAILSCALE_AUTH_LEY}" \
      --hostname="gh-runner-${GITHUB_RUN_ID:-local}" \
      --accept-dns=false --timeout=60s >/dev/null 2>&1 || true
    TAILNET_IP="$(tailscale status --json 2>/dev/null | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
for peer in (d.get("Peer") or {}).values():
    if peer.get("HostName") == "'"$TAILNET_PEER_NAME"'":
        ips = peer.get("TailscaleIPs") or []
        v4 = [i for i in ips if "." in i]
        print(v4[0] if v4 else (ips[0] if ips else ""))
        break
' 2>/dev/null)"
    if [ -n "${TAILNET_IP:-}" ]; then
      echo "wire 3 (tailnet): peer '${TAILNET_PEER_NAME}' is on the tailnet at ${TAILNET_IP}; probing its sshd ..."
      if keyscan_into_known_hosts "$TAILNET_IP"; then
        # ssh will dial DEPLOY_HOST; rewrite it to the tailnet
        # address and verify the host key against the key just
        # scanned from that address (same machine, same key).
        cat >> "$SSH_CONFIG" <<EOF
Host ${DEPLOY_HOST}
  HostName ${TAILNET_IP}
  User ${DEPLOY_USER}
  IdentityFile ~/.ssh/id_deploy
  StrictHostKeyChecking accept-new
EOF
        wire_done 3 "tailnet"
      fi
      echo "wire 3 (tailnet): peer present but sshd not answering there — trying next wire"
    else
      echo "wire 3 (tailnet): peer '${TAILNET_PEER_NAME}' not on the tailnet yet (join pending) — skipping"
    fi
  else
    echo "wire 3 (tailnet): tailscale unavailable on this runner — skipping"
  fi
else
  echo "wire 3 (tailnet): no tailnet auth key configured — skipping"
fi

# ---------------------------------------------------------------- wire 2
echo "wire 2 (bastion): probing ${BASTION_USER}@${BASTION_HOST} ..."
BASTION_KEY_FILE=~/.ssh/id_deploy
if [ -n "${BASTION_SSH_KEY:-}" ]; then
  printf '%s\n' "$BASTION_SSH_KEY" > ~/.ssh/id_bastion
  chmod 600 ~/.ssh/id_bastion
  BASTION_KEY_FILE=~/.ssh/id_bastion
fi
if keyscan_into_known_hosts "$BASTION_HOST"; then
  # Fetch the audited host's key THROUGH the bastion (the bastion
  # can reach the host even when the runner's direct path cannot),
  # so host-key verification stays on for the end host.
  timeout 30 ssh -o BatchMode=yes -o ConnectTimeout=15 \
    -i "$BASTION_KEY_FILE" "${BASTION_USER}@${BASTION_HOST}" \
    "ssh-keyscan -T 15 -H ${DEPLOY_HOST}" >> ~/.ssh/known_hosts 2>/dev/null || true
  cat >> "$SSH_CONFIG" <<EOF
Host ${DEPLOY_HOST}
  HostName ${DEPLOY_HOST}
  User ${DEPLOY_USER}
  IdentityFile ~/.ssh/id_deploy
  ProxyJump ${BASTION_USER}@${BASTION_HOST}
  StrictHostKeyChecking accept-new
Host ${BASTION_HOST}
  User ${BASTION_USER}
  IdentityFile ${BASTION_KEY_FILE}
EOF
  # Prove the full path before declaring the wire: one harmless
  # command on the audited host through the jump.
  if timeout 45 ssh -o BatchMode=yes -o ConnectTimeout=20 \
       -i ~/.ssh/id_deploy "${DEPLOY_USER}@${DEPLOY_HOST}" true 2>/dev/null; then
    wire_done 2 "bastion via ${BASTION_HOST}"
  fi
  echo "wire 2 (bastion): bastion reachable but the through-path to the host failed"
else
  echo "wire 2 (bastion): keyscan of the bastion failed"
fi

echo "SSH_WIRE=NONE (all wires failed)"
echo "ERROR: no SSH wire could be established to ${DEPLOY_HOST}" >&2
exit 1
