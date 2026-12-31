#!/usr/bin/env bash
# Single-node Ceph bootstrap — entrypoint of the `ceph` compose
# service (services/zillion-storage/ceph/), the store behind Zillion
# Storage's `ceph` backend. Runs INSIDE the pinned upstream Ceph
# container (quay.io/ceph/ceph) as root.
#
# What it does, in order:
#   1. Renders /etc/ceph/ceph.conf from the template beside this
#      script, with the cluster FSID generated on first boot and
#      persisted on the ceph-data volume (/var/lib/ceph).
#   2. First boot only: builds the MON keyring + client.admin
#      keyring, creates the monmap, and mkfs'es the monitor.
#   3. Starts MON; waits until the admin CLI answers.
#   4. First boot only: creates the MGR keyring. Starts MGR.
#   5. OSD: a file (${CEPH_OSD_SIZE:-20G}) on the ceph-data volume,
#      loop-mounted (why the service runs privileged) and prepared
#      as a manual BlueStore OSD (block symlink + ceph-osd --mkfs)
#      on first boot; re-attached and started on every boot.
#   6. First boot only: creates the RGW keyring and the default
#      realm / zonegroup / zone. Starts RGW (beast, port 7480).
#   7. Stays in the foreground as a light watchdog: if any daemon
#      dies, the container exits so the compose restart policy
#      re-runs this script, whose start path is idempotent.
#
# The RGW *user* and its S3 keys are NOT created here — that is the
# deploy step's job (ops/deploy-ceph.sh + ops/ceph_rgw_keys.py),
# which writes the keys straight into the host .env.
#
# Daemon logs land in /var/log/ceph inside the container; this
# script's own progress is the container's stdout (docker logs
# live-ceph).
set -eu

TPL_DIR="/opt/zillion-ceph"
CEPH_VAR="/var/lib/ceph"
CONF="/etc/ceph/ceph.conf"
FSID_FILE="${CEPH_VAR}/.zillion-fsid"
OSD_IMG="${CEPH_VAR}/osd.img"
OSD_ID_FILE="${CEPH_VAR}/.zillion-osd-id"
OSD_SIZE="${CEPH_OSD_SIZE:-20G}"
ADMIN_KEYRING_STASH="${CEPH_VAR}/bootstrap/ceph.client.admin.keyring"

mkdir -p /etc/ceph /var/log/ceph /var/run/ceph \
  "${CEPH_VAR}/bootstrap" \
  "${CEPH_VAR}/mon/ceph-ceph" \
  "${CEPH_VAR}/mgr/ceph-ceph" \
  "${CEPH_VAR}/radosgw/ceph-rgw.ceph"

# --- 1. ceph.conf (FSID persisted on the volume) -------------------
if [ ! -f "${FSID_FILE}" ]; then
  cat /proc/sys/kernel/random/uuid > "${FSID_FILE}"
  echo "ceph: generated cluster FSID (persisted on ceph-data volume)"
fi
FSID="$(cat "${FSID_FILE}")"
sed "s/__FSID__/${FSID}/" "${TPL_DIR}/ceph.conf" > "${CONF}"

first_boot=0
[ -f "${CEPH_VAR}/mon/ceph-ceph/store.db/CURRENT" ] || first_boot=1

# --- 2. First boot: monitor keyrings + mkfs -------------------------
if [ "${first_boot}" = "1" ]; then
  echo "ceph: first boot — creating monitor and admin keyrings"
  ceph-authtool --create-keyring /tmp/ceph.mon.keyring --gen-key -n mon. \
    --cap mon 'allow *'
  ceph-authtool --create-keyring /etc/ceph/ceph.client.admin.keyring \
    --gen-key -n client.admin \
    --cap mon 'allow *' --cap osd 'allow *' \
    --cap mds 'allow *' --cap mgr 'allow *'
  ceph-authtool /tmp/ceph.mon.keyring --import-keyring \
    /etc/ceph/ceph.client.admin.keyring
  # Stash the admin keyring on the volume: /etc/ceph is container-
  # local, so a recreated container restores it from here.
  cp /etc/ceph/ceph.client.admin.keyring "${ADMIN_KEYRING_STASH}"
  monmaptool --create --add ceph 127.0.0.1 --fsid "${FSID}" /tmp/monmap
  ceph-mon --mkfs -i ceph --monmap /tmp/monmap \
    --keyring /tmp/ceph.mon.keyring
  touch "${CEPH_VAR}/mon/ceph-ceph/created"
fi
[ -f /etc/ceph/ceph.client.admin.keyring ] || \
  cp "${ADMIN_KEYRING_STASH}" /etc/ceph/ceph.client.admin.keyring
chmod 600 /etc/ceph/ceph.client.admin.keyring || true

