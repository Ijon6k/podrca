"""Generate publication-ready evaluation charts from eval/eval_summary.csv."""

from __future__ import annotations

import csv
import json
import os
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def generate_charts(eval_dir: Path) -> None:
    csv_path = eval_dir / "eval_summary.csv"
    json_path = eval_dir / "eval_summary.json"
    if not csv_path.exists() or not json_path.exists():
        raise FileNotFoundError(f"Missing eval_summary.csv/json in {eval_dir}")

    summary = json.loads(json_path.read_text(encoding="utf-8")).get("summary", {})
    with csv_path.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if not rows:
        return

    plt.rcParams.update({"font.sans-serif": "DejaVu Sans", "axes.edgecolor": "#CBD5E1"})

    # 1. Overall Performance Metrics Bar Chart
    fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=150)
    metrics = [
        ("Classification\nAccuracy", float(summary.get("classification_accuracy_pct", 0))),
        ("Structure\nValidity", float(summary.get("structure_validity_pct", 0))),
        ("LLM Usage\nRate", float(summary.get("llm_usage_rate_pct", 0))),
    ]
    labels = [m[0] for m in metrics]
    values = [m[1] for m in metrics]
    colors = ["#0F5257", "#2563EB", "#D97706"]

    bars = ax.bar(labels, values, color=colors, width=0.48, edgecolor="none", zorder=3)
    ax.set_ylim(0, 115)
    ax.set_ylabel("Percentage (%)", fontsize=10, color="#1E293B")
    ax.set_title(
        f"PodRCA Evaluation Summary (n = {summary.get('total_incidents', len(rows))} Incidents)",
        fontsize=12,
        fontweight="bold",
        color="#1E293B",
        pad=12,
    )
    ax.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    for bar, val in zip(bars, values):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            val + 2.5,
            f"{val:.1f}%",
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="bold",
            color="#1E293B",
        )

    out1 = eval_dir / "chart_accuracy_and_llm.png"
    fig.tight_layout()
    fig.savefig(out1)
    plt.close(fig)

    # 2. Mean Latency by Incident Category
    cat_latencies: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        cat = r.get("predicted_category") or "Unknown"
        try:
            cat_latencies[cat].append(float(r.get("latency_ms", 0)) / 1000.0)
        except ValueError:
            pass

    cats = sorted(cat_latencies.keys())
    means = [sum(cat_latencies[c]) / len(cat_latencies[c]) for c in cats]

    fig, ax = plt.subplots(figsize=(8.2, 4.4), dpi=150)
    bars2 = ax.barh(cats, means, color="#0F5257", height=0.52, zorder=3)
    ax.set_xlabel("Mean Inference Latency (seconds)", fontsize=10, color="#1E293B")
    ax.set_title(
        f"Mean Triage Latency per Category (Overall Mean: {float(summary.get('latency_mean_ms', 0))/1000:.2f}s)",
        fontsize=11.5,
        fontweight="bold",
        color="#1E293B",
        pad=12,
    )
    ax.set_xlim(0, max(means) * 1.22 if means else 10)
    ax.grid(axis="x", linestyle="--", alpha=0.4, zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    for bar, val in zip(bars2, means):
        ax.text(
            val + (max(means) * 0.02),
            bar.get_y() + bar.get_height() / 2,
            f"{val:.2f}s",
            va="center",
            ha="left",
            fontsize=9.5,
            fontweight="bold",
            color="#1E293B",
        )

    out2 = eval_dir / "chart_latency_by_category.png"
    fig.tight_layout()
    fig.savefig(out2)
    plt.close(fig)
    print(f"Charts saved: {out1} & {out2}")


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent.parent
    eval_dir = Path(os.environ.get("EVAL_DIR", str(project_root / "eval")))
    generate_charts(eval_dir)
