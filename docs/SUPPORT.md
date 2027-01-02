# Support and Reference

## Troubleshooting

**`psutil.AccessDenied` — Permission Denied**
Run with elevated privileges or disable child process tracking if it is not required. EcoTrace will continue to operate in degraded mode.

**Missing GPU Drivers (NVIDIA / WMI)**
EcoTrace detects the failure and falls back to CPU-only monitoring automatically. No configuration change is needed.

**`NoSuchProcess` Error**
Occurs with extremely short-lived subprocess targets. The affected sample is discarded and monitoring continues.

**RAPL Not Available (Windows / macOS)**
EcoTrace automatically selects the Boavizta advanced estimation model when RAPL hardware counters are unavailable.

---

## Data and Privacy

EcoTrace is local-first: measurements are computed and stored on your machine. These are all the network requests EcoTrace can make:

- **Update Check** — on by default: one request to PyPI per process. Skipped with `quiet=True`. It only logs a notice and never prompts or installs anything. Disable with `check_updates=False` or `ECOTRACE_NO_UPDATE_CHECK=1`.
- **Region Detection** — when no region is given (`region_code="GLOBAL"`), EcoTrace looks up your country from your IP address via api.country.is, once per process. Pass a region code such as `region_code="DE"` to skip it.
- **Live Grid API** — when `grid_api_key` or the `ECOTRACE_GRID_API_KEY` environment variable is set, requests go to Electricity Maps.
- **Gemini AI Insights** — when `api_key` or the `GEMINI_API_KEY` environment variable is set, PDF report data is sent to Google Gemini.
- **EcoTrace Cloud** — when you have run `ecotrace login` or set `ECOTRACE_CLOUD_KEY`, measurements are exported to EcoTrace Cloud.

To guarantee that no request is made, use `EcoTrace(offline=True)` or `OfflineEmissionsTracker`.

---

## Global Coverage

EcoTrace ships static carbon intensity averages for 209 countries and territories (Ember Climate) and can use live zone data from Electricity Maps. The table below lists a selection.

| Code | Country | gCO2/kWh | | Code | Country | gCO2/kWh |
|------|---------|----------:|-|------|---------|----------:|
| SE | Sweden | 13 | | US | United States | 367 |
| NO | Norway | 26 | | DE | Germany | 385 |
| FR | France | 55 | | TR | Turkey | 475 |
| CH | Switzerland | 95 | | PL | Poland | 635 |
| CA | Canada | 130 | | IN | India | 708 |
| NZ | New Zealand | 148 | | AU | Australia | 790 |
| BR | Brazil | 175 | | ZA | South Africa | 840 |
| FI | Finland | 191 | | NG | Nigeria | 430 |
| AT | Austria | 210 | | ID | Indonesia | 713 |
| GB | United Kingdom | 233 | | CN | China | 555 |
| ES | Spain | 241 | | KR | South Korea | 415 |
| NL | Netherlands | 283 | | JP | Japan | 463 |
| PT | Portugal | 195 | | TW | Taiwan | 510 |
| BE | Belgium | 165 | | AE | UAE | 370 |
| IE | Ireland | 322 | | SG | Singapore | 408 |
| DK | Denmark | 150 | | TH | Thailand | 490 |
| CZ | Czech Republic | 410 | | MY | Malaysia | 585 |
| HU | Hungary | 233 | | PH | Philippines | 520 |
| RO | Romania | 290 | | EG | Egypt | 460 |
| IT | Italy | 371 | | AR | Argentina | 321 |
| GR | Greece | 334 | | CO | Colombia | 196 |
| UA | Ukraine | 312 | | CL | Chile | 300 |
| IL | Israel | 450 | | KE | Kenya | 47 |
| MX | Mexico | 450 | | | | |

> For live carbon intensity data, provide a `grid_api_key` from [Electricity Maps](https://www.electricitymaps.com/).

---

## Supported Hardware

### CPU

- Intel Core and Xeon (all generations in expanded database — 6,980+ unique models, 100% verified TDP)
- AMD Ryzen and EPYC
- Apple M1, M2, M3, M4

### GPU

- NVIDIA — via NVML (`pip install ecotrace[gpu]`)
- AMD and Intel — detected via WMI on Windows, but their load cannot be read
- Without readings, only `@eco.track_gpu` includes the GPU, estimated from its TDP at full load

### RAM

- DDR4 and DDR5 (auto-detected from system profile)
- Estimation model: 0.375 W per GB

---

## CLI Reference

| Command | Description |
|---------|-------------|
| `ecotrace run <script.py>` | Profile a script without modifying it |
| `ecotrace gate --budget <gCO2>` | Exit code 1 if the latest run exceeds the budget (`--all` for every run) |
| `ecotrace analyze -f <log.csv>` | Analyze a saved CSV emission log |
| `ecotrace export -f <log.csv>` | Export log to JSON (`--csv` for CSV, `--run` and `--func` to filter) |
| `ecotrace benchmark` | Run a standard CPU benchmark and report emissions |

---

## Region Code Reference

Pass the ISO 3166-1 alpha-2 code (`DE`) or alpha-3 code (`DEU`) as `region_code` when initializing EcoTrace:

```python
eco = EcoTrace(region_code="DE")
```

If the code is unrecognized, EcoTrace defaults to `GLOBAL` (475 gCO2/kWh). To use live data, pass a `grid_api_key` alongside the region code.
