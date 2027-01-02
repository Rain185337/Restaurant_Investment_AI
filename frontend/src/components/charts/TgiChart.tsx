import { useState } from "react";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  formatNumber,
  normalizeDistribution,
  toFiniteNumber,
  truncateText,
  usePrefersReducedMotion,
  type NormalizedDatum,
} from "./chartUtils";

export interface TgiChartProps {
  /** DistributionDatum[] / [name,value][] / Record<string, number>（LocationDisplay.demographics.tgi） */
  data?: NormalizedDatum[] | [string, number][] | Record<string, number> | null;
  /** 扁平均值数组（优先于 data） */
  items?: (NormalizedDatum | [string, number])[] | null;
  /** 基准 TGI（展示口径，默认 100） */
  baseline?: number;
  /** 数据口径：auto 自动识别（≤5 视为 1.0 基准并 ×100）；ratio=按 1.0 基准；hundred=按 100 基准 */
  scale?: "auto" | "ratio" | "hundred";
  title?: string;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
  maxItems?: number;
}

export default function TgiChart({
  data,
  items,
  baseline = 100,
  scale = "auto",
  title,
  height,
  ariaLabel,
  emptyText,
  className,
  maxItems,
}: TgiChartProps) {
  const reduced = usePrefersReducedMotion();
  const source = items && items.length ? items : data;
  let rows = normalizeDistribution(source as Parameters<typeof normalizeDistribution>[0]);
  const limit = toFiniteNumber(maxItems);
  if (limit !== null && limit > 0 && rows.length > limit) {
    rows = rows.slice(0, Math.floor(limit));
  }
  const rawMaxAbs = rows.reduce((acc, row) => Math.max(acc, Math.abs(row.value)), 0);
  const useRatio = scale === "ratio" ? true : scale === "hundred" ? false : rawMaxAbs > 0 && rawMaxAbs <= 5;
  const points = rows.map((row) => ({
    name: row.name,
    value: useRatio ? row.value * 100 : row.value,
  }));
  const baselineValue = toFiniteNumber(baseline) ?? 100;
  const hasData = points.length > 0;
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const width = 640;
  const chartHeight = Math.max(110, Math.round(toFiniteNumber(height) ?? points.length * 30 + 34));
  const topPad = 26;
  const bottomPad = 10;
  const labelX = 110;
  const barX0 = 124;
  const barX1 = width - 64;
  const plotWidth = Math.max(20, barX1 - barX0);
  const centerX = barX0 + plotWidth / 2;
  const halfWidth = plotWidth / 2;
  const rowAreaHeight = Math.max(20, chartHeight - topPad - bottomPad);
  const rowHeight = hasData ? rowAreaHeight / points.length : rowAreaHeight;
  const barHeight = 10;
  const maxDev = points.reduce((acc, point) => Math.max(acc, Math.abs(point.value - baselineValue)), 0);
  const halfDomain = maxDev > 0 ? maxDev * 1.15 : 10;
  const xFor = (value: number) => {
    const ratio = Math.max(-1, Math.min(1, (value - baselineValue) / halfDomain));
    return centerX + ratio * halfWidth;
  };
  const edgeLow = baselineValue - halfDomain;
  const edgeHigh = baselineValue + halfDomain;

  const colorFor = (value: number) => {
    if (value > baselineValue) return CHART_COLORS.ok;
    if (value < baselineValue) return CHART_COLORS.secondary;
    return CHART_COLORS.muted;
  };

  const openTooltip = (name: string, value: number, x: number, y: number) => {
    const deviation = value - baselineValue;
    setTooltip({
      x,
      y,
      title: name,
      rows: [
        { label: "TGI", value: formatNumber(value, 1), color: colorFor(value) },
        {
          label: "相对基准",
          value: `${deviation > 0 ? "+" : ""}${formatNumber(deviation, 1)}`,
        },
      ],
      note: "TGI=100 为城市基准（接口若为 1.0 基准已自动换算为 100 口径）；TGI 不是百分比。",
    });
  };

  const computedAria = hasData
    ? `${title ? `${title}：` : ""}TGI 目标群体指数双向偏离条形图（基准 ${formatNumber(
        baselineValue,
        0,
      )}）：${points.map((point) => `${point.name} ${formatNumber(point.value, 1)}`).join("、")}`
    : `${title ? `${title}：` : ""}TGI 目标群体指数双向偏离条形图：暂无数据`;

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无 TGI 数据"}
      tooltip={tooltip}
      className={className}
    >
      <text x={barX0} y={14} textAnchor="start" className="chart-tick chart-num">
        {formatNumber(edgeLow, Number.isInteger(edgeLow) ? 0 : 1)}
      </text>
      <text x={barX1} y={14} textAnchor="end" className="chart-tick chart-num">
        {formatNumber(edgeHigh, Number.isInteger(edgeHigh) ? 0 : 1)}
      </text>
      <text x={centerX} y={14} textAnchor="middle" className="chart-threshold-label">
        {`基准 ${formatNumber(baselineValue, 0)}`}
      </text>
      <line
        x1={centerX}
        x2={centerX}
        y1={topPad - 4}
        y2={chartHeight - bottomPad}
        className="chart-threshold-line"
        data-chart-anim={reduced ? undefined : "fade"}
      />

      {points.map((point, index) => {
        const rowTop = topPad + rowHeight * index;
        const centerY = rowTop + rowHeight / 2;
        const barY = centerY - barHeight / 2;
        const valueX = xFor(point.value);
        const above = point.value >= baselineValue;
        const barX = above ? centerX : valueX;
        const barWidth = Math.max(0, Math.abs(valueX - centerX));
        const color = colorFor(point.value);
        return (
          <g key={`${point.name}-${index}`} data-tgi-row={point.name}>
            <text x={labelX} y={centerY + 4} textAnchor="end" className="chart-label">
              {truncateText(point.name, 9)}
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
                x={barX}
                y={barY}
                width={barWidth}
                height={barHeight}
                rx={barHeight / 2}
                fill={color}
                className={reduced ? undefined : "chart-grow-x"}
                style={{ transformOrigin: above ? "left center" : "right center" }}
                data-chart-anim={reduced ? undefined : "grow"}
              />
            ) : null}
            <text
              x={width - 6}
              y={centerY + 4}
              textAnchor="end"
              className="chart-label chart-num"
              fontWeight={600}
            >
              {formatNumber(point.value, 1)}
            </text>
            <rect
              className="chart-hit"
              x={0}
              y={rowTop}
              width={width}
              height={rowHeight}
              tabIndex={0}
              aria-label={`${point.name}：TGI ${formatNumber(point.value, 1)}，基准 ${formatNumber(
                baselineValue,
                0,
              )}`}
              onMouseEnter={() => openTooltip(point.name, point.value, valueX, centerY)}
              onFocus={() => openTooltip(point.name, point.value, valueX, centerY)}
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
