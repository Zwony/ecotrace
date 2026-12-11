import os
import sys
import pytest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
from ecotrace.cli import main, _cmd_analyze, _cmd_export, _cmd_benchmark, _print_function_table

@pytest.fixture
def dummy_script(tmp_path):
    script_file = tmp_path / "dummy.py"
    script_file.write_text("print('dummy')")
    return str(script_file)

@patch("ecotrace.cli.runpy.run_path")
def test_cli_run_success(mock_run_path, dummy_script):
    test_args = ["ecotrace", "run", dummy_script]
    with patch.object(sys, 'argv', test_args):
        with pytest.raises(SystemExit) as exc:
            main()
    mock_run_path.assert_called_once_with(dummy_script, run_name="__main__")
    assert exc.value.code == 0


@pytest.fixture
def export_environment(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("ecotrace.core.load_cli_config", lambda: {})
    monkeypatch.setattr("ecotrace.core.identify_user_region", lambda: None)
    monkeypatch.setattr("ecotrace.core.get_all_gpu_info", lambda *_: [])
    monkeypatch.setattr(
        "ecotrace.core.get_ram_info", lambda: {"total_gb": 8, "type": "DDR4"}
    )
    monkeypatch.setattr(
        "ecotrace.core.get_cpu_info",
        lambda *_: {"brand": "Test CPU", "cores": 1, "tdp": 10},
    )
    monkeypatch.setattr(
        "ecotrace.core.HardwareMonitor",
        lambda: SimpleNamespace(
            rapl_available=False, apple_silicon_available=False,
            get_cpu_energy_j=lambda: None,
            estimate_cpu_power_w=lambda *_: 0.0,
        ),
    )
    for name in (
        "ECOTRACE_CLOUD_KEY", "GEMINI_API_KEY", "ECOTRACE_GRID_API_KEY"
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("suffix", [".csv", ".CSV"])
def test_cli_run_exports_csv_session(
    dummy_script, tmp_path, export_environment, capsys, suffix
):
    import csv
    import json

    output = tmp_path / ("session" + suffix)
    with patch.object(
        sys, "argv", ["ecotrace", "run", "-o", str(output), dummy_script]
    ):
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 0
    with output.open(newline="", encoding="utf-8") as report:
        rows = list(csv.DictReader(report))
    assert len(rows) == 1
    assert rows[0]["region"]
    assert rows[0]["run_id"]
    assert float(rows[0]["duration_s"]) >= 0
    assert float(rows[0]["total_carbon_gco2"]) >= 0
    assert "cpu" in json.loads(rows[0]["hardware"])
    console = capsys.readouterr().out
    assert "Carbon Summary Report" in console
    assert "[EXPORT] CSV report written:" in console


def test_cli_run_output_defaults_to_json(
    dummy_script, tmp_path, export_environment
):
    import json

    output = tmp_path / "session.report"
    with patch.object(
        sys, "argv", ["ecotrace", "run", "--output", str(output), dummy_script]
    ):
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert "meta" in report
    assert "summary" in report


def test_cli_run_file_not_found(capsys):
    test_args = ["ecotrace", "run", "non_existent_file.py"]
    with patch.object(sys, 'argv', test_args):
        with pytest.raises(SystemExit) as exc:
            main()
    captured = capsys.readouterr()
    assert "[ERROR] File not found" in captured.out
    assert exc.value.code == 1

def test_cli_analyze_no_file(capsys):
    test_args = ["ecotrace", "analyze", "-f", "missing_log.csv"]
    with patch.object(sys, 'argv', test_args):
        with pytest.raises(SystemExit) as exc:
            main()
    captured = capsys.readouterr()
    assert "[ERROR] Log file not found" in captured.out
    assert exc.value.code == 1

def test_cli_analyze_success(tmp_path, capsys):
    csv_file = tmp_path / "test_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line\n"
        "2026-04-23 12:00,dummy_func,1.0,0.5,TR,10.0,dummy.py,1\n"
    )
    
    class Args:
        file = str(csv_file)
    
    _cmd_analyze(Args())
    captured = capsys.readouterr()
    assert "dummy_func" in captured.out
    assert "0.5" in captured.out

def test_cli_analyze_table_flag(tmp_path, capsys):
    csv_file = tmp_path / "table_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line\n"
        "2026-04-23 12:00,hot_loop,1.0,0.5,TR,10.0,dummy.py,1\n"
        "2026-04-23 12:01,io_task,2.0,0.4,TR,20.0,dummy.py,2\n"
    )

    class Args:
        file = str(csv_file)
        table = True

    _cmd_analyze(Args())
    out = capsys.readouterr().out

    assert "+---" in out
    assert "| Function" in out
    assert "| hot_loop" in out
    assert "| io_task" in out
    # The TOTAL row aggregates every row in the log
    assert "| TOTAL" in out
    assert "0.90000000" in out
    assert "3.0000" in out
    # Every table row is properly closed by a border character
    for line in out.splitlines():
        if line.startswith("|"):
            assert line.endswith("|")

