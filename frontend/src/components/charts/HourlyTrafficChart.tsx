import type { HourlyTrafficDatum, SiteSnapshot } from "@/types/api";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  buildDomain,
  clamp,
  formatIndexValue,
  formatNumber,
  pathFromPoints,
  scaleLinear,
  toFiniteNumber,
  useIndexHover,
  usePrefersReducedMotion,
} from "./chartUtils";

export interface HourlyTrafficChartProps {
  /** 可直接传 LocationDisplay.hourly_traffic（HourlyTrafficDatum[]）、字典或 24 小时数组 */
  data?: HourlyTrafficDatum[] | Record<string, number> | number[] | null;
  /** 或传 SiteSnapshot（读取 hourly_traffic） */
  snapshot?: SiteSnapshot | null;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
}

interface HourlyPoint {
  hour: number;
  value: number;
}

function normalizeFromRecord(record: Record<string, unknown> | null | undefined): HourlyPoint[] {
  if (!record || typeof record !== "object") return [];
  const out: HourlyPoint[] = [];
  for (const [key, raw] of Object.entries(record)) {
    const hour = toFiniteNumber(key);
    const value = toFiniteNumber(raw);
    if (hour === null || value === null) continue;
    out.push({ hour, value });
  }
  return out;
}

function normalizeHourly(
  data: HourlyTrafficChartProps["data"],
  snapshot: SiteSnapshot | null | undefined,
): HourlyPoint[] {
  const collected: HourlyPoint[] = [];
  if (Array.isArray(data)) {
    data.forEach((item, index) => {
      if (typeof item === "number") {
        const value = toFiniteNumber(item);
        if (value !== null) collected.push({ hour: index, value });
        return;
      }
      if (item && typeof item === "object") {
        const record = item as unknown as Record<string, unknown>;
        const hour = toFiniteNumber(record.hour);
        const value = toFiniteNumber(record.value);
        if (hour !== null && value !== null) collected.push({ hour, value });
      }
    });
  } else if (data && typeof data === "object") {
    collected.push(...normalizeFromRecord(data as Record<string, unknown>));
  }
  if (!collected.length && snapshot && snapshot.hourly_traffic) {
    collected.push(...normalizeFromRecord(snapshot.hourly_traffic as Record<string, unknown>));
  }
  const dedup = new Map<number, HourlyPoint>();
  for (const point of collected) {
    dedup.set(point.hour, point);
  }
  return Array.from(dedup.values()).sort((a, b) => a.hour - b.hour);
}

function buildHourTicks(minHour: number, maxHour: number): number[] {
  const span = maxHour - minHour;
  if (!Number.isFinite(span) || span <= 0) return [minHour, maxHour];
  const step = span <= 8 ? 1 : span <= 16 ? 2 : 3;
  const ticks: number[] = [];
  const start = Math.ceil(minHour / step) * step;
  for (let hour = start; hour <= maxHour + 1e-6; hour += step) ticks.push(hour);
  if (!ticks.length) ticks.push(minHour, maxHour);
  if (ticks[0] > minHour) ticks.unshift(minHour);
  if (ticks[ticks.length - 1] < maxHour) ticks.push(maxHour);
  return ticks;
}

