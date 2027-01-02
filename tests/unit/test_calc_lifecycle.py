"""P2-2 租约与加盟合同生命周期现金流单测（P2-AC-2 / P2-AC-3 等）。"""
from __future__ import annotations

import copy
import math

import pytest

from ria.calc.defaults import make_legacy_params
from ria.calc.engine import compute
from ria.calc.lifecycle import (
    DEFAULT_CONTRACT_RULES,
    load_contract_rules_config,
    normalize_franchise_contract,
    normalize_lease_contract,
    simulate_lifecycle_cashflow,
)
from ria.contracts import CalcResult, CostParams, RiaValidationError


def _calc(**overrides):
    params = make_legacy_params()
    for key, value in overrides.items():
        if key == "extras":
            params.extras = value
        else:
            setattr(params, key, value)
    return params, compute(params)


def _npv_manual(cashflows, monthly_rate):
    return sum(cf / ((1.0 + monthly_rate) ** idx) for idx, cf in enumerate(cashflows))


def test_lifecycle_disabled_by_default_and_normalize_helpers():
    params, calc = _calc()
    result = simulate_lifecycle_cashflow(calc, params)
    assert result["enabled"] is False
    assert "未启用" in result["reason"]
    assert normalize_lease_contract(None)["enabled"] is False
    assert normalize_lease_contract({})["enabled"] is False
    assert normalize_lease_contract({"enabled": False, "lease_term_months": 24})["enabled"] is False
    assert normalize_lease_contract("bad")["enabled"] is False
    assert normalize_franchise_contract(None)["enabled"] is False
    assert normalize_franchise_contract({"enabled": False})["enabled"] is False
    # 关闭合同扩展不改变既有 compute 基线
    legacy = compute(make_legacy_params())
    assert calc.monthly_net_profit == pytest.approx(legacy.monthly_net_profit, abs=1e-9)


def test_ac2_pre_open_burn_and_rent_free_rollover_exact():
    lease = {
        "lease_term_months": 12,
        "pre_open_decoration_months": 2,
        "rent_free_months": 1,
        "annual_escalation_rate": 0.0,
    }
    params, calc = _calc(monthly_rent=10000.0)
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    assert res["enabled"] is True
    assert res["pre_open_rent_burn"] == pytest.approx(10000.0, abs=0.01)
    assert res["pre_open_cash_burn"] == pytest.approx(10000.0, abs=0.01)

    lease2 = {
        "lease_term_months": 12,
        "pre_open_decoration_months": 1,
        "rent_free_months": 3,
        "annual_escalation_rate": 0.0,
    }
    res2 = simulate_lifecycle_cashflow(calc, params, lease_contract=lease2)
    assert res2["pre_open_rent_burn"] == pytest.approx(0.0, abs=1e-9)
    assert res2["remaining_rent_free_months"] == pytest.approx(2.0, abs=1e-9)
    rows = res2["monthly_series"]
    assert rows[0]["fixed_base_rent"] == pytest.approx(0.0, abs=0.01)
    assert rows[1]["fixed_base_rent"] == pytest.approx(0.0, abs=0.01)
    assert rows[2]["fixed_base_rent"] == pytest.approx(10000.0, abs=0.01)
    # 小数月折算：装修 1 月、免租 2.5 月 → 第 2 个经营月只免 0.5 月
    lease3 = {
        "lease_term_months": 12,
        "pre_open_decoration_months": 1,
        "rent_free_months": 2.5,
        "annual_escalation_rate": 0.0,
    }
    res3 = simulate_lifecycle_cashflow(calc, params, lease_contract=lease3)
    r3 = res3["monthly_series"]
    assert r3[0]["fixed_base_rent"] == pytest.approx(0.0, abs=0.01)
    assert r3[1]["fixed_base_rent"] == pytest.approx(5000.0, abs=0.01)
    assert r3[2]["fixed_base_rent"] == pytest.approx(10000.0, abs=0.01)


