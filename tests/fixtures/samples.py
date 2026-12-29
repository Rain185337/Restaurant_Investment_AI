"""T0 预置的跨模块最小样例（字段齐全、数值自洽，供 T4/T5/T6/T7 单测先行）。

⚠️ 这里的数字是 **示例数据（mock）**，不是真实 MCP 返回，也不是真实门店经营数据。
    所有 SourceRef 都带 ``is_mock=True`` 或 ``kind="assumption"``，UI/报告必须标注。

使用方式::

    from tests.fixtures.samples import (
        sample_site_spec_mall, sample_snapshot_mall, sample_snapshot_community,
        sample_revenue_estimate, sample_calc_result, sample_user_profile,
        sample_plan_version, sample_comparison_result,
    )

自洽关系（tests/unit/test_contracts.py 会断言）：
    - 初始投入 305,000 = 80,000 + 30,000 + 60,000 + 100,000 + 15,000 + 20,000
    - 月营收 81,000 = 150 × 18 × 30；月成本 63,850；月净利 17,150
    - 回本 17.7843 个月；盈亏平衡日客流 101.1396 → 102；保本月营收 54,615.38
    - 三情景月净利 29,624 / 17,150 / 5,324；回本 10.2957 / 17.7843 / 57.2878
"""
from __future__ import annotations

from typing import Any

from ria.contracts import (
    AppliedRule,
    Assumption,
    CalcResult,
    ComparisonColumn,
    ComparisonResult,
    ComparisonRow,
    CostItem,
    CostParams,
    PlanVersion,
    RangeValue,
    ReferenceStore,
    ReportData,
    ReportSection,
    RevenueEstimate,
    RiskItem,
    ScenarioResult,
    SensitivityPoint,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    TornadoItem,
    UserProfile,
)

SAMPLE_MONTH = "202609"
SAMPLE_RETRIEVED_AT = "2026-09-30T10:00:00+08:00"


# ---------------------------------------------------------------------------
# 点位与快照（T2 生产方的样例形态）
# ---------------------------------------------------------------------------


def sample_site_spec_mall() -> SiteSpec:
    return SiteSpec(
        id="mock-mall-chunxi",
        name="示例·春熙路商圈商场店",
        type="mall",
        address="成都市锦江区春熙路商圈（示例点位）",
        longitude=104.0817,
        latitude=30.6570,
        aoi_id="MOCK_AOI_CHUNXI_001",
        adcode="510104",
        radius_m=1000.0,
        month=SAMPLE_MONTH,
        city="成都",
        business_district="春熙路",
        is_mock=True,
        source=SourceRef.mcp(
            tool="mock.resolve_sites",
            month=SAMPLE_MONTH,
            label="示例点位（mock，非真实地址解析）",
            is_mock=True,
        ),
    )


def sample_site_spec_community() -> SiteSpec:
    return SiteSpec(
        id="mock-community-jianshe",
        name="示例·建设路社区店",
        type="community",
        address="成都市成华区建设路社区（示例点位）",
        longitude=104.1020,
        latitude=30.6690,
        adcode="510108",
        radius_m=800.0,
        wkt="CIRCLE(104.1020 30.6690, 800)",
        month=SAMPLE_MONTH,
        city="成都",
        business_district="建设路",
        is_mock=True,
        source=SourceRef.mcp(
            tool="mock.resolve_sites",
            month=SAMPLE_MONTH,
            label="示例点位（mock，非真实地址解析）",
            is_mock=True,
        ),
    )


def _mock_source(tool: str, params: dict[str, Any] | None = None) -> SourceRef:
    return SourceRef.mcp(
        tool=tool,
        month=SAMPLE_MONTH,
        label=f"{tool}（示例数据，非实时）",
        is_mock=True,
        params=params or {},
        retrieved_at=SAMPLE_RETRIEVED_AT,
        note="示例数据：非真实 MCP 返回，仅用于离线演示与测试",
    )


