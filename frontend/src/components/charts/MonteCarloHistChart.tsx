import type { MonteCarloResult } from "@/types/api";
import { useState } from "react";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  buildDomain,
  clamp,
  formatMoney,
  formatMoneyCompact,
  formatMonths,
  formatNumber,
  formatPercentValue,
  scaleLinear,
  toFiniteNumber,
  usePrefersReducedMotion,
} from "./chartUtils";

export type MonteCarloHistKind = "steady_profit" | "first_year_profit" | "payback";

export interface MonteCarloHistBucket {
  bin_start?: number;
  bin_end?: number;
  start?: number;
  end?: number;
  count?: number;
  ratio?: number;
}

export interface MonteCarloHistSeries {
  bin_edges?: number[];
  counts?: number[];
}

export interface MonteCarloHistChartProps {
  /** EvaluateResponse.monte_carlo（读取 histograms / histogram 及 P10/P50/P90 字段） */
  monteCarlo?: MonteCarloResult | null;
  kind?: MonteCarloHistKind;
  /** 直接传分箱数据（{bin_start,bin_end,count,ratio}[] 或 {bin_edges,counts}），优先于 monteCarlo */
  buckets?: MonteCarloHistBucket[] | MonteCarloHistSeries | null;
  /** 阈值参考线（默认回本周期模式读取 monteCarlo.threshold_months） */
  threshold?: number | null;
  showPercentiles?: boolean;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
}

interface HistBucket {
  start: number;
  end: number;
  count: number;
  ratio: number | null;
}

interface PercentileMarker {
  label: string;
  value: number;
}

const KIND_TITLES: Record<MonteCarloHistKind, string> = {
  steady_profit: "稳态月净利分布",
  first_year_profit: "首年累计经营利润分布",
  payback: "回本周期分布（可回本样本）",
};

const KIND_AXIS_TITLES: Record<MonteCarloHistKind, string> = {
  steady_profit: "稳态月净利（元/月）",
  first_year_profit: "首年累计经营利润（元）",
  payback: "回本周期（月）",
};

function normalizeBuckets(source: unknown): HistBucket[] {
  if (!source) return [];
  if (Array.isArray(source)) {
    const out: HistBucket[] = [];
    for (const raw of source) {
      if (!raw || typeof raw !== "object") continue;
      const record = raw as Record<string, unknown>;
      let start = toFiniteNumber(record.bin_start ?? record.start ?? record.bin_left);
      let end = toFiniteNumber(record.bin_end ?? record.end ?? record.bin_right);
      if (start === null || end === null) continue;
      if (end < start) {
        const tmp = start;
        start = end;
        end = tmp;
      }
      const countRaw = toFiniteNumber(record.count) ?? 0;
      const ratio = toFiniteNumber(record.ratio);
      out.push({ start, end, count: Math.max(0, countRaw), ratio });
    }
    return out;
  }
  if (typeof source === "object") {
    const record = source as Record<string, unknown>;
    const edgesRaw = record.bin_edges;
    const countsRaw = record.counts;
    if (Array.isArray(edgesRaw) && Array.isArray(countsRaw)) {
      const out: HistBucket[] = [];
      for (let i = 0; i < countsRaw.length; i += 1) {
        const start = toFiniteNumber(edgesRaw[i]);
        const end = toFiniteNumber(edgesRaw[i + 1] ?? edgesRaw[i]);
        if (start === null || end === null) continue;
        const count = Math.max(0, toFiniteNumber(countsRaw[i]) ?? 0);
        out.push({ start: Math.min(start, end), end: Math.max(start, end), count, ratio: null });
      }
      return out;
    }
  }
  return [];
}

function resolveRawBuckets(monteCarlo: MonteCarloResult | null | undefined, kind: MonteCarloHistKind): unknown {
  if (!monteCarlo || typeof monteCarlo !== "object") return null;
  const record = monteCarlo as unknown as Record<string, unknown>;
  const histograms = record.histograms;
  if (histograms && typeof histograms === "object") {
    const found = (histograms as Record<string, unknown>)[kind];
    if (found) return found;
  }
  if (kind === "steady_profit") return record.histogram ?? record.steady_profit_hist ?? null;
  if (kind === "first_year_profit") return record.first_year_profit_hist ?? null;
  return record.payback_hist ?? null;
}

