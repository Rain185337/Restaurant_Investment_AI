"""T6 报告构建单测（tests/unit/test_report_builder.py）。

覆盖：报告结构完整（12 个章节）、每段数值带来源编号、免责声明与模型局限、
不出现绝对保证词（正则断言）、mock 徽标与「指数 / 非实时」说明、画像规则渲染、
悲观情景与最坏现金需求、三情景/敏感性/方案对比/风险清单渲染、容忍 None 与 dict 入参、
Markdown 往返与 ReportData JSON 往返。
"""
from __future__ import annotations

import json
import re

import pytest

from ria.contracts import (
    AppliedRule,
    Assumption,
    ReportData,
    RevenueEstimate,
    RiaValidationError,
    SiteSnapshot,
    SourceRef,
    UserProfile,
)
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report, render_markdown, to_markdown
from tests.fixtures.samples import (
    sample_calc_result,
    sample_plan_version,
    sample_revenue_estimate,
    sample_snapshot_mall,
)

_FORBIDDEN_RE = re.compile("|".join(FORBIDDEN_ABSOLUTE_WORDS))

_EXPECTED_SECTIONS = [
    "executive_summary",
    "key_metrics",
    "location_basis",
    "cost_breakdown",
    "payback_breakeven",
    "scenarios",
    "sensitivity",
    "profile_adaptation",
    "comparison",
    "risks_checklist",
    "sources_assumptions",
    "disclaimer",
]


def _assert_no_absolute_words(texts) -> None:
    for text in texts:
        match = _FORBIDDEN_RE.search(text or "")
        assert match is None, f"报告中出现绝对化措辞：{match.group(0)!r} in {text[:80]!r}"


def _version_with_profile(**overrides):
    version = sample_plan_version()
    data = version.profile.to_dict()
    data.update(overrides)
    version.profile = UserProfile.from_dict(data)
    return version


def _non_mock_snapshot() -> SiteSnapshot:
    data = sample_snapshot_mall().to_dict()
    data["is_mock"] = False
    data["warnings"] = []
    data["site"]["is_mock"] = False
    if data["site"].get("source"):
        data["site"]["source"]["is_mock"] = False
    for source in data["sources"]:
        source["is_mock"] = False
    return SiteSnapshot.from_dict(data)


def _non_mock_revenue() -> RevenueEstimate:
    data = sample_revenue_estimate().to_dict()
    data["is_mock"] = False
    data["warnings"] = []
    # 样例 assumptions 的文案自带「示例数据（mock）」，构造非 mock 数据时一并清掉
    data["assumptions"] = []
    for source in data["sources"]:
        source["is_mock"] = False
    return RevenueEstimate.from_dict(data)


# ---------------------------------------------------------------------------
# 结构完整性与契约字段
# ---------------------------------------------------------------------------


def test_report_contains_all_sections_and_fields(
    sample_version, sample_calc, sample_revenue, sample_comparison
):
    report = build_report(sample_version, sample_calc, sample_revenue, sample_comparison)

    assert isinstance(report, ReportData)
    assert [s.key for s in report.sections] == _EXPECTED_SECTIONS
    assert "开店投资分析报告" in report.title
    assert "示例奶茶品牌" in report.title
    assert "商场店" in report.subtitle
    assert "202609" in report.subtitle
    assert "示例数据（mock）" in report.subtitle
    assert report.generated_at

    # 执行摘要：条件式 + 悲观情景 + 最坏现金需求 + 不替用户拍板
    assert "在当前假设下" in report.summary
    assert "悲观情景" in report.summary
    assert "最坏现金需求" in report.summary
    assert "由你" in report.summary

    # 关键指标：每项带来源编号
    assert report.key_metrics
    for metric in report.key_metrics:
        assert {"label", "value", "unit", "source"} <= set(metric)
        assert "[S" in metric["source"]

    # 来源 / 假设 / 规则 / 风险 / 核实清单
    assert report.sources and all(isinstance(s, SourceRef) for s in report.sources)
    assert any(s.is_mock for s in report.sources)
    assert report.assumptions and all(isinstance(a, Assumption) for a in report.assumptions)
    assert report.applied_rules and all(isinstance(r, AppliedRule) for r in report.applied_rules)
    assert report.risks and all(r.suggestion for r in report.risks)
    assert len(report.verification_checklist) == 3
    assert report.disclaimer and "不构成投资建议" in report.disclaimer
    assert report.markdown.startswith("# ")


