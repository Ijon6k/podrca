# PodRCA — Rootless Podman Incident Triage Agent

**PodRCA** is an autonomous incident triage daemon for **Rootless Podman**. It listens asynchronously to container `die`/`died` events over the Podman Unix Domain Socket, strips CRI/ANSI log noise, retrieves matching Markdown troubleshooting SOPs using BM25 Lexical RAG, and generates structured 4-section Root Cause Analysis (RCA) reports locally via **Ollama** (with deterministic fallback if Ollama is unreachable).

---

## Architecture

```text
[Target Container Crash] --(died, exit != 0)--> /run/user/<UID>/podman/podman.sock
                                                       |
                                                       v
+------------------------------------------------------------------------+
| PodRCA Container (podrca)                                              |
|  1. socket_listener.py --> Event + Resource Snapshot + Tail 50 Logs    |
|  2. main.py            --> 15s Crash-Loop Deduplicator + asyncio.Queue |
|  3. log_parser.py      --> Regex Sanitizer + 5-Class Heuristic         |
|  4. lexical_rag.py     --> BM25 Top-2 SOPs (config/knowledge_base/)    |
|  5. ai_client.py       --> Ollama REST API + 4-Section Guard/Fallback  |
|  6. main.py            --> Write reports/YYYY-MM-DD_HH-MM-SS_<name>.md |
+------------------------------------------------------------------------+
       |                                        |
       v                                        v
  [Ollama Container]                   [reports/ & incidents_index.json]
```

---

## Prerequisites

Enable the Rootless Podman user socket and user lingering on your Linux host:

```bash
systemctl --user enable --now podman.socket
loginctl enable-linger "$USER"
```

---

## Quick Start

Clone the repository anywhere on your machine (for example `~/Projects/podrca` or `~/Downloads/podrca`):

```bash
git clone https://github.com/Ijon6k/podrca.git
cd podrca
```

### Option 1: Systemd Quadlet — `podrca.service` + `ollama.service` (Recommended for Server)

Use Quadlet when running PodRCA as a persistent server daemon that starts automatically on boot and logs to `journalctl`. Both `podrca` and `ollama` are managed by `systemd --user`.

Run these commands from the root of your cloned `podrca` directory so `$(pwd)` automatically binds your current folder:

```bash
# 1. Install Quadlet units (skip ollama.container if Ollama already runs on your host)
mkdir -p ~/.config/containers/systemd/
cp deploy/ollama.container ~/.config/containers/systemd/
sed "s|__PODRCA_DIR__|$(pwd)|g" deploy/podrca.container > ~/.config/containers/systemd/podrca.container

# 2. Reload systemd and start both services
systemctl --user daemon-reload
systemctl --user start ollama podrca

# 3. Pull a lightweight local model into Ollama
podman exec -it podrca-ollama ollama pull qwen2.5-coder:1.5b
```

**Managing the systemd services:**
```bash
systemctl --user status podrca ollama
journalctl --user -u podrca -f
systemctl --user restart podrca
systemctl --user stop podrca ollama
```

**Changing paths later:** If you move the cloned folder, open `~/.config/containers/systemd/podrca.container`, update the two `Volume=` lines for `config/knowledge_base` and `reports`, then reload:
```bash
systemctl --user daemon-reload && systemctl --user restart podrca
```

### Option 2: Podman Compose using GHCR Image (Quick Start / All-in-One)

`deploy/compose.yml` pulls the prebuilt `ghcr.io/ijon6k/podrca:latest` image and starts a local `ollama` container. All volume mounts are relative to the cloned folder.

```bash
# 1. Start PodRCA and Ollama
podman compose -f deploy/compose.yml up -d
# (or: podman-compose -f deploy/compose.yml up -d)

# 2. Pull a lightweight local model into Ollama
podman exec -it podrca-ollama ollama pull qwen2.5-coder:1.5b

# 3. Watch PodRCA logs
podman logs -f podrca
```

### Option 3: Podman Compose — Build from Source

`deploy/compose.local.yml` builds `localhost/podrca:local` directly from `deploy/Containerfile`:

```bash
podman compose -f deploy/compose.local.yml up -d --build
podman exec -it podrca-ollama ollama pull qwen2.5-coder:1.5b
```

---

## Pulling & Switching Ollama Models

PodRCA works on CPU-only servers using small quantized models. Pull any model into the running Ollama container with `podman exec`:

