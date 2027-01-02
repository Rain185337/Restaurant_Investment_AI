"""T5 方案库 SQLite schema、连接与 JSON 序列化辅助。

设计要点：
- 每次操作都新开一个连接、一个事务（见 :func:`session`），操作结束即关闭；
- JSON 列统一用 :func:`dumps`（``sort_keys=True`` 的紧凑 JSON）保证序列化稳定；
- 默认库路径取环境变量 ``RIA_DB_PATH``（缺省 ``data/ria.db``），父目录自动创建。
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Iterator, Optional

from ria.contracts import to_plain

DB_PATH_ENV = "RIA_DB_PATH"
DEFAULT_DB_PATH = "data/ria.db"

#: plans：方案基本信息（一个方案下可有多个版本）。
#: versions：版本快照；画像/点位/参数/假设/营收/测算结果各存一列 JSON，
#:           读回时由 ``from_dict()`` 还原为契约对象。
#: confirmations：确认审计（只追加），字段含动作、时间戳、版本、前后值、备注。
#: store_actuals：投后实绩（P2-3），按 (version_id, month) 唯一，随方案/版本级联删除。
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS plans (
    plan_id     TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT '',
    brand       TEXT NOT NULL DEFAULT '',
    notes       TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS versions (
    version_id           TEXT PRIMARY KEY,
    plan_id              TEXT NOT NULL REFERENCES plans(plan_id) ON DELETE CASCADE,
    version_no           INTEGER NOT NULL,
    label                TEXT NOT NULL DEFAULT '',
    parent_version_id    TEXT,
    status               TEXT NOT NULL DEFAULT 'draft',
    profile_json         TEXT NOT NULL DEFAULT '{}',
    site_json            TEXT,
    candidate_sites_json TEXT NOT NULL DEFAULT '[]',
    snapshot_json        TEXT,
    params_json          TEXT,
    assumptions_json     TEXT NOT NULL DEFAULT '[]',
    revenue_json         TEXT,
    calc_json            TEXT,
    confirmations_json   TEXT NOT NULL DEFAULT '[]',
    created_at           TEXT NOT NULL,
    applied_at           TEXT,
    notes                TEXT NOT NULL DEFAULT '',
    extra_json           TEXT NOT NULL DEFAULT '{}',
    UNIQUE (plan_id, version_no)
);

CREATE TABLE IF NOT EXISTS confirmations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id      TEXT NOT NULL REFERENCES versions(version_id) ON DELETE CASCADE,
    plan_id         TEXT NOT NULL DEFAULT '',
    field_id        TEXT NOT NULL DEFAULT '',
    action          TEXT NOT NULL,
    timestamp       TEXT NOT NULL,
    old_value_json  TEXT,
    new_value_json  TEXT,
    actor           TEXT NOT NULL DEFAULT 'user',
    note            TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS store_actuals (
    actual_id                 TEXT PRIMARY KEY,
    plan_id                   TEXT NOT NULL REFERENCES plans(plan_id) ON DELETE CASCADE,
    version_id                TEXT NOT NULL REFERENCES versions(version_id) ON DELETE CASCADE,
    month                     TEXT NOT NULL,
    operating_days            REAL NOT NULL DEFAULT 30.0,
    actual_daily_customers    REAL NOT NULL,
    actual_aov                REAL NOT NULL,
    actual_monthly_revenue    REAL NOT NULL,
    actual_delivery_share     REAL,
    actual_material_cost      REAL,
    actual_fixed_cost         REAL,
    actual_monthly_total_cost REAL NOT NULL,
    actual_monthly_net_profit REAL NOT NULL,
    notes                     TEXT NOT NULL DEFAULT '',
    created_at                TEXT NOT NULL,
    extra_json                TEXT NOT NULL DEFAULT '{}',
    UNIQUE (version_id, month)
);

CREATE INDEX IF NOT EXISTS idx_versions_plan ON versions(plan_id, version_no);
CREATE INDEX IF NOT EXISTS idx_confirmations_version ON confirmations(version_id, id);
CREATE INDEX IF NOT EXISTS idx_store_actuals_plan ON store_actuals(plan_id);
CREATE INDEX IF NOT EXISTS idx_store_actuals_version ON store_actuals(version_id, month);
"""


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    """解析数据库路径：显式参数 > 环境变量 RIA_DB_PATH > data/ria.db。"""
    if db_path is None or str(db_path).strip() == "":
        return Path(os.environ.get(DB_PATH_ENV) or DEFAULT_DB_PATH).expanduser()
    return Path(db_path).expanduser()


def connect(db_path: Path) -> sqlite3.Connection:
    """打开一个连接（父目录不存在时自动创建，开启外键约束）。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(db_path: Path) -> None:
    """幂等建表。"""
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


@contextmanager
def session(db_path: Path, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
    """一次操作一个连接 + 一个事务：正常退出提交，异常回滚，最后关闭。

    ``immediate=True`` 时以 ``BEGIN IMMEDIATE`` 立即取得写锁，用于「读最大值再写入」
    的版本号分配等场景，避免并发写入拿到同一个 version_no。
    """
    conn = connect(db_path)
    try:
        if immediate:
            conn.execute("BEGIN IMMEDIATE")
        with conn:
            yield conn
    finally:
        conn.close()


def _jsonable(value: Any) -> Any:
    """优先调用契约对象的 ``to_dict()``，递归转换为纯 JSON 结构。"""
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict) and not isinstance(value, type):
        return _jsonable(to_dict())
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return to_plain(value)


def dumps(value: Any) -> str:
    """把契约对象/容器序列化为稳定的紧凑 JSON 字符串。"""
    return json.dumps(
        _jsonable(value), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def loads(text: Optional[str], default: Any = None) -> Any:
    """反序列化 JSON 列；空值返回 default。"""
    if text is None or text == "":
        return default
    return json.loads(text)
