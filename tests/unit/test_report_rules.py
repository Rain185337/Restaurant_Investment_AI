"""T6 画像规则单测（tests/unit/test_report_rules.py）。

覆盖：新手/老手、全职/托管、保守/均衡/进取 的输出差异；AppliedRule 的前后值/理由/来源；
预算同步、超预算预警与降本方向、现金流保留提醒；配置化（阈值来自 config/profile_rules.yaml）；
确定性、入参不被修改、字典入参兼容、JSON 往返。
"""
from __future__ import annotations

import copy

import pytest

from ria.contracts import CostParams, ProfileRuleOutcome, UserProfile
from ria.report.config import config_value, load_profile_rules_config
from ria.report.rules import RULES_SOURCE_LABEL, apply_profile_rules
from tests.fixtures.samples import (
    sample_calc_result,
    sample_cost_params,
    sample_user_profile,
)


def _profile(**overrides) -> UserProfile:
    data = sample_user_profile().to_dict()
    data.update(overrides)
    return UserProfile.from_dict(data)


def _params(**overrides) -> CostParams:
    data = sample_cost_params().to_dict()
    data.update(overrides)
    return CostParams.from_dict(data)


def _rules(outcome: ProfileRuleOutcome) -> dict:
    return {rule.rule: rule for rule in outcome.rules}


# ---------------------------------------------------------------------------
# 配置化
# ---------------------------------------------------------------------------


def test_config_provides_required_thresholds():
    cfg = load_profile_rules_config()
    assert config_value(cfg, "risks", "payback_threshold_months", "conservative") == 24
    assert config_value(cfg, "risks", "payback_threshold_months", "balanced") == 36
    assert config_value(cfg, "risks", "payback_threshold_months", "aggressive") == 48
    assert config_value(cfg, "risks", "budget_over_high_ratio") > 0
    assert config_value(cfg, "rules", "experience", "first_time", "ramp_months") >= 1
    assert len(config_value(cfg, "rules", "budget", "over_budget_directions")) >= 4
    assert len(config_value(cfg, "advice", "default_verifications")) >= 3


def test_rule_source_points_to_config_file():
    outcome = apply_profile_rules(_profile(), sample_cost_params(), calc=sample_calc_result())
    assert outcome.rules
    for rule in outcome.rules:
        assert rule.source is not None
        assert rule.source.kind == "assumption"
        assert rule.source.label == RULES_SOURCE_LABEL
        assert "profile_rules.yaml" in rule.source.label
        assert (rule.source.note or "").startswith("配置项：")


# ---------------------------------------------------------------------------
# 经验：首次开店 vs 有经验
# ---------------------------------------------------------------------------


def test_first_time_is_more_conservative_than_experienced():
    first = apply_profile_rules(_profile(experience="first_time"), sample_cost_params())
    experienced = apply_profile_rules(_profile(experience="experienced"), sample_cost_params())

    assert first.params.ramp_months == 3
    assert first.params.ramp_start_ratio == pytest.approx(0.5)
    assert experienced.params.ramp_months == 0
    assert experienced.params.ramp_start_ratio == pytest.approx(0.6)

    first_rules = _rules(first)
    ramp_rule = first_rules["first_time_ramp_months"]
    assert (ramp_rule.field, ramp_rule.before, ramp_rule.after) == ("ramp_months", 0, 3)
    ratio_rule = first_rules["first_time_ramp_start_ratio"]
    assert ratio_rule.field == "ramp_start_ratio"
    assert ratio_rule.before == pytest.approx(0.6)
    assert ratio_rule.after == pytest.approx(0.5)
    assert first_rules["first_time_capture_advisory"].after == pytest.approx(0.9)

    experienced_rules = _rules(experienced)
    assert "experienced_streamlined" in experienced_rules
    assert "first_time_ramp_months" not in experienced_rules

    # 首次开店：更多解释（warnings）
    assert len(first.warnings) > len(experienced.warnings)
    assert any("首次开店" in text for text in first.warnings)
    assert not any("首次开店" in text for text in experienced.warnings)


def test_first_time_keeps_stricter_existing_ramp_values():
    params = _params(ramp_months=6, ramp_start_ratio=0.4)
    outcome = apply_profile_rules(_profile(experience="first_time"), params)
    assert outcome.params.ramp_months == 6
    assert outcome.params.ramp_start_ratio == pytest.approx(0.4)
    rules = _rules(outcome)
    assert rules["first_time_ramp_months"].before == 6
    assert rules["first_time_ramp_months"].after == 6