```bash
# Default (fast, ~1 GB, strong CLI & error log accuracy)
podman exec -it podrca-ollama ollama pull qwen2.5-coder:1.5b

# Other lightweight CPU-friendly options
podman exec -it podrca-ollama ollama pull qwen3:1.7b
podman exec -it podrca-ollama ollama pull llama3.2:1b
podman exec -it podrca-ollama ollama pull gemma3:1b
podman exec -it podrca-ollama ollama pull qwen2.5-coder:3b

# List installed models
podman exec podrca-ollama ollama list
```

To switch models, set `OLLAMA_MODEL` in `deploy/compose.yml` (or `~/.config/containers/systemd/podrca.container`) and restart `podrca`.

> **Tip:** If you use a reasoning model like `qwen3:1.7b`, PodRCA automatically strips `<think>...</think>` blocks. You can also increase `OLLAMA_NUM_PREDICT` (default `420`) if needed. To ignore planned `SIGTERM` container stops (`exitCode=143`), set `IGNORE_EXIT_CODES=0,143`.

---

## Project Structure & Folder Guide

| Path | Purpose | Tracked in Git? |
| :--- | :--- | :--- |
| `src/` | Core async Python daemon (`socket_listener.py`, `log_parser.py`, `lexical_rag.py`, `ai_client.py`, `main.py`). | Yes |
| `config/knowledge_base/` | Markdown troubleshooting SOPs indexed by BM25 at startup. | Only `README.md` and `example_troubleshooting.md` (custom `.md` files are gitignored). |
| `reports/` | Generated RCA Markdown reports (`YYYY-MM-DD_HH-MM-SS_<name>.md`) and `incidents_index.json`. | Only `README.md` (all generated reports are gitignored). |
| `deploy/` | `Containerfile`, `podrca.container` & `ollama.container` (Quadlet), `compose.yml` (GHCR), and `compose.local.yml` (local build). | Yes |
| `chaos_testbed/` | Shell/Python scripts to inject real Podman container failures for end-to-end verification. | Yes |
| `eval/` | Scripts (`evaluate.py`, `plot_eval.py`) to compute accuracy, structure validity, and latency metrics. | Scripts & `README.md` only (`*.csv`, `*.json`, `*.png` are gitignored). |
| `tests/` | Automated `pytest` unit and pipeline suite. | Yes |

### Adding Custom SOPs to `config/knowledge_base/`

Both `compose.yml` and `podrca.container` mount `config/knowledge_base/` into the container. To add your own runbooks:

1. Drop any `.md` file into `config/knowledge_base/` (e.g., `redis_troubleshooting.md`).
2. Format each troubleshooting entry under a `##` heading:
   ```markdown
   # Redis Troubleshooting Guide

   ## 1. Connection Refused on Port 6379
   - **Error Pattern / Symptoms**: `ECONNREFUSED`, `Connection refused`, `Could not connect to Redis`
   - **Root Cause**: The Redis container is stopped or not attached to the same Podman network.
   - **SRE Remediation**:
     ```bash
     podman ps -a | grep redis
     podman network inspect app-net
     ```
   ```
3. Restart PodRCA so the BM25 index reloads:
   ```bash
   podman compose -f deploy/compose.yml restart podrca
   # or: systemctl --user restart podrca
   ```

---

## Chaos Testbed & Verification

Trigger real Rootless Podman failures and inspect the generated reports in `reports/`:

```bash
# 6 deterministic failure scenarios (OOM, Port Collision, Permission Denied, Read-Only FS, Timeout, Crash)
bash chaos_testbed/run_chaos_experiments.sh

# 9 shuffled scenarios with randomized container names
ROUNDS=1 bash chaos_testbed/run_random_chaos.sh
```

Run unit tests or quantitative evaluation (optional):

```bash
# Run quantitative evaluation using the PodRCA container (no host Python needed)
podman run --rm \
  -v "$(pwd)/reports:/app/reports:ro,Z" \
  -v "$(pwd)/eval:/app/eval:Z" \
  ghcr.io/ijon6k/podrca:latest python eval/evaluate.py

# Generate PNG charts without installing matplotlib on the host
podman run --rm \
  -v "$(pwd)/eval:/app/eval:Z" \
  -w /app docker.io/library/python:3.11-slim \
  sh -c "pip install -q matplotlib && python eval/plot_eval.py"

# Or run unit tests locally
pip install -r requirements-dev.txt
pytest -v
```

---

## Container Images (GHCR)

Prebuilt images are published to `ghcr.io/ijon6k/podrca`:
- `latest` — Latest build from `main` / latest release
- `dev` — Latest build from `dev`
- `vX.Y.Z` / `X.Y.Z` — SemVer release tags
- `sha-<short>` — Immutable commit SHA tags

---

## License

[MIT](LICENSE)
