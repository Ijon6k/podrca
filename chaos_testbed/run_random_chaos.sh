#!/usr/bin/env bash
set -uo pipefail

# Randomized, non-patterned real-world container failure scenarios (shuffled each round)
ROUNDS="${ROUNDS:-1}"
DELAY_SECONDS="${DELAY_SECONDS:-2}"
RAND_TAG="$(date +%s | tail -c 4)"
TMP_PERM_DIR="/tmp/rand_perm_${RAND_TAG}"
TMP_RO_DIR="/tmp/rand_ro_${RAND_TAG}"

cleanup() {
  podman rm -f \
    "worker-img-${RAND_TAG}" \
    "node-oom-${RAND_TAG}" \
    "edge-proxy-base-${RAND_TAG}" \
    "edge-proxy-dup-${RAND_TAG}" \
    "upload-svc-${RAND_TAG}" \
    "ro-svc-${RAND_TAG}" \
    "billing-api-${RAND_TAG}" \
    "etl-job-${RAND_TAG}" \
    "pg-analytics-${RAND_TAG}" \
    "node-ssr-${RAND_TAG}" >/dev/null 2>&1 || true
  rm -rf "${TMP_PERM_DIR}" "${TMP_RO_DIR}"
}

trap cleanup EXIT
cleanup

scenario_oom_python() {
  echo "[Random Scenario] Python worker OOM Kill (worker-img-${RAND_TAG})"
  podman run --name "worker-img-${RAND_TAG}" -m 24m docker.io/library/python:3.11-slim \
    python -c "print('Processing 4K image batch...', flush=True); buf = [bytearray(1024*1024) for _ in range(80)]" || true
}

scenario_oom_node() {
  echo "[Random Scenario] Node.js V8 heap OOM (node-oom-${RAND_TAG})"
  podman run --name "node-oom-${RAND_TAG}" -m 32m -e NODE_OPTIONS="--max-old-space-size=16" docker.io/library/node:20-alpine \
    node -e "const a=[]; while(true){a.push(Buffer.alloc(1024*1024));}" || true
}

scenario_nginx_port() {
  echo "[Random Scenario] Nginx port 80 collision (edge-proxy-dup-${RAND_TAG})"
  podman run -d --name "edge-proxy-base-${RAND_TAG}" docker.io/library/nginx:alpine >/dev/null
  sleep 1
  podman run --name "edge-proxy-dup-${RAND_TAG}" --network "container:edge-proxy-base-${RAND_TAG}" docker.io/library/nginx:alpine || true
  podman rm -f "edge-proxy-base-${RAND_TAG}" >/dev/null 2>&1 || true
}

scenario_perm_denied() {
  echo "[Random Scenario] Non-root volume Permission Denied (upload-svc-${RAND_TAG})"
  mkdir -p "${TMP_PERM_DIR}" && chmod 700 "${TMP_PERM_DIR}"
  podman run --name "upload-svc-${RAND_TAG}" --user 1001:1001 -v "${TMP_PERM_DIR}:/uploads:Z" \
    docker.io/library/alpine sh -c "echo 'saving user avatar...' && touch /uploads/avatar.png" || true
}

scenario_ro_fs() {
  echo "[Random Scenario] Read-Only filesystem write error (ro-svc-${RAND_TAG})"
  mkdir -p "${TMP_RO_DIR}"
  podman run --name "ro-svc-${RAND_TAG}" -v "${TMP_RO_DIR}:/data:ro,Z" \
    docker.io/library/alpine sh -c "touch /data/state.lock" || true
}

scenario_db_timeout() {
  echo "[Random Scenario] Upstream DB socket timeout (billing-api-${RAND_TAG})"
  podman run --name "billing-api-${RAND_TAG}" docker.io/library/python:3.11-slim \
    python -c "import socket; print('Querying primary DB 192.0.2.10:5432...', flush=True); s=socket.socket(); s.settimeout(2); s.connect(('192.0.2.10', 5432))" || true
}

scenario_python_crash() {
  echo "[Random Scenario] Python missing module crash (etl-job-${RAND_TAG})"
  podman run --name "etl-job-${RAND_TAG}" docker.io/library/python:3.11-slim \
    python -c "import pandas_turbo_missing" || true
}

scenario_postgres_auth_or_perm() {
  echo "[Random Scenario] PostgreSQL missing POSTGRES_PASSWORD startup failure (pg-analytics-${RAND_TAG})"
  podman run --name "pg-analytics-${RAND_TAG}" docker.io/library/postgres:16-alpine || true
}

scenario_nodejs_crash() {
  echo "[Random Scenario] Node.js unhandled rejection crash (node-ssr-${RAND_TAG})"
  podman run --name "node-ssr-${RAND_TAG}" docker.io/library/node:20-alpine \
    node -e "console.log('Booting SSR server...'); Promise.reject(new Error('ERR_CONFIG_MISSING: REDIS_URL is undefined'));" || true
}

SCENARIOS=(
  scenario_oom_python
  scenario_oom_node
  scenario_nginx_port
  scenario_perm_denied
  scenario_ro_fs
  scenario_db_timeout
  scenario_python_crash
  scenario_postgres_auth_or_perm
  scenario_nodejs_crash
)

echo "================================================================="
echo " Randomized Non-Patterned Chaos Suite (${ROUNDS} Rounds x 9 Scenarios)"
echo "================================================================="

for r in $(seq 1 "${ROUNDS}"); do
  RAND_TAG="${r}$(date +%s | tail -c 4)"
  TMP_PERM_DIR="/tmp/rand_perm_${RAND_TAG}"
  TMP_RO_DIR="/tmp/rand_ro_${RAND_TAG}"
  echo "--- Round ${r}/${ROUNDS} (tag=${RAND_TAG}) ---"
  while IFS= read -r fn; do
    "${fn}"
    sleep "${DELAY_SECONDS}"
  done < <(printf '%s\n' "${SCENARIOS[@]}" | shuf)
  cleanup
done

echo "================================================================="
echo " Randomized chaos suite completed."
echo "================================================================="
