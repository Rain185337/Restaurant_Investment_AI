/**
 * 02 点位与位置数据视图的纯展示辅助：
 * - 月份 / 表单输入校验（不含业务公式，规则阈值一律由后端与 meta.field_audit_rules 提供）
 * - 实地踩点表单 ↔ field_audit 原始字典的组装与回填
 * - 快照 display 的模块级缓存（工作区仅存 SiteSnapshot，切回本视图时复用结构化 display）
 */
import { ApiError } from "@/api/client";
import type {
  CostParams,
  FieldAuditPreview,
  LocationDisplay,
  SiteSnapshot,
} from "@/types/api";

/* ------------------------------------------------------------------ */
/* 实地踩点规则（/api/v1/meta 的 field_audit_rules）                    */
/* ------------------------------------------------------------------ */

export interface PropertyCheckSpec {
  label?: string;
  required_for?: string | string[];
  blocking?: boolean;
  note?: string;
  [key: string]: unknown;
}

export interface MicroExposureItemSpec {
  label?: string;
  hint?: string;
  [key: string]: unknown;
}

export interface MicroExposureConfig {
  weights?: Record<string, number>;
  items?: Record<string, MicroExposureItemSpec>;
  [key: string]: unknown;
}

export interface FieldAuditRules {
  property_checks?: Record<string, PropertyCheckSpec>;
  micro_exposure?: MicroExposureConfig;
  [key: string]: unknown;
}

export interface FieldAuditOption {
  value: string;
  label: string;
}

/** meta.field_audit_form（F1 在冻结字段之外附带的固定标签表，缺失时回退默认选项） */
export interface FieldAuditFormMeta {
  property_status_options?: FieldAuditOption[];
  mode_options?: FieldAuditOption[];
  relative_factor_options?: FieldAuditOption[];
}

export const DEFAULT_PROPERTY_STATUS_OPTIONS: FieldAuditOption[] = [
  { value: "unknown", label: "未核实" },
  { value: "pass", label: "通过" },
  { value: "fail_blocking", label: "不可整改硬伤" },
  { value: "fail_remediable", label: "可整改" },
];

export const DEFAULT_MODE_OPTIONS: FieldAuditOption[] = [
  { value: "auto", label: "自动判断" },
  { value: "footfall_funnel", label: "过路客流漏斗法" },
  { value: "competitor_ticket", label: "竞品小票对标法" },
];

export const DEFAULT_RELATIVE_FACTOR_OPTIONS: FieldAuditOption[] = [
  { value: "low", label: "0.70（保守）" },
  { value: "base", label: "0.85（默认）" },
  { value: "high", label: "1.00（不折算）" },
];

export function resolveStatusOptions(meta?: FieldAuditFormMeta | null): FieldAuditOption[] {
  return meta?.property_status_options?.length
    ? meta.property_status_options
    : DEFAULT_PROPERTY_STATUS_OPTIONS;
}

export function resolveModeOptions(meta?: FieldAuditFormMeta | null): FieldAuditOption[] {
  return meta?.mode_options?.length ? meta.mode_options : DEFAULT_MODE_OPTIONS;
}

export function resolveRelativeFactorOptions(
  meta?: FieldAuditFormMeta | null,
): FieldAuditOption[] {
  return meta?.relative_factor_options?.length
    ? meta.relative_factor_options
    : DEFAULT_RELATIVE_FACTOR_OPTIONS;
}

/* ------------------------------------------------------------------ */
/* 统计月份校验（与后端口径一致）                                        */
/* ------------------------------------------------------------------ */

export function validateMonth(raw: string): string | null {
  const value = String(raw ?? "").trim();
  if (!value) return "请填写统计月份：格式 YYYYMM（例如 202609）";
  if (!/^\d{6}$/.test(value)) {
    return `统计月份格式非法：'${value}'，应为 YYYYMM（例如 202609）`;
  }
  const monthNumber = Number(value.slice(4, 6));
  if (!Number.isFinite(monthNumber) || monthNumber < 1 || monthNumber > 12) {
    return `统计月份格式非法：'${value}'，月份需在 01–12 之间（例如 202609）`;
  }
  return null;
}

/* ------------------------------------------------------------------ */
/* 实地踩点表单状态                                                     */
/* ------------------------------------------------------------------ */

export interface AuditFormState {
  property_checks: Record<string, string>;
  micro_exposure: Record<string, string>;
  mode: string;
  daily_effective_footfall: string;
  competitor_daily_orders: string;
  relative_factor: string;
}

function microScoreText(value: unknown): string {
  const num = Number(value);
  if (!Number.isFinite(num) || num < 1) return "";
  return String(Math.round(num));
}

