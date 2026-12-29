"""T0 契约自检：类型可实例化、区间校验、JSON 往返、样例数值自洽、容错访问器。

由 Lead 维护；子 Agent 不要修改本文件（可在自己目录新增测试）。
"""
from __future__ import annotations

import json

import pytest

from ria import contracts as C
from ria.contracts import (
    AppliedRule,
    Assumption,
    CalcResult,
    ComparisonResult,
    Confirmation,
    CostParams,
    PlanDraft,
    PlanVersion,
    RangeValue,
    ReportData,
    RevenueEstimate,
    RiskItem,
    RiaValidationError,
    SiteSpec,
    SiteSnapshot,
    Slot,
    SourceRef,
    UserProfile,
)
from tests.fixtures.samples import (
    sample_calc_result,
    sample_calc_result_community,
    sample_comparison_result,
    sample_cost_params,
    sample_cost_params_community,
    sample_plan_version,
    sample_report_data,
    sample_revenue_estimate,
    sample_site_spec_community,
    sample_site_spec_mall,
    sample_snapshot_community,
    sample_snapshot_mall,
    sample_user_profile,
)


# ---------------------------------------------------------------------------
# 基础类型 / 校验
# ---------------------------------------------------------------------------


def test_contracts_importable_and_types_instantiable():
    """G0：所有契约类型都能实例化。"""
    objects = [
        SourceRef(),
        RangeValue(1, 2, 3),
        Assumption(),
        UserProfile(),
        SiteSpec(id="x"),
        SiteSnapshot(),
        CalcResult(),
        CostParams(),
        Slot(field_id="city"),
        Confirmation(),
        PlanDraft(),
        PlanVersion(version_id="v1", plan_id="p1"),
        ComparisonResult(),
        AppliedRule(rule="r"),
        RiskItem(code="X"),
        ReportData(),
        sample_revenue_estimate(),
    ]
    for obj in objects:
        assert obj is not None
        payload = obj.to_dict()
        assert isinstance(payload, dict)
        json.dumps(payload, ensure_ascii=False)  # 必须可 JSON 序列化


def test_range_value_ordering_validation():
    rv = RangeValue(10, 20, 30, "元")
    assert rv.levels() == {"low": 10.0, "base": 20.0, "high": 30.0}
    assert rv.pick("base") == 20.0
    assert rv.pick("low") == 10.0
    with pytest.raises(RiaValidationError) as exc1:
        RangeValue(20, 10, 30)
    assert "区间非法" in str(exc1.value)
    with pytest.raises(RiaValidationError) as exc2:
        RangeValue(10, 40, 30)
    assert "low ≤ base ≤ high" in str(exc2.value)
    with pytest.raises(RiaValidationError):
        rv.pick("median")


def test_source_ref_factories_and_validation():
    u = SourceRef.user("用户输入")
    assert u.kind == "user" and u.label == "用户输入"
    m = SourceRef.mcp("题录", month="202609")
    assert m.kind == "mcp" and m.month == "202609" and m.retrieved_at
    mock = SourceRef.mcp("题录", month="202609", is_mock=True)
    assert mock.is_mock and "示例数据" in mock.label
    with pytest.raises(RiaValidationError) as exc:
        SourceRef(kind="unknown")
    assert "来源类型不合法" in str(exc.value)


def test_slot_status_validation_and_labels():
    s = Slot(field_id="budget", value=300000, status="confirmed")
    assert s.label == "总预算（元）" and s.is_confirmed
    with pytest.raises(RiaValidationError):
        Slot(field_id="budget", status="bogus")
    assert len(C.SLOT_FIELDS) >= 10


def test_cost_param_labels_cover_all_fields():
    """T7 表单 / T6 报告依赖中文标签：CostParams 每个字段都要有标签。"""
    import dataclasses

    field_names = {f.name for f in dataclasses.fields(CostParams)}
    missing = field_names - set(C.COST_PARAM_LABELS)
    assert not missing, f"缺少中文标签: {sorted(missing)}"
    grouped = [name for names in C.COST_PARAM_GROUPS.values() for name in names]
    assert set(grouped) == field_names, "COST_PARAM_GROUPS 必须覆盖且只覆盖 CostParams 字段"


