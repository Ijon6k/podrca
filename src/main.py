"""Main daemon orchestrator for the Podman Incident Triage Agent."""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

from src.ai_client import OllamaAIClient
from src.lexical_rag import LexicalRAG
from src.log_parser import classify_incident_heuristic, sanitize_logs
from src.socket_listener import IncidentMetadata, PodmanSocketClient

console = Console()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KB_DIR = PROJECT_ROOT / "config" / "knowledge_base"
DEFAULT_REPORTS_DIR = PROJECT_ROOT / "reports"
_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9_.-]+")


def sanitize_filename_part(name: str) -> str:
    """Sanitize container name for safe report filenames."""
    cleaned = _SAFE_NAME_RE.sub("_", name).strip("._")
    return cleaned or "container"


def load_recent_incidents_context(
    index_path: Path, window_minutes: int = 5, max_items: int = 4
) -> str:
    """Summarize recent crashes within window_minutes for cascading-failure awareness."""
    if not index_path.exists():
        return ""
    try:
        records = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            return ""
    except (OSError, json.JSONDecodeError):
        return ""

    now = datetime.now().astimezone()
    cutoff = now - timedelta(minutes=window_minutes)
    recent_lines: list[str] = []

    for entry in reversed(records):
        ts_raw = entry.get("timestamp")
        if not ts_raw:
            continue
        try:
            ts = datetime.fromisoformat(str(ts_raw))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=now.tzinfo)
        except ValueError:
            continue
        if ts < cutoff:
            break
        age_sec = max(0, int((now - ts).total_seconds()))
        recent_lines.append(
            f"- {age_sec}s ago: {entry.get('container')} "
            f"(exit={entry.get('exitCode')}, category={entry.get('category')})"
        )
        if len(recent_lines) >= max_items:
            break

    return "\n".join(recent_lines)


