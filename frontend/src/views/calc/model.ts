/**
 * 03 测算与方案对比：本地表单模型与纯函数辅助。
 * 只负责把界面表单组装为 API 请求体（不重写任何财务公式）；
 * 全部数值与规则计算均由 /api/v1/calc/evaluate 后端编排完成。
 */
import type {
  MetaResponse,
  ReferenceStore,
  SiteSpec,
  SourceRef,
  TemplateMeta,
  TemplateSummaryRow,
} from "@/types/api";
import type { CalcOptionsState } from "@/store/workspace";
import type { WorkspaceState } from "@/store/workspace";

/** 表单状态：覆盖 P0 校准/招商核验 + P1 双渠道/淡旺季 + P2-2 租约/加盟合同开关。 */
export interface CalcForms {
  /* P0-1 参考店校准与多点位相对校准 */
  usePeer: boolean;
  useRef: boolean;
  refCustomers: number;
  refIndex: number;
  refAov: number;
  /* P0-4 招商宣称核验 */
  claimDaily: number;
  claimMonthly: number;
  claimPayback: number;
  /* P1-1 双渠道 / 产能上限 / 淡旺季 */
  channelEnabled: boolean;
  deliverySharePct: number;
  deliveryAovMultiplier: number;
  deliveryCommissionPct: number;
  packagingCostPerOrder: number;
  capAtCapacity: boolean;
  seasonEnabled: boolean;
  openingMonth: number;
  /* P2-2 租约与加盟合同生命周期 */
  leaseEnabled: boolean;
  franchiseEnabled: boolean;
  discountPct: number;
  leaseTerm: number;
  leaseDecoration: number;
  leaseRentFree: number;
  leaseEscalationPct: number;
  leasePctRentPct: number;
  leasePropertyFee: number;
  leaseRenewalFee: number;
  leaseRenovCost: number;
  leaseRenovCycle: number;
  leaseDepositRefundable: boolean;
  leaseFreeCoversProperty: boolean;
  frAuth: number;
  frRadius: number;
  frMarkupPp: number;
  frRenewalFee: number;
  frRenovCost: number;
  frRenovCycle: number;
  frDeposit: number;
  frDepositNonRefund: boolean;
}

type AnyRecord = Record<string, any>;

const asRecord = (value: unknown): AnyRecord =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as AnyRecord) : {};

const num = (value: unknown, fallback: number): number => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};

const round = (value: number, digits = 6): number => {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
};

const round1 = (value: number): number => round(value, 1);
const round2 = (value: number): number => round(value, 2);

/** 依据 meta 默认值（渠道默认参考 / 合同预填参考）生成初始表单；高级开关全部默认关闭。 */
export function defaultCalcForms(meta: MetaResponse | null): CalcForms {
  const channel = asRecord(meta?.channel_defaults_sample);
  const contractDefaults = asRecord(meta?.contract_defaults);
  const lease = asRecord(contractDefaults.lease);
  const franchise = asRecord(contractDefaults.franchise);
  return {
    usePeer: false,
    useRef: false,
    refCustomers: 0,
    refIndex: 0,
    refAov: 0,
    claimDaily: 0,
    claimMonthly: 0,
    claimPayback: 0,
    channelEnabled: false,
    deliverySharePct: round1(num(channel.default_delivery_share, 0.3) * 100),
    deliveryAovMultiplier: num(channel.delivery_aov_multiplier, 1.1),
    deliveryCommissionPct: round1(num(channel.delivery_commission_rate_default, 0.19) * 100),
    packagingCostPerOrder: num(channel.packaging_cost_per_order, 1.8),
    capAtCapacity: false,
    seasonEnabled: false,
    openingMonth: 4,
    leaseEnabled: false,
    franchiseEnabled: false,
    discountPct: round2(num(contractDefaults.discount_rate_annual, 0.08) * 100),
    leaseTerm: num(lease.lease_term_months, 36),
    leaseDecoration: num(lease.pre_open_decoration_months, 2),
    leaseRentFree: num(lease.rent_free_months, 1),
    leaseEscalationPct: round2(num(lease.annual_escalation_rate, 0.03) * 100),
    leasePctRentPct: round2(num(lease.percentage_rent_rate, 0) * 100),
    leasePropertyFee: num(lease.property_fee_per_month, 0),
    leaseRenewalFee: num(lease.annual_renewal_fee, 0),
    leaseRenovCost: num(lease.renovation_cost, 0),
    leaseRenovCycle: num(lease.mandatory_renovation_cycle_months, 0),
    leaseDepositRefundable: Boolean(lease.deposit_refundable_at_end ?? true),
    leaseFreeCoversProperty: Boolean(lease.rent_free_covers_property ?? true),
    frAuth: num(franchise.authorization_months, 36),
    frRadius: num(franchise.protection_radius_m, 500),
    frMarkupPp: round2(num(franchise.supply_chain_markup_pp, 0) * 100),
    frRenewalFee: num(franchise.annual_renewal_fee, 0),
    frRenovCost: num(franchise.renovation_cost, 0),
    frRenovCycle: num(franchise.mandatory_renovation_cycle_months, 0),
    frDeposit: num(franchise.franchise_deposit, 0),
    frDepositNonRefund: Boolean(franchise.deposit_non_refundable ?? false),
  };
}