def test_cost_params_from_dict_rejects_fractional_ints():
    """契约微调（G1，T1 申请）：整数字段不允许被 from_dict 静默截断。"""
    ok = CostParams.from_dict({"employees": 4, "deposit_months": 3.0, "ramp_months": "2"})
    assert ok.employees == 4 and ok.deposit_months == 3 and ok.ramp_months == 2
    for field in ("employees", "deposit_months", "ramp_months", "depreciation_months"):
        with pytest.raises(RiaValidationError) as exc:
            CostParams.from_dict({field: 3.5})
        assert "必须为整数" in str(exc.value)
    with pytest.raises(RiaValidationError):
        CostParams.from_dict({"employees": -1})
    with pytest.raises(RiaValidationError):
        CostParams.from_dict({"employees": True})


def test_cost_params_roundtrip():
    params = sample_cost_params()
    restored = CostParams.from_dict(params.to_dict())
    assert restored == params
    # 旧基线：新增成本项默认 0
    for key in (
        "transfer_fee", "franchise_deposit", "design_fee", "training_fee",
        "license_fee", "opening_marketing_cost", "software_system_cost",
        "working_capital", "tax_rate", "monthly_marketing",
        "platform_commission_rate", "monthly_maintenance", "monthly_packaging",
        "monthly_insurance", "monthly_manager_cost", "franchise_royalty_rate",
    ):
        assert getattr(params, key) == 0.0, key
    assert params.ramp_months == 0 and params.depreciation_months == 0
    assert params.optimistic_traffic_multiplier == 1.2
    assert params.pessimistic_traffic_multiplier == 0.8


# ---------------------------------------------------------------------------
# 序列化往返
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "factory,cls",
    [
        (sample_snapshot_mall, SiteSnapshot),
        (sample_snapshot_community, SiteSnapshot),
        (sample_revenue_estimate, RevenueEstimate),
        (sample_calc_result, CalcResult),
        (sample_user_profile, UserProfile),
        (sample_plan_version, PlanVersion),
        (sample_comparison_result, ComparisonResult),
        (sample_report_data, ReportData),
    ],
)
def test_json_roundtrip(factory, cls):
    obj = factory()
    payload = obj.to_dict()
    text = json.dumps(payload, ensure_ascii=False)
    restored = cls.from_dict(json.loads(text))
    assert restored.to_dict() == payload
    # 再序列化一次必须稳定
    assert json.dumps(restored.to_dict(), ensure_ascii=False) == text


def test_plan_draft_roundtrip_with_nested_contracts():
    draft = PlanDraft(
        plan_id="p1",
        name="草稿",
        profile=sample_user_profile(),
        slots={
            "budget": Slot("budget", value=300000, status="confirmed", source=SourceRef.user()),
            "city": Slot("city", value="成都", status="user_provided", source=SourceRef.user()),
            "category": Slot("category", value="奶茶", status="ai_inferred_unconfirmed",
                             source=SourceRef.assumption("AI 推断")),
        },
        sites=[sample_site_spec_mall(), sample_site_spec_community()],
        selected_site=sample_site_spec_mall(),
        snapshot=sample_snapshot_mall(),
        params=sample_cost_params(),
        revenue=sample_revenue_estimate(),
        calc=sample_calc_result(),
        assumptions=sample_revenue_estimate().assumptions,
        confirmations=[Confirmation(field_id="budget", action="confirm", new_value=300000)],
        created_at="2026-09-30T10:00:00+08:00",
    )
    restored = PlanDraft.from_dict(json.loads(draft.to_json()))
    assert restored.to_dict() == draft.to_dict()
    assert restored.slots["budget"].is_confirmed
    assert restored.slots["category"].status == "ai_inferred_unconfirmed"
    assert restored.calc.monthly_net_profit == pytest.approx(17150.0)


def test_from_dict_tolerates_missing_optional_fields():
    assert SourceRef.from_dict({}).kind == "assumption"
    assert CostParams.from_dict({}) == CostParams()
    assert PlanVersion.from_dict({"version_id": "v", "plan_id": "p"}).version_no == 1
    assert CalcResult.from_dict({}).total_initial_investment == 0.0


# ---------------------------------------------------------------------------
# T0 样例自洽（作为 T1 基线之外的夹具一致性检查）
# ---------------------------------------------------------------------------


