"""P2-3 四维利润偏差归因、经验贝叶斯自校准与实绩转真实参考店单测（P2-AC-6）。"""
from __future__ import annotations

import copy

import pytest

from ria.calc.defaults import make_legacy_params
from ria.calc.engine import compute
from ria.contracts import (
    CalcResult,
    CostParams,
    PlanVersion,
    ReferenceStore,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    UserProfile,
)
from ria.location import MockLocationProvider
from ria.revenue import estimate
from ria.revenue.calibration_feedback import (
    DEFAULT_FEEDBACK_CONFIG,
    actual_to_reference_store,
    attribute_profit_variance,
    compute_empirical_calibration,
    load_feedback_config,
)
from tests.fixtures.samples import (
    sample_calc_result,
    sample_revenue_estimate,
    sample_snapshot_community,
    sample_user_profile,
)

MONTH = "202609"


def _actual(**overrides):
    values = dict(
        month="202610",
        operating_days=30.0,
        actual_daily_customers=180.0,
        actual_aov=19.0,
        actual_monthly_revenue=102600.0,
        actual_fixed_cost=34000.0,
        actual_monthly_total_cost=70000.0,
        actual_monthly_net_profit=32600.0,
    )
    values.update(overrides)
    return values


def test_attribution_identity_closed_four_dimensions():
    calc = sample_calc_result()
    rev = sample_revenue_estimate()
    res = attribute_profit_variance(calc, rev, _actual())
    assert res["closed"] is True
    assert abs(res["identity_residual"]) < 0.01
    components_sum = (
        res["delta_customers"]
        + res["delta_aov"]
        + res["delta_variable_cost_rate"]
        + res["delta_fixed_cost"]
        + res["delta_revenue_structure"]
        + res["delta_consistency"]
    )
    assert components_sum == pytest.approx(res["actual_profit"] - res["predicted_profit"], abs=0.01)
    assert res["profit_error"] == pytest.approx(32600.0 - 17150.0, abs=0.01)
    # 预测 150 人/18 元/30 天/月营收 81000，实绩 180/19/30 → 客流与客单均为正贡献
    assert res["delta_customers"] > 0
    assert res["delta_aov"] > 0
    assert res["bias_direction"] == "under_predicted"
    assert res["within_predicted_interval"] is True or res["within_predicted_interval"] is False
    assert res["dominant_factor"] in {"customers", "aov", "variable_cost_rate", "fixed_cost"}
    assert "利润偏差" in res["diagnosis"]


def test_attribution_without_actual_fixed_cost_uses_predicted_fixed():
    calc = sample_calc_result()
    rev = sample_revenue_estimate()
    res = attribute_profit_variance(calc, rev, _actual(actual_fixed_cost=None))
    assert res["delta_fixed_cost"] == pytest.approx(0.0, abs=1e-9)
    assert res["actual"]["fixed_cost_provided"] is False
    assert res["closed"] is True


def test_attribution_revenue_structure_and_consistency_terms():
    calc = sample_calc_result()
    rev = sample_revenue_estimate()
    # 实绩营收高于 Q*AOV*天数（双渠道/满减差额）且实绩净利与营收-成本不一致
    actual = _actual(
        actual_monthly_revenue=110000.0,
        actual_monthly_total_cost=70000.0,
        actual_monthly_net_profit=38000.0,
    )
    res = attribute_profit_variance(calc, rev, actual)
    assert res["delta_revenue_structure"] != pytest.approx(0.0)
    assert res["delta_consistency"] != pytest.approx(0.0)
    assert res["closed"] is True
    assert abs(res["identity_residual"]) < 1e-6


def test_attribution_bias_aligned_over_predicted_and_within_interval():
    calc = sample_calc_result()
    rev = sample_revenue_estimate()
    actual = _actual(
        actual_daily_customers=150.0,
        actual_aov=18.0,
        actual_monthly_revenue=81000.0,
        actual_fixed_cost=29000.0,
        actual_monthly_total_cost=63850.0,
        actual_monthly_net_profit=17150.0,
    )
    aligned = attribute_profit_variance(calc, rev, actual)
    assert aligned["bias_direction"] == "aligned"
    assert abs(aligned["profit_error"]) < 1e-6
    assert aligned["within_predicted_interval"] is True
    # 实绩远低于预测区间 → over_predicted（模型高估）
    low = _actual(
        actual_daily_customers=80.0,
        actual_aov=15.0,
        actual_monthly_revenue=36000.0,
        actual_fixed_cost=30000.0,
        actual_monthly_total_cost=60000.0,
        actual_monthly_net_profit=-24000.0,
    )
    over = attribute_profit_variance(calc, rev, low)
    assert over["bias_direction"] == "over_predicted"
    assert over["within_predicted_interval"] is False
    assert over["profit_error"] < 0


