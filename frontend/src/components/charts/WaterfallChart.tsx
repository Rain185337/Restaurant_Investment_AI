import { useState } from "react";
import type { ActualAttribution } from "@/types/api";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  buildDomain,
  clamp,
  formatMoney,
  formatMoneyCompact,
  formatSignedMoney,
  scaleLinear,
  toFiniteNumber,
  usePrefersReducedMotion,
} from "./chartUtils";

export interface WaterfallChartProps {
  /** ActualsReviewResult.latest（ActualAttribution） */
  attribution?: ActualAttribution | null;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
}

type WaterfallKind = "total-start" | "delta" | "total-end";

interface WaterfallStep {
  key: string;
  title: string;
  axisLines: string[];
  kind: WaterfallKind;
  value: number;
  start: number;
  end: number;
}

const DELTA_DEFS: Array<{ key: string; title: string; axisLines: string[]; componentKey: string }> = [
  { key: "delta_customers", title: "客流/营业天数", axisLines: ["客流/", "营业天数"], componentKey: "customers" },
  { key: "delta_aov", title: "客单价", axisLines: ["客单价"], componentKey: "aov" },
  {
    key: "delta_variable_cost_rate",
    title: "变动成本率",
    axisLines: ["变动", "成本率"],
    componentKey: "variable_cost_rate",
  },
  { key: "delta_fixed_cost", title: "固定成本", axisLines: ["固定成本"], componentKey: "fixed_cost" },
  {
    key: "delta_revenue_structure",
    title: "营收结构",
    axisLines: ["营收结构"],
    componentKey: "revenue_structure",
  },
  { key: "delta_consistency", title: "口径闭合", axisLines: ["口径闭合"], componentKey: "consistency" },
];

function pickDelta(record: Record<string, unknown>, key: string, componentKey: string): number {
  const direct = toFiniteNumber(record[key]);
  if (direct !== null) return direct;
  const components = record.components;
  if (components && typeof components === "object") {
    const nested = toFiniteNumber((components as Record<string, unknown>)[componentKey]);
    if (nested !== null) return nested;
  }
  return 0;
}

function normalizeAttribution(attribution: ActualAttribution | null | undefined): {
  predicted: number;
  actual: number;
  steps: WaterfallStep[];
} | null {
  if (!attribution || typeof attribution !== "object") return null;
  const record = attribution as unknown as Record<string, unknown>;
  let predicted = toFiniteNumber(record.predicted_profit);
  if (predicted === null && record.predicted && typeof record.predicted === "object") {
    predicted = toFiniteNumber((record.predicted as Record<string, unknown>).monthly_net_profit);
  }
  let actual = toFiniteNumber(record.actual_profit);
  if (actual === null && record.actual && typeof record.actual === "object") {
    actual = toFiniteNumber((record.actual as Record<string, unknown>).monthly_net_profit);
  }
  if (predicted === null || actual === null) return null;

  const steps: WaterfallStep[] = [
    {
      key: "predicted",
      title: "预测月净利",
      axisLines: ["预测", "月净利"],
      kind: "total-start",
      value: predicted,
      start: 0,
      end: predicted,
    },
  ];
  let running = predicted;
  for (const def of DELTA_DEFS) {
    const delta = pickDelta(record, def.key, def.componentKey);
    const start = running;
    running += delta;
    steps.push({
      key: def.key,
      title: def.title,
      axisLines: def.axisLines,
      kind: "delta",
      value: delta,
      start,
      end: running,
    });
  }
  steps.push({
    key: "actual",
    title: "实绩月净利",
    axisLines: ["实绩", "月净利"],
    kind: "total-end",
    value: actual,
    start: 0,
    end: actual,
  });
  return { predicted, actual, steps };
}