/** 从已保存的 field_audit（或空值）回填表单；键集合以 meta.field_audit_rules 为准。 */
export function formFromAudit(
  audit: Record<string, unknown> | null | undefined,
  rules: FieldAuditRules,
): AuditFormState {
  const propSpecs = rules.property_checks || {};
  const microWeights = rules.micro_exposure?.weights || {};
  const savedProps =
    audit && typeof audit.property_checks === "object" && audit.property_checks
      ? (audit.property_checks as Record<string, unknown>)
      : {};
  const savedMicro =
    audit && typeof audit.micro_exposure === "object" && audit.micro_exposure
      ? (audit.micro_exposure as Record<string, unknown>)
      : {};
  const property_checks: Record<string, string> = {};
  for (const key of Object.keys(propSpecs)) {
    const value = savedProps[key];
    property_checks[key] = typeof value === "string" && value ? value : "unknown";
  }
  const micro_exposure: Record<string, string> = {};
  for (const key of Object.keys(microWeights)) {
    micro_exposure[key] = microScoreText(savedMicro[key]);
  }
  const savedFootfall = audit?.daily_effective_footfall;
  const savedCompetitor = audit?.competitor_daily_orders;
  return {
    property_checks,
    micro_exposure,
    mode: typeof audit?.mode === "string" && audit.mode ? audit.mode : "auto",
    daily_effective_footfall:
      typeof savedFootfall === "number" || typeof savedFootfall === "string"
        ? String(savedFootfall)
        : "",
    competitor_daily_orders:
      typeof savedCompetitor === "number" || typeof savedCompetitor === "string"
        ? String(savedCompetitor)
        : "",
    relative_factor:
      typeof audit?.relative_factor === "string" && audit.relative_factor
        ? audit.relative_factor
        : "base",
  };
}

/** 表单 → 提交给 /location/field-audit/preview 的 raw_audit（只搬运输入，归一化与规则判定在后端）。 */
export function buildRawAuditPayload(form: AuditFormState): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  const property_checks: Record<string, string> = {};
  for (const [key, value] of Object.entries(form.property_checks)) {
    if (value && value !== "unknown") property_checks[key] = value;
  }
  if (Object.keys(property_checks).length) payload.property_checks = property_checks;

  const micro_exposure: Record<string, number> = {};
  for (const [key, value] of Object.entries(form.micro_exposure)) {
    const num = Number(value);
    if (Number.isFinite(num) && num >= 1) micro_exposure[key] = num;
  }
  if (Object.keys(micro_exposure).length) payload.micro_exposure = micro_exposure;

  if (form.mode && form.mode !== "auto") payload.mode = form.mode;

  const footfall = Number(form.daily_effective_footfall);
  if (Number.isFinite(footfall) && footfall > 0) {
    payload.daily_effective_footfall = footfall;
  }
  const competitor = Number(form.competitor_daily_orders);
  if (Number.isFinite(competitor) && competitor > 0) {
    payload.competitor_daily_orders = competitor;
    payload.relative_factor = form.relative_factor || "base";
  }
  return payload;
}

/* ------------------------------------------------------------------ */
/* 快照与参数的 field_audit 清理（与后端 apply_field_audit_* 同口径）     */
/* ------------------------------------------------------------------ */

export function stripFieldAudit(snapshot: SiteSnapshot): SiteSnapshot {
  const extra = { ...(snapshot.extra || {}) };
  delete extra.field_audit;
  return { ...snapshot, extra };
}

export function stripFieldAuditFromParams(params: CostParams): CostParams {
  const next: CostParams = { ...params };
  const extras = { ...(params.extras || {}) };
  delete extras.field_audit;
  if (Object.keys(extras).length) {
    next.extras = extras;
  } else {
    delete next.extras;
  }
  return next;
}

export function applyAuditLocally(
  snapshot: SiteSnapshot,
  audit: Record<string, unknown>,
): SiteSnapshot {
  return {
    ...snapshot,
    extra: { ...(snapshot.extra || {}), field_audit: { ...audit } },
  };
}

/* ------------------------------------------------------------------ */
/* 候选点位与错误辅助                                                   */
/* ------------------------------------------------------------------ */

export const MATCH_LABELS: Record<string, string> = {
  keyword: "关键词匹配",
  fallback: "无命中（回落全部示例点）",
  all: "全部示例点",
};

export function matchLabel(value: unknown): string {
  if (!value) return "—";
  const key = String(value);
  return MATCH_LABELS[key] || key;
}

export type LocErrorScope = "resolve" | "fetch";

export interface LocError {
  scope: LocErrorScope;
  message: string;
  hint?: string;
  status?: number;
  code?: string;
}

export function toLocError(scope: LocErrorScope, error: unknown): LocError {
  if (error instanceof ApiError) {
    return {
      scope,
      message: error.message,
      hint: error.hint,
      status: error.status,
      code: error.code,
    };
  }
  return {
    scope,
    message: error instanceof Error ? error.message : "位置数据服务暂时不可用，请稍后重试",
  };
}

/* ------------------------------------------------------------------ */
/* 快照 display 模块级缓存（工作区不保存 LocationDisplay）                */
/* ------------------------------------------------------------------ */

export interface SnapshotView {
  snapshot: SiteSnapshot;
  display: LocationDisplay;
  preview: FieldAuditPreview | null;
}

export interface SnapshotDisplayCacheEntry {
  display: LocationDisplay;
  preview: FieldAuditPreview | null;
}

const displayCache = new Map<string, SnapshotDisplayCacheEntry>();

function displayCacheKey(siteId: string, month?: string | null): string {
  return `${siteId}::${month || ""}`;
}

export function rememberSnapshotDisplay(
  siteId: string,
  month: string | null | undefined,
  display: LocationDisplay,
  preview: FieldAuditPreview | null,
): void {
  displayCache.set(displayCacheKey(siteId, month), { display, preview });
}

export function getSnapshotDisplay(
  siteId: string,
  month?: string | null,
): SnapshotDisplayCacheEntry | null {
  return displayCache.get(displayCacheKey(siteId, month)) ?? null;
}

/** 仅测试用：清空 display 缓存，避免用例间串数据。 */
export function clearSnapshotDisplayCache(): void {
  displayCache.clear();
}
