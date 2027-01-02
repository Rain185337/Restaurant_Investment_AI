import { useState } from "react";
import type { TornadoItem } from "@/types/api";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  buildDomain,
  formatMetricValue,
  formatMoneyCompact,
  formatNumber,
  metricTitle,
  scaleLinear,
  toFiniteNumber,
  truncateText,
  usePrefersReducedMotion,
} from "./chartUtils";

export type TornadoMetricKey = "monthly_net_profit" | "payback_months" | "break_even_daily_customers";

export interface TornadoChartProps {
  /** CalcResult.tornado（TornadoItem[]） */
  items?: TornadoItem[] | null;
  /** 目标指标：auto 优先月净利，其次首个可用指标；也可显式指定双模式 */
  metric?: TornadoMetricKey | "auto";
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
  maxRows?: number;
}

interface NormalizedTornadoRow {
  key: string;
  label: string;
  low: number | null;
  high: number | null;
  base: number | null;
  lowValue: number | null;
  highValue: number | null;
  lowDelta: number | null;
  highDelta: number | null;
  swingText: string;
  swingMagnitude: number;
}

const METRIC_PRIORITY: TornadoMetricKey[] = [
  "monthly_net_profit",
  "payback_months",
  "break_even_daily_customers",
];

function buildRowsForMetric(items: TornadoItem[], metric: TornadoMetricKey): NormalizedTornadoRow[] {
  const rows: NormalizedTornadoRow[] = [];
  items.forEach((item, index) => {
    if (!item || typeof item !== "object") return;
    const itemMetric = item.target_metric || "monthly_net_profit";
    if (itemMetric !== metric) return;
    const low = toFiniteNumber(item.low_target);
    const high = toFiniteNumber(item.high_target);
    if (low === null && high === null) return;
    const base = toFiniteNumber(item.base_target) ?? low ?? high;
    if (base === null) return;
    const lowDelta = low !== null ? low - base : null;
    const highDelta = high !== null ? high - base : null;
    const swingRaw = toFiniteNumber(item.swing);
    let swingMagnitude = swingRaw !== null ? Math.abs(swingRaw) : 0;
    if (swingMagnitude === 0) {
      swingMagnitude = Math.max(Math.abs(lowDelta ?? 0), Math.abs(highDelta ?? 0));
    }
    const swingText =
      swingRaw !== null
        ? formatMetricValue(metric, Math.abs(swingRaw))
        : lowDelta !== null && highDelta !== null
          ? formatMetricValue(metric, Math.abs(highDelta - lowDelta))
          : "—";
    rows.push({
      key: `${item.factor || item.factor_label || "factor"}-${index}`,
      label: item.factor_label || item.factor || "因素",
      low,
      high,
      base,
      lowValue: toFiniteNumber(item.low_value),
      highValue: toFiniteNumber(item.high_value),
      lowDelta,
      highDelta,
      swingText,
      swingMagnitude,
    });
  });
  rows.sort((a, b) => b.swingMagnitude - a.swingMagnitude);
  return rows;
}

function formatDeltaTick(metric: TornadoMetricKey, value: number): string {
  if (Math.abs(value) < 1e-9) return "0";
  const sign = value > 0 ? "+" : "-";
  const abs = Math.abs(value);
  if (metric === "monthly_net_profit") return `${sign}${formatMoneyCompact(abs)}`;
  if (metric === "payback_months") return `${sign}${formatNumber(abs, 1)}月`;
  return `${sign}${formatNumber(abs, 0)}人`;
}