def test_attribution_dominant_variable_cost_and_fixed_cost_labels():
    calc = sample_calc_result()
    rev = sample_revenue_estimate()
    # 营收/客流不变，但变动成本率暴涨 → 主因变动成本率
    high_cost = _actual(
        actual_daily_customers=150.0,
        actual_aov=18.0,
        actual_monthly_revenue=81000.0,
        actual_fixed_cost=29000.0,
        actual_monthly_total_cost=80000.0,
        actual_monthly_net_profit=1000.0,
    )
    res = attribute_profit_variance(calc, rev, high_cost)
    assert res["dominant_factor"] == "variable_cost_rate"
    assert res["delta_variable_cost_rate"] < 0
    assert res["closed"] is True
    # 固定成本暴涨 → 主因固定成本
    high_fixed = _actual(
        actual_daily_customers=150.0,
        actual_aov=18.0,
        actual_monthly_revenue=81000.0,
        actual_fixed_cost=45000.0,
        actual_monthly_total_cost=80000.0,
        actual_monthly_net_profit=1000.0,
    )
    res2 = attribute_profit_variance(calc, rev, high_fixed)
    assert res2["dominant_factor"] == "fixed_cost"
    assert res2["delta_fixed_cost"] < 0
    assert "固定成本" in res2["diagnosis"]


def test_attribution_zero_profit_and_no_revenue_derivation():
    # 无 revenue 对象，从 calc.params_snapshot 推导 Q0/P0；预测净利为 0 → aligned 分支
    calc = CalcResult(
        monthly_revenue=54000.0,
        monthly_total_cost=54000.0,
        monthly_net_profit=0.0,
        fixed_monthly_costs=20000.0,
        params_snapshot={
            "daily_customers": 100.0,
            "average_order_value": 18.0,
            "operating_days_per_month": 30.0,
        },
    )
    actual = _actual(
        actual_daily_customers=100.0,
        actual_aov=18.0,
        actual_monthly_revenue=54000.0,
        actual_fixed_cost=20000.0,
        actual_monthly_total_cost=54000.0,
        actual_monthly_net_profit=0.0,
    )
    res = attribute_profit_variance(calc, None, actual)
    assert res["bias_direction"] == "aligned"
    assert res["profit_error"] == pytest.approx(0.0)
    assert res["predicted"]["daily_customers"] == pytest.approx(100.0)
    # 成本全 0 且 revenue>0 的兜底分支
    calc2 = CalcResult(
        monthly_revenue=54000.0,
        monthly_total_cost=0.0,
        monthly_net_profit=54000.0,
        fixed_monthly_costs=0.0,
        params_snapshot={"daily_customers": 100.0, "average_order_value": 18.0, "material_cost_ratio": 0.3},
    )
    res2 = attribute_profit_variance(calc2, None, actual)
    assert res2["closed"] is True
    # 预测 revenue=0 但 Q/P 有值 → 反推 revenue
    calc3 = CalcResult(
        monthly_revenue=0.0,
        monthly_total_cost=0.0,
        monthly_net_profit=0.0,
        fixed_monthly_costs=0.0,
        params_snapshot={"daily_customers": 100.0, "average_order_value": 18.0, "operating_days_per_month": 30.0},
    )
    res3 = attribute_profit_variance(calc3, None, actual)
    assert res3["closed"] is True


def test_attribution_validation_errors():
    calc = sample_calc_result()
    rev = sample_revenue_estimate()
    with pytest.raises(RiaValidationError):
        attribute_profit_variance(calc, rev, "bad")  # type: ignore[arg-type]
    with pytest.raises(RiaValidationError):
        attribute_profit_variance("bad", rev, _actual())  # type: ignore[arg-type]
    bad = _actual()
    bad.pop("actual_aov")
    with pytest.raises(RiaValidationError) as exc:
        attribute_profit_variance(calc, rev, bad)
    assert "actual_aov" in str(exc.value)
    for override in (
        {"actual_daily_customers": -1},
        {"actual_aov": "bad"},
        {"actual_monthly_revenue": None},
        {"operating_days": 0},
        {"actual_delivery_share": 1.5},
        {"actual_fixed_cost": -5},
        {"actual_material_cost": "x"},
        {"actual_monthly_net_profit": float("nan")},
    ):
        with pytest.raises(RiaValidationError):
            attribute_profit_variance(calc, rev, _actual(**override))


