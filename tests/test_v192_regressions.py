"""Regression tests for the defects fixed in EcoTrace v1.9.2."""

import functools
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, mock_open, patch

import pytest

from ecotrace import EcoTrace, OfflineEmissionsTracker, track_emissions, updater
from ecotrace._logrows import read_log_rows, run_totals
from ecotrace.hardware import HardwareMonitor

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INTEGRATED_GPU = {"brand": "AMD Radeon", "tdp": 75.0, "type": "amd", "handle": None, "index": 0}


@pytest.fixture(autouse=True)
def _workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def make_eco(**kwargs):
    options = dict(region_code="US", offline=True, quiet=True)
    options.update(kwargs)
    return EcoTrace(**options)


def busy(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


def run_cli(*argv):
    from ecotrace.cli import main
    with patch.object(sys, "argv", ["ecotrace", *argv]):
        with pytest.raises(SystemExit) as exc:
            main()
    return exc.value.code


# --- Update notice -----------------------------------------------------------

def test_update_notice_reaches_stderr_with_default_logging():
    code = (
        "import ecotrace.updater as u; u._fetch_latest_version = lambda: '999.0.0'\n"
        "u.check_for_updates('1.0.0')"
    )
    env = {**os.environ, "PYTHONPATH": REPO_ROOT}
    env.pop("ECOTRACE_NO_UPDATE_CHECK", None)
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert "pip install --upgrade ecotrace" in result.stderr


def test_pypi_is_queried_once_per_process():
    with patch("ecotrace.updater._fetch_latest_version", return_value="1.0.0") as fetch:
        updater.check_for_updates("1.0.0")
        updater.check_for_updates("1.0.0")
    assert fetch.call_count == 1


def test_quiet_instance_does_not_check_for_updates():
    with patch("ecotrace.updater.check_for_updates") as check:
        EcoTrace(region_code="US", quiet=True)
    check.assert_not_called()


# --- Cloud exporter ----------------------------------------------------------

@pytest.fixture
def cloud(tmp_path):
    from ecotrace.exporters.cloud import CloudExporter
    exporter = CloudExporter("eco_usr_x", endpoint="https://example.com/i", retry_dir=str(tmp_path / "q"))
    yield exporter
    exporter.close()


def test_cloud_retry_waits_between_attempts_when_server_fails(cloud):
    with patch.object(cloud.session, "post", return_value=MagicMock(status_code=500)) as post:
        cloud.export(1.0, "f", 1.0)
        time.sleep(1.0)
        assert post.call_count <= 2  # the export itself plus the first retry


@pytest.mark.parametrize("status", [400, 413, 422])
def test_cloud_drops_payload_the_server_will_never_accept(cloud, status):
    with patch.object(cloud.session, "post", return_value=MagicMock(status_code=status)):
        cloud.export(1.0, "f", 1.0)
    assert len(cloud.queue) == 0


def test_cloud_retry_drops_rejected_payload_so_later_ones_are_sent(cloud):
    cloud.queue.push({"function": "poison"})
    time.sleep(0.002)
    cloud.queue.push({"function": "good"})

    def post(url, json, timeout):
        return MagicMock(status_code=422 if json["function"] == "poison" else 200)

    with patch.object(cloud.session, "post", side_effect=post):
        assert cloud.flush(timeout=2.0) is True


def test_retry_queue_follows_current_home_directory():
    from ecotrace.exporters._retry_queue import RetryQueue
    assert RetryQueue().queue_dir.startswith(os.path.abspath(os.path.expanduser("~")))


def test_instances_with_same_key_share_one_cloud_exporter():
    first = EcoTrace(region_code="US", api_key="eco_usr_shared", quiet=True)
    second = EcoTrace(region_code="US", api_key="eco_usr_shared", quiet=True)
    assert first._exporters[0] is second._exporters[0]


# --- Budget callback ---------------------------------------------------------

def test_budget_callback_may_use_the_tracker():
    eco = make_eco(carbon_limit=0.001)
    eco._on_budget_exceeded = lambda total, limit: eco.pause()
    worker = threading.Thread(target=eco._accumulate_carbon, args=(1.0, "f", 1.0), daemon=True)
    worker.start()
    worker.join(5)
    assert not worker.is_alive(), "callback deadlocked"
    assert eco._paused is True


# --- GPU without power telemetry ---------------------------------------------

def test_track_block_does_not_charge_gpu_without_telemetry():
    with patch("ecotrace.core.get_all_gpu_info", return_value=[INTEGRATED_GPU]):
        eco = make_eco()
    with patch.object(eco, "_compute_carbon", return_value=0.5):
        with eco.track_block("idle"):
            pass
    assert eco.total_carbon == 0.5


def test_tracker_does_not_charge_gpu_without_telemetry():
    with patch("ecotrace.core.get_all_gpu_info", return_value=[INTEGRATED_GPU]):
        tracker = OfflineEmissionsTracker(country_iso_code="US")
    with patch.object(tracker._eco, "_compute_carbon", return_value=0.5):
        tracker.start()
        tracker.stop()
    assert tracker.final_emissions_g == 0.5


def test_track_gpu_still_estimates_from_tdp_without_telemetry():
    with patch("ecotrace.core.get_all_gpu_info", return_value=[INTEGRATED_GPU]):
        eco = make_eco()

    @eco.track_gpu
    def work():
        time.sleep(0.1)

    with patch.object(eco, "_compute_carbon", return_value=0.0):
        work()
    expected = 75.0 * 0.1 / 3600 / 1000 * eco.carbon_intensity
    assert eco.total_carbon == pytest.approx(expected, rel=0.8)
    assert eco.total_carbon >= expected * 0.9


def test_gpu_power_is_estimated_from_utilization_when_power_reading_fails():
    nvml = MagicMock()
    nvml.nvmlDeviceGetUtilizationRates.return_value = SimpleNamespace(gpu=50.0)
    nvml.nvmlDeviceGetPowerUsage.side_effect = RuntimeError("Not Supported")
    gpu = {"brand": "MX", "tdp": 40.0, "type": "nvidia", "handle": object(), "index": 0}
    with patch("ecotrace.core.get_all_gpu_info", return_value=[gpu]), \
         patch("ecotrace.core._import_nvml", return_value=nvml):
        eco = make_eco()
        with eco.gpu_monitor():
            time.sleep(0.1)
    assert eco._gpu_samples[-1][1:] == (50.0, 20.0)


# --- RAPL --------------------------------------------------------------------

def test_rapl_energy_keeps_increasing_across_counter_wraparound():
    hw = HardwareMonitor()
    hw.rapl_available = True
    hw._rapl_max_range_uj = 100_000_000
    readings = iter(["90000000", "10000000", "5000000"])
    with patch("builtins.open", side_effect=lambda *a, **k: mock_open(read_data=next(readings))()):
        values = [hw.get_cpu_energy_j() for _ in range(3)]
    assert values == [90.0, 110.0, 205.0]


def test_concurrent_rapl_reads_are_not_mistaken_for_wraparound():
    hw = HardwareMonitor()
    hw.rapl_available = True
    hw._rapl_max_range_uj = 10**12
    counter = iter(range(1, 10_000))

    class SlowCounter:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            value = next(counter)
            time.sleep(0.001 if value % 2 else 0)  # lets a later reading overtake this one
            return str(value)

    with patch("builtins.open", side_effect=lambda *a, **k: SlowCounter()):
        threads = [threading.Thread(target=lambda: [hw.get_cpu_energy_j() for _ in range(25)]) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert hw._rapl_offset_uj == 0


def test_cpu_monitor_polls_rapl_so_repeated_wraparounds_are_seen():
    eco = make_eco()
    eco.hardware = MagicMock(rapl_available=True)
    with eco.cpu_monitor():
        time.sleep(0.2)
    assert eco.hardware.get_cpu_energy_j.called


# --- Measuring functions -----------------------------------------------------

def test_track_records_function_that_raises():
    eco = make_eco()

    @eco.track
    def boom():
        raise ValueError("x")

    with pytest.raises(ValueError):
        boom()
    assert eco._tracked_functions_count == 1


def test_track_records_coroutine_that_raises():
    import asyncio
    eco = make_eco()

    @eco.track
    async def boom():
        raise ValueError("x")

    with pytest.raises(ValueError):
        asyncio.run(boom())
    assert eco._tracked_functions_count == 1


def test_measure_accepts_callable_without_name():
    eco = make_eco()
    result = eco.measure(functools.partial(pow, 2, 3))
    assert result["result"] == 8
    assert eco._tracked_functions_count == 1


def test_ram_detection_runs_once_per_process():
    detect = MagicMock(return_value={"total_gb": 8, "type": "DDR4"})
    with patch("ecotrace.core.get_ram_info", detect):
        make_eco()
        make_eco()
    assert detect.call_count == 1


# --- Region ------------------------------------------------------------------

def test_region_lookup_uses_service_with_free_https():
    from ecotrace.config import identify_user_region
    response = MagicMock()
    response.json.return_value = {"ip": "192.0.2.1", "country": "TR"}
    with patch("requests.get", return_value=response) as get:
        assert identify_user_region() == "TR"
    assert get.call_args[0][0].startswith("https://")
    assert "ip-api.com" not in get.call_args[0][0]


def test_region_lookup_runs_once_per_process():
    detect = MagicMock(return_value="TR")
    with patch("ecotrace.core.identify_user_region", detect):
        assert EcoTrace(quiet=True).region_code == "TR"
        assert EcoTrace(quiet=True).region_code == "TR"
    assert detect.call_count == 1


@pytest.mark.parametrize("alpha3, alpha2", [("USA", "US"), ("tur", "TR"), ("DEU", "DE"), ("GBR", "GB")])
def test_codecarbon_alpha3_country_codes_are_accepted(alpha3, alpha2):
    assert OfflineEmissionsTracker(country_iso_code=alpha3)._eco.region_code == alpha2


def test_every_alpha2_region_has_an_alpha3_alias():
    with open(os.path.join(REPO_ROOT, "ecotrace", "constants.json"), encoding="utf-8") as f:
        constants = json.load(f)
    regions = set(constants["CARBON_INTENSITY_MAP"]) - {"GLOBAL", "DEFAULT"}
    assert set(constants["ISO3_TO_ISO2"].values()) == regions


# --- CodeCarbon-compatible tracker -------------------------------------------

def test_save_to_file_false_writes_nothing(tmp_path):
    with OfflineEmissionsTracker(country_iso_code="US", save_to_file=False, output_file="e.csv"):
        pass
    assert os.listdir(tmp_path) == []


def test_track_emissions_offline_makes_no_network_requests():
    @track_emissions(offline=True)
    def work():
        return 1

    with patch("requests.get", side_effect=AssertionError("network used")) as get:
        assert work() == 1
    get.assert_not_called()


# --- ML ----------------------------------------------------------------------

def test_huggingface_logs_show_running_emissions():
    from ecotrace.callbacks.huggingface import EcoTraceCallback
    cb = EcoTraceCallback(country_iso_code="US", verbose=False)
    cb.on_train_begin()
    busy(0.3)
    logs = {}
    cb.on_log(logs=logs)
    cb.on_train_end()
    assert logs["carbon_gco2"] > 0


def test_epoch_rows_are_not_added_to_the_training_total():
    def row(name, carbon):
        return {"Function": name, "Carbon(gCO2)": carbon, "Duration(s)": "1", "RunID": "r"}

    rows = [
        row("ml::epoch_0::net, loss=0.5000", "1"), row("ml::epoch_1::net", "2"), row("ml::net", "3"),
        row("ml::epoch_0::crashed", "10"), row("other", "100"),
    ]
    assert run_totals(rows) == (113.0, 3.0, 5)


def test_ml_report_is_written_for_model_name_with_slash(tmp_path):
    from ecotrace.ml import EcoTraceML
    with EcoTraceML(model_name="org/model", sample_interval=0.05):
        time.sleep(0.2)
    assert (tmp_path / "ecotrace_org_model_report.pdf").exists()


@pytest.mark.parametrize("power_w, is_estimate", [(None, True), (100.0, False)])
def test_ml_report_says_when_gpu_power_is_assumed(capsys, power_w, is_estimate):
    from ecotrace.ml import EcoTraceML
    with patch("ecotrace.ml.get_gpu_power_w", return_value=power_w), \
         patch("ecotrace.ml.create_gpu_usage_chart", return_value=None), \
         patch("ecotrace.ml.generate_pdf_report"):
        with EcoTraceML(model_name="m", sample_interval=0.05):
            time.sleep(0.15)
    out = capsys.readouterr().out
    assert ("not a measurement" in out) is is_estimate
    assert "ISO" not in out


def test_ml_log_dates_are_utc():
    from datetime import datetime, timezone
    from ecotrace.ml import EcoTraceML
    EcoTraceML(model_name="m").log_epoch(0, 1.0, 1.0)
    logged = datetime.strptime(read_log_rows("ecotrace_log.csv")[0]["Date"], "%Y-%m-%d %H:%M:%S")
    assert abs((datetime.now(timezone.utc).replace(tzinfo=None) - logged).total_seconds()) < 60


def test_keras_callback_answers_every_hook_keras_calls():
    from ecotrace.callbacks.keras import EcoTraceKerasCallback
    with patch("ecotrace.callbacks.keras._require_keras"):
        cb = EcoTraceKerasCallback(verbose=False)
    for phase in ("batch", "train_batch", "test_batch", "predict_batch"):
        getattr(cb, f"on_{phase}_begin")(0, logs={})
        getattr(cb, f"on_{phase}_end")(0, logs={})
    for phase in ("test", "predict"):
        getattr(cb, f"on_{phase}_begin")(logs={})
        getattr(cb, f"on_{phase}_end")(logs={})
        assert getattr(cb, f"_implements_{phase}_batch_hooks")() is False
    assert cb._implements_train_batch_hooks() is False


# --- PDF and AI --------------------------------------------------------------

def test_pdf_report_accepts_non_latin1_function_names(tmp_path):
    eco = make_eco()
    eco._accumulate_carbon(0.1, "işlem_ğüş_数据", 1.0, 5.0)
    measured = {"func_name": "karşılaştır", "duration": 1.0, "avg_cpu": 1.0, "carbon": 0.1}
    eco.generate_pdf_report("r.pdf", comparison={"func1": measured, "func2": measured})
    assert (tmp_path / "r.pdf").exists()


def test_gemini_client_stays_open_until_the_reply_arrives():
    """google-genai closes its connection as soon as the client object is freed."""
    import types
    state = SimpleNamespace(open=True)

    class Client:
        def __init__(self, api_key):
            self.models = SimpleNamespace(generate_content=self._bind(state))

        @staticmethod
        def _bind(state):
            def generate_content(model, contents):
                if not state.open:
                    raise RuntimeError("client has been closed")
                return SimpleNamespace(text="advice")
            return generate_content

        def __del__(self):
            state.open = False

    from ecotrace._gemini import generate_text
    google, genai = types.ModuleType("google"), types.ModuleType("google.genai")
    google.genai, genai.Client = genai, Client
    with patch.dict(sys.modules, {"google": google, "google.genai": genai}):
        assert generate_text("key", "prompt") == "advice"


# --- CLI ---------------------------------------------------------------------

@pytest.mark.parametrize("statement, code", [
    ("sys.exit()", 0), ("sys.exit(None)", 0), ("sys.exit(3)", 3), ("sys.exit('went wrong')", 1),
])
def test_run_returns_the_exit_code_python_would(tmp_path, capsys, statement, code):
    (tmp_path / "s.py").write_text(f"import sys\n{statement}\n")
    assert run_cli("run", "-r", "US", "s.py") == code
    assert ("went wrong" in capsys.readouterr().err) is (code == 1)


FULL_HEADER = "Date,Function,Duration(s),Carbon(gCO2),Region,AvgCPU(%),FilePath,Line,RunID,RunLabel\n"


def test_export_json_applies_run_and_func_filters(tmp_path):
    (tmp_path / "ecotrace_log.csv").write_text(
        FULL_HEADER
        + "2026-01-01 00:00:00,f,1,1,US,5,x,1,r1,nightly\n"
        + "2026-01-01 00:00:01,g,1,2,US,5,x,1,r1,nightly\n"
        + "2026-01-02 00:00:00,f,1,4,US,5,x,1,r2,\n")

    def exported(*argv):
        with patch.object(sys, "argv", ["ecotrace", "export", "--json", "-o", "o.json", *argv]):
            from ecotrace.cli import main
            main()
        report = json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))
        return [m["carbon_gco2"] for m in report["measurements"]], report["summary"]["total_carbon_gco2"]

    assert exported("--run", "r1") == ([1.0, 2.0], 3.0)
    assert exported("--run", "nightly", "--func", "g") == ([2.0], 2.0)
    assert exported("--func", "f", "--all") == ([1.0, 4.0], 5.0)
    assert exported("--run", "missing") == ([], 0)


