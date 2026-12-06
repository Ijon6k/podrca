# `config/` — Troubleshooting Knowledge Base

This directory holds the Markdown Standard Operating Procedures (SOPs) under [`knowledge_base/`](knowledge_base/README.md).

## How It Works
- At startup, `src/lexical_rag.py` reads every `*.md` file in `config/knowledge_base/` (skipping `README.md`), splits them by `##` headings, and indexes them with **BM25**.
- `example_troubleshooting.md` is included as a generic starter template covering the 5 standard failure categories.
- You can drop additional `.md` runbooks into `config/knowledge_base/` (they are gitignored by default) and restart the `podrca` container to reload the index.
