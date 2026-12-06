#!/usr/bin/env bash
set -uo pipefail
# Scenario 2: Simulate port 80 collision between two Nginx containers in a shared network namespace
podman rm -f chaos-web-1 chaos-web-2 >/dev/null 2>&1 || true
podman run -d --name chaos-web-1 docker.io/library/nginx:alpine >/dev/null
sleep 1
podman run --name chaos-web-2 --network container:chaos-web-1 docker.io/library/nginx:alpine || true
sleep 2
podman rm -f chaos-web-1 chaos-web-2 >/dev/null 2>&1 || true