# ---------------------------------------------------------------------------
# 在店程度：全职 vs 兼职 vs 托管
# ---------------------------------------------------------------------------


def test_full_time_removes_manager_cost():
    params = _params(monthly_manager_cost=8000.0)
    outcome = apply_profile_rules(_profile(involvement="full_time"), params)
    assert outcome.params.monthly_manager_cost == 0.0
    rule = _rules(outcome)["full_time_no_manager_cost"]
    assert rule.field == "monthly_manager_cost"
    assert rule.before == pytest.approx(8000.0)
    assert rule.after == 0.0
    assert rule.severity == "info"
    assert any("店长" in text for text in outcome.warnings)


def test_part_time_and_managed_add_manager_cost():
    part = apply_profile_rules(_profile(involvement="part_time"), sample_cost_params())
    managed = apply_profile_rules(_profile(involvement="managed"), sample_cost_params())

    assert part.params.monthly_manager_cost == pytest.approx(3600.0)  # 6000 × 0.6
    assert managed.params.monthly_manager_cost == pytest.approx(6000.0)  # 6000 × 1.0
    assert part.params.monthly_manager_cost < managed.params.monthly_manager_cost

    part_rule = _rules(part)["part_time_manager_cost"]
    assert part_rule.field == "monthly_manager_cost"
    assert part_rule.before == 0.0
    assert part_rule.after == pytest.approx(3600.0)
    assert part_rule.severity == "medium"

    managed_rule = _rules(managed)["managed_manager_cost"]
    assert managed_rule.after == pytest.approx(6000.0)
    assert managed_rule.severity == "medium"


def test_managed_keeps_higher_user_provided_manager_cost():
    params = _params(monthly_manager_cost=9000.0)
    outcome = apply_profile_rules(_profile(involvement="managed"), params)
    assert outcome.params.monthly_manager_cost == pytest.approx(9000.0)
    rule = _rules(outcome)["managed_manager_cost"]
    assert rule.before == pytest.approx(9000.0)
    assert rule.after == pytest.approx(9000.0)


def test_involvement_rules_differ_across_modes():
    full = apply_profile_rules(_profile(involvement="full_time"), sample_cost_params())
    part = apply_profile_rules(_profile(involvement="part_time"), sample_cost_params())
    managed = apply_profile_rules(_profile(involvement="managed"), sample_cost_params())
    assert full.params.monthly_manager_cost == 0.0
    assert 0.0 < part.params.monthly_manager_cost < managed.params.monthly_manager_cost


# ---------------------------------------------------------------------------
# 风险偏好：保守 vs 均衡 vs 进取
# ---------------------------------------------------------------------------


def test_conservative_tightens_pessimistic_case_and_threshold():
    conservative = apply_profile_rules(
        _profile(risk_preference="conservative"), sample_cost_params()
    )
    balanced = apply_profile_rules(_profile(risk_preference="balanced"), sample_cost_params())
    aggressive = apply_profile_rules(_profile(risk_preference="aggressive"), sample_cost_params())

    # 保守：悲观情景更悲观
    assert conservative.params.pessimistic_traffic_multiplier == pytest.approx(0.75)
    assert conservative.params.pessimistic_material_delta == pytest.approx(0.03)
    assert balanced.params.pessimistic_traffic_multiplier == pytest.approx(0.8)
    assert balanced.params.pessimistic_material_delta == pytest.approx(0.02)
    assert aggressive.params.pessimistic_traffic_multiplier == pytest.approx(0.8)

    # 保守：更严格的回本阈值（36 → 24，来自 YAML）
    threshold_rule = _rules(conservative)["conservative_payback_threshold"]
    assert threshold_rule.field == "payback_threshold_months"
    assert threshold_rule.before == 36
    assert threshold_rule.after == 24
    assert any("悲观情景" in text for text in conservative.warnings)

    # 均衡 / 进取：不改情景参数，但仍要求展示悲观情景与最坏现金需求
    bal_rule = _rules(balanced)["balanced_pessimistic_display"]
    assert bal_rule.after is True
    agg_rule = _rules(aggressive)["aggressive_pessimistic_display"]
    assert agg_rule.after is True
    assert not any("保守风险偏好" in text for text in balanced.warnings)


# ---------------------------------------------------------------------------
# 预算：同步、超预算预警与降本方向、现金流保留提醒
# ---------------------------------------------------------------------------


