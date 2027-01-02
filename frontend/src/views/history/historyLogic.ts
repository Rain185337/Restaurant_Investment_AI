/**
 * 05 版本历史视图的纯函数辅助：谱系标签、四维归因表行、实绩表单默认值与提交校验。
 * 只做展示文案与表单序列化，不重写任何财务公式（归因分解与校准系数全部来自后端）。
 */
import type {
  ActualAttribution,
  ActualsReviewResult,
  PlanVersion,
  PlanVersionSummary,
  ReferenceStore,
} from "@/types/api";
import {
  DASH,
  formatCalibration,
  formatMoney,
  formatMonths,
  formatNumber,
  formatPeople,
  formatPercent,
  formatStoreType,
} from "@/utils/format";

/* ------------------------------------------------------------------ */
/* 数值读取                                                            */
/* ------------------------------------------------------------------ */

export function asNumber(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/* ------------------------------------------------------------------ */
/* 版本谱系标签                                                        */
/* ------------------------------------------------------------------ */

/**
 * 版本摘要（`/api/v1/plans` 的 `all_versions[].version` 形状）：
 * 冻结契约 `PlanVersionSummary` 之外，后端还附带以下展示字段。
 */
export type VersionSummary = PlanVersionSummary & {
  display_name?: string;
  status_label?: string;
  summary?: string;
  site_name?: string;
  defaults_used?: boolean | null;
  defaults_badge?: string;
  initial_investment?: number | null;
  monthly_net_profit?: number | null;
  payback_months?: number | null;
  plan_name?: string;
};

export function versionLabel(version: {
  label?: string | null;
  display_name?: string | null;
  version_no?: number | null;
}): string {
  const explicit = (version.label || "").trim();
  if (explicit) return explicit;
  const display = (version.display_name || "").trim();
  if (display) return display;
  return version.version_no ? `版本 v${version.version_no}` : "未命名版本";
}

/**
 * `parent_version_id` → 中文谱系标签：能解析到父版本时给出 `回退来源：v2 · 社区店方案`，
 * 缺失父记录或初始版本时分别给出可追溯说明。
 */
export function parentSourceLabel(
  parentId: string | null | undefined,
  versions: { version_id: string; version_no?: number | null; label?: string | null }[],
): string {
  const id = (parentId || "").trim();
  if (!id) return "初始版本（无父版本）";
  const parent = versions.find((item) => item.version_id === id);
  if (!parent) return `回退来源：${id}（历史记录缺失）`;
  const label = (parent.label || "").trim();
  return `回退来源：v${parent.version_no ?? "?"}${label ? ` · ${label}` : ""}`;
}

/* ------------------------------------------------------------------ */
/* 预测 vs 实绩四维利润偏差归因                                         */
/* ------------------------------------------------------------------ */

export const BIAS_DIRECTION_LABELS: Record<string, string> = {
  aligned: "基本一致",
  over_predicted: "模型高估（实绩低于预测）",
  under_predicted: "模型低估（实绩高于预测）",
};

export function biasDirectionLabel(direction: string | null | undefined): string {
  if (!direction) return DASH;
  return BIAS_DIRECTION_LABELS[direction] || direction;
}

export interface AttributionRow {
  key: string;
  metric: string;
  predicted: string;
  actual: string;
  delta: string;
}

/** 预测 vs 实绩四维（客流/客单价/变动成本率/固定成本）+ 营收结构 + 闭合项归因表行。 */
export function attributionRows(latest: ActualAttribution | null | undefined): AttributionRow[] {
  if (!latest) return [];
  const record = latest as Record<string, unknown>;
  const residual = asNumber(record.identity_residual);
  const closed = Boolean(record.closed);
  const within = Boolean(record.within_predicted_interval);
  const interval = (latest.predicted_revenue_interval || {}) as { low?: unknown; high?: unknown };
  const actual = (latest.actual || {}) as Record<string, unknown>;
  const money = (value: unknown) => formatMoney(asNumber(value));
  return [
    {
      key: "profit",
      metric: "月净利（元）",
      predicted: money(latest.predicted_profit),
      actual: money(latest.actual_profit),
      delta: `${money(latest.profit_error)}（${biasDirectionLabel(latest.bias_direction)}）`,
    },
    {
      key: "customers",
      metric: "客流与营业天数贡献",
      predicted: DASH,
      actual: DASH,
      delta: money(latest.delta_customers),
    },
    { key: "aov", metric: "客单价贡献", predicted: DASH, actual: DASH, delta: money(latest.delta_aov) },
    {
      key: "variable_cost_rate",
      metric: "变动成本率贡献",
      predicted: DASH,
      actual: DASH,
      delta: money(latest.delta_variable_cost_rate),
    },
    {
      key: "fixed_cost",
      metric: "固定成本贡献",
      predicted: DASH,
      actual: DASH,
      delta: money(latest.delta_fixed_cost),
    },
    {
      key: "revenue_structure",
      metric: "营收结构贡献",
      predicted: DASH,
      actual: DASH,
      delta: money(latest.delta_revenue_structure),
    },
    {
      key: "consistency",
      metric: "口径闭合调整项",
      predicted: DASH,
      actual: DASH,
      delta: money(latest.delta_consistency),
    },
    {
      key: "identity",
      metric: "恒等式残差 / 是否闭合",
      predicted: DASH,
      actual: DASH,
      delta: `${(residual ?? 0).toFixed(6)} 元 / ${closed ? "闭合" : "需检查"}`,
    },
    {
      key: "interval",
      metric: "营收是否落在预测区间",
      predicted: `${money(interval.low)} ~ ${money(interval.high)}`,
      actual: money(actual.monthly_revenue),
      delta: within ? "是" : "否",
    },
  ];
}

export interface KeyValueRow {
  key: string;
  label: string;
  value: string;
}

/** 经验贝叶斯自校准建议卡表行（默认不自动生效，需显式确认）。 */
export function empiricalRows(
  empirical: ActualsReviewResult["empirical"] | null | undefined,
): KeyValueRow[] {
  if (!empirical) return [];
  const record = empirical as Record<string, unknown>;
  const n = asNumber(record.n) ?? 0;
  const medianRatio = asNumber(record.median_ratio);
  const suggested = asNumber(record.suggested_factor) ?? 1;
  const clampMin = asNumber(record.clamp_min);
  const clampMax = asNumber(record.clamp_max);
  const clampText =
    clampMin !== null && clampMax !== null ? `（夹紧 [${clampMin}, ${clampMax}]）` : "";
  const applied = Boolean(record.applied);
  const effective = asNumber(record.effective_factor) ?? 1;
  return [
    { key: "n", label: "同品类样本数", value: `${n} 条（有效比值）` },
    {
      key: "median_ratio",
      label: "实绩/预测比值中位数",
      value: medianRatio !== null ? formatNumber(medianRatio, 4) : DASH,
    },
    {
      key: "suggested_factor",
      label: "收缩后建议系数",
      value: `${formatNumber(suggested, 4)}${clampText}`,
    },
    {
      key: "applied",
      label: "是否自动生效",
      value: applied
        ? `已按用户显式确认生效（effective_factor=${formatNumber(effective, 4)}，仅本次会话展示）`
        : "未生效（默认不自动生效）",
    },
  ];
}

/** 「我的真实参考店」预览表行。 */
export function referenceStoreRows(
  reference: ReferenceStore | null | undefined,
): KeyValueRow[] {
  if (!reference) return [];
  return [
    { key: "store_name", label: "参考店名称", value: reference.store_name || DASH },
    {
      key: "daily_customers",
      label: "日均客流（近稳态月均值）",
      value: formatPeople(asNumber(reference.daily_customers), 2),
    },
    {
      key: "aov",
      label: "客单价",
      value: formatMoney(asNumber(reference.average_order_value), { digits: 2 }),
    },
    { key: "monthly_revenue", label: "月营收", value: formatMoney(asNumber(reference.monthly_revenue)) },
    { key: "traffic_index", label: "同口径客流指数", value: formatNumber(asNumber(reference.traffic_index), 2) },
    { key: "note", label: "说明", value: reference.note || DASH },
  ];
}

/* ------------------------------------------------------------------ */
/* 版本摘要 / 详情行                                                    */
/* ------------------------------------------------------------------ */

export const CONFIRM_ACTION_LABELS: Record<string, string> = {
  confirm: "确认",
  edit: "编辑确认",
  reject: "拒绝",
  apply: "应用",
};

export function confirmActionLabel(action: string | null | undefined): string {
  if (!action) return "记录";
  return CONFIRM_ACTION_LABELS[action] || action;
}

/** 成本参数来源徽标（示例默认值未核对 / 已核对 / 未标注），口径与 `display.defaults_badge` 一致。 */
export function defaultsBadgeText(version: PlanVersion | null | undefined): string {
  const paramsExtras = (version?.params?.extras ?? null) as Record<string, unknown> | null;
  const snapshotExtras = ((version?.calc?.params_snapshot ?? {}) as Record<string, unknown>)
    .extras as Record<string, unknown> | undefined;
  const hasFlag = (record: Record<string, unknown> | null | undefined) =>
    Boolean(record) && Object.prototype.hasOwnProperty.call(record, "defaults_used");
  if (hasFlag(paramsExtras)) {
    return paramsExtras?.defaults_used ? "示例默认值（成本参数未核对）" : "成本参数已核对";
  }
  if (hasFlag(snapshotExtras)) {
    return snapshotExtras?.defaults_used ? "示例默认值（成本参数未核对）" : "成本参数已核对";
  }
  return "未标注";
}

/** 版本是否标记为使用示例默认值（未核对实际报价）。 */
export function defaultsUsedFlag(version: PlanVersion | null | undefined): boolean | null {
  const paramsExtras = (version?.params?.extras ?? null) as Record<string, unknown> | null;
  const snapshotExtras = ((version?.calc?.params_snapshot ?? {}) as Record<string, unknown>)
    .extras as Record<string, unknown> | undefined;
  if (paramsExtras && Object.prototype.hasOwnProperty.call(paramsExtras, "defaults_used")) {
    return Boolean(paramsExtras.defaults_used);
  }
  if (snapshotExtras && Object.prototype.hasOwnProperty.call(snapshotExtras, "defaults_used")) {
    return Boolean(snapshotExtras.defaults_used);
  }
  return null;
}

export function versionMetricsText(version: VersionSummary): string {
  const initial = formatMoney(asNumber(version.initial_investment));
  const profit = formatMoney(asNumber(version.monthly_net_profit));
  const payback = formatMonths(asNumber(version.payback_months));
  return `初始投入 ${initial} ｜ 月净利 ${profit} ｜ 回本 ${payback}`;
}

type ParamKind = "money" | "ratio" | "number" | "text" | "store_type";

const PARAM_FIELDS: { key: string; label: string; kind: ParamKind }[] = [
  { key: "brand_name", label: "品牌名", kind: "text" },
  { key: "store_type", label: "店型", kind: "store_type" },
  { key: "store_area", label: "门店面积", kind: "number" },
  { key: "employees", label: "员工人数", kind: "number" },
  { key: "monthly_rent", label: "月租金", kind: "money" },
  { key: "deposit_months", label: "押金月数", kind: "number" },
  { key: "decoration_cost_per_sqm", label: "装修单价", kind: "money" },
  { key: "equipment_cost", label: "设备投入", kind: "money" },
  { key: "initial_material_cost", label: "首批备货", kind: "money" },
  { key: "other_initial_cost", label: "其他一次性投入", kind: "money" },
  { key: "transfer_fee", label: "转让费", kind: "money" },
  { key: "franchise_fee", label: "加盟费", kind: "money" },
  { key: "franchise_deposit", label: "加盟保证金", kind: "money" },
  { key: "design_fee", label: "设计费", kind: "money" },
  { key: "training_fee", label: "培训费", kind: "money" },
  { key: "license_fee", label: "证照费用", kind: "money" },
  { key: "opening_marketing_cost", label: "开业营销费用", kind: "money" },
  { key: "software_system_cost", label: "软件系统费用", kind: "money" },
  { key: "working_capital", label: "流动资金", kind: "money" },
  { key: "average_salary", label: "人均月薪", kind: "money" },
  { key: "daily_customers", label: "日客流", kind: "number" },
  { key: "average_order_value", label: "客单价", kind: "money" },
  { key: "material_cost_ratio", label: "食材成本率", kind: "ratio" },
  { key: "monthly_utilities", label: "月水电", kind: "money" },
  { key: "monthly_other_cost", label: "月其他费用", kind: "money" },
  { key: "tax_rate", label: "税率", kind: "ratio" },
  { key: "monthly_marketing", label: "月营销费用", kind: "money" },
  { key: "platform_commission_rate", label: "平台佣金率", kind: "ratio" },
  { key: "monthly_maintenance", label: "月维护费用", kind: "money" },
  { key: "monthly_packaging", label: "月包装费用", kind: "money" },
  { key: "monthly_insurance", label: "月保险费用", kind: "money" },
  { key: "monthly_manager_cost", label: "月店长成本", kind: "money" },
  { key: "franchise_royalty_rate", label: "加盟抽成率", kind: "ratio" },
  { key: "operating_days_per_month", label: "月营业天数", kind: "number" },
  { key: "ramp_months", label: "爬坡月数", kind: "number" },
  { key: "ramp_start_ratio", label: "爬坡起始比率", kind: "ratio" },
  { key: "depreciation_months", label: "折旧月数", kind: "number" },
  { key: "budget", label: "预算上限", kind: "money" },
  { key: "optimistic_traffic_multiplier", label: "乐观客流倍数", kind: "number" },
  { key: "optimistic_material_delta", label: "乐观食材成本变动", kind: "ratio" },
  { key: "pessimistic_traffic_multiplier", label: "悲观客流倍数", kind: "number" },
  { key: "pessimistic_material_delta", label: "悲观食材成本变动", kind: "ratio" },
];

function formatParamValue(kind: ParamKind, value: unknown): string {
  if (kind === "text") return String(value);
  if (kind === "store_type") return formatStoreType(String(value));
  const num = asNumber(value);
  if (num === null) return DASH;
  if (kind === "money") return formatMoney(num, { digits: Number.isInteger(num) ? 0 : 2 });
  if (kind === "ratio") return formatPercent(num);
  return formatNumber(num, 2);
}

/** 版本成本参数详情行（仅渲染有值的字段，标签优先取 `/meta` 的 `param_field_meta`）。 */
export function paramDetailRows(
  params: Record<string, unknown> | null | undefined,
  fieldMeta?: Record<string, { label?: string }> | null,
): KeyValueRow[] {
  if (!params) return [];
  const rows: KeyValueRow[] = [];
  for (const field of PARAM_FIELDS) {
    const value = params[field.key];
    if (value === null || value === undefined || value === "") continue;
    const label = fieldMeta?.[field.key]?.label || field.label;
    rows.push({
      key: field.key,
      label,
      value: formatParamValue(field.kind, value),
    });
  }
  return rows;
}

/** 版本测算摘要行（数值全部来自后端已保存的 CalcResult，不在前端重算）。 */
export function calcDetailRows(calc: PlanVersion["calc"]): KeyValueRow[] {
  if (!calc) return [];
  return [
    { key: "initial", label: "初始投入", value: formatMoney(asNumber(calc.total_initial_investment)) },
    { key: "revenue", label: "月营收（稳态）", value: formatMoney(asNumber(calc.monthly_revenue)) },
    { key: "cost", label: "月总成本（稳态）", value: formatMoney(asNumber(calc.monthly_total_cost)) },
    { key: "profit", label: "月净利（稳态）", value: formatMoney(asNumber(calc.monthly_net_profit)) },
    { key: "payback", label: "静态回本", value: formatMonths(asNumber(calc.payback_months)) },
    {
      key: "cumulative_payback",
      label: "累计回本",
      value: formatMonths(asNumber(calc.cumulative_payback_month)),
    },
    {
      key: "break_even_customers",
      label: "保本日客流",
      value: formatPeople(asNumber(calc.break_even_daily_customers)),
    },
    {
      key: "break_even_revenue",
      label: "保本月营收",
      value: formatMoney(asNumber(calc.break_even_monthly_revenue)),
    },
  ];
}

/** 版本营收预估行：校准方式 + 数据性质 + 月营收区间。 */
export function revenueDetailRows(revenue: PlanVersion["revenue"]): KeyValueRow[] {
  if (!revenue) return [];
  const rows: KeyValueRow[] = [
    { key: "calibration", label: "校准方式", value: formatCalibration(revenue.calibration) },
    {
      key: "mock",
      label: "数据性质",
      value: revenue.is_mock === false ? "实时 MCP 数据" : "示例数据（mock，非实时）",
    },
  ];
  if (revenue.daily_customers) {
    rows.push({
      key: "daily_customers",
      label: "日客流区间",
      value: formatPeople(asNumber(revenue.daily_customers.base)),
    });
  }
  if (revenue.monthly_revenue) {
    rows.push({
      key: "monthly_revenue",
      label: "月营收区间",
      value: `${formatMoney(asNumber(revenue.monthly_revenue.low))} ~ ${formatMoney(
        asNumber(revenue.monthly_revenue.high),
      )}（中位 ${formatMoney(asNumber(revenue.monthly_revenue.base))}）`,
    });
  }
  return rows;
}

/* ------------------------------------------------------------------ */
/* P2-3 月度实绩表单                                                   */
/* ------------------------------------------------------------------ */

export interface ActualFormValues {
  month: string;
  operatingDays: string;
  dailyCustomers: string;
  aov: string;
  monthlyRevenue: string;
  monthlyTotalCost: string;
  monthlyNetProfit: string;
  fixedCost: string;
  materialCost: string;
  deliveryPercent: string;
  notes: string;
}

const roundTo = (value: number, digits: number): string => {
  const factor = 10 ** digits;
  return String(Math.round(value * factor) / factor);
};

/** 实绩表单默认值：以该版本的预测结果作起点（全部可编辑，用户须按 POS/账单核实）。 */
export function defaultActualForm(
  version: PlanVersion | null,
  fallbackMonth: string,
): ActualFormValues {
  const calc = version?.calc ?? null;
  const revenue = version?.revenue ?? null;
  const snapshot = (calc?.params_snapshot ?? {}) as Record<string, unknown>;
  const customers =
    asNumber(revenue?.daily_customers?.base) ?? asNumber(snapshot.daily_customers) ?? 0;
  const aov = asNumber(revenue?.average_order_value?.base) ?? asNumber(snapshot.average_order_value) ?? 0;
  return {
    month: (version?.snapshot?.month || fallbackMonth || "").trim(),
    operatingDays: "30",
    dailyCustomers: roundTo(customers, 1),
    aov: roundTo(aov, 2),
    monthlyRevenue: roundTo(asNumber(calc?.monthly_revenue) ?? 0, 0),
    monthlyTotalCost: roundTo(asNumber(calc?.monthly_total_cost) ?? 0, 0),
    monthlyNetProfit: roundTo(asNumber(calc?.monthly_net_profit) ?? 0, 0),
    fixedCost: "",
    materialCost: "",
    deliveryPercent: "",
    notes: "",
  };
}

export interface ActualPayload {
  month: string;
  operating_days: number;
  actual_daily_customers: number;
  actual_aov: number;
  actual_monthly_revenue: number;
  actual_monthly_total_cost: number;
  actual_monthly_net_profit: number;
  actual_fixed_cost?: number;
  actual_material_cost?: number;
  actual_delivery_share?: number;
  notes: string;
  replace: boolean;
}

/** 表单 → `POST /versions/{id}/actuals` 请求体；校验失败返回中文错误（不静默丢弃）。 */
export function buildActualPayload(
  values: ActualFormValues,
  replace: boolean,
): { payload?: ActualPayload; error?: string } {
  const month = values.month.trim();
  const monthNo = Number(month.slice(4));
  if (!/^\d{6}$/.test(month) || monthNo < 1 || monthNo > 12) {
    return { error: "请填写 6 位统计月份（YYYYMM，例如 202610）" };
  }

  const requiredFields: { label: string; text: string; key: string }[] = [
    { key: "operating", label: "营业天数", text: values.operatingDays },
    { key: "customers", label: "实际日客流", text: values.dailyCustomers },
    { key: "aov", label: "实际客单价", text: values.aov },
    { key: "revenue", label: "实际月营收", text: values.monthlyRevenue },
    { key: "cost", label: "实际月总成本", text: values.monthlyTotalCost },
    { key: "profit", label: "实际月净利", text: values.monthlyNetProfit },
  ];
  const numbers: Record<string, number> = {};
  for (const field of requiredFields) {
    const raw = field.text.trim();
    const parsed = raw === "" ? null : Number(raw);
    if (parsed === null || !Number.isFinite(parsed)) {
      return { error: `「${field.label}」请填写数字` };
    }
    numbers[field.key] = parsed;
  }
  if (numbers.operating <= 0) return { error: "「营业天数」需大于 0" };
  const nonNegative: { key: string; label: string }[] = [
    { key: "customers", label: "实际日客流" },
    { key: "aov", label: "实际客单价" },
    { key: "revenue", label: "实际月营收" },
    { key: "cost", label: "实际月总成本" },
  ];
  for (const field of nonNegative) {
    if (numbers[field.key] < 0) return { error: `「${field.label}」不能为负数` };
  }

  const optionalNumber = (text: string, label: string): { value?: number; error?: string } => {
    const raw = text.trim();
    if (raw === "") return {};
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return { error: `「${label}」请填写数字` };
    if (parsed < 0) return { error: `「${label}」不能为负数` };
    return { value: parsed };
  };
  const fixed = optionalNumber(values.fixedCost, "实际固定成本");
  if (fixed.error) return { error: fixed.error };
  const material = optionalNumber(values.materialCost, "实际食材成本");
  if (material.error) return { error: material.error };

  let deliveryShare: number | undefined;
  const pctRaw = values.deliveryPercent.trim();
  if (pctRaw !== "") {
    const pct = Number(pctRaw);
    if (!Number.isFinite(pct)) return { error: "「实际外卖占比（%）」请填写数字" };
    if (pct < 0 || pct > 100) return { error: "「实际外卖占比（%）」需在 0 ~ 100 之间" };
    deliveryShare = pct / 100;
  }

  const payload: ActualPayload = {
    month,
    operating_days: numbers.operating,
    actual_daily_customers: numbers.customers,
    actual_aov: numbers.aov,
    actual_monthly_revenue: numbers.revenue,
    actual_monthly_total_cost: numbers.cost,
    actual_monthly_net_profit: numbers.profit,
    notes: values.notes.trim(),
    replace,
  };
  if (fixed.value !== undefined) payload.actual_fixed_cost = fixed.value;
  if (material.value !== undefined) payload.actual_material_cost = material.value;
  if (deliveryShare !== undefined) payload.actual_delivery_share = deliveryShare;
  return { payload };
}
