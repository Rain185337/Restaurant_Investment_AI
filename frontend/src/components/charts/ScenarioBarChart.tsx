import { useState } from "react";
import type { ScenarioResult } from "@/types/api";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  buildDomain,
  clamp,
  formatMoney,
  formatMoneyCompact,
  formatNumber,
  scaleLinear,
  toFiniteNumber,
  usePrefersReducedMotion,
} from "./chartUtils";

export interface ScenarioBarDatum {
  name?: string;
  key?: string;
  label?: string;
  monthly_net_profit?: number | null;
  monthlyNetProfit?: number | null;
  payback_months?: number | null;
  paybackMonths?: number | null;
  daily_customers?: number | null;
  dailyCustomers?: number | null;
  monthly_revenue?: number | null;
  monthlyRevenue?: number | null;
  note?: string;
}

export interface ScenarioBarChartProps {
  /** 可直接传 CalcResult.scenarios（Record<string, ScenarioResult>）或情景对象数组 */
  scenarios?: Record<string, ScenarioBarDatum | ScenarioResult> | ScenarioBarDatum[] | null;
  /** 扁平均值数组：['悲观', -10851] 或 ScenarioBarDatum[]（优先于 scenarios） */
  items?: (ScenarioBarDatum | [string, number | null | undefined])[] | null;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
}

interface NormalizedScenarioRow {
  key: string;
  label: string;
  profit: number;
  payback: number | null;
  dailyCustomers: number | null;
  monthlyRevenue: number | null;
  note?: string;
}

const SCENARIO_LABELS: Record<string, string> = {
  optimistic: "乐观",
  neutral: "中性",
  pessimistic: "悲观",
};
const SCENARIO_ORDER = ["pessimistic", "neutral", "optimistic"];

function parseScenarioEntry(raw: unknown, key: string, fallbackLabel: string): NormalizedScenarioRow | null {
  if (Array.isArray(raw)) {
    const profit = toFiniteNumber(raw[1]);
    if (profit === null) return null;
    return {
      key,
      label: String(raw[0] ?? fallbackLabel),
      profit,
      payback: null,
      dailyCustomers: null,
      monthlyRevenue: null,
    };
  }
  if (!raw || typeof raw !== "object") return null;
  const record = raw as Record<string, unknown>;
  const profit = toFiniteNumber(record.monthly_net_profit ?? record.monthlyNetProfit);
  if (profit === null) return null;
  const labelRaw = record.label ?? record.name;
  const label = typeof labelRaw === "string" && labelRaw.trim() ? labelRaw : fallbackLabel;
  const noteRaw = record.note;
  return {
    key,
    label,
    profit,
    payback: toFiniteNumber(record.payback_months ?? record.paybackMonths),
    dailyCustomers: toFiniteNumber(record.daily_customers ?? record.dailyCustomers),
    monthlyRevenue: toFiniteNumber(record.monthly_revenue ?? record.monthlyRevenue),
    note: typeof noteRaw === "string" && noteRaw.trim() ? noteRaw : undefined,
  };
}

function normalizeRows(
  scenarios: ScenarioBarChartProps["scenarios"],
  items: ScenarioBarChartProps["items"],
): NormalizedScenarioRow[] {
  const rows: NormalizedScenarioRow[] = [];
  if (Array.isArray(items) && items.length) {
    items.forEach((item, index) => {
      const parsed = parseScenarioEntry(item, `item-${index}`, `情景 ${index + 1}`);
      if (parsed) rows.push(parsed);
    });
    if (rows.length) return rows;
  }
  if (Array.isArray(scenarios) && scenarios.length) {
    scenarios.forEach((item, index) => {
      const parsed = parseScenarioEntry(item, `scenario-${index}`, `情景 ${index + 1}`);
      if (parsed) rows.push(parsed);
    });
    return rows;
  }
  if (scenarios && typeof scenarios === "object") {
    const record = scenarios as Record<string, unknown>;
    const keys = [
      ...SCENARIO_ORDER.filter((key) => key in record),
      ...Object.keys(record).filter((key) => !SCENARIO_ORDER.includes(key)),
    ];
    keys.forEach((key) => {
      const parsed = parseScenarioEntry(record[key], key, SCENARIO_LABELS[key] ?? key);
      if (parsed) rows.push(parsed);
    });
  }
  return rows;
}

function paybackText(row: NormalizedScenarioRow): string {
  if (row.payback !== null) return `${formatNumber(row.payback, 1)} 个月`;
  return row.profit < 0 ? "不可回本" : "—";
}

