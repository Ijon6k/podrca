# `eval/` — Quantitative Evaluation Suite

CLI evaluation and chart-generation scripts for measuring **PodRCA** accuracy, structure compliance, and latency from `reports/incidents_index.json`.

> Generated outputs (`eval_summary.csv`, `eval_summary.json`, `*.png`) are gitignored.

## Files
- `evaluate.py` — Reads `reports/incidents_index.json` and each `.md` report, compares predictions against ground-truth labels, and exports `eval_summary.csv` and `eval_summary.json`.
- `plot_eval.py` — Generates `chart_accuracy_and_llm.png` and `chart_latency_by_category.png` from `eval_summary.csv`.

## Run
```bash
# Using a local Python venv (with requirements-dev.txt installed)
python eval/evaluate.py
python eval/plot_eval.py
```