def test_cli_analyze_table_fits_narrow_terminal(tmp_path, capsys, monkeypatch):
    """Regression: on a 40-column terminal the table must stay within width."""
    csv_file = tmp_path / "narrow_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line\n"
        "2026-04-23 12:00,preprocess_batch,1.0,0.5,TR,10.0,dummy.py,1\n"
    )

    class Args:
        file = str(csv_file)
        table = True

    monkeypatch.setattr(
        "shutil.get_terminal_size", lambda *args, **kwargs: os.terminal_size((40, 20))
    )

    _cmd_analyze(Args())
    out = capsys.readouterr().out

    # Calls column is dropped in the compact layout for very narrow terminals
    assert "Calls" not in out
    assert "| Function" in out
    assert "| TOTAL" in out
    table_lines = [l for l in out.splitlines() if l.startswith(("|", "+"))]
    assert table_lines
    assert max(len(l) for l in table_lines) <= 40

def test_cli_analyze_table_standard_layout_on_wide_terminal(tmp_path, capsys, monkeypatch):
    csv_file = tmp_path / "wide_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line\n"
        "2026-04-23 12:00,hot_loop,1.0,0.5,TR,10.0,dummy.py,1\n"
    )

    class Args:
        file = str(csv_file)
        table = True

    monkeypatch.setattr(
        "shutil.get_terminal_size", lambda *args, **kwargs: os.terminal_size((80, 24))
    )

    _cmd_analyze(Args())
    out = capsys.readouterr().out

    assert "| Calls" in out
    assert "| TOTAL" in out
    table_lines = [l for l in out.splitlines() if l.startswith(("|", "+"))]
    assert table_lines
    assert max(len(l) for l in table_lines) <= 80

def test_cli_analyze_table_truncates_long_names(tmp_path, capsys):
    csv_file = tmp_path / "long_name_log.csv"
    long_name = "very_long_function_name_" * 3
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line\n"
        f"2026-04-23 12:00,{long_name},1.0,0.5,TR,10.0,dummy.py,1\n"
    )

    class Args:
        file = str(csv_file)
        table = True

    _cmd_analyze(Args())
    out = capsys.readouterr().out

    assert "..." in out
    # Table lines stay bounded regardless of the raw function name length
    table_lines = [line for line in out.splitlines() if line.startswith("|")]
    assert table_lines
    assert all(len(line) <= 72 for line in table_lines)

def test_cli_analyze_table_empty_log(tmp_path, capsys):
    csv_file = tmp_path / "empty_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line\n"
    )

    class Args:
        file = str(csv_file)
        table = True

    _cmd_analyze(Args())
    out = capsys.readouterr().out

    # Graceful degradation: the empty-log notice, no table artifacts
    assert "no measurements recorded" in out
    assert "| Function" not in out
    assert "+---" not in out

def test_cli_analyze_default_output_has_no_table(tmp_path, capsys):
    csv_file = tmp_path / "plain_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line\n"
        "2026-04-23 12:00,dummy_func,1.0,0.5,TR,10.0,dummy.py,1\n"
    )

    class Args:
        file = str(csv_file)

    _cmd_analyze(Args())
    out = capsys.readouterr().out

    assert "dummy_func" in out
    assert "0.5" in out
    assert "| Function" not in out
    assert "+---" not in out

