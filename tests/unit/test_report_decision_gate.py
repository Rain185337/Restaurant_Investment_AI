"""P0-4 三层决策门禁与招商话术照妖镜集成单测（AC-8 / AC-9）。

覆盖：
- 26 类风险码 100% 映射到 hard_kill / negotiable / verify_required（无遗漏、无多余）；P1 后 23→26；
- classify_risk_tiers 状态机（red_blocked / amber_negotiate / blue_verify_first / green_conditional）
  与 severity 条件分流（RENT_RATIO_HIGH / SELF_CANNIBALIZATION / TIME_SLOT_MISMATCH / AUDIENCE_MISMATCH）；
- 5 类新风险码通过 estimate → evaluate_risks 实际触发（价格带 / 客群 / 时段 / 蚕食 / 招商宣称）；
- build_report 输出三层门禁汇总、逆向底线三数与招商口径核验（meta + markdown），禁用词 0 命中。
"""
from __future__ import annotations

import copy
import pathlib

import pytest

from ria.calc.engine import compute
from ria.contracts import (
    AppliedRule,
    Assumption,
    PlanVersion,
    RiskItem,
    SourceRef,
    UserProfile,
)
from ria.location import MockLocationProvider
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report
from ria.report.config import load_profile_rules_config
from ria.report.reverse_stress import evaluate_reverse_stress
from ria.report.risks import RISK_CODES, classify_risk_tiers, evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import estimate
from ria.scenarios import build_plan_draft

MONTH = "202609"


@pytest.fixture(scope="module")
def mock_data():
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {s.type: s for s in sites}
    return {
        "sites": sites,
        "snapshots": {
            "mall": provider.fetch_snapshot(by_type["mall"], MONTH),
            "community": provider.fetch_snapshot(by_type["community"], MONTH),
        },
    }


def _profile(store_type: str = "community", **overrides) -> UserProfile:
    values = dict(
        budget=300000.0, city="成都", business_district="建设路", category="奶茶",
        brand="示例奶茶", store_type=store_type, area_sqm=40.0,
        experience="first_time", involvement="full_time", risk_preference="conservative",
    )
    values.update(overrides)
    return UserProfile(**values)


def _chain(snapshot, profile, *, params=None, brand=None):
    if params is None:
        params = build_plan_draft(profile.store_type or "community", profile).params
    if brand is not None:
        params = copy.deepcopy(params)
        params.brand_name = brand
        profile = copy.deepcopy(profile)
        profile.brand = brand
    est = estimate(snapshot, profile, params)
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    return profile, est, outcome, calc


def _codes(risks):
    return {r.code for r in risks}


def _mutate(snapshot, mutator):
    from ria.contracts import SiteSnapshot

    data = copy.deepcopy(snapshot.to_dict())
    mutator(data)
    return SiteSnapshot.from_dict(data)


# ---------------------------------------------------------------------------
# 映射完整性
# ---------------------------------------------------------------------------


def test_all_26_risk_codes_mapped_to_tiers_without_gap_or_extra():
    assert len(RISK_CODES) == 30
    # 源码里有对应的 RiskItem(code=...)
    src = pathlib.Path("ria/report/risks.py").read_text(encoding="utf-8")
    for code in RISK_CODES:
        assert f'code="{code}"' in src, f"risks.py 缺少风险码实现：{code}"

    cfg = load_profile_rules_config()
    tiers = cfg["risk_tiers"]
    mapped: set[str] = set()
    for tier in ("hard_kill", "negotiable", "verify_required"):
        spec = tiers[tier]
        assert spec.get("label")
        mapped |= set(spec.get("codes") or [])
        mapped |= set((spec.get("severity_codes") or {}).keys())
    assert mapped == set(RISK_CODES), f"未映射/多余风险码：{mapped ^ set(RISK_CODES)}"
    # 三层都有 gate_status 文案
    for status in ("red_blocked", "amber_negotiate", "blue_verify_first", "green_conditional"):
        assert tiers["gate_status"].get(status)


# ---------------------------------------------------------------------------
# 门禁状态机
# ---------------------------------------------------------------------------