def test_sample_calc_baseline_consistency():
    calc = sample_calc_result()
    # 初始投入 = 各明细之和
    assert sum(i.amount for i in calc.initial_investment_items) == pytest.approx(305000.0)
    assert calc.total_initial_investment == pytest.approx(305000.0)
    assert [i.key for i in calc.initial_investment_items] == [
        "franchise_fee", "rent_deposit", "decoration_cost",
        "equipment_cost", "initial_material_cost", "other_initial_cost",
    ]
    # 月度成本 = 各明细之和
    assert sum(i.amount for i in calc.monthly_cost_items) == pytest.approx(63850.0)
    assert calc.monthly_revenue == pytest.approx(81000.0)
    assert calc.monthly_revenue - calc.monthly_total_cost == pytest.approx(calc.monthly_net_profit)
    assert calc.monthly_net_profit == pytest.approx(17150.0)
    assert calc.profit_margin == pytest.approx(17150 / 81000, abs=1e-9)
    # 回本 / ROI
    assert calc.payback_months == pytest.approx(305000 / 17150, abs=1e-6)
    assert calc.monthly_roi == pytest.approx(17150 / 305000, abs=1e-9)
    assert calc.annual_roi == pytest.approx(17150 / 305000 * 12, abs=1e-9)
    # 盈亏平衡
    assert calc.fixed_monthly_costs == pytest.approx(35500.0)
    assert calc.break_even_daily_customers == pytest.approx(
        35500 / (30 * 18 * 0.65), abs=1e-6
    )
    assert calc.break_even_daily_customers_rounded == 102
    assert calc.break_even_monthly_revenue == pytest.approx(35500 / 0.65, abs=1e-6)
    # 三情景
    opt, neu, pes = calc.get_scenario("optimistic"), calc.get_scenario("中性"), calc.get_scenario("pessimistic")
    assert opt and neu and pes
    assert (opt.monthly_net_profit, neu.monthly_net_profit, pes.monthly_net_profit) == pytest.approx(
        (29624.0, 17150.0, 5324.0)
    )
    assert (opt.payback_months, neu.payback_months, pes.payback_months) == pytest.approx(
        (10.2957061842, 17.7842565598, 57.2877535687), abs=1e-6
    )
    # 预算
    assert calc.budget_status == "over" and calc.budget_exceeded == pytest.approx(5000.0)
    # 区间有序
    for rv in (calc.monthly_revenue_range, calc.monthly_net_profit_range, calc.payback_months_range):
        assert rv is not None and rv.low <= rv.base <= rv.high
    # 敏感性：负利润 → payback None 且必须带说明性 warning 口径（由 T1 引擎负责文本）
    first = calc.sensitivity[0]
    assert first.value == 90.0 and first.monthly_net_profit < 0 and first.payback_months is None
    # 龙卷风按 swing 可排序
    swings = [t.swing for t in calc.tornado]
    assert swings == sorted(swings, reverse=True)


def test_sample_revenue_consistent_with_baseline():
    est = sample_revenue_estimate()
    assert est.calibration == "category_benchmark"
    assert est.is_mock is True
    assert est.daily_customers.base == pytest.approx(150.0)
    assert est.average_order_value.base == pytest.approx(18.0)
    # 月营收区间 = 日客流×客单价×30（同档位相乘）
    assert est.monthly_revenue.low == pytest.approx(est.daily_customers.low * est.average_order_value.low * 30)
    assert est.monthly_revenue.base == pytest.approx(
        est.daily_customers.base * est.average_order_value.base * 30
    )
    assert est.monthly_revenue.high == pytest.approx(
        est.daily_customers.high * est.average_order_value.high * 30
    )
    assert est.monthly_revenue.base == pytest.approx(81000.0)
    fin = est.to_financial_inputs()
    assert fin["daily_customers"] == {"low": 120.0, "base": 150.0, "high": 180.0}
    assert fin["average_order_value"] == {"low": 16.0, "base": 18.0, "high": 20.0}
    assert fin["monthly_revenue"]["base"] == pytest.approx(81000.0)
    assert est.assumptions and all(a.source is not None for a in est.assumptions)
    assert any("不是人数" in w for w in est.warnings)


