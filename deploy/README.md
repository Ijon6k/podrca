# `deploy/` — Containerization, Compose & Podman Quadlet

Deployment manifests for running **PodRCA** and **Ollama** on Rootless Podman.

## Files
- `Containerfile` — Builds the lightweight runtime image (`python:3.11-slim` + `requirements.txt`).
- `compose.yml` — Runs `ghcr.io/ijon6k/podrca:latest` + `docker.io/ollama/ollama:latest` with relative mounts (`../config/knowledge_base` and `../reports`).
- `compose.local.yml` — Same stack, building `localhost/podrca:local` from local source.
- `podrca.container` — Podman Quadlet unit (`podrca.service` under `systemd --user`).

## Quick Commands

```bash
# Option A: Compose using prebuilt GHCR image
podman compose -f deploy/compose.yml up -d

# Option B: Compose building from local source
podman compose -f deploy/compose.local.yml up -d --build

# Option C: Systemd Quadlet (run from the repo root)
mkdir -p ~/.config/containers/systemd/
sed "s|__PODRCA_DIR__|$(pwd)|g" deploy/podrca.container > ~/.config/containers/systemd/podrca.container
systemctl --user daemon-reload
systemctl --user start podrca
```
