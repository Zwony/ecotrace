# Release Notes — v1.9.1

**Release Date:** 2026-12-11  
**Tag:** `v1.9.1`  
**PyPI Package Version:** `1.9.1`  

EcoTrace **v1.9.1** is a stability and correctness patch. It removes a fixed one-second delay that every tracked call paid in v1.9.0, restores NVIDIA GPU detection, stops the library from prompting or reaching the network when users don't expect it, and fixes several CLI, report and packaging issues found in an end-to-end review of the 1.9.0 release.

All users of v1.9.0 should upgrade. Web services using the Flask, FastAPI or Django middleware, Celery workers, and test suites using the pytest plugin benefit the most.

---

## Key Improvements & Bug Fixes in v1.9.1

### 1. One-Second Overhead Removed From Every Tracked Call
- Fixed a lock ordering issue in `_stop_cpu_monitor` and `_stop_gpu_monitor`: the background sampler thread was joined while the sample lock was still held, so each stop waited out the full `MONITOR_JOIN_TIMEOUT_S` (1.0 s).
- Every `@eco.track` call, `track_block`, the Flask / FastAPI / Django middleware, the Celery plugin and the pytest plugin added about one second per call, request or test. Stopping the monitor now returns immediately.
- Because the sampler is no longer blocked while a measurement runs, average CPU readings are accurate again, and a restarted monitor never leaves two sampler threads running.
- Added regression tests for the stop time and for monitor restarts.

### 2. NVIDIA GPU Detection Restored
- `ecotrace.gpu` imported a module named `nvidia_ml_py`, but the `nvidia-ml-py` package installs the module `pynvml`. GPU detection silently fell back to "no GPU" on every machine.
- The import now uses `pynvml`, with `nvidia_ml_py` kept as a fallback. Tests mock the real module name so this path is covered.

### 3. No Interactive Prompt or Self-Upgrade on Startup
- The update check no longer calls `input()` or runs `pip install --upgrade`. When a newer version exists, EcoTrace logs one line with the upgrade command and continues. Scripts, cron jobs, services and CI runs can no longer hang waiting for an answer.
- Set `check_updates=False` or `ECOTRACE_NO_UPDATE_CHECK=1` to skip the version lookup entirely.

### 4. Offline Means Offline
- `OfflineEmissionsTracker` and the new `EcoTrace(offline=True)` option make no network requests: no update check, no IP-based region lookup, no live grid data and no EcoTrace Cloud exporter.
- The "Data and Privacy" section of `SUPPORT.md` now lists every network call EcoTrace can make and how to turn each one off.

### 5. pytest Plugin Registered Automatically
- Added the missing `pytest11` entry point, so `pytest --ecotrace` works as documented without `-p ecotrace.plugins.pytest_plugin`. The plugin stays inactive unless `--ecotrace` is passed, and `-p ecotrace.plugins.pytest_plugin` keeps working.

### 6. `ecotrace run` Fixes
- The script's own directory is added to `sys.path` before it runs, so a script that imports a sibling module (`import helper`) works the same as with `python script.py`. `sys.path` and `sys.argv` are restored afterwards.
- Uncaught exceptions in the script now print a full traceback.
- Functions tracked inside the script share the run's ID, and totals count the whole-script row once instead of adding the inner measurements on top of it.

### 7. Reports, `gate`, `analyze` and `export` Use the Latest Run
- `ecotrace gate`, `ecotrace analyze`, `EcoTrace.generate_pdf_report()` and `EcoTrace.export_json()` use the latest run by default instead of summing the entire CSV history. `ecotrace history`, `diff` and `trends` count each run once.
- Pass `--all` (or `all_runs=True`) to include every recorded run, as before. Logs written by older versions without a `RunID` column are treated as a single run.
- **Behaviour change for CI:** `ecotrace gate --budget` now compares the budget against the latest run only. Pipelines that relied on the cumulative total should add `--all`.

### 8. PDF Report Layout
- Fixed charts overlapping the statistics and comparison table in the PDF report. Charts now flow from the end of the previous block and continue on a new page when needed.

### 9. Clearer Hardware Messages
- When no RAPL interface exists (cloud VMs, macOS, Windows, some AMD systems), EcoTrace now logs that it is using estimation instead of asking for `sudo`. The permission hint is shown only when the RAPL counters exist but cannot be read.

### 10. Configuration File and Login Hardening
- `~/.ecotrace/config.json` is now written with owner-only permissions (`0600`).
- `ecotrace login` reads the key at a hidden prompt when it is not given on the command line, warns that `--key` can end up in shell history, no longer prints part of the key, and rejects `http://` endpoints other than localhost.

### 11. CLI and Budget Polish
- `ecotrace gate --region` is accepted for compatibility but ignored, because carbon is computed when it is measured; the command now says so.
- When a budget is exceeded in one step, only the "exceeded" message is shown instead of both the 80% warning and the exceeded message.
- `ecotrace --version` no longer falls back to a hard-coded version.

### 12. Documentation & Housekeeping
- README: corrected the `ecotrace run` example (`--table` belongs to `ecotrace analyze`), the comparison table, the GitHub Action example and the BibTeX entries.
- `USAGE.md`: `@eco.track` measures CPU energy; use `@eco.track_gpu` for GPU energy.
- `SUPPORT.md`: region coverage now matches the 209 countries and territories in the bundled data.
- `SECURITY.md`: updated the supported versions table.
- `FAQ.md`: updated the RAPL messages.

---

## Security & Quality Gates

- **Tests:** the suite no longer calls production services and no longer writes to the real `~/.ecotrace` directory. `tests/conftest.py` refuses real HTTP requests and points `HOME` at a temporary directory.
- **Dependencies:** GitHub Actions, documentation and VS Code extension dependency updates merged by Dependabot since v1.9.0 (#261–#276).
- **CI:** Python 3.11, 3.12, 3.13 and 3.14 on Ubuntu 24.04.

---

## Upgrade

```bash
pip install --upgrade ecotrace==1.9.1
```

No code changes are required. If your CI uses `ecotrace gate` and expects the budget to cover every run recorded in `ecotrace_log.csv`, add `--all`.