def sample_snapshot_mall() -> SiteSnapshot:
    """商场店快照：高客流指数、强竞争（示例数据）。"""
    site = sample_site_spec_mall()
    return SiteSnapshot(
        site=site,
        demographics={
            "uv_index": 420.0,
            "stats_type": "home",
            "age_distribution": {
                "19-24": 0.14,
                "25-29": 0.21,
                "30-34": 0.18,
                "35-39": 0.15,
                "40-44": 0.11,
                "45-49": 0.09,
                "50-54": 0.06,
                "55-59": 0.04,
                "60-64": 0.02,
            },
            "gender_distribution": {"male": 0.46, "female": 0.54},
            "consumption_level": {"high": 0.28, "mid": 0.52, "low": 0.20},
            "dining_consumption_level": {"high": 0.33, "mid": 0.50, "low": 0.17},
            "dining_preference": {"奶茶": 0.16, "咖啡": 0.12, "快餐": 0.14, "火锅": 0.10},
            "tgi": {"餐饮": 1.18, "奶茶": 1.25},
            "resident_ratio": 0.35,
            "work_ratio": 0.48,
        },
        visitor_profile={
            "uv_index": 1560.0,
            "stats_type": "visit",
            "consumption_level": {"high": 0.31, "mid": 0.50, "low": 0.19},
        },
        daily_traffic={"workday": 862.0, "weekend": 1240.0, "holiday": 1380.0},
        hourly_traffic={
            "10": 520.0,
            "11": 780.0,
            "12": 1120.0,
            "13": 980.0,
            "14": 640.0,
            "15": 560.0,
            "16": 600.0,
            "17": 860.0,
            "18": 1180.0,
            "19": 1320.0,
            "20": 1150.0,
            "21": 820.0,
            "22": 420.0,
        },
        competition={
            "category_code": "050300",
            "category_name": "奶茶/茶饮（示例分类）",
            "radius_m": 1000.0,
            "count": 46,
            "density_per_km2": 14.64,
            "items": [
                {"name": "示例奶茶店A", "brand": "示例品牌A", "address": "示例地址1", "distance_m": 120.0},
                {"name": "示例奶茶店B", "brand": "示例品牌B", "address": "示例地址2", "distance_m": 260.0},
                {"name": "示例奶茶店C", "brand": "示例品牌C", "address": "示例地址3", "distance_m": 430.0},
            ],
            "items_truncated": True,
            "queried_count": 46,
        },
        reach={
            "walk": {"10": 0.79, "15": 1.77},
            "bike": {"15": 5.9},
            "drive": {"15": 42.0},
            "summary": {"walk_area_km2": 1.77, "walk_minutes": 15},
        },
        sources=[
            _mock_source("常驻分析－商圈－月级", {"aoiId": "MOCK_AOI_CHUNXI_001", "month": SAMPLE_MONTH}),
            _mock_source("客流分析－商圈－月均天级", {"aoiId": "MOCK_AOI_CHUNXI_001", "month": SAMPLE_MONTH}),
            _mock_source("客流分析－商圈－月均小时级", {"aoiId": "MOCK_AOI_CHUNXI_001", "month": SAMPLE_MONTH}),
            _mock_source("点位数量－区域－月级", {"radius": 1000, "code": "050300", "month": SAMPLE_MONTH}),
            _mock_source("步行可达圈", {"center": "104.0817,30.6570", "minutes": 15}),
        ],
        raw={"note": "T0 最小样例（mock），非真实 MCP 返回"},
        is_mock=True,
        month=SAMPLE_MONTH,
        warnings=["示例数据（mock），非真实 MCP 返回；指数不是人数、非实时"],
    )


