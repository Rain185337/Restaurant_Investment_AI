"""中文界面展示辅助（纯格式化/标签，不做任何财务计算，也不访问网络）。

所有金额统一 ``¥ + 千分位``；区间/指数/人数等口径复用 ``ria.report.formatting``；
来源标签、mock 徽标、槽位状态等集中在此，供各视图与测试复用。
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from ria.agent.fields import (
    MONEY_FIELDS,
    coerce_number,
    format_value,
    normalize_field_value,
    parse_amount_text,
    slot_label,
)
from ria.contracts import (
    DAY_TYPE_LABELS,
    REACH_MODE_LABELS,
    SEVERITY_LABELS,
    SLOT_FIELDS,
    SOURCE_KIND_LABELS,
    STORE_TYPE_LABELS,
    CalcResult,
    ComparisonResult,
    ComparisonRow,
    CostItem,
    RangeValue,
    ReportData,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    Slot,
    SourceRef,
    snapshot_day_traffic,
)
from ria.report.builder import to_markdown
from ria.report.formatting import findex, fmoney, fmonths, fnum, fpeople, fpct, frange

# ---------------------------------------------------------------------------
# 固定口径文案
# ---------------------------------------------------------------------------

#: mock 数据徽标 / 真实数据徽标（需求指定措辞）。
MOCK_BADGE = "示例数据（mock，非实时）"
LIVE_BADGE = "实时 MCP 数据"

#: 位置指数口径固定文案（出现「指数不是人数」「月均非实时」）。
INDEX_NOTE = "指数不是人数 / 月均非实时：位置指数仅代表相对热度，不能当作人数使用。"

#: 界面/报告免责提示（含「不构成投资建议」）。
DISCLAIMER_BANNER = "本工具与生成报告均不构成投资建议；请在签约前实地核实客流、租金、转让费与加盟条款。"

CALIBRATION_LABELS: dict[str, str] = {
    "reference_store": "参考店校准",
    "category_benchmark": "品类基准 × 相对热度（显式锚点）",
    "peer_relative": "多候选点相对校准（peer_relative，半校准）",
    "district_relative": "同行政区基准校准（district_relative，半校准）",
    "uncalibrated": "未校准（缺少参考店与同口径基准）",
}

VERSION_STATUS_LABELS: dict[str, str] = {
    "draft": "草稿",
    "confirmed": "已确认",
    "applied": "已应用",
}

CONFIRM_ACTION_LABELS: dict[str, str] = {
    "confirm": "确认",
    "edit": "编辑确认",
    "reject": "拒绝",
    "apply": "应用",
}

SEVERITY_LABEL_ALL: dict[str, str] = {**SEVERITY_LABELS, "info": "信息"}

GENDER_LABELS: dict[str, str] = {"male": "男", "female": "女"}

CONSUMPTION_LABELS: dict[str, str] = {
    "high": "高",
    "mid_high": "中高",
    "mid": "中",
    "mid_low": "中低",
    "low": "低",
}

STATS_TYPE_LABELS: dict[str, str] = {"home": "常驻客群", "visit": "到访客群"}

TORNADO_METRIC_LABELS: dict[str, tuple[str, str]] = {
    "monthly_net_profit": ("月净利", "元/月"),
    "payback_months": ("回本周期", "月"),
    "break_even_daily_customers": ("保本日客流", "人/日"),
}


# ---------------------------------------------------------------------------
# 标签 / 徽标
# ---------------------------------------------------------------------------


def mock_badge(is_mock: bool) -> str:
    """数据性质徽标：示例数据（mock）或实时 MCP 数据。"""
    return MOCK_BADGE if is_mock else LIVE_BADGE


def calibration_label(value: Optional[str]) -> str:
    """校准方式中文标签。"""
    return CALIBRATION_LABELS.get(str(value or ""), str(value or "未知校准方式"))


def version_status_label(status: Optional[str]) -> str:
    """方案版本状态中文标签。"""
    return VERSION_STATUS_LABELS.get(str(status or ""), str(status or "未知状态"))


def confirm_action_label(action: Optional[str]) -> str:
    """确认审计动作中文标签。"""
    return CONFIRM_ACTION_LABELS.get(str(action or ""), str(action or "记录"))


def severity_label(severity: Optional[str]) -> str:
    """风险严重级中文标签（info → 信息）。"""
    return SEVERITY_LABEL_ALL.get(str(severity or "").lower(), str(severity or "—"))


def store_type_label(value: Optional[str]) -> str:
    """店型中文标签（空值显示「未指定」）。"""
    if not value:
        return "未指定"
    return STORE_TYPE_LABELS.get(str(value), str(value))


def day_type_label(day_type: str) -> str:
    return DAY_TYPE_LABELS.get(str(day_type), str(day_type))


def reach_mode_label(mode: str) -> str:
    return REACH_MODE_LABELS.get(str(mode), str(mode))


def source_label(source: Optional[SourceRef]) -> str:
    """完整来源标签：类型 + label + mock/月份标注。"""
    if source is None:
        return "未标注来源"
    kind_text = SOURCE_KIND_LABELS.get(source.kind, source.kind or "来源")
    base = (source.label or "").strip()
    text = base if base else kind_text
    if base and base != kind_text and not base.startswith(kind_text):
        text = f"{kind_text}：{base}"
    details: list[str] = []
    if source.is_mock:
        details.append("示例数据（mock，非实时）")
    if source.month:
        details.append(f"月份 {source.month}")
    if details:
        text = f"{text}［{'；'.join(details)}］"
    return text


def source_kind_tag(source: Optional[SourceRef]) -> str:
    """简短来源类型标签（用户输入 / 公开资料 / 位置数据（MCP）/ 行业基准 / 模型假设）。"""
    if source is None:
        return "模型假设"
    kind_text = SOURCE_KIND_LABELS.get(source.kind, source.kind or "模型假设")
    if source.is_mock:
        return f"{kind_text}·示例数据（mock）"
    return kind_text


def source_month_text(source: Optional[SourceRef]) -> str:
    if source is None or not source.month:
        return "—"
    return str(source.month)


def defaults_used_flag(params: Any, calc: Any = None) -> Optional[bool]:
    """读取 ``CostParams.extras["defaults_used"]``（True=成本参数为示例默认值，未核对）。

    优先看 ``params.extras``；未携带时回落 ``calc.params_snapshot["extras"]``（与 T6
    ``ria.report.risks.defaults_used_flag`` 口径一致）。
    """
    extras = getattr(params, "extras", None) if params is not None else None
    if isinstance(extras, Mapping) and "defaults_used" in extras:
        return bool(extras.get("defaults_used"))
    snapshot = getattr(calc, "params_snapshot", None) if calc is not None else None
    if isinstance(snapshot, Mapping):
        snap_extras = snapshot.get("extras")
        if isinstance(snap_extras, Mapping) and "defaults_used" in snap_extras:
            return bool(snap_extras.get("defaults_used"))
    return None


def defaults_badge(params: Any, calc: Any = None) -> str:
    """成本参数来源徽标：示例默认值（未核对）/ 已核对；无标记返回空串。"""
    flag = defaults_used_flag(params, calc)
    if flag is True:
        return "示例默认值（成本参数未核对）"
    if flag is False:
        return "成本参数已核对"
    return ""


# ---------------------------------------------------------------------------
# 槽位展示
# ---------------------------------------------------------------------------


def slot_value_text(field_id: str, value: Any) -> str:
    """槽位值中文展示：金额用 ``format_value`` + ``¥ 千分位``，其余走 format_value。"""
    if value is None:
        return "—"
    text = format_value(field_id, value)
    if field_id in MONEY_FIELDS:
        num = coerce_number(value)
        if num is not None:
            return f"{text}（{fmoney(num, digits=0)}）"
    return text


def ordered_slot_ids(state: Any) -> list[str]:
    """槽位稳定展示顺序：规范槽位优先，其后是追加的自定义槽位。"""
    slots = getattr(state, "slots", {}) or {}
    known = [fid for fid in SLOT_FIELDS if fid in slots]
    extra = [fid for fid in slots if fid not in known]
    return known + extra


def slot_groups(state: Any) -> dict[str, list[Slot]]:
    """按状态把槽位分为已确认 / 待确认 / 缺失三组（已确认含 user_provided）。"""
    groups: dict[str, list[Slot]] = {"confirmed": [], "pending": [], "missing": []}
    slots = getattr(state, "slots", {}) or {}
    for fid in ordered_slot_ids(state):
        slot = slots[fid]
        if slot.value is None or slot.status == "missing":
            groups["missing"].append(slot)
        elif slot.status == "ai_inferred_unconfirmed":
            groups["pending"].append(slot)
        else:
            groups["confirmed"].append(slot)
    return groups


def parse_slot_edit_value(field_id: str, raw: Any) -> Any:
    """把界面编辑框里的原始文本解析为该槽位的规范值（中文报错）。"""
    label = slot_label(field_id)
    if raw is None or str(raw).strip() == "":
        raise RiaValidationError(f"「{label}」不能为空：请输入新的取值后再点「编辑后确认」")
    text = str(raw).strip()
    if field_id in MONEY_FIELDS or field_id == "area_sqm":
        num = coerce_number(text)
        if num is None:
            num = parse_amount_text(text)
        if num is None:
            raise RiaValidationError(
                f"「{label}」的输入无法识别：{raw!r}（请输入数字，如 300000 或 30 万）"
            )
        return normalize_field_value(field_id, num)
    return normalize_field_value(field_id, text)


# ---------------------------------------------------------------------------
# 数值 / 区间展示
# ---------------------------------------------------------------------------


def range_kind(rv: Optional[RangeValue]) -> str:
    """按 RangeValue.unit 推断展示口径（money / people / months / number）。"""
    if rv is None:
        return "number"
    unit = (rv.unit or "").strip()
    if unit in ("元/月", "元"):
        return "money"
    if unit == "人/日":
        return "people"
    if unit == "月":
        return "months"
    if unit in ("%",):
        return "ratio"
    return "number"


def range_text(rv: Optional[RangeValue], kind: Optional[str] = None) -> str:
    """区间文本（低 ~ 高（中位 中））；None 显示「—」。"""
    if rv is None:
        return "—"
    return frange(rv, kind or range_kind(rv))


def range_with_source(rv: Optional[RangeValue], kind: Optional[str] = None) -> str:
    """区间文本 + 来源类型标签。"""
    if rv is None:
        return "—"
    return f"{range_text(rv, kind)}（来源：{source_kind_tag(rv.source)}）"


def fmt_money(value: Optional[float]) -> str:
    return fmoney(value)


def fmt_number(value: Optional[float], digits: int = 1) -> str:
    return fnum(value, digits)


def fmt_people(value: Optional[float]) -> str:
    return fpeople(value)


def fmt_months(value: Optional[float]) -> str:
    return fmonths(value)


def fmt_percent(value: Optional[float]) -> str:
    return fpct(value)


def fmt_index(value: Optional[float]) -> str:
    return findex(value)


# ---------------------------------------------------------------------------
# 客群分布 / 客流
# ---------------------------------------------------------------------------


def age_distribution(snapshot: SiteSnapshot, *, visitor: bool = False) -> dict[str, Any]:
    """年龄分布：优先指定客群（常驻/到访），缺失时回落另一侧。"""
    primary = snapshot.visitor_profile if visitor else snapshot.demographics
    secondary = snapshot.demographics if visitor else snapshot.visitor_profile
    for container in (primary, secondary):
        dist = (container or {}).get("age_distribution")
        if isinstance(dist, Mapping) and dist:
            return dict(dist)
    return {}


def gender_distribution(snapshot: SiteSnapshot, *, visitor: bool = False) -> dict[str, Any]:
    primary = snapshot.visitor_profile if visitor else snapshot.demographics
    secondary = snapshot.demographics if visitor else snapshot.visitor_profile
    for container in (primary, secondary):
        dist = (container or {}).get("gender_distribution")
        if isinstance(dist, Mapping) and dist:
            return dict(dist)
    return {}


def distribution_items(
    dist: Any, label_map: Optional[Mapping[str, str]] = None
) -> list[tuple[str, float]]:
    """把分布字典转成 [(中文档位, 数值)]，过滤非数值项。"""
    out: list[tuple[str, float]] = []
    if not isinstance(dist, Mapping):
        return out
    for key, value in dist.items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        name = (label_map or {}).get(str(key), str(key))
        out.append((name, number))
    return out


def distribution_rows(
    dist: Any, label_map: Optional[Mapping[str, str]] = None
) -> list[tuple[str, str]]:
    """分布 → [(中文档位, 占比文本)]（占比按 0~1 小数显示为百分比）。"""
    return [(name, fpct(value)) for name, value in distribution_items(dist, label_map)]


def dining_bucket_label(key: Any) -> str:
    """餐饮消费水平桶键（如 ``0-49``）→ 中文展示。"""
    text = str(key).strip()
    if re.fullmatch(r"\d+\s*-\s*\d*", text):
        return f"{text} 元/人"
    return text


def dining_consumption_items(snapshot: SiteSnapshot) -> list[tuple[str, float]]:
    """餐饮消费水平分布（常驻优先，回落到访）。"""
    for container in (snapshot.demographics, snapshot.visitor_profile):
        dist = (container or {}).get("dining_consumption_level")
        if isinstance(dist, Mapping) and dist:
            items = distribution_items(dist)
            return [(dining_bucket_label(name), value) for name, value in items]
    return []


def dining_preference_items(snapshot: SiteSnapshot) -> list[tuple[str, float]]:
    for container in (snapshot.demographics, snapshot.visitor_profile):
        dist = (container or {}).get("dining_preference")
        if isinstance(dist, Mapping) and dist:
            return distribution_items(dist)
    return []


def tgi_items(snapshot: SiteSnapshot) -> list[tuple[str, float]]:
    for container in (snapshot.demographics, snapshot.visitor_profile):
        dist = (container or {}).get("tgi")
        if isinstance(dist, Mapping) and dist:
            return distribution_items(dist)
    return []


def daily_traffic_rows(snapshot: SiteSnapshot) -> list[tuple[str, str]]:
    """日型客流（工作日/周末/节假日）→ [(日型中文, 指数文本)]。"""
    rows: list[tuple[str, str]] = []
    raw = snapshot.daily_traffic or {}
    for day_type in ("workday", "weekend", "holiday"):
        value = snapshot_day_traffic(snapshot, day_type)
        if value is None and day_type not in raw:
            continue
        rows.append((day_type_label(day_type), findex(value)))
    return rows


def hourly_traffic_items(snapshot: SiteSnapshot) -> list[tuple[int, float]]:
    """小时客流 → [(小时整数, 指数)]，按小时升序。"""
    out: list[tuple[int, float]] = []
    for key, value in (snapshot.hourly_traffic or {}).items():
        try:
            hour = int(str(key))
            number = float(value)
        except (TypeError, ValueError):
            continue
        out.append((hour, number))
    out.sort(key=lambda item: item[0])
    return out


def reach_rows(snapshot: SiteSnapshot) -> list[tuple[str, list[tuple[str, str]]]]:
    """可达圈：[(方式中文, [(分钟/面积文本)])]。"""
    reach = snapshot.reach or {}
    rows: list[tuple[str, list[tuple[str, str]]]] = []
    for mode in ("walk", "bike", "drive"):
        block = reach.get(mode)
        if not isinstance(block, Mapping):
            continue
        entries: list[tuple[str, str]] = []
        for key, value in block.items():
            if str(key).lower() in ("area_km2", "minutes"):
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            entries.append((f"{key} 分钟", f"{number:,.2f} km²"))
        if entries:
            rows.append((reach_mode_label(mode), entries))
    return rows


# ---------------------------------------------------------------------------
# 表格 / 对比
# ---------------------------------------------------------------------------


def markdown_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """生成 Markdown 表格（自动转义竖线与换行）。"""

    def cell(value: Any) -> str:
        text = "—" if value is None or value == "" else str(value)
        return text.replace("|", "\\|").replace("\n", " ")

    head = "| " + " | ".join(cell(h) for h in headers) + " |"
    sep = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return "\n".join([head, sep, *body])


def comparison_value_text(row: ComparisonRow, value: Any) -> str:
    """ComparisonRow 的单元格渲染：区间 / 金额 / 月数 / 文本列表 / 空值。"""
    if isinstance(value, RangeValue):
        return range_text(value)
    if value is None:
        if row.key == "payback_months":
            return "不可回本 / 无数据"
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        unit = (row.unit or "").strip()
        if unit == "元":
            return fmoney(float(value))
        if unit == "元/月":
            return fmoney(float(value))
        if unit == "月":
            return fmonths(float(value))
        if unit == "人/日":
            return fpeople(float(value))
        return fnum(float(value), 2)
    if isinstance(value, (list, tuple)):
        items = [str(v) for v in value if str(v).strip()]
        return "；".join(items) if items else "—"
    return str(value)


def comparison_delta_text(row: ComparisonRow, delta: Optional[float], index: int) -> str:
    """与基准差值文本（基线列显示「基准」）。"""
    if index == 0 and (delta == 0.0 or delta is None):
        return "基准"
    if delta is None:
        return "—"
    value = float(delta)
    sign = "+" if value > 0 else ("-" if value < 0 else "")
    abs_value = abs(value)
    unit = (row.unit or "").strip()
    if unit in ("元", "元/月"):
        return f"{sign}{fmoney(abs_value)}"
    if unit == "月":
        return f"{sign}{abs_value:,.1f} 个月"
    if unit == "人/日":
        return f"{sign}{abs_value:,.1f} 人/日"
    return f"{sign}{abs_value:,.2f}"


def comparison_table(result: ComparisonResult) -> tuple[list[str], list[list[str]]]:
    """把 ComparisonResult 渲染成并排表（表头 + 行）。

    - 列 = 方案/版本（基准列加「（基准）」标记）；
    - 行 = 指标（RangeValue 渲染为区间）+ 每个数值指标的「较基准差值」行。
    """
    headers = ["指标"]
    for col in result.columns:
        name = col.label or (f"v{col.version_no}" if col.version_no else col.version_id)
        if col.plan_name:
            name = f"{col.plan_name} · {name}"
        if col.is_baseline or (
            result.baseline_index < len(result.columns)
            and col.id == result.columns[result.baseline_index].id
        ):
            name = f"{name}（基准）"
        headers.append(name)

    rows: list[list[str]] = []
    for row in result.rows:
        label = row.label or row.key
        if row.unit:
            label = f"{label}（{row.unit}）"
        values = [
            comparison_value_text(row, row.values[i] if i < len(row.values) else None)
            for i in range(len(result.columns))
        ]
        rows.append([label, *values])
        if row.delta_vs_baseline and row.kind != "list":
            deltas = [
                comparison_delta_text(
                    row,
                    row.delta_vs_baseline[i] if i < len(row.delta_vs_baseline) else None,
                    i,
                )
                for i in range(len(result.columns))
            ]
            rows.append([f"{row.label or row.key}·较基准差值", *deltas])
    return headers, rows


def key_metrics_rows(report: ReportData) -> list[list[str]]:
    """报告关键指标 → 表格行。"""
    rows: list[list[str]] = []
    for item in report.key_metrics or []:
        if not isinstance(item, Mapping):
            continue
        unit = str(item.get("unit") or "")
        value = str(item.get("value") or "—")
        rows.append(
            [
                str(item.get("label") or "—"),
                value,
                unit or "—",
                str(item.get("source") or "—"),
            ]
        )
    return rows


# ---------------------------------------------------------------------------
# 成本明细 / 情景 / 敏感性 / 规则
# ---------------------------------------------------------------------------


def cost_item_rows(items: Sequence[CostItem]) -> list[list[str]]:
    """成本明细行：项目 / 金额 / 说明 / 来源。"""
    rows: list[list[str]] = []
    for item in items:
        rows.append(
            [
                item.label or item.key,
                fmoney(item.amount),
                item.note or "—",
                source_label(item.source),
            ]
        )
    return rows


def scenario_table(calc: CalcResult) -> tuple[list[str], list[list[str]]]:
    """三情景表（乐观/中性/悲观）。"""
    headers = [
        "情景",
        "日客流（人/日）",
        "月营收",
        "月总成本",
        "月净利",
        "静态回本",
        "累计回本",
        "保本日客流",
        "说明",
    ]
    rows: list[list[str]] = []
    labels = {"optimistic": "乐观", "neutral": "中性", "pessimistic": "悲观"}
    for key in ("optimistic", "neutral", "pessimistic"):
        scenario = calc.get_scenario(key)
        if scenario is None:
            continue
        rows.append(
            [
                scenario.label or labels.get(key, key),
                fpeople(scenario.daily_customers),
                fmoney(scenario.monthly_revenue),
                fmoney(scenario.monthly_total_cost),
                fmoney(scenario.monthly_net_profit),
                fmonths(scenario.payback_months),
                fmonths(scenario.cumulative_payback_month),
                fpeople(scenario.break_even_daily_customers),
                scenario.note or "—",
            ]
        )
    return headers, rows


def sensitivity_factor_value(factor: str, value: float) -> str:
    """敏感性因子取值的单位化展示。"""
    factor = str(factor or "")
    if factor == "daily_customers":
        return fpeople(value)
    if factor == "average_order_value":
        return fmoney(value)
    if factor == "monthly_rent":
        return fmoney(value)
    if factor == "material_cost_ratio":
        return fpct(value)
    if factor == "initial_investment":
        return fmoney(value)
    return fnum(value, 2)


def sensitivity_table(calc: CalcResult) -> tuple[list[str], list[list[str]]]:
    """单因素敏感性表。"""
    headers = [
        "因子",
        "取值",
        "月营收",
        "月净利",
        "静态回本",
        "保本日客流",
        "基准档",
        "说明",
    ]
    rows: list[list[str]] = []
    for point in calc.sensitivity or []:
        rows.append(
            [
                point.factor_label or point.factor,
                sensitivity_factor_value(point.factor, point.value),
                fmoney(point.monthly_revenue),
                fmoney(point.monthly_net_profit),
                fmonths(point.payback_months),
                fpeople(point.break_even_daily_customers),
                "是" if point.is_base else "",
                point.note or "—",
            ]
        )
    return headers, rows


def tornado_metric_title(metric: str) -> str:
    name, unit = TORNADO_METRIC_LABELS.get(metric, (metric or "目标指标", ""))
    return f"{name}（{unit}）" if unit else name


def tornado_target_text(value: Optional[float], metric: str) -> str:
    if value is None:
        return "不可回本 / 无数据"
    if metric == "payback_months":
        return fmonths(value)
    if metric == "break_even_daily_customers":
        return fpeople(value)
    return fmoney(value)


def tornado_table(calc: CalcResult) -> tuple[list[str], list[list[str]]]:
    """龙卷风数据表：因素 / 目标指标 / 低档 / 基准 / 高档目标值 / 摆幅 / 说明。"""
    headers = [
        "因素",
        "目标指标",
        "低档取值",
        "高档取值",
        "低档目标",
        "基准目标",
        "高档目标",
        "摆幅",
        "说明",
    ]
    rows: list[list[str]] = []
    for item in calc.tornado or []:
        metric = item.target_metric or "monthly_net_profit"
        factor = item.factor or ""
        if factor in ("daily_customers", "average_order_value", "monthly_rent", "material_cost_ratio", "initial_investment"):
            low_value = sensitivity_factor_value(factor, item.low_value)
            high_value = sensitivity_factor_value(factor, item.high_value)
        else:
            low_value = fnum(item.low_value, 2)
            high_value = fnum(item.high_value, 2)
        swing_text = (
            tornado_target_text(abs(item.swing), metric)
            if item.swing is not None
            else "—"
        )
        rows.append(
            [
                item.factor_label or factor,
                tornado_metric_title(metric),
                low_value,
                high_value,
                tornado_target_text(item.low_target, metric),
                tornado_target_text(item.base_target, metric),
                tornado_target_text(item.high_target, metric),
                swing_text,
                item.note or "—",
            ]
        )
    return headers, rows


def applied_rule_rows(rules: Sequence[Any]) -> list[list[str]]:
    """画像规则（AppliedRule）表格行。"""
    from ria.contracts import COST_PARAM_LABELS

    rows: list[list[str]] = []
    for rule in rules:
        field = getattr(rule, "field", "") or ""
        field_label = COST_PARAM_LABELS.get(field, SLOT_FIELDS.get(field, field))
        full_label = getattr(rule, "label", "") or getattr(rule, "rule", "")
        rows.append(
            [
                getattr(rule, "rule", "") or "—",
                full_label,
                field_label or "—",
                _fmt_rule_value(getattr(rule, "before", None)),
                _fmt_rule_value(getattr(rule, "after", None)),
                getattr(rule, "reason", "") or "—",
                severity_label(getattr(rule, "severity", "")),
                source_label(getattr(rule, "source", None)),
            ]
        )
    return rows


def _fmt_rule_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return f"{float(value):,.2f}".rstrip("0").rstrip(".")
    return str(value)


# ---------------------------------------------------------------------------
# 报告下载 / 文件名
# ---------------------------------------------------------------------------


def sanitize_filename_part(text: Any, default: str = "未命名点位") -> str:
    """清理文件名片段（去掉路径分隔符与空白）。"""
    raw = str(text or "").strip()
    raw = re.sub(r'[\\/:*?"<>|\s]+', "_", raw)
    raw = raw.strip("._")
    return raw[:40] or default


def report_download_payload(
    report: ReportData,
    site_name: Optional[str] = None,
    date_str: Optional[str] = None,
) -> tuple[str, str]:
    """返回 (中文文件名, Markdown 内容)。文件名：开店投资分析报告_{站点名}_{日期}.md。"""
    markdown = to_markdown(report)
    meta = report.meta or {}
    site = site_name or str(meta.get("site_name") or "") or "未命名点位"
    if date_str is None:
        match = re.match(r"(\d{4}-\d{2}-\d{2})", report.generated_at or "")
        date_str = match.group(1) if match else date.today().isoformat()
    filename = f"开店投资分析报告_{sanitize_filename_part(site)}_{date_str}.md"
    return filename, markdown


# ---------------------------------------------------------------------------
# 候选点位展示
# ---------------------------------------------------------------------------


def candidate_label(site: SiteSpec) -> str:
    """候选点位下拉展示文案（含店型、城市商圈与 mock 标记）。"""
    parts = [site.name or site.id]
    type_text = store_type_label(site.type)
    loc = "".join(p for p in (site.city or "", site.business_district or "") if p)
    tail = " · ".join(p for p in (type_text, loc) if p)
    if tail:
        parts.append(tail)
    if site.is_mock:
        parts.append("示例点位")
    return f"{parts[0]}（{' ｜ '.join(parts[1:])}）" if len(parts) > 1 else parts[0]


def site_summary_rows(site: Optional[SiteSpec]) -> list[tuple[str, str]]:
    """点位信息表：[(字段, 值)]。"""
    if site is None:
        return []
    lon_lat = site.lon_lat
    rows: list[tuple[str, str]] = [
        ("点位名称", site.name or site.id),
        ("点位编号", site.id),
        ("店型", store_type_label(site.type)),
        ("地址", site.address or "—"),
        ("城市 / 商圈", " / ".join(p for p in (site.city or "", site.business_district or "") if p) or "—"),
        ("经纬度", f"{lon_lat[0]:.4f}, {lon_lat[1]:.4f}" if lon_lat else "—"),
        ("统计半径（米）", f"{site.radius_m:,.0f}" if site.radius_m else "—"),
        ("统计月份", site.month or "—"),
        ("数据性质", mock_badge(site.is_mock)),
    ]
    return rows


__all__ = [
    "MOCK_BADGE",
    "LIVE_BADGE",
    "INDEX_NOTE",
    "DISCLAIMER_BANNER",
    "CALIBRATION_LABELS",
    "VERSION_STATUS_LABELS",
    "CONFIRM_ACTION_LABELS",
    "SEVERITY_LABEL_ALL",
    "GENDER_LABELS",
    "CONSUMPTION_LABELS",
    "STATS_TYPE_LABELS",
    "TORNADO_METRIC_LABELS",
    "mock_badge",
    "calibration_label",
    "version_status_label",
    "confirm_action_label",
    "severity_label",
    "store_type_label",
    "day_type_label",
    "reach_mode_label",
    "source_label",
    "source_kind_tag",
    "source_month_text",
    "defaults_used_flag",
    "defaults_badge",
    "slot_value_text",
    "ordered_slot_ids",
    "slot_groups",
    "parse_slot_edit_value",
    "range_kind",
    "range_text",
    "range_with_source",
    "fmt_money",
    "fmt_number",
    "fmt_people",
    "fmt_months",
    "fmt_percent",
    "fmt_index",
    "age_distribution",
    "gender_distribution",
    "distribution_items",
    "distribution_rows",
    "dining_bucket_label",
    "dining_consumption_items",
    "dining_preference_items",
    "tgi_items",
    "daily_traffic_rows",
    "hourly_traffic_items",
    "reach_rows",
    "markdown_table",
    "comparison_value_text",
    "comparison_delta_text",
    "comparison_table",
    "key_metrics_rows",
    "cost_item_rows",
    "scenario_table",
    "sensitivity_factor_value",
    "sensitivity_table",
    "tornado_metric_title",
    "tornado_target_text",
    "tornado_table",
    "applied_rule_rows",
    "sanitize_filename_part",
    "report_download_payload",
    "candidate_label",
    "site_summary_rows",
]
