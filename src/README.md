# `src/` — PodRCA Core Daemon Modules

Asynchronous Python 3.11+ pipeline powering **PodRCA**.

## Modules
- `__init__.py` — Package metadata.
- `socket_listener.py` — Connects to the Podman Unix Domain Socket (`/run/user/<UID>/podman/podman.sock` or `/run/podman/podman.sock`), streams `die`/`died` events (filtering out `IGNORE_EXIT_CODES`), and concurrently fetches container resource snapshots (`MemoryLimit`, `Mounts`, `Ports`, `RestartCount`) plus the last 50 log lines via `asyncio.gather`.
- `log_parser.py` — Strips 8-byte multiplexed stream headers, CRI/ISO timestamps, ANSI escape codes, and long hex hashes, then assigns a heuristic failure category (`OOM`, `Port Collision`, `Permission Denied`, `Dependency Timeout`, `Application Crash`).
- `lexical_rag.py` — Indexes all Markdown SOPs in `config/knowledge_base/` (excluding `README.md`) at startup and retrieves the top 1–2 most relevant chunks via BM25 (capped at 200 tokens).
- `ai_client.py` — Sends metadata, sanitized logs, SOP context, and 5-minute recent incident history to Ollama, strips reasoning `<think>` tags if present, validates the 4 required RCA sections, and falls back deterministically if Ollama is unavailable.
- `main.py` — Orchestrates the daemon using a Producer–Consumer (`asyncio.Queue`) architecture with crash-loop deduplication, local report naming (`YYYY-MM-DD_HH-MM-SS_<container>.md`), and `reports/incidents_index.json` updates.
