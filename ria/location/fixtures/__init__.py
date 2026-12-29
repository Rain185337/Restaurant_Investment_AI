"""内置示例夹具（mock）。

⚠️ 本目录下所有数据都是**示例数据**：非真实 MCP 返回、非实时、非当前真实门店，
仅供离线演示与单元测试。每个夹具文件都在 ``provenance`` 与 ``warnings`` 里标注了
每个字段来自「HTML verified-data / 只读探测真实返回节选 / 示例推算」。

- ``mall.json``：商场店示例（1 km 圆形围栏，成都春熙路商圈）
- ``community.json``：社区店示例（500 m 圆形围栏，成都建设路社区）

新增夹具：在同目录放 ``<name>.json``（字段结构与上面一致），
``MockLocationProvider`` 会自动发现并作为候选点提供。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURE_DIR = Path(__file__).resolve().parent
FIXTURE_SUFFIX = ".json"


def fixture_path(name: str) -> Path:
    return FIXTURE_DIR / f"{name}{FIXTURE_SUFFIX}"


def list_fixtures(directory: Path | None = None) -> list[str]:
    base = Path(directory) if directory is not None else FIXTURE_DIR
    return sorted(p.stem for p in base.glob(f"*{FIXTURE_SUFFIX}"))


def load_fixture(name: str, directory: Path | None = None) -> dict[str, Any]:
    base = Path(directory) if directory is not None else FIXTURE_DIR
    path = base / f"{name}{FIXTURE_SUFFIX}"
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"示例夹具格式非法（应为 JSON 对象）：{path}")
    data.setdefault("fixture_id", name)
    return data


def load_all_fixtures(directory: Path | None = None) -> list[dict[str, Any]]:
    return [load_fixture(name, directory) for name in list_fixtures(directory)]