def sample_snapshot_community() -> SiteSnapshot:
    """社区店快照：中低客流指数、弱竞争、居住客群为主（示例数据）。"""
    site = sample_site_spec_community()
    return SiteSnapshot(
        site=site,
        demographics={
            "uv_index": 260.0,
            "stats_type": "home",
            "age_distribution": {
                "19-24": 0.10,
                "25-29": 0.14,
                "30-34": 0.17,
                "35-39": 0.16,
                "40-44": 0.13,
                "45-49": 0.11,
                "50-54": 0.08,
                "55-59": 0.06,
                "60-64": 0.05,
            },
            "gender_distribution": {"male": 0.49, "female": 0.51},
            "consumption_level": {"high": 0.14, "mid": 0.50, "low": 0.36},
            "dining_consumption_level": {"high": 0.17, "mid": 0.48, "low": 0.35},
            "dining_preference": {"奶茶": 0.11, "快餐": 0.17, "火锅": 0.07, "早餐": 0.09},
            "tgi": {"餐饮": 0.96, "奶茶": 1.02},
            "resident_ratio": 0.62,
            "work_ratio": 0.21,
        },
        visitor_profile={
            "uv_index": 480.0,
            "stats_type": "visit",
            "consumption_level": {"high": 0.15, "mid": 0.49, "low": 0.36},
        },
        daily_traffic={"workday": 410.0, "weekend": 520.0, "holiday": 560.0},
        hourly_traffic={
            "07": 380.0,
            "08": 460.0,
            "11": 420.0,
            "12": 560.0,
            "13": 470.0,
            "17": 520.0,
            "18": 610.0,
            "19": 580.0,
            "20": 430.0,
        },
        competition={
            "category_code": "050300",
            "category_name": "奶茶/茶饮（示例分类）",
            "radius_m": 800.0,
            "count": 9,
            "density_per_km2": 4.48,
            "items": [
                {"name": "示例奶茶店X", "brand": "示例品牌X", "address": "示例地址X", "distance_m": 210.0},
                {"name": "示例奶茶店Y", "brand": "示例品牌Y", "address": "示例地址Y", "distance_m": 520.0},
            ],
            "items_truncated": False,
            "queried_count": 9,
        },
        reach={
            "walk": {"10": 0.80, "15": 1.90},
            "bike": {"15": 6.2},
            "drive": {"15": 48.0},
            "summary": {"walk_area_km2": 1.90, "walk_minutes": 15},
        },
        sources=[
            _mock_source("常驻分析－自定义围栏－月级", {"wkt": "CIRCLE(104.1020 30.6690, 800)", "month": SAMPLE_MONTH}),
            _mock_source("客流分析－自定义围栏－月均天级", {"wkt": "CIRCLE(104.1020 30.6690, 800)", "month": SAMPLE_MONTH}),
            _mock_source("客流分析－自定义围栏－月均小时级", {"wkt": "CIRCLE(104.1020 30.6690, 800)", "month": SAMPLE_MONTH}),
            _mock_source("点位数量－区域－月级", {"radius": 800, "code": "050300", "month": SAMPLE_MONTH}),
            _mock_source("步行可达圈", {"center": "104.1020,30.6690", "minutes": 15}),
        ],
        raw={"note": "T0 最小样例（mock），非真实 MCP 返回"},
        is_mock=True,
        month=SAMPLE_MONTH,
        warnings=["示例数据（mock），非真实 MCP 返回；指数不是人数、非实时"],
    )


# ---------------------------------------------------------------------------
# 营收预估样例（T3 输出形态；与默认测算参数对齐：150 人/日 × 18 元 → 81,000 元/月）
# ---------------------------------------------------------------------------


def sample_revenue_estimate() -> RevenueEstimate:
    return RevenueEstimate(
        daily_customers=RangeValue(
            120.0, 150.0, 180.0, "人/日",
            source=SourceRef.assumption("示例：品类基准日客流 × 相对热度 1.0"),
            note="示例区间：低/中/高",
        ),
        average_order_value=RangeValue(
            16.0, 18.0, 20.0, "元/人",
            source=SourceRef.assumption("示例：品类客单价区间"),
        ),
        monthly_revenue=RangeValue(
            57600.0, 81000.0, 108000.0, "元/月",
            source=SourceRef.assumption("月营收 = 日客流 × 客单价 × 30 天（示例区间）"),
        ),
        capture_rate=RangeValue(0.11, 0.129, 0.15, "人/指数单位"),
        competition_adjustment=RangeValue(0.92, 1.0, 1.05, "系数"),
        reach_adjustment=RangeValue(0.95, 1.0, 1.05, "系数"),
        relative_heat=RangeValue(0.90, 1.0, 1.10, "系数"),
        calibration="category_benchmark",
        calibration_note="示例：品类基准日客流 × 相对热度 × 竞争修正 × 可达修正（mock 数据）",
        assumptions=[
            Assumption(
                text="日客流 ≈ 品类基准日客流区间 × 相对热度因子 × 竞争修正 × 可达修正",
                source=SourceRef.assumption("模型公式假设"),
                field="daily_customers",
                value=150.0,
                unit="人/日",
            ),
            Assumption(
                text="月营收 = 日客流 × 客单价 × 30 天",
                source=SourceRef.assumption("口径假设"),
                field="monthly_revenue",
                value=81000.0,
                unit="元/月",
            ),
            Assumption(
                text="位置指数来自示例数据（mock），仅代表相对热度，不是人数、非实时",
                source=_mock_source("客流分析－商圈－月均天级"),
                field="daily_traffic",
                value=1160.67,
                unit="指数",
            ),
        ],
        sources=[
            _mock_source("客流分析－商圈－月均天级"),
            _mock_source("常驻分析－商圈－月级"),
            SourceRef.assumption("品类基准日客流（示例）"),
        ],
        warnings=[
            "示例数据（mock）：位置指数不是人数、非实时；营收为估算区间，不是保证值",
        ],
        site_id="mock-mall-chunxi",
        site_name="示例·春熙路商圈商场店",
        month=SAMPLE_MONTH,
        is_mock=True,
    )


