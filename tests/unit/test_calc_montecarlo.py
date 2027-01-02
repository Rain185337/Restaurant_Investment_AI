"""P1-2 蒙特卡洛概率模拟单测（P1-AC-4）。

覆盖：
- 确定性：同输入同 seed 逐位一致；不同 seed 结果不同；
- 性能：2,000 次模拟 < 150ms（目标 < 80ms）；
- 分位单调性、概率范围 [0,1]、直方图计数守恒；
- 单调性：降租金 / 提客流 → 首年亏损概率单调不升；流动资金越多 → 击穿概率单调不降；
- 分布与开关：初始投入超支关闭、双渠道、淡旺季、配置覆盖、n_trials 校验、零营收边界。
"""
from __future__ import annotations

import copy
import time

import pytest

from ria.calc import compute
from ria.calc.defaults import make_legacy_params
from ria.calc.montecarlo import (
    DEFAULT_MONTE_CARLO_CONFIG,
    run_monte_carlo,
    sample_quantile,
)
from ria.contracts import CostParams, RiaValidationError, UserProfile
from ria.location import MockLocationProvider
from ria.revenue import estimate
from ria.scenarios import build_plan_draft


@pytest.fixture(scope="module")
def mock_est():
    provider = MockLocationProvider()
    site = [s for s in provider.resolve_sites("成都春熙路") if s.type == "mall"][0]
    snap = provider.fetch_snapshot(site, "202609")
    profile = UserProfile(
        category="奶茶", brand="示例奶茶", store_type="mall", budget=300000,
        experience="first_time", involvement="full_time", risk_preference="conservative",
    )
    params = copy.deepcopy(build_plan_draft("mall", profile).params)
    params.extras = {**dict(params.extras or {}), "defaults_used": True}
    est = estimate(snap, profile, params)
    calc = compute(params, profile, revenue_inputs=est.to_financial_inputs())
    return {"snapshot": snap, "profile": profile, "params": params, "est": est, "calc": calc}


def test_ac4_deterministic_same_seed_bitwise_equal():
    params = make_legacy_params()
    calc = compute(params)
    r1 = run_monte_carlo(calc, None, params, n_trials=2000)
    r2 = run_monte_carlo(calc, None, params, n_trials=2000)
    assert r1 == r2
    r3 = run_monte_carlo(calc, None, params, n_trials=2000, seed=12345)
    assert r3["seed"] == 12345
    assert r3["profit_p50"] != r1["profit_p50"] or r3["first_year_loss_prob"] != r1["first_year_loss_prob"]


def test_ac4_performance_2000_trials_under_150ms():
    params = make_legacy_params()
    calc = compute(params)
    start = time.perf_counter()
    result = run_monte_carlo(calc, None, params, n_trials=2000)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    assert result["n_trials"] == 2000
    assert elapsed_ms < 150.0, f"2000 次模拟耗时 {elapsed_ms:.1f}ms 超过 150ms 上限"


def test_ac4_quantile_monotonic_and_probability_bounds(mock_est):
    result = run_monte_carlo(
        mock_est["calc"], mock_est["est"], mock_est["params"], mock_est["profile"],
        n_trials=2000, config=None,
    )
    for prefix in ("profit", "first_year_profit"):
        p10, p50, p90 = result[f"{prefix}_p10"], result[f"{prefix}_p50"], result[f"{prefix}_p90"]
        assert p10 is not None and p10 <= p50 <= p90
    if result["payback_p10"] is not None:
        assert result["payback_p10"] <= result["payback_p50"] <= result["payback_p90"]
    for key in (
        "monthly_loss_prob", "first_year_loss_prob", "unrecoverable_prob",
        "payback_within_threshold_prob", "cash_crunch_prob",
    ):
        assert 0.0 <= result[key] <= 1.0
    # 直方图计数守恒（payback 仅统计可回本样本）
    for name in ("steady_profit", "first_year_profit", "payback"):
        hist = result["histograms"][name]
        if hist:
            expected_n = 2000 if name != "payback" else int(round((1 - result["unrecoverable_prob"]) * 2000))
            assert sum(b["count"] for b in hist) == expected_n
            assert sum(b["ratio"] for b in hist) == pytest.approx(1.0, abs=1e-3)
    assert result["histogram"] == result["histograms"]["steady_profit"]
    assert len(result["assumption_summary"] if "assumption_summary" in result else result["assumptions"]) >= 1
    assert any("不代表真实发生概率" in str(a.source.note or "") for a in result["assumptions"])
    assert "模拟概率基于所设输入分布假设" in result["note"]


