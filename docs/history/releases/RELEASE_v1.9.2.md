# Release Notes — v1.9.2

**Release Date:** 2027-01-02  
**Tag:** `v1.9.2`  
**PyPI Package Version:** `1.9.2`  

EcoTrace **v1.9.2** is a stability and correctness patch. It stops counting GPUs that cannot be read as fully loaded, corrects long RAPL measurements, removes a deadlock in the budget callback and a cloud retry loop that never waited, and repairs region detection, the Keras and Hugging Face callbacks and the Gemini insights.

All users of v1.9.1 should upgrade. **Some reported values will change**, so read section 1 before comparing new results with old ones or relying on an existing `ecotrace gate` budget.

---

## Key Improvements & Bug Fixes in v1.9.2

### 1. Reported Values That Change

| Situation | v1.9.1 | v1.9.2 |
|---|---|---|
| `track_block`, `EmissionsTracker`, `track_emissions` or the Hugging Face and LangChain callbacks, with an AMD or Intel GPU, or an NVIDIA GPU without working NVML | GPU counted at 100% of its TDP, even when idle | GPU not counted |
| Linux with RAPL, when the energy counter restarts during a measurement | CPU energy close to zero | Full CPU energy |
| No region given | Always `GLOBAL` (475 gCO2/kWh) | Intensity of the detected country |
| Totals of a training tracked with `EcoTraceML` or the Keras and PyTorch callbacks | Epochs added on top of the training total, about twice the real value | Training counted once |
| `@eco.track` on a function that raises | Not recorded | Recorded |

### 2. GPU Without Readings Is No Longer Assumed Busy
- `@eco.track_gpu` still estimates from TDP when the GPU cannot be read, because the caller stated that the code uses the GPU.
- NVIDIA GPUs that report utilization but not power are estimated from utilization and TDP instead of being skipped.

### 3. RAPL Counter Wraparound
- The RAPL energy counter restarts from zero when it reaches its maximum. EcoTrace now accounts for this, including several restarts during one long measurement.

### 4. Budget Callback Deadlock
- Calling `eco.pause()` or a tracked function from `on_budget_exceeded` froze the program. The callback now runs after the internal lock is released.

### 5. EcoTrace Cloud Retries
- After a failed export, retries were sent continuously, hundreds per second against a server that answered with errors. They now wait 5 to 60 seconds between attempts.
- Payloads the server rejects as invalid (HTTP 400, 413 and 422) are dropped with a warning instead of blocking the queue.
- `EcoTrace` instances with the same cloud key share one exporter and one retry worker.

### 6. Region Detection Works Again
- The lookup now uses `https://api.country.is/`. The previous service, ip-api.com, answered HTTPS requests with an error, so detection always fell back to `GLOBAL`.
- The lookup runs once per process. Pass a region code or `offline=True` to skip it.

### 7. Update Notice Is Visible
- v1.9.1 logged the notice at a level that is hidden by default. It now appears with the default settings.
- PyPI is queried once per process, and not at all with `quiet=True`, `check_updates=False`, `offline=True` or `ECOTRACE_NO_UPDATE_CHECK=1`.

### 8. Machine Learning Callbacks
- `EcoTraceKerasCallback` works with `model.fit()`, `evaluate()` and `predict()`. Keras calls hooks that the callback did not define.
- The Hugging Face callback logs the emissions so far during training instead of `0`. The new `EmissionsTracker.current_emissions_g()` method returns the same value.
- `EcoTraceML` no longer describes its report as "ISO 14064 Compliant", because that compliance was never assessed. When GPU power cannot be read, the report now says that the values are assumed from the GPU's TDP and are not a measurement.
- Model names such as `org/model` no longer prevent the PDF report and chart from being written, and log dates are in UTC like every other row.

### 9. CodeCarbon Compatibility
- Three-letter country codes such as `USA` and `DEU` are accepted.
- `save_to_file=False` writes no file, including `ecotrace_log.csv`.
- `track_emissions(offline=True)` makes no network requests.

### 10. CLI Fixes
- `ecotrace run` returns the script's own exit code. `sys.exit()` was reported as a failure, which broke CI jobs; `sys.exit("message")` now also prints its message.
- `ecotrace export --json` applies `--run` and `--func`, which were ignored. `export_json()` accepts the same filters as `run` and `func`.
- `ecotrace clean` no longer loses rows from a log started by an old release. `history`, `diff` and `trends` read such logs correctly.

### 11. PDF Reports and Gemini Insights
- PDF reports no longer fail on function names with characters such as `ş` or `ğ`.
- Gemini insights and `ecotrace optimize` use the `google-genai` package, which replaces the unmaintained `google-generativeai`, and the `gemini-flash-latest` model instead of a retired one.

### 12. Flask, Celery and `measure()`
- Flask: a request answered by an earlier `before_request` hook no longer stops the measurement of other requests, and a request that raises no longer leaves the monitor running.
- Celery: revoking a queued task no longer stops the measurement of running tasks.
- `eco.measure()` accepts callables without a `__name__`, such as `functools.partial`.

### 13. Faster Startup
- Memory hardware is detected once per process. On Windows, this saves about one second for every `EcoTrace` instance after the first and every call of a `@track_emissions` function.

### 14. Documentation
- `USAGE.md`: async functions use `@eco.track`; the `@eco.track_async` decorator shown before does not exist. Corrected the description of AMD and Intel GPU support.
- `SUPPORT.md`: updated the network requests, GPU support and CLI reference.

---

## Known Limitations

- `@eco.track` on a generator function measures only its creation. Use `with eco.track_block(...)` around the loop.
- A tracked call shorter than about 50 ms can include CPU load from just before it.
- `powermetrics` readings on Apple Silicon have not been validated; treat CPU energy there as an estimate.

---

## Security & Quality Gates

- **Tests:** added 50 regression tests. The suite no longer writes to the real `~/.ecotrace/retry_queue` directory.
- **Dependencies:** the `ai` and `all` extras install `google-genai` instead of `google-generativeai`.
- **CI:** Python 3.11, 3.12, 3.13 and 3.14 on Ubuntu 24.04.

---

## Upgrade

```bash
pip install --upgrade ecotrace==1.9.2
```

No code changes are required. If you use the AI features, reinstall the extra, because its dependency changed:

```bash
pip install --upgrade "ecotrace[ai]==1.9.2"
```

If your CI uses `ecotrace gate`, check that the budget still fits the corrected values.