def test_empirical_calibration_empty_and_invalid_records():
    cfg = load_feedback_config()
    assert cfg["shrinkage_k"] == 6.0
    assert cfg["clamp_min"] == 0.60 and cfg["clamp_max"] == 1.50
    assert DEFAULT_FEEDBACK_CONFIG["min_records_for_suggestion"] == 3
    res = compute_empirical_calibration([], category_key="milk_tea")
    assert res["n"] == 0 and res["suggested_factor"] == 1.0 and res["effective_factor"] == 1.0
    assert res["applied"] is False and res["requires_user_confirmation"] is True
    assert res["source"].kind == "user"
    assert "未生效" in res["note"]
    # 直接传 mapping 单条 / 非法记录被跳过
    res2 = compute_empirical_calibration(
        {"ratio": 1.2}, category_key="milk_tea"
    )
    assert res2["n"] == 1
    res3 = compute_empirical_calibration(
        ["bad", {"ratio": -1}, {"predicted_monthly_revenue": 0, "actual_monthly_revenue": 100}, {"ratio": 1.1}],
        category_key="milk_tea",
    )
    assert res3["n"] == 1 and res3["skipped"] == 3
    # 显式 confirmed=True 但样本不足门槛 → 不生效
    res4 = compute_empirical_calibration([1.1], confirmed=True, min_records_for_suggestion=3) if False else compute_empirical_calibration([1.1], confirmed=True)
    assert res4["applied"] is False and res4["effective_factor"] == 1.0


def test_empirical_calibration_shrinkage_small_vs_large_sample_and_confirmation():
    small = compute_empirical_calibration([{"ratio": 1.2}], category_key="milk_tea")
    large = compute_empirical_calibration([{"ratio": 1.2}] * 12, category_key="milk_tea")
    assert small["suggested_factor"] == pytest.approx((1 / 7) * 1.2 + (6 / 7), abs=1e-6)
    assert large["suggested_factor"] == pytest.approx((12 / 18) * 1.2 + (6 / 18), abs=1e-6)
    assert abs(small["suggested_factor"] - 1.0) < abs(large["suggested_factor"] - 1.0)
    assert small["applied"] is False and small["effective_factor"] == 1.0
    assert small["sufficient_for_suggestion"] is False
    assert large["sufficient_for_suggestion"] is True
    # 未确认：大样本也不生效
    assert large["applied"] is False and large["effective_factor"] == 1.0
    confirmed = compute_empirical_calibration(
        [{"ratio": 1.2}] * 12, category_key="milk_tea", confirmed=True
    )
    assert confirmed["applied"] is True
    assert confirmed["effective_factor"] == pytest.approx(confirmed["suggested_factor"])
    assert confirmed["persisted"] is False and confirmed["source"].kind == "user"
    assert "显式确认" in confirmed["note"]
    # 3 条门槛刚好满足
    three = compute_empirical_calibration([{"ratio": 1.1}] * 3, confirmed=True)
    assert three["sufficient_for_suggestion"] is True and three["applied"] is True


def test_empirical_calibration_clamps_and_ratio_input_forms():
    high = compute_empirical_calibration([{"ratio": 5.0}] * 12)
    assert high["suggested_factor"] == pytest.approx(1.50)
    assert high["clamped"] is True
    low = compute_empirical_calibration([{"ratio": 0.1}] * 12)
    assert low["suggested_factor"] == pytest.approx(0.60)
    assert low["clamped"] is True
    assert low["n"] == 12
    # 多种输入形式
    forms = [
        {"predicted_monthly_revenue": 100.0, "actual_monthly_revenue": 110.0},
        {"predicted_revenue": 100.0, "actual_revenue": 110.0},
        {"predicted": {"monthly_revenue": 100.0}, "actual": {"monthly_revenue": 110.0}},
        {"predicted": 100.0, "actual": 110.0},
        (100.0, 110.0),
        1.1,
    ]
    res = compute_empirical_calibration(forms)
    assert res["n"] == len(forms)
    assert all(r == pytest.approx(1.1) for r in res["ratios"])
    assert res["median_ratio"] == pytest.approx(1.1)
    assert res["std_ratio"] == pytest.approx(0.0, abs=1e-9)
    assert res["mean_ratio"] == pytest.approx(1.1)
    assert res["source"].kind == "user"
    # 配置覆盖
    custom = compute_empirical_calibration(
        [{"ratio": 1.5}] * 4,
        config={"shrinkage_k": 0, "clamp_min": 0.5, "clamp_max": 2.0, "min_records_for_suggestion": 2},
        confirmed=True,
    )
    assert custom["suggested_factor"] == pytest.approx(1.5)
    assert custom["applied"] is True
    assert load_feedback_config({"calibration_feedback": {"shrinkage_k": "bad"}})["shrinkage_k"] == 6.0