def test_ac4_loss_probability_monotonic_when_rent_lowered_or_traffic_raised():
    params = make_legacy_params()
    # 用亏损边缘的参数便于观察概率变化：提高租金
    params_high_rent = copy.deepcopy(params)
    params_high_rent.monthly_rent = float(params.monthly_rent) + 14000.0
    calc_high = compute(params_high_rent)
    base = run_monte_carlo(calc_high, None, params_high_rent, n_trials=1500)
    assert base["first_year_loss_prob"] > 0.0
    params_low_rent = copy.deepcopy(params_high_rent)
    params_low_rent.monthly_rent = float(params_high_rent.monthly_rent) - 4000.0
    calc_low = compute(params_low_rent)
    lower = run_monte_carlo(calc_low, None, params_low_rent, n_trials=1500)
    assert lower["first_year_loss_prob"] <= base["first_year_loss_prob"]
    # 提高客流（基准日客流上升）
    params_more = copy.deepcopy(params_high_rent)
    params_more.daily_customers = float(params_high_rent.daily_customers) * 1.25
    calc_more = compute(params_more)
    more = run_monte_carlo(calc_more, None, params_more, n_trials=1500)
    assert more["first_year_loss_prob"] <= base["first_year_loss_prob"]
    # 流动资金越多 → 击穿概率不增
    p0 = copy.deepcopy(params_high_rent)
    p0.working_capital = 0.0
    c0 = compute(p0)
    r0 = run_monte_carlo(c0, None, p0, n_trials=1500)
    p1 = copy.deepcopy(p0)
    p1.working_capital = 200000.0
    c1 = compute(p1)
    r1 = run_monte_carlo(c1, None, p1, n_trials=1500)
    assert r1["cash_crunch_prob"] <= r0["cash_crunch_prob"]
    assert r1["cash_crunch_prob"] == 0.0


def test_loss_making_store_high_loss_probability_and_unrecoverable(mock_est):
    # 商场店未校准示例本身稳态亏损
    result = run_monte_carlo(
        mock_est["calc"], mock_est["est"], mock_est["params"], mock_est["profile"], n_trials=2000
    )
    assert mock_est["calc"].monthly_net_profit < 0
    assert result["first_year_loss_prob"] > 0.95
    assert result["monthly_loss_prob"] > 0.95
    assert result["unrecoverable_prob"] > 0.95
    assert result["payback_within_threshold_prob"] < 0.05
    assert result["profit_p50"] < 0


def test_initial_overrun_toggle_affects_payback(mock_est):
    params = copy.deepcopy(mock_est["params"])
    calc = compute(params, mock_est["profile"], revenue_inputs=mock_est["est"].to_financial_inputs())
    # 用盈利场景（legacy 参数）观察超支系数影响
    legacy = make_legacy_params()
    legacy_calc = compute(legacy)
    with_overrun = run_monte_carlo(legacy_calc, None, legacy, n_trials=1000)
    params_off = copy.deepcopy(legacy)
    params_off.extras = {"monte_carlo": {"initial_overrun": False}}
    off_calc = compute(params_off)
    without = run_monte_carlo(off_calc, None, params_off, n_trials=1000)
    assert without["payback_p50"] < with_overrun["payback_p50"]
    # 关闭超支后回本中位接近确定性静态回本
    assert without["payback_p50"] == pytest.approx(off_calc.payback_months, rel=0.05)


def test_threshold_follows_risk_preference(mock_est):
    legacy = make_legacy_params()
    calc = compute(legacy)
    probs = {}
    for pref in ("conservative", "balanced", "aggressive"):
        prof = UserProfile(risk_preference=pref)
        result = run_monte_carlo(calc, None, legacy, prof, n_trials=1500)
        probs[pref] = (result["threshold_months"], result["payback_within_threshold_prob"])
    assert probs["conservative"][0] == 24.0
    assert probs["balanced"][0] == 36.0
    assert probs["aggressive"][0] == 48.0
    assert probs["conservative"][1] <= probs["balanced"][1] <= probs["aggressive"][1]