function percentilesFor(
  monteCarlo: MonteCarloResult | null | undefined,
  kind: MonteCarloHistKind,
): PercentileMarker[] {
  if (!monteCarlo || typeof monteCarlo !== "object") return [];
  const record = monteCarlo as unknown as Record<string, unknown>;
  const read = (...keys: string[]): number | null => {
    for (const key of keys) {
      const value = toFiniteNumber(record[key]);
      if (value !== null) return value;
    }
    return null;
  };
  let entries: Array<[string, number | null]>;
  if (kind === "steady_profit") {
    entries = [
      ["P10", read("profit_p10")],
      ["P50", read("profit_p50")],
      ["P90", read("profit_p90")],
    ];
  } else if (kind === "first_year_profit") {
    entries = [
      ["P10", read("first_year_profit_p10")],
      ["P50", read("first_year_profit_p50")],
      ["P90", read("first_year_profit_p90")],
    ];
  } else {
    entries = [
      ["P10", read("payback_p10")],
      ["P50", read("payback_p50", "payback_overall_p50")],
      ["P90", read("payback_p90", "payback_overall_p90")],
    ];
  }
  return entries
    .filter((entry): entry is [string, number] => entry[1] !== null)
    .map(([label, value]) => ({ label, value }));
}

function formatHistValue(kind: MonteCarloHistKind, value: number): string {
  if (!Number.isFinite(value)) return "—";
  if (kind === "payback") return formatMonths(value);
  return formatMoney(value);
}

function formatHistAxis(kind: MonteCarloHistKind, value: number): string {
  if (!Number.isFinite(value)) return "0";
  if (kind === "payback") return `${formatNumber(value, Number.isInteger(value) ? 0 : 1)}月`;
  return formatMoneyCompact(value);
}

