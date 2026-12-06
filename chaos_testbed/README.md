# `chaos_testbed/` — Container Failure Injection Harness

Automated test scripts that trigger real Rootless Podman container failures to verify **PodRCA** end-to-end.

## Scripts & Subdirectories
- `run_chaos_experiments.sh` — Runs **6 deterministic scenarios** sequentially:
  1. `chaos-oom` (`OOM`, Exit 137)
  2. `chaos-web-2` (`Port Collision`, Nginx bind error in shared network namespace)
  3. `chaos-perm` (`Permission Denied` on `chmod 700` bind mount)
  4. `chaos-ro` (`Permission Denied` on `:ro` read-only volume)
  5. `chaos-timeout` (`Dependency Timeout`, TCP connect to `192.0.2.1:5432`)
  6. `chaos-crash` (`Application Crash`, `ModuleNotFoundError`)
- `run_random_chaos.sh` — Runs **9 shuffled scenarios (`shuf`)** with randomized container names (Python OOM, Node.js V8 heap OOM, Nginx port collision, Alpine permission denied, Read-Only FS, DB timeout, Python crash, Postgres startup error, Node.js unhandled rejection).
- `app_oom/`, `app_port/`, `app_perm/`, `app_timeout/` — Standalone per-scenario helpers.

## Usage
```bash
bash chaos_testbed/run_chaos_experiments.sh

# Randomized suite (set ROUNDS=3 for multiple rounds)
ROUNDS=1 bash chaos_testbed/run_random_chaos.sh
```