# ---------------------------------------------------------------------------
# 测算参数与结果样例（基线：305,000 / 81,000 / 63,850 / 17,150 / 17.7843 …）
# ---------------------------------------------------------------------------


def sample_cost_params() -> CostParams:
    """旧 API 默认基线参数（新增成本项均为 0，不改变基线）。"""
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


def sample_cost_params_community() -> CostParams:
    """社区店示例参数（用于对比样例）。"""
    return CostParams(
        brand_name="示例奶茶品牌",
        store_type="community",
        store_area=50.0,
        employees=3,
        franchise_fee=80000.0,
        monthly_rent=6000.0,
        deposit_months=3,
        decoration_cost_per_sqm=1200.0,
        equipment_cost=60000.0,
        initial_material_cost=8000.0,
        other_initial_cost=10000.0,
        average_salary=4500.0,
        daily_customers=110.0,
        average_order_value=20.0,
        material_cost_ratio=0.33,
        monthly_utilities=1800.0,
        monthly_other_cost=2200.0,
        operating_days_per_month=30.0,
        budget=300000.0,
    )


def sample_calc_result() -> CalcResult:
    """与旧 API 默认基线完全一致的 CalcResult 样例。"""
    user_src = SourceRef.user("用户输入：初始投入与月度经营参数")
    assumption_scn = SourceRef.assumption("三情景假设：客流 ×1.2/1.0/×0.8，食材率 ∓2 个百分点")
    assumption_sens = SourceRef.assumption("敏感性假设：日客流档位 = 基准 150 × (0.6~1.4)")

    initial_items = [
        CostItem("franchise_fee", "加盟费", 80000.0, "initial", "一次性投入", user_src),
        CostItem("rent_deposit", "租金押金（3 个月）", 30000.0, "initial", "一次性投入", user_src),
        CostItem("decoration_cost", "装修工程（40㎡ × 1,500 元/㎡）", 60000.0, "initial", "一次性投入", user_src),
        CostItem("equipment_cost", "设备购置", 100000.0, "initial", "一次性投入", user_src),
        CostItem("initial_material_cost", "首批物料", 15000.0, "initial", "一次性投入", user_src),
        CostItem("other_initial_cost", "其他一次性", 20000.0, "initial", "一次性投入", user_src),
    ]
    monthly_items = [
        CostItem("rent", "月租金", 10000.0, "monthly", "月度经营", user_src, is_recurring=True),
        CostItem("labor", "人工成本（4 人）", 20000.0, "monthly", "月度经营", user_src, is_recurring=True),
        CostItem("material", "食材成本（营收 × 35%）", 28350.0, "monthly", "月度经营", user_src, is_recurring=True),
        CostItem("utilities", "水电燃气", 2500.0, "monthly", "月度经营", user_src, is_recurring=True),
        CostItem("other_monthly", "其他月度费用", 3000.0, "monthly", "月度经营", user_src, is_recurring=True),
    ]

    scenarios = {
        "optimistic": ScenarioResult(
            name="optimistic",
            label="乐观",
            daily_customers=180.0,
            monthly_revenue=97200.0,
            monthly_total_cost=67576.0,
            monthly_net_profit=29624.0,
            payback_months=10.2957061842,
            cumulative_payback_month=10.2957061842,
            break_even_daily_customers=98.1205085683,
            assumptions={"traffic_multiplier": 1.2, "material_delta": -0.02},
            note="示例情景：客流 +20%、食材率 -2pp",
        ),
        "neutral": ScenarioResult(
            name="neutral",
            label="中性",
            daily_customers=150.0,
            monthly_revenue=81000.0,
            monthly_total_cost=63850.0,
            monthly_net_profit=17150.0,
            payback_months=17.7842565598,
            cumulative_payback_month=17.7842565598,
            break_even_daily_customers=101.1396011396,
            assumptions={"traffic_multiplier": 1.0, "material_delta": 0.0},
            note="基准情景",
        ),
        "pessimistic": ScenarioResult(
            name="pessimistic",
            label="悲观",
            daily_customers=120.0,
            monthly_revenue=64800.0,
            monthly_total_cost=59476.0,
            monthly_net_profit=5324.0,
            payback_months=57.2877535687,
            cumulative_payback_month=57.2877535687,
            break_even_daily_customers=104.3503821282,
            assumptions={"traffic_multiplier": 0.8, "material_delta": 0.02},
            note="示例情景：客流 -20%、食材率 +2pp",
        ),
    }

    sensitivity = [
        SensitivityPoint(
            factor="daily_customers",
            factor_label="日客流",
            value=90.0,
            monthly_revenue=48600.0,
            monthly_net_profit=-3910.0,
            payback_months=None,
            break_even_daily_customers=101.1396011396,
            note="低于保本客流，无法回本",
        ),
        SensitivityPoint(
            factor="daily_customers",
            factor_label="日客流",
            value=120.0,
            monthly_revenue=64800.0,
            monthly_net_profit=6620.0,
            payback_months=46.0725075529,
            break_even_daily_customers=101.1396011396,
        ),
        SensitivityPoint(
            factor="daily_customers",
            factor_label="日客流",
            value=150.0,
            monthly_revenue=81000.0,
            monthly_net_profit=17150.0,
            payback_months=17.7842565598,
            break_even_daily_customers=101.1396011396,
            is_base=True,
        ),
        SensitivityPoint(
            factor="daily_customers",
            factor_label="日客流",
            value=180.0,
            monthly_revenue=97200.0,
            monthly_net_profit=27680.0,
            payback_months=11.0187861272,
            break_even_daily_customers=101.1396011396,
        ),
        SensitivityPoint(
            factor="daily_customers",
            factor_label="日客流",
            value=210.0,
            monthly_revenue=113400.0,
            monthly_net_profit=38210.0,
            payback_months=7.9822036116,
            break_even_daily_customers=101.1396011396,
        ),
    ]

    tornado = [
        TornadoItem(
            factor="daily_customers",
            factor_label="日客流",
            low_value=120.0,
            high_value=180.0,
            base_value=150.0,
            target_metric="monthly_net_profit",
            low_target=6620.0,
            high_target=27680.0,
            base_target=17150.0,
            low_profit=6620.0,
            high_profit=27680.0,
            low_break_even_daily_customers=101.1396011396,
            high_break_even_daily_customers=101.1396011396,
            swing=21060.0,
            note="基准 ±20%",
        ),
        TornadoItem(
            factor="average_order_value",
            factor_label="客单价",
            low_value=16.2,
            high_value=19.8,
            base_value=18.0,
            target_metric="monthly_net_profit",
            low_target=11885.0,
            high_target=22415.0,
            base_target=17150.0,
            low_profit=11885.0,
            high_profit=22415.0,
            low_break_even_daily_customers=112.3773345996,
            high_break_even_daily_customers=91.9450919451,
            swing=10530.0,
            note="基准 ±10%",
        ),
        TornadoItem(
            factor="material_cost_ratio",
            factor_label="食材成本率",
            low_value=0.32,
            high_value=0.38,
            base_value=0.35,
            target_metric="monthly_net_profit",
            low_target=19580.0,
            high_target=14720.0,
            base_target=17150.0,
            low_profit=19580.0,
            high_profit=14720.0,
            low_break_even_daily_customers=96.6775599129,
            high_break_even_daily_customers=106.0334528076,
            swing=4860.0,
            note="基准 ±3 个百分点",
        ),
        TornadoItem(
            factor="monthly_rent",
            factor_label="月租金",
            low_value=8000.0,
            high_value=12000.0,
            base_value=10000.0,
            target_metric="monthly_net_profit",
            low_target=19150.0,
            high_target=15150.0,
            base_target=17150.0,
            low_profit=19150.0,
            high_profit=15150.0,
            low_break_even_daily_customers=95.4415954416,
            high_break_even_daily_customers=106.8376068376,
            swing=4000.0,
            note="基准 ±20%",
        ),
    ]

    return CalcResult(
        total_initial_investment=305000.0,
        monthly_revenue=81000.0,
        monthly_total_cost=63850.0,
        monthly_net_profit=17150.0,
        profit_margin=0.2117283951,
        payback_months=17.7842565598,
        payback_note="静态回本 = 初始投入 ÷ 稳态月净利（未计爬坡期与时间价值）",
        cumulative_payback_month=17.7842565598,
        monthly_roi=0.0562295082,
        annual_roi=0.6747540984,
        break_even_daily_customers=101.1396011396,
        break_even_daily_customers_rounded=102,
        break_even_monthly_revenue=54615.3846153846,
        fixed_monthly_costs=35500.0,
        initial_investment_items=initial_items,
        monthly_cost_items=monthly_items,
        monthly_revenue_range=RangeValue(
            57600.0, 81000.0, 108000.0, "元/月",
            source=SourceRef.assumption("示例营收区间：日客流 120~180 × 客单价 16~20"),
        ),
        monthly_net_profit_range=RangeValue(
            1940.0, 17150.0, 34700.0, "元/月",
            source=SourceRef.assumption("示例净利区间：按月营收区间与固定成本推算"),
        ),
        payback_months_range=RangeValue(
            8.7896253602, 17.7842565598, 157.2164948454, "月",
            source=SourceRef.assumption("示例回本区间：初始投入 ÷ 月净利区间"),
        ),
        scenarios=scenarios,
        sensitivity=sensitivity,
        tornado=tornado,
        budget=300000.0,
        budget_status="over",
        budget_remaining=0.0,
        budget_exceeded=5000.0,
        params_snapshot=sample_cost_params().to_dict(),
        ramp=[],
        warnings=[],
        sources=[
            user_src,
            assumption_scn,
            assumption_sens,
        ],
    )