/** 从工作区 calcOptions 恢复表单状态（跨视图切换不丢开关与合同输入）。 */
export function hydrateFormsFromOptions(
  base: CalcForms,
  options: CalcOptionsState,
): CalcForms {
  const next: CalcForms = { ...base, usePeer: Boolean(options.usePeer), useRef: Boolean(options.useRef) };
  const ref = asRecord(options.referenceStore);
  if (options.referenceStore) {
    next.refCustomers = num(ref.daily_customers, next.refCustomers);
    next.refIndex = num(ref.traffic_index, next.refIndex);
    next.refAov = num(ref.average_order_value, next.refAov);
  }
  const claim = asRecord(options.franchiseClaim);
  if (options.franchiseClaim) {
    next.claimDaily = num(claim.daily_customers, 0);
    next.claimMonthly = num(claim.monthly_revenue, 0);
    next.claimPayback = num(claim.payback_months, 0);
  }
  const channel = asRecord(options.channelModel);
  if (options.channelModel) {
    next.channelEnabled = Boolean(channel.enabled);
    next.capAtCapacity = Boolean(channel.cap_at_capacity);
    if (channel.delivery_share !== undefined) next.deliverySharePct = round1(num(channel.delivery_share, 0.3) * 100);
    if (channel.delivery_aov_multiplier !== undefined) next.deliveryAovMultiplier = num(channel.delivery_aov_multiplier, 1.1);
    if (channel.delivery_commission_rate !== undefined) next.deliveryCommissionPct = round1(num(channel.delivery_commission_rate, 0.19) * 100);
    if (channel.packaging_cost_per_order !== undefined) next.packagingCostPerOrder = num(channel.packaging_cost_per_order, 1.8);
  }
  const season = asRecord(options.seasonality);
  if (options.seasonality) {
    next.seasonEnabled = Boolean(season.enabled);
    next.openingMonth = num(season.opening_month, next.openingMonth);
  }
  const lease = asRecord(options.leaseContract);
  if (options.leaseContract) {
    next.leaseEnabled = Boolean(lease.enabled);
    next.leaseTerm = num(lease.lease_term_months, next.leaseTerm);
    next.leaseDecoration = num(lease.pre_open_decoration_months, next.leaseDecoration);
    next.leaseRentFree = num(lease.rent_free_months, next.leaseRentFree);
    if (lease.annual_escalation_rate !== undefined) next.leaseEscalationPct = round2(num(lease.annual_escalation_rate, 0.03) * 100);
    if (lease.percentage_rent_rate !== undefined) next.leasePctRentPct = round2(num(lease.percentage_rent_rate, 0) * 100);
    if (lease.property_fee_per_month !== undefined) next.leasePropertyFee = num(lease.property_fee_per_month, 0);
    if (lease.annual_renewal_fee !== undefined) next.leaseRenewalFee = num(lease.annual_renewal_fee, 0);
    if (lease.mandatory_renovation_cycle_months !== undefined) next.leaseRenovCycle = num(lease.mandatory_renovation_cycle_months, 0);
    if (lease.renovation_cost !== undefined) next.leaseRenovCost = num(lease.renovation_cost, 0);
    if (lease.deposit_refundable_at_end !== undefined) next.leaseDepositRefundable = Boolean(lease.deposit_refundable_at_end);
    if (lease.rent_free_covers_property !== undefined) next.leaseFreeCoversProperty = Boolean(lease.rent_free_covers_property);
    if (lease.discount_rate_annual !== undefined) next.discountPct = round2(num(lease.discount_rate_annual, 0.08) * 100);
  }
  const franchise = asRecord(options.franchiseContract);
  if (options.franchiseContract) {
    next.franchiseEnabled = Boolean(franchise.enabled);
    if (franchise.authorization_months !== undefined) next.frAuth = num(franchise.authorization_months, next.frAuth);
    if (franchise.protection_radius_m !== undefined) next.frRadius = num(franchise.protection_radius_m, next.frRadius);
    if (franchise.supply_chain_markup_pp !== undefined) next.frMarkupPp = round2(num(franchise.supply_chain_markup_pp, 0) * 100);
    if (franchise.mandatory_renovation_cycle_months !== undefined) next.frRenovCycle = num(franchise.mandatory_renovation_cycle_months, 0);
    if (franchise.renovation_cost !== undefined) next.frRenovCost = num(franchise.renovation_cost, 0);
    if (franchise.annual_renewal_fee !== undefined) next.frRenewalFee = num(franchise.annual_renewal_fee, 0);
    if (franchise.deposit_non_refundable !== undefined) next.frDepositNonRefund = Boolean(franchise.deposit_non_refundable);
    if (franchise.franchise_deposit !== undefined) next.frDeposit = num(franchise.franchise_deposit, 0);
  }
  return next;
}

