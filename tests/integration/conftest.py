"""tests/integration 配置：默认离线 + 临时数据库/位置缓存（不写入 data/）。"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolated_integration_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCATION_PROVIDER", "mock")
    monkeypatch.setenv("RIA_LLM_PROVIDER", "none")
    monkeypatch.setenv("RIA_DATA_MONTH", "202609")
    monkeypatch.setenv("RIA_REAL_MCP", "0")
    monkeypatch.setenv("RIA_DB_PATH", str(tmp_path / "ria.db"))
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "location_cache.json"))
