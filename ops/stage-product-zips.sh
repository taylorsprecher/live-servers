#!/usr/bin/env bash
# Run ops/stage-product-zips.py INSIDE the live-members container.
# Usage: stage-product-zips.sh <member-email>
# The .py arrives on stdin (the workflow pipes it over SSH, the
# zillion/proxy pattern) and is fed to the container's python3 the
# same way, so nothing but this runner needs to land on the host.
set -euo pipefail

EMAIL="${1:?usage: stage-product-zips.sh <member-email>}"

docker exec -i -e STAGE_MEMBER_EMAIL="$EMAIL" live-members python3 - \
  < stage-product-zips.py