export default function MonteCarloHistChart({
  monteCarlo,
  kind = "steady_profit",
  buckets,
  threshold,
  showPercentiles = true,
  height,
  ariaLabel,
  emptyText,
  className,
}: MonteCarloHistChartProps) {
  const reduced = usePrefersReducedMotion();
  const mc = monteCarlo && typeof monteCarlo === "object" ? monteCarlo : null;
  const rawSource = buckets ?? resolveRawBuckets(mc, kind);
  const hist = normalizeBuckets(rawSource);
  const hasData = hist.length > 0;
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const mcRecord = mc as unknown as Record<string, unknown> | null;
  const nTrials = mcRecord ? toFiniteNumber(mcRecord.n_trials) : null;
  const totalCount = hist.reduce((acc, bucket) => acc + bucket.count, 0);
  const percentOf = (bucket: HistBucket): number => {
    if (bucket.ratio !== null) {
      return bucket.ratio <= 1.5 ? bucket.ratio * 100 : bucket.ratio;
    }
    return totalCount > 0 ? (bucket.count / totalCount) * 100 : 0;
  };
  const percents = hist.map(percentOf);
  const maxPercent = percents.reduce((acc, value) => Math.max(acc, value), 0);
  const percentiles = showPercentiles ? percentilesFor(mc, kind) : [];

  let thresholdValue: number | null = null;
  if (threshold !== undefined) {
    thresholdValue = toFiniteNumber(threshold);
  } else if (kind === "payback" && mcRecord) {
    thresholdValue = toFiniteNumber(mcRecord.threshold_months);
  }

  const width = 640;
  const chartHeight = Math.max(190, Math.round(toFiniteNumber(height) ?? 270));
  const marginLeft = 50;
  const marginRight = 18;
  const marginTop = 42;
  const marginBottom = 40;
  const plotLeft = marginLeft;
  const plotRight = width - marginRight;
  const plotTop = marginTop;
  const plotBottom = chartHeight - marginBottom;
  const plotHeight = plotBottom - plotTop;

  const xValues: number[] = [0];
  hist.forEach((bucket) => xValues.push(bucket.start, bucket.end));
  percentiles.forEach((marker) => xValues.push(marker.value));
  if (thresholdValue !== null) xValues.push(thresholdValue);
  const xDomain = buildDomain(xValues, { count: 5, padRatio: 0.03 });
  const xScale = (value: number) => scaleLinear(value, xDomain.min, xDomain.max, plotLeft, plotRight);
  const yDomain = buildDomain([0, maxPercent > 0 ? maxPercent : 1], {
    includeZero: true,
    padRatio: 0.14,
    count: 4,
  });
  const yScale = (percent: number) => scaleLinear(percent, yDomain.min, yDomain.max, plotBottom, plotTop);

  const zeroVisible = xDomain.min <= 0 && xDomain.max >= 0;
  const zeroX = xScale(0);

  const openTooltip = (bucket: HistBucket, percent: number, x: number, y: number, color: string) => {
    setTooltip({
      x,
      y,
      title: `${formatHistValue(kind, bucket.start)} ~ ${formatHistValue(kind, bucket.end)}`,
      rows: [
        { label: "样本占比", value: formatPercentValue(percent, 1), color },
        { label: "样本数", value: `${formatNumber(bucket.count, 0)} 次` },
      ],
      note: `${KIND_TITLES[kind]}${nTrials !== null ? `（共 ${formatNumber(nTrials, 0)} 次模拟）` : ""}；模拟概率不是真实发生概率，也不构成投资建议。`,
    });
  };

  const percentileText = percentiles.length
    ? `；${percentiles.map((marker) => `${marker.label} ${formatHistValue(kind, marker.value)}`).join("、")}`
    : "";
  const thresholdText = thresholdValue !== null ? `；阈值 ${formatHistValue(kind, thresholdValue)}` : "";
  const computedAria = hasData
    ? `蒙特卡洛模拟：${KIND_TITLES[kind]}直方图，${hist.length} 个分箱${
        nTrials !== null ? `，共 ${formatNumber(nTrials, 0)} 次模拟` : ""
      }${percentileText}${thresholdText}；模拟概率不是真实发生概率`
    : `蒙特卡洛模拟：${KIND_TITLES[kind]}直方图：暂无分布数据`;

  const anchorForX = (x: number): "start" | "middle" | "end" => {
    if (x < plotLeft + 42) return "start";
    if (x > plotRight - 42) return "end";
    return "middle";
  };

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无蒙特卡洛分布数据"}
      tooltip={tooltip}
      className={className}
    >
      {/* 网格、Y 轴（样本占比） */}
      {yDomain.ticks.map((tick) => {
        const y = yScale(tick);
        const isZero = Math.abs(tick) < 1e-9;
        return (
          <g key={`mcy-${tick}`}>
            <line
              x1={plotLeft}
              x2={plotRight}
              y1={y}
              y2={y}
              className={isZero ? "chart-zero-line" : "chart-grid-line"}
            />
            <text x={plotLeft - 8} y={y + 3.5} textAnchor="end" className="chart-tick chart-num">
              {formatPercentValue(tick, tick !== 0 && Math.abs(tick) < 10 ? 1 : 0)}
            </text>
          </g>
        );
      })}
      <line x1={plotLeft} x2={plotRight} y1={plotBottom} y2={plotBottom} className="chart-axis-line" />
      {xDomain.ticks.map((tick) => (
        <text
          key={`mcx-${tick}`}
          x={xScale(tick)}
          y={plotBottom + 18}
          textAnchor="middle"
          className="chart-tick chart-num"
        >
          {formatHistAxis(kind, tick)}
        </text>
      ))}
      <text x={plotLeft} y={chartHeight - 6} className="chart-axis-title">
        {KIND_AXIS_TITLES[kind]}
      </text>
      <text x={plotRight} y={chartHeight - 6} textAnchor="end" className="chart-axis-title">
        样本占比（%）
      </text>

      {/* 直方图条形 */}
      {hist.map((bucket, index) => {
        const percent = percents[index];
        const x0 = xScale(bucket.start);
        const x1 = xScale(bucket.end);
        const barWidth = Math.max(0, x1 - x0 - 1.2);
        const y = yScale(percent);
        const barHeight = Math.max(0, plotBottom - y);
        const midpoint = (bucket.start + bucket.end) / 2;
        const color =
          kind === "payback"
            ? CHART_COLORS.ink
            : midpoint >= 0
              ? CHART_COLORS.ok
              : CHART_COLORS.bad;
        const bandX = x0;
        const bandWidth = Math.max(1, x1 - x0);
        return (
          <g key={`mcb-${index}`} data-hist-bucket={index}>
            {barWidth > 0.2 && barHeight > 0.2 ? (
              <rect
                x={x0 + 0.6}
                y={y}
                width={barWidth}
                height={barHeight}
                rx={2}
                fill={color}
                className={reduced ? undefined : "chart-grow-y"}
                style={{ transformOrigin: "center bottom" }}
                data-chart-anim={reduced ? undefined : "grow"}
              />
            ) : null}
            <rect
              className="chart-hit"
              x={bandX}
              y={plotTop}
              width={bandWidth}
              height={plotHeight}
              tabIndex={0}
              aria-label={`${formatHistValue(kind, bucket.start)} ~ ${formatHistValue(
                kind,
                bucket.end,
              )}：占比 ${formatPercentValue(percent, 1)}，${formatNumber(bucket.count, 0)} 次`}
              onMouseEnter={() => openTooltip(bucket, percent, (x0 + x1) / 2, y, color)}
              onFocus={() => openTooltip(bucket, percent, (x0 + x1) / 2, y, color)}
              onMouseLeave={(event) => {
                if (typeof document !== "undefined" && document.activeElement === event.currentTarget) return;
                setTooltip(null);
              }}
              onBlur={() => setTooltip(null)}
            />
          </g>
        );
      })}

      {/* 0 参考线 */}
      {zeroVisible ? (
        <line
          x1={zeroX}
          x2={zeroX}
          y1={plotTop}
          y2={plotBottom}
          className="chart-zero-line"
          data-chart-zero-line="true"
        />
      ) : null}

      {/* 阈值参考线 */}
      {thresholdValue !== null ? (
        <g>
          <line
            x1={clamp(xScale(thresholdValue), plotLeft, plotRight)}
            x2={clamp(xScale(thresholdValue), plotLeft, plotRight)}
            y1={plotTop}
            y2={plotBottom}
            className={`chart-threshold-line${reduced ? "" : " chart-fade"}`}
            data-chart-anim={reduced ? undefined : "fade"}
            data-chart-threshold="true"
          />
          <text
            x={clamp(xScale(thresholdValue), plotLeft + 4, plotRight - 4)}
            y={28}
            textAnchor={anchorForX(xScale(thresholdValue))}
            className="chart-threshold-label"
          >
            {`阈值 ${formatHistValue(kind, thresholdValue)}`}
          </text>
        </g>
      ) : null}

      {/* P10 / P50 / P90 标记 */}
      {percentiles.map((marker) => {
        const x = clamp(xScale(marker.value), plotLeft, plotRight);
        const isMedian = marker.label === "P50";
        return (
          <g
            key={`mcp-${marker.label}`}
            className={reduced ? undefined : "chart-fade chart-fade-delayed"}
            data-chart-anim={reduced ? undefined : "fade"}
            data-percentile={marker.label}
          >
            <line
              x1={x}
              x2={x}
              y1={plotTop}
              y2={plotBottom}
              stroke={isMedian ? CHART_COLORS.ink : CHART_COLORS.muted}
              strokeWidth={isMedian ? 1.5 : 1.1}
              strokeDasharray={isMedian ? undefined : "3 3"}
            />
            <text
              x={x}
              y={14}
              textAnchor={anchorForX(x)}
              className={isMedian ? "chart-label chart-num" : "chart-tick chart-num"}
              fontSize={10.5}
              fontWeight={isMedian ? 700 : 400}
            >
              {`${marker.label} ${formatHistValue(kind, marker.value)}`}
            </text>
          </g>
        );
      })}
    </ChartFrame>
  );
}