def test_clean_keeps_rows_newer_than_the_log_header(tmp_path):
    old = ("Date,Function,Duration(s),Carbon(gCO2),Region\n"
           "2026-01-01 00:00:00,f,1,1,US\n"
           "2026-01-02 00:00:00,g,1,1,US,5,x,1,rid,lbl\n")
    log = tmp_path / "ecotrace_log.csv"
    log.write_text(old)
    with patch.object(sys, "argv", ["ecotrace", "clean", "--keep-runs", "1"]):
        from ecotrace.cli import main
        main()
    rows = read_log_rows(str(log))
    assert [(r["Function"], r["RunID"]) for r in rows] == [("g", "rid")]


def test_history_reads_log_with_rows_newer_than_the_header(tmp_path, capsys):
    (tmp_path / "ecotrace_log.csv").write_text(
        "Date,Function,Duration(s),Carbon(gCO2),Region\n"
        "2026-01-01 00:00:00,f,1,1,US\n2026-01-02 00:00:00,g,1,1,US,5,x,1,rid,lbl\n")
    with patch.object(sys, "argv", ["ecotrace", "history"]):
        from ecotrace.cli import main
        main()
    out = capsys.readouterr().out
    assert "rid" in out and "legacy" in out


# --- Integrations ------------------------------------------------------------