def sample_calc_result_community() -> CalcResult:
    """社区店示例测算结果（236,000 投入 / 66,000 月营收 / 20,720 月净利 / 11.39 月回本）。"""
    user_src = SourceRef.user("用户输入：社区店示例参数")
    return CalcResult(
        total_initial_investment=236000.0,
        monthly_revenue=66000.0,
        monthly_total_cost=45280.0,
        monthly_net_profit=20720.0,
        profit_margin=0.3139393939,
        payback_months=11.38996139,
        payback_note="静态回本 = 初始投入 ÷ 稳态月净利（示例）",
        cumulative_payback_month=11.38996139,
        monthly_roi=0.0877966102,
        annual_roi=1.053559322,
        break_even_daily_customers=58.4577114428,
        break_even_daily_customers_rounded=59,
        break_even_monthly_revenue=35074.6268656716,
        fixed_monthly_costs=23500.0,
        initial_investment_items=[
            CostItem("franchise_fee", "加盟费", 80000.0, "initial", "一次性投入", user_src),
            CostItem("rent_deposit", "租金押金（3 个月）", 18000.0, "initial", "一次性投入", user_src),
            CostItem("decoration_cost", "装修工程（50㎡ × 1,200 元/㎡）", 60000.0, "initial", "一次性投入", user_src),
            CostItem("equipment_cost", "设备购置", 60000.0, "initial", "一次性投入", user_src),
            CostItem("initial_material_cost", "首批物料", 8000.0, "initial", "一次性投入", user_src),
            CostItem("other_initial_cost", "其他一次性", 10000.0, "initial", "一次性投入", user_src),
        ],
        monthly_cost_items=[
            CostItem("rent", "月租金", 6000.0, "monthly", "月度经营", user_src, is_recurring=True),
            CostItem("labor", "人工成本（3 人）", 13500.0, "monthly", "月度经营", user_src, is_recurring=True),
            CostItem("material", "食材成本（营收 × 33%）", 21780.0, "monthly", "月度经营", user_src, is_recurring=True),
            CostItem("utilities", "水电燃气", 1800.0, "monthly", "月度经营", user_src, is_recurring=True),
            CostItem("other_monthly", "其他月度费用", 2200.0, "monthly", "月度经营", user_src, is_recurring=True),
        ],
        scenarios={
            "neutral": ScenarioResult(
                name="neutral",
                label="中性",
                daily_customers=110.0,
                monthly_revenue=66000.0,
                monthly_total_cost=45280.0,
                monthly_net_profit=20720.0,
                payback_months=11.38996139,
                cumulative_payback_month=11.38996139,
                break_even_daily_customers=58.4577114428,
                assumptions={"traffic_multiplier": 1.0, "material_delta": 0.0},
                note="社区店示例基准情景",
            ),
        },
        budget=300000.0,
        budget_status="within",
        budget_remaining=64000.0,
        budget_exceeded=0.0,
        params_snapshot=sample_cost_params_community().to_dict(),
        ramp=[],
        warnings=[],
        sources=[user_src],
    )


