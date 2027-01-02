import { useState } from "react";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  formatNumber,
  formatPercentFromRatio,
  formatPercentValue,
  normalizeDistribution,
  truncateText,
  toFiniteNumber,
  usePrefersReducedMotion,
  type NormalizedDatum,
} from "./chartUtils";

export interface DistributionBarChartProps {
  /** DistributionDatum[] / [name,value][] / Record<string, number>（如年龄、性别、消费水平分布） */
  data?: NormalizedDatum[] | [string, number][] | Record<string, number> | null;
  /** 扁平均值数组（优先于 data） */
  items?: (NormalizedDatum | [string, number])[] | null;
  /**
   * 是否按占比展示（默认 true）。
   * 自动识别：数值全部 ≤1.5 视为 0–1 比例并乘以 100；否则视为已返回的百分数。
   * 设为 false 时按 `unit` 展示原值（如指数 / 元）。
   */
  percent?: boolean;
  unit?: string;
  title?: string;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
  color?: string;
  /** 最多显示条目数（默认全部） */
  maxItems?: number;
}

export default function DistributionBarChart({
  data,
  items,
  percent = true,
  unit,
  title,
  height,
  ariaLabel,
  emptyText,
  className,
  color,
  maxItems,
}: DistributionBarChartProps) {
  const reduced = usePrefersReducedMotion();
  const source = items && items.length ? items : data;
  let rows = normalizeDistribution(source as Parameters<typeof normalizeDistribution>[0]);
  const limit = toFiniteNumber(maxItems);
  if (limit !== null && limit > 0 && rows.length > limit) {
    rows = rows.slice(0, Math.floor(limit));
  }
  const hasData = rows.length > 0;
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const maxAbs = rows.reduce((acc, row) => Math.max(acc, Math.abs(row.value)), 0);
  const ratioMode = percent ? maxAbs <= 1.5 : false;
  const displayValue = (value: number): string => {
    if (!percent) {
      const digits = Number.isInteger(value) ? 0 : 1;
      return `${formatNumber(value, digits)}${unit ? ` ${unit}` : ""}`;
    }
    return ratioMode ? formatPercentFromRatio(value, 1) : formatPercentValue(value, 1);
  };

  const width = 640;
  const rowHeightBase = 30;
  const chartHeight = Math.max(100, Math.round(toFiniteNumber(height) ?? rows.length * rowHeightBase + 18));
  const topPad = 8;
  const bottomPad = 10;
  const labelX = 104;
  const barX0 = 118;
  const barX1 = width - 76;
  const valueX = width - 8;
  const plotWidth = Math.max(10, barX1 - barX0);
  const rowAreaHeight = Math.max(20, chartHeight - topPad - bottomPad);
  const rowHeight = hasData ? rowAreaHeight / rows.length : rowAreaHeight;
  const barHeight = 10;

  const baseColor = color || CHART_COLORS.ink;
  const tooltipNote = percent
    ? ratioMode
      ? "占比按 0–1 比例换算为百分比。"
      : "占比按接口返回的百分数展示。"
    : undefined;

  const openTooltip = (row: NormalizedDatum, fillColor: string, x: number, y: number) => {
    setTooltip({
      x,
      y,
      title: row.name,
      rows: [
        {
          label: percent ? "占比" : unit ? `数值（${unit}）` : "数值",
          value: displayValue(row.value),
          color: fillColor,
        },
      ],
      note: tooltipNote,
    });
  };

  const computedAria = hasData
    ? `${title ? `${title}：` : ""}横向占比条图：${rows
        .map((row) => `${row.name} ${displayValue(row.value)}`)
        .join("、")}`
    : `${title ? `${title}：` : ""}横向占比条图：暂无数据`;

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无分布数据"}
      tooltip={tooltip}
      className={className}
    >
      {rows.map((row, index) => {
        const rowTop = topPad + rowHeight * index;
        const centerY = rowTop + rowHeight / 2;
        const barY = centerY - barHeight / 2;
        const fraction = row.value > 0 && maxAbs > 0 ? row.value / maxAbs : 0;
        const barWidth = fraction * plotWidth;
        const negative = row.value < 0;
        const fillColor = negative ? CHART_COLORS.bad : baseColor;
        return (
          <g key={`${row.name}-${index}`} data-distribution-row={row.name}>
            <text x={labelX} y={centerY + 4} textAnchor="end" className="chart-label">
              {truncateText(row.name, 9)}
            </text>
            <rect
              x={barX0}
              y={barY}
              width={plotWidth}
              height={barHeight}
              rx={barHeight / 2}
              fill="#f1f1f3"
            />
            {barWidth > 0.2 ? (
              <rect
                x={barX0}
                y={barY}
                width={barWidth}
                height={barHeight}
                rx={barHeight / 2}
                fill={fillColor}
                className={reduced ? undefined : "chart-grow-x"}
                style={{ transformOrigin: "left center" }}
                data-chart-anim={reduced ? undefined : "grow"}
              />
            ) : null}
            <text
              x={valueX}
              y={centerY + 4}
              textAnchor="end"
              className="chart-label chart-num"
              fontWeight={600}
              fill={negative ? CHART_COLORS.bad : CHART_COLORS.ink}
            >
              {displayValue(row.value)}
            </text>
            <rect
              className="chart-hit"
              x={0}
              y={rowTop}
              width={width}
              height={rowHeight}
              tabIndex={0}
              aria-label={`${row.name}：${displayValue(row.value)}`}
              onMouseEnter={() => openTooltip(row, fillColor, barX0 + Math.max(24, barWidth), centerY)}
              onFocus={() => openTooltip(row, fillColor, barX0 + Math.max(24, barWidth), centerY)}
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