def _risk(code: str, severity: str = "medium") -> RiskItem:
    return RiskItem(code=code, title=code, severity=severity, evidence="e", message="m", suggestion="s")


def test_classify_gate_status_precedence():
    cfg = load_profile_rules_config()
    green = classify_risk_tiers([], config=cfg)
    assert green["gate_status"] == "green_conditional"
    assert green["counts"]["hard_kill"] == 0 and green["counts"]["unmapped"] == 0
    assert "🔴" not in green["gate_label"]

    verify_only = classify_risk_tiers([_risk("MOCK_DATA"), _risk("COST_DEFAULTS_USED")], config=cfg)
    assert verify_only["gate_status"] == "blue_verify_first"
    assert verify_only["counts"]["verify_required"] == 2

    negotiable_only = classify_risk_tiers(
        [_risk("BUDGET_OVER"), _risk("MOCK_DATA")], config=cfg
    )
    assert negotiable_only["gate_status"] == "amber_negotiate"
    assert negotiable_only["counts"]["negotiable"] == 1
    assert negotiable_only["counts"]["verify_required"] == 1

    hard = classify_risk_tiers(
        [_risk("PAYBACK_UNRECOVERABLE", "high"), _risk("BUDGET_OVER")], config=cfg
    )
    assert hard["gate_status"] == "red_blocked"
    assert hard["counts"]["hard_kill"] == 1
    assert [i["code"] for i in hard["hard_kill"]] == ["PAYBACK_UNRECOVERABLE"]
    assert hard["tier_labels"]["hard_kill"] == "红线拦截"


def test_classify_severity_conditioned_codes():
    cfg = load_profile_rules_config()
    # RENT_RATIO_HIGH: high → hard_kill；medium → negotiable
    hi = classify_risk_tiers([_risk("RENT_RATIO_HIGH", "high")], config=cfg)
    assert hi["gate_status"] == "red_blocked"
    mid = classify_risk_tiers([_risk("RENT_RATIO_HIGH", "medium")], config=cfg)
    assert mid["gate_status"] == "amber_negotiate"
    # 其余三组同理
    for code in ("SELF_CANNIBALIZATION", "TIME_SLOT_MISMATCH", "AUDIENCE_MISMATCH"):
        assert classify_risk_tiers([_risk(code, "high")], config=cfg)["gate_status"] == "red_blocked"
        assert classify_risk_tiers([_risk(code, "medium")], config=cfg)["gate_status"] == "amber_negotiate"
        # low 不在任何 tier → unmapped（提醒配置维护）
        low = classify_risk_tiers([_risk(code, "low")], config=cfg)
        assert low["gate_status"] == "green_conditional"
        assert low["counts"]["unmapped"] == 1


# ---------------------------------------------------------------------------
# 5 类新风险码实际触发
# ---------------------------------------------------------------------------


def test_price_tier_mismatch_triggered(mock_data):
    snap = _mutate(
        mock_data["snapshots"]["mall"],
        lambda d: d["demographics"].__setitem__(
            "dining_consumption_level", {"0-49": 0.80, "50-99": 0.15, "100-199": 0.05}
        ),
    )
    profile = _profile("mall", category="火锅", brand="示例火锅")
    est = estimate(snap, profile, build_plan_draft("mall", profile).params)
    assert est.extra["price_tier_fit"]["mismatch"] is True
    calc = compute(build_plan_draft("mall", profile).params, profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=build_plan_draft("mall", profile).params)
    item = next((r for r in risks if r.code == "PRICE_TIER_MISMATCH"), None)
    assert item is not None and item.severity == "medium"
    assert "客单价锚点" in item.evidence and "期望消费" in item.evidence
    gate = classify_risk_tiers(risks)
    assert any(i["code"] == "PRICE_TIER_MISMATCH" for i in gate["negotiable"])