def test_sample_community_calc_consistency():
    calc = sample_calc_result_community()
    assert calc.total_initial_investment == pytest.approx(236000.0)
    assert calc.monthly_revenue == pytest.approx(66000.0)
    assert calc.monthly_net_profit == pytest.approx(20720.0)
    assert calc.payback_months == pytest.approx(236000 / 20720, abs=1e-6)
    assert sum(i.amount for i in calc.initial_investment_items) == pytest.approx(236000.0)
    assert sum(i.amount for i in calc.monthly_cost_items) == pytest.approx(45280.0)


def test_samples_marked_as_mock():
    for snap in (sample_snapshot_mall(), sample_snapshot_community()):
        assert snap.is_mock is True
        assert snap.site.is_mock is True
        assert snap.month == "202609"
        assert all(s.is_mock for s in snap.sources)
        assert any("mock" in w.lower() or "示例" in w for w in snap.warnings)
    for site in (sample_site_spec_mall(), sample_site_spec_community()):
        assert site.is_mock is True and site.longitude and site.latitude


# ---------------------------------------------------------------------------
# SiteSnapshot 容错访问器
# ---------------------------------------------------------------------------


def test_snapshot_accessors():
    mall = sample_snapshot_mall()
    community = sample_snapshot_community()
    # 客流指数代表值 = 日型均值
    assert C.snapshot_traffic_index(mall) == pytest.approx((862 + 1240 + 1380) / 3)
    assert C.snapshot_day_traffic(mall, "weekend") == pytest.approx(1240.0)
    assert C.snapshot_day_traffic(mall, "holiday") == pytest.approx(1380.0)
    assert C.snapshot_traffic_index(community) < C.snapshot_traffic_index(mall)
    # 竞争
    assert C.snapshot_competition_count(mall) == 46
    assert C.snapshot_competition_density(community) == pytest.approx(4.48)
    # 可达圈
    assert C.snapshot_walk_area_km2(mall, 15) == pytest.approx(1.77)
    assert C.snapshot_reach_area_km2(mall, "drive", 15) == pytest.approx(42.0)
    # 客群
    assert C.snapshot_demographic(mall, "resident_ratio") == pytest.approx(0.35)
    assert C.snapshot_demographic(mall, "不存在", "default") == "default"


def test_snapshot_accessor_tolerance():
    """容错：稀疏/替代结构也能读出合理值。"""
    # 无 daily_traffic → 回落到 uv_index
    snap = SiteSnapshot(
        site=SiteSpec(id="s1"),
        demographics={"uv_index": 321.0},
        reach={"walk": {"minutes": 15, "area_km2": 1.23}},
        competition={"count": 10, "radius_m": 1000.0},
    )
    assert C.snapshot_traffic_index(snap) == pytest.approx(321.0)
    assert C.snapshot_reach_area_km2(snap, "walk", 15) == pytest.approx(1.23)
    density = C.snapshot_competition_density(snap)
    assert density == pytest.approx(10 / 3.141592653589793, rel=1e-6)
    # 空数据
    empty = SiteSnapshot()
    assert C.snapshot_traffic_index(empty) is None
    assert C.snapshot_walk_area_km2(empty) is None
    assert C.snapshot_competition_count(empty) is None


def test_comparison_helpers():
    comp = sample_comparison_result()
    assert len(comp.columns) == 2 and comp.columns[0].is_baseline
    row = comp.get_row("initial_investment")
    assert row is not None and row.values == [305000.0, 236000.0]
    assert row.delta_vs_baseline[1] == pytest.approx(-69000.0)
    assert comp.get_row("missing") is None
    assert comp.get_column("ver-sample-0002").plan_name == "社区店方案"
    # RangeValue 行往返
    restored = ComparisonResult.from_dict(comp.to_dict())
    assert isinstance(restored.get_row("monthly_revenue_range").values[0], RangeValue)


def test_report_helpers():
    report = sample_report_data()
    assert report.section("position") is not None
    assert report.section("nope") is None
    assert "不构成投资建议" in report.disclaimer
    assert any(r.code == "MOCK_DATA" for r in report.risks)
    assert all(r.suggestion for r in report.risks)
    assert report.applied_rules and report.applied_rules[0].rule


def test_assumption_requires_source_default():
    a = Assumption(text="假设")
    assert a.source.kind == "assumption"
    b = Assumption.from_dict({"text": "x", "source": {"kind": "user", "label": "用户"}})
    assert b.source.kind == "user"
