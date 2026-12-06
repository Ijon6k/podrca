#!/usr/bin/env bash
set -uo pipefail

DELAY_SECONDS="${DELAY_SECONDS:-5}"
CHAOS_DIR="/tmp/chaos_data"
CHAOS_RO_DIR="/tmp/chaos_ro_data"

cleanup_containers() {
  podman rm -f chaos-oom chaos-web-1 chaos-web-2 chaos-perm chaos-ro chaos-timeout chaos-crash >/dev/null 2>&1 || true
  rm -rf "${CHAOS_DIR}" "${CHAOS_RO_DIR}"
}

echo "================================================================="
echo " PodRCA — Chaos Engineering Testbed (6 Scenarios)"
echo "================================================================="
cleanup_containers

# Scenario 1: OOM Crash (Exit 137)
echo "[1/6] Scenario 1: OOM Crash (Exit 137)..."
podman run --name chaos-oom -m 20m docker.io/library/python:3.11-slim \
  python -c "print('Allocating 100MB payload under 20MB limit...', flush=True); a = ['x'*1024*1024 for _ in range(100)]" || true
echo "-> Scenario 1 completed. Waiting ${DELAY_SECONDS}s..."
sleep "${DELAY_SECONDS}"

# Scenario 2: Port Collision (In-Container Nginx Bind Error)
echo "[2/6] Scenario 2: Port Collision (Nginx bind 80 in shared netns)..."
podman run -d --name chaos-web-1 docker.io/library/nginx:alpine >/dev/null
sleep 1
podman run --name chaos-web-2 --network container:chaos-web-1 docker.io/library/nginx:alpine || true
echo "-> Scenario 2 completed. Waiting ${DELAY_SECONDS}s..."
sleep "${DELAY_SECONDS}"

# Scenario 3: Permission Denied (chmod 700 bind mount)
echo "[3/6] Scenario 3: Permission Denied (bind mount)..."
mkdir -p "${CHAOS_DIR}"
chmod 700 "${CHAOS_DIR}"
podman run --name chaos-perm --user 1001:1001 -v "${CHAOS_DIR}:/data:Z" \
  docker.io/library/alpine sh -c "echo 'test' > /data/file.txt" || true
echo "-> Scenario 3 completed. Waiting ${DELAY_SECONDS}s..."
sleep "${DELAY_SECONDS}"

# Scenario 4: Read-Only Filesystem (Permission Denied)
echo "[4/6] Scenario 4: Read-Only Filesystem (:ro mount)..."
mkdir -p "${CHAOS_RO_DIR}"
podman run --name chaos-ro -v "${CHAOS_RO_DIR}:/data:ro,Z" \
  docker.io/library/alpine sh -c "touch /data/write.lock" || true
echo "-> Scenario 4 completed. Waiting ${DELAY_SECONDS}s..."
sleep "${DELAY_SECONDS}"

# Scenario 5: Network Dependency Timeout
echo "[5/6] Scenario 5: Network Dependency Timeout..."
podman run --name chaos-timeout docker.io/library/python:3.11-slim \
  python -c "import socket; s = socket.socket(); s.settimeout(2); s.connect(('192.0.2.1', 5432))" || true
echo "-> Scenario 5 completed. Waiting ${DELAY_SECONDS}s..."
sleep "${DELAY_SECONDS}"

# Scenario 6: Application Crash (Missing Dependency / Uncaught Exception)
echo "[6/6] Scenario 6: Application Crash (ModuleNotFoundError)..."
podman run --name chaos-crash docker.io/library/python:3.11-slim \
  python -c "import nonexistent_payment_sdk" || true

sleep 2
cleanup_containers
echo "================================================================="
echo " All 6 chaos scenarios completed."
echo " Inspect reports/ and run eval/evaluate.py."
echo "================================================================="
