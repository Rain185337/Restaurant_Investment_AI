import { useState } from "react";
import type { DailyTrafficDatum, SiteSnapshot } from "@/types/api";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  DAY_TYPE_LABELS,
  buildDomain,
  clamp,
  formatIndexValue,
  scaleLinear,
  toFiniteNumber,
  usePrefersReducedMotion,
} from "./chartUtils";

export interface DailyTrafficChartProps {
  /** 可直接传 LocationDisplay.daily_traffic（DailyTrafficDatum[]）、字典或按 工作日/周末/节假日 顺序的数组 */
  data?: DailyTrafficDatum[] | Record<string, number> | number[] | null;
  /** 或传 SiteSnapshot（读取 daily_traffic） */
  snapshot?: SiteSnapshot | null;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
}

interface DailyPoint {
  key: string;
  label: string;
  value: number;
}

const DAY_ORDER = ["workday", "weekend", "holiday"];
const DAY_FALLBACK_ORDER = ["工作日", "周末", "节假日"];

function labelForDay(dayType: string | undefined, fallback: string): string {
  const key = (dayType || "").toLowerCase();
  if (key && DAY_TYPE_LABELS[key]) return DAY_TYPE_LABELS[key];
  return fallback;
}

function normalizeFromRecord(record: Record<string, unknown> | null | undefined): DailyPoint[] {
  if (!record || typeof record !== "object") return [];
  const keys = [
    ...DAY_ORDER.filter((key) => key in record),
    ...Object.keys(record).filter((key) => !DAY_ORDER.includes(key)),
  ];
  const out: DailyPoint[] = [];
  for (const key of keys) {
    const value = toFiniteNumber(record[key]);
    if (value === null) continue;
    out.push({ key, label: labelForDay(key, key), value });
  }
  return out;
}

function normalizeDaily(
  data: DailyTrafficChartProps["data"],
  snapshot: SiteSnapshot | null | undefined,
): DailyPoint[] {
  const out: DailyPoint[] = [];
  if (Array.isArray(data)) {
    data.forEach((item, index) => {
      if (typeof item === "number") {
        const value = toFiniteNumber(item);
        if (value === null) return;
        const key = DAY_ORDER[index] ?? `day-${index}`;
        out.push({ key, label: DAY_FALLBACK_ORDER[index] ?? labelForDay(key, key), value });
        return;
      }
      if (item && typeof item === "object") {
        const record = item as unknown as Record<string, unknown>;
        const value = toFiniteNumber(record.value);
        if (value === null) return;
        const keyRaw = typeof record.day_type === "string" ? record.day_type : "";
        const labelRaw = typeof record.label === "string" && record.label.trim() ? record.label : "";
        out.push({
          key: keyRaw || `day-${index}`,
          label: labelRaw || labelForDay(keyRaw, keyRaw || `日型 ${index + 1}`),
          value,
        });
      }
    });
  } else if (data && typeof data === "object") {
    out.push(...normalizeFromRecord(data as Record<string, unknown>));
  }
  if (!out.length && snapshot && snapshot.daily_traffic) {
    out.push(...normalizeFromRecord(snapshot.daily_traffic as Record<string, unknown>));
  }
  return out;
}

function barColor(point: DailyPoint, index: number): string {
  const key = point.key.toLowerCase();
  const label = point.label;
  if (key.includes("workday") || key.includes("weekday") || label.includes("工作日")) return CHART_COLORS.ink;
  if (key.includes("weekend") || label.includes("周末")) return "#6d6d73";
  if (key.includes("holiday") || label.includes("节假日")) return CHART_COLORS.accent;
  return [CHART_COLORS.ink, "#6d6d73", CHART_COLORS.accent, CHART_COLORS.secondary][index % 4];
}

