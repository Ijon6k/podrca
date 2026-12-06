# `tests/` — Automated Unit & Pipeline Tests

Automated `pytest` suite verifying **PodRCA** core logic without requiring a live Podman socket or Ollama instance.

## Files
- `test_agent.py` — Covers multiplexed log header stripping, CRI/ANSI/hex sanitization, 5-category heuristic classification, `IGNORE_EXIT_CODES` parsing, BM25 SOP indexing & `README.md` exclusion, `<think>` tag stripping & RCA deduplication, and end-to-end `process_incident` report generation.

## Run Locally
```bash
pip install -r requirements-dev.txt
pytest -v
```
