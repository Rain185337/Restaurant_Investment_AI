"""T5 多方案/多版本对比单测（复用 ria.plans.compare + PlanService.compare）。

全部使用 tmp_path 临时数据库，不访问网络。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from ria.contracts import (
    ComparisonResult,
    RangeValue,
    RiaNotFoundError,
    RiaValidationError,
)
from ria.plans.compare import DISCLAIMER
from ria.plans.service import PlanService
from tests.fixtures.samples import (
    sample_calc_result,
    sample_calc_result_community,
    sample_cost_params,
    sample_cost_params_community,
    sample_revenue_estimate,
    sample_site_spec_community,
    sample_site_spec_mall,
    sample_snapshot_mall,
)

ROW_KEYS = [
    "initial_investment",
    "monthly_revenue_range",
    "monthly_net_profit_range",
    "payback_months",
    "break_even_daily_customers",
    "key_risks",
]


def _has_chinese(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _calc_without_ranges(unprofitable: bool = False):
    """去掉全部区间字段的测算结果（验证单值退化与回本 None 行为）。"""
    calc = sample_calc_result()
    calc.monthly_revenue_range = None
    calc.monthly_net_profit_range = None
    calc.payback_months_range = None
    if unprofitable:
        calc.payback_months = None
        calc.payback_note = "月净利为负，无法回本"
        calc.cumulative_payback_month = None
        calc.monthly_net_profit = -500.0
    return calc


@pytest.fixture
def svc(tmp_path: Path) -> PlanService:
    return PlanService(tmp_path / "compare.db")


def _community_calc_with_ranges():
    calc = sample_calc_result_community()
    calc.monthly_revenue_range = RangeValue(60000.0, 78000.0, 99000.0, "元/月")
    calc.monthly_net_profit_range = RangeValue(12000.0, 20720.0, 30000.0, "元/月")
    return calc


# ---------------------------------------------------------------------------
# 同方案 v1 / v2 对比
# ---------------------------------------------------------------------------


def test_compare_two_versions_same_plan(svc: PlanService):
    plan_id = svc.create_plan("奶茶开店方案", category="奶茶")
    calc_mall = sample_calc_result()
    calc_community = _community_calc_with_ranges()

    v1 = svc.save_version(
        plan_id,
        label="商场店",
        site=sample_site_spec_mall(),
        snapshot=sample_snapshot_mall(),
        params=sample_cost_params(),
        revenue=sample_revenue_estimate(),
        calc=calc_mall,
    )
    v2 = svc.save_version(
        plan_id,
        label="社区店",
        site=sample_site_spec_community(),
        params=sample_cost_params_community(),
        calc=calc_community,
    )

    result = svc.compare([v1.version_id, v2.version_id])
    assert isinstance(result, ComparisonResult)

    # 列：与 version_ids 顺序一致，首列为基准
    assert [c.version_id for c in result.columns] == [v1.version_id, v2.version_id]
    assert [c.plan_id for c in result.columns] == [plan_id, plan_id]
    assert [c.plan_name for c in result.columns] == ["奶茶开店方案", "奶茶开店方案"]
    assert [c.is_baseline for c in result.columns] == [True, False]
    assert result.baseline_index == 0
    assert result.columns[0].label == "奶茶开店方案 · 商场店"
    assert result.columns[1].label == "奶茶开店方案 · 社区店"
    assert [c.version_no for c in result.columns] == [1, 2]
    assert all(c.created_at for c in result.columns)
    assert result.generated_at

    # 行：key 齐全且顺序固定
    assert [row.key for row in result.rows] == ROW_KEYS

    initial = result.get_row("initial_investment")
    assert initial.kind == "number" and initial.unit == "元"
    assert initial.values == [305000.0, 236000.0]
    assert initial.delta_vs_baseline == [0.0, -69000.0]

    revenue_row = result.get_row("monthly_revenue_range")
    assert revenue_row.kind == "range"
    assert revenue_row.values[0].to_dict() == calc_mall.monthly_revenue_range.to_dict()
    assert isinstance(revenue_row.values[1], RangeValue)
    assert revenue_row.values[1].base == 78000.0
    assert revenue_row.delta_vs_baseline == [0.0, -3000.0]

    profit_row = result.get_row("monthly_net_profit_range")
    assert profit_row.kind == "range"
    assert profit_row.values[0].base == 17150.0
    assert profit_row.values[1].base == 20720.0
    assert profit_row.delta_vs_baseline == [0.0, 3570.0]

    payback_row = result.get_row("payback_months")
    # v1 有回本区间（RangeValue），v2 只有静态回本单值 → 行 kind 取 range
    assert payback_row.kind == "range"
    assert isinstance(payback_row.values[0], RangeValue)
    assert payback_row.values[0].base == calc_mall.payback_months_range.base
    assert payback_row.values[1] == calc_community.payback_months
    assert payback_row.delta_vs_baseline[0] == 0.0
    assert payback_row.delta_vs_baseline[1] == pytest.approx(
        calc_community.payback_months - calc_mall.payback_months_range.base
    )
    assert payback_row.note == ""

    breakeven = result.get_row("break_even_daily_customers")
    assert breakeven.kind == "number" and breakeven.unit == "人/日"
    assert breakeven.values == [
        calc_mall.break_even_daily_customers,
        calc_community.break_even_daily_customers,
    ]
    assert breakeven.delta_vs_baseline[0] == 0.0
    assert breakeven.delta_vs_baseline[1] == pytest.approx(
        calc_community.break_even_daily_customers - calc_mall.break_even_daily_customers
    )

    risks = result.get_row("key_risks")
    assert risks.kind == "list"
    assert risks.delta_vs_baseline == []
    assert all(isinstance(v, list) for v in risks.values)
    # v1：mock 位置数据 + 预算超支 + 未确认；v2：mock + 未确认
    assert any("示例数据（mock）" in item for item in risks.values[0])
    assert any("预算超支 5,000 元" in item for item in risks.values[0])
    assert any("尚未确认（draft）" in item for item in risks.values[0])
    assert any("尚未确认（draft）" in item for item in risks.values[1])
    assert not any("预算超支" in item for item in risks.values[1])
    assert all(_has_chinese(item) for items in risks.values for item in items)

    # 差异小结与警告
    assert len(result.highlights) == 1 + (len(result.columns) - 1)
    assert "奶茶开店方案 · 商场店" in result.highlights[0]
    joined = " ".join(result.highlights[1:])
    assert "初始投入低 69,000 元" in joined
    assert "月净利区间高 3,570 元/月" in joined
    assert result.warnings[-1] == DISCLAIMER
    assert any("尚未确认（draft）" in w for w in result.warnings)
    assert any("示例数据（mock）" in w for w in result.warnings)

    # 列/行对齐不变量
    for row in result.rows:
        assert len(row.values) == len(result.columns)
        if row.kind == "list":
            assert row.delta_vs_baseline == []
        else:
            assert len(row.delta_vs_baseline) == len(result.columns)

    # ComparisonResult 自身可 JSON 往返
    roundtrip = ComparisonResult.from_dict(result.to_dict())
    assert roundtrip.to_dict() == result.to_dict()


# ---------------------------------------------------------------------------
# 跨方案对比 + 指定基准列
# ---------------------------------------------------------------------------


def test_compare_cross_plan_with_explicit_baseline(svc: PlanService):
    plan_mall = svc.create_plan("商场店方案")
    plan_community = svc.create_plan("社区店方案")
    v_mall = svc.save_version(plan_mall, calc=sample_calc_result())
    v_community = svc.save_version(
        plan_community,
        params=sample_cost_params_community(),
        calc=sample_calc_result_community(),
    )
    v_extra = svc.save_version(plan_mall, label="备选", calc=sample_calc_result())

    result = svc.compare(
        [v_mall.version_id, v_community.version_id], baseline=v_community.version_id
    )
    assert result.baseline_index == 1
    assert [c.is_baseline for c in result.columns] == [False, True]
    assert [c.plan_name for c in result.columns] == ["商场店方案", "社区店方案"]
    # 未传 label 时列名用 plan 名 + 版本号
    assert result.columns[0].label == "商场店方案 · 版本 v1"
    assert result.columns[1].label == "社区店方案 · 版本 v1"

    initial = result.get_row("initial_investment")
    assert initial.values == [305000.0, 236000.0]
    assert initial.delta_vs_baseline == [69000.0, 0.0]

    breakeven = result.get_row("break_even_daily_customers")
    assert breakeven.values == [
        sample_calc_result().break_even_daily_customers,
        sample_calc_result_community().break_even_daily_customers,
    ]
    assert breakeven.delta_vs_baseline[0] == pytest.approx(
        sample_calc_result().break_even_daily_customers
        - sample_calc_result_community().break_even_daily_customers
    )
    assert breakeven.delta_vs_baseline[1] == 0.0
    assert "社区店方案 · 版本 v1" in result.highlights[0]

    # 基准版本不在对比列表中 → 校验错误
    with pytest.raises(RiaValidationError) as excinfo:
        svc.compare(
            [v_mall.version_id, v_community.version_id], baseline=v_extra.version_id
        )
    assert "基准版本不在对比列表中" in str(excinfo.value)


# ---------------------------------------------------------------------------
# 不可回本（payback = None）
# ---------------------------------------------------------------------------


def test_compare_unprofitable_version_payback_none(svc: PlanService):
    plan_id = svc.create_plan("不可回本对比方案")
    v_good = svc.save_version(plan_id, label="可回本", calc=_calc_without_ranges())
    v_bad = svc.save_version(
        plan_id, label="不可回本", calc=_calc_without_ranges(unprofitable=True)
    )

    result = svc.compare([v_good.version_id, v_bad.version_id])
    payback = result.get_row("payback_months")
    assert payback.kind == "number"
    assert payback.values == [sample_calc_result().payback_months, None]
    assert payback.delta_vs_baseline == [0.0, None]
    assert "不可回本" in payback.note
    assert "不可回本对比方案 · 不可回本" in payback.note

    risks = result.get_row("key_risks")
    assert any("不可回本：月净利为负，无法回本" in item for item in risks.values[1])
    assert not any("不可回本" in item for item in risks.values[0])

    assert any(
        "不可回本（月净利不足以回收初始投入）" in w
        and "不可回本对比方案 · 不可回本" in w
        for w in result.warnings
    )

    # 月净利区间缺失时退化为单值区间，且给出提示
    profit_row = result.get_row("monthly_net_profit_range")
    assert profit_row.kind == "range"
    assert profit_row.values[1].base == -500.0
    assert profit_row.delta_vs_baseline == [0.0, -500.0 - 17150.0]
    assert any("已按单值区间展示" in w for w in result.warnings)

    # 以不可回本版本为基准：双方 delta 均为 None（无法与缺失基准比较）
    reversed_result = svc.compare(
        [v_good.version_id, v_bad.version_id], baseline=v_bad.version_id
    )
    assert reversed_result.baseline_index == 1
    reversed_payback = reversed_result.get_row("payback_months")
    assert reversed_payback.values == [sample_calc_result().payback_months, None]
    assert reversed_payback.delta_vs_baseline == [None, None]


def test_compare_payback_number_when_no_ranges_anywhere(svc: PlanService):
    plan_id = svc.create_plan("单值回本方案")
    v1 = svc.save_version(plan_id, calc=_calc_without_ranges())
    v2 = svc.save_version(plan_id, calc=sample_calc_result_community())

    result = svc.compare([v1.version_id, v2.version_id])
    payback = result.get_row("payback_months")
    assert payback.kind == "number"
    assert payback.values == [
        sample_calc_result().payback_months,
        sample_calc_result_community().payback_months,
    ]
    assert payback.delta_vs_baseline[0] == 0.0
    assert payback.delta_vs_baseline[1] == pytest.approx(
        sample_calc_result_community().payback_months - sample_calc_result().payback_months
    )

    # 营收无区间也无营收预估 → 由 calc.monthly_revenue 退化单值区间
    revenue_row = result.get_row("monthly_revenue_range")
    assert revenue_row.kind == "range"
    assert isinstance(revenue_row.values[0], RangeValue)
    assert (revenue_row.values[0].low, revenue_row.values[0].base, revenue_row.values[0].high) == (
        81000.0,
        81000.0,
        81000.0,
    )
    assert "缺少月营收区间数据" in revenue_row.values[0].note
    assert "81,000" in revenue_row.values[0].note
    assert revenue_row.delta_vs_baseline == [0.0, 66000.0 - 81000.0]
    assert any("缺少营收/净利区间数据" in w for w in result.warnings)


# ---------------------------------------------------------------------------
# 缺少 calc / 仅有 revenue 的版本
# ---------------------------------------------------------------------------


def test_compare_version_without_calc(svc: PlanService):
    plan_id = svc.create_plan("缺测算对比方案")
    v_calc = svc.save_version(plan_id, label="有测算", calc=sample_calc_result())
    v_revenue_only = svc.save_version(
        plan_id, label="仅营收", revenue=sample_revenue_estimate()
    )

    result = svc.compare([v_calc.version_id, v_revenue_only.version_id])

    initial = result.get_row("initial_investment")
    assert initial.values == [305000.0, None]
    assert initial.delta_vs_baseline == [0.0, None]

    revenue_row = result.get_row("monthly_revenue_range")
    assert revenue_row.values[0].to_dict() == sample_calc_result().monthly_revenue_range.to_dict()
    assert revenue_row.values[1].to_dict() == sample_revenue_estimate().monthly_revenue.to_dict()
    assert revenue_row.delta_vs_baseline == [0.0, 0.0]

    profit_row = result.get_row("monthly_net_profit_range")
    assert isinstance(profit_row.values[0], RangeValue)
    assert profit_row.values[1] is None
    assert profit_row.delta_vs_baseline == [0.0, None]

    payback = result.get_row("payback_months")
    assert isinstance(payback.values[0], RangeValue)
    assert payback.values[1] is None
    assert payback.delta_vs_baseline == [0.0, None]
    assert "不可回本或无回本数据" in payback.note

    breakeven = result.get_row("break_even_daily_customers")
    assert breakeven.values == [sample_calc_result().break_even_daily_customers, None]
    assert breakeven.delta_vs_baseline == [0.0, None]

    risks = result.get_row("key_risks")
    assert any("缺少测算结果快照（calc）" in item for item in risks.values[1])
    assert any("缺少测算结果快照（calc）" in w for w in result.warnings)
    assert any("尚未确认（draft）" in w for w in result.warnings)
    assert result.warnings[-1] == DISCLAIMER


# ---------------------------------------------------------------------------
# 错误与不变量
# ---------------------------------------------------------------------------


def test_compare_validation_errors(svc: PlanService):
    plan_id = svc.create_plan("对比校验方案")
    v1 = svc.save_version(plan_id, calc=sample_calc_result())
    v2 = svc.save_version(plan_id, calc=sample_calc_result_community())

    with pytest.raises(RiaValidationError) as excinfo:
        svc.compare([])
    assert "两个版本" in str(excinfo.value)
    assert _has_chinese(str(excinfo.value))

    with pytest.raises(RiaValidationError):
        svc.compare([v1.version_id])

    with pytest.raises(RiaValidationError) as excinfo:
        svc.compare([v1.version_id, v1.version_id])
    assert "重复" in str(excinfo.value)

    with pytest.raises(RiaNotFoundError):
        svc.compare([v1.version_id, "ver-missing"])


def test_compare_does_not_mutate_stored_versions(svc: PlanService):
    plan_id = svc.create_plan("只读对比方案")
    v1 = svc.save_version(plan_id, calc=sample_calc_result())
    v2 = svc.save_version(plan_id, calc=sample_calc_result_community())
    svc.confirm_version(v1.version_id)
    svc.apply_version(v1.version_id)
    before_v1 = svc.get_version(v1.version_id).to_dict()
    before_v2 = svc.get_version(v2.version_id).to_dict()
    audits_before = [c.to_dict() for c in svc.list_confirmations()]

    svc.compare([v1.version_id, v2.version_id])
    svc.compare([v2.version_id, v1.version_id], baseline=v1.version_id)

    assert svc.get_version(v1.version_id).to_dict() == before_v1
    assert svc.get_version(v2.version_id).to_dict() == before_v2
    assert [c.to_dict() for c in svc.list_confirmations()] == audits_before
    assert len(svc.list_versions(plan_id)) == 2