def test_flask_rejected_request_does_not_stop_another_measurement():
    flask = pytest.importorskip("flask")
    from ecotrace.middleware.flask import EcoTraceFlask
    app = flask.Flask("x")
    app.before_request(lambda: ("denied", 401))
    eco = make_eco()
    EcoTraceFlask(app, ecotrace_instance=eco)
    with eco.cpu_monitor():
        app.test_client().get("/")
        assert eco._cpu_monitor_ref_count == 1


def test_flask_request_that_raises_stops_its_monitor():
    flask = pytest.importorskip("flask")
    from ecotrace.middleware.flask import EcoTraceFlask
    app = flask.Flask("x")
    app.testing = True  # exceptions propagate, so after_request is skipped
    eco = make_eco()
    EcoTraceFlask(app, ecotrace_instance=eco)

    @app.route("/")
    def view():
        raise ValueError("x")

    with pytest.raises(ValueError):
        app.test_client().get("/")
    assert eco._cpu_monitor_ref_count == 0


def test_celery_revoking_queued_task_does_not_stop_running_one():
    from ecotrace.plugins.celery import EcoTraceCelery
    plugin = EcoTraceCelery.__new__(EcoTraceCelery)
    plugin.ecotrace, plugin._task_state, plugin.log_to_csv = make_eco(), {}, False
    task = SimpleNamespace(name="t")
    plugin._on_task_prerun("running", task)
    plugin._on_task_revoked(SimpleNamespace(id="queued"), False, None, False)
    assert plugin.ecotrace._cpu_monitor_ref_count == 1
    plugin._on_task_postrun("running", task)
    assert plugin.ecotrace._cpu_monitor_ref_count == 0