def test_cli_analyze_table_flag_via_main(tmp_path, capsys):
    csv_file = tmp_path / "main_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line\n"
        "2026-04-23 12:00,dummy_func,1.0,0.5,TR,10.0,dummy.py,1\n"
    )
    test_args = ["ecotrace", "analyze", "-f", str(csv_file), "--table"]
    with patch.object(sys, 'argv', test_args):
        main()
    out = capsys.readouterr().out

    assert "| Function" in out
    assert "| TOTAL" in out
    assert "0.50000000" in out


def test_cli_function_table_terminal_widths(capsys):
    funcs = [("compute_heavy", {"calls": 5, "carbon": 0.0025, "duration": 1.25})]
    for width in (20, 25, 27, 35, 45, 60, 100):
        with patch("shutil.get_terminal_size", return_value=os.terminal_size((width, 24))):
            _print_function_table(funcs, total_carbon=0.0025, total_duration=1.25)
            out = capsys.readouterr().out
            assert "| Function" in out
            assert "| TOTAL" in out
            assert "0.00250000" in out


def test_cli_export_invalid_format(capsys):
    class Args:
        format = "xml"
        output = "test.json"
    with pytest.raises(SystemExit) as exc:
        _cmd_export(Args())
    captured = capsys.readouterr()
    assert "[ERROR] Unsupported format: xml" in captured.out
    assert exc.value.code == 1

@patch("ecotrace.core.EcoTrace.export_json")
def test_cli_export_success(mock_export, capsys):
    class Args:
        format = "json"
        output = "test_out.json"
    _cmd_export(Args())
    mock_export.assert_called_once()
    captured = capsys.readouterr()
    assert "[EXPORT] JSON report created successfully" in captured.out

def test_cli_benchmark(capsys):
    class Args:
        iterations = 1000  # Small number for fast test
    
    _cmd_benchmark(Args())
    captured = capsys.readouterr()
    assert "EcoTrace - Overhead Benchmark Results" in captured.out
    assert "Baseline (avg)" in captured.out
    assert "EcoTrace (avg)" in captured.out


def test_cli_history_missing_file(capsys):
    class Args:
        file = "non_existent_history.csv"
        runs = None
    from ecotrace.cli import _cmd_history
    with pytest.raises(SystemExit) as exc:
        _cmd_history(Args())
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert "[ERROR] Log file not found" in captured.out


def test_cli_history_success(tmp_path, capsys):
    csv_file = tmp_path / "history_test_log.csv"
    # Write a test CSV with RunID and RunLabel
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line,RunID,RunLabel\n"
        "2026-06-13 12:00,func_a,1.5,0.25,TR,10.0,dummy.py,1,run123,label123\n"
        "2026-06-13 12:05,func_b,2.0,0.35,TR,12.0,dummy.py,5,run123,label123\n"
        "2026-06-13 12:10,func_c,1.0,0.15,US,15.0,dummy.py,10,,legacy_label\n"
    )
    
    class Args:
        file = str(csv_file)
        runs = None

    from ecotrace.cli import _cmd_history
    _cmd_history(Args())
    captured = capsys.readouterr()
    # Check if run123 and legacy are summarized properly
    assert "run123" in captured.out
    assert "label123" in captured.out
    assert "legacy" in captured.out
    assert "0.6000" in captured.out  # sum of carbon for run123
    assert "0.1500" in captured.out  # carbon for legacy


def test_cli_trends_success(tmp_path, capsys):
    csv_file = tmp_path / "trends_test_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line,RunID,RunLabel\n"
        "2026-06-13 12:00,func_a,1.5,0.25,TR,10.0,dummy.py,1,run123,label123\n"
        "2026-06-13 12:05,func_b,2.0,0.75,TR,12.0,dummy.py,5,run456,label456\n"
    )

    class Args:
        file = str(csv_file)
        runs = 5

    from ecotrace.cli import _cmd_trends
    _cmd_trends(Args())
    captured = capsys.readouterr()
    assert "EcoTrace — Carbon Trends" in captured.out
    assert "run123" in captured.out
    assert "run456" in captured.out




