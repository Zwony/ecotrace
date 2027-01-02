"""Shared test fixtures: keep the suite off the network and out of the real home directory."""

import pytest
import requests


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def _refuse(self, request, *args, **kwargs):
        raise requests.exceptions.ConnectionError(f"Network disabled in tests: {request.url}")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", _refuse)


@pytest.fixture(autouse=True)
def _fresh_process_state(monkeypatch):
    """Undo what EcoTrace remembers for the lifetime of a process."""
    from ecotrace import core, updater
    monkeypatch.setattr(updater, "_checked_this_process", False)
    core._once.cache_clear()
    core._shared_cloud_exporter.cache_clear()


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