def test_ac2_annual_escalation_exact_and_rent_free_with_property_fee():
    lease = {
        "lease_term_months": 36,
        "pre_open_decoration_months": 1,
        "rent_free_months": 2,
        "annual_escalation_rate": 0.06,
        "property_fee_per_month": 800.0,
        "rent_free_covers_property": False,
    }
    params, calc = _calc(monthly_rent=10000.0)
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    rows = res["monthly_series"]
    # 免租 1 个月顺延到经营期（m=1 全免、m>=2 收全额）
    assert rows[0]["fixed_base_rent"] == pytest.approx(0.0, abs=0.01)
    assert rows[1]["fixed_base_rent"] == pytest.approx(10000.0, abs=0.01)
    assert rows[12]["fixed_base_rent"] == pytest.approx(10000.0 * 1.06, abs=0.01)
    assert rows[24]["fixed_base_rent"] == pytest.approx(10000.0 * (1.06 ** 2), abs=0.01)
    # 每年租金基数按年递增；每经营月都计独立物业费，且开业前也计物业费
    assert res["pre_open_property_burn"] == pytest.approx(800.0, abs=0.01)
    assert res["pre_open_cash_burn"] == pytest.approx(800.0, abs=0.01)
    assert rows[0]["rent_paid"] == pytest.approx(800.0, abs=0.01)
    assert rows[1]["rent_paid"] == pytest.approx(10800.0, abs=0.01)
    assert res["rent_escalation_total_pct"] == pytest.approx(1.06 ** 2 - 1.0, abs=1e-6)


def test_ac2_percentage_rent_take_higher_precision():
    lease = {
        "lease_term_months": 12,
        "pre_open_decoration_months": 0,
        "rent_free_months": 0,
        "annual_escalation_rate": 0.0,
        "percentage_rent_rate": 0.20,
    }
    params, calc = _calc(monthly_rent=5000.0, daily_customers=150.0, average_order_value=18.0)
    # 稳态月营收 81,000 × 20% = 16,200 > 固定租金 5,000
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    assert res["percentage_rent_months"] == 12
    assert res["total_percentage_rent_topup"] == pytest.approx((16200.0 - 5000.0) * 12, abs=0.5)
    row = res["monthly_series"][0]
    assert row["rent_paid"] == pytest.approx(16200.0, abs=0.05)
    # 低抽成率不触发取高
    lease_low = {**lease, "percentage_rent_rate": 0.01}
    res_low = simulate_lifecycle_cashflow(calc, params, lease_contract=lease_low)
    assert res_low["percentage_rent_months"] == 0
    assert res_low["monthly_series"][0]["rent_paid"] == pytest.approx(5000.0, abs=0.05)


def test_ac2_short_lease_vs_payback_coverage_ratio_and_risk_metrics():
    lease = {
        "lease_term_months": 24,
        "pre_open_decoration_months": 2,
        "rent_free_months": 1,
        "annual_escalation_rate": 0.05,
    }
    params, calc = _calc(other_initial_cost=180000.0, monthly_rent=8000.0)
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    payback = res["lifecycle_payback_month"]
    assert payback is not None and payback > 24.0
    assert res["payback_within_lease"] is False
    assert res["lease_coverage_ratio"] is not None
    assert res["lease_coverage_ratio"] == pytest.approx(24.0 / payback, abs=1e-3)
    assert res["lease_coverage_ratio"] < 1.0
    assert res["post_payback_profit_months"] == 0.0
    assert "晚于" in res["payback_note"]
    assert res["npv"] != 0.0


def test_ac3_npv_matches_manual_discount_and_irr_root():
    lease = {
        "lease_term_months": 36,
        "pre_open_decoration_months": 2,
        "rent_free_months": 1,
        "annual_escalation_rate": 0.05,
        "percentage_rent_rate": 0.02,
        "annual_renewal_fee": 3000.0,
        "mandatory_renovation_cycle_months": 18,
        "renovation_cost": 12000.0,
        "deposit_refundable_at_end": True,
    }
    params, calc = _calc(monthly_rent=10000.0)
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease, discount_rate_annual=0.08)
    monthly_rate = (1.08) ** (1 / 12) - 1
    manual = _npv_manual(res["cashflows"], monthly_rate)
    assert abs(manual - res["npv"]) < 0.01
    assert res["npv"] == pytest.approx(manual, abs=0.01)
    # IRR 代回折现公式 NPV 接近 0
    assert res["irr_annual"] is not None
    irr_monthly = (1.0 + res["irr_annual"]) ** (1 / 12) - 1
    irr_npv = _npv_manual(res["cashflows"], irr_monthly)
    assert abs(irr_npv) < 1e-4 * calc.total_initial_investment
    # 续约费/翻新扣减合计写入口径
    assert res["total_annual_renewal_fee"] == pytest.approx(3000.0 * 3, abs=0.01)
    assert res["total_renovation_cost"] == pytest.approx(12000.0 * 2, abs=0.01)
    assert res["npv_without_deposit_refund"] != pytest.approx(res["npv"], abs=1.0)