# ---------------------------------------------------------------------------
# 画像 / 方案版本 / 对比 / 报告样例
# ---------------------------------------------------------------------------


def sample_user_profile() -> UserProfile:
    return UserProfile(
        budget=300000.0,
        city="成都",
        business_district="春熙路",
        category="奶茶",
        brand="示例奶茶品牌",
        store_type="mall",
        area_sqm=40.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="conservative",
        franchise_fee=80000.0,
        monthly_rent=10000.0,
        average_salary=5000.0,
        reference_store=ReferenceStore(
            daily_customers=150.0,
            traffic_index=1160.67,
            average_order_value=18.0,
            store_name="示例参考店（同品牌）",
            city="成都",
            month=SAMPLE_MONTH,
            source=SourceRef.user("示例参考店数据（用户提供）"),
            note="参考店用于校准指数→客流（示例数字）",
        ),
    )


def sample_plan_version(version_id: str = "ver-sample-0001") -> PlanVersion:
    return PlanVersion(
        version_id=version_id,
        plan_id="plan-sample-0001",
        version_no=1,
        label="示例方案 v1（商场店）",
        parent_version_id=None,
        status="confirmed",
        profile=sample_user_profile(),
        site=sample_site_spec_mall(),
        candidate_sites=[sample_site_spec_mall(), sample_site_spec_community()],
        snapshot=sample_snapshot_mall(),
        params=sample_cost_params(),
        assumptions=sample_revenue_estimate().assumptions,
        revenue=sample_revenue_estimate(),
        calc=sample_calc_result(),
        confirmations=[],
        created_at="2026-09-30T10:00:00+08:00",
        applied_at=None,
        notes="T0 预置样例",
    )