def _version_with_community(snapshot=None):
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    comm = next(s for s in sites if s.type == "community")
    snap = snapshot or provider.fetch_snapshot(comm, MONTH)
    profile = UserProfile(
        budget=300000.0, city="成都", business_district="建设路", category="奶茶",
        brand="示例奶茶", store_type="community",
    )
    params = copy.deepcopy(make_legacy_params())
    params.monthly_rent = 10000.0
    calc = compute(params)
    version = PlanVersion(
        version_id="ver-act", plan_id="plan-act", version_no=1, label="已开业社区店",
        profile=profile, site=snap.site, snapshot=snap, params=params, calc=calc,
    )
    return version, snap


def test_actual_to_reference_store_and_estimate_priority():
    version, snap = _version_with_community()
    actuals = [
        {"month": "202608", "actual_daily_customers": 100.0, "actual_aov": 17.0, "actual_monthly_revenue": 51000.0},
        {"month": "202609", "actual_daily_customers": 120.0, "actual_aov": 18.0, "actual_monthly_revenue": 64800.0},
        {"month": "202610", "actual_daily_customers": 130.0, "actual_aov": 19.0, "actual_monthly_revenue": 74100.0},
        {"month": "202611", "actual_daily_customers": 140.0, "actual_aov": 20.0, "actual_monthly_revenue": 84000.0},
    ]
    ref = actual_to_reference_store(version, actuals, months=3)
    assert isinstance(ref, ReferenceStore)
    assert ref.daily_customers == pytest.approx((120 + 130 + 140) / 3, abs=0.01)
    assert ref.average_order_value == pytest.approx((18 + 19 + 20) / 3, abs=0.01)
    assert ref.monthly_revenue == pytest.approx((64800 + 74100 + 84000) / 3, abs=0.1)
    assert ref.traffic_index == pytest.approx(snap.daily_traffic_index if hasattr(snap, "daily_traffic_index") else float(
        __import__("ria.contracts", fromlist=["snapshot_traffic_index"]).snapshot_traffic_index(snap)
    ), abs=0.01)
    assert ref.monthly_rent == pytest.approx(10000.0)
    assert "投后实绩参考店" in ref.store_name
    assert ref.source is not None and ref.source.kind == "user"
    # 可直接传入 estimate 走 reference_store 最高优先级
    prof = version.profile
    est = estimate(snap, prof, version.params, reference_store=ref)
    assert est.calibration == "reference_store"
    assert "参考店校准" in est.calibration_note
    # 默认窗口 3；也可用单条 mapping 与 months=1
    ref2 = actual_to_reference_store(version, actuals[-1], months=1)
    assert ref2.daily_customers == pytest.approx(140.0)
    assert ref2.month == "202611"
    # 传版本字典也可
    ref3 = actual_to_reference_store(version.to_dict(), actuals[:1], months=1)
    assert ref3.daily_customers == pytest.approx(100.0)


