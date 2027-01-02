"""P1-1 双渠道成本精准联动单测（P1-AC-1）。

验收口径：
- 开启 channel_model（外卖占比 40%、外卖佣金 20%、包材 1.5 元/单）：
  ① 平台佣金精确等于 delivery_revenue × 0.20（不乘堂食营收）；
  ② 包材成本精确等于 monthly_packaging + delivery_orders × 1.5；
  ③ 未开启时与旧基线数值偏差 = 0。
"""
from __future__ import annotations

import copy

import pytest

from ria.calc import compute
from ria.calc.defaults import make_legacy_params
from ria.calc.engine import _channel_cost_context
from ria.calc.validation import coerce_params
from ria.contracts import CostParams, UserProfile
from ria.revenue import estimate
from ria.location import MockLocationProvider
from ria.scenarios import build_plan_draft


def test_ac1_channel_commission_and_packaging_exact():
    params = copy.deepcopy(make_legacy_params())
    # 旧基线：月营收 81000，客单价 20（legacy 默认？由 make_legacy_params 决定，直接读取）
    revenue = params.daily_customers * params.average_order_value * params.operating_days_per_month
    params.monthly_packaging = 500.0
    params.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.40,
            "delivery_aov_multiplier": 1.0,
            "bike_reach_factor": 1.0,
            "delivery_commission_rate": 0.20,
            "packaging_cost_per_order": 1.5,
        }
    }
    calc = compute(params)
    delivery_revenue = revenue * 0.40
    delivery_orders = (revenue / params.average_order_value) * 0.40
    commission_item = calc.monthly_item("platform_commission")
    packaging_item = calc.monthly_item("monthly_packaging")
    assert commission_item is not None
    assert commission_item.amount == pytest.approx(delivery_revenue * 0.20, abs=1e-6)
    # 不乘堂食营收：若按全额营收计提会是 delivery_revenue * 0.2 / 0.4 = 2.5 倍
    assert commission_item.amount != pytest.approx(revenue * 0.20, abs=1e-6)
    assert packaging_item is not None
    assert packaging_item.amount == pytest.approx(500.0 + delivery_orders * 1.5, abs=1e-6)
    assert "仅外卖渠道" in commission_item.note
    assert "外卖" in packaging_item.note
    # 月总成本 = 明细合计（含双渠道佣金与包材）
    detail_sum = sum(item.amount for item in calc.monthly_cost_items)
    assert calc.monthly_total_cost == pytest.approx(detail_sum, abs=1e-6)
    # 双渠道来源写入 sources
    assert any("双渠道成本口径" in (s.label or "") for s in calc.sources)


def test_ac1_channel_disabled_is_byte_for_byte_legacy():
    legacy = copy.deepcopy(make_legacy_params())
    base = compute(legacy)
    for payload in (
        None,
        {},
        {"enabled": False},
        {"enabled": "false", "delivery_share": 0.4, "delivery_commission_rate": 0.2},
    ):
        params = copy.deepcopy(make_legacy_params())
        if payload is not None:
            params.extras = {"channel_model": payload}
        calc = compute(params)
        assert calc.monthly_revenue == base.monthly_revenue
        assert calc.monthly_total_cost == base.monthly_total_cost
        assert calc.monthly_net_profit == base.monthly_net_profit
        assert calc.payback_months == base.payback_months
        assert calc.break_even_daily_customers == base.break_even_daily_customers
        assert [i.amount for i in calc.monthly_cost_items] == [
            i.amount for i in base.monthly_cost_items
        ]
        assert calc.fixed_monthly_costs == base.fixed_monthly_costs


def test_channel_with_aov_multiplier_and_bike_factor_scales():
    params = copy.deepcopy(make_legacy_params())
    params.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.50,
            "delivery_aov_multiplier": 1.10,
            "bike_reach_factor": 1.05,
            "delivery_commission_rate": 0.18,
            "packaging_cost_per_order": 2.0,
        }
    }
    calc = compute(params)
    avg = float(params.average_order_value)
    rev = calc.monthly_revenue
    share = 0.5
    mult = 1.10
    bike = 1.05
    denom = (1 - share) + share * bike * mult
    delivery_revenue = rev * (share * bike * mult / denom)
    delivery_orders = (rev / (avg * denom)) * share * bike
    assert calc.monthly_item("platform_commission").amount == pytest.approx(
        delivery_revenue * 0.18, abs=1e-6
    )
    assert calc.monthly_item("monthly_packaging").amount == pytest.approx(
        delivery_orders * 2.0, abs=1e-6
    )


