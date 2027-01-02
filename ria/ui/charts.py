"""Plotly 中文图表（只做可视化，不做任何财务计算）。"""
from __future__ import annotations

from typing import Any, Optional, Sequence

import plotly.graph_objects as go

from ria.contracts import TornadoItem, snapshot_day_traffic
from ria.ui.display import (
    TORNADO_METRIC_LABELS,
    day_type_label,
    hourly_traffic_items,
    tornado_metric_title,
    tornado_target_text,
)

#: 统一配色（中文界面不依赖默认英文图例）
_COLOR_BLUE = "#2F6FED"
_COLOR_ORANGE = "#F58518"
_COLOR_GREEN = "#2E9E5B"
_COLOR_RED = "#D64545"


def _layout(
    fig: go.Figure,
    *,
    title: str = "",
    x_title: str = "",
    y_title: str = "",
    height: int = 320,
) -> go.Figure:
    fig.update_layout(
        title=title or None,
        template="plotly_white",
        height=height,
        margin=dict(l=10, r=20, t=48 if title else 24, b=10),
        xaxis_title=x_title,
        yaxis_title=y_title,
        legend_title_text="",
        font=dict(size=13),
    )
    return fig


def hourly_traffic_figure(snapshot: Any) -> Optional[go.Figure]:
    """小时客流指数柱状图（中文轴标签，指数非人数）。"""
    items = hourly_traffic_items(snapshot)
    if not items:
        return None
    hours = [f"{hour} 时" for hour, _ in items]
    values = [value for _, value in items]
    fig = go.Figure(
        go.Bar(
            x=hours,
            y=values,
            marker_color=_COLOR_BLUE,
            hovertemplate="%{x}<br>客流指数 %{y:,.0f}<extra></extra>",
        )
    )
    return _layout(
        fig,
        title="小时客流指数（月均小时级，非人数）",
        x_title="小时（时）",
        y_title="客流指数（相对指数）",
    )


def daily_traffic_figure(snapshot: Any) -> Optional[go.Figure]:
    """日型客流指数柱状图（工作日 / 周末 / 节假日）。"""
    labels: list[str] = []
    values: list[float] = []
    for day_type in ("workday", "weekend", "holiday"):
        value = snapshot_day_traffic(snapshot, day_type)
        if value is None:
            continue
        labels.append(day_type_label(day_type))
        values.append(float(value))
    if not values:
        return None
    fig = go.Figure(
        go.Bar(
            x=labels,
            y=values,
            marker_color=_COLOR_GREEN,
            hovertemplate="%{x}<br>月均天级客流指数 %{y:,.0f}<extra></extra>",
        )
    )
    return _layout(
        fig,
        title="日型客流指数（月均天级，非人数）",
        x_title="日型",
        y_title="客流指数（相对指数）",
    )


def distribution_figure(
    items: Sequence[tuple[str, float]],
    title: str,
    *,
    percent: bool = True,
    y_title: Optional[str] = None,
    reference_line: Optional[float] = None,
    horizontal: bool = False,
) -> Optional[go.Figure]:
    """通用分布柱状图（客群年龄/性别/消费水平/餐饮偏好等）。"""
    if not items:
        return None
    labels = [name for name, _ in items]
    values = [value * 100.0 if percent else value for _, value in items]
    if horizontal:
        fig = go.Figure(
            go.Bar(
                x=values,
                y=labels,
                orientation="h",
                marker_color=_COLOR_BLUE,
                hovertemplate="%{y}<br>%{x:,.2f}<extra></extra>",
            )
        )
        fig.update_yaxes(autorange="reversed")
        x_title = y_title or ("占比（%）" if percent else "数值")
        y_title = ""
    else:
        fig = go.Figure(
            go.Bar(
                x=labels,
                y=values,
                marker_color=_COLOR_BLUE,
                hovertemplate="%{x}<br>%{y:,.2f}<extra></extra>",
            )
        )
        x_title = "档位"
        y_title = y_title or ("占比（%）" if percent else "数值")
    if reference_line is not None:
        fig.add_hline(
            y=reference_line if not horizontal else None,
            x=reference_line if horizontal else None,
            line_dash="dash",
            line_color=_COLOR_ORANGE,
            annotation_text=f"基准 {reference_line:g}",
            annotation_position="top",
        )
    return _layout(fig, title=title, x_title=x_title, y_title=y_title)


