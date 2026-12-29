"""多方案 / 多版本对比（T5 → T6/T7）。

本模块只读取版本里已保存的快照（``calc`` / ``revenue`` / ``snapshot`` / ``site``），
**不重算任何财务公式**：指标一律取自 ``CalcResult``，营收/净利区间取自
``CalcResult.*_range`` 或 ``RevenueEstimate.monthly_revenue``，缺失时退化为单值区间。

行定义（``rows`` 顺序即展示顺序，``values`` 与 ``columns`` 对齐）：

======================  ========  ==================================================================
key                     kind      取值
======================  ========  ==================================================================
initial_investment      number    初始投入（元）
monthly_revenue_range   range     月营收区间（RangeValue，元/月）
monthly_net_profit_range range    月净利区间（RangeValue，元/月）
payback_months          number/range  回本周期：有区间用 RangeValue，否则单值；不可回本为 None
break_even_daily_customers number  保本日客流（人/日）
key_risks               list      关键风险（中文短句列表）
======================  ========  ==================================================================

``delta_vs_baseline``：数值行与 ``columns`` 等长（基线列为 0.0；区间行取「中值 base」之差；
任一侧为 None 则为 None）；``key_risks`` 为非数值行，按 T0 样例夹具约定为 ``[]``。
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

from ria.contracts import (
    ComparisonColumn,
    ComparisonResult,
    ComparisonRow,
    PlanVersion,
    RangeValue,
    RiaValidationError,
    now_iso,
)

__all__ = ["build_comparison", "DISCLAIMER", "RISK_ITEM_LIMIT"]

#: 对比结果末尾固定提示。
DISCLAIMER = "对比结果基于已保存的版本快照，不构成投资建议。"
#: 每列关键风险短句的上限。
RISK_ITEM_LIMIT = 6

#: (row key, 增量为正时的措辞, 增量为负时的措辞, 小数位, 单位, 缺失时措辞)
_METRIC_PHRASES: tuple[tuple[str, str, str, int, str, str], ...] = (
    ("initial_investment", "高", "低", 0, "元", "缺少初始投入数据"),
    ("monthly_revenue_range", "高", "低", 0, "元/月", "缺少月营收数据"),
    ("monthly_net_profit_range", "高", "低", 0, "元/月", "缺少月净利数据"),
    ("payback_months", "慢", "快", 1, "个月", "回本周期不可回本或无数据"),
    ("break_even_daily_customers", "高", "低", 1, "人/日", "缺少保本日客流数据"),
)

Entry = tuple[PlanVersion, str]  # (版本, 方案名)


# ---------------------------------------------------------------------------
# 取值辅助
# ---------------------------------------------------------------------------


def _scalar(value: Any) -> Optional[float]:
    """把行内取值折算成可比较的标量：RangeValue 取中值 base，数字取本身。"""
    if isinstance(value, RangeValue):
        return float(value.base)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _degenerate_range(value: float, unit: str, label: str) -> RangeValue:
    """缺少区间数据时，用单值构造退化区间，并在 note 中说明。"""
    return RangeValue(
        value,
        value,
        value,
        unit,
        note=f"缺少{label}数据，按单值 {value:,.0f} {unit} 展示",
    )


def _deltas(values: Sequence[Any], baseline_index: int) -> list[Optional[float]]:
    """与基准列对齐的差值列表（基线列为 0.0，缺失为 None）。"""
    base = _scalar(values[baseline_index])
    out: list[Optional[float]] = []
    for i, value in enumerate(values):
        current = _scalar(value)
        if i == baseline_index:
            out.append(0.0 if current is not None else None)
        elif current is None or base is None:
            out.append(None)
        else:
            out.append(current - base)
    return out


def _monthly_revenue_range(version: PlanVersion) -> tuple[Optional[RangeValue], bool]:
    """月营收区间：CalcResult.monthly_revenue_range → RevenueEstimate.monthly_revenue → 单值退化。"""
    calc = version.calc
    if calc is not None and calc.monthly_revenue_range is not None:
        return calc.monthly_revenue_range, False
    if version.revenue is not None and version.revenue.monthly_revenue is not None:
        return version.revenue.monthly_revenue, False
    if calc is not None:
        return _degenerate_range(calc.monthly_revenue, "元/月", "月营收区间"), True
    return None, False


def _monthly_net_profit_range(version: PlanVersion) -> tuple[Optional[RangeValue], bool]:
    """月净利区间：CalcResult.monthly_net_profit_range → 单值退化（无则 None）。"""
    calc = version.calc
    if calc is None:
        return None, False
    if calc.monthly_net_profit_range is not None:
        return calc.monthly_net_profit_range, False
    return _degenerate_range(calc.monthly_net_profit, "元/月", "月净利区间"), True


def _payback_value(version: PlanVersion) -> Any:
    """回本周期：有区间用 RangeValue，否则单值；不可回本返回 None。"""
    calc = version.calc
    if calc is None:
        return None
    if calc.payback_months_range is not None:
        return calc.payback_months_range
    if calc.payback_months is not None:
        return float(calc.payback_months)
    return None


def _break_even_daily_customers(version: PlanVersion) -> Optional[float]:
    calc = version.calc
    if calc is None or calc.break_even_daily_customers is None:
        return None
    return float(calc.break_even_daily_customers)


def _is_mock(version: PlanVersion) -> bool:
    if version.snapshot is not None and version.snapshot.is_mock:
        return True
    if version.site is not None and version.site.is_mock:
        return True
    return False


def _key_risks(version: PlanVersion) -> list[str]:
    """从版本快照中提炼中文风险短句（不引入新的财务口径）。"""
    risks: list[str] = []
    if _is_mock(version):
        risks.append("位置数据为示例数据（mock），非真实 MCP 数据")

    revenue = version.revenue
    if revenue is not None and revenue.calibration == "uncalibrated":
        risks.append("营收预估未校准（uncalibrated），区间可信度有限")

    calc = version.calc
    if calc is None:
        risks.append("缺少测算结果快照（calc）")
    else:
        if calc.payback_months is None:
            note = calc.payback_note.strip() or "月净利不足以回收初始投入"
            risks.append(f"不可回本：{note}")
        if calc.budget_status == "over":
            exceeded = calc.budget_exceeded or 0.0
            risks.append(f"预算超支 {exceeded:,.0f} 元")
        pessimistic = calc.get_scenario("pessimistic")
        if pessimistic is not None and pessimistic.monthly_net_profit < 0:
            risks.append(
                f"悲观情景月净利为负（{pessimistic.monthly_net_profit:,.0f} 元/月）"
            )
        risks.extend(str(w).strip() for w in calc.warnings if str(w).strip())

    if revenue is not None:
        risks.extend(str(w).strip() for w in revenue.warnings if str(w).strip())

    if version.status == "draft":
        risks.append("版本尚未确认（draft）")

    seen: set[str] = set()
    unique: list[str] = []
    for item in risks:
        if item and item not in seen:
            seen.add(item)
            unique.append(item)
    return unique[:RISK_ITEM_LIMIT]


def _make_column(version: PlanVersion, plan_name: str, is_baseline: bool) -> ComparisonColumn:
    label = f"{plan_name} · {version.display_name}" if plan_name else version.display_name
    return ComparisonColumn(
        id=version.version_id,
        label=label,
        plan_id=version.plan_id,
        version_id=version.version_id,
        plan_name=plan_name,
        version_no=version.version_no,
        created_at=version.created_at,
        is_baseline=is_baseline,
        meta={
            "status": version.status,
            "parent_version_id": version.parent_version_id,
            "version_label": version.label,
            "site_name": version.site.name if version.site is not None else "",
        },
    )


def _format_amount(value: float, digits: int) -> str:
    return f"{abs(value):,.{digits}f}"


# ---------------------------------------------------------------------------
# 对比主体
# ---------------------------------------------------------------------------


def build_comparison(
    entries: Sequence[Entry], *, baseline_version_id: Optional[str] = None
) -> ComparisonResult:
    """由若干个 (PlanVersion, 方案名) 构建 :class:`ComparisonResult`。"""
    items = list(entries or [])
    if not items:
        raise RiaValidationError("对比至少需要一个方案/版本")

    version_ids = [version.version_id for version, _ in items]
    duplicated = sorted({vid for vid in version_ids if version_ids.count(vid) > 1})
    if duplicated:
        raise RiaValidationError("对比列表中存在重复的版本：" + "、".join(duplicated))

    if baseline_version_id is None:
        baseline_index = 0
    elif baseline_version_id in version_ids:
        baseline_index = version_ids.index(baseline_version_id)
    else:
        raise RiaValidationError(f"基准版本不在对比列表中：{baseline_version_id}")

    columns = [
        _make_column(version, plan_name, i == baseline_index)
        for i, (version, plan_name) in enumerate(items)
    ]
    versions = [version for version, _ in items]

    warnings: list[str] = []
    highlights: list[str] = []
    rows: list[ComparisonRow] = []

    # ---- 初始投入 ----
    initial_values: list[Any] = [
        float(version.calc.total_initial_investment) if version.calc is not None else None
        for version in versions
    ]
    rows.append(
        ComparisonRow(
            key="initial_investment",
            label="初始投入",
            values=initial_values,
            unit="元",
            delta_vs_baseline=_deltas(initial_values, baseline_index),
            kind="number",
        )
    )

    # ---- 月营收区间 ----
    revenue_pairs = [_monthly_revenue_range(version) for version in versions]
    revenue_values = [value for value, _ in revenue_pairs]
    revenue_fallback = [
        columns[i].label for i, (_, synthesized) in enumerate(revenue_pairs) if synthesized
    ]
    rows.append(
        ComparisonRow(
            key="monthly_revenue_range",
            label="月营收区间",
            values=revenue_values,
            unit="元/月",
            delta_vs_baseline=_deltas(revenue_values, baseline_index),
            kind="range",
            note="差值按区间中值（base）计算",
        )
    )

    # ---- 月净利区间 ----
    profit_pairs = [_monthly_net_profit_range(version) for version in versions]
    profit_values = [value for value, _ in profit_pairs]
    profit_fallback = [
        columns[i].label for i, (_, synthesized) in enumerate(profit_pairs) if synthesized
    ]
    rows.append(
        ComparisonRow(
            key="monthly_net_profit_range",
            label="月净利区间",
            values=profit_values,
            unit="元/月",
            delta_vs_baseline=_deltas(profit_values, baseline_index),
            kind="range",
            note="差值按区间中值（base）计算",
        )
    )

    # ---- 回本周期 ----
    payback_values: list[Any] = [_payback_value(version) for version in versions]
    payback_kind = "range" if any(isinstance(v, RangeValue) for v in payback_values) else "number"
    payback_missing = [
        columns[i].label for i, value in enumerate(payback_values) if value is None
    ]
    payback_note = (
        "以下版本不可回本或无回本数据（回本周期为 None）：" + "、".join(payback_missing)
        if payback_missing
        else ""
    )
    rows.append(
        ComparisonRow(
            key="payback_months",
            label="回本周期",
            values=payback_values,
            unit="月",
            delta_vs_baseline=_deltas(payback_values, baseline_index),
            kind=payback_kind,
            note=payback_note,
        )
    )

    # ---- 保本日客流 ----
    break_even_values: list[Any] = [
        _break_even_daily_customers(version) for version in versions
    ]
    rows.append(
        ComparisonRow(
            key="break_even_daily_customers",
            label="保本日客流",
            values=break_even_values,
            unit="人/日",
            delta_vs_baseline=_deltas(break_even_values, baseline_index),
            kind="number",
        )
    )

    # ---- 关键风险 ----
    rows.append(
        ComparisonRow(
            key="key_risks",
            label="关键风险",
            values=[_key_risks(version) for version in versions],
            unit="",
            delta_vs_baseline=[],
            kind="list",
            note="非数值行不计算与基准的差值",
        )
    )

    rows_by_key = {row.key: row for row in rows}

    # ---- 差异小结 ----
    baseline_label = columns[baseline_index].label
    highlights.append(
        f"本次对比共 {len(columns)} 个方案/版本，基准列为「{baseline_label}」。"
    )
    for i, column in enumerate(columns):
        if i == baseline_index:
            continue
        phrases: list[str] = []
        for key, up_word, down_word, digits, unit, missing_word in _METRIC_PHRASES:
            row = rows_by_key[key]
            mine = _scalar(row.values[i])
            base = _scalar(row.values[baseline_index])
            if mine is None and base is None:
                phrases.append(missing_word + "（两列均无数据）")
                continue
            if mine is None:
                phrases.append(f"{row.label}：该列{missing_word}")
                continue
            if base is None:
                phrases.append(f"{row.label}：基准列{missing_word}")
                continue
            diff = mine - base
            if abs(diff) < 1e-9:
                phrases.append(f"{row.label}持平")
            else:
                word = up_word if diff > 0 else down_word
                phrases.append(f"{row.label}{word} {_format_amount(diff, digits)} {unit}")
        highlights.append(
            f"与基准「{baseline_label}」相比，{column.label}：" + "；".join(phrases) + "。"
        )

    # ---- 警告 ----
    mock_labels = [columns[i].label for i, v in enumerate(versions) if _is_mock(v)]
    if mock_labels:
        warnings.append(
            "以下版本的位置数据为示例数据（mock），结果仅用于演示："
            + "、".join(mock_labels)
        )
    uncalibrated = [
        columns[i].label
        for i, v in enumerate(versions)
        if v.revenue is not None and v.revenue.calibration == "uncalibrated"
    ]
    if uncalibrated:
        warnings.append(
            "以下版本的营收预估未校准（uncalibrated），区间可信度有限：" + "、".join(uncalibrated)
        )
    draft_labels = [columns[i].label for i, v in enumerate(versions) if v.status == "draft"]
    if draft_labels:
        warnings.append(
            "以下版本尚未确认（draft），结果可能随参数调整变化：" + "、".join(draft_labels)
        )
    no_payback = [
        columns[i].label
        for i, v in enumerate(versions)
        if v.calc is not None and _payback_value(v) is None
    ]
    if no_payback:
        warnings.append(
            "以下版本不可回本（月净利不足以回收初始投入）：" + "、".join(no_payback)
        )
    no_calc = [columns[i].label for i, v in enumerate(versions) if v.calc is None]
    if no_calc:
        warnings.append(
            "以下版本缺少测算结果快照（calc），相关指标为空：" + "、".join(no_calc)
        )
    fallback_labels = list(dict.fromkeys([*revenue_fallback, *profit_fallback]))
    if fallback_labels:
        warnings.append(
            "以下版本缺少营收/净利区间数据，已按单值区间展示：" + "、".join(fallback_labels)
        )
    warnings.append(DISCLAIMER)

    return ComparisonResult(
        columns=columns,
        rows=rows,
        baseline_index=baseline_index,
        highlights=highlights,
        warnings=warnings,
        generated_at=now_iso(),
    )
