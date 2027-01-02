"""API 依赖注入：会话存储、配置读取与方案库服务工厂。"""
from __future__ import annotations

import os

from ria.api.session_store import SessionStore
from ria.plans.service import PlanService
from ria.ui import flows

_STORE: SessionStore | None = None


def get_session_store() -> SessionStore:
    """进程级会话存储单例（线程安全；测试可通过 reset_session_store 清理）。"""
    global _STORE
    if _STORE is None:
        _STORE = SessionStore()
    return _STORE


def reset_session_store() -> SessionStore:
    """重置会话存储单例（测试隔离用）。"""
    global _STORE
    _STORE = SessionStore()
    return _STORE


def get_plan_service() -> PlanService:
    """每次请求按当前 RIA_DB_PATH 构建方案库服务（便于测试 tmp_path 隔离）。"""
    return flows.plan_service()


def get_provider_mode() -> str:
    return flows.default_provider_mode()


def get_default_month() -> str:
    return flows.default_month()


def get_llm_mode() -> str:
    raw = (os.getenv("RIA_LLM_PROVIDER") or "none").strip().lower()
    return "llm" if raw not in ("", "none", "rule", "off", "disabled") else "rule"


def get_app_version() -> str:
    return "0.2.0"


__all__ = [
    "get_session_store",
    "reset_session_store",
    "get_plan_service",
    "get_provider_mode",
    "get_default_month",
    "get_llm_mode",
    "get_app_version",
]
