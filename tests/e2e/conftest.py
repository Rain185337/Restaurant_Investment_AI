"""tests/e2e 配置：离线开关 + tmp_path 隔离 SQLite / 位置缓存 + FastAPI TestClient。"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolated_e2e_env(tmp_path, monkeypatch):
    monkeypatch.setenv("RIA_DB_PATH", str(tmp_path / "ria.db"))
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "location_cache.json"))
    monkeypatch.setenv("LOCATION_PROVIDER", "mock")
    monkeypatch.setenv("RIA_LLM_PROVIDER", "none")
    monkeypatch.setenv("RIA_DATA_MONTH", "202609")
    monkeypatch.setenv("RIA_REAL_MCP", "0")
    monkeypatch.setenv("RIA_LOCATION_CACHE", "1")
    from ria.api.deps import reset_session_store

    reset_session_store()
    yield
    reset_session_store()


@pytest.fixture
def client(_isolated_e2e_env):
    """真实 FastAPI 应用（进程内 ASGI，不占端口、不发网络、不写 data/）。"""
    from fastapi.testclient import TestClient

    from ria.api.app import app

    with TestClient(app) as test_client:
        yield test_client