def test_markdown_renders_every_section_and_disclaimer(sample_calc, sample_revenue):
    report = build_report(sample_plan_version(), sample_calc, sample_revenue)
    md = report.markdown
    for section in report.sections:
        assert f"## {section.title}" in md
    assert "不构成投资建议" in md
    assert "模型局限" in md
    assert "最值得先核实的三件事" in md
    for item in report.verification_checklist:
        assert item in md
    # 每个风险都带核实建议
    for risk in report.risks:
        assert risk.suggestion in md
    # 数据来源附录与 [S#] 编号
    assert "数据来源（[S#] 编号与正文引用一致）" in md
    assert "| S1 |" in md
    # 来源列出现在多个表中
    assert md.count("| 来源 |") >= 5


def test_number_source_tags_in_tables(sample_calc, sample_revenue):
    report = build_report(sample_plan_version(), sample_calc, sample_revenue)
    for key in ("key_metrics", "payback_breakeven", "scenarios", "sensitivity"):
        section = report.section(key)
        assert section is not None and section.tables
        for table in section.tables:
            headers = table["headers"]
            assert "来源" in headers
            source_idx = headers.index("来源")
            for row in table["rows"]:
                assert row[source_idx].startswith("[S"), f"{key} 表行缺少来源编号：{row}"
    # 成本明细逐项带来源
    cost_section = report.section("cost_breakdown")
    for table in cost_section.tables:
        assert "来源" in table["headers"]
        source_idx = table["headers"].index("来源")
        for row in table["rows"]:
            assert row[source_idx].startswith("[S") or row[source_idx] == "—"


def test_location_section_shows_month_mock_badge_and_index_wording(sample_calc, sample_revenue):
    report = build_report(sample_plan_version(), sample_calc, sample_revenue)
    md = report.markdown
    assert "统计月份：202609" in md
    assert "示例数据（mock）" in md
    assert "不是人数、非实时" in md
    assert "相对指数" in md
    # 位置数据来自快照（指数不是人数）
    assert "862.0 指数" in md and "1,240.0 指数" in md
    assert "14.64 家/km²" in md and "46 家" in md
    assert "1.77 km²" in md
    assert "品类基准 × 相对热度" in md


def test_non_mock_report_has_no_mock_badge(sample_calc):
    # version.snapshot / revenue / site 全部去掉 mock 标记
    version = sample_plan_version()
    version.snapshot = _non_mock_snapshot()
    version.revenue = _non_mock_revenue()
    # version.assumptions 来自 mock 营收样例（文案自带「示例数据（mock）」）
    version.assumptions = []
    if version.site is not None:
        version.site.is_mock = False
        if version.site.source is not None:
            version.site.source.is_mock = False
    clean = build_report(version, sample_calc, version.revenue)
    assert "示例数据（mock）" not in clean.markdown
    assert "非示例数据" in clean.subtitle
    assert "MOCK_DATA" not in clean.meta["risk_codes"]
    # 口径说明仍在（指数非人数 / 非实时）
    assert "不是人数、非实时" in clean.markdown


# ---------------------------------------------------------------------------
# 禁用绝对词 / 条件式表述
# ---------------------------------------------------------------------------


def test_no_absolute_guarantee_words_anywhere(
    sample_version, sample_calc, sample_revenue, sample_comparison
):
    report = build_report(sample_version, sample_calc, sample_revenue, sample_comparison)
    texts = (
        [report.title, report.subtitle, report.summary, report.disclaimer, report.markdown]
        + [s.title for s in report.sections]
        + [s.body for s in report.sections]
        + [r.title + r.evidence + r.message + r.suggestion for r in report.risks]
        + [r.label + r.reason for r in report.applied_rules]
        + [a.text for a in report.assumptions]
        + [v for m in report.key_metrics for v in m.values()]
    )
    _assert_no_absolute_words(texts)
    for word in ("保证", "稳赚", "一定赚钱", "必然"):
        assert word in FORBIDDEN_ABSOLUTE_WORDS
        assert word not in report.markdown


