/**
 * 纯 SVG 图表共享工具：配色、数值格式化、坐标域与键盘/鼠标交互。
 * 仅做可视化与展示格式化，不包含任何财务口径计算。
 */
import { useEffect, useMemo, useState } from "react";
import type { KeyboardEvent, MouseEvent } from "react";

export const CHART_COLORS = {
  ink: "#0a0a0b",
  ink2: "#2a2a2e",
  muted: "#6d6d73",
  faint: "#a1a1a8",
  secondary: "#9ca3af",
  grid: "rgba(10, 10, 11, 0.08)",
  axis: "rgba(10, 10, 11, 0.2)",
  zero: "rgba(10, 10, 11, 0.3)",
  accent: "#ff6a3d",
  ok: "#15803d",
  warn: "#b45309",
  bad: "#c2410c",
  blue: "#2f6fed",
} as const;

export const GATE_STATUS_LABELS: Record<string, string> = {
  green_conditional: "条件式通过",
  blue_verify_first: "前置核实",
  amber_negotiate: "可谈判优化",
  red_blocked: "红线拦截",
};

export const GATE_STATUS_COLORS: Record<string, string> = {
  green_conditional: CHART_COLORS.ok,
  blue_verify_first: CHART_COLORS.blue,
  amber_negotiate: CHART_COLORS.warn,
  red_blocked: CHART_COLORS.bad,
};

export const TORNADO_METRIC_LABELS: Record<string, { label: string; unit: string }> = {
  monthly_net_profit: { label: "月净利", unit: "元/月" },
  payback_months: { label: "回本周期", unit: "月" },
  break_even_daily_customers: { label: "保本日客流", unit: "人/日" },
};

export const DAY_TYPE_LABELS: Record<string, string> = {
  workday: "工作日",
  weekday: "工作日",
  weekend: "周末",
  holiday: "节假日",
};

export function toFiniteNumber(value: unknown): number | null {
  if (typeof value === "number") {
    return Number.isFinite(value) ? value : null;
  }
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

export function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, value));
}

function trimFixed(value: number, digits: number): string {
  const fixed = value.toFixed(digits);
  return fixed.includes(".") ? fixed.replace(/\.?0+$/, "") : fixed;
}