/** 参考店校准输入 → ReferenceStore（需日客流 > 0 且指数 > 0，否则为 null）。 */
export function buildReferenceStore(forms: CalcForms): ReferenceStore | null {
  if (forms.refCustomers <= 0 || forms.refIndex <= 0) return null;
  return {
    daily_customers: forms.refCustomers,
    traffic_index: forms.refIndex,
    average_order_value: forms.refAov > 0 ? forms.refAov : null,
    store_name: "界面输入参考店",
    source: { kind: "user", label: "参考店校准参数（用户输入）" },
    note: "来自界面「参考店校准」输入；指数须与候选点同口径/同尺度",
  };
}

export function deriveFranchiseClaim(forms: CalcForms): Record<string, unknown> | null {
  const claim: Record<string, unknown> = {};
  if (forms.claimDaily > 0) claim.daily_customers = forms.claimDaily;
  if (forms.claimMonthly > 0) claim.monthly_revenue = forms.claimMonthly;
  if (forms.claimPayback > 0) claim.payback_months = forms.claimPayback;
  if (!Object.keys(claim).length) return null;
  claim.source_note = "界面输入（品牌方招商宣称口径）";
  return claim;
}

export function deriveChannelModel(forms: CalcForms): Record<string, unknown> | null {
  if (!forms.channelEnabled && !forms.capAtCapacity) return null;
  const model: Record<string, unknown> = {
    enabled: forms.channelEnabled,
    cap_at_capacity: forms.capAtCapacity,
  };
  if (forms.channelEnabled) {
    model.delivery_share = round(forms.deliverySharePct / 100, 6);
    model.delivery_aov_multiplier = forms.deliveryAovMultiplier;
    model.delivery_commission_rate = round(forms.deliveryCommissionPct / 100, 6);
    model.packaging_cost_per_order = forms.packagingCostPerOrder;
  }
  return model;
}

export function deriveSeasonality(forms: CalcForms): Record<string, unknown> | null {
  if (!forms.seasonEnabled) return null;
  const month = Math.min(12, Math.max(1, Math.trunc(forms.openingMonth || 1)));
  return { enabled: true, opening_month: month };
}

export function deriveLeaseContract(forms: CalcForms): Record<string, unknown> | null {
  if (!forms.leaseEnabled) return null;
  return {
    enabled: true,
    lease_term_months: forms.leaseTerm,
    pre_open_decoration_months: forms.leaseDecoration,
    rent_free_months: forms.leaseRentFree,
    annual_escalation_rate: forms.leaseEscalationPct / 100,
    percentage_rent_rate: forms.leasePctRentPct / 100,
    property_fee_per_month: forms.leasePropertyFee,
    annual_renewal_fee: forms.leaseRenewalFee,
    mandatory_renovation_cycle_months: forms.leaseRenovCycle,
    renovation_cost: forms.leaseRenovCost,
    deposit_refundable_at_end: forms.leaseDepositRefundable,
    rent_free_covers_property: forms.leaseFreeCoversProperty,
    discount_rate_annual: forms.discountPct / 100,
  };
}

export function deriveFranchiseContract(forms: CalcForms): Record<string, unknown> | null {
  if (!forms.franchiseEnabled) return null;
  return {
    enabled: true,
    authorization_months: forms.frAuth,
    protection_radius_m: forms.frRadius,
    supply_chain_markup_pp: forms.frMarkupPp / 100,
    mandatory_renovation_cycle_months: forms.frRenovCycle,
    renovation_cost: forms.frRenovCost,
    annual_renewal_fee: forms.frRenewalFee,
    deposit_non_refundable: forms.frDepositNonRefund,
    franchise_deposit: forms.frDeposit,
  };
}

/** 表单 → 工作区 calcOptions（跨视图持久化；P0/P1/P2 未启用时为 null/false）。 */
export function calcOptionsFromForms(forms: CalcForms): Partial<CalcOptionsState> {
  return {
    usePeer: forms.usePeer,
    useRef: forms.useRef,
    referenceStore: buildReferenceStore(forms),
    franchiseClaim: deriveFranchiseClaim(forms),
    channelModel: deriveChannelModel(forms),
    seasonality: deriveSeasonality(forms),
    leaseContract: deriveLeaseContract(forms),
    franchiseContract: deriveFranchiseContract(forms),
  };
}

