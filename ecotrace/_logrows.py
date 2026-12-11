"""Helpers for reading the ``ecotrace_log.csv`` audit log.

Every EcoTrace session writes its rows with a ``RunID``. Reports, gates and
analyses use these helpers so that, by default, they look at the latest run
only instead of every run ever recorded in the same file, and so that a run
started with ``ecotrace run`` is not counted twice (once for the whole script
and once for each function tracked inside it).
"""

import csv
import os

CLI_SCOPE_PREFIX = "cli::"


def read_log_rows(csv_path):
    """Reads the audit log as a list of dict rows, in file order.

    Returns:
        list[dict]: The rows, or an empty list if the file does not exist.
    """
    if not os.path.isfile(csv_path):
        return []
    with open(csv_path, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def row_run_id(row):
    """Returns the row's RunID, or '' for logs written before RunID existed."""
    return (row.get("RunID") or "").strip()


def latest_run_id(rows):
    """Returns the RunID of the most recently written row ('' if none)."""
    for row in reversed(rows):
        run_id = row_run_id(row)
        if run_id:
            return run_id
    return ""


def select_rows(rows, all_runs=False, run_id=None):
    """Selects the rows a report should use.

    Args:
        rows: Rows from :func:`read_log_rows`.
        all_runs: If True, every row is returned.
        run_id: A specific RunID to select. If it does not occur in the log,
            the latest run is used instead.

    Returns:
        list[dict]: The selected rows. Logs without a RunID column are treated
        as a single run, so all of their rows are returned.
    """
    if all_runs or not rows:
        return list(rows)
    run_ids = {row_run_id(r) for r in rows}
    if run_id and run_id in run_ids:
        target = run_id
    else:
        target = latest_run_id(rows)
    if not target:
        return list(rows)
    return [r for r in rows if row_run_id(r) == target]


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def run_totals(rows):
    """Sums carbon and duration without counting nested measurements twice.

    Within one run, a ``cli::<script>`` row from ``ecotrace run`` already
    covers every function tracked inside that script, so when a run has such
    a row only the ``cli::`` rows are summed for that run.

    Returns:
        tuple: ``(total_carbon_gco2, total_duration_s, measurement_count)``
        where the count is the number of valid rows.
    """
    runs = {}
    count = 0
    for row in rows:
        carbon = _to_float(row.get("Carbon(gCO2)", 0))
        duration = _to_float(row.get("Duration(s)", 0))
        if carbon is None or duration is None:
            continue
        count += 1
        is_cli = (row.get("Function") or "").startswith(CLI_SCOPE_PREFIX)
        bucket = runs.setdefault(row_run_id(row), {"cli": [0.0, 0.0, False], "all": [0.0, 0.0]})
        bucket["all"][0] += carbon
        bucket["all"][1] += duration
        if is_cli:
            bucket["cli"][0] += carbon
            bucket["cli"][1] += duration
            bucket["cli"][2] = True

    total_carbon = 0.0
    total_duration = 0.0
    for bucket in runs.values():
        source = bucket["cli"] if bucket["cli"][2] else bucket["all"]
        total_carbon += source[0]
        total_duration += source[1]
    return total_carbon, total_duration, count