def test_ac3_irr_none_for_negative_or_infinite_cases_and_bad_rate():
    # 极高租金导致亏损 → 全期现金流为负 → IRR 安全返回 None
    lease = {"lease_term_months": 12, "annual_escalation_rate": 0.05, "deposit_refundable_at_end": False}
    params, calc = _calc(monthly_rent=100000.0)
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    assert res["irr_annual"] is None and res["irr_monthly"] is None
    assert "None" in res["irr_note"]
    with pytest.raises(RiaValidationError):
        simulate_lifecycle_cashflow(calc, params, lease_contract=lease, discount_rate_annual=-1.5)
    with pytest.raises(RiaValidationError):
        simulate_lifecycle_cashflow(calc, params, lease_contract=lease, opening_month=13)


def test_deposit_refund_adds_back_only_at_lease_end():
    params, calc = _calc(monthly_rent=10000.0, deposit_months=3)
    lease = {"lease_term_months": 24, "deposit_refundable_at_end": True}
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    assert res["rent_deposit"] == pytest.approx(30000.0, abs=0.01)
    assert res["deposit_refund"] == pytest.approx(30000.0, abs=0.01)
    last = res["monthly_series"][-1]
    assert last["deposit_refund"] == pytest.approx(30000.0, abs=0.01)
    assert last["cumulative_cashflow_with_deposit"] == pytest.approx(
        last["cumulative_cashflow"] + 30000.0, abs=0.02
    )
    assert res["lease_term_net_profit_with_deposit"] == pytest.approx(
        res["lease_term_net_profit"] + 30000.0, abs=0.01
    )
    lease_nr = {"lease_term_months": 24, "deposit_refundable_at_end": False}
    res_nr = simulate_lifecycle_cashflow(calc, params, lease_contract=lease_nr)
    assert res_nr["deposit_refund"] == 0.0
    assert res_nr["lease_term_net_profit_with_deposit"] == pytest.approx(
        res_nr["lease_term_net_profit"], abs=0.01
    )


def test_supply_chain_markup_and_seasonality_effect():
    params, calc = _calc()
    lease = {"lease_term_months": 15}
    base = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    franchise = {"authorization_months": 36, "supply_chain_markup_pp": 4}  # 4 → 0.04
    marked = simulate_lifecycle_cashflow(
        calc, params, lease_contract=lease, franchise_contract=franchise
    )
    assert marked["franchise_contract"]["supply_chain_markup_pp"] == pytest.approx(0.04)
    assert marked["effective_variable_cost_rate"] == pytest.approx(
        base["effective_variable_cost_rate"] + 0.04, abs=1e-6
    )
    assert marked["lease_term_net_profit"] < base["lease_term_net_profit"]
    # 淡旺季系数：11 月开业 vs 4 月开业，季节曲线导致租期累计净收益不同
    curve = [0.72, 0.78, 0.90, 1.02, 1.15, 1.24, 1.28, 1.25, 1.08, 0.96, 0.84, 0.78]
    nov = simulate_lifecycle_cashflow(
        calc, params, lease_contract=lease, seasonality_curve=curve, opening_month=11
    )
    apr = simulate_lifecycle_cashflow(
        calc, params, lease_contract=lease, seasonality_curve=curve, opening_month=4
    )
    assert nov["seasonality_source"] == "explicit"
    assert nov["lease_term_net_profit"] != pytest.approx(apr["lease_term_net_profit"], abs=1.0)
    assert nov["monthly_series"][0]["season_factor"] == pytest.approx(curve[10])