/** 千分位数字（固定小数位），非有限值返回 "—" 防止 NaN 泄漏到界面。 */
export function formatNumber(value: number, digits = 0): string {
  if (!Number.isFinite(value)) return "—";
  const rounded = Number(value.toFixed(digits));
  const safeRounded = Object.is(rounded, -0) ? 0 : rounded;
  const sign = safeRounded < 0 ? "-" : "";
  const [intPart, decPart] = Math.abs(safeRounded).toFixed(digits).split(".");
  const grouped = (intPart || "0").replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${grouped}${decPart ? `.${decPart}` : ""}`;
}

/** 金额（元）：¥12,345 / -¥1,234。 */
export function formatMoney(value: number, digits = 0): string {
  if (!Number.isFinite(value)) return "—";
  const rounded = Number(value.toFixed(digits));
  const safeRounded = Object.is(rounded, -0) ? 0 : rounded;
  const sign = safeRounded < 0 ? "-" : "";
  return `${sign}¥${formatNumber(Math.abs(safeRounded), digits)}`;
}

/** 带正负号的金额偏差：+¥1,234 / -¥1,234 / ¥0。 */
export function formatSignedMoney(value: number, digits = 0): string {
  if (!Number.isFinite(value)) return "—";
  const rounded = Number(value.toFixed(digits));
  if (Math.abs(rounded) < 0.5 * Math.pow(10, -digits)) return `¥${formatNumber(0, digits)}`;
  const sign = rounded > 0 ? "+" : "-";
  return `${sign}¥${formatNumber(Math.abs(rounded), digits)}`;
}

/** 紧凑金额（轴/条形标签）：21.5万 / -3万 / 860。 */
export function formatMoneyCompact(value: number): string {
  if (!Number.isFinite(value)) return "—";
  const rounded = Number(value.toFixed(2));
  const safeRounded = Object.is(rounded, -0) ? 0 : rounded;
  const sign = safeRounded < 0 ? "-" : "";
  const abs = Math.abs(safeRounded);
  if (abs >= 1e8) return `${sign}${trimFixed(abs / 1e8, 2)}亿`;
  if (abs >= 1e4) return `${sign}${trimFixed(abs / 1e4, 1)}万`;
  return `${sign}${formatNumber(abs, abs % 1 > 0.005 ? 1 : 0)}`;
}

/** 坐标轴金额标签：0 / 20万 / -250,000。 */
export function formatMoneyAxis(value: number): string {
  if (!Number.isFinite(value)) return "0";
  const rounded = Number(value.toFixed(2));
  if (Math.abs(rounded) < 1e-9) return "0";
  const sign = rounded < 0 ? "-" : "";
  const abs = Math.abs(rounded);
  if (abs >= 1e8) return `${sign}${trimFixed(abs / 1e8, 2)}亿`;
  if (abs >= 1e4) return `${sign}${trimFixed(abs / 1e4, 1)}万`;
  return `${sign}${formatNumber(abs, 0)}`;
}

/** 0–1 比例 → 百分比文本。 */
export function formatPercentFromRatio(ratio: number, digits = 1): string {
  if (!Number.isFinite(ratio)) return "—";
  return `${formatNumber(ratio * 100, digits)}%`;
}

/** 0–100 数值 → 百分比文本。 */
export function formatPercentValue(percent: number, digits = 1): string {
  if (!Number.isFinite(percent)) return "—";
  return `${formatNumber(percent, digits)}%`;
}

export function formatMonths(value: number | null | undefined, digits?: number): string {
  const num = toFiniteNumber(value);
  if (num === null) return "不可回本";
  const d = digits ?? (Number.isInteger(num) ? 0 : 1);
  return `${formatNumber(num, d)} 个月`;
}

/** 指数型数值（客流指数 / TGI）：整数不带小数，小数保留 1 位。 */
export function formatIndexValue(value: number): string {
  if (!Number.isFinite(value)) return "—";
  const rounded = Number(value.toFixed(2));
  if (Number.isInteger(rounded)) return formatNumber(rounded, 0);
  return formatNumber(rounded, 1);
}

export function metricLabel(metric: string): string {
  return TORNADO_METRIC_LABELS[metric]?.label ?? metric ?? "目标指标";
}

export function metricTitle(metric: string): string {
  const meta = TORNADO_METRIC_LABELS[metric];
  return meta ? `${meta.label}（${meta.unit}）` : metric || "目标指标";
}

export function formatMetricValue(metric: string, value: number | null | undefined): string {
  const num = toFiniteNumber(value);
  if (num === null) return "不可回本 / 无数据";
  if (metric === "payback_months") return formatMonths(num);
  if (metric === "break_even_daily_customers") {
    return `${formatNumber(num, Number.isInteger(num) ? 0 : 1)} 人/日`;
  }
  return formatMoney(num);
}

export interface Domain {
  min: number;
  max: number;
  ticks: number[];
}

function tickStep(span: number, count: number): number {
  if (!Number.isFinite(span) || span <= 0) return 1;
  const raw = span / Math.max(1, count);
  const magnitude = Math.pow(10, Math.floor(Math.log10(raw)));
  const normalized = raw / magnitude;
  const multiplier = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 2.5 ? 2.5 : normalized <= 5 ? 5 : 10;
  return multiplier * magnitude;
}

/** 构建稳定、不会产生除零/NaN 的坐标域与刻度。 */
export function buildDomain(
  values: number[],
  options: {
    count?: number;
    padRatio?: number;
    includeZero?: boolean;
    symmetric?: boolean;
    minSpan?: number;
  } = {},
): Domain {
  const count = options.count ?? 4;
  const finite = values.filter((v) => Number.isFinite(v));
  if (!finite.length) return { min: 0, max: 1, ticks: [0, 1] };
  const rawMin = Math.min(...finite);
  const rawMax = Math.max(...finite);
  let min = rawMin;
  let max = rawMax;
  if (options.includeZero) {
    min = Math.min(min, 0);
    max = Math.max(max, 0);
  }
  if (options.symmetric) {
    const maxAbs = Math.max(Math.abs(min), Math.abs(max)) || 1;
    min = -maxAbs;
    max = maxAbs;
  }
  if (min === max) {
    if (min === 0) {
      min = 0;
      max = 1;
    } else {
      const pad = Math.abs(min) * 0.15 || 1;
      min -= pad;
      max += pad;
    }
  } else {
    const pad = (max - min) * (options.padRatio ?? 0.08);
    if (!options.symmetric) {
      min -= pad;
      max += pad;
    }
  }
  if (options.includeZero) {
    if (rawMin >= 0) min = Math.max(0, min);
    if (rawMax <= 0) max = Math.min(0, max);
  }
  if (options.minSpan && max - min < options.minSpan) {
    const mid = (min + max) / 2;
    min = mid - options.minSpan / 2;
    max = mid + options.minSpan / 2;
  }
  if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) {
    return { min: 0, max: 1, ticks: [0, 1] };
  }
  const step = tickStep(max - min, count);
  const safeStep = Number.isFinite(step) && step > 0 ? step : (max - min) / Math.max(1, count);
  let niceMin = Math.floor(min / safeStep) * safeStep;
  let niceMax = Math.ceil(max / safeStep) * safeStep;
  if (options.includeZero) {
    if (rawMin >= 0) niceMin = Math.max(0, niceMin);
    if (rawMax <= 0) niceMax = Math.min(0, niceMax);
  }
  if (!Number.isFinite(niceMin) || !Number.isFinite(niceMax) || niceMax <= niceMin) {
    return { min: 0, max: 1, ticks: [0, 1] };
  }
  const ticks: number[] = [];
  for (let v = niceMin; v <= niceMax + safeStep * 1e-6; v += safeStep) {
    ticks.push(Number(v.toFixed(10)));
  }
  if (!ticks.length) ticks.push(niceMin, niceMax);
  return { min: niceMin, max: niceMax, ticks };
}

export function scaleLinear(
  value: number,
  domainMin: number,
  domainMax: number,
  rangeMin: number,
  rangeMax: number,
): number {
  const span = domainMax - domainMin;
  if (!Number.isFinite(span) || span === 0) return rangeMin + (rangeMax - rangeMin) / 2;
  const ratio = clamp((value - domainMin) / span, 0, 1);
  return rangeMin + ratio * (rangeMax - rangeMin);
}

export function pathFromPoints(points: Array<[number, number]>, close = false): string {
  if (!points.length) return "";
  const body = points
    .map(([x, y], index) => `${index === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`)
    .join(" ");
  return close ? `${body} Z` : body;
}

export function truncateText(text: string, maxLength: number): string {
  const trimmed = (text || "").trim();
  if (trimmed.length <= maxLength) return trimmed;
  return `${trimmed.slice(0, Math.max(1, maxLength - 1))}…`;
}

export function polygonPoints(points: Array<[number, number]>): string {
  return points.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
}

export function stepIndexFromKey(key: string, current: number, length: number): number | null {
  if (length <= 0) return null;
  if (key === "ArrowRight" || key === "ArrowDown") return Math.min(length - 1, current + 1);
  if (key === "ArrowLeft" || key === "ArrowUp") return Math.max(0, current - 1);
  if (key === "Home") return 0;
  if (key === "End") return length - 1;
  return null;
}

/** 是否开启 prefers-reduced-motion。 */
export function usePrefersReducedMotion(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const read = () => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
    try {
      return window.matchMedia(query).matches;
    } catch {
      return false;
    }
  };
  const [reduced, setReduced] = useState<boolean>(read);
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return undefined;
    let media: MediaQueryList | null = null;
    try {
      media = window.matchMedia(query);
    } catch {
      return undefined;
    }
    if (!media) return undefined;
    setReduced(Boolean(media.matches));
    const handler = () => setReduced(Boolean(media?.matches));
    if (typeof media.addEventListener === "function") {
      media.addEventListener("change", handler);
      return () => media?.removeEventListener("change", handler);
    }
    if (typeof media.addListener === "function") {
      media.addListener(handler);
      return () => media?.removeListener(handler);
    }
    return undefined;
  }, []);
  return reduced;
}

export interface IndexHoverResult {
  activeIndex: number | null;
  setActiveIndex: (index: number | null) => void;
  overlayProps: {
    onFocus: () => void;
    onBlur: () => void;
    onMouseMove: (event: MouseEvent<SVGRectElement>) => void;
    onMouseLeave: (event: MouseEvent<SVGRectElement>) => void;
    onKeyDown: (event: KeyboardEvent<SVGRectElement>) => void;
  };
}

/** 单焦点覆盖层的索引交互：鼠标按坐标换算，键盘用方向键逐点浏览。 */
export function useIndexHover(count: number): IndexHoverResult {
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  useEffect(() => {
    setActiveIndex((current) => {
      if (current === null) return null;
      return Math.min(Math.max(0, current), Math.max(0, count - 1));
    });
  }, [count]);
  const overlayProps = useMemo(
    () => ({
      onFocus: () => setActiveIndex((current) => (current === null ? 0 : current)),
      onBlur: () => setActiveIndex(null),
      onMouseMove: (event: MouseEvent<SVGRectElement>) => {
        if (count <= 0) return;
        const rect = event.currentTarget.getBoundingClientRect();
        if (!rect.width) return;
        const ratio = clamp((event.clientX - rect.left) / rect.width, 0, 1);
        setActiveIndex(Math.round(ratio * (count - 1)));
      },
      onMouseLeave: (event: MouseEvent<SVGRectElement>) => {
        if (typeof document !== "undefined" && document.activeElement === event.currentTarget) return;
        setActiveIndex(null);
      },
      onKeyDown: (event: KeyboardEvent<SVGRectElement>) => {
        const next = stepIndexFromKey(event.key, activeIndex ?? 0, count);
        if (next === null) return;
        event.preventDefault();
        setActiveIndex(next);
      },
    }),
    [activeIndex, count],
  );
  return { activeIndex, setActiveIndex, overlayProps };
}

/** 将 [{name,value}] / 元组 / 字典统一成可渲染的分布数组。 */
export interface NormalizedDatum {
  name: string;
  value: number;
}

export function normalizeDistribution(
  input:
    | Array<{ name?: string; label?: string; value?: unknown } | [string, unknown]>
    | Record<string, unknown>
    | null
    | undefined,
): NormalizedDatum[] {
  if (!input) return [];
  const rawList: Array<{ name: string; value: unknown }> = [];
  if (Array.isArray(input)) {
    for (const item of input) {
      if (Array.isArray(item)) {
        rawList.push({ name: String(item[0] ?? ""), value: item[1] });
      } else if (item && typeof item === "object") {
        const record = item as { name?: string; label?: string; value?: unknown };
        rawList.push({ name: String(record.name ?? record.label ?? ""), value: record.value });
      }
    }
  } else if (typeof input === "object") {
    for (const [key, value] of Object.entries(input)) {
      rawList.push({ name: key, value });
    }
  }
  const out: NormalizedDatum[] = [];
  for (const row of rawList) {
    const value = toFiniteNumber(row.value);
    if (value === null) continue;
    const name = (row.name || "").trim();
    if (!name) continue;
    out.push({ name, value });
  }
  return out;
}