def test_actual_to_reference_store_errors_and_rent_fallback():
    version, snap = _version_with_community()
    actual = {"month": "202610", "actual_daily_customers": 100.0, "actual_aov": 18.0, "actual_monthly_revenue": 54000.0}
    with pytest.raises(RiaValidationError):
        actual_to_reference_store(version, [])
    with pytest.raises(RiaValidationError):
        actual_to_reference_store("bad", [actual])  # type: ignore[arg-type]
    with pytest.raises(RiaValidationError):
        actual_to_reference_store(version, [actual], months=0)
    with pytest.raises(RiaValidationError):
        actual_to_reference_store(version, [{"month": "202610", "actual_daily_customers": 10}])
    with pytest.raises(RiaValidationError):
        actual_to_reference_store(version, [{**actual, "actual_daily_customers": -1}])
    with pytest.raises(RiaValidationError):
        actual_to_reference_store(version, [{**actual, "actual_daily_customers": 0}])
    # 缺 snapshot
    v_no_snap = PlanVersion(version_id="v2", plan_id="p", version_no=1, profile=version.profile, calc=version.calc)
    with pytest.raises(RiaValidationError):
        actual_to_reference_store(v_no_snap, [actual])
    # 快照缺指数
    no_index_snap = SiteSnapshot(
        site=SiteSpec(id="no-index", name="无指数点", type="community", is_mock=True),
        is_mock=True,
    )
    v_no_index = PlanVersion(
        version_id="v3", plan_id="p", version_no=1, profile=version.profile,
        snapshot=no_index_snap, calc=version.calc,
    )
    with pytest.raises(RiaValidationError) as exc:
        actual_to_reference_store(v_no_index, [actual])
    assert "指数" in str(exc.value)
    # params.monthly_rent 为 0 时从 calc.monthly_item("rent") 取
    p = copy.deepcopy(version.params)
    p.monthly_rent = 0.0
    v_rent = PlanVersion(
        version_id="v4", plan_id="p", version_no=1, profile=version.profile,
        snapshot=snap, params=p, calc=version.calc,
    )
    ref = actual_to_reference_store(v_rent, [actual], months=1)
    assert ref.monthly_rent == pytest.approx(10000.0)


def test_flows_actuals_review_for_integration():
    from ria.ui import flows

    version, snap = _version_with_community()
    calc = version.calc
    est = estimate(snap, version.profile, version.params)
    version.revenue = est
    actual = _actual(
        month="202610",
        actual_daily_customers=float(est.daily_customers.base),
        actual_aov=float(est.average_order_value.base),
        actual_monthly_revenue=float(calc.monthly_revenue) * 1.05,
        actual_fixed_cost=float(calc.fixed_monthly_costs),
        actual_monthly_total_cost=float(calc.monthly_total_cost) + 0.05 * float(calc.monthly_revenue),
        actual_monthly_net_profit=float(calc.monthly_net_profit) + 0.05 * float(calc.monthly_revenue),
    )
    review = flows.actuals_review_for(version, [actual])
    assert review["latest"]["closed"] is True
    assert review["empirical"]["n"] == 1
    assert review["reference_store"] is not None
    empty = flows.actuals_review_for(version, [])
    assert empty["latest"] is None
    # 无实绩/实绩为空映射
    assert flows.actuals_review_for(version, [{}])["latest"] is None
    # 包装接口
    assert flows.empirical_calibration_for([{"ratio": 1.1}])["n"] == 1


def test_feedback_config_edge_cases_and_invalid_inputs(tmp_path):
    # 直接传配置段 / 空配置读取文件 / 非法文件
    cfg = load_feedback_config({"shrinkage_k": 3})
    assert cfg["shrinkage_k"] == 3.0
    assert load_feedback_config({})["shrinkage_k"] == 6.0
    bad = tmp_path / "bad.yaml"
    bad.write_text("- not-mapping\n", encoding="utf-8")
    assert load_feedback_config(path=bad)["clamp_min"] == 0.60
    bad.write_text("a: [\n", encoding="utf-8")
    assert load_feedback_config(path=bad)["clamp_max"] == 1.50
    empty = tmp_path / "empty.yaml"
    empty.write_text("", encoding="utf-8")
    assert load_feedback_config(path=empty)["shrinkage_k"] == 6.0
    # k < 0 夹到 0；clamp 反向也 clamp
    res = compute_empirical_calibration(
        [{"ratio": 1.2}] * 3,
        config={"shrinkage_k": -2, "clamp_min": 2.0, "clamp_max": 0.5, "min_records_for_suggestion": 3},
    )
    assert res["shrinkage_k"] == 0.0
    assert 0.5 <= res["suggested_factor"] <= 2.0
    # records 为 None / 非迭代对象
    assert compute_empirical_calibration(None)["n"] == 0  # type: ignore[arg-type]
    assert compute_empirical_calibration(123)["n"] == 1  # type: ignore[arg-type]
    # 非法版本 / 非法实绩序列
    version, _ = _version_with_community()
    with pytest.raises(RiaValidationError):
        actual_to_reference_store({"bad": object()}, [{"actual_daily_customers": 1}])
    with pytest.raises(RiaValidationError):
        actual_to_reference_store(version, 123)  # type: ignore[arg-type]
    with pytest.raises(RiaValidationError):
        actual_to_reference_store(version, None)  # type: ignore[arg-type]


