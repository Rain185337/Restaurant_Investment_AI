"""成本项默认值、参考区间与旧 API 基线参数。

``config/cost_defaults.yaml`` 是成本项默认值 / 参考区间 / 来源的唯一配置源；本模块只做
「读配置 + 兜底」，不含任何财务公式（公式集中在 ``ria.calc.engine``）。

设计说明：
- 只依赖标准库 + ``ria.contracts``；PyYAML 采用**惰性导入**，缺失时回落到
  ``FALLBACK_DEFAULTS``，保证纯标准库解释器也能 ``import ria.calc.engine``。
- 默认值保持旧 API 基线不变：新增成本项默认 0，爬坡期 / 折旧摊销默认关闭。
"""
from __future__ import annotations

import copy
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Optional

from ria.contracts import COST_PARAM_LABELS, CostParams, SourceRef

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "cost_defaults.yaml"

#: 配置文件不可用（缺 PyYAML / 文件缺失）时的兜底默认值，必须与 YAML 的 `defaults` 一致。
FALLBACK_DEFAULTS: dict[str, Any] = {
    # 基础信息
    "store_area": 0.0,
    "employees": 0,
    # 一次性投入
    "franchise_fee": 0.0,
    "monthly_rent": 0.0,
    "deposit_months": 0,
    "decoration_cost_per_sqm": 0.0,
    "equipment_cost": 0.0,
    "initial_material_cost": 0.0,
    "other_initial_cost": 0.0,
    "transfer_fee": 0.0,
    "franchise_deposit": 0.0,
    "design_fee": 0.0,
    "training_fee": 0.0,
    "license_fee": 0.0,
    "opening_marketing_cost": 0.0,
    "software_system_cost": 0.0,
    "working_capital": 0.0,
    # 月度经营
    "average_salary": 0.0,
    "daily_customers": 0.0,
    "average_order_value": 0.0,
    "material_cost_ratio": 0.35,
    "monthly_utilities": 0.0,
    "monthly_other_cost": 0.0,
    "tax_rate": 0.0,
    "platform_commission_rate": 0.0,
    "franchise_royalty_rate": 0.0,
    "monthly_marketing": 0.0,
    "monthly_maintenance": 0.0,
    "monthly_packaging": 0.0,
    "monthly_insurance": 0.0,
    "monthly_manager_cost": 0.0,
    # 经营节奏
    "operating_days_per_month": 30.0,
    "ramp_months": 0,
    "ramp_start_ratio": 0.6,
    "ramp_curve": [],
    "depreciation_months": 0,
    "depreciable_asset_keys": [],
    # 三情景参数
    "optimistic_traffic_multiplier": 1.2,
    "optimistic_material_delta": -0.02,
    "pessimistic_traffic_multiplier": 0.8,
    "pessimistic_material_delta": 0.02,
}


#: 未显式指定 ``depreciable_asset_keys`` 时默认计提折旧的资产项（与 YAML 同名键一致）。
FALLBACK_DEPRECIABLE_ASSET_KEYS: list[str] = [
    "decoration_cost",
    "equipment_cost",
    "software_system_cost",
]


def _fallback_config() -> dict[str, Any]:
    return {
        "version": 1,
        "currency": "CNY",
        "disclaimer": "",
        "defaults": copy.deepcopy(FALLBACK_DEFAULTS),
        "store_type_defaults": {},
        "default_depreciable_asset_keys": list(FALLBACK_DEPRECIABLE_ASSET_KEYS),
        "items": {},
    }


@lru_cache(maxsize=8)
def _load_config_cached(path_str: str) -> dict[str, Any]:
    path = Path(path_str)
    if not path.is_file():
        return _fallback_config()
    try:
        import yaml  # 惰性导入：系统解释器可能没有 PyYAML
    except ImportError:  # pragma: no cover - 兜底分支
        return _fallback_config()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:  # pragma: no cover - 兜底分支
        return _fallback_config()
    if not isinstance(raw, Mapping):
        return _fallback_config()
    config = _fallback_config()
    config.update({str(k): v for k, v in raw.items()})
    defaults = dict(FALLBACK_DEFAULTS)
    if isinstance(raw.get("defaults"), Mapping):
        defaults.update({str(k): v for k, v in raw["defaults"].items()})
    config["defaults"] = defaults
    if not isinstance(config.get("items"), Mapping):
        config["items"] = {}
    if not isinstance(config.get("store_type_defaults"), Mapping):
        config["store_type_defaults"] = {}
    return config