def test_renewal_renovation_and_peak_cash_need_consistency():
    params, calc = _calc(monthly_rent=10000.0)
    lease = {
        "lease_term_months": 36,
        "pre_open_decoration_months": 2,
        "rent_free_months": 1,
        "annual_renewal_fee": 5000.0,
        "mandatory_renovation_cycle_months": 24,
        "renovation_cost": 9000.0,
    }
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    months = res["percentage_rent_topup_months"]
    assert months == []
    assert res["monthly_series"][11]["annual_renewal_fee"] == pytest.approx(5000.0)
    assert res["monthly_series"][23]["renovation_cost"] == pytest.approx(9000.0)
    assert res["peak_total_cash_need"] == pytest.approx(
        res["pre_open_outflow_total"] + res["peak_operating_deficit"], abs=0.01
    )
    assert res["peak_total_cash_need"] >= res["pre_open_outflow_total"]


def test_franchise_only_enabled_and_annual_summaries():
    params, calc = _calc(monthly_rent=9000.0)
    fr = {
        "authorization_months": 24,
        "protection_radius_m": 800,
        "annual_renewal_fee": 2000,
        "deposit_non_refundable": True,
        "franchise_deposit": 20000,
    }
    res = simulate_lifecycle_cashflow(calc, params, franchise_contract=fr)
    assert res["enabled"] is True
    assert res["lease_active"] is False and res["franchise_active"] is True
    assert res["lease_term_months"] == 36
    assert len(res["annual_summaries"]) == 3
    assert res["annual_summaries"][0]["year_number"] == 1
    assert res["total_annual_renewal_fee"] == pytest.approx(6000.0, abs=0.01)
    assert res["seasonality_source"] == "default(no_seasonality)"


def test_normalize_invalid_values_warn_and_fallback():
    lease = normalize_lease_contract(
        {
            "lease_term_months": "bad",
            "pre_open_decoration_months": -2,
            "rent_free_months": -1,
            "annual_escalation_rate": -0.1,
            "percentage_rent_rate": -1,
            "annual_renewal_fee": -5,
            "mandatory_renovation_cycle_months": -3,
            "renovation_cost": -1,
            "rent_deposit": -5,
            "deposit_refundable_at_end": "false",
            "rent_free_covers_property": "0",
            "discount_rate_annual": "bad",
        }
    )
    assert lease["enabled"] is True
    assert lease["lease_term_months"] == 36
    assert lease["pre_open_decoration_months"] == 0
    assert lease["annual_escalation_rate"] == 0
    assert lease["rent_deposit"] == 0.0
    assert lease["deposit_refundable_at_end"] is False
    assert lease["rent_free_covers_property"] is False
    assert lease["discount_rate_annual"] == 0.08
    assert len(lease["warnings"]) >= 4
    fr = normalize_franchise_contract(
        {
            "authorization_months": 0,
            "protection_radius_m": -10,
            "supply_chain_markup_pp": -0.1,
            "renovation_cost": -100,
            "franchise_deposit": -50,
            "deposit_non_refundable": "yes",
        }
    )
    assert fr["enabled"] is True
    assert fr["authorization_months"] == 36
    assert fr["protection_radius_m"] == 0.0
    assert fr["supply_chain_markup_pp"] == 0.0
    assert fr["renovation_cost"] == 0.0
    assert fr["franchise_deposit"] == 0.0
    assert fr["deposit_non_refundable"] is True
    assert fr["warnings"]


def test_load_contract_rules_config_defaults_and_path(tmp_path, monkeypatch):
    cfg = load_contract_rules_config()
    assert cfg["defaults"]["discount_rate_annual"] == pytest.approx(0.08)
    assert cfg["lease_risks"]["min_post_payback_profit_months"] == 6
    assert cfg["franchise_risks"]["min_protection_radius_m"] == 500
    assert cfg["calibration_feedback"]["shrinkage_k"] == 6
    assert DEFAULT_CONTRACT_RULES["defaults"]["lease_term_months"] == 36
    custom = tmp_path / "contract_rules.yaml"
    custom.write_text("defaults:\n  discount_rate_annual: 0.12\n", encoding="utf-8")
    loaded = load_contract_rules_config(custom)
    assert loaded["defaults"]["discount_rate_annual"] == 0.12
    assert loaded["lease_risks"]["min_post_payback_profit_months"] == 6  # 缺省补齐
    monkeypatch.setenv("RIA_CONTRACT_RULES_PATH", str(tmp_path / "missing.yaml"))
    assert load_contract_rules_config()["defaults"]["lease_term_months"] == 36


