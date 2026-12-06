"""Unit and pipeline tests for Podman Incident Triage Agent."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from src.ai_client import OllamaAIClient, validate_and_clean_rca
from src.lexical_rag import LexicalRAG
from src.log_parser import (
    classify_incident_heuristic,
    sanitize_logs,
    strip_multiplexed_headers,
)
from src.main import process_incident
from src.socket_listener import IncidentMetadata, parse_ignored_exit_codes


def test_strip_multiplexed_headers() -> None:
    msg1 = b"hello stdout\n"
    msg2 = b"error stderr\n"
    frame1 = b"\x01\x00\x00\x00" + len(msg1).to_bytes(4, "big") + msg1
    frame2 = b"\x02\x00\x00\x00" + len(msg2).to_bytes(4, "big") + msg2
    assert strip_multiplexed_headers(frame1 + frame2) == "hello stdout\nerror stderr\n"


def test_sanitize_logs_removes_cri_ansi_and_hex() -> None:
    raw = (
        "2026-11-30T07:28:11.123456789Z stderr F \x1b[31mERROR\x1b[0m: "
        "container abcdef1234567890abcdef12 failed   to bind\n"
        "\n"
        "2026-11-30T07:28:12Z stdout P bind() to 0.0.0.0:80 failed (98: Address already in use)\n"
    )
    cleaned = sanitize_logs(raw, max_lines=50)
    assert "2026-11-30" not in cleaned
    assert "\x1b[" not in cleaned
    assert "abcdef1234567890abcdef12" not in cleaned
    assert "<HEX_ID>" in cleaned
    assert "Address already in use" in cleaned


def test_classify_incident_heuristic() -> None:
    assert classify_incident_heuristic("", 137, True) == "OOM"
    assert classify_incident_heuristic("bind() failed: Address already in use", 1, False) == "Port Collision"
    assert classify_incident_heuristic("sh: can't create /data/file.txt: Permission denied", 1, False) == "Permission Denied"
    assert classify_incident_heuristic("touch: /data/out: Read-only file system", 1, False) == "Permission Denied"
    assert classify_incident_heuristic("TimeoutError: timed out", 1, False) == "Dependency Timeout"
    assert classify_incident_heuristic("ModuleNotFoundError: No module named 'foo'", 1, False) == "Application Crash"


def test_parse_ignored_exit_codes() -> None:
    assert parse_ignored_exit_codes("0, 143") == {0, 143}
    assert parse_ignored_exit_codes("") == {0}


def test_lexical_rag_indexes_and_retrieves(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("## Should Be Ignored\nIgnore readme content.\n", encoding="utf-8")
    (tmp_path / "podman_sop.md").write_text(
        "# Podman Guide\n\n"
        "## 1. Container OOM Killed (Exit Code 137)\n"
        "- **Error Pattern / Symptoms**: `Exit Code: 137`, `OOMKilled: true`, `SIGKILL`, `MemoryError`\n"
        "- **SRE Remediation**: `podman run -d -m 512m <image>`\n",
        encoding="utf-8",
    )
    (tmp_path / "nginx_sop.md").write_text(
        "# Nginx Guide\n\n"
        "## 1. Port Collision / Address in Use\n"
        "- **Error Pattern / Symptoms**: `bind() to 0.0.0.0:80 failed (98: Address already in use)`\n"
        "- **SRE Remediation**: `podman run -d -p 8081:80 nginx:alpine`\n",
        encoding="utf-8",
    )
    (tmp_path / "postgres_sop.md").write_text(
        "# Postgres Guide\n\n"
        "## 1. Wrong Ownership on Data Directory\n"
        '- **Error Pattern / Symptoms**: `FATAL: data directory "/var/lib/postgresql/data" has wrong ownership`\n'
        "- **SRE Remediation**: `podman unshare chown -R 999:999 /path/to/pgdata`\n",
        encoding="utf-8",
    )

    rag = LexicalRAG(tmp_path)
    assert len(rag.chunks) == 3
    assert all(c.source_file != "README.md" for c in rag.chunks)

    oom_chunks = rag.retrieve("exit code 137 OOMKilled SIGKILL memory", top_k=2, max_tokens=200)
    assert oom_chunks
    assert any("137" in c.content or "OOM" in c.title for c in oom_chunks)

    port_chunks = rag.retrieve("bind() to 0.0.0.0:80 failed (98: Address already in use)", top_k=2, max_tokens=200)
    assert port_chunks
    assert port_chunks[0].source_file == "nginx_sop.md"

    pg_chunks = rag.retrieve('FATAL: data directory "/var/lib/postgresql/data" has wrong ownership', top_k=1, max_tokens=200)
    assert pg_chunks
    assert pg_chunks[0].source_file == "postgres_sop.md"


def test_validate_and_clean_rca_deduplicates_and_strips_think() -> None:
    meta = IncidentMetadata("1234567890ab", "chaos-oom", "python:3.11-slim", 137, True)
    duplicated = (
        "<think>Reasoning trace from small model...</think>\n"
        "### Incident Summary\n- Container Name: chaos-oom\n\n"
        "### Root Cause Analysis (RCA)\nOOM.\n\n"
        "### Key Log Evidence\n`Killed`\n\n"
        "### Verified Remediation (SOP)\nUse `-m 512m`.\n\n"
        "### Incident Summary\n- Container Name: chaos-oom\n"
    )
    cleaned, valid = validate_and_clean_rca(duplicated, meta, "", "", "OOM")
    assert valid is True
    assert "<think>" not in cleaned
    assert cleaned.count("### Incident Summary") == 1


def test_process_incident_writes_report_and_index(tmp_path: Path) -> None:
    kb_dir = tmp_path / "kb"
    kb_dir.mkdir()
    (kb_dir / "example.md").write_text(
        "## 1. OOM Kill\n- **Error Pattern / Symptoms**: `Exit Code: 137`, `OOMKilled: true`\n",
        encoding="utf-8",
    )
    reports_dir = tmp_path / "reports"
    rag = LexicalRAG(kb_dir)
    metadata = IncidentMetadata(
        container_id="1234567890abcdef1234567890abcdef",
        container_name="chaos-oom",
        image_name="docker.io/library/python:3.11-slim",
        exit_code=137,
        oom_killed=True,
        memory_limit_mb=20.0,
    )

    ai_client = OllamaAIClient(url="http://127.0.0.1:59999/api/generate", timeout=0.5)

    report_path = asyncio.run(
        process_incident(
            metadata=metadata,
            raw_logs=b"",
            rag=rag,
            ai_client=ai_client,
            reports_dir=reports_dir,
        )
    )

    assert report_path.exists()
    assert re.match(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_chaos-oom\.md$", report_path.name)
    content = report_path.read_text(encoding="utf-8")
    assert "chaos-oom" in content
    assert "### Incident Summary" in content
    assert "### Verified Remediation (SOP)" in content

    index_file = reports_dir / "incidents_index.json"
    assert index_file.exists()
    records = json.loads(index_file.read_text(encoding="utf-8"))
    assert len(records) == 1
    assert records[0]["container"] == "chaos-oom"
    assert records[0]["exitCode"] == 137
    assert records[0]["category"] == "OOM"