def tgi_figure(items: Sequence[tuple[str, float]]) -> Optional[go.Figure]:
    """TGI 图：1.0 = 城市基准（非百分比）。"""
    if not items:
        return None
    fig = go.Figure(
        go.Bar(
            x=[name for name, _ in items],
            y=[value for _, value in items],
            marker_color=_COLOR_ORANGE,
            hovertemplate="%{x}<br>TGI %{y:,.2f}<extra></extra>",
        )
    )
    fig.add_hline(
        y=1.0,
        line_dash="dash",
        line_color=_COLOR_BLUE,
        annotation_text="城市基准 1.0",
        annotation_position="top",
    )
    return _layout(
        fig,
        title="TGI 目标群体指数（1.0 = 城市基准，非百分比）",
        x_title="指标",
        y_title="TGI（相对指数）",
    )


def scenario_profit_figure(calc: Any) -> Optional[go.Figure]:
    """三情景月净利柱状图（乐观 / 中性 / 悲观）。"""
    labels: list[str] = []
    profits: list[float] = []
    defaults = {"optimistic": "乐观", "neutral": "中性", "pessimistic": "悲观"}
    for key in ("optimistic", "neutral", "pessimistic"):
        scenario = calc.get_scenario(key) if calc is not None else None
        if scenario is None:
            continue
        labels.append(scenario.label or defaults.get(key, key))
        profits.append(float(scenario.monthly_net_profit))
    if not labels:
        return None
    colors = []
    for value in profits:
        colors.append(_COLOR_RED if value < 0 else _COLOR_GREEN)
    fig = go.Figure(
        go.Bar(
            x=labels,
            y=profits,
            marker_color=colors,
            hovertemplate="%{x}<br>月净利 %{y:,.0f} 元/月<extra></extra>",
        )
    )
    return _layout(
        fig,
        title="三情景稳态月净利（元/月）",
        x_title="情景",
        y_title="月净利（元/月）",
    )


def tornado_figures(items: Sequence[TornadoItem]) -> list[tuple[str, go.Figure]]:
    """按 ``target_metric`` 分组生成龙卷风图（不同单位不混在同一坐标轴）。

    返回 [(图标题, Figure)]。缺失 low/high（如不可回本）的条目跳过绘制，仅在说明/表格中保留。
    """
    grouped: dict[str, list[TornadoItem]] = {}
    for item in items or []:
        metric = item.target_metric or "monthly_net_profit"
        grouped.setdefault(metric, []).append(item)

    figures: list[tuple[str, go.Figure]] = []
    for metric, group in grouped.items():
        rows: list[tuple[str, float, float, str]] = []
        for item in group:
            low = item.low_target
            high = item.high_target
            if low is None and high is None:
                continue
            base = item.base_target
            if base is None:
                base = low if low is not None else high
            assert base is not None
            low_delta = (float(low) - float(base)) if low is not None else 0.0
            high_delta = (float(high) - float(base)) if high is not None else 0.0
            label = item.factor_label or item.factor or "因素"
            swing_text = tornado_target_text(item.swing, metric) if item.swing is not None else "—"
            label = f"{label}（摆幅 {swing_text}）"
            hover = (
                f"{item.factor_label or item.factor}<br>"
                f"低档 {tornado_target_text(low, metric)} / 基准 {tornado_target_text(base, metric)} / "
                f"高档 {tornado_target_text(high, metric)}"
            )
            rows.append((label, low_delta, high_delta, hover))
        if not rows:
            continue
        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                y=[r[0] for r in rows],
                x=[r[1] for r in rows],
                name="低档情景",
                orientation="h",
                marker_color=_COLOR_BLUE,
                hovertext=[r[3] for r in rows],
                hoverinfo="text",
            )
        )
        fig.add_trace(
            go.Bar(
                y=[r[0] for r in rows],
                x=[r[2] for r in rows],
                name="高档情景",
                orientation="h",
                marker_color=_COLOR_ORANGE,
                hovertext=[r[3] for r in rows],
                hoverinfo="text",
            )
        )
        fig.update_layout(barmode="overlay", showlegend=True)
        fig.add_vline(x=0, line_color="#888888", line_width=1)
        fig.update_yaxes(autorange="reversed")
        metric_name, unit = TORNADO_METRIC_LABELS.get(
            metric, (metric or "目标指标", "")
        )
        title = f"龙卷风图：{tornado_metric_title(metric)}（相对基准的变化）"
        _layout(
            fig,
            title=title,
            x_title=f"{metric_name}变化（{unit}）" if unit else f"{metric_name}变化",
            y_title="因素（按摆幅降序）",
            height=max(260, 70 * len(rows) + 120),
        )
        figures.append((title, fig))
    return figures