export default function WaterfallChart({
  attribution,
  height,
  ariaLabel,
  emptyText,
  className,
}: WaterfallChartProps) {
  const reduced = usePrefersReducedMotion();
  const normalized = normalizeAttribution(attribution);
  const hasData = normalized !== null;
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const width = 640;
  const chartHeight = Math.max(240, Math.round(toFiniteNumber(height) ?? 320));
  const marginLeft = 64;
  const marginRight = 16;
  const marginTop = 28;
  const marginBottom = 58;
  const plotLeft = marginLeft;
  const plotRight = width - marginRight;
  const plotTop = marginTop;
  const plotBottom = chartHeight - marginBottom;
  const plotWidth = plotRight - plotLeft;
  const plotHeight = plotBottom - plotTop;

  const steps = normalized?.steps ?? [];
  const stepCount = steps.length || 8;
  const bandWidth = plotWidth / stepCount;
  const barWidth = Math.min(36, bandWidth * 0.52);

  const domainValues: number[] = [0];
  steps.forEach((step) => {
    domainValues.push(step.start, step.end, step.value);
  });
  if (normalized) {
    domainValues.push(normalized.predicted, normalized.actual);
  }
  const yDomain = buildDomain(domainValues, {
    includeZero: true,
    padRatio: 0.12,
    count: 5,
  });
  const yScale = (value: number) => scaleLinear(value, yDomain.min, yDomain.max, plotBottom, plotTop);
  const zeroY = yScale(0);

  const stepColor = (step: WaterfallStep): string => {
    if (step.kind === "total-start") return "#6d6d73";
    if (step.kind === "total-end") return CHART_COLORS.ink;
    if (step.value > 0) return CHART_COLORS.ok;
    if (step.value < 0) return CHART_COLORS.bad;
    return CHART_COLORS.faint;
  };

  const openTooltip = (step: WaterfallStep, centerX: number) => {
    const topY = Math.min(yScale(step.start), yScale(step.end));
    const color = stepColor(step);
    if (step.kind === "delta") {
      setTooltip({
        x: centerX,
        y: topY,
        title: step.title,
        subtitle: "利润偏差因子",
        rows: [
          { label: "偏差", value: formatSignedMoney(step.value), color },
          { label: "累计至", value: formatMoney(step.end) },
        ],
        note: "口径闭合项用于对齐预测与实绩差额；数值单位：元/月。",
      });
    } else {
      setTooltip({
        x: centerX,
        y: topY,
        title: step.title,
        subtitle: step.kind === "total-start" ? "预测基准" : "实绩合计",
        rows: [{ label: "月净利", value: formatMoney(step.value), color }],
        note: "基于预测与实绩口径对齐；数值单位：元/月。",
      });
    }
  };

  const dominant = steps
    .filter((step) => step.kind === "delta")
    .reduce<WaterfallStep | null>((best, step) => {
      if (!best) return Math.abs(step.value) > 1e-9 ? step : null;
      return Math.abs(step.value) > Math.abs(best.value) ? step : best;
    }, null);

  const computedAria = normalized
    ? `投后实绩四维利润偏差归因瀑布图：预测月净利 ${formatMoney(normalized.predicted)}，实绩月净利 ${formatMoney(
        normalized.actual,
      )}，差额 ${formatSignedMoney(normalized.actual - normalized.predicted)}；${
        dominant ? `最大偏差项为${dominant.title} ${formatSignedMoney(dominant.value)}` : "各偏差项接近 0"
      }`
    : "投后实绩四维利润偏差归因瀑布图：暂无数据";

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无可归因的实绩与预测数据"}
      tooltip={tooltip}
      className={className}
    >
      {/* 网格与 Y 轴 */}
      {yDomain.ticks.map((tick) => {
        const y = yScale(tick);
        const isZero = Math.abs(tick) < 1e-9;
        return (
          <g key={`wy-${tick}`}>
            <line
              x1={plotLeft}
              x2={plotRight}
              y1={y}
              y2={y}
              className={isZero ? "chart-zero-line" : "chart-grid-line"}
            />
            <text x={plotLeft - 8} y={y + 3.5} textAnchor="end" className="chart-tick chart-num">
              {formatMoneyCompact(tick)}
            </text>
          </g>
        );
      })}
      <line x1={plotLeft} x2={plotRight} y1={plotBottom} y2={plotBottom} className="chart-axis-line" />
      {yDomain.min <= 0 && yDomain.max >= 0 ? (
        <line
          x1={plotLeft}
          x2={plotRight}
          y1={zeroY}
          y2={zeroY}
          className="chart-zero-line-strong"
          data-chart-zero-line="true"
        />
      ) : null}
      <text x={plotLeft} y={chartHeight - 8} className="chart-axis-title">
        月净利（元/月）
      </text>

      {/* 连接线 */}
      {steps.slice(0, -1).map((step, index) => {
        const centerA = plotLeft + bandWidth * (index + 0.5);
        const centerB = plotLeft + bandWidth * (index + 1.5);
        const level = step.end;
        const y = yScale(level);
        return (
          <line
            key={`conn-${step.key}`}
            x1={centerA + barWidth / 2}
            x2={centerB - barWidth / 2}
            y1={y}
            y2={y}
            className="chart-connector"
          />
        );
      })}

      {steps.map((step, index) => {
        const center = plotLeft + bandWidth * (index + 0.5);
        const bandStart = plotLeft + bandWidth * index;
        const color = stepColor(step);
        const isDelta = step.kind === "delta";
        const high = isDelta ? Math.max(step.start, step.end) : Math.max(0, step.value);
        const low = isDelta ? Math.min(step.start, step.end) : Math.min(0, step.value);
        const yTop = yScale(high);
        const yBottom = yScale(low);
        const barHeight = Math.max(0, yBottom - yTop);
        const growsUp = step.value >= 0;
        const valueText = isDelta ? formatSignedMoney(step.value) : formatMoney(step.value);
        const labelY = (() => {
          if (isDelta && step.value < 0) {
            return clamp(yBottom + 13, plotTop + 10, plotBottom - 4);
          }
          if (!isDelta && step.value < 0) {
            return clamp(yBottom + 13, plotTop + 10, plotBottom - 4);
          }
          return clamp(yTop - 6, plotTop + 10, plotBottom - 4);
        })();
        const valueFill = isDelta
          ? step.value > 0
            ? CHART_COLORS.ok
            : step.value < 0
              ? CHART_COLORS.bad
              : CHART_COLORS.muted
          : CHART_COLORS.ink;
        return (
          <g key={step.key} data-waterfall-step={step.key}>
            {barHeight > 0.2 ? (
              <rect
                x={center - barWidth / 2}
                y={yTop}
                width={barWidth}
                height={barHeight}
                rx={3}
                fill={color}
                className={reduced ? undefined : "chart-grow-y"}
                style={{ transformOrigin: growsUp ? "center bottom" : "center top" }}
                data-chart-anim={reduced ? undefined : "grow"}
              />
            ) : (
              <line
                x1={center - barWidth / 2}
                x2={center + barWidth / 2}
                y1={yScale(step.end)}
                y2={yScale(step.end)}
                stroke={color}
                strokeWidth={2}
              />
            )}
            <text
              x={center}
              y={labelY}
              textAnchor="middle"
              className="chart-tick chart-num"
              fontSize={9.5}
              fontWeight={isDelta ? 600 : 700}
              fill={valueFill}
            >
              {valueText}
            </text>
            {step.axisLines.map((line, lineIndex) => (
              <text
                key={`axis-${lineIndex}`}
                x={center}
                y={plotBottom + 16 + lineIndex * 12}
                textAnchor="middle"
                className="chart-tick"
                fontSize={10}
                fill={CHART_COLORS.ink}
              >
                {line}
              </text>
            ))}
            <rect
              className="chart-hit"
              x={bandStart}
              y={plotTop}
              width={bandWidth}
              height={plotHeight}
              tabIndex={0}
              aria-label={
                isDelta
                  ? `${step.title}：偏差 ${formatSignedMoney(step.value)}，累计 ${formatMoney(step.end)}`
                  : `${step.title}：${formatMoney(step.value)}`
              }
              onMouseEnter={() => openTooltip(step, center)}
              onFocus={() => openTooltip(step, center)}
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