def test_budget_sync_over_budget_and_cash_reserve():
    profile = _profile(budget=300000.0)
    params = _params(budget=None, working_capital=0.0)
    outcome = apply_profile_rules(profile, params, calc=sample_calc_result())

    assert outcome.params.budget == pytest.approx(300000.0)
    rules = _rules(outcome)

    sync = rules["budget_sync"]
    assert sync.field == "budget"
    assert sync.before is None
    assert sync.after == pytest.approx(300000.0)

    over = rules["budget_over"]
    assert over.before == pytest.approx(305000.0)  # 初始投入来自 CalcResult
    assert over.after == pytest.approx(300000.0)
    assert over.severity == "medium"  # 超支 1.7% < 20%
    for keyword in ("缩小面积", "换店型", "压装修", "谈租金"):
        assert keyword in over.reason

    reserve = rules["cash_reserve_reminder"]
    assert reserve.field == "working_capital"
    assert reserve.before == reserve.after == 0.0  # 仅提醒，不自动改动流动资金
    assert reserve.severity == "medium"

    assert any("预算预警" in text for text in outcome.warnings)
    assert any("现金流保留提醒" in text for text in outcome.warnings)


def test_over_budget_severity_high_for_large_overrun():
    profile = _profile(budget=200000.0)  # 305,000 / 200,000 → 超支 52.5%
    outcome = apply_profile_rules(profile, sample_cost_params(), calc=sample_calc_result())
    assert _rules(outcome)["budget_over"].severity == "high"


def test_cash_reserve_ok_when_working_capital_sufficient():
    params = _params(working_capital=60000.0)  # 预算 300,000 × 15% = 45,000
    outcome = apply_profile_rules(_profile(budget=300000.0), params)
    assert "cash_reserve_reminder" not in _rules(outcome)
    assert not any("现金流保留提醒" in text for text in outcome.warnings)


def test_over_budget_rule_requires_calc():
    params = _params(budget=None)
    outcome = apply_profile_rules(_profile(budget=300000.0), params)
    rules = _rules(outcome)
    assert "budget_sync" in rules
    assert "budget_over" not in rules  # 没有 CalcResult 时不臆测财务数字


# ---------------------------------------------------------------------------
# 健壮性：未知枚举、字典入参、不可变性、确定性、JSON 往返
# ---------------------------------------------------------------------------


def test_unknown_enum_values_are_ignored_with_warnings():
    profile = _profile(experience="veteran", involvement="robot", risk_preference="wild")
    outcome = apply_profile_rules(profile, sample_cost_params())
    assert len([w for w in outcome.warnings if "未识别" in w]) == 3
    rule_names = set(_rules(outcome))
    # 只允许与画像枚举无关的预算提醒类规则，经验/在店程度/风险偏好规则都不应出现
    assert rule_names <= {"budget_sync", "cash_reserve_reminder", "budget_over"}


def test_mapping_params_accepted_and_inputs_not_mutated():
    base = sample_cost_params()
    before = copy.deepcopy(base.to_dict())
    outcome = apply_profile_rules(_profile(), base)
    assert base.to_dict() == before  # 入参未被修改

    from_mapping = apply_profile_rules(_profile().to_dict(), base.to_dict())
    assert from_mapping.to_dict() == outcome.to_dict()
    assert isinstance(from_mapping.params, CostParams)


def test_rules_are_deterministic():
    profile = _profile()
    first = apply_profile_rules(profile, sample_cost_params(), calc=sample_calc_result())
    second = apply_profile_rules(profile, sample_cost_params(), calc=sample_calc_result())
    assert first.to_dict() == second.to_dict()


def test_every_rule_carries_explanation_fields():
    outcome = apply_profile_rules(_profile(), sample_cost_params(), calc=sample_calc_result())
    assert outcome.rules
    for rule in outcome.rules:
        assert rule.rule
        assert rule.label
        assert rule.reason
        assert rule.severity in ("info", "medium", "high")
        # before / after 字段存在（allow None）
        assert hasattr(rule, "before") and hasattr(rule, "after")
    # 至少有一条真正改变了取值
    assert any(rule.before != rule.after for rule in outcome.rules)


def test_profile_rule_outcome_json_roundtrip():
    outcome = apply_profile_rules(_profile(), sample_cost_params(), calc=sample_calc_result())
    restored = ProfileRuleOutcome.from_dict(outcome.to_dict())
    assert restored.to_dict() == outcome.to_dict()
    assert restored.params.ramp_months == outcome.params.ramp_months
    assert [r.rule for r in restored.rules] == [r.rule for r in outcome.rules]