def test_channel_and_seasonality_supported(mock_est):
    params = copy.deepcopy(mock_est["params"])
    params.extras["channel_model"] = {
        "enabled": True,
        "delivery_share": 0.30,
        "delivery_aov_multiplier": 1.10,
        "bike_reach_factor": 1.05,
        "delivery_commission_rate": 0.20,
        "packaging_cost_per_order": 1.2,
    }
    est = estimate(mock_est["snapshot"], mock_est["profile"], params)
    calc = compute(params, mock_est["profile"], revenue_inputs=est.to_financial_inputs())
    base = run_monte_carlo(calc, est, params, mock_est["profile"], n_trials=1200)
    # 关闭渠道抽样的原始分布 → 仍能跑通（外卖占比取样改变结果）
    cfg = copy.deepcopy(DEFAULT_MONTE_CARLO_CONFIG)
    cfg["variables"]["delivery_share"] = {"min_delta": 0.0, "max_delta": 0.0}
    fixed_share = run_monte_carlo(
        calc, est, params, mock_est["profile"], n_trials=1200,
        config={"monte_carlo": cfg},
    )
    assert base["n_trials"] == fixed_share["n_trials"] == 1200
    assert base["profit_p50"] != fixed_share["profit_p50"] or base["first_year_loss_prob"] != fixed_share["first_year_loss_prob"]
    # 淡旺季：启用 seasonality 首年结果与未启用不同
    params_season = copy.deepcopy(mock_est["params"])
    params_season.extras["seasonality"] = {"enabled": True, "opening_month": 11}
    calc_season = compute(params_season, mock_est["profile"], revenue_inputs=mock_est["est"].to_financial_inputs())
    season = run_monte_carlo(
        calc_season, mock_est["est"], params_season, mock_est["profile"], n_trials=1200,
        category_key="milk_tea",
    )
    nos_eason = run_monte_carlo(
        calc_season, mock_est["est"], params_season, mock_est["profile"], n_trials=1200,
        category_key="milk_tea", seasonality_curve=[1.0] * 12,
    )
    assert season["seasonality_enabled"] is True
    assert season["opening_month"] == 11
    assert season["first_year_profit_p50"] <= nos_eason["first_year_profit_p50"]


def test_config_overrides_and_n_trials_validation(mock_est):
    calc = mock_est["calc"]
    with pytest.raises(RiaValidationError):
        run_monte_carlo(calc, mock_est["est"], mock_est["params"], n_trials=499)
    with pytest.raises(RiaValidationError):
        run_monte_carlo(calc, mock_est["est"], mock_est["params"], n_trials=10001)
    with pytest.raises(RiaValidationError):
        run_monte_carlo("not-calc", None, None)  # type: ignore[arg-type]
    small = run_monte_carlo(calc, mock_est["est"], mock_est["params"], n_trials=500)
    assert small["n_trials"] == 500
    # 配置覆盖 n_trials / seed / 关闭 enabled_default 仍允许显式调用
    cfg = {"monte_carlo": {"n_trials": 600, "seed": 7, "enabled_default": False}}
    res = run_monte_carlo(calc, mock_est["est"], mock_est["params"], config=cfg)
    assert res["n_trials"] == 600 and res["seed"] == 7
    # 配置自定义分布（无营收/仅 calc：抓 fallback 分支）
    legacy = make_legacy_params()
    legacy_calc = compute(legacy)
    custom = {
        "monte_carlo": {
            "n_trials": 500,
            "seed": 99,
            "variables": {
                "daily_customers": {"low_factor": 0.5, "high_factor": 1.0},
                "average_order_value": {"low_factor": 0.8, "high_factor": 1.0},
                "initial_investment": {"enabled": False},
            },
        }
    }
    res2 = run_monte_carlo(legacy_calc, None, legacy, config=custom)
    assert res2["n_trials"] == 500
    assert res2["first_year_loss_prob"] >= 0.0
    # 无 revenue 且参数日客流为 0 的边界
    zero = copy.deepcopy(legacy)
    zero.daily_customers = 0.0
    zero_calc = compute(zero)
    zr = run_monte_carlo(zero_calc, None, zero, n_trials=500)
    assert zr["first_year_loss_prob"] == 1.0
    assert zr["profit_p50"] < 0