def sample_comparison_result() -> ComparisonResult:
    v1 = sample_plan_version()
    v2 = PlanVersion(
        version_id="ver-sample-0002",
        plan_id="plan-sample-0002",
        version_no=1,
        label="示例方案 v1（社区店）",
        status="confirmed",
        profile=sample_user_profile(),
        site=sample_site_spec_community(),
        params=sample_cost_params_community(),
        calc=sample_calc_result_community(),
        created_at="2026-09-30T10:05:00+08:00",
        notes="T0 预置样例",
    )
    return ComparisonResult(
        columns=[
            ComparisonColumn(
                id=v1.version_id,
                label=v1.label,
                plan_id=v1.plan_id,
                version_id=v1.version_id,
                plan_name="商场店方案",
                version_no=1,
                created_at=v1.created_at,
                is_baseline=True,
            ),
            ComparisonColumn(
                id=v2.version_id,
                label=v2.label,
                plan_id=v2.plan_id,
                version_id=v2.version_id,
                plan_name="社区店方案",
                version_no=1,
                created_at=v2.created_at,
                is_baseline=False,
            ),
        ],
        rows=[
            ComparisonRow(
                key="initial_investment",
                label="初始投入",
                values=[305000.0, 236000.0],
                unit="元",
                delta_vs_baseline=[0.0, -69000.0],
                kind="number",
            ),
            ComparisonRow(
                key="monthly_revenue_range",
                label="月营收区间",
                values=[
                    RangeValue(57600.0, 81000.0, 108000.0, "元/月"),
                    RangeValue(48000.0, 66000.0, 88000.0, "元/月"),
                ],
                unit="元/月",
                delta_vs_baseline=[0.0, -15000.0],
                kind="range",
            ),
            ComparisonRow(
                key="monthly_net_profit_range",
                label="月净利区间",
                values=[
                    RangeValue(1940.0, 17150.0, 34700.0, "元/月"),
                    RangeValue(6200.0, 20720.0, 33000.0, "元/月"),
                ],
                unit="元/月",
                delta_vs_baseline=[0.0, 3570.0],
                kind="range",
            ),
            ComparisonRow(
                key="payback_months",
                label="回本周期",
                values=[17.7842565598, 11.38996139],
                unit="月",
                delta_vs_baseline=[0.0, -6.3942951698],
                kind="number",
            ),
            ComparisonRow(
                key="break_even_daily_customers",
                label="保本日客流",
                values=[101.1396011396, 58.4577114428],
                unit="人/日",
                delta_vs_baseline=[0.0, -42.6818896968],
                kind="number",
            ),
            ComparisonRow(
                key="key_risks",
                label="关键风险",
                values=[
                    ["示例：预算超支 5,000 元", "示例：悲观情景回本 57.3 个月"],
                    ["示例：位置数据为 mock 样例"],
                ],
                unit="",
                delta_vs_baseline=[],
                kind="list",
            ),
        ],
        baseline_index=0,
        highlights=[
            "示例对比：社区店初始投入低 69,000 元、月净利中值高 3,570 元、回本快约 6.4 个月（示例数据，非真实结论）",
        ],
        warnings=["示例数据（mock），不可作为真实投资依据"],
        generated_at="2026-09-30T10:10:00+08:00",
    )


