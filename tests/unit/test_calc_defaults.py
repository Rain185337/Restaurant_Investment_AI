"""``config/cost_defaults.yaml`` 与默认值/参考区间入口（T1 成本项扩展的配置层）。

校验：每个成本项都有中文标签 + 参考区间 + 来源；默认值与 ``CostParams`` 一致（旧 API 基线不变）；
配置文件缺失时回落到内置默认值。
"""
from __future__ import annotations

import pytest
from dataclasses import fields

from ria.calc import compute
from ria.calc.defaults import (
    CONFIG_PATH,
    FALLBACK_DEFAULTS,
    cost_item_source,
    cost_item_spec,
    default_depreciable_asset_keys,
    load_cost_defaults,
    make_legacy_params,
    param_defaults,
)
from ria.contracts import COST_PARAM_LABELS, CostParams, SourceRef

#: 任务书要求扩展的成本项（一次性 8 项、月度 9 项 + 比率 3 项）。
REQUIRED_INITIAL_ITEMS = (
    "transfer_fee",
    "franchise_deposit",
    "design_fee",
    "training_fee",
    "license_fee",
    "opening_marketing_cost",
    "software_system_cost",
    "working_capital",
)
REQUIRED_MONTHLY_ITEMS = (
    "tax_rate",
    "platform_commission_rate",
    "franchise_royalty_rate",
    "monthly_marketing",
    "monthly_maintenance",
    "monthly_packaging",
    "monthly_insurance",
    "monthly_manager_cost",
    "depreciation_months",
)


def test_config_file_exists_and_is_loaded():
    assert CONFIG_PATH.is_file()
    config = load_cost_defaults()

    assert config["currency"] == "CNY"
    assert "参考区间" in config["disclaimer"] or "示例" in config["disclaimer"]
    assert config["defaults"]["material_cost_ratio"] == 0.35
    assert config["defaults"]["operating_days_per_month"] == 30.0
    assert config["defaults"]["ramp_months"] == 0
    assert config["defaults"]["depreciation_months"] == 0


@pytest.mark.parametrize("key", REQUIRED_INITIAL_ITEMS + REQUIRED_MONTHLY_ITEMS)
def test_required_cost_items_have_label_range_and_source(key):
    spec = cost_item_spec(key)

    assert spec is not None, key
    assert spec["label"] == COST_PARAM_LABELS[key]
    assert spec["category"] in ("initial", "monthly", "rhythm", "scenario", "basic")
    assert spec["group"]
    assert spec["note"]
    source = cost_item_source(key)
    assert isinstance(source, SourceRef)
    assert source.kind in ("benchmark", "assumption", "public", "user", "mcp")
    assert source.label
    # 参考区间必须 low ≤ base ≤ high
    low, base, high = spec["range"]["low"], spec["range"]["base"], spec["range"]["high"]
    assert low <= base <= high, key


def test_every_config_item_key_is_a_cost_param_field_with_contract_label():
    config = load_cost_defaults()
    for key in config["items"]:
        assert key in COST_PARAM_LABELS, key
        assert cost_item_spec(key)["label"] == COST_PARAM_LABELS[key], key
    # 标签只在 contracts 维护：YAML 不重复写 label，避免两处不一致
    assert all("label" not in spec for spec in config["items"].values())


def test_new_cost_items_default_to_zero_so_legacy_baseline_is_unchanged():
    defaults = param_defaults()

    for key in REQUIRED_INITIAL_ITEMS:
        assert defaults[key] == 0, key
    for key in (
        "tax_rate",
        "platform_commission_rate",
        "franchise_royalty_rate",
        "monthly_marketing",
        "monthly_maintenance",
        "monthly_packaging",
        "monthly_insurance",
        "monthly_manager_cost",
    ):
        assert defaults[key] == 0, key
    assert defaults["depreciation_months"] == 0
    assert defaults["ramp_months"] == 0
    assert defaults["ramp_curve"] == []


def test_param_defaults_match_cost_params_defaults():
    defaults = param_defaults()
    reference = CostParams()
    field_names = {f.name for f in fields(CostParams)}

    for key, value in defaults.items():
        assert key in field_names, key
        assert getattr(reference, key) == value, key


def test_fallback_defaults_match_yaml_defaults():
    yaml_defaults = load_cost_defaults()["defaults"]
    for key, value in FALLBACK_DEFAULTS.items():
        assert yaml_defaults[key] == value, key


def test_store_type_argument_is_accepted_without_changing_defaults():
    assert param_defaults("mall") == param_defaults()
    assert param_defaults("community") == param_defaults()


def test_default_depreciable_asset_keys_are_real_initial_items():
    keys = default_depreciable_asset_keys()
    assert keys == ["decoration_cost", "equipment_cost", "software_system_cost"]
    result = compute(make_legacy_params().to_dict() | {"depreciation_months": 12})
    assert result.monthly_item("depreciation").amount == pytest.approx(160000 / 12, abs=1e-6)


def test_missing_config_file_falls_back_to_builtin_defaults(tmp_path):
    config = load_cost_defaults(tmp_path / "does_not_exist.yaml")

    assert config["defaults"]["material_cost_ratio"] == 0.35
    assert config["items"] == {}
    assert config["default_depreciable_asset_keys"] == [
        "decoration_cost",
        "equipment_cost",
        "software_system_cost",
    ]


def test_make_legacy_params_reproduces_baseline():
    result = compute(make_legacy_params())

    assert result.total_initial_investment == pytest.approx(305000, abs=1e-6)
    assert result.monthly_net_profit == pytest.approx(17150, abs=1e-6)
    assert result.payback_months == pytest.approx(17.7842565598, abs=1e-6)
    assert result.budget_exceeded == pytest.approx(5000, abs=1e-6)