def test_calc_input_mapping_and_params_fallback():
    params, calc = _calc(monthly_rent=10000.0)
    lease = {"lease_term_months": 12}
    by_obj = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    by_dict = simulate_lifecycle_cashflow(calc.to_dict(), params.to_dict(), lease_contract=lease)
    assert by_dict["lease_term_months"] == 12
    assert by_dict["lease_term_net_profit"] == pytest.approx(by_obj["lease_term_net_profit"])
    with pytest.raises(RiaValidationError):
        simulate_lifecycle_cashflow("bad", params)  # type: ignore[arg-type]
    # 非法季节曲线抛出中文校验错误
    with pytest.raises(RiaValidationError):
        simulate_lifecycle_cashflow(calc, params, lease_contract=lease, seasonality_curve=[1.0] * 11)
    # 含 seasonality 配置时自动读取曲线与开业月
    params.extras = {"seasonality": {"curve": [1.0] * 12, "opening_month": 6}}
    res = simulate_lifecycle_cashflow(calc, params, lease_contract=lease)
    assert res["seasonality_source"] == "params.extras.seasonality.curve"
    assert res["opening_month"] == 6


def test_lifecycle_config_and_input_error_paths(tmp_path):
    from ria.calc.lifecycle import _as_bool, _as_float, _as_int, _npv, _solve_irr_monthly

    # YAML 非映射/空内容回退默认；env 指向无效路径
    bad = tmp_path / "bad.yaml"
    bad.write_text("- not-a-mapping\n", encoding="utf-8")
    assert load_contract_rules_config(bad)["defaults"]["lease_term_months"] == 36
    bad.write_text("a: [\n", encoding="utf-8")
    assert load_contract_rules_config(bad)["defaults"]["discount_rate_annual"] == 0.08
    assert _as_float(True) is None and _as_float("1.5") == 1.5 and _as_float("bad") is None
    assert _as_bool(2) is True and _as_bool("maybe", True) is True and _as_bool("off") is False
    assert _as_int(12.5, 36) == 36 and _as_int(999, 36, minimum=1, maximum=60) == 36
    with pytest.raises(RiaValidationError):
        _npv([1.0], -1.0)

    # 非映射合同 / 非数值字段 / 越界值容错
    assert normalize_lease_contract([1, 2])["enabled"] is False
    lease = normalize_lease_contract(
        {
            "lease_term_months": 999,
            "pre_open_decoration_months": "bad",
            "rent_free_months": "bad",
            "annual_escalation_rate": "bad",
            "percentage_rent_rate": "bad",
            "deposit_refundable_at_end": "maybe",
            "rent_free_covers_property": "maybe",
        }
    )
    assert lease["lease_term_months"] == 36
    assert lease["pre_open_decoration_months"] == 0.0
    assert lease["deposit_refundable_at_end"] is True
    franchise = normalize_franchise_contract(
        {"authorization_months": "bad", "protection_radius_m": "bad", "supply_chain_markup_pp": "bad"}
    )
    assert franchise["authorization_months"] == 36

    # 非法 params 映射 / calc.params_snapshot 兜底 / 0 营收 / 显式押金与负押金
    p, calc = _calc(monthly_rent=10000.0)
    calc_zero = CalcResult(monthly_revenue=0.0, fixed_monthly_costs=0.0, monthly_total_cost=0.0)
    res_zero = simulate_lifecycle_cashflow(calc_zero, p, lease_contract={"lease_term_months": 12})
    assert res_zero["base_variable_cost_rate"] == 0.0
    res_dep = simulate_lifecycle_cashflow(
        calc, p, lease_contract={"lease_term_months": 12, "rent_deposit": 12345.0}
    )
    assert res_dep["rent_deposit"] == pytest.approx(12345.0)
    calc_no_items = CalcResult(
        monthly_revenue=81000.0, fixed_monthly_costs=30000.0,
        monthly_total_cost=63850.0, monthly_net_profit=17150.0,
        params_snapshot={},
    )
    p_neg_dep = make_legacy_params()
    p_neg_dep.deposit_months = -1  # CostParams 不校验，生命周期负押金按 0
    res_neg = simulate_lifecycle_cashflow(calc_no_items, p_neg_dep, lease_contract={"lease_term_months": 12})
    assert res_neg["rent_deposit"] == 0.0
    res_bad_params = simulate_lifecycle_cashflow(calc, "bad", lease_contract={"lease_term_months": 12})  # type: ignore[arg-type]
    assert res_bad_params["enabled"] is True


