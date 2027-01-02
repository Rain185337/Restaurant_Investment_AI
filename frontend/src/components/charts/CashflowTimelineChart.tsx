import type { CashflowTimelineResult } from "@/types/api";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  buildDomain,
  clamp,
  formatMoney,
  formatMoneyAxis,
  formatNumber,
  pathFromPoints,
  scaleLinear,
  toFiniteNumber,
  useIndexHover,
  usePrefersReducedMotion,
} from "./chartUtils";

export interface CashflowSeriesInput {
  label: string;
  /** 累计净现金流序列（自 startMonth 起逐月对应，直接作为 y 值） */
  values?: (number | null | undefined)[];
  /** 逐月净现金流序列（组件按序累加，仅用于可视化） */
  monthly?: (number | null | undefined)[];
  /** 显式 {month, value} 点列（month 为开业后经营月，0 可表示开业前初始投入） */
  points?: { month: number; value: number | null | undefined }[];
  tone?: "primary" | "secondary" | "tertiary";
  color?: string;
}

type ScenarioProfitValue =
  | number
  | null
  | undefined
  | { label?: string; monthly_net_profit?: number | null; monthlyNetProfit?: number | null };

export interface CashflowScenarioProfits {
  label?: string;
  monthlyNetProfit?: number | null;
  monthly_net_profit?: number | null;
}

export interface CashflowTimelineChartProps {
  /** P1-1 逐月淡旺季 + 爬坡时间轴（EvaluateResponse.cashflow_timeline，优先） */
  timeline?: CashflowTimelineResult | null;
  /** 自定义多序列（如中性 / 乐观累计净现金流） */
  series?: CashflowSeriesInput[] | null;
  /** 中性/乐观/悲观稳态月净利（可直接传 calc.scenarios，按 ramp 生成累计线，仅可视化） */
  scenarios?: Record<string, ScenarioProfitValue> | CashflowScenarioProfits[] | null;
  /** 初始投入（scenarios / monthly 模式下的累计起点，默认 0） */
  initialInvestment?: number;
  /** 爬坡系数数组（scenarios 模式，与 CalcResult.ramp 对齐） */
  ramp?: (number | null | undefined)[];
  /** scenarios 模式下的观察月数（默认 36 或阈值的两倍，取较大值） */
  months?: number;
  /** values 序列的起始经营月（默认 1） */
  startMonth?: number;
  /** 回本月阈值虚线（默认 24；传 null 关闭） */
  thresholdMonth?: number | null;
  height?: number;
  title?: string;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
}

interface NormalizedPoint {
  month: number;
  value: number;
}

interface NormalizedSeries {
  label: string;
  tone: "primary" | "secondary" | "tertiary";
  color: string;
  points: NormalizedPoint[];
}

const TONE_COLORS: Record<NormalizedSeries["tone"], string> = {
  primary: CHART_COLORS.ink,
  secondary: CHART_COLORS.secondary,
  tertiary: CHART_COLORS.muted,
};

function shortLabel(label: string, index: number): string {
  const stripped = (label || "").replace(/（.*?）/g, "").replace(/\(.*?\)/g, "").trim();
  return stripped || `序列 ${index + 1}`;
}

function formatMonthNumber(month: number): string {
  const rounded = Number(month.toFixed(1));
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
}

function findCrossing(points: NormalizedPoint[]): number | null {
  if (!points.length) return null;
  for (let i = 1; i < points.length; i += 1) {
    const prev = points[i - 1];
    const cur = points[i];
    if (prev.value < 0 && cur.value >= 0) {
      const denom = cur.value - prev.value;
      if (denom <= 0) return cur.month;
      const fraction = -prev.value / denom;
      return prev.month + fraction * (cur.month - prev.month);
    }
  }
  if (points[0].value >= 0) return points[0].month;
  return null;
}

