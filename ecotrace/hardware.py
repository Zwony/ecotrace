import os
import platform
import subprocess
import threading
from .logger import logger

RAPL_PACKAGE_DIR = "/sys/class/powercap/intel-rapl/intel-rapl:0"


class HardwareMonitor:
    """Hardware-level energy monitoring using exact RAPL sensors or advanced estimation.

    Implements a hybrid approach to zero-configuration carbon tracking:
    1. Hardware Mode (RAPL): Reads raw energy counters on supported hardware (Linux).
    2. Advanced Estimation Mode: Falls back to Boavizta's logarithmic load curve
       to eliminate linear TDP estimation errors on unsupported systems.
    """

    def __init__(self):
        self.system = platform.system()
        self.rapl_permission_denied = False
        self._rapl_lock = threading.Lock()
        self._rapl_last_uj = None
        self._rapl_offset_uj = 0
        self._rapl_max_range_uj = None
        self.rapl_available = self._check_rapl()
        self.apple_silicon_available = self._check_apple_silicon()

    def _check_rapl(self):
        """Checks for Intel/AMD RAPL (Running Average Power Limit) access."""
        if self.system != "Linux":
            return False
        
        rapl_path = f"{RAPL_PACKAGE_DIR}/energy_uj"
        if os.path.exists(rapl_path):
            try:
                with open(rapl_path, "r") as f:
                    f.read()
                self._rapl_max_range_uj = self._read_rapl_max_range()
                return True
            except (PermissionError, IOError):
                # Fail silently to preserve the zero-config experience.
                logger.debug("RAPL found but permission denied.")
                self.rapl_permission_denied = True
                return False
        return False

    def _read_rapl_max_range(self):
        """Returns the value at which the RAPL counter restarts from zero, or None."""
        try:
            with open(f"{RAPL_PACKAGE_DIR}/max_energy_range_uj", "r") as f:
                return int(f.read().strip())
        except (OSError, ValueError) as e:
            logger.debug(f"RAPL counter range unavailable: {e}")
            return None

    def _unwrap_rapl(self, raw_uj):
        """Turns the wrapping hardware counter into one that only increases.

        Every reading passes through here, so a wraparound is seen as long as
        the counter is read at least once per lap. The caller must hold
        ``_rapl_lock`` from before the read, so that readings arrive in order.
        """
        if self._rapl_last_uj is not None and raw_uj < self._rapl_last_uj:
            self._rapl_offset_uj += self._rapl_max_range_uj or self._rapl_last_uj
        self._rapl_last_uj = raw_uj
        return self._rapl_offset_uj + raw_uj

    def _check_apple_silicon(self):
        """Detects Apple Silicon (M-series) with accessible powermetrics.

        Uses ``sudo -n powermetrics`` (non-interactive) to probe access.
        Falls back gracefully to Boavizta estimation if unavailable.

        Returns:
            bool: True if powermetrics is readable without a password prompt.
        """
        if self.system != "Darwin" or platform.machine() != "arm64":
            return False
        try:
            result = subprocess.run(
                ["sudo", "-n", "powermetrics", "--samplers", "cpu_power",
                 "-n", "1", "-i", "1", "--format", "plist"],
                capture_output=True,
                timeout=3,
            )
            # Exit code 0 means we got data; non-zero means permission denied
            if result.returncode == 0 and result.stdout:
                import plistlib
                plistlib.loads(result.stdout)  # Validate parse succeeds
                return True
        except Exception as e:
            logger.debug(f"Apple Silicon powermetrics check failed: {e}")
        return False

    def _read_powermetrics_energy_j(self):
        """Reads a single CPU energy sample via ``powermetrics`` on Apple Silicon.

        Returns:
            float or None: CPU package energy in Joules for the 1-second
            sample window, or None if the read fails.
        """
        try:
            result = subprocess.run(
                ["sudo", "-n", "powermetrics", "--samplers", "cpu_power",
                 "-n", "1", "-i", "1000", "--format", "plist"],
                capture_output=True,
                timeout=4,
            )
            if result.returncode != 0 or not result.stdout:
                return None
            import plistlib
            data = plistlib.loads(result.stdout)
            # 'CPU Energy (mJ)' is the total package energy for the sample
            # interval; convert millijoules → joules.
            cpu_mj = data.get("CPU Energy (mJ)")
            if cpu_mj is not None:
                return float(cpu_mj) / 1000.0
        except Exception as e:
            logger.debug(f"Apple Silicon energy read failed: {e}")
        return None

    def get_cpu_energy_j(self):
        """Reads the current CPU package energy counter in Joules.

        Tries RAPL first (Linux), then Apple Silicon powermetrics (macOS arm64).

        Returns:
            float: Current energy in Joules, or None if hardware is unavailable.
        """
        # RAPL path (Linux)
        if self.rapl_available:
            try:
                rapl_path = f"{RAPL_PACKAGE_DIR}/energy_uj"
                with self._rapl_lock:
                    with open(rapl_path, "r") as f:
                        uj = int(f.read().strip())
                    return self._unwrap_rapl(uj) / 1_000_000.0
            except Exception as e:
                logger.debug(f"RAPL read failed: {e}")
                return None

        # Apple Silicon path (macOS arm64)
        if self.apple_silicon_available:
            return self._read_powermetrics_energy_j()

        return None

    def estimate_cpu_power_w(self, tdp, utilization_pct):
        """Advanced CPU power estimation based on Boavizta's non-linear curve.
        
        Unlike simple linear TDP multiplication (TDP * utilization), this model 
        accounts for baseline idle power and exponential load scaling.
        
        Args:
            tdp (float): Thermal Design Power in watts.
            utilization_pct (float): CPU load percentage (0-100).
            
        Returns:
            float: Estimated power draw in watts.
        """
        x = max(0.0, min(100.0, utilization_pct))
        
        # Piecewise linear interpolation of Boavizta generic workload ratios
        # Ratios (Load -> % of TDP): 0% -> 12%, 10% -> 32%, 50% -> 75%, 100% -> 102%
        if x < 10:
            ratio = 0.12 + (0.32 - 0.12) * (x / 10.0)
        elif x < 50:
            ratio = 0.32 + (0.75 - 0.32) * ((x - 10.0) / 40.0)
        else:
            ratio = 0.75 + (1.02 - 0.75) * ((x - 50.0) / 50.0)
            
        return tdp * ratio