def sample_report_data() -> ReportData:
    """最小报告样例（完整报告由 T6 build_report 生成；这里仅供 T7 界面先行开发）。"""
    calc = sample_calc_result()
    sections = [
        ReportSection(
            key="position",
            title="位置依据",
            body="示例：春熙路商圈客流指数（月均天级）工作日 862、周末 1240（示例数据，非实时，指数不是人数）。",
            items=[
                {"label": "工作日客流指数", "value": "862", "unit": "指数", "source": "客流分析－商圈－月均天级（示例数据）"},
                {"label": "周末客流指数", "value": "1240", "unit": "指数", "source": "客流分析－商圈－月均天级（示例数据）"},
            ],
        ),
        ReportSection(
            key="cost",
            title="成本拆分",
            body="初始投入 305,000 元；月度成本 63,850 元；月度净利 17,150 元。",
        ),
    ]
    risks = [
        RiskItem(
            code="BUDGET_OVER",
            title="预算超支",
            severity="medium",
            evidence="初始投入 305,000 元 > 预算 300,000 元，超支 5,000 元",
            message="按当前参数，初始投入超出预算 5,000 元。",
            suggestion="核实转让费/装修报价，或与房东协商押金月数与租金。",
        ),
        RiskItem(
            code="MOCK_DATA",
            title="位置数据为示例数据",
            severity="medium",
            evidence="is_mock=True",
            message="当前使用示例数据（mock），不是真实 MCP 数据。",
            suggestion="配置云睿 MCP 凭证并切换 LOCATION_PROVIDER=mcp 后重新取数；或实地核实客流。",
        ),
    ]
    disclaimer = (
        "本报告基于用户输入、公开资料与示例/模拟数据生成，不构成投资建议。"
        "位置指数不是人数、非实时；实际经营受选址、租金、竞争与运营等多重因素影响，"
        "请在签约前实地核实客流、租金、转让费与加盟条款。"
    )
    return ReportData(
        title="示例奶茶品牌 开店投资分析报告（示例）",
        subtitle="商场店 · 示例·春熙路商圈商场店 · 统计月份 202609",
        generated_at="2026-09-30T10:15:00+08:00",
        summary="示例摘要：初始投入 305,000 元，月净利（中性）17,150 元，静态回本约 17.8 个月。",
        key_metrics=[
            {"label": "初始投入", "value": "305,000", "unit": "元", "source": "用户输入"},
            {"label": "月营收（中性）", "value": "81,000", "unit": "元/月", "source": "示例假设"},
            {"label": "月净利（中性）", "value": "17,150", "unit": "元/月", "source": "确定性测算"},
            {"label": "静态回本", "value": "17.78", "unit": "个月", "source": "确定性测算"},
        ],
        sections=sections,
        risks=risks,
        verification_checklist=[
            "实地核实工作日与周末实际客流",
            "向房东确认租金、押金、递增条款与转让费",
            "核实加盟费、保证金与品牌权益金条款",
        ],
        sources=calc.sources,
        assumptions=sample_revenue_estimate().assumptions,
        applied_rules=[
            AppliedRule(
                rule="first_time_conservative",
                label="首次开店 - 保守调整",
                field="daily_customers",
                before=150.0,
                after=142.5,
                reason="首次开店经验不足，示例：捕获率下调 5%",
                severity="info",
                source=SourceRef.assumption("示例画像规则"),
            )
        ],
        disclaimer=disclaimer,
        markdown="# 示例奶茶品牌 开店投资分析报告（示例）\n\n> 示例数据（mock），不构成投资建议。\n",
        meta={"is_mock": True},
    )