def test_lifecycle_category_curve_fallbacks_and_merge_rates():
    p, calc = _calc(monthly_rent=10000.0)
    # 品类曲线（milk_tea）
    res = simulate_lifecycle_cashflow(calc, p, lease_contract={"lease_term_months": 15}, category_key="奶茶")
    assert "category_profiles.yaml::milk_tea.seasonality_curve" in res["seasonality_source"]
    # seasonality.curve 非法 → 忽略并回落默认/品类
    p.extras = {"seasonality": {"curve": [1.0] * 3}, "category_key": "milk_tea"}
    res2 = simulate_lifecycle_cashflow(calc, p, lease_contract={"lease_term_months": 12})
    assert "milk_tea" in res2["seasonality_source"]
    res3 = simulate_lifecycle_cashflow(
        calc, p, lease_contract={"lease_term_months": 12}, category_key="bad-key"
    )
    assert "generic" in res3["seasonality_source"] or "default" in res3["seasonality_source"]
    # 加盟合同单独提供续约费时合并到租约生命周期
    res4 = simulate_lifecycle_cashflow(
        calc, p,
        lease_contract={"lease_term_months": 12, "annual_renewal_fee": 0.0},
        franchise_contract={"enabled": True, "authorization_months": 60, "annual_renewal_fee": 3000.0},
    )
    assert res4["total_annual_renewal_fee"] == pytest.approx(3000.0)
    # lease 与 franchise 都为 0 时合并返回 0
    res5 = simulate_lifecycle_cashflow(
        calc, p,
        lease_contract={"lease_term_months": 12, "annual_renewal_fee": 0.0},
        franchise_contract={"enabled": True, "authorization_months": 60, "annual_renewal_fee": 0.0},
    )
    assert res5["total_annual_renewal_fee"] == 0.0


def test_lifecycle_zero_initial_payback_zero_and_irr_helpers():
    from ria.calc.lifecycle import _solve_irr_monthly

    calc = CalcResult(
        total_initial_investment=0.0, monthly_revenue=81000.0,
        monthly_total_cost=63850.0, monthly_net_profit=17150.0,
        fixed_monthly_costs=30000.0, params_snapshot={},
    )
    p = CostParams(monthly_rent=0.0, deposit_months=0)
    res = simulate_lifecycle_cashflow(
        calc, p,
        lease_contract={
            "lease_term_months": 12, "pre_open_decoration_months": 0,
            "rent_free_months": 0, "deposit_refundable_at_end": False,
        },
    )
    assert res["lifecycle_payback_month"] == 0.0
    assert res["lease_coverage_ratio"] is None
    # 无正现金流 → None；初始为负且 npv(0)=0 → 0.0
    assert _solve_irr_monthly([-100.0, -50.0]) is None
    assert _solve_irr_monthly([-100.0, 100.0]) == 0.0
    assert _solve_irr_monthly([100.0]) is None
    assert _solve_irr_monthly([-100.0, 10.0, 10.0]) is not None


def test_lifecycle_invalid_params_mapping_fallback():
    p, calc = _calc(monthly_rent=10000.0)
    res = simulate_lifecycle_cashflow(
        calc, {"bad_field": object()}, lease_contract={"lease_term_months": 12}
    )
    assert res["enabled"] is True
    # calc.params_snapshot 非法字典时 _resolve_params 仍可回退
    calc_bad_snap = CalcResult(monthly_revenue=81000.0, fixed_monthly_costs=30000.0, monthly_total_cost=63850.0, params_snapshot={"bad": object()})
    res2 = simulate_lifecycle_cashflow(calc_bad_snap, p, lease_contract={"lease_term_months": 12})
    assert res2["enabled"] is True
