"""画像规则与风险阈值配置加载（config/profile_rules.yaml）。

- 所有阈值/数值只在 YAML 里维护，代码不硬编码阈值；
- 配置缺失时抛中文 ``RiaError``，避免静默使用错误阈值；
- 返回值按路径缓存（只读，调用方不要修改返回的 dict）。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml

from ria.contracts import RiaError, UserProfile

#: 工程根目录（ria/report/config.py → 上两级）
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

#: 默认配置文件路径
CONFIG_PATH = _PROJECT_ROOT / "config" / "profile_rules.yaml"


@lru_cache(maxsize=8)
def _load_cached(path_str: str) -> dict[str, Any]:
    path = Path(path_str)
    if not path.is_file():
        raise RiaError(f"找不到画像规则配置：{path}（应由 T6 提供）")
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except yaml.YAMLError as exc:  # pragma: no cover - 配置损坏时的防御
        raise RiaError(f"画像规则配置解析失败：{path}：{exc}") from exc
    if not isinstance(data, dict):
        raise RiaError(f"画像规则配置格式非法（顶层需为映射）：{path}")
    return data


def load_profile_rules_config(path: Optional[Path | str] = None) -> dict[str, Any]:
    """读取画像规则配置（默认 ``config/profile_rules.yaml``，按路径缓存）。"""
    return _load_cached(str(path or CONFIG_PATH))


def config_value(config: Mapping[str, Any], *keys: str) -> Any:
    """按路径读取配置项；缺失时抛中文 ``RiaError``（列出完整路径）。"""
    node: Any = config
    for key in keys:
        if not isinstance(node, Mapping) or key not in node:
            raise RiaError(
                "配置缺失：config/profile_rules.yaml 缺少配置项 " + "/".join(keys)
            )
        node = node[key]
    return node


def payback_threshold_months(
    risk_preference: Optional[str], config: Optional[Mapping[str, Any]] = None
) -> float:
    """按风险偏好取回本周期风险阈值（月）；未知/缺失回落 default。"""
    cfg = config if config is not None else load_profile_rules_config()
    table = config_value(cfg, "risks", "payback_threshold_months")
    if risk_preference in table:
        return float(table[risk_preference])
    return float(config_value(cfg, "risks", "payback_threshold_months", "default"))


def normalize_profile(profile: UserProfile | Mapping[str, Any] | None) -> UserProfile:
    """把 UserProfile / Mapping / None 统一成 UserProfile（不修改入参）。"""
    if isinstance(profile, UserProfile):
        return profile
    if isinstance(profile, Mapping):
        return UserProfile.from_dict(profile)
    if profile is None:
        return UserProfile()
    raise RiaError(f"无法识别的用户画像类型：{type(profile).__name__}（需为 UserProfile 或映射）")
