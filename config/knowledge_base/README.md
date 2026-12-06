# `config/knowledge_base/` — Troubleshooting Runbooks (SOP)

Drop your Markdown (`.md`) troubleshooting runbooks into this folder. PodRCA indexes every `*.md` file here (except `README.md`) at startup using BM25 and injects the top 1–2 matching sections into the local LLM prompt.

> Custom `.md` files added to this folder are gitignored by default so your private infrastructure runbooks are never committed. Only `README.md` and `example_troubleshooting.md` are tracked in Git.

## How to Add Your Own SOPs

1. Create a `.md` file in `config/knowledge_base/` (for example `redis_troubleshooting.md`).
2. Split each troubleshooting entry with a level-2 heading (`## `).
3. Restart the PodRCA container so the BM25 index reloads:
   ```bash
   # If using Compose
   podman compose -f deploy/compose.yml restart podrca

   # If using systemd Quadlet
   systemctl --user restart podrca
   ```

## Recommended Section Template

```markdown
# <Service / Stack> Troubleshooting Guide

## 1. <Short Problem Title>
- **Error Pattern / Symptoms**: `<exact log strings or exit codes>`
- **Root Cause**: <1-2 sentences explaining why it happens>
- **SRE Remediation**:
  ```bash
  <concrete podman/linux command to fix or verify>
  ```
```