def test_cli_export_csv(tmp_path, capsys):
    csv_file = tmp_path / "export_test_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line,RunID,RunLabel\n"
        "2026-06-13 12:00,func_a,1.5,0.25,TR,10.0,dummy.py,1,run1,label1\n"
        "2026-06-13 12:05,func_b,2.0,0.75,TR,12.0,dummy.py,5,run2,label2\n"
    )
    out_file = tmp_path / "filtered_out.csv"
    
    class Args:
        format = "csv"
        file = str(csv_file)
        output = str(out_file)
        run = "run1"
        func = None
        
    from ecotrace.cli import _cmd_export
    _cmd_export(Args())
    captured = capsys.readouterr()
    assert "Filtered CSV report written" in captured.out
    
    # Read output and verify it is filtered
    content = out_file.read_text()
    assert "func_a" in content
    assert "func_b" not in content

def test_cli_diff_success(tmp_path, capsys):
    csv_file = tmp_path / "diff_test_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line,RunID,RunLabel\n"
        "2026-06-13 12:00,func_a,1.0,0.20,TR,10.0,dummy.py,1,run1,label1\n"
        "2026-06-13 12:05,func_b,2.0,0.30,TR,12.0,dummy.py,5,run2,label2\n"
    )
    
    class Args:
        file = str(csv_file)
        run_ids = ["run1", "run2"]
        latest = False
        
    from ecotrace.cli import _cmd_diff
    _cmd_diff(Args())
    captured = capsys.readouterr()
    assert "EcoTrace — Run Comparison Report" in captured.out
    assert "run1" in captured.out
    assert "run2" in captured.out
    assert "+0.10000000" in captured.out # carbon delta

def test_cli_clean_success(tmp_path, capsys):
    csv_file = tmp_path / "clean_test_log.csv"
    csv_file.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line,RunID,RunLabel\n"
        "2026-06-11 12:00,func_a,1.0,0.20,TR,10.0,dummy.py,1,run1,label1\n"
        "2026-06-12 12:00,func_b,2.0,0.30,TR,12.0,dummy.py,5,run2,label2\n"
        "2026-06-13 12:00,func_c,3.0,0.40,TR,12.0,dummy.py,10,run3,label3\n"
    )
    
    class Args:
        file = str(csv_file)
        before = "2026-06-12"
        keep_runs = None
        
    from ecotrace.cli import _cmd_clean
    _cmd_clean(Args())
    captured = capsys.readouterr()
    assert "Trimmed 1 entries" in captured.out
    assert os.path.exists(str(csv_file) + ".bak")
    
    # Read output and verify first entry is deleted
    content = csv_file.read_text()
    assert "func_a" not in content
    assert "func_b" in content
    assert "func_c" in content

def test_cli_reset_success(tmp_path, capsys):
    csv_file = tmp_path / "reset_test_log.csv"
    csv_file.write_text("dummy content")
    
    class Args:
        file = str(csv_file)
        yes = True
        
    from ecotrace.cli import _cmd_reset
    _cmd_reset(Args())
    assert not os.path.exists(csv_file)




# =========================================================================
# 1.9.1 regressions: run scope, history aggregation and `ecotrace run`
# =========================================================================

_LOG_HEADER = "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line,RunID,RunLabel\n"


def _write_two_run_log(path):
    path.write_text(
        _LOG_HEADER
        + "2026-12-01 10:00:00,old_func,1.0,5.00000000,TR,10.00,a.py,1,run_old,\n"
        + "2026-12-02 10:00:00,work,1.0,0.40000000,TR,10.00,s.py,3,run_new,\n"
        + "2026-12-02 10:00:01,cli::s.py,1.5,0.50000000,TR,10.00,N/A,N/A,run_new,\n"
    )


def test_cli_gate_uses_latest_run_and_counts_script_once(tmp_path, capsys):
    """gate looked at every run ever logged and summed nested rows twice."""
    log = tmp_path / "ecotrace_log.csv"
    _write_two_run_log(log)
    with patch.object(sys, "argv", ["ecotrace", "gate", "--budget", "1.0", "-f", str(log)]):
        with pytest.raises(SystemExit) as exc:
            main()
    out = capsys.readouterr().out
    assert exc.value.code == 0
    assert "latest run (run_new)" in out
    assert "0.50000000" in out  # the cli:: row covers the nested `work` row

    with patch.object(sys, "argv", ["ecotrace", "gate", "--budget", "1.0", "--all", "-f", str(log)]):
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 1
    assert "5.50000000" in capsys.readouterr().out