function buildXTicks(xMin: number, xMax: number): number[] {
  const span = xMax - xMin;
  if (!Number.isFinite(span) || span <= 0) return [xMin];
  const step = span <= 12 ? 2 : span <= 24 ? 4 : span <= 48 ? 6 : 12;
  const ticks: number[] = [];
  const start = Math.ceil(xMin / step) * step;
  for (let m = start; m <= xMax + 1e-6; m += step) ticks.push(Number(m.toFixed(4)));
  if (!ticks.length) ticks.push(xMin, xMax);
  return ticks;
}

function anchorFor(x: number, left: number, right: number, pad = 64): "start" | "middle" | "end" {
  if (x < left + pad) return "start";
  if (x > right - pad) return "end";
  return "middle";
}

function normalizeTimeline(timeline: CashflowTimelineResult, fallbackInitial: number) {
  const rows = Array.isArray(timeline.monthly_series) ? timeline.monthly_series : [];
  if (!rows.length) return null;
  const initial = toFiniteNumber(timeline.total_initial_investment) ?? fallbackInitial ?? 0;
  const primaryPoints: NormalizedPoint[] = [];
  const operatingPoints: NormalizedPoint[] = [];
  const monthlyNet = new Map<number, number>();
  const calendarByMonth = new Map<number, number>();
  let running = -initial;
  rows.forEach((row, index) => {
    if (!row || typeof row !== "object") return;
    const record = row as Record<string, unknown>;
    const month =
      toFiniteNumber(record.month_index) ??
      toFiniteNumber(record.month) ??
      index + 1;
    let cumulative = toFiniteNumber(record.cumulative_cashflow);
    const net = toFiniteNumber(record.net_cashflow);
    const operating = toFiniteNumber(record.cumulative_operating);
    const calendar = toFiniteNumber(record.calendar_month);
    if (calendar !== null) calendarByMonth.set(month, calendar);
    if (net !== null) monthlyNet.set(month, net);
    if (cumulative === null) {
      if (net !== null) {
        running += net;
        cumulative = running;
      } else if (operating !== null) {
        cumulative = operating - initial;
      }
    } else {
      running = cumulative;
    }
    if (cumulative !== null) primaryPoints.push({ month, value: cumulative });
    if (operating !== null) operatingPoints.push({ month, value: operating });
  });
  if (!primaryPoints.length) return null;
  const series: NormalizedSeries[] = [
    {
      label: "累计现金流（含初始投入）",
      tone: "primary",
      color: TONE_COLORS.primary,
      points: primaryPoints,
    },
  ];
  if (operatingPoints.length) {
    series.push({
      label: "累计经营现金流",
      tone: "secondary",
      color: TONE_COLORS.secondary,
      points: operatingPoints,
    });
  }
  return {
    series,
    monthlyNet,
    calendarByMonth,
    breakevenOverride: toFiniteNumber(timeline.seasonal_payback_month),
    explicitTroughMonth: toFiniteNumber(timeline.trough_month),
    explicitDeficit: toFiniteNumber(timeline.peak_operating_deficit),
  };
}

function normalizeCustomSeries(
  inputs: CashflowSeriesInput[],
  startMonth: number,
  initialInvestment: number,
): NormalizedSeries[] {
  const out: NormalizedSeries[] = [];
  inputs.forEach((input, index) => {
    if (!input || typeof input !== "object") return;
    const points: NormalizedPoint[] = [];
    if (Array.isArray(input.points)) {
      input.points.forEach((point) => {
        const month = toFiniteNumber(point?.month);
        const value = toFiniteNumber(point?.value);
        if (month !== null && value !== null) points.push({ month, value });
      });
    } else if (Array.isArray(input.values)) {
      input.values.forEach((raw, i) => {
        const value = toFiniteNumber(raw);
        if (value !== null) points.push({ month: startMonth + i, value });
      });
    } else if (Array.isArray(input.monthly)) {
      let running = -initialInvestment;
      if (startMonth <= 1) points.push({ month: 0, value: running });
      input.monthly.forEach((raw, i) => {
        const value = toFiniteNumber(raw);
        if (value === null) return;
        running += value;
        points.push({ month: startMonth + i, value: running });
      });
    }
    points.sort((a, b) => a.month - b.month);
    if (!points.length) return;
    const tone: NormalizedSeries["tone"] = input.tone ?? (index === 0 ? "primary" : index === 1 ? "secondary" : "tertiary");
    out.push({
      label: input.label || `序列 ${index + 1}`,
      tone,
      color: input.color ?? TONE_COLORS[tone],
      points,
    });
  });
  return out;
}

