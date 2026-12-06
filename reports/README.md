# `reports/` — Generated Incident Reports

PodRCA writes all generated Root Cause Analysis (RCA) reports and the incident index into this directory.

> Generated `.md` reports and `incidents_index.json` are gitignored so local runtime data is never committed.

## Generated Files
- `YYYY-MM-DD_HH-MM-SS_<container>.md` — Structured 4-section Markdown RCA report:
  1. `### Incident Summary`
  2. `### Root Cause Analysis (RCA)`
  3. `### Key Log Evidence`
  4. `### Verified Remediation (SOP)`
- `incidents_index.json` — Machine-readable JSON array appending metadata, category, matched SOP sources, latency (`latency_ms`), and `used_llm` status for every processed incident.
