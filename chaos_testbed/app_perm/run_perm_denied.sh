#!/usr/bin/env bash
set -uo pipefail
# Scenario 3: Simulate Permission Denied on a rootless Podman bind-mounted volume
CHAOS_DIR="/tmp/chaos_data"
rm -rf "${CHAOS_DIR}"
mkdir -p "${CHAOS_DIR}"
chmod 700 "${CHAOS_DIR}"
podman run --name chaos-perm --user 1001:1001 -v "${CHAOS_DIR}:/data:Z" \
  docker.io/library/alpine sh -c "echo 'test' > /data/file.txt" || true
sleep 2
podman rm -f chaos-perm >/dev/null 2>&1 || true
rm -rf "${CHAOS_DIR}"