def test_samples_quantile_and_histogram_edge_cases():
    assert sample_quantile([], 0.5) is None
    assert sample_quantile([5.0], 0.9) == 5.0
    assert sample_quantile([1.0, 2.0, 3.0, 4.0], 0.5) == pytest.approx(2.5)
    assert sample_quantile([1.0, 2.0], 0.0) == 1.0
    assert sample_quantile([1.0, 2.0], 1.0) == 2.0
    legacy = make_legacy_params()
    # 所有试验结果相同的极端场景：所有分布取 0 区间（仍能生成单区间直方图）
    cfg = {
        "monte_carlo": {
            "n_trials": 500,
            "variables": {
                "daily_customers": {"low_factor": 1.0, "high_factor": 1.0},
                "average_order_value": {"low_factor": 1.0, "high_factor": 1.0},
                "material_cost_ratio": {"low_delta": 0.0, "high_delta": 0.0, "low_traffic_material_delta": 0.0},
                "initial_investment": {"enabled": False, "low_factor": 1.0, "high_factor": 1.0, "mode_factor": 1.0},
            },
            "histograms": {"bins": 5},
        }
    }
    calc = compute(legacy)
    res = run_monte_carlo(calc, None, legacy, config=cfg)
    assert len(res["histogram"]) == 5
    assert sum(b["count"] for b in res["histogram"]) == 500
    # revenue 代理对象属性缺失时走 fallback 分支
    class DummyRevenue:
        pass

    res2 = run_monte_carlo(calc, DummyRevenue(), legacy, n_trials=500)
    assert res2["n_trials"] == 500


def test_zero_investment_and_ramp_edge_cases():
    legacy = make_legacy_params()
    # 启用爬坡：首年利润低于无爬坡
    p_ramp = copy.deepcopy(legacy)
    p_ramp.ramp_months = 3
    p_ramp.ramp_start_ratio = 0.5
    calc_ramp = compute(p_ramp)
    r_ramp = run_monte_carlo(calc_ramp, None, p_ramp, n_trials=800)
    p_flat = copy.deepcopy(legacy)
    calc_flat = compute(p_flat)
    r_flat = run_monte_carlo(calc_flat, None, p_flat, n_trials=800)
    assert r_ramp["first_year_profit_p50"] < r_flat["first_year_profit_p50"]
    # 初始投入为 0 → 回本期为 0（边界）
    zero_inv = copy.deepcopy(legacy)
    zero_inv.franchise_fee = 0
    zero_inv.rent_deposit = 0
    zero_inv.decoration_cost_per_sqm = 0
    zero_inv.equipment_cost = 0
    zero_inv.initial_material_cost = 0
    zero_inv.other_initial_cost = 0
    zero_inv.working_capital = 0
    zero_inv.monthly_rent = float(legacy.monthly_rent)
    # 去掉押金月数依赖后 initial_total 可能仍含押金 → 显式零租金押金
    zero_inv.deposit_months = 0
    zcalc = compute(zero_inv)
    if zcalc.total_initial_investment == 0:
        zr = run_monte_carlo(zcalc, None, zero_inv, n_trials=500)
        assert zr["payback_p50"] == 0.0
    # params 使用 Mapping 形式（走 from_dict 分支）
    mapping_params = legacy.to_dict()
    calc_m = compute(mapping_params)
    r_map = run_monte_carlo(calc_m, None, mapping_params, n_trials=500)
    assert r_map["n_trials"] == 500
    # 阈值表兜底配置（config 无 risks 时 default 36）
    r_fallback = run_monte_carlo(calc_flat, None, p_flat, UserProfile(risk_preference="aggressive"), n_trials=500, config={})
    assert r_fallback["threshold_months"] == 36.0


