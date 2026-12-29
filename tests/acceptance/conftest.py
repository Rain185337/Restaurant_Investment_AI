"""tests/acceptance 配置：离线开关 + tmp_path 隔离（数据库 / 位置缓存）。"""
from __future__ import annotations

import pytest

from tests.acceptance.helpers import load_mock_data


@pytest.fixture(autouse=True)
def _isolated_acceptance_env(tmp_path, monkeypatch):
    monkeypatch.setenv("RIA_DB_PATH", str(tmp_path / "ria.db"))
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "location_cache.json"))
    monkeypatch.setenv("LOCATION_PROVIDER", "mock")
    monkeypatch.setenv("RIA_LLM_PROVIDER", "none")
    monkeypatch.setenv("RIA_DATA_MONTH", "202609")
    monkeypatch.setenv("RIA_REAL_MCP", "0")
    monkeypatch.setenv("RIA_LOCATION_CACHE", "1")


@pytest.fixture(scope="session")
def mock_data():
    return load_mock_data()