export default function TornadoChart({
  items,
  metric = "auto",
  height,
  ariaLabel,
  emptyText,
  className,
  maxRows,
}: TornadoChartProps) {
  const reduced = usePrefersReducedMotion();
  const list = Array.isArray(items) ? items : [];

  let resolvedMetric: TornadoMetricKey = "monthly_net_profit";
  if (metric !== "auto") {
    resolvedMetric = metric;
  } else {
    const found = METRIC_PRIORITY.find((candidate) => buildRowsForMetric(list, candidate).length > 0);
    resolvedMetric = found ?? "monthly_net_profit";
  }

  let rows = buildRowsForMetric(list, resolvedMetric);
  const rowLimit = toFiniteNumber(maxRows);
  if (rowLimit !== null && rowLimit > 0 && rows.length > rowLimit) {
    rows = rows.slice(0, Math.floor(rowLimit));
  }
  const hasData = rows.length > 0;
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const width = 640;
  const chartHeight = Math.max(170, Math.round(toFiniteNumber(height) ?? rows.length * 36 + 64));
  const marginLeft = 176;
  const marginRight = 26;
  const marginTop = 34;
  const marginBottom = 34;
  const plotLeft = marginLeft;
  const plotRight = width - marginRight;
  const plotTop = marginTop;
  const plotBottom = chartHeight - marginBottom;
  const plotHeight = plotBottom - plotTop;
  const rowHeight = hasData ? plotHeight / rows.length : plotHeight;

  const deltas = rows.flatMap((row) => [row.lowDelta, row.highDelta]).filter((v): v is number => v !== null);
  const xDomain = buildDomain(deltas.length ? deltas : [0], {
    symmetric: true,
    count: 4,
    minSpan: 1,
  });
  const xScale = (delta: number) => scaleLinear(delta, xDomain.min, xDomain.max, plotLeft, plotRight);
  const zeroX = xScale(0);
  const baseDisplay = rows[0]?.base ?? null;

  const openTooltip = (row: NormalizedTornadoRow, y: number) => {
    const subtitleParts: string[] = [];
    if (row.lowValue !== null) subtitleParts.push(`低档取值 ${formatNumber(row.lowValue, 2)}`);
    if (row.highValue !== null) subtitleParts.push(`高档取值 ${formatNumber(row.highValue, 2)}`);
    setTooltip({
      x: zeroX,
      y,
      title: row.label,
      subtitle: subtitleParts.length ? subtitleParts.join(" · ") : undefined,
      rows: [
        { label: "低档情景", value: formatMetricValue(resolvedMetric, row.low), color: CHART_COLORS.secondary },
        { label: "基准目标", value: formatMetricValue(resolvedMetric, row.base) },
        { label: "高档情景", value: formatMetricValue(resolvedMetric, row.high), color: CHART_COLORS.ink },
        { label: "摆幅", value: row.swingText },
      ],
      note: `条形为相对基准的变化（${metricTitle(resolvedMetric)}）；缺失目标按「不可回本 / 无数据」处理。`,
    });
  };

  const computedAria = hasData
    ? `${metricTitle(resolvedMetric)}多因素敏感性龙卷风图：基准 ${formatMetricValue(
        resolvedMetric,
        baseDisplay,
      )}；${rows.map((row) => `${row.label} 摆幅 ${row.swingText}`).join("、")}`
    : "多因素敏感性龙卷风图：暂无数据";

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无敏感性龙卷风数据"}
      tooltip={tooltip}
      className={className}
    >
      {/* 基准值与图例 */}
      <text x={plotLeft} y={16} textAnchor="start" className="chart-label-muted">
        {`基准目标：${formatMetricValue(resolvedMetric, baseDisplay)}`}
      </text>
      <g>
        <rect x={plotRight - 142} y={8} width={8} height={8} rx={2} fill={CHART_COLORS.secondary} />
        <text x={plotRight - 130} y={15.5} className="chart-tick">
          低档情景
        </text>
        <rect x={plotRight - 68} y={8} width={8} height={8} rx={2} fill={CHART_COLORS.ink} />
        <text x={plotRight - 56} y={15.5} className="chart-tick">
          高档情景
        </text>
      </g>

      {/* 网格与刻度 */}
      {xDomain.ticks.map((tick) => {
        const x = xScale(tick);
        const isZero = Math.abs(tick) < 1e-9;
        return (
          <g key={`tx-${tick}`}>
            <line
              x1={x}
              x2={x}
              y1={plotTop}
              y2={plotBottom}
              className={isZero ? "chart-zero-line" : "chart-grid-line"}
            />
            <text x={x} y={plotBottom + 18} textAnchor="middle" className="chart-tick chart-num">
              {formatDeltaTick(resolvedMetric, tick)}
            </text>
          </g>
        );
      })}
      <line x1={plotLeft} x2={plotRight} y1={plotBottom} y2={plotBottom} className="chart-axis-line" />

      {rows.map((row, index) => {
        const rowTop = plotTop + rowHeight * index;
        const centerY = rowTop + rowHeight / 2;
        const lowBarY = centerY - 10;
        const highBarY = centerY + 2;
        const barHeight = 8;
        const factorX = plotLeft - 12;
        const lowBar =
          row.lowDelta !== null && Math.abs(row.lowDelta) > 1e-9
            ? {
                x: row.lowDelta >= 0 ? zeroX : xScale(row.lowDelta),
                width: Math.abs(xScale(row.lowDelta) - zeroX),
                origin: row.lowDelta >= 0 ? "left center" : "right center",
              }
            : null;
        const highBar =
          row.highDelta !== null && Math.abs(row.highDelta) > 1e-9
            ? {
                x: row.highDelta >= 0 ? zeroX : xScale(row.highDelta),
                width: Math.abs(xScale(row.highDelta) - zeroX),
                origin: row.highDelta >= 0 ? "left center" : "right center",
              }
            : null;
        return (
          <g key={row.key} data-tornado-row={row.label}>
            <text x={factorX} y={centerY - 2} textAnchor="end" className="chart-label" fontWeight={600}>
              {truncateText(row.label, 10)}
            </text>
            <text x={factorX} y={centerY + 12} textAnchor="end" className="chart-tick chart-num">
              {`摆幅 ${row.swingText}`}
            </text>
            {lowBar ? (
              <rect
                x={lowBar.x}
                y={lowBarY}
                width={lowBar.width}
                height={barHeight}
                rx={3}
                fill={CHART_COLORS.secondary}
                className={reduced ? undefined : "chart-grow-x"}
                style={{ transformOrigin: lowBar.origin }}
                data-chart-anim={reduced ? undefined : "grow"}
              />
            ) : null}
            {highBar ? (
              <rect
                x={highBar.x}
                y={highBarY}
                width={highBar.width}
                height={barHeight}
                rx={3}
                fill={CHART_COLORS.ink}
                className={reduced ? undefined : "chart-grow-x"}
                style={{ transformOrigin: highBar.origin }}
                data-chart-anim={reduced ? undefined : "grow"}
              />
            ) : null}
            <rect
              className="chart-hit"
              x={0}
              y={rowTop}
              width={width}
              height={rowHeight}
              tabIndex={0}
              aria-label={`${row.label}：低档 ${formatMetricValue(resolvedMetric, row.low)}，基准 ${formatMetricValue(
                resolvedMetric,
                row.base,
              )}，高档 ${formatMetricValue(resolvedMetric, row.high)}，摆幅 ${row.swingText}`}
              onMouseEnter={() => openTooltip(row, centerY)}
              onFocus={() => openTooltip(row, centerY)}
              onMouseLeave={(event) => {
                if (typeof document !== "undefined" && document.activeElement === event.currentTarget) return;
                setTooltip(null);
              }}
              onBlur={() => setTooltip(null)}
            />
          </g>
        );
      })}
    </ChartFrame>
  );
}