def test_montecarlo_helper_branches_and_mapping_inputs():
    from ria.calc import montecarlo as mc_mod
    from ria.contracts import CalcResult

    assert mc_mod._as_float(True) is None
    assert mc_mod._as_float("bad") is None
    assert mc_mod._as_float("2.5") == 2.5
    assert mc_mod._as_float(object()) is None
    assert mc_mod._as_bool(1) is True
    assert mc_mod._as_bool("yes") is True
    assert mc_mod._as_bool(None) is False
    # _histogram 空输入
    assert mc_mod._histogram([], 5) == []
    # 分位数单元素/空
    assert mc_mod._percentile([5.0], 0.5) == 5.0
    assert mc_mod._percentile([], 0.5) is None
    # 阈值表直接读取与缺失
    assert mc_mod.cfg_threshold_table({"risks": {"payback_threshold_months": {"default": 30}}})["default"] == 30.0
    assert mc_mod.cfg_threshold_table({})["default"] == 36.0
    assert mc_mod.cfg_threshold_table(None)["default"] == 36.0  # type: ignore[arg-type]
    # _resolve_config(None) 读取默认 profile_rules
    merged = mc_mod._resolve_config(None)
    assert merged["n_trials"] == 2000
    # calc 传入 Mapping（to_dict）→ 自动 from_dict
    legacy = make_legacy_params()
    calc = compute(legacy)
    res = run_monte_carlo(calc.to_dict(), None, legacy, n_trials=500)
    assert res["n_trials"] == 500
    # params 与 calc.params_snapshot 都为空的退化路径
    empty_calc = CalcResult(
        total_initial_investment=1000.0,
        monthly_revenue=1000.0,
        fixed_monthly_costs=500.0,
        monthly_total_cost=800.0,
        params_snapshot={},
    )
    res_empty = run_monte_carlo(empty_calc, None, None, n_trials=500)
    assert res_empty["n_trials"] == 500
    # calc.params_snapshot 回退解析
    res_snap = run_monte_carlo(calc, None, None, n_trials=500)
    assert res_snap["n_trials"] == 500
    # 配置中字符串数值/非法值（类型与非法容错）
    cfg = {"monte_carlo": {"n_trials": "600", "seed": [1], "n_trials_min": "500", "n_trials_max": "10000"}}
    res_cfg = run_monte_carlo(calc, None, legacy, config=cfg)
    assert res_cfg["n_trials"] == 600 and res_cfg["seed"] == 20270102


def test_montecarlo_edge_days_invalid_season_and_opening_month():
    legacy = make_legacy_params()
    calc = compute(legacy)
    # 天数非正 → 回退 30 天
    p0 = copy.deepcopy(legacy)
    p0.operating_days_per_month = 0.0
    res = run_monte_carlo(calc, None, p0, n_trials=500)
    assert res["n_trials"] == 500
    # 非法 seasonality_curve 长度 → 忽略季节（不报错）
    res2 = run_monte_carlo(
        calc, None, legacy, n_trials=500, seasonality_curve=[1.0] * 11, opening_month=13
    )
    assert res2["seasonality_enabled"] is False and res2["opening_month"] == 1
    # 非法 opening_month 字符串
    res3 = run_monte_carlo(calc, None, legacy, n_trials=500, opening_month="bad")
    assert res3["opening_month"] == 1


def test_montecarlo_bool_and_string_seasonality_extras():
    legacy = make_legacy_params()
    calc = compute(legacy)
    for enabled_value in (1, "yes", None):
        p = copy.deepcopy(legacy)
        p.extras = {"seasonality": {"enabled": enabled_value, "opening_month": 4}}
        res = run_monte_carlo(calc, None, p, n_trials=500, category_key="milk_tea")
        assert res["n_trials"] == 500
        assert res["seasonality_enabled"] is True  # opening_month 存在视为启用
    # 仅有 enabled=None（且无 opening_month/curve）→ 未启用
    p_off = copy.deepcopy(legacy)
    p_off.extras = {"seasonality": {"enabled": None}}
    res_off = run_monte_carlo(calc, None, p_off, n_trials=500)
    assert res_off["seasonality_enabled"] is False


def test_montecarlo_payback_within_ramp_branch():
    legacy = make_legacy_params()
    # 极低成本 + 高利润 + 1 个月 ramp=1.0 → 回本在 ramp 期内完成
    p = copy.deepcopy(legacy)
    p.ramp_months = 1
    p.ramp_start_ratio = 1.0
    p.franchise_fee = 0.0
    p.rent_deposit = 0.0
    p.deposit_months = 0
    p.decoration_cost_per_sqm = 0.0
    p.equipment_cost = 0.0
    p.initial_material_cost = 0.0
    p.other_initial_cost = 0.0
    p.working_capital = 0.0
    calc = compute(p)
    res = run_monte_carlo(calc, None, p, n_trials=500)
    assert res["payback_p50"] == 0.0  # 初始投入为 0 → 回本 0 月
    # 非零但很小的初始投入：首月即可回本（命中 ramp 循环中的 break 分支）
    p.other_initial_cost = 100.0
    calc2 = compute(p)
    res2 = run_monte_carlo(calc2, None, p, n_trials=500)
    assert res2["payback_p50"] is not None and res2["payback_p50"] < 1.0