# --- 3. MON ----------------------------------------------------------
echo "ceph: starting monitor"
ceph-mon -i ceph
for i in $(seq 1 60); do
  ceph -s >/dev/null 2>&1 && break
  sleep 2
done
ceph -s >/dev/null 2>&1 || { echo "ceph: monitor did not come up" >&2; exit 1; }
echo "ceph: monitor up"

# --- 4. MGR ----------------------------------------------------------
if [ "${first_boot}" = "1" ]; then
  ceph auth get-or-create mgr.ceph \
    mon 'allow profile mgr' osd 'allow *' mds 'allow *' \
    -o "${CEPH_VAR}/mgr/ceph-ceph/keyring"
fi
echo "ceph: starting manager"
ceph-mgr -i ceph

# --- 5. OSD (loop-mounted file on the volume) ------------------------
if [ ! -f "${OSD_IMG}" ]; then
  echo "ceph: allocating OSD backing file (${OSD_SIZE})"
  fallocate -l "${OSD_SIZE}" "${OSD_IMG}" || truncate -s "${OSD_SIZE}" "${OSD_IMG}"
fi
LOOP_DEV="$(losetup -j "${OSD_IMG}" | cut -d: -f1)"
if [ -z "${LOOP_DEV}" ]; then
  LOOP_DEV="$(losetup -f --show "${OSD_IMG}")"
fi
echo "ceph: OSD backing file on ${LOOP_DEV}"
if [ "${first_boot}" = "1" ]; then
  OSD_ID="$(ceph osd create)"
  echo "${OSD_ID}" > "${OSD_ID_FILE}"
  OSD_DIR="${CEPH_VAR}/osd/ceph-${OSD_ID}"
  mkdir -p "${OSD_DIR}"
  # ceph-osd setuids to the ceph user; a root-owned data dir makes
  # --mkfs fail before it writes anything (found on the standalone
  # node's first boot, 2026-12-31: osd dir held only the block
  # symlink, no keyring, and the daemon start looped on it).
  chown ceph:ceph "${OSD_DIR}"
  ln -sf "${LOOP_DEV}" "${OSD_DIR}/block"
  # --no-mon-config: on Squid (v19) ceph-osd fetches the mon config
  # database at startup using the OSD keyring — which --mkkey has
  # not created yet — and exits before doing any mkfs work when it
  # cannot ("failed to fetch mon config"). Verified on the
  # standalone node 2026-12-31: without the flag mkfs exits 1 and
  # writes nothing; with it, mkfs completes and the keyring exists.
  ceph-osd -i "${OSD_ID}" --mkfs --mkkey --no-mon-config \
    --osd-data "${OSD_DIR}" --osd-uuid "$(cat /proc/sys/kernel/random/uuid)"
  ceph auth add "osd.${OSD_ID}" osd 'allow *' mon 'allow rwx' \
    -i "${OSD_DIR}/keyring"
else
  OSD_ID="$(cat "${OSD_ID_FILE}")"
  OSD_DIR="${CEPH_VAR}/osd/ceph-${OSD_ID}"
  # The loop device number can change across container starts.
  ln -sf "${LOOP_DEV}" "${OSD_DIR}/block"
fi
echo "ceph: starting OSD ${OSD_ID}"
ceph-osd -i "${OSD_ID}"

# --- 6. RGW ----------------------------------------------------------
if [ "${first_boot}" = "1" ]; then
  ceph auth get-or-create client.rgw.ceph \
    osd 'allow rwx' mon 'allow rw' \
    -o "${CEPH_VAR}/radosgw/ceph-rgw.ceph/keyring"
  echo "ceph: creating default RGW realm / zonegroup / zone"
  radosgw-admin realm create --rgw-realm=default --default
  radosgw-admin zonegroup create --rgw-zonegroup=default \
    --rgw-realm=default --master --default
  radosgw-admin zone create --rgw-zonegroup=default \
    --rgw-zone=default --rgw-realm=default --master --default
  radosgw-admin period update --commit
fi
echo "ceph: starting RGW (beast on :7480)"
radosgw -n client.rgw.ceph -d >/var/log/ceph/rgw.out.log 2>&1 &
sleep 3
echo "ceph: single-node cluster up — MON + MGR + OSD ${OSD_ID} + RGW"

# --- 7. Watchdog ------------------------------------------------------
daemon_alive() {
  # $1 = process name to find in /proc/*/comm
  local name="$1" comm
  for comm in /proc/[0-9]*/comm; do
    [ "$(cat "${comm}" 2>/dev/null)" = "${name}" ] && return 0
  done
  return 1
}
while true; do
  for proc in ceph-mon ceph-mgr ceph-osd radosgw; do
    if ! daemon_alive "${proc}"; then
      echo "ceph: ${proc} died — exiting so compose restarts the cluster" >&2
      exit 1
    fi
  done
  sleep 30
done