def test_conditional_sentences_present(sample_calc, sample_revenue):
    report = build_report(sample_plan_version(), sample_calc, sample_revenue)
    md = report.markdown
    # 若租金能谈到 X / 若日客流达到 Y，则 …
    assert "若月租金能从约 ¥10,000 谈到约 ¥8,000" in md
    assert "若日客流能做到约 210 人/日" in md
    assert "若日客流降到约 90 人/日" in md
    assert "在其他假设不变的前提下" in md
    # 不替用户拍板
    assert "自行决定" in report.summary
    assert "由你结合核实结果自行决定" in md


def test_hostile_upstream_warning_is_softened(sample_version, sample_calc):
    revenue = sample_revenue_estimate()
    revenue.warnings.append("稳赚不赔，保证收益，必然盈利，绝对可靠")
    snapshot = sample_snapshot_mall()
    snapshot.warnings.append("保证回本，包赚不亏")
    version = sample_plan_version()
    version.snapshot = snapshot
    version.revenue = revenue

    report = build_report(version, sample_calc, revenue)
    _assert_no_absolute_words([report.markdown, report.summary])
    assert "承诺" in report.markdown  #  softened：保证 → 承诺


# ---------------------------------------------------------------------------
# 画像适配 / 悲观情景 / 现金需求（不同画像的差异）
# ---------------------------------------------------------------------------


def test_applied_rules_rendered_and_differ_by_profile(sample_calc):
    conservative = build_report(_version_with_profile(risk_preference="conservative"), sample_calc)
    aggressive = build_report(_version_with_profile(risk_preference="aggressive"), sample_calc)

    cons_rules = {r.rule for r in conservative.applied_rules}
    agg_rules = {r.rule for r in aggressive.applied_rules}
    assert "conservative_pessimistic_traffic" in cons_rules
    assert "aggressive_pessimistic_display" in agg_rules
    assert "conservative_pessimistic_traffic" not in agg_rules

    assert "conservative_pessimistic_traffic" in conservative.markdown
    assert "aggressive_pessimistic_display" in aggressive.markdown
    assert "画像适配说明" in conservative.markdown
    assert "调整前" in conservative.markdown and "调整后" in conservative.markdown

    # 任何风险偏好下都展示悲观情景与最坏现金需求
    for report in (conservative, aggressive):
        assert "悲观情景" in report.markdown
        assert "最坏现金需求" in report.markdown
        assert report.section("scenarios") is not None
        assert "悲观" in "".join(
            cell for row in report.section("scenarios").tables[0]["rows"] for cell in row
        )


def test_worst_case_cash_need_grows_when_pessimistic_loses_money(sample_calc):
    calc = sample_calc_result()
    base_report = build_report(sample_plan_version(), calc)
    assert "最坏现金需求估算约 ¥305,000" in base_report.markdown

    calc.scenarios["pessimistic"].monthly_net_profit = -2000.0
    loss_report = build_report(sample_plan_version(), calc)
    # 305,000 + 2,000 × 6 个月 = 317,000
    assert "最坏现金需求估算约 ¥317,000" in loss_report.markdown
    assert "PESSIMISTIC_NEGATIVE_PROFIT" in loss_report.meta["risk_codes"]


def test_aggressive_profile_still_shows_pessimistic_and_cash_need(sample_calc):
    report = build_report(_version_with_profile(risk_preference="aggressive"), sample_calc)
    assert "悲观情景" in report.markdown
    assert "最坏现金需求" in report.markdown
    assert report.applied_rules


# ---------------------------------------------------------------------------
# 方案对比 / 风险 / 未确认字段
# ---------------------------------------------------------------------------


def test_comparison_section_rendered(sample_calc, sample_revenue, sample_comparison):
    report = build_report(sample_plan_version(), sample_calc, sample_revenue, sample_comparison)
    md = report.markdown
    assert "方案对比" in md
    assert "示例方案 v1（商场店）" in md and "示例方案 v1（社区店）" in md
    assert "较基准差值" in md
    assert "+¥3,570" in md and "-¥69,000" in md
    assert "不代表推荐结论" in md
    section = report.section("comparison")
    assert section is not None and section.tables
    assert "指标" == section.tables[0]["headers"][0]


def test_comparison_section_omitted_when_none(sample_calc, sample_revenue):
    report = build_report(sample_plan_version(), sample_calc, sample_revenue, None)
    assert "comparison" not in [s.key for s in report.sections]
    assert "方案对比" not in report.markdown