def test_cli_gate_legacy_log_without_runid_counts_all_rows(tmp_path, capsys):
    log = tmp_path / "legacy.csv"
    log.write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region\n"
        "2026-01-01 10:00:00,a,1.0,0.6,TR\n"
        "2026-01-02 10:00:00,b,1.0,0.6,TR\n"
    )
    with patch.object(sys, "argv", ["ecotrace", "gate", "--budget", "1.0", "-f", str(log)]):
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 1


def test_cli_analyze_defaults_to_latest_run(tmp_path, capsys):
    log = tmp_path / "ecotrace_log.csv"
    _write_two_run_log(log)
    _cmd_analyze(SimpleNamespace(file=str(log), table=False, all=False))
    out = capsys.readouterr().out
    assert "old_func" not in out
    assert "Total Carbon   : 0.50000000 gCO2" in out

    _cmd_analyze(SimpleNamespace(file=str(log), table=False, all=True))
    out = capsys.readouterr().out
    assert "old_func" in out
    assert "Total Carbon   : 5.50000000 gCO2" in out


def test_cli_history_counts_script_once(tmp_path, capsys):
    log = tmp_path / "ecotrace_log.csv"
    _write_two_run_log(log)
    with patch.object(sys, "argv", ["ecotrace", "history", "-f", str(log)]):
        main()
    out = capsys.readouterr().out
    run_new_line = next(line for line in out.splitlines() if "run_new" in line)
    assert run_new_line.strip().endswith("0.50000000")


def test_cli_run_imports_sibling_modules_and_restores_state(tmp_path, export_environment):
    """`ecotrace run main.py` must find modules next to main.py, like `python main.py`."""
    (tmp_path / "helper.py").write_text("VALUE = 42\n")
    script = tmp_path / "main.py"
    script.write_text(
        "import os, sys, helper\n"
        "assert helper.VALUE == 42\n"
        "assert sys.argv == [sys.argv[0], '--flag']\n"
        "open('seen_run_id.txt', 'w').write(os.environ['ECOTRACE_RUN_ID'])\n"
    )
    other_dir = tmp_path / "elsewhere"
    other_dir.mkdir()
    os.chdir(other_dir)
    path_before = sys.path[:]
    with patch.object(sys, "argv", ["ecotrace", "run", str(script), "--flag"]):
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 0
    assert (other_dir / "seen_run_id.txt").read_text()
    assert sys.path == path_before
    assert "ECOTRACE_RUN_ID" not in os.environ
    sys.modules.pop("helper", None)


def test_cli_run_nested_tracking_shares_run_id(tmp_path, export_environment):
    """Functions tracked inside a script run by the CLI join the CLI's run."""
    script = tmp_path / "s.py"
    script.write_text(
        "from ecotrace import EcoTrace\n"
        "eco = EcoTrace(region_code='TR', check_updates=False, quiet=True, session_summary=False)\n"
        "@eco.track\n"
        "def w():\n"
        "    return sum(range(1000))\n"
        "w()\n"
    )
    with patch.object(sys, "argv", ["ecotrace", "run", str(script), "-r", "TR"]):
        with pytest.raises(SystemExit):
            main()
    import csv as _csv
    with open(tmp_path / "ecotrace_log.csv", encoding="utf-8") as f:
        rows = list(_csv.DictReader(f))
    assert {r["Function"] for r in rows} == {"w", "cli::s.py"}
    assert len({r["RunID"] for r in rows}) == 1


def test_cli_run_script_error_prints_traceback(tmp_path, export_environment, capsys):
    script = tmp_path / "boom.py"
    script.write_text("def inner():\n    raise ValueError('boom')\ninner()\n")
    with patch.object(sys, "argv", ["ecotrace", "run", str(script)]):
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "Traceback" in err and "inner" in err
