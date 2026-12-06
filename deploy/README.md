# `deploy/` — Containerization, Compose & Podman Quadlet

Deployment manifests for running **PodRCA** and **Ollama** on Rootless Podman.

## Files
- `Containerfile` — Builds the lightweight runtime image (`python:3.11-slim` + `requirements.txt`).
- `podrca.container` — Podman Quadlet unit (`podrca.service` under `systemd --user`). **Recommended for servers.**
- `ollama.container` — Podman Quadlet unit (`ollama.service`) so Ollama also auto-starts on boot with `podrca.service`.
- `compose.yml` — Runs `ghcr.io/ijon6k/podrca:latest` + `docker.io/ollama/ollama:latest` with relative mounts (`../config/knowledge_base` and `../reports`).
- `compose.local.yml` — Same stack, building `localhost/podrca:local` from local source.

## Quick Commands

```bash
# Option A: Systemd Quadlet (Recommended for Server, run from the repo root)
mkdir -p ~/.config/containers/systemd/
cp deploy/ollama.container ~/.config/containers/systemd/
sed "s|__PODRCA_DIR__|$(pwd)|g" deploy/podrca.container > ~/.config/containers/systemd/podrca.container
systemctl --user daemon-reload
systemctl --user start ollama podrca

# Option B: Compose using prebuilt GHCR image (Quick Start)
podman compose -f deploy/compose.yml up -d

# Option C: Compose building from local source
podman compose -f deploy/compose.local.yml up -d --build
```