def append_incident_index(index_path: Path, entry: dict) -> None:
    """Append an incident summary entry to reports/incidents_index.json."""
    index_path.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    if index_path.exists():
        try:
            loaded = json.loads(index_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                records = loaded
        except (OSError, json.JSONDecodeError):
            records = []

    records.append(entry)
    index_path.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


async def process_incident(
    metadata: IncidentMetadata,
    raw_logs: bytes,
    rag: LexicalRAG,
    ai_client: OllamaAIClient,
    reports_dir: Path,
) -> Path:
    """Run the full triage pipeline for a single container 'died' incident."""
    start = time.perf_counter()

    cleaned_logs = sanitize_logs(raw_logs, max_lines=50)
    category = classify_incident_heuristic(cleaned_logs, metadata.exit_code, metadata.oom_killed)
    log_lines = len(cleaned_logs.splitlines()) if cleaned_logs else 0
    print(
        f"[triage_worker] Processing {metadata.container_name} (id={metadata.container_id[:12]}, "
        f"exit={metadata.exit_code}, oom={metadata.oom_killed}, mem_limit={metadata.memory_limit_mb}MB, "
        f"sanitized_lines={log_lines}, heuristic={category})",
        flush=True,
    )

    rag_query = (
        f"{metadata.container_name} {metadata.image_name} "
        f"exit code {metadata.exit_code} oom {metadata.oom_killed} {category} {cleaned_logs}"
    )
    sop_chunks = rag.retrieve(rag_query, top_k=2, max_tokens=200)
    sop_context = rag.format_context(sop_chunks)
    print(
        f"[lexical_rag] Retrieved {len(sop_chunks)} SOP chunk(s): "
        f"{[f'{c.source_file}::{c.title}' for c in sop_chunks]}",
        flush=True,
    )

    index_path = reports_dir / "incidents_index.json"
    recent_incidents = load_recent_incidents_context(index_path, window_minutes=5, max_items=4)
    if recent_incidents:
        print(f"[correlator] Attached recent 5m context ({len(recent_incidents.splitlines())} items)", flush=True)

    rca_markdown, used_llm = await ai_client.generate_rca(
        metadata=metadata,
        cleaned_logs=cleaned_logs,
        sop_context=sop_context,
        heuristic_category=category,
        recent_incidents=recent_incidents,
    )

    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    now_local = datetime.now().astimezone()
    ts_file = now_local.strftime("%Y-%m-%d_%H-%M-%S")
    safe_name = sanitize_filename_part(metadata.container_name)

    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = reports_dir / f"{ts_file}_{safe_name}.md"
    if report_path.exists():
        report_path = reports_dir / f"{ts_file}_{metadata.container_id[:6]}_{safe_name}.md"

    mem_str = f"{metadata.memory_limit_mb} MB" if metadata.memory_limit_mb else "unlimited"
    ts_human = now_local.strftime("%Y-%m-%d %H:%M:%S %Z")
    full_report = (
        f"# Podman Incident Investigation Report\n\n"
        f"- **Timestamp**: {ts_human} (`{now_local.isoformat()}`)\n"
        f"- **Container ID**: `{metadata.container_id[:12]}`\n"
        f"- **Container Name**: `{metadata.container_name}`\n"
        f"- **Image**: `{metadata.image_name}`\n"
        f"- **Exit Code**: `{metadata.exit_code}`\n"
        f"- **OOMKilled**: `{metadata.oom_killed}`\n"
        f"- **Memory Limit**: `{mem_str}`\n"
        f"- **Inference Latency**: `{latency_ms} ms` (LLM: `{ai_client.model if used_llm else 'fallback-heuristic'}`)\n\n"
        f"---\n\n"
        f"{rca_markdown}\n"
    )
    report_path.write_text(full_report, encoding="utf-8")

    index_entry = {
        "timestamp": now_local.isoformat(),
        "container": metadata.container_name,
        "container_id": metadata.container_id[:12],
        "image": metadata.image_name,
        "exitCode": metadata.exit_code,
        "oomKilled": metadata.oom_killed,
        "memory_limit_mb": metadata.memory_limit_mb,
        "category": category,
        "sop_sources": [c.source_file for c in sop_chunks],
        "latency_ms": latency_ms,
        "used_llm": used_llm,
        "report_file": report_path.name,
    }
    append_incident_index(index_path, index_entry)

    console.print(
        f"[bold green]✓ Report saved:[/bold green] {report_path.name} "
        f"[dim](category={category}, exit={metadata.exit_code}, latency={latency_ms}ms, llm={used_llm})[/dim]"
    )
    return report_path


async def run_daemon() -> None:
    """Initialize components and listen for Podman container failure events."""
    kb_dir = Path(os.environ.get("KB_DIR", str(DEFAULT_KB_DIR)))
    reports_dir = Path(os.environ.get("REPORTS_DIR", str(DEFAULT_REPORTS_DIR)))
    dedup_cooldown = float(os.environ.get("DEDUP_COOLDOWN_SECONDS", "15"))

    socket_client = PodmanSocketClient()
    rag = LexicalRAG(kb_dir)
    ai_client = OllamaAIClient()

    console.print(
        Panel.fit(
            f"[bold cyan]PodRCA — Podman Incident Triage Agent[/bold cyan]\n"
            f"Socket   : [yellow]{socket_client.socket_path}[/yellow]\n"
            f"KB Chunks: [green]{len(rag.chunks)}[/green] ({kb_dir})\n"
            f"Ollama   : [blue]{ai_client.url}[/blue] (model: {ai_client.model})\n"
            f"Reports  : [magenta]{reports_dir}[/magenta]\n"
            f"Cooldown : [cyan]{dedup_cooldown}s[/cyan]",
            title="PodRCA Daemon Ready",
        )
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    recent_seen: dict[tuple[str, int], float] = {}
    incident_queue: asyncio.Queue[tuple[IncidentMetadata, bytes]] = asyncio.Queue()

    async def _event_reader() -> None:
        async for metadata, raw_logs in socket_client.stream_die_events():
            key = (metadata.container_name, metadata.exit_code)
            now_mono = time.monotonic()
            last_seen = recent_seen.get(key)
            if last_seen is not None and (now_mono - last_seen) < dedup_cooldown:
                console.print(
                    f"[yellow]~ Crash-loop deduplicated:[/yellow] {metadata.container_name} "
                    f"(exit={metadata.exit_code})"
                )
                continue
            recent_seen[key] = now_mono

            console.print(
                f"[bold red]! Event 'died' captured:[/bold red] {metadata.container_name} "
                f"(exit={metadata.exit_code}, oom={metadata.oom_killed}, log_bytes={len(raw_logs)})"
            )
            await incident_queue.put((metadata, raw_logs))

    async def _triage_worker() -> None:
        while True:
            metadata, raw_logs = await incident_queue.get()
            try:
                await process_incident(metadata, raw_logs, rag, ai_client, reports_dir)
            except Exception as exc:
                console.print(f"[bold red]✗ Failed to process incident:[/bold red] {exc}")
            finally:
                incident_queue.task_done()

    reader_task = asyncio.create_task(_event_reader())
    worker_task = asyncio.create_task(_triage_worker())
    stop_task = asyncio.create_task(stop_event.wait())

    done, pending = await asyncio.wait(
        {reader_task, worker_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
    )
    for task in pending:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    console.print("[yellow]Daemon stopped safely.[/yellow]")


def main() -> None:
    try:
        asyncio.run(run_daemon())
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
