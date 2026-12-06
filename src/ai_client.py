"""Async HTTP client for local Ollama REST API (qwen2.5-coder:1.5b)."""

from __future__ import annotations

import os
import re
from pathlib import Path

import httpx

from src.socket_listener import IncidentMetadata

REQUIRED_SECTIONS = (
    "### Incident Summary",
    "### Root Cause Analysis (RCA)",
    "### Key Log Evidence",
    "### Verified Remediation (SOP)",
)

SYSTEM_PROMPT = """You are a Principal Linux & Podman SRE AIOps Assistant.
Write a concise, factual Root Cause Analysis (RCA) in English based ONLY on the provided metadata, resource snapshot, logs, and SOP.
Rules:
- Keep every section brief and clean.
- NEVER copy raw `[*.md :: ...]` headers, Indonesian text, or unformatted SOP paragraphs into your output.
- Put CLI commands inside a single clean ```bash code block.
Reply ONLY with this exact structure:

### Incident Summary
- Container Name: <name>
- Exit Code: <code>
- Failure Category: <one of: OOM / Port Collision / Permission Denied / Dependency Timeout / Application Crash>

### Root Cause Analysis (RCA)
<exactly 2 concise sentences explaining the root cause from logs, exit code, and resource limits>

### Key Log Evidence
```text
<1-2 most relevant log lines, or "No log output captured (process killed by kernel)" if empty>
```

### Verified Remediation (SOP)
<1 short sentence explaining the fix, followed by a single ```bash block with 1-2 concrete commands>"""


def resolve_ollama_url(explicit_url: str | None = None) -> str:
    """Resolve Ollama generate endpoint for host or containerized execution."""
    if explicit_url:
        return explicit_url
    if env_url := os.environ.get("OLLAMA_URL"):
        return env_url
    if Path("/run/.containerenv").exists() or Path("/.dockerenv").exists():
        return "http://host.containers.internal:11434/api/generate"
    return "http://localhost:11434/api/generate"


def validate_and_clean_rca(
    raw_text: str,
    metadata: IncidentMetadata,
    cleaned_logs: str,
    sop_context: str,
    heuristic_category: str,
) -> tuple[str, bool]:
    """Strip reasoning tags, deduplicate repeated sections, and verify 4 required headings."""
    text = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    if not text:
        return "", False

    # Trim accidental duplicate generation if the small model restarts the template
    matches = [m.start() for m in re.finditer(r"^###\s+Incident Summary\b", text, re.MULTILINE)]
    if len(matches) > 1:
        text = text[: matches[1]].strip()

    # Strip any leaked raw RAG chunk dump like "[python_troubleshooting.md :: ...]"
    rag_leak = re.search(r"\n\[[a-z0-9_]+\.md\s*::", text)
    if rag_leak:
        text = text[: rag_leak.start()].strip()

    # Check all 4 sections exist (tolerate optional "(RCA)" or "(SOP)" suffix)
    has_summary = "### Incident Summary" in text
    has_rca = "### Root Cause Analysis" in text
    has_evidence = "### Key Log Evidence" in text
    has_remediation = "### Verified Remediation" in text
    if not (has_summary and has_rca and has_evidence and has_remediation):
        missing = [
            name
            for name, ok in [
                ("Incident Summary", has_summary),
                ("Root Cause Analysis", has_rca),
                ("Key Log Evidence", has_evidence),
                ("Verified Remediation", has_remediation),
            ]
            if not ok
        ]
        print(f"[ai_client] LLM output rejected, missing sections: {missing}", flush=True)
        return "", False

    return text, True


