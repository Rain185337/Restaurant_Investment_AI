"""T6 报告构建：把 CalcResult / RevenueEstimate / ComparisonResult 组装成中文投资分析报告。

模板优先（不接真实 LLM、不访问网络）；不重新计算财务数字，只消费契约对象。
- ``build_report(version, calc, revenue=None, comparisons=None) -> ReportData``
- ``to_markdown(report) -> str``

报告结构（sections 顺序）：执行摘要 → 关键指标 → 位置依据 → 成本拆分 → 回本与保本 →
三情景 → 敏感性结论 → 画像适配说明 →（方案对比，若有）→ 风险与核实清单 →
数据来源/假设附录 → 免责声明。``ReportData.markdown`` 为完整中文 Markdown。
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Optional, Sequence

from ria.contracts import (
    COST_PARAM_LABELS,
    DAY_TYPE_LABELS,
    EXPERIENCE_LABELS,
    INVOLVEMENT_LABELS,
    RISK_LABELS,
    SEVERITY_LABELS,
    SOURCE_KIND_LABELS,
    STORE_TYPE_LABELS,
    AppliedRule,
    Assumption,
    CalcResult,
    ComparisonResult,
    ComparisonRow,
    CostParams,
    PlanVersion,
    RangeValue,
    ReportData,
    ReportSection,
    RevenueEstimate,
    RiaValidationError,
    RiskItem,
    SiteSnapshot,
    SourceRef,
    UserProfile,
    now_iso,
    snapshot_competition_count,
    snapshot_competition_density,
    snapshot_day_traffic,
    snapshot_demographic,
    snapshot_walk_area_km2,
)
from ria.report.advice import (
    DISCLAIMER,
    build_executive_summary,
    conditional_statements,
    soften_absolute_wording,
    top_verifications,
    worst_case_cash_need,
)
from ria.report.config import config_value, load_profile_rules_config, payback_threshold_months
from ria.report.formatting import fmoney, fmonths, fnum, fpct, frange
from ria.report.reverse_stress import (
    evaluate_franchise_claim,
    evaluate_reverse_stress,
    franchise_claim_from_params,
)
from ria.report.risks import classify_risk_tiers, defaults_used_flag, evaluate_risks
from ria.calc.cashflow import simulate_cashflow_timeline
from ria.calc.lifecycle import simulate_lifecycle_cashflow
from ria.calc.montecarlo import run_monte_carlo
from ria.report.rules import apply_profile_rules

__all__ = ["build_report", "to_markdown", "render_markdown"]

_SCENARIO_ORDER = ("optimistic", "neutral", "pessimistic")
_SCENARIO_LABELS = {"optimistic": "乐观", "neutral": "中性", "pessimistic": "悲观"}
_DAY_ORDER = ("workday", "weekend", "holiday")
_RISK_PREF_LABELS = {"conservative": "保守", "balanced": "均衡", "aggressive": "进取"}
_CALIBRATION_LABELS = {
    "reference_store": "参考店校准（同品牌/同品类参考店）",
    "category_benchmark": "品类基准 × 相对热度（显式锚点）",
    "peer_relative": "多候选点相对热度校准（peer_relative，半校准；适用于横向对比排序）",
    "district_relative": "同行政区基准相对热度校准（district_relative，半校准）",
    "uncalibrated": "未校准（缺少参考店与同口径基准，相对热度按 1.0）",
}
#: 非 CostParams 字段的展示标签
_EXTRA_FIELD_LABELS = {
    "total_initial_investment": "初始投入（元）",
    "payback_threshold_months": "回本风险阈值（月）",
    "capture_rate": "捕获率（提示系数）",
    "pessimistic_scenario_display": "是否展示悲观情景",
}


# ---------------------------------------------------------------------------
# 输入归一化（容忍 None / Mapping / 契约对象）
# ---------------------------------------------------------------------------


def _as_version(value: Any) -> Optional[PlanVersion]:
    if value is None:
        return None
    if isinstance(value, PlanVersion):
        return value
    if isinstance(value, Mapping):
        return PlanVersion.from_dict(value)
    raise RiaValidationError(f"version 需为 PlanVersion 或映射，收到 {type(value).__name__}")


def _as_calc(value: Any, version: Optional[PlanVersion]) -> CalcResult:
    if isinstance(value, CalcResult):
        return value
    if isinstance(value, Mapping) and value:
        return CalcResult.from_dict(value)
    if value is None and version is not None and version.calc is not None:
        return version.calc
    raise RiaValidationError("生成报告需要测算结果 CalcResult（calc 不能为空）")


def _as_revenue(value: Any, version: Optional[PlanVersion]) -> Optional[RevenueEstimate]:
    if isinstance(value, RevenueEstimate):
        return value
    if isinstance(value, Mapping) and value:
        return RevenueEstimate.from_dict(value)
    if value is None and version is not None and version.revenue is not None:
        return version.revenue
    return None


def _as_snapshot(value: Any, version: Optional[PlanVersion]) -> Optional[SiteSnapshot]:
    if isinstance(value, SiteSnapshot):
        return value
    if isinstance(value, Mapping) and value:
        return SiteSnapshot.from_dict(value)
    if value is None and version is not None and version.snapshot is not None:
        return version.snapshot
    return None


def _as_comparisons(value: Any) -> Optional[ComparisonResult]:
    if value is None:
        return None
    if isinstance(value, ComparisonResult):
        return value
    if isinstance(value, Mapping) and value:
        return ComparisonResult.from_dict(value)
    raise RiaValidationError(
        f"comparisons 需为 ComparisonResult 或映射，收到 {type(value).__name__}"
    )


def _collect_unconfirmed_fields(version: Optional[PlanVersion]) -> list[str]:
    """从 version.extra 读取未确认字段（兼容 unconfirmed_fields 与 slots 两种写法）。"""
    if version is None:
        return []
    extra = version.extra or {}
    found: list[str] = []
    raw = extra.get("unconfirmed_fields")
    if isinstance(raw, (list, tuple, set)):
        for item in raw:
            if isinstance(item, Mapping):
                item = item.get("field_id") or item.get("field") or item.get("name") or ""
            text = str(item or "").strip()
            if text:
                found.append(text)
    slots = extra.get("slots")
    if isinstance(slots, Mapping):
        for field_id, slot in slots.items():
            status = (
                slot.get("status") if isinstance(slot, Mapping) else getattr(slot, "status", None)
            )
            if status == "ai_inferred_unconfirmed":
                found.append(str(field_id))
    # 去重保序
    seen: set[str] = set()
    out: list[str] = []
    for item in found:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# 来源编号表（每个数值旁标注 [S#] 来源标签）
# ---------------------------------------------------------------------------


class _SourceIndex:
    """来源登记与编号：去重后分配 S1、S2…，同时产出引用标记。"""

    def __init__(self) -> None:
        self.sources: list[SourceRef] = []
        self._ids: dict[tuple, int] = {}

    def add(self, source: Optional[SourceRef], fallback_label: str = "模型假设") -> str:
        src = source if isinstance(source, SourceRef) else None
        if src is None:
            src = SourceRef.assumption(fallback_label or "模型假设")
        key = (
            src.kind,
            src.label,
            src.url,
            src.tool,
            src.month,
            src.note,
            bool(src.is_mock),
        )
        idx = self._ids.get(key)
        if idx is None:
            self.sources.append(src)
            idx = len(self.sources)
            self._ids[key] = idx
        suffix = ""
        if src.is_mock and "mock" not in src.label.lower():
            suffix = "（示例数据 mock）"
        return f"[S{idx}] {src.label}{suffix}"

    def table_rows(self) -> list[list[str]]:
        rows: list[list[str]] = []
        for i, src in enumerate(self.sources, start=1):
            location = _safe_url(src.url) or src.tool or soften_absolute_wording(src.note or "") or "—"
            rows.append(
                [
                    f"S{i}",
                    SOURCE_KIND_LABELS.get(src.kind, src.kind),
                    soften_absolute_wording(src.label),
                    location,
                    src.month or "—",
                    "是（mock）" if src.is_mock else "否",
                ]
            )
        return rows


def _safe_url(url: Optional[str]) -> str:
    """展示用链接：去掉查询串，避免把带参数的地址写进报告。"""
    if not url:
        return ""
    text = str(url)
    return text.split("?", 1)[0]


def _is_mock_data(
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    snapshot: Optional[SiteSnapshot],
) -> bool:
    flags = [bool(s.is_mock) for s in calc.sources]
    if revenue is not None:
        flags.append(bool(revenue.is_mock))
        flags.extend(bool(s.is_mock) for s in revenue.sources)
    if snapshot is not None:
        flags.append(bool(snapshot.is_mock) or bool(snapshot.site.is_mock))
        flags.extend(bool(s.is_mock) for s in snapshot.sources)
    return any(flags)


# ---------------------------------------------------------------------------
# 公共小工具
# ---------------------------------------------------------------------------


#: 未指定品牌/品类时的报告主体名
DEFAULT_REPORT_SUBJECT = "餐饮项目"

#: 品牌/品类占位词（视为未指定，需要回退）：中文占位词 + 常见英文占位词
_PLACEHOLDER_TOKENS = frozenset(
    {
        "待定",
        "未定",
        "还没定",
        "没想好",
        "暂未确定",
        "待确认",
        "暂无",
        "无",
        "未知",
        "tbd",
        "tba",
        "na",
        "n/a",
        "none",
        "null",
    }
)

#: 归一化时忽略的空白与中英文标点（仅用于占位词匹配，不改动展示文本）
_LABEL_NOISE_RE = re.compile(
    r"[\s\u3000()（）\[\]【】{}｛｝<>《》「」『』\"'“”‘’、,，.。!！?？:：;；/\\|~～_\-—–…·]+"
)


def _clean_label(value: Any) -> str:
    """归一化品牌/品类等标签：None / 空白 / 占位词（待定、未定…）→ 空串。"""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    key = _LABEL_NOISE_RE.sub("", text).lower()
    if not key or key in _PLACEHOLDER_TOKENS:
        return ""
    return text


def _resolve_report_subject(params: CostParams, profile: Optional[UserProfile]) -> str:
    """报告主体名（标题/页眉统一取值）：品牌 → 品类 →「餐饮项目」，逐级过滤占位词。"""
    candidates = [
        params.brand_name,
        profile.brand if profile is not None else None,
        profile.category if profile is not None else None,
    ]
    for candidate in candidates:
        cleaned = _clean_label(candidate)
        if cleaned:
            return cleaned
    return DEFAULT_REPORT_SUBJECT


def _fmt_rule_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        number = float(value)
        if abs(number) >= 1000:
            return f"{number:,.0f}"
        return f"{number:,.4g}"
    return str(value)


def _field_label(field: str) -> str:
    if not field:
        return "—"
    label = _EXTRA_FIELD_LABELS.get(field) or COST_PARAM_LABELS.get(field)
    return f"{label}（{field}）" if label else field


def _table(title: str, headers: Sequence[str], rows: Sequence[Sequence[str]], note: str = "") -> dict[str, Any]:
    return {
        "title": title,
        "headers": [str(h) for h in headers],
        "rows": [[str(c) for c in row] for row in rows],
        "note": note,
    }


def _snapshot_source_tag(
    snapshot: SiteSnapshot, index: _SourceIndex, hints: Sequence[str] = ()
) -> str:
    for src in snapshot.sources:
        text = f"{src.tool or ''} {src.label or ''}"
        if any(hint in text for hint in hints):
            return index.add(src)
    if snapshot.sources:
        return index.add(snapshot.sources[0])
    return index.add(
        SourceRef.mcp(
            tool="snapshot",
            month=snapshot.month,
            label="位置数据快照（未标注具体工具）",
            is_mock=bool(snapshot.is_mock),
        )
    )


def _softened_texts(items: Iterable[Any]) -> list[str]:
    out: list[str] = []
    for raw in items:
        text = soften_absolute_wording(raw).strip()
        if text and text not in out:
            out.append(text)
    return out


# ---------------------------------------------------------------------------
# 各章节
# ---------------------------------------------------------------------------


def _section_summary(summary: str) -> ReportSection:
    return ReportSection(key="executive_summary", title="执行摘要", body=summary, level=2)


def _build_key_metrics(
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    profile: Optional[UserProfile],
    index: _SourceIndex,
) -> tuple[list[dict[str, Any]], ReportSection]:
    src_user = SourceRef.user("用户输入：初始投入与月度经营参数")
    src_calc = SourceRef.assumption("确定性测算口径（初始投入/月营收/月成本/月净利/回本，见假设附录）")
    src_be = SourceRef.assumption("保本口径：固定月成本 ÷（客单价 × 营业天数 ×（1 - 变动成本率））")

    metrics: list[dict[str, Any]] = []

    def add(label: str, value: str, unit: str, source: SourceRef) -> None:
        metrics.append(
            {"label": label, "value": value, "unit": unit, "source": index.add(source)}
        )

    add("初始投入", fmoney(calc.total_initial_investment, symbol=False), "元", src_user)
    if revenue is not None:
        add(
            "月营收区间（低 ~ 高）",
            f"{fmoney(revenue.monthly_revenue.low, symbol=False)} ~ "
            f"{fmoney(revenue.monthly_revenue.high, symbol=False)}",
            "元/月",
            revenue.monthly_revenue.source
            or SourceRef.assumption("营收区间估算来源（见位置依据）"),
        )
    add("月营收（中性）", fmoney(calc.monthly_revenue, symbol=False), "元/月", src_calc)
    add("月总成本（中性）", fmoney(calc.monthly_total_cost, symbol=False), "元/月", src_calc)
    add("月净利（中性）", fmoney(calc.monthly_net_profit, symbol=False), "元/月", src_calc)
    add("净利率", fpct(calc.profit_margin), "", src_calc)
    add(
        "静态回本",
        fmonths(calc.payback_months) if calc.payback_months is not None else "不可回本",
        "",
        src_calc,
    )
    add("累计现金流转正", fmonths(calc.cumulative_payback_month), "", src_calc)
    if calc.break_even_daily_customers is not None:
        rounded = calc.break_even_daily_customers_rounded
        value = fnum(calc.break_even_daily_customers, 1)
        unit = "人/日" + (f"（约 {rounded} 人/日）" if rounded is not None else "")
        add("保本日客流", value, unit, src_be)
    if calc.break_even_monthly_revenue is not None:
        add(
            "保本月营收",
            fmoney(calc.break_even_monthly_revenue, symbol=False),
            "元/月",
            src_be,
        )

    budget = calc.budget if calc.budget is not None else (profile.budget if profile else None)
    if budget is not None:
        if calc.budget_status == "over" or calc.total_initial_investment > budget:
            exceeded = calc.budget_exceeded or max(0.0, calc.total_initial_investment - budget)
            add("预算状态", f"超支 {fmoney(exceeded)}", f"（总预算 {fmoney(budget)}）", src_user)
        else:
            remaining = calc.budget_remaining
            if remaining is None:
                remaining = max(0.0, budget - calc.total_initial_investment)
            add("预算状态", f"预算内（剩余 {fmoney(remaining)}）", "", src_user)

    rows = [[m["label"], m["value"], m["unit"], m["source"]] for m in metrics]
    section = ReportSection(
        key="key_metrics",
        title="关键指标表",
        body=(
            "下表为本次测算的关键指标。每个数字都标注了来源编号（[S#] 对应「数据来源与假设附录」）；"
            "金额单位为人民币元，回本周期单位为月，税后/费后口径见附录说明。"
        ),
        level=2,
        tables=[_table("关键指标", ["指标", "数值", "单位", "来源"], rows)],
    )
    return metrics, section


def _build_location_section(
    profile: Optional[UserProfile],
    params: CostParams,
    snapshot: Optional[SiteSnapshot],
    revenue: Optional[RevenueEstimate],
    index: _SourceIndex,
    *,
    is_mock: bool,
    month: str,
    site_name: str,
    store_label: str,
    field_audit: Optional[Mapping[str, Any]] = None,
) -> ReportSection:
    site = snapshot.site if snapshot is not None else None
    address = site.address if site is not None else ""
    city = (site.city if site is not None else None) or (profile.city if profile else None) or ""
    district = (
        (site.business_district if site is not None else None)
        or (profile.business_district if profile else None)
        or ""
    )
    location_text = "/".join(p for p in (str(city), str(district)) if p) or "未提供"
    mock_label = "示例数据（mock）— 非真实 MCP 返回" if is_mock else "非示例数据（用户输入/公开资料/模型假设）"

    body_parts = [
        f"点位：{site_name}（{store_label}）；地址：{address or '未提供'}；城市/商圈：{location_text}。",
        f"统计月份：{month}；数据标识：{mock_label}。",
        (
            "口径说明：以下「客流指数 / uv_index / TGI」均为相对指数，**不是人数、非实时**；"
            "数据为月级汇总，不能直接等同于某一天的实际客流；占比为 0~1 的小数。"
        ),
    ]
    tables: list[dict[str, Any]] = []

    if snapshot is None:
        body_parts.append("未提供位置数据快照（SiteSnapshot），位置依据为空；相关结论仅基于参数与营收预估假设。")
    else:
        # a) 日型客流指数
        day_src = _snapshot_source_tag(snapshot, index, ("天级",))
        day_rows = []
        for day_type in _DAY_ORDER:
            value = snapshot_day_traffic(snapshot, day_type)
            if value is not None:
                day_rows.append([DAY_TYPE_LABELS.get(day_type, day_type), f"{fnum(value, 1)} 指数", day_src])
        if day_rows:
            tables.append(
                _table(
                    "日型客流指数（月均天级）",
                    ["日型", "客流指数（相对指数，非人数）", "来源"],
                    day_rows,
                    note="指数仅表示相对热度，不是人数、非实时；不能直接当客流预估。",
                )
            )

        # b) 客群结构
        demo_src = _snapshot_source_tag(snapshot, index, ("常驻", "客群"))
        demo_rows: list[list[str]] = []
        uv_index = snapshot_demographic(snapshot, "uv_index")
        if isinstance(uv_index, (int, float)):
            demo_rows.append(["客群规模指数（uv_index）", f"{fnum(uv_index, 1)} 指数", demo_src])
        tgi = snapshot_demographic(snapshot, "tgi")
        if isinstance(tgi, Mapping) and tgi:
            top_tgi = sorted(tgi.items(), key=lambda kv: -float(kv[1]))[:3]
            demo_rows.append(
                ["TGI（1.0 = 城市基准）", "；".join(f"{k} {float(v):.2f}" for k, v in top_tgi), demo_src]
            )
        elif isinstance(tgi, (int, float)):
            demo_rows.append(["TGI（1.0 = 城市基准）", f"{float(tgi):.2f}", demo_src])
        resident = snapshot_demographic(snapshot, "resident_ratio")
        if isinstance(resident, (int, float)):
            demo_rows.append(["居住人口占比", fpct(resident), demo_src])
        work = snapshot_demographic(snapshot, "work_ratio")
        if isinstance(work, (int, float)):
            demo_rows.append(["工作人口占比", fpct(work), demo_src])
        consumption = snapshot_demographic(snapshot, "consumption_level")
        if isinstance(consumption, Mapping) and consumption:
            demo_rows.append(
                [
                    "消费水平分布",
                    f"高 {fpct(consumption.get('high'))} / 中 {fpct(consumption.get('mid'))} / 低 {fpct(consumption.get('low'))}",
                    demo_src,
                ]
            )
        dining = snapshot_demographic(snapshot, "dining_preference")
        if isinstance(dining, Mapping) and dining:
            top_dining = sorted(dining.items(), key=lambda kv: -float(kv[1]))[:3]
            demo_rows.append(
                [
                    "餐饮偏好（占比前三）",
                    "、".join(f"{k} {float(v) * 100:.1f}%" for k, v in top_dining),
                    demo_src,
                ]
            )
        if demo_rows:
            tables.append(
                _table("客群结构指标", ["指标", "数值", "来源"], demo_rows, note="占比为 0~1 小数，指数为相对指数。")
            )

        # c) 竞争供给
        competition = snapshot.competition or {}
        comp_rows: list[list[str]] = []
        count = snapshot_competition_count(snapshot)
        density = snapshot_competition_density(snapshot)
        if count is not None or density is not None or competition:
            comp_src = _snapshot_source_tag(snapshot, index, ("点位数量", "竞争"))
            if competition.get("category_name"):
                comp_rows.append(["同类分类", str(competition["category_name"]), comp_src])
            if count is not None:
                comp_rows.append(["同类型点位数量", f"{count} 家", comp_src])
            if density is not None:
                comp_rows.append(["点位密度", f"{density:.2f} 家/km²", comp_src])
            radius = competition.get("radius_m")
            if isinstance(radius, (int, float)):
                comp_rows.append(["统计半径", f"{float(radius):,.0f} 米", comp_src])
            if competition.get("items_truncated"):
                comp_rows.append(["点位明细", "明细受接口上限截断（仅展示前若干条）", comp_src])
            tables.append(_table("竞争供给", ["指标", "数值", "来源"], comp_rows))

        # d) 可达圈
        walk_area = snapshot_walk_area_km2(snapshot, 15)
        if walk_area is not None:
            reach_src = _snapshot_source_tag(snapshot, index, ("可达",))
            tables.append(
                _table(
                    "可达圈",
                    ["指标", "数值", "来源"],
                    [["步行 15 分钟可达圈面积", f"{float(walk_area):,.2f} km²", reach_src]],
                )
            )

    # e) 位置 → 营收预估
    if revenue is not None:
        body_parts.append(
            "营收预估校准方式："
            f"{_CALIBRATION_LABELS.get(revenue.calibration, revenue.calibration)}"
            f"（{soften_absolute_wording(revenue.calibration_note or '未提供说明')}）；营收与客流为区间估算，不是实测营业额。"
        )
        revenue_rows: list[list[str]] = []

        def add_range(label: str, rv: Optional[RangeValue], kind: str) -> None:
            if rv is None:
                return
            tag = index.add(
                rv.source,
                "营收模型假设（来源未标注）",
            )
            revenue_rows.append([label, frange(rv, kind), tag])

        add_range("预估日客流（低 ~ 高）", revenue.daily_customers, "people")
        add_range("预估客单价（低 ~ 高）", revenue.average_order_value, "money")
        add_range("预估月营收（低 ~ 高）", revenue.monthly_revenue, "money")
        add_range("捕获率（每单位指数对应客流）", revenue.capture_rate, "number")
        add_range("相对热度系数", revenue.relative_heat, "number")
        add_range("竞争修正系数", revenue.competition_adjustment, "number")
        add_range("可达修正系数", revenue.reach_adjustment, "number")
        if revenue_rows:
            tables.append(
                _table(
                    "位置 → 营收预估（区间）",
                    ["指标", "区间（低 ~ 高）", "来源"],
                    revenue_rows,
                    note="区间为估算值：低/中/高三档用于测算区间；日客流单位为 人/日，客单价为 元/人，月营收为 元/月。",
                )
            )
    else:
        body_parts.append("未提供营收预估（RevenueEstimate），位置 → 营收链路缺失，营收相关结论仅来自参数输入。")

    # f) P0 位置特征诊断（客群匹配 / 时段对齐 / 价格带 / 竞争供需 / 同品牌蚕食）
    if revenue is not None and isinstance(revenue.extra, Mapping):
        ex = revenue.extra
        diag_rows: list[list[str]] = []

        def _diag(label: str, value: str, src_label: str) -> None:
            tag = index.add(
                SourceRef.assumption(src_label, is_mock=bool(revenue.is_mock)),
                "位置特征诊断模型假设",
            )
            diag_rows.append([label, value, tag])

        af = ex.get("audience_fit")
        if isinstance(af, Mapping) and af.get("status") == "ok":
            applied_txt = "已按系数计入日客流" if af.get("applied") else "仅诊断提示（未乘入日客流）"
            _diag(
                "客群-品类匹配度",
                f"得分 {af.get('score')}（温和系数 {af.get('factor')}；{applied_txt}）",
                "客群-品类匹配度模型假设（config/category_profiles.yaml）",
            )
        ts = ex.get("time_slot_fit")
        if isinstance(ts, Mapping):
            if ts.get("status") == "ok":
                _diag(
                    "时段-业态对齐",
                    f"对齐率 {ts.get('alignment_ratio')}（覆盖率 {float(ts.get('coverage') or 0):.0%}；"
                    f"等级 {ts.get('mismatch_level')}）",
                    "时段-业态对齐模型假设（config/category_profiles.yaml）",
                )
            elif ts.get("status") == "insufficient_hours":
                _diag(
                    "时段-业态对齐",
                    "小时采样不足，未判定（不误报时段错配；建议补充早/午/晚采样）",
                    "时段-业态对齐模型假设（config/category_profiles.yaml）",
                )
        pf = ex.get("price_tier_fit")
        if isinstance(pf, Mapping) and pf.get("expected_dining_spend") is not None:
            _diag(
                "餐饮价格带匹配",
                f"商圈餐饮加权期望消费 {pf.get('expected_dining_spend')} 元；门店客单价锚点 {pf.get('anchor_aov')} 元"
                f"（80% 累积上限约 {pf.get('p80_upper_bound')} 元；"
                + ("存在错配嫌疑" if pf.get("mismatch") else "未见明显错配")
                + "）",
                "价格带错配诊断模型假设（dining_consumption_level 价格区间桶）",
            )
        ca = ex.get("competition_analysis")
        if isinstance(ca, Mapping) and ca.get("effective_load") is not None:
            _diag(
                "竞争供需与集聚阶段",
                f"供需分母 demand_support={ca.get('demand_support')}、有效竞争负荷 {ca.get('effective_load')}、"
                f"集聚阶段 {ca.get('agglomeration_stage')}（{ca.get('agglomeration_label') or ''}）",
                "供需分母竞争模型假设（P0-3）",
            )
        sc = ex.get("self_cannibalization")
        if isinstance(sc, Mapping) and sc.get("status") == "checked" and (
            int(sc.get("count_500") or 0) > 0 or int(sc.get("count_1000") or 0) > 0
        ):
            _diag(
                "同品牌近距蚕食",
                f"500 米内 {int(sc.get('count_500') or 0)} 家、1000 米内 {int(sc.get('count_1000') or 0)} 家同品牌门店",
                "同品牌蚕食扫描（competition.items 品牌匹配）",
            )
        if diag_rows:
            tables.append(
                _table(
                    "位置特征诊断（P0 决策链路）",
                    ["指标", "诊断", "来源"],
                    diag_rows,
                    note="指数与分布为相对画像、非实时、不是人数；诊断结果为模型假设，需实地核实。",
                )
            )

    # ---- P1-3 实地踩点回填（物业红线 / 微观曝光 / 实测客流）----
    if isinstance(field_audit, Mapping) and field_audit.get("provided"):
        fa_src = SourceRef.user("实地踩点回填（用户实地核查/计数）")
        fa_tag = index.add(fa_src)
        fa_rows: list[list[str]] = []
        prop = field_audit.get("property") if isinstance(field_audit.get("property"), Mapping) else {}
        if prop.get("provided"):
            if prop.get("blocked"):
                viol = "、".join(
                    str(v.get("label") or v.get("key")) for v in prop.get("violations") or []
                )
                prop_text = f"存在不可整改硬伤（一票否决）：{viol}"
            else:
                prop_text = "必检项未发现不可整改硬伤"
                if prop.get("remediable"):
                    prop_text += "；可整改项：" + "、".join(
                        str(v.get("label") or v.get("key")) for v in prop.get("remediable") or []
                    )
                if prop.get("key_risks"):
                    prop_text += "；关键风险：" + "、".join(
                        str(v.get("label") or v.get("key")) for v in prop.get("key_risks") or []
                    )
                if prop.get("missing_required"):
                    prop_text += "；未核实必检项：" + "、".join(str(x) for x in prop.get("missing_required") or [])
            fa_rows.append(["物业硬件核查", prop_text, fa_tag])
        micro = field_audit.get("micro_exposure") if isinstance(field_audit.get("micro_exposure"), Mapping) else {}
        if micro.get("provided"):
            fa_rows.append(
                [
                    "微观曝光评分",
                    f"加权得分 {micro.get('score')}（1~5 分制）→ 修正系数 {micro.get('factor')}",
                    fa_tag,
                ]
            )
        dr = field_audit.get("daily_range")
        meta = field_audit.get("daily_meta") if isinstance(field_audit.get("daily_meta"), Mapping) else {}
        if isinstance(dr, Mapping):
            basis = "过路客流漏斗" if meta.get("mode") == "footfall_funnel" else "竞品小票对标"
            extra_txt = (
                f"（模式：{basis}；日均有效过路客流 {meta.get('effective_footfall')}；"
                f"曝光系数 {meta.get('exposure_factor')}）"
                if meta.get("mode") == "footfall_funnel"
                else f"（模式：{basis}；竞品日单量 {meta.get('competitor_daily_orders')}；"
                f"相对折算系数 {meta.get('relative_factor')}；曝光系数 {meta.get('exposure_factor')}）"
            )
            fa_rows.append(
                [
                    "实地客流校准（field_audit）",
                    f"日客流区间 {dr.get('low')} / {dr.get('base')} / {dr.get('high')} 人/日{extra_txt}",
                    fa_tag,
                ]
            )
        if not fa_rows:
            fa_rows.append(["实地踩点回填", "已回填（未提供可展示项）", fa_tag])
        tables.append(
            _table(
                "实地踩点回填（P1-3）",
                ["项目", "内容", "来源"],
                fa_rows,
                note="实地踩点数据为用户实测/核查输入；转化率与曝光映射为示例假设（config/field_audit_rules.yaml）。",
            )
        )
        body_parts.append(
            "已接入线下实地踩点回填（P1-3）：物业硬件一票否决项、微观曝光评分与实测客流口径见「实地踩点回填」表；"
            "若存在不可整改硬伤将触发红线拦截，不因租金低或营收高而绕过。"
        )

    return ReportSection(
        key="location_basis",
        title="位置依据",
        body="\n\n".join(body_parts),
        level=2,
        tables=tables,
    )


def _build_cost_section(
    calc: CalcResult,
    profile: Optional[UserProfile],
    index: _SourceIndex,
    channel_summary: Optional[Mapping[str, Any]] = None,
) -> ReportSection:
    total = float(calc.total_initial_investment or 0.0)
    body_parts = [
        (
            f"初始投入合计 {fmoney(total)}（一次性投入各项之和）；月度总成本（稳态月）"
            f"{fmoney(calc.monthly_total_cost)}，其中固定月成本 {fmoney(calc.fixed_monthly_costs)}。"
        ),
        "口径：月度数字为稳态月基准值（不含爬坡期影响）；比例型成本（食材、税费、平台佣金、品牌权益金）按营收计提，其余为固定月成本。",
    ]
    budget = calc.budget if calc.budget is not None else (profile.budget if profile else None)
    if budget is not None:
        if calc.budget_status == "over" or total > budget:
            body_parts.append(
                f"预算对照：总预算 {fmoney(budget)}，初始投入超出 {fmoney(max(0.0, calc.budget_exceeded or (total - budget)))}。"
            )
        else:
            body_parts.append(f"预算对照：总预算 {fmoney(budget)}，初始投入在预算之内。")

    tables: list[dict[str, Any]] = []
    if calc.initial_investment_items:
        rows: list[list[str]] = []
        for item in calc.initial_investment_items:
            label = item.label or COST_PARAM_LABELS.get(item.key, item.key)
            share = f"{item.amount / total * 100:.1f}%" if total > 0 else "—"
            rows.append(
                [label, fmoney(item.amount, symbol=False), share, index.add(item.source, "用户输入/模型假设")]
            )
        rows.append(["合计", fmoney(total, symbol=False), "100.0%" if total > 0 else "—", "—"])
        tables.append(
            _table("一次性投入明细", ["项目", "金额（元）", "占初始投入", "来源"], rows)
        )
    else:
        body_parts.append("测算结果未提供一次性投入明细（initial_investment_items 为空）。")

    monthly_total = float(calc.monthly_total_cost or 0.0)
    if calc.monthly_cost_items:
        mrows: list[list[str]] = []
        for item in calc.monthly_cost_items:
            label = item.label or COST_PARAM_LABELS.get(item.key, item.key)
            share = f"{item.amount / monthly_total * 100:.1f}%" if monthly_total > 0 else "—"
            nature = "经常性" if item.is_recurring else "—"
            mrows.append(
                [
                    label,
                    fmoney(item.amount, symbol=False),
                    share,
                    nature,
                    index.add(item.source, "用户输入/模型假设"),
                ]
            )
        mrows.append(
            [
                "合计",
                fmoney(monthly_total, symbol=False),
                "100.0%" if monthly_total > 0 else "—",
                "—",
                "—",
            ]
        )
        tables.append(
            _table("月度成本明细（稳态月）", ["项目", "月金额（元）", "占月成本", "性质", "来源"], mrows)
        )
    else:
        body_parts.append("测算结果未提供月度成本明细（monthly_cost_items 为空）。")

    # ---- P1-1 双渠道营收拆分 ----
    if isinstance(channel_summary, Mapping) and channel_summary.get("enabled"):
        ch_src = SourceRef.assumption(
            "双渠道拆分（config/category_profiles.yaml::channel_defaults；可由 params.extras['channel_model'] 覆盖）",
            note=str(channel_summary.get("note") or ""),
        )
        ch_tag = index.add(ch_src)
        base_lv = (channel_summary.get("levels") or {}).get("base") or {}
        ch_rows = [
            ["外卖订单占比", f"{float(channel_summary.get('delivery_share') or 0):.0%}（{channel_summary.get('delivery_share_source')}）", ch_tag],
            ["外卖客单价系数", f"×{float(channel_summary.get('delivery_aov_multiplier') or 1):.2f}", ch_tag],
            [
                "骑行可达圈（10 分钟）",
                f"{channel_summary.get('bike_area_km2')} km² → 外卖可达修正 ×{float(channel_summary.get('bike_reach_factor') or 1):.3f}",
                ch_tag,
            ],
            [
                "日单量拆分（堂食 / 外卖）",
                f"{float(base_lv.get('dine_in_daily_orders') or 0):,.1f} / {float(base_lv.get('delivery_daily_orders') or 0):,.1f} 单/日",
                ch_tag,
            ],
            [
                "月营收拆分（堂食 / 外卖）",
                f"{fmoney(base_lv.get('dine_in_monthly_revenue'))} / {fmoney(base_lv.get('delivery_monthly_revenue'))}",
                ch_tag,
            ],
            [
                "外卖平台佣金率（仅外卖营收计提）",
                f"{float(channel_summary.get('delivery_commission_rate') or 0):.1%} × 外卖月营收 {fmoney(channel_summary.get('monthly_delivery_revenue'))}",
                ch_tag,
            ],
            [
                "外卖包材",
                f"外卖月单量 {float(channel_summary.get('monthly_delivery_orders') or 0):,.0f} 单 × {float(channel_summary.get('packaging_cost_per_order') or 0):.2f} 元/单",
                ch_tag,
            ],
        ]
        tables.append(
            _table(
                "双渠道营收与成本联动（P1-1）",
                ["项目", "数值 / 口径", "来源"],
                ch_rows,
                note="平台佣金仅按外卖营收计提（不乘堂食营收）；包材 = 固定包材 + 外卖单量 × 单均包材；外卖单量受骑行可达圈调节。",
            )
        )
        body_parts.append(
            "已启用双渠道（堂食 + 外卖）模型：平台佣金只对外卖营收计提、包材按外卖单量计；"
            "骑行可达圈调节外卖需求，拆分明细见「双渠道营收与成本联动」表。"
        )

    return ReportSection(
        key="cost_breakdown",
        title="成本拆分",
        body="\n\n".join(body_parts),
        level=2,
        tables=tables,
    )


def _build_payback_section(
    calc: CalcResult,
    profile: Optional[UserProfile],
    index: _SourceIndex,
    config: Mapping[str, Any],
    *,
    reverse_info: Optional[Mapping[str, Any]] = None,
    cashflow_timeline: Optional[Mapping[str, Any]] = None,
) -> ReportSection:
    risk_preference = profile.risk_preference if profile is not None else None
    pref_label = _RISK_PREF_LABELS.get(risk_preference or "", "默认")
    threshold = payback_threshold_months(risk_preference, config)
    payback = calc.payback_months

    src_calc = SourceRef.assumption("确定性测算口径：静态回本 = 初始投入 ÷ 稳态月净利")
    src_be = SourceRef.assumption("保本口径：固定月成本 ÷（客单价 × 营业天数 ×（1 - 变动成本率））")
    src_rule = SourceRef.assumption(
        "画像规则配置 config/profile_rules.yaml（回本风险阈值）",
        note=f"配置项：risks.payback_threshold_months.{risk_preference or 'default'}",
    )
    src_user = SourceRef.user("用户输入：初始投入、月度经营参数与预算")
    calc_tag = index.add(src_calc)
    be_tag = index.add(src_be)
    rule_tag = index.add(src_rule)
    user_tag = index.add(src_user)

    if payback is None:
        verdict = (
            f"按当前参数，静态口径下无法回本（{soften_absolute_wording(calc.payback_note or '稳态月净利不足以回本')}）；"
            f"你（{pref_label}）的回本风险阈值为 {threshold:.0f} 个月。"
        )
    elif payback <= threshold:
        verdict = (
            f"按你（{pref_label}）的 {threshold:.0f} 个月回本风险阈值：当前静态回本 {fmonths(payback)}，"
            "在阈值之内（前提：客流与成本假设成立）。"
        )
    else:
        verdict = (
            f"按你（{pref_label}）的 {threshold:.0f} 个月回本风险阈值：当前静态回本 {fmonths(payback)}，"
            f"超出阈值约 {payback - threshold:,.1f} 个月。"
        )

    rows: list[list[str]] = [
        [
            "静态回本（初始投入 ÷ 稳态月净利）",
            fmonths(payback)
            + (
                f"（{soften_absolute_wording(calc.payback_note)}）"
                if calc.payback_note and payback is not None
                else ""
            ),
            calc_tag,
        ],
        ["累计净现金流回正月份（含爬坡期）", fmonths(calc.cumulative_payback_month), calc_tag],
        ["回本风险阈值（按风险偏好）", f"{threshold:.0f} 个月（{pref_label}）", rule_tag],
    ]
    if calc.break_even_daily_customers is not None:
        rounded = calc.break_even_daily_customers_rounded
        be_text = fnum(calc.break_even_daily_customers, 1) + " 人/日"
        if rounded is not None:
            be_text += f"（约 {rounded} 人/日）"
        rows.append(["保本日客流", be_text, be_tag])
    if calc.break_even_monthly_revenue is not None:
        rows.append(["保本月营收", fmoney(calc.break_even_monthly_revenue), be_tag])
    rows.append(["固定月成本", fmoney(calc.fixed_monthly_costs), calc_tag])
    if calc.monthly_roi is not None or calc.annual_roi is not None:
        rows.append(
            ["月 ROI / 年化 ROI", f"{fpct(calc.monthly_roi)} / {fpct(calc.annual_roi)}", calc_tag]
        )

    budget = calc.budget if calc.budget is not None else (profile.budget if profile else None)
    if budget is not None:
        rows.append(["总预算", fmoney(budget), user_tag])
        if calc.budget_status == "over" or calc.total_initial_investment > budget:
            exceeded = calc.budget_exceeded or max(0.0, calc.total_initial_investment - budget)
            rows.append(["预算状态", f"超支 {fmoney(exceeded)}", user_tag])
        else:
            remaining = calc.budget_remaining
            if remaining is None:
                remaining = max(0.0, budget - calc.total_initial_investment)
            rows.append(["预算状态", f"预算内（剩余 {fmoney(remaining)}）", user_tag])

    body = (
        verdict
        + "\n\n"
        + "口径：静态回本 = 初始投入 ÷ 稳态月净利（未折现）；累计净现金流回正月份含爬坡期（若启用）。"
        "保本日客流 = 固定月成本 ÷（客单价 × 营业天数 ×（1 - 变动成本率））。"
    )
    tables_out: list[dict[str, Any]] = [_table("回本与保本指标", ["指标", "数值", "来源"], rows)]

    # P0-4 逆向保本与安全边际（最大可承受租金 / 目标客流 / 现金存活月数）
    if isinstance(reverse_info, Mapping) and reverse_info:
        src_rent = SourceRef.assumption(
            "逆向保本闭式解：r_max = (T·(M - F0) - I0) ÷ (T + d)（含押金联动）"
        )
        src_q = SourceRef.assumption(
            "目标回本所需日客流 =（固定月成本 + 初始投入 ÷ 目标回本月数）÷（营业天数 × 客单价 ×（1 - 变动成本率））"
        )
        src_runway = SourceRef.assumption(
            "低谷期现金存活月数（营收压力情景，config/profile_rules.yaml::reverse_stress.stress_revenue_ratio）"
        )
        rent_tag = index.add(src_rent)
        q_tag = index.add(src_q)
        runway_tag = index.add(src_runway)
        target = float(reverse_info.get("target_payback_months") or 0)
        rev_rows: list[list[str]] = []
        rmax = reverse_info.get("max_affordable_rent")
        if rmax is not None:
            rc = reverse_info.get("rent") or {}
            rev_rows.append(
                [
                    f"最高可承受月租金（目标回本 {target:.0f} 个月，含押金联动）",
                    f"{float(rmax):,.2f} 元/月（当前 {float(rc.get('current_rent') or 0):,.2f} 元/月；"
                    + (
                        f"需降租 {float(rc.get('rent_gap') or 0):,.2f} 元/月，约 {float(rc.get('rent_cut_pct') or 0):.0%}）"
                        if float(rc.get("rent_gap") or 0) > 0
                        else "当前租金在该上限内）"
                    ),
                    rent_tag,
                ]
            )
        else:
            rev_rows.append(
                [
                    f"最高可承受月租金（目标回本 {target:.0f} 个月）",
                    "即使免租（月租金 0 元）也无法在目标回本内收回投入，需优先改善营收或压降成本",
                    rent_tag,
                ]
            )
        req_q = reverse_info.get("required_daily_customers")
        cust = reverse_info.get("customers") or {}
        if req_q is not None:
            cur_q = cust.get("current_daily_customers")
            rev_rows.append(
                [
                    "目标回本所需最低日客流",
                    f"{float(req_q):,.1f} 人/日"
                    + (f"（当前预估中位 {float(cur_q):,.1f} 人/日）" if cur_q is not None else ""),
                    q_tag,
                ]
            )
        margin = reverse_info.get("safety_margin_pct")
        if margin is not None:
            margin_txt = f"{float(margin) * 100:+.1f}%"
            if float(margin) < 0:
                margin_txt += "（预估中位低于保本线，安全边际为负）"
            rev_rows.append(["客流安全边际", margin_txt, q_tag])
        cf = reverse_info.get("stress_monthly_net_cashflow")
        ratio = float((reverse_info.get("cash_runway") or {}).get("stress_revenue_ratio") or 0.6)
        if cf is not None:
            rev_rows.append(
                [
                    f"营收压力情景（{ratio:.0%} 营收）月净现金流",
                    f"{float(cf):,.2f} 元/月"
                    + ("（该压力下无月度现金净流出）" if float(cf) >= 0 else "（该压力下每月现金净流出）"),
                    runway_tag,
                ]
            )
        wc_runway = reverse_info.get("working_capital_runway_months")
        buf_runway = reverse_info.get("budget_buffer_runway_months")
        if wc_runway is not None:
            rev_rows.append(
                [
                    "低谷期现金存活月数（流动资金）",
                    f"{float(wc_runway):,.1f} 个月"
                    + (
                        f"；含预算剩余缓冲约 {float(buf_runway):,.1f} 个月"
                        if buf_runway is not None
                        else ""
                    ),
                    runway_tag,
                ]
            )
        elif cf is not None and float(cf) >= 0:
            rev_rows.append(["低谷期现金存活月数", "该压力情景下无月度现金净流出，无需按缺口推算", runway_tag])
        if rev_rows:
            tables_out.append(
                _table(
                    "逆向底线与安全边际（P0-4）",
                    ["指标", "数值", "来源"],
                    rev_rows,
                    note="逆向求解为确定性闭式解（与测算同一成本口径，含押金联动）；压力情景仅用于现金流安全垫评估。",
                )
            )
            body += (
                "\n\n逆向底线（按你的风险偏好目标回本）：最高可承受月租金、目标回本所需日客流与客流安全边际、"
                "低谷期现金存活月数见下表；若当前租金高于上限或客流安全边际为负，可先按建议方向谈判/调整后重新测算。"
            )

    # ---- P1-1 淡旺季 + 爬坡期现金流时间轴 ----
    if isinstance(cashflow_timeline, Mapping) and cashflow_timeline:
        cyc_src = SourceRef.assumption(
            "淡旺季 + 爬坡期逐月现金流（config/category_profiles.yaml::seasonality_curve，均值 = 1.0）",
            note=str(cashflow_timeline.get("seasonality_source") or ""),
        )
        cyc_tag = index.add(cyc_src)
        pb = cashflow_timeline.get("seasonal_payback_month")
        trough_m = cashflow_timeline.get("trough_month")
        trough_cal = cashflow_timeline.get("trough_calendar_month")
        cyc_rows = [
            ["开业月份", f"{int(cashflow_timeline.get('opening_month') or 1)} 月", cyc_tag],
            [
                "12 个月季节系数",
                "[" + ", ".join(f"{x:g}" for x in (cashflow_timeline.get("seasonality_curve") or [])) + "]",
                cyc_tag,
            ],
            [
                "含爬坡 + 淡旺季累计回本",
                fmonths(pb) if pb is not None else "600 个月内未转正（不可回本或超过上限）",
                cyc_tag,
            ],
            [
                "最大累计经营现金缺口（除初始投入外）",
                f"{fmoney(cashflow_timeline.get('peak_operating_deficit'))}"
                + ("（超过流动资金，存在季节性现金击穿风险）" if cashflow_timeline.get("working_capital_breached") else "（在流动资金可覆盖范围内）"),
                cyc_tag,
            ],
            [
                "现金流谷底",
                f"第 {int(trough_m)} 个经营月（对应 {trough_cal} 月）" if trough_m is not None else "未出现累计经营现金缺口",
                cyc_tag,
            ],
            [
                "流动资金",
                f"{fmoney(cashflow_timeline.get('working_capital'))}"
                + ("（已击穿）" if cashflow_timeline.get("working_capital_breached") else "（未击穿）"),
                cyc_tag,
            ],
        ]
        tables_out.append(
            _table(
                "淡旺季与爬坡期现金流（P1-1）",
                ["指标", "数值", "来源"],
                cyc_rows,
                note="月营收 = 稳态月营收 × 爬坡系数 × 当月季节系数；净现金流 = 营收 × (1 − 变动成本率) − 固定月成本（与确定性测算同一口径）。",
            )
        )
        body += (
            "\n\n淡旺季与爬坡期现金流：含季节波动后的累计回本、最大累计经营现金缺口与谷底月份见「淡旺季与爬坡期现金流」表；"
            "若缺口超过流动资金将触发 SEASONAL_CASH_CRUNCH。"
        )

    return ReportSection(
        key="payback_breakeven",
        title="回本与保本",
        body=body,
        level=2,
        tables=tables_out,
    )


def _build_scenarios_section(
    calc: CalcResult,
    profile: Optional[UserProfile],
    index: _SourceIndex,
    config: Mapping[str, Any],
    monte_carlo: Optional[Mapping[str, Any]] = None,
) -> ReportSection:
    params_snapshot = calc.params_snapshot or {}
    opt_mult = params_snapshot.get("optimistic_traffic_multiplier", 1.2)
    pess_mult = params_snapshot.get("pessimistic_traffic_multiplier", 0.8)
    opt_delta = params_snapshot.get("optimistic_material_delta", -0.02)
    pess_delta = params_snapshot.get("pessimistic_material_delta", 0.02)
    scenario_src = SourceRef.assumption(
        f"三情景假设：客流 ×{opt_mult}/{pess_mult}（乐观/悲观）、食材率 "
        f"{float(opt_delta) * 100:+.0f}/{float(pess_delta) * 100:+.0f} 个百分点",
        note="三情景参数来自 CostParams（optimistic_*/pessimistic_*）",
    )
    scenario_tag = index.add(scenario_src)

    need, need_detail = worst_case_cash_need(calc, config)
    body_parts = [
        "三情景按客流系数与食材成本率变动构造：乐观 / 中性 / 悲观。任何风险偏好下都必须查看悲观情景与最坏现金需求。",
        f"最坏现金需求估算：约 {fmoney(need)}（{need_detail}）。",
    ]
    risk_preference = profile.risk_preference if profile is not None else None
    if risk_preference == "conservative":
        body_parts.append(
            "当前为保守风险偏好：结论以悲观情景为锚，请把悲观情景当作决策的下限参考。"
        )

    rows: list[list[str]] = []
    for key in _SCENARIO_ORDER:
        scenario = calc.get_scenario(key)
        if scenario is None:
            continue
        label = scenario.label or _SCENARIO_LABELS[key]
        multiplier = scenario.assumptions.get("traffic_multiplier")
        delta = scenario.assumptions.get("material_delta")
        assumption_bits: list[str] = []
        if multiplier is not None:
            assumption_bits.append(f"客流 ×{multiplier}")
        if delta is not None:
            assumption_bits.append(f"食材率 {float(delta) * 100:+.0f} 个百分点")
        rows.append(
            [
                label,
                fnum(scenario.daily_customers, 0),
                fmoney(scenario.monthly_revenue, symbol=False),
                fmoney(scenario.monthly_total_cost, symbol=False),
                fmoney(scenario.monthly_net_profit, symbol=False),
                fmonths(scenario.payback_months),
                fnum(scenario.break_even_daily_customers, 1)
                if scenario.break_even_daily_customers is not None
                else "—",
                "；".join(assumption_bits) or "—",
                scenario_tag,
            ]
        )
    tables: list[dict[str, Any]] = []
    if rows:
        tables.append(
            _table(
                "三情景结果",
                [
                    "情景",
                    "日客流（人/日）",
                    "月营收（元）",
                    "月总成本（元）",
                    "月净利（元）",
                    "回本（月）",
                    "保本日客流（人/日）",
                    "情景假设",
                    "来源",
                ],
                rows,
            )
        )
    else:
        body_parts.append("测算结果未提供三情景数据（scenarios 为空）。")

    pessimistic = calc.get_scenario("pessimistic")
    if pessimistic is not None:
        body_parts.append(
            f"悲观情景：月净利 {fmoney(pessimistic.monthly_net_profit)}，"
            f"静态回本 {fmonths(pessimistic.payback_months)}；"
            "若实际经营接近该情景，请提前准备现金补位方案（如压缩人工或延迟扩张）。"
        )
    # ---- P1-2 概率压力测试（蒙特卡洛）----
    if isinstance(monte_carlo, Mapping) and monte_carlo.get("n_trials"):
        mc_src = SourceRef.assumption(
            "蒙特卡洛模拟分布假设（config/profile_rules.yaml::monte_carlo，纯标准库确定性种子）",
            note=f"n_trials={monte_carlo.get('n_trials')}、seed={monte_carlo.get('seed')}",
        )
        mc_tag = index.add(mc_src)

        def _mc_num(key: str, unit: str = "") -> str:
            val = monte_carlo.get(key)
            if val is None:
                return "—"
            text = f"{float(val):,.2f}" if isinstance(val, (int, float)) and not isinstance(val, bool) else str(val)
            return f"{text}{unit}"

        def _mc_pct(key: str) -> str:
            val = monte_carlo.get(key)
            return f"{float(val) * 100:.1f}%" if isinstance(val, (int, float)) and not isinstance(val, bool) else "—"

        overall_p50 = monte_carlo.get("payback_overall_p50")
        overall_p90 = monte_carlo.get("payback_overall_p90")
        rec_prob = monte_carlo.get("recoverable_prob")
        if rec_prob is None:
            rec_prob = max(0.0, 1.0 - float(monte_carlo.get("unrecoverable_prob") or 0.0))
        overall_pb_text = (
            f"{_mc_num('payback_overall_p50') if overall_p50 is not None else '不可回本'} / "
            f"{_mc_num('payback_overall_p90') if overall_p90 is not None else '不可回本'}"
        )
        mc_rows = [
            ["模拟次数 / 随机种子", f"{monte_carlo.get('n_trials')} 次 / seed={monte_carlo.get('seed')}", mc_tag],
            [
                "稳态月净利 P10 / P50 / P90",
                f"{_mc_num('profit_p10')} / {_mc_num('profit_p50')} / {_mc_num('profit_p90')} 元/月",
                mc_tag,
            ],
            ["稳态月亏损概率", _mc_pct("monthly_loss_prob"), mc_tag],
            [
                "首年累计经营利润 P10 / P50 / P90",
                f"{_mc_num('first_year_profit_p10')} / {_mc_num('first_year_profit_p50')} / {_mc_num('first_year_profit_p90')} 元",
                mc_tag,
            ],
            ["首年累计经营亏损概率", _mc_pct("first_year_loss_prob"), mc_tag],
            [
                "回本周期 P50 / P90（全样本，月）",
                overall_pb_text,
                mc_tag,
            ],
            [
                f"回本周期 P50 / P90（仅可回本样本，占比 {float(rec_prob) * 100:.1f}%，月）",
                f"{_mc_num('payback_p50')} / {_mc_num('payback_p90')}",
                mc_tag,
            ],
            [
                "不可回本概率 / 风险阈值内回本概率",
                f"{_mc_pct('unrecoverable_prob')} / {_mc_pct('payback_within_threshold_prob')}"
                f"（阈值 {float(monte_carlo.get('threshold_months') or 0):.0f} 个月）",
                mc_tag,
            ],
            ["首年流动资金击穿概率", _mc_pct("cash_crunch_prob"), mc_tag],
        ]
        n_trials_int = int(monte_carlo.get("n_trials") or 0)
        tables.append(
            _table(
                f"概率压力测试（蒙特卡洛 {n_trials_int:,} 次模拟）",
                ["指标", "结果", "来源"],
                mc_rows,
                note="模拟概率基于所设分布假设（日客流/客单价/食材成本率/初始投入超支/外卖占比联合抽样），不是真实发生概率，也不构成投资建议。",
            )
        )
        body_parts.append(
            "概率压力测试（P1-2）：通过确定性种子蒙特卡洛模拟输出 P10/P50/P90 分位、"
            "首年累计经营亏损概率与首年流动资金击穿概率（见「概率压力测试」表）；"
            "模拟概率基于所设输入分布假设，不代表真实发生概率，也不构成投资建议。"
        )

    return ReportSection(
        key="scenarios",
        title="三情景（乐观 / 中性 / 悲观）",
        body="\n\n".join(body_parts),
        level=2,
        tables=tables,
    )


def _build_lifecycle_section(
    lifecycle: Optional[Mapping[str, Any]],
    index: _SourceIndex,
) -> Optional[ReportSection]:
    """P2-2 租约与加盟合同生命周期章节（仅在启用合同时输出）。"""
    if not isinstance(lifecycle, Mapping) or not lifecycle.get("enabled"):
        return None
    src = lifecycle.get("source")
    if src is None:
        src = SourceRef.assumption("租约与加盟合同生命周期现金流（config/contract_rules.yaml）")
    tag = index.add(src)
    term = int(lifecycle.get("lease_term_months") or 0)
    payback = lifecycle.get("lifecycle_payback_month")
    ratio = lifecycle.get("lease_coverage_ratio")
    post = lifecycle.get("post_payback_profit_months")
    irr = lifecycle.get("irr_annual")
    rows = [
        ["租期 / 装修期 / 免租期（月）", f"{term} / {float(lifecycle.get('pre_open_decoration_months') or 0):g} / {float(lifecycle.get('rent_free_months') or 0):g}", tag],
        ["年租金递增率 / 营业额抽成率", f"{float(lifecycle.get('annual_escalation_rate') or 0):.1%} / {float(lifecycle.get('percentage_rent_rate') or 0):.1%}", tag],
        ["开业前空烧（装修期超免租期租金 + 物业费）", f"{fmoney(lifecycle.get('pre_open_cash_burn'))}（其中租金 {fmoney(lifecycle.get('pre_open_rent_burn'))}）", tag],
        [
            "生命周期真实回本 / 租期覆盖比",
            (
                (f"{float(payback):.2f} 个月" if payback is not None else f"{term} 个月内不可回本")
                + (f" / {float(ratio):.2f}" if ratio is not None else " / —")
            ),
            tag,
        ],
        [
            "回本后剩余盈利窗口",
            f"{float(post or 0):.2f} 个月" + ("" if lifecycle.get("payback_within_lease") else "（租期内尚未回本）"),
            tag,
        ],
        ["租期累计净收益（不含 / 含期末退押金）", f"{fmoney(lifecycle.get('lease_term_net_profit'))} / {fmoney(lifecycle.get('lease_term_net_profit_with_deposit'))}", tag],
        ["期末累计现金流（不含 / 含退押金）", f"{fmoney(lifecycle.get('ending_cashflow'))} / {fmoney(lifecycle.get('ending_cashflow_with_deposit'))}", tag],
        ["NPV / 年化 IRR", f"{fmoney(lifecycle.get('npv'))} / " + (f"{float(irr):.1%}" if irr is not None else "—"), tag],
        ["峰值总资金需求（含开业前空烧与经营谷底）", f"{fmoney(lifecycle.get('peak_total_cash_need'))}（经营谷底缺口 {fmoney(lifecycle.get('peak_operating_deficit'))}）", tag],
    ]
    tables = [
        _table(
            "租约与加盟合同生命周期现金流（P2-2）",
            ["指标", "结果", "来源"],
            rows,
            note=str(lifecycle.get("payback_note") or "") + "；租金递增/免租/抽成/续约/翻新/淡旺季逐月推算，不构成承诺，需按真实合同条款核实。",
        )
    ]
    annual = lifecycle.get("annual_summaries")
    if isinstance(annual, list) and annual:
        annual_rows = []
        for row in annual[:12]:
            if not isinstance(row, Mapping):
                continue
            annual_rows.append([
                f"第 {int(row.get('year_number') or 0)} 年",
                f"{int(row.get('months') or 0)} 个月",
                fmoney(row.get("revenue")),
                fmoney(row.get("rent_paid")),
                fmoney(row.get("net_cashflow")),
                (f"{float(row.get('profit_margin')) * 100:.1f}%" if row.get("profit_margin") is not None else "—"),
            ])
        if annual_rows:
            tables.append(
                _table(
                    "租约生命周期年度汇总",
                    ["年度", "月数", "营收", "租金及物业", "经营净现金流", "净利率"],
                    annual_rows,
                    note="年度净现金流为经营现金流口径（未扣初始投入，未含期末退押金）；超过 12 年时仅展示前 12 年。",
                )
            )
    body = (
        f"已启用租约/加盟合同生命周期（租期 {term} 个月）："
        f"{soften_absolute_wording(str(lifecycle.get('payback_note') or ''))}；"
        f"NPV {fmoney(lifecycle.get('npv'))} 元，年化 IRR "
        + (f"{float(irr):.1%}" if irr is not None else "—（现金流全负或不存在有效实根）")
        + "。合同条款（免租期、递增率、抽成取高、续约费、翻新与押金退还）均会改变回本与安全垫，请以真实合同文本核实后再决策。"
    )
    return ReportSection(
        key="lifecycle_cashflow",
        title="租约与加盟合同生命周期（P2-2）",
        body=body,
        level=2,
        tables=tables,
    )


def _build_sensitivity_section(
    calc: CalcResult, index: _SourceIndex, config: Mapping[str, Any]
) -> ReportSection:
    body_parts: list[str] = []
    tables: list[dict[str, Any]] = []

    statements = conditional_statements(calc, config)
    if statements:
        body_parts.append(
            "条件式结论（在其他假设不变的前提下，供你判断「什么条件下值得/不值得」）：\n"
            + "\n".join(f"- {text}" for text in statements)
        )

    tornado = sorted(calc.tornado, key=lambda item: -(item.swing or 0.0))
    if tornado:
        top = tornado[0]
        top_label = top.factor_label or top.factor
        body_parts.append(
            f"敏感度最高的是「{top_label}」：当它从 {fnum(top.low_value, 2)} 变到 {fnum(top.high_value, 2)} 时，"
            f"月净利在 {fmoney(top.low_profit if top.low_profit is not None else top.low_target)} ~ "
            f"{fmoney(top.high_profit if top.high_profit is not None else top.high_target)} 之间变化"
            f"（摆幅 {fmoney(top.swing)}）。"
        )
        src_sens = SourceRef.assumption("敏感性假设：单因素档位扫描（档位围绕基准值自适应）")
        sens_tag = index.add(src_sens)
        trows: list[list[str]] = []
        for item in tornado[:8]:
            low_target = item.low_profit if item.low_profit is not None else item.low_target
            high_target = item.high_profit if item.high_profit is not None else item.high_target
            trows.append(
                [
                    item.factor_label or item.factor,
                    f"{fnum(item.low_value, 2)} → {fnum(item.high_value, 2)}",
                    fmoney(low_target),
                    fmoney(high_target),
                    fmoney(item.swing),
                    item.note or "—",
                    sens_tag,
                ]
            )
        tables.append(
            _table(
                "敏感性排序（龙卷风，按摆幅降序）",
                ["因素", "低档 → 高档", "偏低时月净利", "偏高时月净利", "摆幅", "说明", "来源"],
                trows,
            )
        )

    if calc.sensitivity:
        src_points = SourceRef.assumption("敏感性假设：单因素档位扫描（含基准档位标记）")
        point_tag = index.add(src_points)
        prows: list[list[str]] = []
        for point in calc.sensitivity[:16]:
            prows.append(
                [
                    point.factor_label or point.factor,
                    fnum(point.value, 2),
                    fmoney(point.monthly_revenue, symbol=False),
                    fmoney(point.monthly_net_profit, symbol=False),
                    fmonths(point.payback_months),
                    "基准" if point.is_base else "—",
                    point_tag,
                ]
            )
        tables.append(
            _table(
                "单因素敏感性明细",
                ["因素", "档位值", "月营收（元）", "月净利（元）", "回本（月）", "标记", "来源"],
                prows,
            )
        )

    if not tornado and not calc.sensitivity and not statements:
        body_parts.append("测算结果未提供敏感性数据（sensitivity / tornado 为空）。")

    return ReportSection(
        key="sensitivity",
        title="敏感性结论",
        body="\n\n".join(body_parts) or "测算结果未提供敏感性数据。",
        level=2,
        tables=tables,
    )


def _build_profile_section(
    profile: Optional[UserProfile],
    applied_rules: Sequence[AppliedRule],
    rule_warnings: Sequence[str],
    index: _SourceIndex,
) -> ReportSection:
    profile_bits: list[str] = []
    if profile is not None:
        budget_text = fmoney(profile.budget) if profile.budget is not None else "未提供"
        profile_bits = [
            f"总预算 {budget_text}",
            f"经营经验 {EXPERIENCE_LABELS.get(profile.experience or '', profile.experience or '未提供')}",
            f"在店程度 {INVOLVEMENT_LABELS.get(profile.involvement or '', profile.involvement or '未提供')}",
            f"风险偏好 {RISK_LABELS.get(profile.risk_preference or '', profile.risk_preference or '未提供')}",
        ]
    body_parts = [
        "用户画像：" + "；".join(profile_bits) + "。" if profile_bits else "未提供用户画像，未应用画像规则。",
        (
            "以下规则按画像给出参数调整/建议（阈值与数值来自 config/profile_rules.yaml），"
            "每条记录保留调整前后值与理由。若「调整后」与本次测算所用参数不同，请按调整后的参数重新测算后再决策。"
        ),
    ]
    if rule_warnings:
        body_parts.append(
            "画像规则提示：\n" + "\n".join(f"- {soften_absolute_wording(text)}" for text in rule_warnings)
        )

    tables: list[dict[str, Any]] = []
    if applied_rules:
        rows: list[list[str]] = []
        for rule in applied_rules:
            rows.append(
                [
                    rule.rule,
                    rule.label,
                    _field_label(rule.field),
                    _fmt_rule_value(rule.before),
                    _fmt_rule_value(rule.after),
                    soften_absolute_wording(rule.reason),
                    SEVERITY_LABELS.get(rule.severity, rule.severity or "—"),
                    index.add(rule.source, "画像规则配置"),
                ]
            )
        tables.append(
            _table(
                "画像规则适配记录",
                ["规则", "标签", "影响字段", "调整前", "调整后", "理由", "严重级", "来源"],
                rows,
            )
        )
    else:
        body_parts.append("当前画像信息不足，未应用任何画像规则。")

    return ReportSection(
        key="profile_adaptation",
        title="画像适配说明",
        body="\n\n".join(body_parts),
        level=2,
        tables=tables,
    )


def _comparison_value(row: ComparisonRow, value: Any) -> str:
    if value is None:
        return "不可回本" if row.key in ("payback_months", "cumulative_payback_month") else "—"
    if isinstance(value, RangeValue):
        if "元" in (row.unit or ""):
            kind = "money"
        elif "人/日" in (row.unit or ""):
            kind = "people"
        elif "月" in (row.unit or ""):
            kind = "months"
        else:
            kind = "number"
        return frange(value, kind)
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        unit = row.unit or ""
        if "元" in unit:
            return fmoney(float(value), symbol=False)
        if "人/日" in unit:
            return f"{float(value):,.1f} 人/日"
        if "月" in unit:
            return f"{float(value):,.1f} 个月"
        return fnum(float(value), 2) + (f" {unit}" if unit else "")
    if isinstance(value, (list, tuple)):
        return "；".join(str(v) for v in value) or "—"
    return str(value)


def _comparison_delta(row: ComparisonRow, delta: Optional[float]) -> str:
    if delta is None:
        return "—"
    if abs(float(delta)) < 1e-9:
        return "基准"
    unit = row.unit or ""
    if "元" in unit:
        return ("+" if delta > 0 else "") + fmoney(float(delta))
    if "人/日" in unit:
        return f"{float(delta):+,.1f} 人/日"
    if "月" in unit:
        return f"{float(delta):+,.1f} 个月"
    return f"{float(delta):+,.2f}"


def _build_comparison_section(
    comparisons: Optional[ComparisonResult],
) -> Optional[ReportSection]:
    if comparisons is None or (not comparisons.columns and not comparisons.rows):
        return None
    columns = comparisons.columns
    # D6：来自 comparison 的文本（列标签 / 行标签 / 单元格 / 差值）统一先软化禁用词再渲染
    headers = ["指标"] + [
        soften_absolute_wording(col.label or col.plan_name or col.id or f"方案 {i + 1}")
        for i, col in enumerate(columns)
    ]
    rows: list[list[str]] = []
    for row in comparisons.rows:
        row_label = soften_absolute_wording(row.label or row.key)
        cells = [row_label]
        for i in range(len(columns)):
            value = row.values[i] if i < len(row.values) else None
            cells.append(soften_absolute_wording(_comparison_value(row, value)))
        rows.append(cells)
        deltas = list(row.delta_vs_baseline or [])
        if row.kind in ("number", "range") and any(
            d is not None and abs(float(d)) > 1e-9 for d in deltas
        ):
            delta_cells = [f"{row_label}（较基准差值）"]
            for i in range(len(columns)):
                delta = deltas[i] if i < len(deltas) else None
                delta_cells.append(soften_absolute_wording(_comparison_delta(row, delta)))
            rows.append(delta_cells)

    body_parts: list[str] = [
        "对比表并列展示各方案/版本的测算结果（左侧第一列为基准），仅用于比较差异，不代表推荐结论；由你结合风险与核实结果决定。"
    ]
    if comparisons.highlights:
        body_parts.append(
            "要点：\n"
            + "\n".join(f"- {soften_absolute_wording(text)}" for text in comparisons.highlights)
        )
    if comparisons.warnings:
        body_parts.append(
            "对比提示：\n"
            + "\n".join(f"- {soften_absolute_wording(text)}" for text in comparisons.warnings)
        )
    return ReportSection(
        key="comparison",
        title="方案对比",
        body="\n\n".join(body_parts),
        level=2,
        tables=[_table("方案对比", headers, rows)],
    )


def _ranking_from_comparison(
    comparisons: ComparisonResult,
    profile: Optional[UserProfile],
    config: Optional[Mapping[str, Any]] = None,
) -> Optional[Mapping[str, Any]]:
    """从多版本对比（>=2 列）构造简化的候选排序（仅用于报告摘要展示）。

    完整的多点位评估应通过 ``ria.ui.flows.screen_sites`` 生成 site_ranking 传入；
    这里仅提取对比表中的初始投入/月净利/回本三列做轻量排序，门禁统一标记为
    ``blue_verify_first``（对比表快照不含完整风险门禁信息，提示先核实）。
    """
    if comparisons is None or len(comparisons.columns or []) < 2:
        return None
    site_named = sum(
        1
        for col in (comparisons.columns or [])
        if isinstance(getattr(col, "meta", None), Mapping) and str(col.meta.get("site_name") or "").strip()
    )
    if site_named < 2:
        return None
    try:
        from ria.report.ranking import rank_candidates

        def _row_value(key: str) -> list[Any]:
            row = comparisons.get_row(key)
            return list(row.values) if row is not None else []

        inv = _row_value("initial_investment")
        profit = _row_value("monthly_net_profit_range")
        payback = _row_value("payback_months")
        candidates: list[dict[str, Any]] = []
        for idx, col in enumerate(comparisons.columns):
            def _num(seq: list[Any], i: int) -> Optional[float]:
                if i >= len(seq):
                    return None
                val = seq[i]
                if isinstance(val, RangeValue):
                    val = val.base
                if isinstance(val, bool):
                    return None
                try:
                    return float(val)
                except (TypeError, ValueError):
                    return None

            init_val = _num(inv, idx) or 0.0
            profit_val = _num(profit, idx)
            payback_val = _num(payback, idx)
            calc = CalcResult(
                total_initial_investment=float(init_val),
                monthly_net_profit=float(profit_val or 0.0),
                monthly_revenue=0.0,
                monthly_total_cost=0.0,
                payback_months=payback_val,
            )
            is_unrecoverable = payback_val is None or (profit_val is not None and profit_val <= 0)
            candidates.append(
                {
                    "candidate_id": col.id or f"col-{idx + 1}",
                    "label": col.label or col.plan_name or col.id or f"候选 {idx + 1}",
                    "profile": profile or UserProfile(),
                    "calc": calc,
                    "gate": {"gate_status": "red_blocked" if is_unrecoverable else "blue_verify_first"},
                }
            )
        ranked = rank_candidates(candidates, profile, config=config)
        ranked = dict(ranked)
        ranked["derived_from_comparison"] = True
        ranked["disclaimer"] = (
            "本排序由方案对比快照简化提取（仅初始投入/月净利/回本三项），未纳入完整门禁与蒙特卡洛详情，"
            "仅作条件式优先级提示；请使用「多候选点位一键批量筛选」生成完整排序后再决策。"
        )
        return ranked
    except Exception:
        return None


def _build_ranking_section(
    site_ranking: Optional[Mapping[str, Any]],
    index: _SourceIndex,
) -> Optional[ReportSection]:
    """P2-1 多候选点位综合筛选与帕累托前沿章节。"""
    if not isinstance(site_ranking, Mapping):
        return None
    rows_raw = site_ranking.get("ranking")
    if not isinstance(rows_raw, list) or not rows_raw:
        rows_raw = site_ranking.get("candidates") if isinstance(site_ranking.get("candidates"), list) else []
    if not rows_raw:
        return None
    src = SourceRef.assumption(
        "多候选点位加权排序与帕累托前沿（config/profile_rules.yaml::site_ranking）",
        note=(
            f"风险偏好={site_ranking.get('risk_preference') or 'balanced'}；"
            "门禁优先字典序 + 四维加权分 + 三维帕累托前沿"
        ),
    )
    tag = index.add(src)
    table_rows: list[list[str]] = []
    for cand in rows_raw:
        if not isinstance(cand, Mapping):
            continue
        dims = cand.get("dimensions") if isinstance(cand.get("dimensions"), Mapping) else {}
        table_rows.append(
            [
                str(cand.get("rank") or "—"),
                soften_absolute_wording(str(cand.get("label") or cand.get("candidate_id") or "—")),
                soften_absolute_wording(str(cand.get("gate_label") or cand.get("gate_status") or "—")),
                f"{float(cand.get('score') or 0):.1f}",
                f"{float(dims.get('payback_speed') or 0):.0f} / {float(dims.get('downside_safety') or 0):.0f} / "
                f"{float(dims.get('location_fit') or 0):.0f} / {float(dims.get('capital_efficiency') or 0):.0f}",
                fmoney(cand.get("initial_investment")),
                fmoney(cand.get("monthly_net_profit")),
                (f"{float(cand.get('first_year_loss_prob')) * 100:.1f}%" if cand.get("first_year_loss_prob") is not None else "—"),
                "★ 帕累托前沿" if cand.get("is_pareto_optimal") or cand.get("pareto_optimal") else (
                    ("被 " + "、".join(str(x) for x in (cand.get("dominated_by") or [])) + " 支配")
                    if cand.get("dominated_by")
                    else "—"
                ),
                tag,
            ]
        )
    tables = [
        _table(
            "多候选点位综合筛选与帕累托前沿（P2-1）",
            ["排名", "候选点位", "门禁", "综合分", "回本效率/下行/位置/资金", "初始投入", "月净利", "首年亏损概率", "帕累托", "来源"],
            table_rows,
            note=(
                "排序：门禁优先字典序（红线拦截点位永远排在无红线点位之后）→ 同门禁层按风险偏好加权分降序 → "
                "同分按首年亏损概率/回本周期/candidate_id 稳定决胜；帕累托前沿按初始投入越小、首年亏损概率越低、"
                "月净利越高三维判定。排序仅为条件式优先级参考，不构成投资建议。"
            ),
        )
    ]
    frontier_ids = list(site_ranking.get("pareto_frontier") or [])
    tables.append(
        _table(
            "帕累托有效前沿（P2-1）",
            ["候选点 ID", "说明"],
            [
                [
                    str(cid),
                    "无其他无红线点位在初始投入/首年亏损概率/月净利三维上同时更优（不被严格支配）",
                ]
                for cid in frontier_ids
            ]
            or [["—", "当前无红线外可比候选点进入帕累托前沿（全部触发红线拦截或缺少可比数据）"]],
            note="红线拦截点位不进入帕累托前沿。",
        )
    )
    priority = site_ranking.get("field_audit_priority")
    priority_rows = [
        [
            str(row.get("priority") or idx + 1),
            soften_absolute_wording(str(row.get("label") or row.get("candidate_id") or "—")),
            str(row.get("rank") or "—"),
            str(row.get("calibration") or "—"),
            "是" if row.get("needs_field_audit") else "否（可复核已有实绩）",
            soften_absolute_wording(str(row.get("reason") or "")),
        ]
        for idx, row in enumerate(priority or [])
        if isinstance(row, Mapping)
    ]
    tables.append(
        _table(
            "实地踩点优先级与核实清单（P2-1）",
            ["优先级", "候选点位", "综合排名", "校准方式", "是否需实地踩点", "说明"],
            priority_rows
            or [["—", "当前所有候选点均触发红线拦截，不进入实地踩点优先级", "—", "—", "—", "先消除红线项或更换点位后再筛选"]],
            note="红线拦截点位不进入实地踩点优先级；建议优先核实排名靠前但尚未有参考店/实地计数的候选点。",
        )
    )
    negotiation = site_ranking.get("negotiation_points")
    if isinstance(negotiation, list) and negotiation:
        talk_rows = []
        for entry in negotiation:
            if not isinstance(entry, Mapping):
                continue
            points = entry.get("talking_points") or []
            if not isinstance(points, list) or not points:
                continue
            for point in points:
                talk_rows.append(
                    [
                        soften_absolute_wording(str(entry.get("label") or entry.get("candidate_id") or "—")),
                        soften_absolute_wording(str(point)),
                    ]
                )
        if talk_rows:
            tables.append(
                _table(
                    "候选点位核心谈判筹码（P2-1）",
                    ["候选点位", "谈判/核实要点"],
                    talk_rows,
                    note="谈判筹码由逆向保本、安全边际与概率模拟推导，仅为条件式建议，不构成投资建议。",
                )
            )
    body = (
        "多候选点位综合排序（门禁优先字典序 + 风险偏好四维加权分）与帕累托有效前沿见下表。"
        + ("（本表由方案对比快照简化提取，完整评估请使用多点位批量筛选。）" if site_ranking.get("derived_from_comparison") else "")
        + " "
        + soften_absolute_wording(str(site_ranking.get("disclaimer") or ""))
    )
    return ReportSection(
        key="site_ranking",
        title="多候选点位综合筛选与帕累托前沿（P2-1）",
        body=body,
        level=2,
        tables=tables,
    )


def _build_actuals_review_section(
    actuals_review: Optional[Mapping[str, Any]],
    index: _SourceIndex,
) -> Optional[ReportSection]:
    """P2-3 投后实绩复盘与四维偏差归因章节。"""
    if not isinstance(actuals_review, Mapping):
        return None
    latest = actuals_review.get("latest") if isinstance(actuals_review.get("latest"), Mapping) else actuals_review
    if not isinstance(latest, Mapping) or "delta_total" not in latest:
        return None
    src = SourceRef.user(
        "投后实绩复盘（用户回填月度实绩）",
        note="实绩由用户录入/确认；预测值与归因由确定性四维分解生成",
    )
    tag = index.add(src)
    predicted = latest.get("predicted") if isinstance(latest.get("predicted"), Mapping) else {}
    actual = latest.get("actual") if isinstance(latest.get("actual"), Mapping) else {}
    rows = [
        ["月营收（预测 / 实绩）", f"{fmoney(predicted.get('monthly_revenue'))} / {fmoney(actual.get('monthly_revenue'))}", tag],
        ["日客流（预测 / 实绩）", f"{float(predicted.get('daily_customers') or 0):,.1f} / {float(actual.get('daily_customers') or 0):,.1f} 人/日", tag],
        ["客单价（预测 / 实绩）", f"{fmoney(predicted.get('average_order_value'))} / {fmoney(actual.get('average_order_value'))}", tag],
        ["月净利（预测 / 实绩）", f"{fmoney(predicted.get('monthly_net_profit'))} / {fmoney(actual.get('monthly_net_profit'))}", tag],
        ["利润偏差（实绩 − 预测）", f"{fmoney(latest.get('profit_error'))} 元", tag],
        ["偏差方向", str(latest.get("bias_direction") or "—"), tag],
        ["营收是否落在预测区间内", "是" if latest.get("within_predicted_interval") else "否", tag],
        ["恒等式闭合残差", f"{float(latest.get('identity_residual') or 0):.6f} 元", tag],
    ]
    tables = [
        _table("投后实绩复盘摘要（P2-3）", ["指标", "预测 / 实绩", "来源"], rows, note=soften_absolute_wording(str(latest.get("diagnosis") or ""))),
    ]
    comp_rows = [
        ["客流与营业天数", fmoney(latest.get("delta_customers")), tag],
        ["客单价", fmoney(latest.get("delta_aov")), tag],
        ["变动成本率", fmoney(latest.get("delta_variable_cost_rate")), tag],
        ["固定成本", fmoney(latest.get("delta_fixed_cost")), tag],
        ["营收结构（双渠道/满减口径差）", fmoney(latest.get("delta_revenue_structure")), tag],
        ["口径闭合调整项", fmoney(latest.get("delta_consistency")), tag],
        ["合计（= 实绩 − 预测净利）", fmoney(latest.get("delta_total")), tag],
    ]
    tables.append(
        _table(
            "四维利润偏差归因（P2-3）",
            ["因子", "利润影响（元）", "来源"],
            comp_rows,
            note="Δ客流 + Δ客单价 + Δ变动成本率 + Δ固定成本 + Δ结构 + Δ闭合项 = 实绩月净利 − 预测月净利；残差应 < 0.01 元。",
        )
    )
    emp = actuals_review.get("empirical") if isinstance(actuals_review.get("empirical"), Mapping) else None
    if emp:
        tables.append(
            _table(
                "经验贝叶斯自校准建议（P2-3，默认不自动生效）",
                ["指标", "结果", "来源"],
                [
                    ["同品类实绩样本数", str(emp.get("n") or 0), tag],
                    ["实绩/预测比值中位数", f"{float(emp.get('median_ratio') or 0):.4f}" if emp.get("median_ratio") is not None else "—", tag],
                    ["建议校准系数（收缩后）", f"{float(emp.get('suggested_factor') or 1):.4f}", tag],
                    ["当前是否生效", "已按用户显式确认生效" if emp.get("applied") else "未生效（effective_factor=1.0，需用户确认）", tag],
                    ["说明", soften_absolute_wording(str(emp.get("note") or "")), tag],
                ],
                note="经验贝叶斯系数仅作为建议，不静默改写全局配置；样本数达到门槛并经用户显式确认后才用于后续校准。",
            )
        )
    ref = actuals_review.get("reference_store") if isinstance(actuals_review.get("reference_store"), Mapping) else None
    if ref:
        tables.append(
            _table(
                "已开业门店转参考店候选（P2-3）",
                ["指标", "结果", "来源"],
                [
                    ["参考店名称", soften_absolute_wording(str(ref.get("store_name") or "—")), tag],
                    ["日客流 / 客单价", f"{float(ref.get('daily_customers') or 0):,.1f} 人/日 / {fmoney(ref.get('average_order_value'))}", tag],
                    ["月营收 / 客流指数", f"{fmoney(ref.get('monthly_revenue'))} / {float(ref.get('traffic_index') or 0):,.2f}", tag],
                    ["说明", soften_absolute_wording(str(ref.get("note") or "")), tag],
                ],
                note="需用户确认后才用于下一家新候选点的 reference_store 校准（最高优先级）。",
            )
        )
    body = (
        "投后实绩与预测的四维利润偏差归因与经验贝叶斯建议见下表："
        + soften_absolute_wording(str(latest.get("diagnosis") or ""))
        + " 经验贝叶斯建议默认不自动生效，需用户显式确认；实绩数据需按 POS/小票/账单核实。"
    )
    return ReportSection(
        key="actuals_review",
        title="投后实绩复盘与四维偏差归因（P2-3）",
        body=body,
        level=2,
        tables=tables,
    )


def _build_risks_section(
    risks: Sequence[RiskItem],
    verification_checklist: Sequence[str],
    index: _SourceIndex,
    *,
    decision_gate: Optional[Mapping[str, Any]] = None,
    claim_info: Optional[Mapping[str, Any]] = None,
) -> ReportSection:
    counts = {"high": 0, "medium": 0, "low": 0}
    for risk in risks:
        counts[risk.severity] = counts.get(risk.severity, 0) + 1
    if risks:
        body_head = (
            f"风险清单（按严重级排序）：共 {len(risks)} 项，其中高 {counts.get('high', 0)} 项、"
            f"中 {counts.get('medium', 0)} 项、低 {counts.get('low', 0)} 项；每条风险都给出证据、说明与核实建议。"
        )
    else:
        body_head = "当前参数下未触发风险规则（风险清单为空）；仍建议完成下面的核实清单后再决策。"
    checklist_text = "最值得先核实的三件事：\n" + "\n".join(
        f"{i + 1}. {text}" for i, text in enumerate(verification_checklist)
    )
    if isinstance(decision_gate, Mapping) and decision_gate:
        counts = decision_gate.get("counts") or {}
        body_head += (
            f"\n\n决策门禁（三层）：{decision_gate.get('gate_label')} — "
            f"{soften_absolute_wording(decision_gate.get('gate_text') or '')}"
            f"（红线拦截 {counts.get('hard_kill', 0)} / 可谈判优化 {counts.get('negotiable', 0)} / "
            f"前置核实 {counts.get('verify_required', 0)}）"
        )
    if isinstance(claim_info, Mapping) and claim_info.get("provided") and claim_info.get("over_optimistic"):
        body_head += "\n\n招商口径核验：品牌方宣称口径明显高于模型区间（见「招商口径核验」表），请按表内尽调要求核实后再决策。"
    tables: list[dict[str, Any]] = []
    if risks:
        rows: list[list[str]] = []
        for risk in risks:
            rows.append(
                [
                    SEVERITY_LABELS.get(risk.severity, risk.severity),
                    f"{risk.title}（{risk.code}）",
                    soften_absolute_wording(risk.evidence),
                    soften_absolute_wording(risk.message),
                    soften_absolute_wording(risk.suggestion),
                    index.add(risk.source, "风险规则库 config/profile_rules.yaml"),
                ]
            )
        tables.append(
            _table(
                "风险清单",
                ["严重级", "风险", "证据", "给用户的说明", "核实建议", "来源"],
                rows,
            )
        )
    # P0-4 三层决策门禁表（追加在风险清单表之后，保持 tables[0] 为风险清单）
    if isinstance(decision_gate, Mapping) and decision_gate:
        gate_rows: list[list[str]] = []
        labels = decision_gate.get("tier_labels") or {}
        for tier, title_default in (
            ("hard_kill", "红线拦截"),
            ("negotiable", "可谈判优化"),
            ("verify_required", "前置核实"),
        ):
            items = decision_gate.get(tier) or []
            codes_text = (
                "、".join(
                    f"{it.get('title') or it.get('code')}（{it.get('code')}·{it.get('severity')}）"
                    for it in items
                )
                if items
                else "—"
            )
            gate_rows.append(
                [
                    str(labels.get(tier) or title_default),
                    codes_text,
                    str(len(items)),
                ]
            )
        unmapped_cnt = int((decision_gate.get("counts") or {}).get("unmapped") or 0)
        if unmapped_cnt > 0:
            unmapped_items = decision_gate.get("unmapped") or []
            gate_rows.append(
                [
                    "未分类风险",
                    "、".join(
                        f"{it.get('title') or it.get('code')}（{it.get('code')}·{it.get('severity')}）"
                        for it in unmapped_items
                    ) or "—",
                    str(unmapped_cnt),
                ]
            )
        gate_rows.append(
            [
                "门禁状态",
                f"{decision_gate.get('gate_label')} — "
                f"{soften_absolute_wording(decision_gate.get('gate_text') or '')}",
                str(len(risks)),
            ]
        )
        tables.append(
            _table(
                "决策门禁（三层）",
                ["门禁层级", "风险（标题 / 代码 / 严重级）", "数量"],
                gate_rows,
                note="红线拦截项需先消除或更换点位/店型；可谈判项可通过谈租金、缩面积、压装修或补安全垫改善；前置核实项须先补齐数据与参数核实。",
            )
        )

    # P0-4 招商口径核验表（仅当用户提供 franchise_claim 时）
    if isinstance(claim_info, Mapping) and claim_info.get("provided"):
        claim_tag = index.add(
            SourceRef.user("品牌方招商宣称口径（用户提供/招商材料转录）"),
            "招商宣称口径",
        )
        model_tag = index.add(
            SourceRef.assumption("模型营收/回本区间（位置驱动的营收预估与确定性测算）"),
            "模型区间",
        )
        crow: list[list[str]] = []
        if claim_info.get("claimed_daily_customers") is not None:
            crow.append(["宣称日客流", f"{float(claim_info['claimed_daily_customers']):,.0f} 人/日", claim_tag])
        if claim_info.get("claimed_monthly_revenue") is not None:
            crow.append(
                ["宣称月营收", f"{float(claim_info['claimed_monthly_revenue']):,.0f} 元/月", claim_tag]
            )
        if claim_info.get("claimed_payback_months") is not None:
            crow.append(
                ["宣称回本周期", f"{float(claim_info['claimed_payback_months']):,.1f} 个月", claim_tag]
            )
        if claim_info.get("model_monthly_revenue_base") is not None:
            crow.append(
                [
                    "模型月营收（中位 / 高档）",
                    f"{float(claim_info['model_monthly_revenue_base']):,.0f} / "
                    f"{float(claim_info.get('model_monthly_revenue_high') or 0):,.0f} 元/月",
                    model_tag,
                ]
            )
        if claim_info.get("ratio_vs_high") is not None:
            crow.append(
                [
                    "宣称月营收相对模型（中位 / 高档）倍数",
                    f"{claim_info.get('ratio_vs_base')} 倍 / {claim_info.get('ratio_vs_high')} 倍",
                    model_tag,
                ]
            )
        if claim_info.get("implied_sales_per_sqm") is not None:
            crow.append(
                ["隐含月坪效", f"{float(claim_info['implied_sales_per_sqm']):,.0f} 元/㎡·月", claim_tag]
            )
        if claim_info.get("optimistic_payback_months") is not None:
            crow.append(
                [
                    "模型乐观情景回本",
                    f"{float(claim_info['optimistic_payback_months']):,.1f} 个月",
                    model_tag,
                ]
            )
        verdict = (
            "明显偏乐观（已触发 CLAIM_OVER_OPTIMISTIC）"
            if claim_info.get("over_optimistic")
            else "未明显偏离模型区间（仍需实地核实）"
        )
        crow.append(["核验结论", verdict, model_tag])
        crow.append(["尽调要求", str(claim_info.get("due_diligence") or ""), model_tag])
        tables.append(
            _table(
                "招商口径核验（照妖镜）",
                ["项目", "数值 / 说明", "来源"],
                crow,
                note="宣称口径仅作为对照信息；请以普通门店真实 POS 流水与水电单、实际租金报价为准。",
            )
        )

    return ReportSection(
        key="risks_checklist",
        title="风险与核实清单",
        body=body_head + "\n\n" + checklist_text,
        level=2,
        tables=tables,
    )


def _softened_assumption(item: Assumption) -> Assumption:
    """假设文案软化禁用词（返回副本，不修改上游对象；数字与口径含义不变）。"""
    text = soften_absolute_wording(item.text)
    note = soften_absolute_wording(item.note) if item.note else ""
    if text == item.text and note == (item.note or ""):
        return item
    return Assumption(
        text=text,
        source=item.source,
        field=item.field,
        value=item.value,
        unit=item.unit,
        note=note,
    )


def _collect_assumptions(
    version: Optional[PlanVersion],
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    config: Mapping[str, Any],
    *,
    defaults_used: bool = False,
) -> list[Assumption]:
    items: list[Assumption] = []
    if version is not None:
        items.extend(_softened_assumption(a) for a in (version.assumptions or []))
    if revenue is not None:
        items.extend(_softened_assumption(a) for a in (revenue.assumptions or []))
    if defaults_used:
        # R3：参数底值来自表单示例默认值 → 显式声明，避免读者误以为金额都来自用户输入
        items.append(
            Assumption(
                text=str(config_value(config, "advice", "defaults_used", "assumption_text")),
                source=SourceRef.assumption(
                    str(config_value(config, "advice", "defaults_used", "label")),
                    note="CostParams.extras.defaults_used=True（R3：参数底值为表单示例默认值）",
                ),
                field="defaults_used",
                value=True,
                unit="",
            )
        )
    pessimistic = calc.get_scenario("pessimistic")
    optimistic = calc.get_scenario("optimistic")
    if pessimistic is not None or optimistic is not None:
        items.append(
            Assumption(
                text="三情景假设：乐观/中性/悲观由客流系数与食材成本率变动构造（参数见 CostParams）",
                source=SourceRef.assumption("三情景假设（optimistic_*/pessimistic_* 参数）"),
                field="scenarios",
                value=calc.params_snapshot.get("pessimistic_traffic_multiplier")
                if calc.params_snapshot
                else None,
                unit="倍",
            )
        )
    items.append(
        Assumption(
            text="静态回本 = 初始投入 ÷ 稳态月净利（未折现）；累计净现金流回正含爬坡期（若启用）",
            source=SourceRef.assumption("回本口径"),
            field="payback_months",
            value=calc.payback_months,
            unit="月",
        )
    )
    items.append(
        Assumption(
            text="保本日客流 = 固定月成本 ÷（客单价 × 营业天数 ×（1 - 变动成本率））",
            source=SourceRef.assumption("保本口径"),
            field="break_even_daily_customers",
            value=calc.break_even_daily_customers,
            unit="人/日",
        )
    )
    # 去重（按 text + field + value）
    seen: set[tuple[str, str, str]] = set()
    out: list[Assumption] = []
    for item in items:
        key = (item.text, item.field, str(item.value))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _build_appendix_section(
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    snapshot: Optional[SiteSnapshot],
    assumptions: Sequence[Assumption],
    index: _SourceIndex,
    *,
    is_mock: bool,
    month: str,
    store_label: str,
    defaults_declaration: str = "",
) -> ReportSection:
    body_bullets = [
        "月度数字为稳态月基准值（不含爬坡期影响）；初始投入为一次性投入各项之和。",
        "静态回本 = 初始投入 ÷ 稳态月净利（未折现）；累计净现金流回正月份为累计净现金流由负转正的月份（含爬坡期，若启用）。",
        "保本日客流 = 固定月成本 ÷（客单价 × 营业天数 ×（1 - 变动成本率））；固定月成本含折旧摊销、税费附加等非营收比例项。",
        "位置数据：客流指数 / uv_index / TGI 均为相对指数，不是人数、非实时；占比为 0~1 的小数；统计月份见「位置依据」。",
    ]
    if is_mock:
        body_bullets.append(
            "示例数据（mock）：带「示例数据」标注的来源不是真实 MCP 返回，仅用于离线演示与测试。"
        )
    limitation_bullets = [
        "本报告不预测突发事件、政策变化与竞争格局突变；未考虑资金时间价值与通胀。",
        "租金递增、免租期、转让费、加盟条款与实际装修报价可能与本报告参数不同，请以签约文本为准。",
        "位置指数为相对指数且为月级汇总，不能替代实地计数；营收与净利为区间估算。",
        "画像规则调整的是建议参数；若与本次测算参数不同，需重新测算后对比结论。",
    ]
    body_parts: list[str] = []
    if defaults_declaration:
        body_parts.append("参数来源声明（R3）：" + defaults_declaration)
    body_parts.append("口径说明：\n" + "\n".join(f"- {text}" for text in body_bullets))
    body_parts.append("模型局限：\n" + "\n".join(f"- {text}" for text in limitation_bullets))
    upstream_warnings: list[Any] = list(calc.warnings or [])
    if revenue is not None:
        upstream_warnings.extend(revenue.warnings or [])
    if snapshot is not None:
        upstream_warnings.extend(snapshot.warnings or [])
    softened = _softened_texts(upstream_warnings)
    if softened:
        body_parts.append("上游模块提示（措辞已中性化）：\n" + "\n".join(f"- {text}" for text in softened))

    tables: list[dict[str, Any]] = []
    # 先登记假设来源，再生成来源明细表，保证 [S#] 编号与正文引用一致
    arows: list[list[str]] = []
    for item in assumptions:
        value_text = _fmt_rule_value(item.value) if item.value is not None else "—"
        arows.append(
            [
                soften_absolute_wording(item.text),
                item.field or "—",
                value_text,
                item.unit or "—",
                index.add(item.source, "模型假设"),
            ]
        )
    source_rows = index.table_rows()
    if source_rows:
        tables.append(
            _table(
                "数据来源（[S#] 编号与正文引用一致）",
                ["编号", "类型", "来源标签", "工具 / 链接", "统计月份", "是否示例数据"],
                source_rows,
                note=f"点位类型：{store_label}；统计月份：{month}。",
            )
        )
    if arows:
        tables.append(
            _table("假设清单", ["假设", "字段", "取值", "单位", "来源"], arows)
        )

    return ReportSection(
        key="sources_assumptions",
        title="数据来源与假设附录",
        body="\n\n".join(body_parts),
        level=2,
        tables=tables,
    )


def _section_disclaimer() -> ReportSection:
    return ReportSection(key="disclaimer", title="免责声明", body=DISCLAIMER, level=2)


# ---------------------------------------------------------------------------
# Markdown 渲染
# ---------------------------------------------------------------------------


def _md_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _render_table(table: Mapping[str, Any]) -> list[str]:
    headers = [str(h) for h in (table.get("headers") or [])]
    if not headers:
        return []
    lines = [
        "| " + " | ".join(_md_cell(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in table.get("rows") or []:
        cells = [str(c) for c in row]
        cells += [""] * (len(headers) - len(cells))
        lines.append("| " + " | ".join(_md_cell(c) for c in cells[: len(headers)]) + " |")
    return lines


def _render_item(item: Mapping[str, Any]) -> str:
    label = str(item.get("label") or "").strip()
    value = item.get("value")
    unit = str(item.get("unit") or "").strip()
    source = str(item.get("source") or "").strip()
    text = ""
    if label:
        text += f"{label}："
    if value is not None:
        text += str(value)
    if unit:
        text += f" {unit}"
    if source:
        text += f"（来源：{source}）"
    return f"- {text}"


def _render_section(section: ReportSection) -> list[str]:
    level = max(1, min(int(section.level or 2), 6))
    lines: list[str] = [f"{'#' * level} {section.title}"]
    if section.body:
        lines.append("")
        lines.append(section.body)
    for table in section.tables:
        lines.append("")
        if table.get("title"):
            lines.append(f"**{table['title']}**")
            lines.append("")
        lines.extend(_render_table(table))
        if table.get("note"):
            lines.append("")
            lines.append(f"注：{table['note']}")
    if section.items:
        lines.append("")
        for item in section.items:
            lines.append(_render_item(item))
    return lines


def render_markdown(report: ReportData) -> str:
    """把 ReportData 的结构化字段渲染为完整中文 Markdown（不读取 report.markdown）。"""
    lines: list[str] = [f"# {report.title}"]
    if report.subtitle:
        lines.append("")
        lines.append(f"> {report.subtitle}")
    if report.generated_at:
        lines.append(f"> 生成时间：{report.generated_at}")
    lines.append("")
    for section in report.sections:
        lines.extend(_render_section(section))
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def to_markdown(report: ReportData | Mapping[str, Any]) -> str:
    """把 ReportData 渲染为中文 Markdown（``report.markdown`` 已填时直接返回）。"""
    if isinstance(report, Mapping):
        report = ReportData.from_dict(report)
    if not isinstance(report, ReportData):
        raise RiaValidationError(f"to_markdown 需要 ReportData，收到 {type(report).__name__}")
    if report.markdown and report.markdown.strip():
        return report.markdown
    return render_markdown(report)


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def build_report(
    version: Optional[PlanVersion | Mapping[str, Any]],
    calc: CalcResult | Mapping[str, Any],
    revenue: Optional[RevenueEstimate | Mapping[str, Any]] = None,
    comparisons: Optional[ComparisonResult | Mapping[str, Any]] = None,
) -> ReportData:
    """生成完整中文报告（含来源/假设附录、风险清单、免责声明、markdown 全文）。

    - ``version`` 容忍 ``None`` / ``PlanVersion`` / 映射；``comparisons`` 容忍 ``None``；
    - ``calc`` 必填（可为 ``CalcResult`` 或映射；``None`` 时回落 ``version.calc``）；
    - 不重新计算财务数字：所有数字直接取自 ``calc`` / ``revenue`` / ``comparisons``。
    """
    version_obj = _as_version(version)
    calc_obj = _as_calc(calc, version_obj)
    revenue_obj = _as_revenue(revenue, version_obj)
    comparisons_obj = _as_comparisons(comparisons)
    snapshot_obj = _as_snapshot(None, version_obj)
    config = load_profile_rules_config()
    version_extra = version_obj.extra if version_obj is not None and isinstance(version_obj.extra, Mapping) else {}
    site_ranking: Optional[Mapping[str, Any]] = (
        version_extra.get("site_ranking")
        if isinstance(version_extra.get("site_ranking"), Mapping)
        else None
    )
    actuals_review: Optional[Mapping[str, Any]] = (
        version_extra.get("actuals_review")
        if isinstance(version_extra.get("actuals_review"), Mapping)
        else None
    )

    profile = version_obj.profile if version_obj is not None else UserProfile()
    if version_obj is not None and version_obj.params is not None:
        params = version_obj.params
    elif calc_obj.params_snapshot:
        params = CostParams.from_dict(calc_obj.params_snapshot)
    else:
        params = CostParams()

    is_mock = _is_mock_data(calc_obj, revenue_obj, snapshot_obj)
    index = _SourceIndex()

    # 画像规则（只给建议参数与解释，不修改 calc 的数字）
    outcome = apply_profile_rules(profile, params, calc=calc_obj)
    applied_rules = list(outcome.rules)
    rule_warnings = list(outcome.warnings)

    # ---- P1：蒙特卡洛概率模拟（默认开启，可配置关闭）----
    category_key = None
    channel_summary: Optional[Mapping[str, Any]] = None
    field_audit_info: Optional[Mapping[str, Any]] = None
    if revenue_obj is not None and isinstance(revenue_obj.extra, Mapping):
        category_key = revenue_obj.extra.get("category_key")
        if isinstance(revenue_obj.extra.get("channels"), Mapping) and revenue_obj.extra["channels"].get("enabled"):
            channel_summary = revenue_obj.extra["channels"]
        if isinstance(revenue_obj.extra.get("field_audit"), Mapping):
            field_audit_info = revenue_obj.extra["field_audit"]
    if not category_key and getattr(profile, "category", None):
        from ria.revenue import channels as channels_mod

        category_key = channels_mod.resolve_category_key(getattr(profile, "category", None))
    mc_cfg = config.get("monte_carlo") if isinstance(config, Mapping) else {}
    mc_enabled = bool((mc_cfg or {}).get("enabled_default", True))
    params_mc = params.extras.get("monte_carlo") if isinstance(params.extras, Mapping) else None
    if isinstance(params_mc, Mapping) and "enabled" in params_mc:
        mc_enabled = bool(params_mc.get("enabled"))
    monte_carlo: Optional[Mapping[str, Any]] = None
    if mc_enabled:
        try:
            monte_carlo = run_monte_carlo(
                calc_obj,
                revenue_obj,
                params,
                profile,
                config=config,
                category_key=category_key,
            )
        except Exception:
            monte_carlo = None
    cashflow_timeline: Optional[Mapping[str, Any]] = None
    season_cfg = params.extras.get("seasonality") if isinstance(params.extras, Mapping) else None
    season_raw_enabled = season_cfg.get("enabled") if isinstance(season_cfg, Mapping) else None
    season_active = isinstance(season_cfg, Mapping) and bool(season_cfg) and (
        (
            season_raw_enabled
            if isinstance(season_raw_enabled, bool)
            else (
                str(season_raw_enabled).strip().lower() in ("1", "true", "yes", "on", "y", "是", "开启")
                if isinstance(season_raw_enabled, str)
                else bool(season_raw_enabled)
            )
        )
        if season_raw_enabled is not None
        else ("opening_month" in season_cfg or "curve" in season_cfg)
    )
    if season_active:
        try:
            cashflow_timeline = simulate_cashflow_timeline(
                calc_obj, params, category_key=category_key
            )
        except Exception:
            cashflow_timeline = None
    # ---- P2-2 租约与加盟合同生命周期（仅合同扩展显式启用时计算）----
    lifecycle_cashflow: Optional[Mapping[str, Any]] = None
    params_extras_lc = params.extras if isinstance(params.extras, Mapping) else {}
    if params_extras_lc.get("lease_contract") or params_extras_lc.get("franchise_contract"):
        try:
            lifecycle_candidate = simulate_lifecycle_cashflow(
                calc_obj,
                params,
                category_key=(category_key if season_active else None),
            )
            lifecycle_cashflow = lifecycle_candidate if lifecycle_candidate.get("enabled") else None
        except Exception:
            lifecycle_cashflow = None

    # 风险规则库
    unconfirmed = _collect_unconfirmed_fields(version_obj)
    risks = evaluate_risks(
        profile,
        calc_obj,
        revenue=revenue_obj,
        snapshot=snapshot_obj,
        params=params,
        unconfirmed_fields=unconfirmed,
        monte_carlo=monte_carlo,
        lifecycle=lifecycle_cashflow,
    )
    verification_checklist = top_verifications(
        profile, calc_obj, revenue=revenue_obj, snapshot=snapshot_obj, risks=risks, config=config
    )
    # P0-4：三层决策门禁 / 逆向保本 / 招商口径核验
    decision_gate = classify_risk_tiers(risks, config=config)
    reverse_info = evaluate_reverse_stress(
        calc_obj, params, profile=profile, revenue=revenue_obj, config=config
    )
    claim_raw = franchise_claim_from_params(params)
    claim_info = (
        evaluate_franchise_claim(claim_raw, calc_obj, revenue_obj, params, config=config)
        if claim_raw
        else {"provided": False}
    )

    site = snapshot_obj.site if snapshot_obj is not None else (
        version_obj.site if version_obj is not None else None
    )
    store_type = (
        params.store_type
        or (profile.store_type or "")
        or (site.type if site is not None else "")
        or ""
    )
    store_label = STORE_TYPE_LABELS.get(store_type, "店型未指定")
    report_subject = _resolve_report_subject(params, profile)
    site_name = (
        (site.name if site is not None else "")
        or (revenue_obj.site_name if revenue_obj is not None else "")
        or (profile.business_district if profile is not None else "")
        or "点位未指定"
    )
    month = (
        (snapshot_obj.month if snapshot_obj is not None else None)
        or (revenue_obj.month if revenue_obj is not None else None)
        or (site.month if site is not None else None)
        or "未提供"
    )
    mock_text = "示例数据（mock）— 非真实 MCP 返回" if is_mock else "非示例数据（用户输入/公开资料/模型假设）"
    title = f"{report_subject} 开店投资分析报告"
    subtitle = f"{store_label} · {site_name} · 统计月份 {month} · {mock_text}"

    summary = build_executive_summary(
        profile,
        calc_obj,
        revenue=revenue_obj,
        snapshot=snapshot_obj,
        risks=risks,
        is_mock=is_mock,
        config=config,
    )
    if isinstance(decision_gate, Mapping):
        summary += (
            f"\n\n决策门禁（三层）：{decision_gate.get('gate_label')} — "
            f"{soften_absolute_wording(decision_gate.get('gate_text') or '')}"
        )
    if isinstance(reverse_info, Mapping) and reverse_info:
        target_m = float(reverse_info.get("target_payback_months") or 0)
        rmax = reverse_info.get("max_affordable_rent")
        rent_str = (
            f"最高可承受月租金约 {fmoney(rmax)}/月"
            if rmax is not None
            else f"即使免租也无法在 {target_m:.0f} 个月内回本"
        )
        margin = reverse_info.get("safety_margin_pct")
        margin_str = f"客流安全边际 {float(margin) * 100:+.1f}%" if margin is not None else "客流安全边际待补充"
        wc_rw = reverse_info.get("working_capital_runway_months")
        buf_rw = reverse_info.get("budget_buffer_runway_months")
        stress_ratio = float((reverse_info.get("cash_runway") or {}).get("stress_revenue_ratio") or 0.6)
        if wc_rw is not None:
            runway_str = f"{stress_ratio:.0%} 营收压力下流动资金可撑约 {float(wc_rw):,.1f} 个月"
            if buf_rw is not None:
                runway_str += f"（含预算缓冲约 {float(buf_rw):,.1f} 个月）"
        else:
            runway_str = f"{stress_ratio:.0%} 营收压力下无月度现金净流出"
        summary += (
            f"\n\n逆向底线（按 {target_m:.0f} 个月回本目标）：{rent_str}；{margin_str}；{runway_str}。"
        )
    if isinstance(monte_carlo, Mapping) and monte_carlo.get("n_trials"):
        loss_p = float(monte_carlo.get("first_year_loss_prob") or 0.0)
        crunch_p = float(monte_carlo.get("cash_crunch_prob") or 0.0)
        summary += (
            f"\n\n概率压力测试（蒙特卡洛 {int(monte_carlo.get('n_trials') or 0):,} 次模拟）："
            f"首年累计经营亏损概率约 {loss_p * 100:.1f}%，首年流动资金击穿概率约 {crunch_p * 100:.1f}%"
            "（模拟概率基于所设输入分布假设，不代表真实发生概率，也不构成投资建议）。"
        )
    if isinstance(cashflow_timeline, Mapping):
        deficit = float(cashflow_timeline.get("peak_operating_deficit") or 0.0)
        summary += (
            f"\n\n淡旺季现金流：开业后最大累计经营现金缺口约 {fmoney(deficit)}"
            + ("（超过流动资金，存在季节性现金击穿风险）。" if cashflow_timeline.get("working_capital_breached") else "（在流动资金可覆盖范围内）。")
        )
    if isinstance(lifecycle_cashflow, Mapping) and lifecycle_cashflow.get("enabled"):
        _lp = lifecycle_cashflow.get("lifecycle_payback_month")
        _ratio = lifecycle_cashflow.get("lease_coverage_ratio")
        summary += (
            "\n\n租约与加盟合同生命周期（P2-2）："
            + (
                f"生命周期回本约 {float(_lp):.2f} 个月（租期覆盖比 {float(_ratio):.2f}）"
                if _lp is not None and _ratio is not None
                else "租期内不可回本或回本极慢"
            )
            + f"；NPV {fmoney(lifecycle_cashflow.get('npv'))} 元，年化 IRR "
            + (
                f"{float(lifecycle_cashflow.get('irr_annual')):.1%}"
                if lifecycle_cashflow.get("irr_annual") is not None
                else "—"
            )
            + "（合同条款为示例/回填假设，需按真实文本核实）。"
        )

    key_metrics, key_metrics_section = _build_key_metrics(calc_obj, revenue_obj, profile, index)

    sections: list[ReportSection] = [
        _section_summary(summary),
        key_metrics_section,
        _build_location_section(
            profile,
            params,
            snapshot_obj,
            revenue_obj,
            index,
            is_mock=is_mock,
            month=month,
            site_name=site_name,
            store_label=store_label,
            field_audit=field_audit_info,
        ),
        _build_cost_section(calc_obj, profile, index, channel_summary=channel_summary),
        _build_payback_section(
            calc_obj,
            profile,
            index,
            config,
            reverse_info=reverse_info,
            cashflow_timeline=cashflow_timeline,
        ),
        _build_scenarios_section(calc_obj, profile, index, config, monte_carlo=monte_carlo),
        _build_sensitivity_section(calc_obj, index, config),
        _build_profile_section(profile, applied_rules, rule_warnings, index),
    ]
    lifecycle_section = _build_lifecycle_section(lifecycle_cashflow, index)
    if lifecycle_section is not None:
        sections.append(lifecycle_section)
    comparison_section = _build_comparison_section(comparisons_obj)
    if comparison_section is not None:
        sections.append(comparison_section)
    ranking_to_show = site_ranking
    if not isinstance(ranking_to_show, Mapping) and comparisons_obj is not None:
        ranking_to_show = _ranking_from_comparison(comparisons_obj, profile, config=config)
    ranking_section = _build_ranking_section(ranking_to_show, index)
    if ranking_section is not None:
        sections.append(ranking_section)
    actuals_section = _build_actuals_review_section(actuals_review, index)
    if actuals_section is not None:
        sections.append(actuals_section)
    sections.append(
        _build_risks_section(
            risks,
            verification_checklist,
            index,
            decision_gate=decision_gate,
            claim_info=claim_info,
        )
    )

    defaults_used = defaults_used_flag(params, calc_obj)
    assumptions = _collect_assumptions(
        version_obj, calc_obj, revenue_obj, config, defaults_used=defaults_used
    )
    # P0-4 新增假设：逆向底线与安全边际 / 招商宣称核验
    assumptions.append(
        _softened_assumption(
            Assumption(
                text=(
                    f"逆向保本（目标回本 {float(reverse_info.get('target_payback_months') or 0):.0f} 个月，含押金联动）："
                    + str((reverse_info.get("rent") or {}).get("note") or "")
                ),
                source=SourceRef.assumption(
                    "逆向保本求解口径（闭式解，与确定性测算同一成本结构）",
                    is_mock=is_mock,
                ),
                field="reverse_stress.rent",
                value=reverse_info.get("max_affordable_rent"),
                unit="元/月",
            )
        )
    )
    if claim_info.get("provided"):
        assumptions.append(
            _softened_assumption(
                Assumption(
                    text=(
                        "品牌方招商宣称口径（用户提供，仅作对照）："
                        + "；".join(claim_info.get("reasons") or [])
                        if claim_info.get("reasons")
                        else "品牌方招商宣称口径（用户提供，仅作对照，未明显偏离模型区间）"
                    ),
                    source=SourceRef.user(
                        "品牌方招商宣称口径（用户提供/招商材料转录）",
                        note=soften_absolute_wording(claim_info.get("source_note") or ""),
                    ),
                    field="franchise_claim",
                    value=claim_info.get("claimed_monthly_revenue"),
                    unit="元/月",
                )
            )
        )
    if isinstance(monte_carlo, Mapping):
        for mc_assumption in monte_carlo.get("assumptions") or []:
            if isinstance(mc_assumption, Assumption):
                assumptions.append(_softened_assumption(mc_assumption))
    if isinstance(cashflow_timeline, Mapping) and cashflow_timeline.get("source") is not None:
        assumptions.append(
            _softened_assumption(
                Assumption(
                    text=str(cashflow_timeline.get("note") or ""),
                    source=cashflow_timeline["source"],
                    field="seasonality_cashflow",
                    value=cashflow_timeline.get("peak_operating_deficit"),
                    unit="元",
                    note=f"seasonality_source={cashflow_timeline.get('seasonality_source')}",
                )
            )
        )
    if isinstance(lifecycle_cashflow, Mapping) and lifecycle_cashflow.get("enabled"):
        lc_source = lifecycle_cashflow.get("source") or SourceRef.assumption(
            "租约与加盟合同生命周期现金流（config/contract_rules.yaml）"
        )
        assumptions.append(
            _softened_assumption(
                Assumption(
                    text=str(lifecycle_cashflow.get("note") or ""),
                    source=lc_source,
                    field="lifecycle_cashflow",
                    value=lifecycle_cashflow.get("npv"),
                    unit="元",
                    note=(
                        f"nuance=合同条款为回填/示例假设；rent_free={lifecycle_cashflow.get('rent_free_months')}, "
                        f"escalation={lifecycle_cashflow.get('annual_escalation_rate')}"
                    ),
                )
            )
        )
    if isinstance(site_ranking, Mapping):
        assumptions.append(
            _softened_assumption(
                Assumption(
                    text=(
                        "多候选点位排序口径：门禁优先字典序（绿<蓝<黄<红）+ 四维加权分 + 三维帕累托前沿；"
                        f"风险偏好 {site_ranking.get('risk_preference') or profile.risk_preference or 'balanced'}，"
                        "权重来自 config/profile_rules.yaml::site_ranking（示例假设、可配置），排序仅供参考。"
                    ),
                    source=SourceRef.assumption(
                        "多候选点位综合评分与帕累托前沿（config/profile_rules.yaml::site_ranking）",
                        is_mock=is_mock,
                    ),
                    field="site_ranking",
                    value=len(site_ranking.get("ranking") or []) if isinstance(site_ranking.get("ranking"), list) else None,
                    unit="个候选点",
                )
            )
        )
    if isinstance(actuals_review, Mapping) and actuals_review:
        assumptions.append(
            _softened_assumption(
                Assumption(
                    text=(
                        "投后实绩复盘口径：四维利润偏差 = 客流与营业天数 + 客单价 + 变动成本率 + 固定成本 + 结构/闭合项；"
                        "实绩由用户回填，需按 POS/小票/账单核实；经验贝叶斯建议默认不自动生效。"
                    ),
                    source=SourceRef.user("投后实绩复盘（用户回填月度实绩）"),
                    field="actuals_review",
                    value=(actuals_review.get("latest") or actuals_review).get("delta_total")
                    if isinstance(actuals_review.get("latest") or actuals_review, Mapping)
                    else None,
                    unit="元",
                )
            )
        )
    defaults_declaration = ""
    if defaults_used:
        defaults_declaration = (
            str(config_value(config, "advice", "defaults_used", "assumption_text"))
            + "。CalcResult 里的参数来源已标为「参数表单值（初始为示例默认值，需按实际核实）」，"
            "不是用户逐项填写的实际数字（对应风险清单 COST_DEFAULTS_USED）。"
        )
    sections.append(
        _build_appendix_section(
            calc_obj,
            revenue_obj,
            snapshot_obj,
            assumptions,
            index,
            is_mock=is_mock,
            month=month,
            store_label=store_label,
            defaults_declaration=defaults_declaration,
        )
    )
    sections.append(_section_disclaimer())

    meta: dict[str, Any] = {
        "is_mock": is_mock,
        "defaults_used": defaults_used,
        "report_subject": report_subject,
        "store_type": store_type,
        "store_label": store_label,
        "site_id": site.id if site is not None else None,
        "site_name": site_name,
        "month": month,
        "version_id": version_obj.version_id if version_obj is not None else None,
        "plan_id": version_obj.plan_id if version_obj is not None else None,
        "version_label": version_obj.label if version_obj is not None else "",
        "risk_preference": profile.risk_preference,
        "experience": profile.experience,
        "involvement": profile.involvement,
        "risk_codes": [r.code for r in risks],
        "high_risk_count": sum(1 for r in risks if r.severity == "high"),
        "profile_rule_warnings": rule_warnings,
        "unconfirmed_fields": unconfirmed,
        "verification_checklist": verification_checklist,
        "has_comparison": comparison_section is not None,
        "decision_gate": decision_gate,
        "reverse_stress": reverse_info,
        "franchise_claim": claim_info,
        "monte_carlo": monte_carlo,
        "cashflow_timeline": cashflow_timeline,
        "channel_summary": channel_summary,
        "field_audit": field_audit_info,
        "lifecycle_cashflow": lifecycle_cashflow,
        "site_ranking": ranking_to_show if isinstance(ranking_to_show, Mapping) else None,
        "actuals_review": actuals_review if isinstance(actuals_review, Mapping) else None,
    }

    report = ReportData(
        title=title,
        subtitle=subtitle,
        generated_at=now_iso(),
        summary=summary,
        key_metrics=key_metrics,
        sections=sections,
        risks=risks,
        verification_checklist=verification_checklist,
        sources=index.sources,
        assumptions=assumptions,
        applied_rules=applied_rules,
        disclaimer=DISCLAIMER,
        markdown="",
        meta=meta,
    )
    report.markdown = render_markdown(report)
    return report