def test_channel_commission_rate_fallback_to_params_rate():
    params = copy.deepcopy(make_legacy_params())
    params.platform_commission_rate = 0.15
    params.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.30,
            "delivery_aov_multiplier": 1.0,
            "packaging_cost_per_order": 0.0,
        }
    }
    calc = compute(params)
    delivery_revenue = calc.monthly_revenue * 0.30
    assert calc.monthly_item("platform_commission").amount == pytest.approx(
        delivery_revenue * 0.15, abs=1e-6
    )


def test_channel_zero_share_commission_zero_and_packaging_base():
    params = copy.deepcopy(make_legacy_params())
    params.monthly_packaging = 800.0
    params.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.0,
            "delivery_aov_multiplier": 1.2,
            "delivery_commission_rate": 0.25,
            "packaging_cost_per_order": 3.0,
        }
    }
    calc = compute(params)
    assert calc.monthly_item("platform_commission") is None
    pkg = calc.monthly_item("monthly_packaging")
    assert pkg is not None and pkg.amount == pytest.approx(800.0)
    assert any("双渠道成本口径" in (s.label or "") for s in calc.sources)


def test_channel_context_invalid_values_direct():
    params = coerce_params(make_legacy_params())[0]
    params.extras = {
        "channel_model": {
            "enabled": "yes",
            "delivery_share": "bad",
            "delivery_aov_multiplier": -1,
            "bike_reach_factor": None,
            "delivery_commission_rate": "oops",
            "packaging_cost_per_order": "bad",
        }
    }
    ctx = _channel_cost_context(params, 100000.0, 20.0)
    assert ctx is not None
    assert ctx["delivery_share"] == 0.0
    assert ctx["delivery_aov_multiplier"] == 0.05  # 最小 0.05
    assert ctx["bike_reach_factor"] == 1.0
    assert ctx["delivery_commission_rate"] == pytest.approx(float(params.platform_commission_rate))
    assert ctx["packaging_cost_per_order"] == 0.0
    assert _channel_cost_context(params, 100000.0, 0.0) is not None


def test_channel_without_revenue_inputs_break_even_consistent():
    params = copy.deepcopy(make_legacy_params())
    params.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.40,
            "delivery_aov_multiplier": 1.10,
            "bike_reach_factor": 1.05,
            "delivery_commission_rate": 0.20,
            "packaging_cost_per_order": 1.5,
        }
    }
    calc = compute(params)
    # 保本日客流 × 客单价 × 天数 × (1 - 有效变动率) == 固定成本（含外卖包材）
    eff_var = (calc.monthly_total_cost - calc.fixed_monthly_costs) / calc.monthly_revenue
    be_rev = calc.break_even_daily_customers * params.average_order_value * params.operating_days_per_month
    assert be_rev * (1 - eff_var) == pytest.approx(calc.fixed_monthly_costs, rel=1e-6)
    # 三情景仍可用
    assert calc.get_scenario("pessimistic") is not None
    assert len(calc.sensitivity) == 25


def test_channel_end_to_end_estimate_and_compute(tmp_path, monkeypatch):
    provider = MockLocationProvider()
    site = [s for s in provider.resolve_sites("成都春熙路") if s.type == "mall"][0]
    snap = provider.fetch_snapshot(site, "202609")
    profile = UserProfile(category="奶茶", brand="示例奶茶", store_type="mall", budget=300000)
    params = copy.deepcopy(build_plan_draft("mall", profile).params)
    params.extras = {
        "defaults_used": True,
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.40,
            "delivery_commission_rate": 0.20,
            "packaging_cost_per_order": 1.5,
        },
    }
    est = estimate(snap, profile, params)
    ch = est.extra["channels"]
    # 把 estimate 解析出的渠道参数同步给计算引擎（复现 UI/demo 的同步步骤）
    synced = copy.deepcopy(params)
    synced.extras["channel_model"] = {
        "enabled": True,
        "delivery_share": ch["delivery_share"],
        "delivery_aov_multiplier": ch["delivery_aov_multiplier"],
        "bike_reach_factor": ch["bike_reach_factor"],
        "delivery_commission_rate": ch["delivery_commission_rate"],
        "packaging_cost_per_order": ch["packaging_cost_per_order"],
    }
    calc = compute(synced, profile, revenue_inputs=est.to_financial_inputs())
    assert calc.monthly_revenue == pytest.approx(est.monthly_revenue.base, abs=0.02)
    delivery_revenue = ch["monthly_delivery_revenue"]
    commission = calc.monthly_item("platform_commission")
    assert commission is not None
    assert commission.amount == pytest.approx(delivery_revenue * 0.20, rel=1e-4)
    assert calc.monthly_item("monthly_packaging").amount == pytest.approx(
        ch["monthly_delivery_orders"] * 1.5, rel=1e-4
    )