def monte_carlo_figure(
    monte_carlo: Any, kind: str = "steady_profit"
) -> Optional[go.Figure]:
    """P1-2 蒙特卡洛分布直方图（只读 ``histograms`` 分箱数据，不做统计计算）。"""
    if not isinstance(monte_carlo, dict):
        return None
    histograms = monte_carlo.get("histograms")
    hist = None
    if isinstance(histograms, dict):
        hist = histograms.get(kind)
    if not hist and kind == "steady_profit":
        hist = monte_carlo.get("histogram")
    if not isinstance(hist, list) or not hist:
        return None
    labels: list[str] = []
    ratios: list[float] = []
    counts: list[int] = []
    colors: list[str] = []
    for bucket in hist:
        if not isinstance(bucket, dict):
            continue
        start = bucket.get("bin_start")
        end = bucket.get("bin_end")
        try:
            start_f = float(start)
            end_f = float(end)
            ratio = float(bucket.get("ratio") or 0.0)
            count = int(bucket.get("count") or 0)
        except (TypeError, ValueError):
            continue
        center = (start_f + end_f) / 2.0
        labels.append(f"{start_f:,.0f}~{end_f:,.0f}")
        ratios.append(round(ratio * 100.0, 2))
        counts.append(count)
        if kind in ("steady_profit", "first_year_profit"):
            colors.append(_COLOR_GREEN if center >= 0 else _COLOR_RED)
        else:
            colors.append(_COLOR_BLUE)
    if not labels:
        return None
    n_trials = int(monte_carlo.get("n_trials") or sum(counts))
    if kind == "steady_profit":
        title = f"蒙特卡洛模拟：稳态月净利分布（{n_trials:,} 次，元/月）"
        x_title = "稳态月净利区间（元/月）"
    elif kind == "first_year_profit":
        title = f"蒙特卡洛模拟：首年累计经营利润分布（{n_trials:,} 次，元）"
        x_title = "首年累计经营利润区间（元）"
    else:
        title = f"蒙特卡洛模拟：回本周期分布（可回本样本，月）"
        x_title = "回本周期区间（月）"
    fig = go.Figure(
        go.Bar(
            x=labels,
            y=ratios,
            marker_color=colors,
            customdata=counts,
            hovertemplate="%{x}<br>占比 %{y:.2f}%（%{customdata} 次）<extra></extra>",
        )
    )
    return _layout(fig, title=title, x_title=x_title, y_title="样本占比（%）")


def cashflow_timeline_figure(timeline: Any) -> Optional[go.Figure]:
    """P1-1 淡旺季 + 爬坡逐月累计现金流曲线（只读时间轴序列）。"""
    if not isinstance(timeline, dict):
        return None
    series = timeline.get("monthly_series")
    if not isinstance(series, list) or not series:
        return None
    months = [int(row.get("month_index") or i + 1) for i, row in enumerate(series)]
    cumulative = [float(row.get("cumulative_cashflow") or 0.0) for row in series]
    operating = [float(row.get("cumulative_operating") or 0.0) for row in series]
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=months,
            y=cumulative,
            mode="lines",
            name="累计现金流（含初始投入）",
            line=dict(color=_COLOR_BLUE, width=2),
            hovertemplate="第 %{x} 月<br>累计现金流 %{y:,.0f} 元<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=months,
            y=operating,
            mode="lines",
            name="累计经营现金流",
            line=dict(color=_COLOR_ORANGE, width=2, dash="dash"),
            hovertemplate="第 %{x} 月<br>累计经营 %{y:,.0f} 元<extra></extra>",
        )
    )
    fig.add_hline(y=0, line_color="#888888", line_width=1)
    return _layout(
        fig,
        title="淡旺季 + 爬坡期逐月累计现金流（P1-1）",
        x_title="开业后经营月",
        y_title="累计现金流（元）",
    )


__all__ = [
    "hourly_traffic_figure",
    "daily_traffic_figure",
    "distribution_figure",
    "tgi_figure",
    "scenario_profit_figure",
    "tornado_figures",
    "monte_carlo_figure",
    "cashflow_timeline_figure",
]