def test_audience_mismatch_triggered_high_and_medium(mock_data):
    def strip_young(d):
        d["demographics"]["age_distribution"] = {"45-49": 0.4, "50-54": 0.4, "55-59": 0.2}
        d["demographics"]["dining_preference"] = {"火锅": 0.5, "家常菜": 0.5}
        d["demographics"]["tgi"] = {"age:19-24": 0.4, "age:25-29": 0.5}
        d["visitor_profile"].pop("dining_preference", None)

    snap = _mutate(mock_data["snapshots"]["mall"], strip_young)
    profile = _profile("mall", category="奶茶", brand="示例奶茶")
    est = estimate(snap, profile, build_plan_draft("mall", profile).params)
    assert est.extra["audience_fit"]["score"] == pytest.approx(0.0, abs=1e-6)
    calc = compute(build_plan_draft("mall", profile).params, profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=build_plan_draft("mall", profile).params)
    item = next((r for r in risks if r.code == "AUDIENCE_MISMATCH"), None)
    assert item is not None and item.severity == "high"
    assert "匹配得分" in item.evidence
    gate = classify_risk_tiers(risks)
    assert any(i["code"] == "AUDIENCE_MISMATCH" for i in gate["hard_kill"])

    # 中等错配：构造得分落在 [0.30, 0.45)
    def mid_mismatch(d):
        d["demographics"]["age_distribution"] = {
            "19-24": 0.05, "25-29": 0.05, "30-34": 0.05, "40-44": 0.30, "45-49": 0.30, "50-54": 0.25,
        }
        d["demographics"]["dining_preference"] = {"快餐": 0.30, "奶茶/茶饮": 0.05, "其他": 0.65}
        d["demographics"]["tgi"] = {"age:19-24": 0.8, "age:25-29": 0.8}
        d["visitor_profile"].pop("dining_preference", None)
        d["visitor_profile"].pop("age_distribution", None)
        d["visitor_profile"].pop("tgi", None)

    snap_mid = _mutate(mock_data["snapshots"]["mall"], mid_mismatch)
    est_mid = estimate(snap_mid, profile, build_plan_draft("mall", profile).params)
    score = est_mid.extra["audience_fit"]["score"]
    assert 0.30 <= score < 0.45, f"期望中等错配得分，实际 {score}"
    calc_mid = compute(build_plan_draft("mall", profile).params, profile, revenue_inputs=est_mid.to_financial_inputs())
    risks_mid = evaluate_risks(profile, calc_mid, revenue=est_mid, snapshot=snap_mid, params=build_plan_draft("mall", profile).params)
    item_mid = next((r for r in risks_mid if r.code == "AUDIENCE_MISMATCH"), None)
    assert item_mid is not None and item_mid.severity == "medium"


def test_time_slot_mismatch_triggered_and_insufficient_not_triggered(mock_data):
    def late_peak(d):
        d["hourly_traffic"] = {
            "8": 10.0, "9": 10.0, "10": 10.0, "12": 100.0, "18": 150.0,
            "19": 180.0, "20": 300.0, "21": 320.0, "22": 280.0, "23": 240.0,
        }

    snap = _mutate(mock_data["snapshots"]["mall"], late_peak)
    profile = _profile("mall", category="早餐", brand="示例早餐")
    est = estimate(snap, profile, build_plan_draft("mall", profile).params)
    assert est.extra["time_slot_fit"]["status"] == "ok"
    assert est.extra["time_slot_fit"]["alignment_ratio"] < 0.55
    calc = compute(build_plan_draft("mall", profile).params, profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=build_plan_draft("mall", profile).params)
    item = next((r for r in risks if r.code == "TIME_SLOT_MISMATCH"), None)
    assert item is not None and item.severity == "high"
    assert "主营时段指数均值" in item.evidence
    gate = classify_risk_tiers(risks)
    assert any(i["code"] == "TIME_SLOT_MISMATCH" for i in gate["hard_kill"])

    # 既有夹具（17/18/19 三小时）→ insufficient_hours → 不误报
    snap_fix = mock_data["snapshots"]["mall"]
    profile_fix = _profile("mall", category="奶茶", brand="示例奶茶")
    est_fix = estimate(snap_fix, profile_fix, build_plan_draft("mall", profile_fix).params)
    assert est_fix.extra["time_slot_fit"]["status"] == "insufficient_hours"
    calc_fix = compute(build_plan_draft("mall", profile_fix).params, profile_fix, revenue_inputs=est_fix.to_financial_inputs())
    risks_fix = evaluate_risks(profile_fix, calc_fix, revenue=est_fix, snapshot=snap_fix, params=build_plan_draft("mall", profile_fix).params)
    assert "TIME_SLOT_MISMATCH" not in _codes(risks_fix)