function normalizeScenarioSeries(
  scenarios: Record<string, ScenarioProfitValue> | CashflowScenarioProfits[],
  initialInvestment: number,
  ramp: (number | null | undefined)[] | undefined,
  horizon: number,
  startMonth: number,
): NormalizedSeries[] {
  const entries: { label: string; profit: number }[] = [];
  if (Array.isArray(scenarios)) {
    scenarios.forEach((item, index) => {
      if (!item || typeof item !== "object") return;
      const profit = toFiniteNumber(item.monthlyNetProfit ?? item.monthly_net_profit);
      if (profit === null) return;
      entries.push({ label: item.label || `情景 ${index + 1}`, profit });
    });
  } else if (scenarios && typeof scenarios === "object") {
    const order = ["neutral", "optimistic", "pessimistic"];
    const labelMap: Record<string, string> = { neutral: "中性", optimistic: "乐观", pessimistic: "悲观" };
    const keys = [
      ...order.filter((key) => key in scenarios),
      ...Object.keys(scenarios).filter((key) => !order.includes(key)),
    ];
    for (const key of keys) {
      const raw = scenarios[key];
      let profit: number | null = null;
      let label = labelMap[key] ?? key;
      if (raw && typeof raw === "object") {
        profit = toFiniteNumber(raw.monthly_net_profit ?? raw.monthlyNetProfit);
        if (raw.label) label = raw.label;
      } else {
        profit = toFiniteNumber(raw);
      }
      if (profit === null) continue;
      entries.push({ label, profit });
    }
  }
  const out: NormalizedSeries[] = [];
  entries.forEach((entry, index) => {
    const points: NormalizedPoint[] = [];
    let running = -initialInvestment;
    if (startMonth <= 1) points.push({ month: 0, value: running });
    for (let i = 0; i < horizon; i += 1) {
      const rampRaw = ramp ? ramp[i] : undefined;
      const factor = toFiniteNumber(rampRaw) ?? 1;
      running += entry.profit * factor;
      points.push({ month: startMonth + i, value: running });
    }
    const tone: NormalizedSeries["tone"] = index === 0 ? "primary" : index === 1 ? "secondary" : "tertiary";
    out.push({ label: entry.label, tone, color: TONE_COLORS[tone], points });
  });
  return out;
}