def test_unconfirmed_fields_from_version_extra_trigger_risk(sample_calc, sample_revenue):
    version = sample_plan_version()
    version.extra["unconfirmed_fields"] = ["budget", "area_sqm"]
    version.extra["slots"] = {"monthly_rent": {"status": "ai_inferred_unconfirmed"}}
    report = build_report(version, sample_calc, sample_revenue)
    assert "UNCONFIRMED_FIELDS" in report.meta["risk_codes"]
    assert report.meta["unconfirmed_fields"] == ["budget", "area_sqm", "monthly_rent"]
    assert "存在 AI 推断但未确认的字段" in report.markdown
    item = next(r for r in report.risks if r.code == "UNCONFIRMED_FIELDS")
    assert "预算（元）" in item.evidence


def test_risks_section_lists_severity_and_suggestions(sample_calc, sample_revenue):
    report = build_report(sample_plan_version(), sample_calc, sample_revenue)
    table = report.section("risks_checklist").tables[0]
    assert table["headers"][0] == "严重级"
    assert len(table["rows"]) == len(report.risks)
    severities = [row[0] for row in table["rows"]]
    assert _severities_ordered(severities)
    assert "MOCK_DATA" in report.meta["risk_codes"]
    assert "BUDGET_OVER" in report.meta["risk_codes"]


def _severities_ordered(severities) -> bool:
    order = {"高": 0, "中": 1, "低": 2}
    ranks = [order.get(s, 3) for s in severities]
    return ranks == sorted(ranks)


# ---------------------------------------------------------------------------
# 容错输入与往返
# ---------------------------------------------------------------------------


def test_build_report_tolerates_none_version_and_comparisons():
    report = build_report(None, sample_calc_result())
    assert isinstance(report, ReportData)
    assert "开店投资分析报告" in report.title
    assert "comparison" not in [s.key for s in report.sections]
    assert report.sources and report.summary and report.markdown
    assert report.meta["is_mock"] is False  # 无快照/营收 mock 标记
    assert "未提供位置数据快照" in report.markdown
    assert "SNAPSHOT_MISSING" in report.meta["risk_codes"]


def test_build_report_tolerates_mapping_inputs(sample_version, sample_calc, sample_revenue, sample_comparison):
    report = build_report(
        sample_version.to_dict(),
        sample_calc.to_dict(),
        sample_revenue.to_dict(),
        sample_comparison.to_dict(),
    )
    assert [s.key for s in report.sections] == _EXPECTED_SECTIONS
    assert report.markdown.startswith("# ")
    assert report.sources and report.applied_rules and report.risks


def test_build_report_falls_back_to_version_calc():
    version = sample_plan_version()
    report = build_report(version, None)
    assert "305,000" in report.markdown


def test_build_report_requires_calc():
    with pytest.raises(RiaValidationError):
        build_report(None, None)


def test_report_data_json_roundtrip_and_to_markdown(
    sample_version, sample_calc, sample_revenue, sample_comparison
):
    report = build_report(sample_version, sample_calc, sample_revenue, sample_comparison)
    restored = ReportData.from_dict(json.loads(report.to_json()))
    assert restored.to_dict() == report.to_dict()
    assert to_markdown(report) == report.markdown
    assert to_markdown(restored) == report.markdown

    # markdown 为空时可由结构化字段重新渲染
    blank_data = report.to_dict()
    blank_data["markdown"] = ""
    blank = ReportData.from_dict(blank_data)
    rendered = to_markdown(blank)
    assert rendered.startswith("# ")
    assert "## 关键指标表" in rendered
    assert "## 免责声明" in rendered
    assert "不构成投资建议" in rendered
    assert render_markdown(report) == render_markdown(restored)


def test_package_level_exports():
    import ria.report as report_pkg
    from ria.report.builder import build_report as builder_build
    from ria.report.risks import evaluate_risks as risks_evaluate
    from ria.report.rules import apply_profile_rules as rules_apply

    assert report_pkg.apply_profile_rules is rules_apply
    assert report_pkg.evaluate_risks is risks_evaluate
    assert report_pkg.build_report is builder_build
    assert callable(report_pkg.to_markdown)


def test_report_does_not_leak_credentials_or_query_strings():
    version = sample_plan_version()
    version.assumptions.append(
        Assumption(
            text="公开资料假设",
            source=SourceRef.public(
                "公开资料",
                url="https://example.com/report?token=SHOULD_NOT_APPEAR&id=1",
            ),
        )
    )
    report = build_report(version, sample_calc_result(), sample_revenue_estimate())
    assert "SHOULD_NOT_APPEAR" not in report.markdown
    assert "token=" not in report.markdown
    assert "https://example.com/report" in report.markdown