def load_cost_defaults(path: Optional[str | Path] = None) -> dict[str, Any]:
    """读取成本项配置（深拷贝，调用方可安全修改）。可用时读 YAML，否则回落内置默认值。"""
    config = _load_config_cached(str(path or CONFIG_PATH))
    return copy.deepcopy(config)


def param_defaults(store_type: Optional[str] = None) -> dict[str, Any]:
    """成本参数默认值字典（与 ``CostParams`` 字段同名，可直接构建 CostParams）。

    ``store_type`` 命中配置里的 ``store_type_defaults`` 时覆盖同名默认值；当前该节为空
    （店型差异由 T3 的 ``config/scenarios.yaml`` 负责），传入店型不影响结果。
    """
    config = load_cost_defaults()
    defaults = dict(config.get("defaults") or FALLBACK_DEFAULTS)
    if store_type:
        overrides = (config.get("store_type_defaults") or {}).get(str(store_type))
        if isinstance(overrides, Mapping):
            defaults.update({str(k): v for k, v in overrides.items()})
    return defaults


def cost_item_spec(key: str) -> Optional[dict[str, Any]]:
    """单个成本项的配置（label / category / group / range / source / note）；未收录返回 None。

    ``label`` 统一取自 ``ria.contracts.COST_PARAM_LABELS``（不在 YAML 里重复维护）。
    """
    items = load_cost_defaults().get("items") or {}
    spec = items.get(key)
    if not isinstance(spec, Mapping):
        return None
    out = copy.deepcopy(dict(spec))
    out.setdefault("label", COST_PARAM_LABELS.get(key, key))
    return out


def cost_item_source(key: str) -> Optional[SourceRef]:
    """单个成本项参考区间的来源（``SourceRef``）；未收录或无来源返回 None。"""
    spec = cost_item_spec(key)
    if not spec:
        return None
    source = spec.get("source")
    if isinstance(source, SourceRef):
        return source
    if isinstance(source, Mapping):
        return SourceRef.from_dict(source)
    return None


def default_depreciable_asset_keys() -> list[str]:
    """默认可折旧资产项（配置顶层 ``default_depreciable_asset_keys``）。"""
    keys = load_cost_defaults().get("default_depreciable_asset_keys") or FALLBACK_DEPRECIABLE_ASSET_KEYS
    return [str(k) for k in keys]


def make_legacy_params() -> CostParams:
    """旧 API 默认基线参数（0.4 节基线：投入 305,000 / 月净利 17,150 / 回本 17.7843）。

    新增成本项全部为 0、爬坡期与折旧摊销关闭；预算取基线场景的 300,000（超支 5,000）。
    """
    return CostParams(
        brand_name="示例奶茶品牌",
        store_type="mall",
        store_area=40.0,
        employees=4,
        franchise_fee=80000.0,
        monthly_rent=10000.0,
        deposit_months=3,
        decoration_cost_per_sqm=1500.0,
        equipment_cost=100000.0,
        initial_material_cost=15000.0,
        other_initial_cost=20000.0,
        average_salary=5000.0,
        daily_customers=150.0,
        average_order_value=18.0,
        material_cost_ratio=0.35,
        monthly_utilities=2500.0,
        monthly_other_cost=3000.0,
        operating_days_per_month=30.0,
        budget=300000.0,
    )


__all__ = [
    "CONFIG_PATH",
    "FALLBACK_DEFAULTS",
    "load_cost_defaults",
    "param_defaults",
    "cost_item_spec",
    "cost_item_source",
    "default_depreciable_asset_keys",
    "make_legacy_params",
]
