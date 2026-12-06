"""Quantitative evaluation script for Podman Incident Triage Agent reports."""

from __future__ import annotations

import csv
import json
import math
import os
from pathlib import Path

from rich.console import Console
from rich.table import Table

console = Console()

REQUIRED_HEADINGS = (
    "### Incident Summary",
    "### Root Cause Analysis (RCA)",
    "### Key Log Evidence",
    "### Verified Remediation (SOP)",
)

GROUND_TRUTH: dict[str, str] = {
    "chaos-oom": "OOM",
    "chaos-web-2": "Port Collision",
    "chaos-perm": "Permission Denied",
    "chaos-ro": "Permission Denied",
    "chaos-timeout": "Dependency Timeout",
    "chaos-crash": "Application Crash",
    "demo-oom": "OOM",
    "demo-port": "Port Collision",
    "demo-perm": "Permission Denied",
    "demo-timeout": "Dependency Timeout",
    "demo-crash": "Application Crash",
}

PREFIX_GROUND_TRUTH: tuple[tuple[str, str], ...] = (
    ("worker-img-", "OOM"),
    ("node-oom-", "OOM"),
    ("edge-proxy-dup-", "Port Collision"),
    ("upload-svc-", "Permission Denied"),
    ("ro-svc-", "Permission Denied"),
    ("billing-api-", "Dependency Timeout"),
    ("etl-job-", "Application Crash"),
    ("pg-analytics-", "Application Crash"),
    ("node-ssr-", "Application Crash"),
)


def resolve_expected_category(container_name: str) -> str | None:
    if container_name in GROUND_TRUTH:
        return GROUND_TRUTH[container_name]
    for prefix, category in PREFIX_GROUND_TRUTH:
        if container_name.startswith(prefix):
            return category
    return None


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def evaluate_reports(reports_dir: Path, eval_dir: Path) -> dict:
    index_path = reports_dir / "incidents_index.json"
    if not index_path.exists():
        console.print(f"[red]No incidents_index.json found in {reports_dir}[/red]")
        return {}

    records = json.loads(index_path.read_text(encoding="utf-8"))
    if not isinstance(records, list) or not records:
        console.print("[yellow]incidents_index.json is empty.[/yellow]")
        return {}

    evaluated_rows: list[dict] = []
    latencies: list[float] = []
    llm_ok = 0
    structure_ok = 0
    labeled_total = 0
    correct_total = 0

    for rec in records:
        container = str(rec.get("container", ""))
        predicted = str(rec.get("category", ""))
        expected = resolve_expected_category(container)
        is_correct = (predicted == expected) if expected else None

        if expected is not None:
            labeled_total += 1
            if is_correct:
                correct_total += 1

        used_llm = bool(rec.get("used_llm", False))
        if used_llm:
            llm_ok += 1

        latency = float(rec.get("latency_ms", 0.0))
        latencies.append(latency)

        report_file = reports_dir / str(rec.get("report_file", ""))
        has_valid_structure = False
        if report_file.exists():
            content = report_file.read_text(encoding="utf-8")
            has_valid_structure = all(h in content for h in REQUIRED_HEADINGS)
        if has_valid_structure:
            structure_ok += 1

        evaluated_rows.append(
            {
                "timestamp": rec.get("timestamp", ""),
                "container": container,
                "exitCode": rec.get("exitCode", ""),
                "expected_category": expected or "N/A",
                "predicted_category": predicted,
                "correct": str(is_correct) if is_correct is not None else "N/A",
                "used_llm": used_llm,
                "valid_structure": has_valid_structure,
                "latency_ms": latency,
                "report_file": rec.get("report_file", ""),
            }
        )

    total = len(evaluated_rows)
    accuracy = round((correct_total / labeled_total) * 100, 2) if labeled_total else 0.0
    llm_rate = round((llm_ok / total) * 100, 2)
    struct_rate = round((structure_ok / total) * 100, 2)
    mean_lat = round(sum(latencies) / total, 2)
    p95_lat = round(percentile(latencies, 0.95), 2)

    summary = {
        "total_incidents": total,
        "labeled_incidents": labeled_total,
        "classification_accuracy_pct": accuracy,
        "llm_usage_rate_pct": llm_rate,
        "structure_validity_pct": struct_rate,
        "latency_mean_ms": mean_lat,
        "latency_p95_ms": p95_lat,
        "latency_min_ms": round(min(latencies), 2),
        "latency_max_ms": round(max(latencies), 2),
    }

    eval_dir.mkdir(parents=True, exist_ok=True)
    csv_path = eval_dir / "eval_summary.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(evaluated_rows[0].keys()))
        writer.writeheader()
        writer.writerows(evaluated_rows)

    json_path = eval_dir / "eval_summary.json"
    json_path.write_text(
        json.dumps({"summary": summary, "rows": evaluated_rows}, indent=2) + "\n",
        encoding="utf-8",
    )

    table = Table(title="PodRCA — Evaluation Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="bold green")
    for k, v in summary.items():
        table.add_row(k, str(v))
    console.print(table)
    console.print(f"Saved: {csv_path} & {json_path}")
    return summary


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent.parent
    reports_dir = Path(os.environ.get("REPORTS_DIR", str(project_root / "reports")))
    eval_dir = Path(os.environ.get("EVAL_DIR", str(project_root / "eval")))
    evaluate_reports(reports_dir, eval_dir)