export default function ScenarioBarChart({
  scenarios,
  items,
  height,
  ariaLabel,
  emptyText,
  className,
}: ScenarioBarChartProps) {
  const reduced = usePrefersReducedMotion();
  const rows = normalizeRows(scenarios, items);
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const hasData = rows.length > 0;
  const width = 640;
  const chartHeight = Math.max(140, Math.round(toFiniteNumber(height) ?? rows.length * 48 + 30));
  const marginLeft = 96;
  const marginRight = 118;
  const topPad = 24;
  const bottomPad = 8;
  const plotLeft = marginLeft;
  const plotRight = width - marginRight;
  const plotWidth = Math.max(10, plotRight - plotLeft);
  const rowAreaTop = topPad;
  const rowAreaHeight = Math.max(20, chartHeight - topPad - bottomPad);
  const rowHeight = hasData ? rowAreaHeight / rows.length : rowAreaHeight;

  const profits = rows.map((row) => row.profit);
  const yDomain = buildDomain(profits.length ? profits : [0], {
    symmetric: true,
    count: 4,
    minSpan: 1,
  });
  const xScale = (value: number) => scaleLinear(value, yDomain.min, yDomain.max, plotLeft, plotRight);
  const zeroX = xScale(0);

  const openTooltip = (row: NormalizedScenarioRow, rowCenter: number) => {
    const tipRows: NonNullable<ChartTooltipState["rows"]> = [
      { label: "月净利", value: formatMoney(row.profit), color: row.profit >= 0 ? CHART_COLORS.ink : CHART_COLORS.bad },
      { label: "静态回本", value: paybackText(row) },
    ];
    if (row.dailyCustomers !== null) {
      tipRows.push({ label: "预估日客流", value: `${formatNumber(row.dailyCustomers, 1)} 人/日` });
    }
    if (row.monthlyRevenue !== null) {
      tipRows.push({ label: "月营收", value: formatMoney(row.monthlyRevenue) });
    }
    setTooltip({
      x: zeroX,
      y: rowCenter,
      title: row.label,
      subtitle: row.note,
      rows: tipRows,
      note: "三情景均基于当前成本参数；负值表示月亏损。",
    });
  };

  const computedAria = hasData
    ? `三情景月净利双向条形图：${rows
        .map((row) => `${row.label} ${formatMoney(row.profit)}（静态回本 ${paybackText(row)}）`)
        .join("；")}`
    : "三情景月净利双向条形图：暂无数据";

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无情景测算数据"}
      tooltip={tooltip}
      className={className}
    >
      {/* 顶部刻度说明 */}
      <text x={plotLeft} y={14} textAnchor="start" className="chart-tick chart-num">
        {formatMoneyCompact(yDomain.min)}
      </text>
      <text x={clamp(zeroX, plotLeft + 18, plotRight - 18)} y={14} textAnchor="middle" className="chart-tick chart-num">
        0
      </text>
      <text x={plotRight} y={14} textAnchor="end" className="chart-tick chart-num">
        {formatMoneyCompact(yDomain.max)}
      </text>

      {/* 零轴 */}
      <line x1={zeroX} x2={zeroX} y1={rowAreaTop} y2={rowAreaTop + rowAreaHeight} className="chart-zero-line" />

      {rows.map((row, index) => {
        const rowCenter = rowAreaTop + rowHeight * index + rowHeight / 2;
        const barHeight = Math.min(12, Math.max(8, rowHeight * 0.24));
        const barY = rowCenter - barHeight / 2;
        const valueX = xScale(row.profit);
        const positive = row.profit >= 0;
        const barX = positive ? zeroX : valueX;
        const barWidth = Math.abs(valueX - zeroX);
        const barColor = positive ? CHART_COLORS.ink : CHART_COLORS.bad;
        const rowTop = rowAreaTop + rowHeight * index;
        const label = row.label;
        return (
          <g key={`${row.key}-${index}`} data-scenario-row={label}>
            <rect
              x={plotLeft}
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
                fill={barColor}
                className={reduced ? undefined : "chart-grow-x"}
                style={{ transformOrigin: positive ? "left center" : "right center" }}
                data-chart-anim={reduced ? undefined : "grow"}
              />
            ) : null}
            {/* 左侧情景名与日客流 */}
            <text x={marginLeft - 18} y={rowCenter - 2} textAnchor="end" className="chart-label" fontWeight={600}>
              {label}
            </text>
            {row.dailyCustomers !== null ? (
              <text
                x={marginLeft - 18}
                y={rowCenter + 12}
                textAnchor="end"
                className="chart-tick chart-num"
              >
                {`${formatNumber(row.dailyCustomers, 1)} 人/日`}
              </text>
            ) : null}
            {/* 右侧数值与回本 */}
            <text
              x={width - 6}
              y={rowCenter - 2}
              textAnchor="end"
              className="chart-label chart-num"
              fontWeight={700}
              fill={positive ? CHART_COLORS.ink : CHART_COLORS.bad}
            >
              {formatMoney(row.profit)}
            </text>
            <text x={width - 6} y={rowCenter + 12} textAnchor="end" className="chart-tick">
              {`静态回本 ${paybackText(row)}`}
            </text>
            {/* 悬浮/键盘热区 */}
            <rect
              className="chart-hit"
              x={0}
              y={rowTop}
              width={width}
              height={rowHeight}
              tabIndex={0}
              aria-label={`${label}：月净利 ${formatMoney(row.profit)}，静态回本 ${paybackText(row)}`}
              onMouseEnter={() => openTooltip(row, rowCenter)}
              onFocus={() => openTooltip(row, rowCenter)}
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