def test_self_cannibalization_and_claim_risks_triggered(mock_data):
    def add_brand_items(d):
        d["competition"]["items"] = [
            {"name": "示例奶茶·春熙一店", "brand": "示例奶茶", "address": "示例地址", "distance_m": 280.0},
            {"name": "其他奶茶店", "brand": "其他品牌", "address": "示例地址", "distance_m": 350.0},
        ]

    snap = _mutate(mock_data["snapshots"]["mall"], add_brand_items)
    profile = _profile("mall", category="奶茶", brand="示例奶茶")
    params = build_plan_draft("mall", profile).params
    est = estimate(snap, profile, params)
    assert est.extra["self_cannibalization"]["count_500"] == 1
    calc = compute(params, profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=params)
    item = next((r for r in risks if r.code == "SELF_CANNIBALIZATION"), None)
    assert item is not None and item.severity == "high"
    assert "示例奶茶" in item.evidence
    assert "区域保护" in item.suggestion

    # 招商宣称核验：宣称月营收 30 万、回本 6 个月 → CLAIM_OVER_OPTIMISTIC
    p_claim = copy.deepcopy(params)
    p_claim.extras = {
        "franchise_claim": {"monthly_revenue": 300000.0, "payback_months": 6.0, "source_note": "招商会材料"}
    }
    risks_claim = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=p_claim)
    claim_item = next((r for r in risks_claim if r.code == "CLAIM_OVER_OPTIMISTIC"), None)
    assert claim_item is not None and claim_item.severity == "medium"
    assert "宣称月营收" in claim_item.evidence
    assert "POS" in claim_item.suggestion


# ---------------------------------------------------------------------------
# 报告集成：三层门禁汇总 + 逆向底线三数 + 招商核验 + 禁用词零命中
# ---------------------------------------------------------------------------


def _version(snapshot, profile, params, est, calc):
    return PlanVersion(
        version_id="v-p0",
        plan_id="plan-p0",
        version_no=1,
        label="P0 报告测试",
        status="confirmed",
        profile=profile,
        site=snapshot.site,
        snapshot=snapshot,
        params=params,
        assumptions=est.assumptions,
        revenue=est,
        calc=calc,
        created_at="2027-01-02T10:00:00+08:00",
    )


