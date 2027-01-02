/**
 * 统一数字与中文标签格式化（与 ria/report/formatting.py、ria/ui/display.py 同口径）。
 * 展示层禁止各视图自造格式化规则：金额走 formatMoney、比率走 formatPercent（0~1 → %）。
 */
import type { ComparisonRow, RangeValue, SourceRef } from "@/types/api";
import { LIVE_BADGE, MOCK_BADGE } from "@/utils/compliance";

/** 空值统一占位符 */
export const DASH = "—";

/** 语义色档位：与 Tag / Banner / MetricCard 的 tone 命名保持一致。 */
export type SemanticTone = "user" | "ok" | "warn" | "bad" | "info";

/* ------------------------------------------------------------------ */
/* 基础数值                                                           */
/* ------------------------------------------------------------------ */

function toNumber(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function group(value: number, digits: number): string {
  return value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/** 人民币金额：`¥305,000`（负数 `-¥10,851`）；空值显示 `—`。 */
export function formatMoney(
  value: number | null | undefined,
  options: { digits?: number; symbol?: boolean } = {},
): string {
  const num = toNumber(value);
  if (num === null) return DASH;
  const digits = options.digits ?? 0;
  const symbol = options.symbol !== false ? "¥" : "";
  const sign = num < 0 ? "-" : "";
  return `${sign}${symbol}${group(Math.abs(num), digits)}`;
}

/** 普通数值（千分位）。 */
export function formatNumber(value: number | null | undefined, digits = 1): string {
  const num = toNumber(value);
  if (num === null) return DASH;
  return group(num, digits);
}

/** 日客流人数：`86 人/日`。 */
export function formatPeople(value: number | null | undefined, digits = 0): string {
  const num = toNumber(value);
  if (num === null) return DASH;
  return `${group(num, digits)} 人/日`;
}

/** 回本周期（月）：`55.5 个月`；`null` 表示按当前参数不可回本。 */
export function formatMonths(value: number | null | undefined, digits = 1): string {
  const num = toNumber(value);
  if (num === null) return "不可回本";
  return `${group(num, digits)} 个月`;
}

/** 比率（0~1）→ 百分比：`0.096` → `9.6%`。 */
export function formatPercent(ratio: number | null | undefined, digits = 1): string {
  const num = toNumber(ratio);
  if (num === null) return DASH;
  return `${group(num * 100, digits)}%`;
}

/** 相对指数（非人数、非实时）：`96.4`。 */
export function formatIndex(value: number | null | undefined, digits = 1): string {
  const num = toNumber(value);
  if (num === null) return DASH;
  return group(num, digits);
}

/** 布尔 → 中文。 */
export function formatBoolean(value: unknown): string {
  if (value === true) return "是";
  if (value === false) return "否";
  return DASH;
}

/* ------------------------------------------------------------------ */
/* 区间（低 / 中 / 高）                                                */
/* ------------------------------------------------------------------ */

export type RangeKind = "money" | "people" | "months" | "ratio" | "number";

/** 按 `RangeValue.unit` 推断展示口径（与 display.range_kind 一致）。 */
export function rangeKind(range: RangeValue | null | undefined): RangeKind {
  const unit = (range?.unit || "").trim();
  if (unit === "元/月" || unit === "元") return "money";
  if (unit === "人/日") return "people";
  if (unit === "月") return "months";
  if (unit === "%") return "ratio";
  return "number";
}

function formatByKind(value: number, kind: RangeKind): string {
  switch (kind) {
    case "money":
      return formatMoney(value);
    case "people":
      return formatPeople(value);
    case "months":
      return formatMonths(value);
    case "ratio":
      return formatPercent(value);
    default:
      return formatNumber(value, 3);
  }
}

/** 区间文本：`低 ~ 高（中位 中）`；空值显示 `—`。 */
export function formatRange(
  range: RangeValue | null | undefined,
  kind?: RangeKind,
): string {
  if (!range) return DASH;
  const resolved = kind || rangeKind(range);
  const low = formatByKind(range.low, resolved);
  const base = formatByKind(range.base, resolved);
  const high = formatByKind(range.high, resolved);
  return `${low} ~ ${high}（中位 ${base}）`;
}

/** 区间跨度文本：`¥18,132 – ¥86,244`。 */
export function formatRangeSpan(
  range: RangeValue | null | undefined,
  kind?: RangeKind,
): string {
  if (!range) return DASH;
  const resolved = kind || rangeKind(range);
  return `${formatByKind(range.low, resolved)} – ${formatByKind(range.high, resolved)}`;
}

/* ------------------------------------------------------------------ */
/* 来源 / 状态 / 口径中文映射                                           */
/* ------------------------------------------------------------------ */

export const SOURCE_KIND_LABELS: Record<string, string> = {
  user: "用户输入",
  public: "公开资料",
  mcp: "位置数据（MCP）",
  benchmark: "行业基准",
  assumption: "模型假设",
};

export function formatSourceKind(kind: string | null | undefined): string {
  if (!kind) return SOURCE_KIND_LABELS.assumption;
  return SOURCE_KIND_LABELS[kind] || kind;
}

export function sourceKindTone(kind: string | null | undefined): SemanticTone {
  switch (kind) {
    case "user":
      return "user";
    case "mcp":
      return "ok";
    case "public":
      return "info";
    case "benchmark":
    case "assumption":
    default:
      return "warn";
  }
}

/** 完整来源标签：类型 + label + ［mock / 月份］（与 display.source_label 一致）。 */
export function formatSourceLabel(source: SourceRef | null | undefined): string {
  if (!source) return "未标注来源";
  const kindText = formatSourceKind(source.kind);
  const base = (source.label || "").trim();
  let text = base || kindText;
  if (base && base !== kindText && !base.startsWith(kindText)) {
    text = `${kindText}：${base}`;
  }
  const details: string[] = [];
  if (source.is_mock) details.push("示例数据（mock，非实时）");
  if (source.month) details.push(`月份 ${source.month}`);
  if (details.length) text = `${text}［${details.join("；")}］`;
  return text;
}

/** 简短来源类型标签（含 mock 标注）。 */
export function formatSourceTag(source: SourceRef | null | undefined): string {
  if (!source) return SOURCE_KIND_LABELS.assumption;
  const kindText = formatSourceKind(source.kind);
  return source.is_mock ? `${kindText}·示例数据（mock）` : kindText;
}

export const SLOT_STATUS_LABELS: Record<string, string> = {
  missing: "缺失",
  ai_inferred_unconfirmed: "AI 推断待确认",
  user_provided: "你填写",
  confirmed: "已确认",
  user: "你填写",
  ok: "已确认",
  pending: "AI 推断待确认",
};

export function formatSlotStatus(status: string | null | undefined): string {
  if (!status) return SLOT_STATUS_LABELS.missing;
  return SLOT_STATUS_LABELS[status] || status;
}

export function slotStatusTone(status: string | null | undefined): SemanticTone {
  switch (status) {
    case "confirmed":
    case "ok":
      return "ok";
    case "user_provided":
    case "user":
      return "user";
    case "ai_inferred_unconfirmed":
    case "pending":
      return "warn";
    case "missing":
    default:
      return "user";
  }
}

export const SEVERITY_LABELS: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
  info: "信息",
};

export function formatSeverity(severity: string | null | undefined): string {
  if (!severity) return DASH;
  return SEVERITY_LABELS[String(severity).toLowerCase()] || String(severity);
}

export function severityTone(severity: string | null | undefined): SemanticTone {
  switch (String(severity || "").toLowerCase()) {
    case "high":
      return "bad";
    case "medium":
      return "warn";
    case "low":
      return "ok";
    default:
      return "info";
  }
}

export const VERSION_STATUS_LABELS: Record<string, string> = {
  draft: "草稿",
  confirmed: "已确认",
  applied: "已应用",
};

export function formatVersionStatus(status: string | null | undefined): string {
  if (!status) return "未知状态";
  return VERSION_STATUS_LABELS[status] || status;
}

export function versionStatusTone(status: string | null | undefined): SemanticTone {
  switch (status) {
    case "confirmed":
      return "ok";
    case "applied":
      return "info";
    case "draft":
    default:
      return "warn";
  }
}

export const CALIBRATION_LABELS: Record<string, string> = {
  reference_store: "参考店校准",
  category_benchmark: "品类基准 × 相对热度（显式锚点）",
  peer_relative: "多候选点相对校准（peer_relative，半校准）",
  district_relative: "同行政区基准校准（district_relative，半校准）",
  uncalibrated: "未校准（缺少参考店与同口径基准）",
};

export function formatCalibration(value: string | null | undefined): string {
  if (!value) return "未知校准方式";
  return CALIBRATION_LABELS[value] || value;
}

export const GATE_STATUS_LABELS: Record<string, string> = {
  red_blocked: "🔴 红线拦截",
  amber_negotiate: "🟡 可谈判优化",
  blue_verify_first: "🔵 前置核实",
  green_conditional: "🟢 条件式通过",
};

export function formatGateStatus(status: string | null | undefined): string {
  if (!status) return DASH;
  return GATE_STATUS_LABELS[status] || status;
}

export function gateStatusTone(status: string | null | undefined): SemanticTone {
  switch (status) {
    case "red_blocked":
      return "bad";
    case "amber_negotiate":
      return "warn";
    case "blue_verify_first":
      return "info";
    case "green_conditional":
      return "ok";
    default:
      return "user";
  }
}

export const STORE_TYPE_LABELS: Record<string, string> = {
  mall: "商场店",
  community: "社区店",
  street: "街边店",
};

export function formatStoreType(value: string | null | undefined): string {
  if (!value) return "未指定";
  return STORE_TYPE_LABELS[value] || value;
}

export const DAY_TYPE_LABELS: Record<string, string> = {
  workday: "工作日",
  weekend: "周末",
  holiday: "节假日",
};

export function formatDayType(dayType: string | null | undefined): string {
  if (!dayType) return DASH;
  return DAY_TYPE_LABELS[dayType] || dayType;
}

export const REACH_MODE_LABELS: Record<string, string> = {
  walk: "步行",
  bike: "骑行",
  drive: "驾车",
};

export function formatReachMode(mode: string | null | undefined): string {
  if (!mode) return DASH;
  return REACH_MODE_LABELS[mode] || mode;
}

/** 数据源模式短标签（导航与徽标）：`示例数据 · 离线` / `实时 MCP`。 */
export function formatProviderMode(mode: string | null | undefined): string {
  return mode === "mcp" ? "实时 MCP" : "示例数据 · 离线";
}

/** 数据性质完整徽标：`示例数据（mock，非实时）` / `实时 MCP 数据`。 */
export function formatBadge(isMock: boolean | null | undefined, liveBadge?: string | null): string {
  if (isMock === false) return liveBadge || LIVE_BADGE;
  return MOCK_BADGE;
}

/* ------------------------------------------------------------------ */
/* 月份 / 时间                                                        */
/* ------------------------------------------------------------------ */

/** `YYYYMM` → `YYYY-MM`；非法输入原样返回或 `—`。 */
export function formatMonth(month: string | null | undefined): string {
  const raw = String(month || "").trim();
  if (!raw) return DASH;
  if (/^\d{6}$/.test(raw)) return `${raw.slice(0, 4)}-${raw.slice(4, 6)}`;
  return raw;
}

/** `YYYYMM` → `2026 年 09 月`。 */
export function formatMonthLabel(month: string | null | undefined): string {
  const raw = String(month || "").trim();
  if (/^\d{6}$/.test(raw)) return `${raw.slice(0, 4)} 年 ${raw.slice(4, 6)} 月`;
  return raw || DASH;
}

/** ISO 时间 → `YYYY-MM-DD HH:mm`（本地时区，非法输入原样返回）。 */
export function formatDateTime(iso: string | null | undefined): string {
  const raw = String(iso || "").trim();
  if (!raw) return DASH;
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/* ------------------------------------------------------------------ */
/* 通用值渲染（对比表 / 规则表）                                        */
/* ------------------------------------------------------------------ */

function isRangeValue(value: unknown): value is RangeValue {
  if (!value || typeof value !== "object") return false;
  const rv = value as Partial<RangeValue>;
  return (
    typeof rv.low === "number" && typeof rv.base === "number" && typeof rv.high === "number"
  );
}

/** 规则调整前后值：布尔→是/否，数值去尾零，空→—。 */
export function formatRuleValue(value: unknown): string {
  if (value === null || value === undefined) return DASH;
  if (typeof value === "boolean") return value ? "是" : "否";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return DASH;
    return formatNumber(value, 2).replace(/\.0+$/, "").replace(/(\.\d*?)0+$/, "$1");
  }
  return String(value);
}

/** 对比表单元格：区间 / 金额 / 月数 / 人客 / 列表 / 空值（与 comparison_value_text 一致）。 */
export function formatComparisonValue(row: ComparisonRow, value: unknown): string {
  if (isRangeValue(value)) return formatRange(value);
  if (value === null || value === undefined) {
    return row.key === "payback_months" ? "不可回本 / 无数据" : DASH;
  }
  if (typeof value === "boolean") return value ? "是" : "否";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return DASH;
    const unit = (row.unit || "").trim();
    if (unit === "元" || unit === "元/月") return formatMoney(value);
    if (unit === "月") return formatMonths(value);
    if (unit === "人/日") return formatPeople(value);
    return group(value, 2);
  }
  if (Array.isArray(value)) {
    const items = value.map((v) => String(v)).filter((v) => v.trim() !== "");
    return items.length ? items.join("；") : DASH;
  }
  return String(value);
}

/** 较基准差值文本（基准列显示「基准」）。 */
export function formatComparisonDelta(
  row: ComparisonRow,
  delta: number | null | undefined,
  index: number,
  baselineIndex = 0,
): string {
  if (index === baselineIndex && (delta === 0 || delta === null || delta === undefined)) {
    return "基准";
  }
  if (delta === null || delta === undefined || !Number.isFinite(delta)) return DASH;
  const value = Number(delta);
  const sign = value > 0 ? "+" : value < 0 ? "-" : "";
  const abs = Math.abs(value);
  const unit = (row.unit || "").trim();
  if (unit === "元" || unit === "元/月") return `${sign}${formatMoney(abs)}`;
  if (unit === "月") return `${sign}${group(abs, 1)} 个月`;
  if (unit === "人/日") return `${sign}${group(abs, 1)} 人/日`;
  return `${sign}${group(abs, 2)}`;
}