export default function CashflowTimelineChart({
  timeline,
  series,
  scenarios,
  initialInvestment,
  ramp,
  months,
  startMonth = 1,
  thresholdMonth = 24,
  height,
  title,
  ariaLabel,
  emptyText,
  className,
}: CashflowTimelineChartProps) {
  const reduced = usePrefersReducedMotion();
  const initialRaw = toFiniteNumber(initialInvestment) ?? 0;
  const thresholdRaw = thresholdMonth === null ? null : toFiniteNumber(thresholdMonth);
  const start = toFiniteNumber(startMonth) ?? 1;

  let normalized: NormalizedSeries[] = [];
  let monthlyNet = new Map<number, number>();
  let calendarByMonth = new Map<number, number>();
  let breakevenOverride: number | null = null;
  let explicitTroughMonth: number | null = null;
  let explicitDeficit: number | null = null;

  if (timeline) {
    const fromTimeline = normalizeTimeline(timeline, initialRaw);
    if (fromTimeline) {
      normalized = fromTimeline.series;
      monthlyNet = fromTimeline.monthlyNet;
      calendarByMonth = fromTimeline.calendarByMonth;
      breakevenOverride = fromTimeline.breakevenOverride;
      explicitTroughMonth = fromTimeline.explicitTroughMonth;
      explicitDeficit = fromTimeline.explicitDeficit;
    }
  }
  if (!normalized.length && Array.isArray(series) && series.length) {
    normalized = normalizeCustomSeries(series, start, initialRaw);
  }
  if (!normalized.length && scenarios) {
    const horizonRaw = toFiniteNumber(months);
    const horizon = Math.max(
      1,
      Math.round(horizonRaw ?? (thresholdRaw !== null ? Math.max(36, thresholdRaw * 2) : 36)),
    );
    normalized = normalizeScenarioSeries(scenarios, initialRaw, ramp, horizon, start);
  }

  const hasData = normalized.some((item) => item.points.length > 0);
  const allMonths = Array.from(
    new Set(normalized.flatMap((item) => item.points.map((point) => point.month))),
  ).sort((a, b) => a - b);
  const monthCount = allMonths.length;
  const { activeIndex, overlayProps } = useIndexHover(monthCount);

  const width = 640;
  const chartHeight = Math.max(200, Math.round(toFiniteNumber(height) ?? 280));
  const marginLeft = 64;
  const marginRight = 22;
  const marginTop = 22;
  const marginBottom = 34;
  const plotLeft = marginLeft;
  const plotRight = width - marginRight;
  const plotTop = marginTop;
  const plotBottom = chartHeight - marginBottom;
  const plotWidth = plotRight - plotLeft;
  const plotHeight = plotBottom - plotTop;

  const seriesList = hasData ? normalized : [];
  const allValues = seriesList.flatMap((item) => item.points.map((point) => point.value));
  const xMinRaw = allMonths.length ? allMonths[0] : 0;
  const xMaxRaw = allMonths.length ? allMonths[allMonths.length - 1] : 1;
  const xMin = xMinRaw >= 0 ? 0 : xMinRaw;
  const xMax = Number.isFinite(Math.max(xMaxRaw, thresholdRaw ?? xMaxRaw, xMin + 1))
    ? Math.max(xMaxRaw, thresholdRaw ?? xMaxRaw, xMin + 1)
    : xMin + 1;
  const yDomain = buildDomain(allValues.length ? [...allValues, 0] : [0], {
    includeZero: true,
    padRatio: 0.1,
    count: 4,
  });
  const xScale = (month: number) => scaleLinear(month, xMin, xMax, plotLeft, plotRight);
  const yScale = (value: number) => scaleLinear(value, yDomain.min, yDomain.max, plotBottom, plotTop);
  const xTicks = buildXTicks(xMin, xMax);
  const zeroY = yScale(0);

  const crossings = seriesList.map((item, index) => {
    if (index === 0 && breakevenOverride !== null) return breakevenOverride;
    return findCrossing(item.points);
  });

  const primaryPoints = seriesList[0]?.points ?? [];
  let troughMonth: number | null = null;
  let troughValue: number | null = null;
  if (primaryPoints.length) {
    let minPoint = primaryPoints[0];
    for (const point of primaryPoints) {
      if (point.value < minPoint.value) minPoint = point;
    }
    troughValue = minPoint.value;
    troughMonth = minPoint.month;
    if (explicitTroughMonth !== null) {
      const match = primaryPoints.find((point) => Math.abs(point.month - explicitTroughMonth) < 1e-6);
      if (match) {
        troughMonth = match.month;
        troughValue = match.value;
      }
    }
  }
  const troughDeficit =
    explicitDeficit !== null && explicitDeficit > 0
      ? explicitDeficit
      : troughValue !== null
        ? Math.max(0, -troughValue)
        : 0;
  const showTrough = troughMonth !== null && troughValue !== null && troughValue < 0;

  const activeMonth = activeIndex !== null ? allMonths[activeIndex] : null;
  let tooltip: ChartTooltipState | null = null;
  let activePointY = 0;
  if (activeMonth !== null && hasData) {
    const rows: ChartTooltipState["rows"] = [];
    let anchorValue: number | null = null;
    for (const item of seriesList) {
      const point = item.points.find((candidate) => candidate.month === activeMonth);
      if (!point) continue;
      if (anchorValue === null) anchorValue = point.value;
      rows.push({ label: item.label, value: formatMoney(point.value), color: item.color });
    }
    const net = monthlyNet.get(activeMonth);
    if (net !== undefined) rows.push({ label: "当月净现金流", value: formatMoney(net) });
    if (anchorValue === null) anchorValue = 0;
    activePointY = yScale(anchorValue);
    const calendar = calendarByMonth.get(activeMonth);
    tooltip = {
      x: xScale(activeMonth),
      y: activePointY,
      title: `第 ${formatMonthNumber(activeMonth)} 经营月`,
      subtitle: calendar !== undefined ? `自然月 ${formatMonthNumber(calendar)} 月` : undefined,
      rows,
      note: "累计现金流单位：元；图表仅做可视化呈现，不改变后端现金流口径。",
    };
  }

  const summaryParts = seriesList.map((item, index) => {
    const cross = crossings[index];
    const short = shortLabel(item.label, index);
    return `${short}${cross !== null ? `第 ${formatMonthNumber(cross)} 月回正` : "未回本"}`;
  });
  const computedAria = hasData
    ? `${title ? `${title}：` : ""}累计净现金流折线图：${summaryParts.join("；")}` +
      (thresholdRaw !== null ? `；阈值虚线 ${formatNumber(thresholdRaw, 0)} 个月` : "") +
      (showTrough && troughMonth !== null
        ? `；谷底第 ${formatMonthNumber(troughMonth)} 月，缺口 ${formatMoney(troughDeficit)}`
        : "")
    : `${title ? `${title}：` : ""}累计净现金流折线图：暂无数据`;

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无现金流时间轴数据"}
      tooltip={tooltip}
      className={className}
    >
      {/* 网格与坐标轴 */}
      {yDomain.ticks.map((tick) => {
        const y = yScale(tick);
        const isZero = Math.abs(tick) < 1e-9;
        return (
          <g key={`y-${tick}`}>
            <line
              x1={plotLeft}
              x2={plotRight}
              y1={y}
              y2={y}
              className={isZero ? "chart-zero-line" : "chart-grid-line"}
            />
            <text x={plotLeft - 8} y={y + 3.5} textAnchor="end" className="chart-tick chart-num">
              {formatMoneyAxis(tick)}
            </text>
          </g>
        );
      })}
      <line x1={plotLeft} x2={plotRight} y1={plotBottom} y2={plotBottom} className="chart-axis-line" />
      {xTicks.map((tick) => (
        <text
          key={`x-${tick}`}
          x={xScale(tick)}
          y={plotBottom + 18}
          textAnchor="middle"
          className="chart-tick chart-num"
        >
          {`${formatNumber(tick, 0)}月`}
        </text>
      ))}

      {/* 阈值虚线 */}
      {thresholdRaw !== null ? (
        <g>
          <line
            x1={xScale(thresholdRaw)}
            x2={xScale(thresholdRaw)}
            y1={plotTop}
            y2={plotBottom}
            className={`chart-threshold-line${reduced ? "" : " chart-fade"}`}
            data-chart-anim={reduced ? undefined : "fade"}
          />
          <text
            x={clamp(xScale(thresholdRaw), plotLeft + 4, plotRight - 4)}
            y={plotTop + 12}
            textAnchor={anchorFor(xScale(thresholdRaw), plotLeft, plotRight, 70)}
            className="chart-threshold-label"
          >
            {`${formatNumber(thresholdRaw, 0)} 个月阈值`}
          </text>
        </g>
      ) : null}

      {/* 主线与次线 */}
      {seriesList.map((item, index) => {
        const points = item.points.map((point) => [xScale(point.month), yScale(point.value)] as [number, number]);
        const path = pathFromPoints(points);
        const isPrimary = index === 0;
        return (
          <g key={`${item.label}-${index}`} data-series={item.label}>
            {points.length > 1 ? (
              <path
                d={path}
                className={[
                  "chart-line",
                  isPrimary ? "" : "chart-line-secondary",
                  reduced ? "" : "chart-draw",
                ]
                  .filter(Boolean)
                  .join(" ")}
                stroke={item.color}
                pathLength={1}
                data-chart-anim={reduced ? undefined : "draw"}
                data-chart-series={item.label}
              />
            ) : points.length === 1 ? (
              <circle cx={points[0][0]} cy={points[0][1]} r={4} fill={item.color} />
            ) : null}
          </g>
        );
      })}

      {/* 回正点圆环标注 */}
      {hasData
        ? seriesList.map((item, index) => {
            const cross = crossings[index];
            if (cross === null) return null;
            const cx = xScale(cross);
            const cy = zeroY;
            const short = shortLabel(item.label, index);
            const labelY =
              seriesList.length > 1
                ? index === 0
                  ? clamp(cy + 20, plotTop + 12, plotBottom - 2)
                  : clamp(cy - 12 - (index - 1) * 14, plotTop + 12, plotBottom - 2)
                : clamp(cy + 20, plotTop + 12, plotBottom - 2);
            const label = `${short} 第 ${formatMonthNumber(cross)} 月回正`;
            return (
              <g
                key={`cross-${index}`}
                className={reduced ? undefined : "chart-fade chart-fade-delayed"}
                data-chart-anim={reduced ? undefined : "fade"}
              >
                <circle cx={cx} cy={cy} r={5} fill="#fff" stroke={item.color} strokeWidth={2} />
                <text
                  x={clamp(cx, plotLeft + 6, plotRight - 6)}
                  y={labelY}
                  textAnchor={anchorFor(cx, plotLeft, plotRight, 72)}
                  className={index === 0 ? "chart-label" : "chart-label-muted chart-num"}
                  fontWeight={index === 0 ? 700 : 400}
                >
                  {label}
                </text>
              </g>
            );
          })
        : null}

      {/* 谷底缺口标注 */}
      {showTrough && troughMonth !== null && troughValue !== null ? (
        <g
          className={reduced ? undefined : "chart-fade chart-fade-delayed"}
          data-chart-anim={reduced ? undefined : "fade"}
          data-chart-trough="true"
        >
          <line
            x1={xScale(troughMonth)}
            x2={xScale(troughMonth)}
            y1={yScale(troughValue)}
            y2={zeroY}
            stroke={CHART_COLORS.accent}
            strokeWidth={1.5}
            strokeDasharray="3 3"
          />
          <circle
            cx={xScale(troughMonth)}
            cy={yScale(troughValue)}
            r={4}
            fill="#fff"
            stroke={CHART_COLORS.accent}
            strokeWidth={2}
          />
          <text
            x={clamp(xScale(troughMonth), plotLeft + 6, plotRight - 6)}
            y={clamp(yScale(troughValue) + 16, plotTop + 12, plotBottom - 4)}
            textAnchor={anchorFor(xScale(troughMonth), plotLeft, plotRight, 86)}
            className="chart-label-muted chart-num"
          >
            {`谷底 第 ${formatMonthNumber(troughMonth)} 月 · 缺口 ${formatMoney(troughDeficit)}`}
          </text>
        </g>
      ) : null}

      {/* 键盘/鼠标交互覆盖层 */}
      {hasData ? (
        <rect
          className="chart-hit"
          x={plotLeft}
          y={plotTop}
          width={plotWidth}
          height={plotHeight}
          tabIndex={0}
          aria-label="累计净现金流数据点，使用左右方向键逐月查看数值"
          data-chart-overlay="cashflow"
          {...overlayProps}
        />
      ) : null}
    </ChartFrame>
  );
}