# ---------------------------------------------------------------------------
# D5：品牌/品类占位词（待定 / 未定 / …）视为未指定
# ---------------------------------------------------------------------------

_PLACEHOLDER_BRAND_VARIANTS = [
    "待定",
    "  待定  ",
    "待定！",
    "【待定】",
    "（待定）",
    "待 定",
    "未定",
    "还没定",
    "没想好",
    "暂未确定",
    "待确认",
    "暂无",
    "无",
    "无。",
    "未知",
    "-",
    "—",
    "TBD",
    "tbd",
    "N/A",
    "n/a",
    "None",
]


def _brand_version(brand=None, category=None, brand_name=""):
    """构造指定品牌/品类的版本（params.brand_name 默认清空，便于单独观察 profile 字段）。"""
    version = sample_plan_version()
    version.profile.brand = brand
    version.profile.category = category
    version.params.brand_name = brand_name
    return version


def test_placeholder_profile_brand_falls_back_to_category(sample_calc):
    version = _brand_version(brand="待定", category="奶茶")
    report = build_report(version, sample_calc)
    assert "奶茶 开店投资分析报告" in report.title
    assert "待定" not in report.title
    assert "待定" not in report.markdown
    assert report.meta["report_subject"] == "奶茶"
    assert report.markdown.startswith(f"# {report.title}")


def test_real_brand_is_preserved(sample_calc):
    version = _brand_version(brand="示例奶茶品牌", category="奶茶")
    report = build_report(version, sample_calc)
    assert "示例奶茶品牌 开店投资分析报告" in report.title
    assert report.meta["report_subject"] == "示例奶茶品牌"
    assert report.markdown.startswith("# 示例奶茶品牌 开店投资分析报告")


def test_placeholder_params_brand_name_is_filtered(sample_calc):
    by_category = build_report(_brand_version(brand="", category="奶茶", brand_name="待定"), sample_calc)
    assert "奶茶 开店投资分析报告" in by_category.title
    assert "待定" not in by_category.title

    by_profile_brand = build_report(
        _brand_version(brand="示例奶茶品牌", category="奶茶", brand_name=" 待定！"), sample_calc
    )
    assert "示例奶茶品牌 开店投资分析报告" in by_profile_brand.title
    assert "待定" not in by_profile_brand.title


@pytest.mark.parametrize("brand,category", [("", ""), (None, None), ("待定", "未定"), ("暂无", "未知"), ("-", "—")])
def test_missing_or_placeholder_brand_and_category_falls_back_to_default(sample_calc, brand, category):
    report = build_report(_brand_version(brand=brand, category=category), sample_calc)
    assert report.meta["report_subject"] == "餐饮项目"
    assert report.title == "餐饮项目 开店投资分析报告"
    assert report.markdown.startswith("# 餐饮项目 开店投资分析报告")


@pytest.mark.parametrize("placeholder", _PLACEHOLDER_BRAND_VARIANTS)
def test_placeholder_brand_variants_are_filtered(sample_calc, placeholder):
    report = build_report(_brand_version(brand=placeholder, category="奶茶"), sample_calc)
    assert report.title == "奶茶 开店投资分析报告"
    assert report.meta["report_subject"] == "奶茶"


@pytest.mark.parametrize("placeholder", ["待定", "未定", "未知", "-", "TBD"])
def test_placeholder_category_also_falls_back_to_default(sample_calc, placeholder):
    report = build_report(_brand_version(brand="待定", category=placeholder), sample_calc)
    assert report.title == "餐饮项目 开店投资分析报告"


# ---------------------------------------------------------------------------
# D6：comparison 文本（列/行标签、单元格、列表值、highlights）统一软化禁用词
# ---------------------------------------------------------------------------