export default function HourlyTrafficChart({
  data,
  snapshot,
  height,
  ariaLabel,
  emptyText,
  className,
}: HourlyTrafficChartProps) {
  const reduced = usePrefersReducedMotion();
  const points = normalizeHourly(data, snapshot);
  const hasData = points.length > 0;
  const { activeIndex, overlayProps } = useIndexHover(points.length);

  const width = 640;
  const chartHeight = Math.max(190, Math.round(toFiniteNumber(height) ?? 260));
  const marginLeft = 48;
  const marginRight = 20;
  const marginTop = 30;
  const marginBottom = 34;
  const plotLeft = marginLeft;
  const plotRight = width - marginRight;
  const plotTop = marginTop;
  const plotBottom = chartHeight - marginBottom;
  const plotWidth = plotRight - plotLeft;
  const plotHeight = plotBottom - plotTop;

  const values = points.map((point) => point.value);
  const hourMinRaw = hasData ? points[0].hour : 0;
  const hourMaxRaw = hasData ? points[points.length - 1].hour : 23;
  const singleHour = hasData && hourMaxRaw === hourMinRaw;
  const xMin = singleHour ? hourMinRaw - 1 : hourMinRaw;
  const xMax = singleHour ? hourMaxRaw + 1 : hourMaxRaw;
  const yDomain = buildDomain(values.length ? values : [0], {
    includeZero: true,
    padRatio: 0.14,
    count: 4,
  });
  const xScale = (hour: number) => scaleLinear(hour, xMin, xMax === xMin ? xMin + 1 : xMax, plotLeft, plotRight);
  const yScale = (value: number) => scaleLinear(value, yDomain.min, yDomain.max, plotBottom, plotTop);
  const hourTicks = buildHourTicks(xMin, xMax);

  let peak: HourlyPoint | null = null;
  for (const point of points) {
    if (!peak || point.value > peak.value) peak = point;
  }
  const peakLabel = peak && peak.value > 0 ? `峰值 ${formatNumber(peak.hour, 0)} 时 · 指数 ${formatIndexValue(peak.value)}` : null;

  const coords: Array<[number, number]> = points.map((point) => [
    xScale(point.hour),
    yScale(point.value),
  ]);
  const linePath = pathFromPoints(coords);
  const areaPath =
    coords.length > 1 && yDomain.min >= 0
      ? `${linePath} L${coords[coords.length - 1][0].toFixed(2)},${plotBottom.toFixed(2)} L${coords[0][0].toFixed(2)},${plotBottom.toFixed(2)} Z`
      : "";

  let tooltip: ChartTooltipState | null = null;
  if (activeIndex !== null && hasData) {
    const point = points[activeIndex];
    if (point) {
      tooltip = {
        x: xScale(point.hour),
        y: yScale(point.value),
        title: `${formatNumber(point.hour, 0)} 时`,
        rows: [{ label: "月均客流指数", value: formatIndexValue(point.value), color: CHART_COLORS.ink }],
        note: "指数为相对指数，不是人数；月均小时级数据非实时。",
      };
    }
  }

  const computedAria = hasData
    ? `24 小时月均客流指数折线图：共 ${points.length} 个小时点${
        peak && peak.value > 0
          ? `，峰值出现在 ${formatNumber(peak.hour, 0)} 时（指数 ${formatIndexValue(peak.value)}）`
          : ""
      }；指数不是人数`
    : "24 小时月均客流指数折线图：暂无数据";

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无小时客流数据"}
      tooltip={tooltip}
      className={className}
    >
      <text x={plotLeft} y={14} className="chart-axis-title">
        月均小时客流指数（非人数）
      </text>
      {yDomain.ticks.map((tick) => {
        const y = yScale(tick);
        const isZero = Math.abs(tick) < 1e-9;
        return (
          <g key={`hy-${tick}`}>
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
      {hourTicks.map((hour) => (
        <text
          key={`hx-${hour}`}
          x={xScale(hour)}
          y={plotBottom + 18}
          textAnchor="middle"
          className="chart-tick chart-num"
        >
          {`${formatNumber(hour, Number.isInteger(hour) ? 0 : 1)}时`}
        </text>
      ))}

      {areaPath ? <path d={areaPath} fill="rgba(10, 10, 11, 0.045)" stroke="none" /> : null}
      {coords.length > 1 ? (
        <path
          d={linePath}
          className={`chart-line${reduced ? "" : " chart-draw"}`}
          stroke={CHART_COLORS.ink}
          pathLength={1}
          data-chart-anim={reduced ? undefined : "draw"}
        />
      ) : null}
      {points.map((point, index) => {
        const isActive = activeIndex === index;
        if (!isActive) {
          return (
            <circle
              key={`hdot-${point.hour}`}
              cx={xScale(point.hour)}
              cy={yScale(point.value)}
              r={2.4}
              fill={CHART_COLORS.ink}
            />
          );
        }
        return (
          <circle
            key={`hdot-${point.hour}`}
            cx={xScale(point.hour)}
            cy={yScale(point.value)}
            r={4.6}
            fill={CHART_COLORS.accent}
            stroke="#fff"
            strokeWidth={1.5}
          />
        );
      })}
      {peak && peak.value > 0 && peakLabel ? (
        <g className={reduced ? undefined : "chart-fade chart-fade-delayed"} data-chart-anim={reduced ? undefined : "fade"}>
          <circle
            cx={xScale(peak.hour)}
            cy={yScale(peak.value)}
            r={4.2}
            fill="#fff"
            stroke={CHART_COLORS.accent}
            strokeWidth={2}
          />
          <text
            x={clamp(xScale(peak.hour), plotLeft + 6, plotRight - 6)}
            y={yScale(peak.value) - 12 >= plotTop + 10 ? yScale(peak.value) - 12 : yScale(peak.value) + 20}
            textAnchor={
              xScale(peak.hour) < plotLeft + 80 ? "start" : xScale(peak.hour) > plotRight - 80 ? "end" : "middle"
            }
            className="chart-label-num chart-label"
            fontSize={11}
            fontWeight={600}
          >
            {peakLabel}
          </text>
        </g>
      ) : null}

      <rect
        className="chart-hit"
        x={plotLeft}
        y={plotTop}
        width={plotWidth}
        height={plotHeight}
        tabIndex={0}
        aria-label="小时客流指数数据点，使用左右方向键逐时查看数值"
        data-chart-overlay="hourly"
        {...overlayProps}
      />
    </ChartFrame>
  );
}