/** EvaluateRequest 请求体（与 ria/api/schemas.py::EvaluateRequest 对齐）。 */
export interface EvaluatePayload {
  profile: Record<string, unknown>;
  params: Record<string, unknown>;
  snapshot?: Record<string, unknown>;
  reference_store?: Record<string, unknown>;
  use_peer: boolean;
  field_audit?: Record<string, unknown>;
  franchise_claim?: Record<string, unknown>;
  channel_model?: Record<string, unknown>;
  seasonality?: Record<string, unknown>;
  lease_contract?: Record<string, unknown>;
  franchise_contract?: Record<string, unknown>;
  defaults_confirmed: boolean;
  pending_fields: string[];
  include_monte_carlo: boolean;
  include_cashflow: boolean;
  include_lifecycle: boolean;
}

export function buildEvaluatePayload(
  state: Pick<
    WorkspaceState,
    "profile" | "params" | "snapshot" | "fieldAudit" | "defaultsConfirmed" | "pendingFields"
  >,
  forms: CalcForms,
): EvaluatePayload {
  const payload: EvaluatePayload = {
    profile: (state.profile ?? {}) as Record<string, unknown>,
    params: (state.params ?? {}) as Record<string, unknown>,
    use_peer: forms.usePeer,
    defaults_confirmed: Boolean(state.defaultsConfirmed),
    pending_fields: state.pendingFields ?? [],
    include_monte_carlo: true,
    include_cashflow: true,
    include_lifecycle: true,
  };
  if (state.snapshot) payload.snapshot = state.snapshot as unknown as Record<string, unknown>;
  if (state.fieldAudit) payload.field_audit = state.fieldAudit;
  if (forms.useRef) {
    const refStore = buildReferenceStore(forms);
    if (refStore) payload.reference_store = refStore as unknown as Record<string, unknown>;
  }
  const claim = deriveFranchiseClaim(forms);
  if (claim) payload.franchise_claim = claim;
  const channel = deriveChannelModel(forms);
  if (channel) payload.channel_model = channel;
  const season = deriveSeasonality(forms);
  if (season) payload.seasonality = season;
  const lease = deriveLeaseContract(forms);
  if (lease) payload.lease_contract = lease;
  const franchise = deriveFranchiseContract(forms);
  if (franchise) payload.franchise_contract = franchise;
  return payload;
}

/** 候选点位去重（按 id）。 */
export function dedupeSites(...lists: Array<SiteSpec[] | null | undefined>): SiteSpec[] {
  const out: SiteSpec[] = [];
  const seen = new Set<string>();
  for (const list of lists) {
    for (const site of list ?? []) {
      if (!site || !site.id || seen.has(site.id)) continue;
      seen.add(site.id);
      out.push(site);
    }
  }
  return out;
}

/** 数据来源去重（kind + label + month + tool + mock）。 */
export function dedupeSources(...lists: Array<SourceRef[] | null | undefined>): SourceRef[] {
  const out: SourceRef[] = [];
  const seen = new Set<string>();
  for (const list of lists) {
    for (const source of list ?? []) {
      if (!source) continue;
      const key = [
        source.kind ?? "",
        source.label ?? "",
        source.month ?? "",
        source.tool ?? "",
        source.is_mock ? "mock" : "live",
      ].join("|");
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(source);
    }
  }
  return out;
}

/** 模板要点行归一化：[[要点, 内容]] 或 {label, value}[]。 */
export function normalizeSummaryRows(
  rows: Array<string[] | TemplateSummaryRow> | null | undefined,
): TemplateSummaryRow[] {
  const out: TemplateSummaryRow[] = [];
  for (const row of rows ?? []) {
    if (Array.isArray(row)) {
      if (row.length >= 2) out.push({ label: String(row[0] ?? ""), value: String(row[1] ?? "") });
    } else if (row && typeof row === "object") {
      out.push({ label: String(row.label ?? ""), value: String(row.value ?? "") });
    }
  }
  return out;
}

/** 合并模板来源：优先 /meta 的 templates，其次 /calc/templates。 */
export function mergeTemplates(
  metaTemplates: TemplateMeta[] | null | undefined,
  fetched: TemplateMeta[] | null | undefined,
): TemplateMeta[] {
  if (Array.isArray(metaTemplates) && metaTemplates.length) return metaTemplates;
  return Array.isArray(fetched) ? fetched : [];
}

/** 取当前展示点位（快照优先，其次工作区 currentSite）。 */
export function currentSiteOf(
  snapshotSite: SiteSpec | null | undefined,
  currentSite: SiteSpec | null | undefined,
): SiteSpec | null {
  return snapshotSite ?? currentSite ?? null;
}