def test_comparison_texts_are_softened_d6(sample_calc, sample_revenue):
    from tests.fixtures.samples import sample_comparison_result

    comparison = sample_comparison_result()
    # 模拟 T5 compare() 把 T3 警告（含「…不是保证值」）放进 key_risks，并夹带其它禁用词
    for row in comparison.rows:
        if row.key == "key_risks":
            row.values = [
                [
                    "日客流、客单价、月营收均为估算区间，不是保证值。",
                    "稳赚不赔，保证收益，必然盈利，绝对可靠，包赚，一定赚钱，肯定赚",
                ],
                ["示例：位置数据为 mock 样例"],
            ]
        if row.key == "initial_investment":
            row.label = "初始投入（保证准确）"
            row.note = "保证备注：不得出现在报告里"
    comparison.columns[0].label = "商场店方案（稳赚）"
    comparison.highlights = ["稳赚不赔的对比要点，不是保证值"]
    comparison.warnings = ["保证对比无误"]

    report = build_report(sample_plan_version(), sample_calc, sample_revenue, comparison)
    md = report.markdown
    dumped = json.dumps(report.to_dict(), ensure_ascii=False)
    for name, text in (("markdown", md), ("to_dict", dumped)):
        hits = [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in text]
        assert hits == [], f"D6：{name} 出现禁用词 {hits}"

    # 否定句改为中性说法，不出现「不是承诺值」
    assert "不构成承诺" in md
    assert "不是承诺值" not in md
    # 文字主体与数字口径保留
    assert "日客流、客单价、月营收均为估算区间" in md
    assert "305,000" in md and "236,000" in md
    assert "商场店方案（稳健获利）" in md
    assert "保证备注" not in md


def test_comparison_section_table_cells_have_no_forbidden_words(sample_calc, sample_revenue):
    from tests.fixtures.samples import sample_comparison_result

    comparison = sample_comparison_result()
    for row in comparison.rows:
        if row.key == "key_risks":
            row.values = [["示例：营收为估算区间，不是保证值。"], ["示例：位置数据为 mock 样例"]]
    report = build_report(sample_plan_version(), sample_calc, sample_revenue, comparison)
    section = report.section("comparison")
    assert section is not None
    table = section.tables[0]
    for text in [table.get("note", "")] + list(table["headers"]) + [
        cell for row in table["rows"] for cell in row
    ]:
        assert [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in (text or "")] == []


# ---------------------------------------------------------------------------
# R3：成本参数为表单示例默认值（extras["defaults_used"]）在报告中显式声明
# ---------------------------------------------------------------------------


def test_defaults_used_true_adds_risk_assumption_and_declaration(sample_calc, sample_revenue):
    version = sample_plan_version()
    version.params.extras = {**(version.params.extras or {}), "defaults_used": True}
    report = build_report(version, sample_calc, sample_revenue)

    assert report.meta["defaults_used"] is True
    assert "COST_DEFAULTS_USED" in report.meta["risk_codes"]
    risk = next(r for r in report.risks if r.code == "COST_DEFAULTS_USED")
    assert risk.severity == "medium"
    assert "示例默认值" in risk.evidence

    added = [a for a in report.assumptions if a.field == "defaults_used"]
    assert len(added) == 1
    assert added[0].source is not None and added[0].source.kind == "assumption"
    assert "示例默认值" in added[0].text and "需按实际核实" in added[0].text

    md = report.markdown
    assert "参数来源声明" in md
    assert "示例默认值" in md and "需按实际核实" in md
    assert "COST_DEFAULTS_USED" in md
    # 结构化输出也带声明，且全文无禁用词
    structured = report.to_dict()
    assert any(a["field"] == "defaults_used" for a in structured["assumptions"])
    dumped = json.dumps(structured, ensure_ascii=False)
    for name, text in (("markdown", md), ("to_dict", dumped)):
        assert [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in text] == [], name


def test_defaults_used_missing_or_false_has_no_risk_and_no_declaration(sample_calc, sample_revenue):
    for extras in ({}, {"defaults_used": False}):
        version = sample_plan_version()
        version.params.extras = dict(extras)
        report = build_report(version, sample_calc, sample_revenue)
        assert report.meta["defaults_used"] is False
        assert "COST_DEFAULTS_USED" not in report.meta["risk_codes"]
        assert not [a for a in report.assumptions if a.field == "defaults_used"]
        assert "示例默认值" not in report.markdown
        assert "参数来源声明" not in report.markdown


def test_defaults_used_read_from_calc_params_snapshot(sample_calc):
    calc = sample_calc_result()
    calc.params_snapshot["extras"] = {"defaults_used": True}
    report = build_report(None, calc)
    assert report.meta["defaults_used"] is True
    assert "COST_DEFAULTS_USED" in report.meta["risk_codes"]
    assert "参数来源声明" in report.markdown
    assert "示例默认值" in report.markdown