class OllamaAIClient:
    """Client for generating structured RCA Markdown via Ollama."""

    def __init__(
        self,
        url: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        timeout: float = 120.0,
        num_predict: int | None = None,
    ) -> None:
        self.url = resolve_ollama_url(url)
        self.model = model or os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:1.5b")
        self.temperature = temperature
        self.timeout = timeout
        self.num_predict = num_predict or int(os.environ.get("OLLAMA_NUM_PREDICT", "420"))

    @staticmethod
    def build_prompt(
        metadata: IncidentMetadata,
        cleaned_logs: str,
        sop_context: str,
        heuristic_category: str,
        recent_incidents: str = "",
    ) -> str:
        """Assemble a compact prompt combining metadata, resource snapshot, logs, and SOP."""
        log_section = (
            cleaned_logs.strip()
            if cleaned_logs.strip()
            else "(Empty logs — process likely terminated immediately by kernel)"
        )
        mem_str = f"{metadata.memory_limit_mb} MB" if metadata.memory_limit_mb else "unlimited"
        mounts_str = ", ".join(metadata.mounts) if metadata.mounts else "none"
        ports_str = ", ".join(metadata.ports) if metadata.ports else "none"
        recent_block = f"\n=== RECENT INCIDENTS (LAST 5 MIN) ===\n{recent_incidents}\n" if recent_incidents else ""

        return (
            f"=== INCIDENT METADATA & RESOURCE SNAPSHOT ===\n"
            f"Container Name: {metadata.container_name}\n"
            f"Container ID: {metadata.container_id[:12]}\n"
            f"Image: {metadata.image_name}\n"
            f"Exit Code: {metadata.exit_code}\n"
            f"OOMKilled: {metadata.oom_killed}\n"
            f"Memory Limit: {mem_str}\n"
            f"Mounts: {mounts_str}\n"
            f"Ports: {ports_str}\n"
            f"Restart Count: {metadata.restart_count}\n"
            f"Heuristic Category: {heuristic_category}\n"
            f"{recent_block}\n"
            f"=== SANITIZED CONTAINER LOGS (TAIL 50) ===\n"
            f"{log_section}\n\n"
            f"=== RETRIEVED SOP RUNBOOK ===\n"
            f"{sop_context}\n"
        )

    @staticmethod
    def build_fallback_report(
        metadata: IncidentMetadata,
        cleaned_logs: str,
        sop_context: str,
        heuristic_category: str,
        error_reason: str,
    ) -> str:
        """Deterministic fallback report when Ollama is unavailable or invalid."""
        key_lines = (
            " | ".join(cleaned_logs.splitlines()[-2:])
            if cleaned_logs.strip()
            else "No log output captured (process killed by kernel)"
        )
        return (
            f"### Incident Summary\n"
            f"- Container Name: {metadata.container_name}\n"
            f"- Exit Code: {metadata.exit_code}\n"
            f"- Failure Category: {heuristic_category}\n\n"
            f"### Root Cause Analysis (RCA)\n"
            f"Container `{metadata.container_name}` (image `{metadata.image_name}`) exited with "
            f"code `{metadata.exit_code}` (OOMKilled={metadata.oom_killed}). "
            f"Generated by deterministic fallback ({error_reason}).\n\n"
            f"### Key Log Evidence\n"
            f"`{key_lines}`\n\n"
            f"### Verified Remediation (SOP)\n"
            f"{sop_context}\n"
        )

    async def generate_rca(
        self,
        metadata: IncidentMetadata,
        cleaned_logs: str,
        sop_context: str,
        heuristic_category: str,
        recent_incidents: str = "",
    ) -> tuple[str, bool]:
        """Call Ollama API and return (markdown_report, used_llm)."""
        prompt = self.build_prompt(
            metadata, cleaned_logs, sop_context, heuristic_category, recent_incidents
        )
        payload = {
            "model": self.model,
            "system": SYSTEM_PROMPT,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": self.temperature,
                "repeat_penalty": 1.15,
                "num_predict": self.num_predict,
            },
        }

        try:
            print(
                f"[ai_client] Sending prompt to {self.model} at {self.url} "
                f"(prompt_chars={len(prompt)}, num_predict={self.num_predict})",
                flush=True,
            )
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(self.url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                eval_count = data.get("eval_count", 0)
                print(
                    f"[ai_client] Ollama responded HTTP {resp.status_code} "
                    f"(eval_tokens={eval_count})",
                    flush=True,
                )
                raw_response = str(data.get("response") or "")
                cleaned_rca, valid = validate_and_clean_rca(
                    raw_response, metadata, cleaned_logs, sop_context, heuristic_category
                )
                if valid:
                    return cleaned_rca, True
                return (
                    self.build_fallback_report(
                        metadata,
                        cleaned_logs,
                        sop_context,
                        heuristic_category,
                        "invalid or incomplete LLM structure",
                    ),
                    False,
                )
        except Exception as exc:
            print(f"[ai_client] Ollama request failed: {exc}", flush=True)
            return (
                self.build_fallback_report(
                    metadata, cleaned_logs, sop_context, heuristic_category, str(exc)
                ),
                False,
            )
