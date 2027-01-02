"""EcoTrace Update Notice Module — PyPI version checker.

This module provides a non-blocking, fail-safe mechanism to check for newer
versions of EcoTrace on PyPI and log an upgrade notice. It never prompts and
never installs anything.

The update check is designed to NEVER interfere with the main application:
    - All network errors are silently caught.
    - Timeouts are capped at 3 seconds.
    - The check can be disabled via ``check_updates=False`` or by setting the
      ``ECOTRACE_NO_UPDATE_CHECK=1`` environment variable.

Typical usage::

    from ecotrace.updater import check_for_updates
    check_for_updates()  # Runs once during EcoTrace.__init__
"""

import os

# --- Constants ---------------------------------------------------------------
PYPI_PACKAGE_NAME = "ecotrace"
PYPI_JSON_URL = f"https://pypi.org/pypi/{PYPI_PACKAGE_NAME}/json"
PYPI_REQUEST_TIMEOUT_S = 3  # Maximum wait time for PyPI response
NO_UPDATE_CHECK_ENV = "ECOTRACE_NO_UPDATE_CHECK"

_checked_this_process = False


def _fetch_latest_version():
    """Queries the PyPI JSON API for the latest published version of EcoTrace.

    Uses the public PyPI JSON endpoint which requires no authentication.
    The request is capped at PYPI_REQUEST_TIMEOUT_S seconds to prevent
    blocking the main application on slow or unavailable networks.

    Returns:
        str or None: The latest version string (e.g. '6.1.0') if the
        query succeeds, or None if any error occurs (network failure,
        timeout, malformed response, etc.).
    """
    try:
        import requests  # type: ignore
        response = requests.get(
            PYPI_JSON_URL, 
            headers={"User-Agent": f"EcoTrace/{PYPI_PACKAGE_NAME}"}, 
            timeout=PYPI_REQUEST_TIMEOUT_S
        )
        response.raise_for_status()

        data = response.json()
        return data.get("info", {}).get("version")
    except Exception as e:
        # Fail silently, but log exactly what went wrong for debugging
        from .logger import logger
        logger.debug(f"PyPI version fetch failed: {e}")
        return None

def _is_newer_version(current, latest):
    """Compares two semantic version strings to determine if an update exists.

    Uses ``packaging.version.parse`` for robust PEP 440-compliant comparison,
    handling edge cases like pre-release tags and epoch versions correctly.

    Args:
        current: The currently installed version string (e.g. '6.0.0').
        latest: The latest available version string from PyPI (e.g. '6.1.0').

    Returns:
        bool: True if ``latest`` is strictly newer than ``current``,
        False otherwise or if parsing fails.
    """
    try:
        from packaging.version import parse  # type: ignore
        return parse(latest) > parse(current)
    except Exception as e:
        from .logger import logger
        logger.debug(f"Semantic version comparison fallback due to: {e}")
        def _to_tuple(v):
            return tuple(int(x) for x in v.split('.') if x.isdigit())
        return _to_tuple(latest) > _to_tuple(current)


def _update_check_disabled():
    """Returns True if ECOTRACE_NO_UPDATE_CHECK is set to a truthy value."""
    value = os.environ.get(NO_UPDATE_CHECK_ENV, "").strip().lower()
    return value not in ("", "0", "false", "no", "off")


def check_for_updates(current_version):
    """Checks PyPI for a newer EcoTrace release and logs a notice if one exists.

    This function is called from ``EcoTrace.__init__`` and queries PyPI at most
    once per process. It never asks for input and never installs anything: a library must
    not block on stdin (CI, cron, services) or change the user's environment on its own.

    1. Skips the check if ``ECOTRACE_NO_UPDATE_CHECK`` is set.
    2. Queries PyPI for the latest version (with a 3-second timeout).
    3. If a newer version exists, logs the ``pip install --upgrade`` command.
    4. If any step fails, execution continues silently.

    Args:
        current_version: The currently installed version string from
            ``ecotrace.__version__`` (e.g. '6.0.0').

    Returns:
        None: This function operates via side effects (logging).
    """
    global _checked_this_process
    try:
        if _checked_this_process or _update_check_disabled():
            return
        _checked_this_process = True

        latest_version = _fetch_latest_version()

        # If we couldn't reach PyPI or parse the response, skip silently
        if latest_version is None:
            return

        # No update needed — current version is up to date
        if not _is_newer_version(current_version, latest_version):
            return

        from .logger import logger
        # WARNING, because the default log level hides INFO messages.
        logger.warning(
            f"EcoTrace v{latest_version} is available (installed: v{current_version}). "
            f"Upgrade with: pip install --upgrade {PYPI_PACKAGE_NAME}"
        )

    except Exception as e:
        # Ultimate safety net — update check must NEVER crash the application
        from .logger import logger
        logger.debug(f"Unexpected error in update checker: {e}")