def test_report_integrates_decision_gate_reverse_stress_and_claim(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community", category="奶茶", brand="示例奶茶")
    params = build_plan_draft("community", profile).params
    profile, est, outcome, calc = _chain(snap, profile, params=params)
    # 注入招商宣称口径
    params_claim = copy.deepcopy(outcome.params)
    params_claim.extras = {
        **dict(params_claim.extras or {}),
        "franchise_claim": {"monthly_revenue": 260000.0, "payback_months": 5.0, "source_note": "招商材料"},
    }
    version = _version(snap, profile, params_claim, est, calc)
    report = build_report(version, calc, est)

    # meta 结构
    gate = report.meta["decision_gate"]
    assert gate["gate_status"] in {"red_blocked", "amber_negotiate", "blue_verify_first", "green_conditional"}
    assert gate["counts"]["unmapped"] == 0
    assert isinstance(gate["hard_kill"], list) and isinstance(gate["negotiable"], list)
    rs = report.meta["reverse_stress"]
    for key in (
        "target_payback_months", "max_affordable_rent", "rent_gap", "rent_cut_pct",
        "required_daily_customers", "safety_margin_pct",
        "working_capital_runway_months", "budget_buffer_runway_months",
        "stress_monthly_net_cashflow",
    ):
        assert key in rs
    assert rs["target_payback_months"] == 24.0  # 保守画像阈值
    claim = report.meta["franchise_claim"]
    assert claim["provided"] is True and claim["over_optimistic"] is True

    # markdown 内容：三层门禁汇总 / 逆向底线三数 / 招商核验
    md = report.markdown
    for keyword in (
        "决策门禁（三层）",
        "逆向底线与安全边际",
        "最高可承受月租金",
        "目标回本所需最低日客流",
        "客流安全边际",
        "低谷期现金存活月数",
        "招商口径核验",
        "CLAIM_OVER_OPTIMISTIC",
        "不构成投资建议",
    ):
        assert keyword in md, f"报告缺少关键内容：{keyword}"
    # 报告结构与既有章节保持兼容
    keys = [s.key for s in report.sections]
    assert keys[:4] == ["executive_summary", "key_metrics", "location_basis", "cost_breakdown"]
    assert keys[-2:] == ["sources_assumptions", "disclaimer"]
    # payback_breakeven 新表带来源编号
    payback = report.section("payback_breakeven")
    assert len(payback.tables) >= 2
    for table in payback.tables:
        headers = table["headers"]
        assert "来源" in headers
        idx = headers.index("来源")
        for row in table["rows"]:
            assert row[idx].startswith("[S")
    # 风险表保持 tables[0]，其后追加门禁表与招商核验表
    risks_section = report.section("risks_checklist")
    assert len(risks_section.tables[0]["rows"]) == len(report.risks)
    table_titles = [t.get("title") for t in risks_section.tables]
    assert "决策门禁（三层）" in table_titles
    assert "招商口径核验（照妖镜）" in table_titles
    # 禁用词零命中（整份报告 + 结构字段）
    haystack = "\n".join(
        [md, report.summary, report.disclaimer]
        + [r.evidence + r.message + r.suggestion for r in report.risks]
    )
    hits = [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in haystack]
    assert hits == [], f"报告出现绝对化措辞：{hits}"


def test_report_without_claim_has_no_claim_table(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community", category="奶茶", brand="示例奶茶")
    params = build_plan_draft("community", profile).params
    profile, est, outcome, calc = _chain(snap, profile, params=params)
    version = _version(snap, profile, outcome.params, est, calc)
    report = build_report(version, calc, est)
    assert report.meta["franchise_claim"] == {"provided": False}
    titles = [t.get("title") for t in report.section("risks_checklist").tables]
    assert "招商口径核验（照妖镜）" not in titles
    # 无宣称口径时不应出现 CLAIM_OVER_OPTIMISTIC
    assert "CLAIM_OVER_OPTIMISTIC" not in report.meta["risk_codes"]
    # 逆向底线与门禁仍存在
    assert "逆向底线与安全边际（P0-4）" in [
        t.get("title") for t in report.section("payback_breakeven").tables
    ]
    assert "决策门禁（三层）" in titles


def test_report_softens_claim_source_note_and_renders_gate_total_and_summary(mock_data):
    """回归：source_note 含禁用词必被软化；门禁状态行数量为总风险数；执行摘要含逆向底线三数。"""
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community", category="奶茶", brand="示例奶茶")
    params = build_plan_draft("community", profile).params
    params.extras = {
        **dict(params.extras or {}),
        "franchise_claim": {
            "monthly_revenue": 150000.0,
            "payback_months": 8.0,
            "source_note": "招商经理口头保证稳赚、一定赚钱",
        },
    }
    profile, est, outcome, calc = _chain(snap, profile, params=params)
    version = _version(snap, profile, outcome.params, est, calc)
    report = build_report(version, calc, est)

    # 1) 禁用词 0 命中（即使 source_note 含绝对化措辞）
    hits = [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in report.markdown]
    assert hits == [], f"source_note 禁用词穿透到报告：{hits}"

    # 2) 门禁状态行数量列为总风险数，而非 unmapped=0
    gate_table = next(
        t for t in report.section("risks_checklist").tables if t.get("title") == "决策门禁（三层）"
    )
    status_row = next(r for r in gate_table["rows"] if r[0] == "门禁状态")
    assert status_row[2] == str(len(report.risks))
    assert len(report.risks) > 0

    # 3) 执行摘要嵌入逆向底线三数
    assert "逆向底线" in report.summary
    assert "客流安全边际" in report.summary
    assert "营收压力下" in report.summary