export default function DailyTrafficChart({
  data,
  snapshot,
  height,
  ariaLabel,
  emptyText,
  className,
}: DailyTrafficChartProps) {
  const reduced = usePrefersReducedMotion();
  const points = normalizeDaily(data, snapshot);
  const hasData = points.length > 0;
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const width = 640;
  const chartHeight = Math.max(170, Math.round(toFiniteNumber(height) ?? 250));
  const marginLeft = 48;
  const marginRight = 20;
  const marginTop = 30;
  const marginBottom = 42;
  const plotLeft = marginLeft;
  const plotRight = width - marginRight;
  const plotTop = marginTop;
  const plotBottom = chartHeight - marginBottom;
  const plotWidth = plotRight - plotLeft;
  const plotHeight = plotBottom - plotTop;

  const values = points.map((point) => point.value);
  const yDomain = buildDomain(values.length ? values : [0], {
    includeZero: true,
    padRatio: 0.14,
    count: 4,
  });
  const yScale = (value: number) => scaleLinear(value, yDomain.min, yDomain.max, plotBottom, plotTop);
  const zeroY = yScale(0);
  const bandWidth = hasData ? plotWidth / points.length : plotWidth;
  const barWidth = Math.min(64, Math.max(18, bandWidth * 0.42));

  const openTooltip = (point: DailyPoint, index: number) => {
    const center = plotLeft + bandWidth * (index + 0.5);
    setTooltip({
      x: center,
      y: yScale(point.value),
      title: point.label,
      rows: [
        {
          label: "月均天级客流指数",
          value: formatIndexValue(point.value),
          color: barColor(point, index),
        },
      ],
      note: "日型客流为相对指数，不是人数；月均天级数据非实时。",
    });
  };

  const computedAria = hasData
    ? `日型客流指数柱状图：${points
        .map((point) => `${point.label} ${formatIndexValue(point.value)}`)
        .join("、")}；指数不是人数`
    : "日型客流指数柱状图：暂无数据";

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无日型客流数据"}
      tooltip={tooltip}
      className={className}
    >
      <text x={plotLeft} y={14} className="chart-axis-title">
        月均天级客流指数（非人数）
      </text>
      {yDomain.ticks.map((tick) => {
        const y = yScale(tick);
        const isZero = Math.abs(tick) < 1e-9;
        return (
          <g key={`dy-${tick}`}>
            <line
              x1={plotLeft}
              x2={plotRight}
              y1={y}
              y2={y}
              className={isZero ? "chart-zero-line" : "chart-grid-line"}
            />
            <text x={plotLeft - 8} y={y + 3.5} textAnchor="end" className="chart-tick chart-num">
              {formatIndexValue(tick)}
            </text>
          </g>
        );
      })}
      <line x1={plotLeft} x2={plotRight} y1={plotBottom} y2={plotBottom} className="chart-axis-line" />

      {points.map((point, index) => {
        const center = plotLeft + bandWidth * (index + 0.5);
        const valueY = yScale(point.value);
        const positive = point.value >= 0;
        const barTop = positive ? valueY : zeroY;
        const barHeight = Math.abs(valueY - zeroY);
        const x = center - barWidth / 2;
        const color = barColor(point, index);
        const labelY = positive
          ? clamp(valueY - 7, plotTop + 10, plotBottom - 6)
          : clamp(valueY + 15, plotTop + 10, plotBottom - 6);
        const bandStart = plotLeft + bandWidth * index;
        return (
          <g key={`${point.key}-${index}`} data-day-type={point.key}>
            {barHeight > 0.3 ? (
              <rect
                x={x}
                y={barTop}
                width={barWidth}
                height={barHeight}
                rx={Math.min(6, barHeight / 2)}
                fill={color}
                className={reduced ? undefined : "chart-grow-y"}
                style={{ transformOrigin: positive ? "center bottom" : "center top" }}
                data-chart-anim={reduced ? undefined : "grow"}
              />
            ) : null}
            <text
              x={center}
              y={labelY}
              textAnchor="middle"
              className="chart-label chart-num"
              fontWeight={700}
            >
              {formatIndexValue(point.value)}
            </text>
            <text x={center} y={plotBottom + 20} textAnchor="middle" className="chart-tick">
              {point.label}
            </text>
            <rect
              className="chart-hit"
              x={bandStart}
              y={plotTop}
              width={bandWidth}
              height={plotHeight}
              tabIndex={0}
              aria-label={`${point.label}：月均天级客流指数 ${formatIndexValue(point.value)}（指数不是人数）`}
              onMouseEnter={() => openTooltip(point, index)}
              onFocus={() => openTooltip(point, index)}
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