def test_attribution_derivation_branches_and_mapping_inputs():
    # calc/revenue 为 mapping；d0 缺失默认 30；Q0/P0 缺一由营收反推；r0=0 分支；含范围对象
    calc_dict = {
        "total_initial_investment": 100000.0, "monthly_revenue": 54000.0,
        "monthly_total_cost": 40000.0, "monthly_net_profit": 14000.0,
        "fixed_monthly_costs": 20000.0,
        "params_snapshot": {"average_order_value": 18.0},
    }
    rev_dict = {
        "daily_customers": {"low": 90, "base": 100, "high": 120},
        "average_order_value": {"low": 16, "base": 18, "high": 20},
        "monthly_revenue": {"low": 48000, "base": 54000, "high": 65000},
    }
    actual = _actual(
        actual_daily_customers=100.0, actual_aov=18.0,
        actual_monthly_revenue=54000.0, actual_fixed_cost=20000.0,
        actual_monthly_total_cost=40000.0, actual_monthly_net_profit=14000.0,
    )
    res = attribute_profit_variance(calc_dict, rev_dict, actual)
    assert res["closed"] is True
    # only q0 present -> derive p0
    calc_q = CalcResult(
        monthly_revenue=54000.0, monthly_total_cost=40000.0, monthly_net_profit=14000.0,
        fixed_monthly_costs=20000.0,
        params_snapshot={"daily_customers": 100.0, "operating_days_per_month": 30.0},
    )
    res_q = attribute_profit_variance(calc_q, None, actual)
    assert res_q["predicted"]["average_order_value"] == pytest.approx(18.0)
    # monthly_revenue_range 范围回退
    calc_range = CalcResult(
        monthly_revenue=54000.0, monthly_total_cost=40000.0, monthly_net_profit=14000.0,
        fixed_monthly_costs=20000.0,
        params_snapshot={"daily_customers": 100.0, "average_order_value": 18.0},
        monthly_revenue_range=__import__("ria.contracts", fromlist=["RangeValue"]).RangeValue(45000, 54000, 65000, "元/月"),
    )
    res_r = attribute_profit_variance(calc_range, None, actual)
    assert res_r["predicted_revenue_interval"]["low"] == 45000.0
    assert res_r["within_predicted_interval"] is True
    # 零预测营收、零实绩营收
    calc_zero = CalcResult(monthly_revenue=0.0, monthly_total_cost=0.0, monthly_net_profit=0.0, fixed_monthly_costs=0.0)
    actual_zero = _actual(
        actual_daily_customers=0.0, actual_aov=0.0, actual_monthly_revenue=0.0,
        actual_fixed_cost=0.0, actual_monthly_total_cost=0.0, actual_monthly_net_profit=0.0,
    )
    res_zero = attribute_profit_variance(calc_zero, None, actual_zero)
    assert res_zero["closed"] is True
    assert res_zero["revenue_mape"] is None
    # 非法 revenue mapping 回退处理
    res_bad_rev = attribute_profit_variance(calc_q, {"bad": object()}, actual)
    assert res_bad_rev["closed"] is True
    # 空 container 嵌套与非正 tuple 比值
    assert compute_empirical_calibration([(0, 100), (100, 0), {"predicted": None, "actual": "bad"}])["n"] == 0
    # 嵌套 numeric container 支持
    res_nested = compute_empirical_calibration([{"predicted": 100.0, "actual": 120.0}])
    assert res_nested["n"] == 1 and res_nested["median_ratio"] == pytest.approx(1.2)


def test_actual_to_reference_store_calc_rent_fallback_and_profile_city():
    version, snap = _version_with_community()
    actual = {"month": "202610", "actual_daily_customers": 100.0, "actual_aov": 18.0, "actual_monthly_revenue": 54000.0}
    calc = compute(make_legacy_params())
    calc.params_snapshot = {}
    # params=None 时从 calc monthly_item("rent") 取租金
    v = PlanVersion(
        version_id="v5", plan_id="p", version_no=1, profile=version.profile,
        site=snap.site, snapshot=snap, params=None, calc=calc,
    )
    ref = actual_to_reference_store(v, actual, months=1)
    assert ref.monthly_rent is not None and ref.monthly_rent > 0
    # 快照 site.city 为空时从 profile.city 取
    snap_nocity = copy.deepcopy(snap)
    snap_nocity.site.city = None
    v2 = PlanVersion(
        version_id="v6", plan_id="p", version_no=1, profile=version.profile,
        site=snap_nocity.site, snapshot=snap_nocity, params=version.params, calc=version.calc,
    )
    ref2 = actual_to_reference_store(v2, actual, months=1)
    assert ref2.city == version.profile.city
