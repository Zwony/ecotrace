"""Helpers for reading the ``ecotrace_log.csv`` audit log by run."""

import csv
import os

CLI_SCOPE_PREFIX = "cli::"
ML_SCOPE_PREFIX = "ml::"
ML_EPOCH_PREFIX = "ml::epoch_"

LOG_COLUMNS = ["Date", "Function", "Duration(s)", "Carbon(gCO2)", "Region",
               "AvgCPU(%)", "FilePath", "Line", "RunID", "RunLabel"]


def read_log(csv_path):
    """Reads the audit log as ``(columns, rows)``, rows being dicts in file order.

    A log started by an old release keeps its short header while newer releases
    append rows with more columns. Such a log is read with the current columns,
    so no value is lost. Missing values are read as ''.
    """
    if not os.path.isfile(csv_path):
        return [], []
    with open(csv_path, "r", newline="", encoding="utf-8") as f:
        lines = [line for line in csv.reader(f) if line]
    if not lines:
        return [], []
    columns, records = lines[0], lines[1:]
    if columns == LOG_COLUMNS[:len(columns)] and any(len(r) > len(columns) for r in records):
        columns = LOG_COLUMNS
    padding = [""] * len(columns)
    return columns, [dict(zip(columns, r + padding)) for r in records]


def read_log_rows(csv_path):
    """Reads the audit log as a list of dict rows, in file order.

    Returns:
        list[dict]: The rows, or an empty list if the file does not exist.
    """
    return read_log(csv_path)[1]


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


def filter_rows(rows, run=None, func=None):
    """Keeps rows whose RunID or RunLabel is ``run`` and whose Function is ``func``."""
    if run:
        rows = [r for r in rows if run in (r.get("RunID"), r.get("RunLabel"))]
    if func:
        rows = [r for r in rows if r.get("Function") == func]
    return rows


def _covered_epoch_rows(rows):
    """Returns the ids of epoch rows already included in an ``ml::<model>`` row.

    Epochs are logged as ``ml::epoch_<n>::<model>[, loss=<x>]``. Epochs of a
    training that never finished have no total row and are not covered.
    """
    totals = {}
    for row in rows:
        name = row.get("Function") or ""
        if name.startswith(ML_SCOPE_PREFIX) and not name.startswith(ML_EPOCH_PREFIX):
            totals.setdefault(row_run_id(row), set()).add(name[len(ML_SCOPE_PREFIX):])
    covered = set()
    for row in rows:
        name = row.get("Function") or ""
        if name.startswith(ML_EPOCH_PREFIX):
            model = name[len(ML_EPOCH_PREFIX):].partition("::")[2]
            models = totals.get(row_run_id(row), ())
            if model in models or model.rpartition(", loss=")[0] in models:
                covered.add(id(row))
    return covered


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def run_totals(rows):
    """Sums carbon and duration without counting nested measurements twice.

    Within one run, a ``cli::<script>`` row from ``ecotrace run`` already
    covers every function tracked inside that script, so when a run has such
    a row only the ``cli::`` rows are summed for that run. In the same way,
    ``ml::epoch_*`` rows are left out when the training's total row exists.

    Returns:
        tuple: ``(total_carbon_gco2, total_duration_s, measurement_count)``
        where the count is the number of valid rows.
    """
    rows = list(rows)
    covered_epochs = _covered_epoch_rows(rows)
    runs = {}
    count = 0
    for row in rows:
        carbon = _to_float(row.get("Carbon(gCO2)", 0))
        duration = _to_float(row.get("Duration(s)", 0))
        if carbon is None or duration is None:
            continue
        count += 1
        if id(row) in covered_epochs:
            continue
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
