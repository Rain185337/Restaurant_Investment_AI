/**
 * 冻结前端 TS 契约 —— 与 ria/api/schemas.py 及 ria/contracts.py 序列化结构一一对应。
 * 任何字段调整需走「接口变更申请」；视图层不得绕过本契约自造字段。
 */

export type ViewKey = "dialogue" | "location" | "calc" | "report" | "history";
export type ProviderMode = "mock" | "mcp";
export type Severity = "high" | "medium" | "low" | string;

/* ------------------------------------------------------------------ */
/* 领域契约（ria/contracts.py）                                         */
/* ------------------------------------------------------------------ */

export interface SourceRef {
  kind: "user" | "public" | "mcp" | "benchmark" | "assumption" | string;
  label: string;
  url?: string | null;
  retrieved_at?: string | null;
  month?: string | null;
  tool?: string | null;
  params?: Record<string, unknown>;
  note?: string | null;
  is_mock?: boolean;
}

export interface RangeValue {
  low: number;
  base: number;
  high: number;
  unit?: string;
  source?: SourceRef | null;
  note?: string;
}

export interface Assumption {
  text: string;
  source: SourceRef;
  field?: string;
  value?: unknown;
  unit?: string;
  note?: string;
}

export interface ReferenceStore {
  daily_customers?: number | null;
  traffic_index?: number | null;
  average_order_value?: number | null;
  monthly_revenue?: number | null;
  monthly_rent?: number | null;
  store_name?: string;
  city?: string;
  month?: string | null;
  source?: SourceRef | null;
  note?: string;
}

export interface UserProfile {
  budget?: number | null;
  city?: string | null;
  business_district?: string | null;
  category?: string | null;
  brand?: string | null;
  store_type?: string | null;
  area_sqm?: number | null;
  experience?: string | null;
  involvement?: string | null;
  risk_preference?: string | null;
  franchise_fee?: number | null;
  monthly_rent?: number | null;
  average_salary?: number | null;
  reference_store?: ReferenceStore | null;
  extra?: Record<string, unknown>;
}

export interface SiteSpec {
  id: string;
  name?: string;
  type?: string;
  address?: string;
  longitude?: number | null;
  latitude?: number | null;
  aoi_id?: string | null;
  adcode?: string | null;
  radius_m?: number | null;
  wkt?: string | null;
  month?: string | null;
  city?: string | null;
  business_district?: string | null;
  is_mock?: boolean;
  source?: SourceRef | null;
  extra?: Record<string, unknown>;
}

export interface SiteSnapshot {
  site: SiteSpec;
  demographics?: Record<string, any>;
  visitor_profile?: Record<string, any>;
  daily_traffic?: Record<string, number>;
  hourly_traffic?: Record<string, number>;
  competition?: Record<string, any>;
  reach?: Record<string, any>;
  sources?: SourceRef[];
  raw?: Record<string, any>;
  is_mock?: boolean;
  month?: string | null;
  warnings?: string[];
  extra?: Record<string, any>;
}

export interface RevenueEstimate {
  daily_customers: RangeValue;
  average_order_value: RangeValue;
  monthly_revenue: RangeValue;
  capture_rate?: RangeValue | null;
  competition_adjustment?: RangeValue | null;
  reach_adjustment?: RangeValue | null;
  relative_heat?: RangeValue | null;
  calibration: string;
  calibration_note?: string;
  assumptions?: Assumption[];
  sources?: SourceRef[];
  warnings?: string[];
  site_id?: string | null;
  site_name?: string | null;
  month?: string | null;
  is_mock?: boolean;
  extra?: Record<string, any>;
}

export interface CostParams {
  brand_name?: string;
  store_type?: string;
  store_area?: number;
  employees?: number;
  franchise_fee?: number;
  monthly_rent?: number;
  deposit_months?: number;
  decoration_cost_per_sqm?: number;
  equipment_cost?: number;
  initial_material_cost?: number;
  other_initial_cost?: number;
  transfer_fee?: number;
  franchise_deposit?: number;
  design_fee?: number;
  training_fee?: number;
  license_fee?: number;
  opening_marketing_cost?: number;
  software_system_cost?: number;
  working_capital?: number;
  average_salary?: number;
  daily_customers?: number;
  average_order_value?: number;
  material_cost_ratio?: number;
  monthly_utilities?: number;
  monthly_other_cost?: number;
  tax_rate?: number;
  monthly_marketing?: number;
  platform_commission_rate?: number;
  monthly_maintenance?: number;
  monthly_packaging?: number;
  monthly_insurance?: number;
  monthly_manager_cost?: number;
  franchise_royalty_rate?: number;
  operating_days_per_month?: number;
  ramp_months?: number;
  ramp_start_ratio?: number;
  ramp_curve?: number[];
  depreciation_months?: number;
  depreciable_asset_keys?: string[];
  optimistic_traffic_multiplier?: number;
  optimistic_material_delta?: number;
  pessimistic_traffic_multiplier?: number;
  pessimistic_material_delta?: number;
  budget?: number | null;
  extras?: Record<string, any>;
  [key: string]: unknown;
}

export interface CostItem {
  key: string;
  label?: string;
  amount: number;
  category?: string;
  group?: string;
  source?: SourceRef | null;
  note?: string;
  is_recurring?: boolean;
}

export interface ScenarioResult {
  name: string;
  label?: string;
  daily_customers?: number;
  monthly_revenue?: number;
  monthly_total_cost?: number;
  monthly_net_profit?: number;
  payback_months?: number | null;
  cumulative_payback_month?: number | null;
  break_even_daily_customers?: number | null;
  assumptions?: Record<string, unknown>;
  note?: string;
}

export interface SensitivityPoint {
  factor: string;
  factor_label?: string;
  value: number;
  monthly_revenue?: number;
  monthly_net_profit?: number;
  payback_months?: number | null;
  break_even_daily_customers?: number | null;
  is_base?: boolean;
  note?: string;
}

export interface TornadoItem {
  factor: string;
  factor_label?: string;
  low_value?: number;
  high_value?: number;
  base_value?: number;
  target_metric?: string;
  low_target?: number | null;
  high_target?: number | null;
  base_target?: number | null;
  low_profit?: number | null;
  high_profit?: number | null;
  low_break_even_daily_customers?: number | null;
  high_break_even_daily_customers?: number | null;
  swing?: number | null;
  note?: string;
}

export interface CalcResult {
  total_initial_investment: number;
  monthly_revenue: number;
  monthly_total_cost: number;
  monthly_net_profit: number;
  profit_margin: number;
  payback_months: number | null;
  payback_note?: string;
  cumulative_payback_month: number | null;
  monthly_roi?: number | null;
  annual_roi?: number | null;
  break_even_daily_customers: number | null;
  break_even_daily_customers_rounded: number | null;
  break_even_monthly_revenue: number | null;
  fixed_monthly_costs: number;
  initial_investment_items: CostItem[];
  monthly_cost_items: CostItem[];
  monthly_revenue_range?: RangeValue | null;
  monthly_net_profit_range?: RangeValue | null;
  payback_months_range?: RangeValue | null;
  scenarios: Record<string, ScenarioResult>;
  sensitivity: SensitivityPoint[];
  tornado: TornadoItem[];
  budget?: number | null;
  budget_status?: string | null;
  budget_remaining?: number | null;
  budget_exceeded?: number | null;
  params_snapshot?: Record<string, any>;
  ramp?: number[];
  warnings?: string[];
  sources?: SourceRef[];
}

export interface Slot {
  field_id: string;
  label?: string;
  value?: unknown;
  source?: SourceRef | null;
  status: string;
  updated_at?: string | null;
  note?: string;
}

export interface Confirmation {
  field_id?: string;
  action?: string;
  timestamp?: string;
  version_id?: string;
  old_value?: unknown;
  new_value?: unknown;
  actor?: string;
  note?: string;
}

export interface PlanVersion {
  version_id: string;
  plan_id: string;
  version_no: number;
  label?: string;
  parent_version_id?: string | null;
  status: "draft" | "confirmed" | "applied" | string;
  profile: UserProfile;
  site?: SiteSpec | null;
  candidate_sites?: SiteSpec[];
  snapshot?: SiteSnapshot | null;
  params?: CostParams | null;
  assumptions?: Assumption[];
  revenue?: RevenueEstimate | null;
  calc?: CalcResult | null;
  confirmations?: Confirmation[];
  created_at?: string;
  applied_at?: string | null;
  notes?: string;
  extra?: Record<string, any>;
}

export interface ComparisonColumn {
  id: string;
  label?: string;
  plan_id?: string;
  version_id?: string;
  plan_name?: string;
  version_no?: number | null;
  created_at?: string;
  is_baseline?: boolean;
  meta?: Record<string, any>;
}

export interface ComparisonRow {
  key: string;
  label?: string;
  values: unknown[];
  unit?: string;
  delta_vs_baseline?: (number | null)[];
  kind?: "number" | "range" | "text" | "list" | string;
  note?: string;
}

export interface ComparisonResult {
  columns: ComparisonColumn[];
  rows: ComparisonRow[];
  baseline_index: number;
  highlights: string[];
  warnings: string[];
  generated_at?: string;
}

export interface AppliedRule {
  rule: string;
  label?: string;
  field?: string;
  before?: unknown;
  after?: unknown;
  reason?: string;
  severity?: string;
  source?: SourceRef | null;
}

export interface RiskItem {
  code: string;
  title?: string;
  severity: string;
  evidence?: string;
  message?: string;
  suggestion?: string;
  value?: unknown;
  source?: SourceRef | null;
}

export interface ProfileRuleOutcome {
  params: CostParams;
  rules: AppliedRule[];
  warnings?: string[];
}

export interface ReportSection {
  key: string;
  title: string;
  body?: string;
  level?: number;
  items?: Record<string, any>[];
  tables?: Record<string, any>[];
}

export interface ReportData {
  title: string;
  subtitle?: string;
  generated_at: string;
  summary?: string;
  key_metrics: { label?: string; value?: string; unit?: string; source?: string; [k: string]: any }[];
  sections: ReportSection[];
  risks: RiskItem[];
  verification_checklist: string[];
  sources: SourceRef[];
  assumptions: Assumption[];
  applied_rules: AppliedRule[];
  disclaimer: string;
  markdown: string;
  meta: Record<string, any>;
}

/* ------------------------------------------------------------------ */
/* Meta / Health                                                      */
/* ------------------------------------------------------------------ */

export interface HealthResponse {
  status: string;
  version: string;
  provider_mode: ProviderMode | string;
  llm_mode: string;
}

export interface BadgesMeta {
  mock: string;
  live: string;
  mock_mode?: string;
  mcp_mode?: string;
  index_note: string;
  disclaimer: string;
}

export interface ParamFieldMeta {
  label: string;
  group?: string;
  type?: string;
  unit?: string;
  step?: number | null;
  min?: number | null;
  max?: number | null;
  options?: { value: string; label: string }[];
  help?: string;
}

export interface StoreTypeOption {
  value: string;
  label: string;
}

export interface TemplateSummaryRow {
  label: string;
  value: string;
}

export interface TemplateMeta {
  key: string;
  label: string;
  description?: string;
  store_type?: string;
  summary_rows?: (string[] | TemplateSummaryRow)[];
}

export interface MetaResponse {
  default_provider_mode: ProviderMode | string;
  default_month: string;
  llm_mode_text: string;
  demo_sentence: string;
  badges: BadgesMeta;
  cost_param_groups: Record<string, string[]>;
  param_field_meta: Record<string, ParamFieldMeta>;
  store_type_options: StoreTypeOption[];
  depreciable_key_labels: Record<string, string>;
  templates: TemplateMeta[];
  field_audit_rules: Record<string, any>;
  contract_defaults: Record<string, any>;
  contract_rules: Record<string, any>;
  channel_defaults_sample: Record<string, any>;
  slot_order?: string[];
}

/* ------------------------------------------------------------------ */
/* Dialogue                                                           */
/* ------------------------------------------------------------------ */

export interface ChatMessage {
  role: "user" | "assistant" | "system" | string;
  text: string;
  at?: string;
  meta?: Record<string, any>;
}

export interface SlotView {
  field_id: string;
  label: string;
  value: unknown;
  display_value: string;
  status: string;
  status_label: string;
  source?: SourceRef | null;
  source_label?: string;
  note?: string;
  is_key: boolean;
  group: "key" | "extra";
  is_pending: boolean;
}

export interface NextQuestion {
  field_id: string;
  label: string;
  question: string;
  default?: unknown;
  confirm?: boolean;
}

export interface SessionSnapshot {
  session_id: string;
  llm_mode_text: string;
  llm_mode?: string;
  messages: ChatMessage[];
  slots: SlotView[];
  pending_fields: string[];
  next_question: NextQuestion | null;
  key_progress: { confirmed: number; total: number };
  can_generate: boolean;
  last_turn_note?: string;
  profile?: UserProfile | null;
}

export interface SessionTurn {
  reply: string;
  updated_fields?: string[];
  inferred_fields?: string[];
  corrected_fields?: string[];
  confirmed_fields?: string[];
  rejected_fields?: string[];
  next_question?: NextQuestion | null;
  pending_fields?: string[];
  llm_note?: string;
}

export interface SessionMessageResponse {
  session: SessionSnapshot;
  turn: SessionTurn;
}

export interface GeneratedPlanPayload {
  plan_name: string;
  profile: UserProfile;
  params: CostParams;
  assumptions: Assumption[];
  sites: SiteSpec[];
  confirmations: Confirmation[];
  pending_fields: string[];
}

/* ------------------------------------------------------------------ */
/* Location                                                           */
/* ------------------------------------------------------------------ */

export interface DistributionDatum {
  name: string;
  value: number;
}

export interface LocationDemographicsDisplay {
  stats_type?: string;
  stats_type_label?: string;
  uv_index_home?: number | null;
  uv_visitor?: number | null;
  metrics?: { label: string; value: string }[];
  age: DistributionDatum[];
  gender: DistributionDatum[];
  consumption: DistributionDatum[];
  dining_consumption: DistributionDatum[];
  dining_preference: DistributionDatum[];
  tgi: DistributionDatum[];
  visit_age?: DistributionDatum[];
  visit_gender?: DistributionDatum[];
}

export interface DailyTrafficDatum {
  day_type?: string;
  label: string;
  value: number | null;
}

export interface HourlyTrafficDatum {
  hour: number;
  value: number;
}

export interface CompetitionItem {
  name?: string;
  brand?: string;
  address?: string;
  distance_m?: number | null;
  [k: string]: any;
}

export interface LocationDisplay {
  badge: string;
  index_note: string;
  month?: string | null;
  site_summary: { label: string; value: string }[];
  demographics: LocationDemographicsDisplay;
  daily_traffic: DailyTrafficDatum[];
  hourly_traffic: HourlyTrafficDatum[];
  competition: {
    count?: number | null;
    density_per_km2?: number | null;
    radius_m?: number | null;
    category_name?: string | null;
    note?: string;
    rows: { label: string; value: string }[];
    items: CompetitionItem[];
    items_truncated?: boolean;
  };
  reach: {
    rows: { mode: string; label: string; entries: { label: string; value: string }[] }[];
  };
  sources: (SourceRef & { kind_label?: string; source_label?: string; month_text?: string })[];
}

export interface FieldAuditPropertyInfo {
  blocked?: boolean;
  blocking_count?: number;
  violations?: { key?: string; label?: string; message?: string; [k: string]: any }[];
  key_risks?: { key?: string; label?: string; message?: string; [k: string]: any }[];
  warnings?: string[];
  [k: string]: any;
}

export interface FieldAuditPreview {
  provided?: boolean;
  mode?: string | null;
  property?: FieldAuditPropertyInfo | null;
  micro_exposure?: Record<string, any> | null;
  exposure_factor?: number | null;
  daily_range?: { low: number; base: number; high: number; unit?: string } | null;
  daily_meta?: Record<string, any> | null;
  warnings?: string[];
  [k: string]: any;
}

export interface FieldAuditPreviewResponse {
  normalized_audit: Record<string, any>;
  preview: FieldAuditPreview | null;
  snapshot_with_audit?: SiteSnapshot | null;
  params_with_audit?: CostParams | null;
}

export interface LocationSnapshotResponse {
  snapshot: SiteSnapshot;
  display: LocationDisplay;
  field_audit_preview?: FieldAuditPreview | null;
}

export interface LocationSamplesResponse {
  sites: SiteSpec[];
}

export interface LocationResolveResponse {
  sites: SiteSpec[];
  mode: string;
  mode_label: string;
}

/* ------------------------------------------------------------------ */
/* Calc / Decision Support / P1 / P2                                  */
/* ------------------------------------------------------------------ */

export interface DecisionGateBucketItem {
  code: string;
  title?: string;
  severity?: string;
}

export interface DecisionGate {
  gate_status: string;
  gate_label: string;
  gate_text: string;
  counts: Record<string, number>;
  hard_kill: DecisionGateBucketItem[];
  negotiable: DecisionGateBucketItem[];
  verify_required: DecisionGateBucketItem[];
  unmapped?: DecisionGateBucketItem[];
  tier_labels?: Record<string, string>;
}

export interface ReverseStress {
  target_payback_months?: number;
  rent?: Record<string, any>;
  customers?: Record<string, any>;
  cash_runway?: Record<string, any>;
  max_affordable_rent?: number | null;
  rent_gap?: number | null;
  rent_cut_pct?: number | null;
  required_daily_customers?: number | null;
  safety_margin_pct?: number | null;
  working_capital_runway_months?: number | null;
  budget_buffer_runway_months?: number | null;
  stress_monthly_net_cashflow?: number | null;
  [k: string]: any;
}

export interface FranchiseClaimInfo {
  provided: boolean;
  [k: string]: any;
}

export interface DecisionSupport {
  risks: RiskItem[];
  decision_gate: DecisionGate;
  reverse_stress: ReverseStress;
  franchise_claim: FranchiseClaimInfo;
}

export interface ChannelInfo {
  enabled?: boolean;
  cap_at_capacity?: boolean;
  delivery_share?: number;
  delivery_aov_multiplier?: number;
  delivery_commission_rate?: number;
  packaging_cost_per_order?: number;
  [k: string]: any;
}

export interface MonteCarloResult {
  n_trials?: number;
  seed?: number;
  enabled?: boolean;
  threshold_months?: number;
  working_capital?: number;
  payback_horizon_months?: number;
  seasonality_enabled?: boolean;
  opening_month?: number;
  profit_p10?: number;
  profit_p50?: number;
  profit_p90?: number;
  profit_mean?: number;
  monthly_loss_prob?: number;
  first_year_profit_p10?: number;
  first_year_profit_p50?: number;
  first_year_profit_p90?: number;
  first_year_loss_prob?: number;
  payback_p10?: number | null;
  payback_p50?: number | null;
  payback_p90?: number | null;
  payback_overall_p50?: number | null;
  payback_overall_p90?: number | null;
  recoverable_count?: number;
  recoverable_prob?: number;
  steady_profit_hist?: { bin_edges?: number[]; counts?: number[]; [k: string]: any };
  first_year_profit_hist?: { bin_edges?: number[]; counts?: number[]; [k: string]: any };
  payback_hist?: { bin_edges?: number[]; counts?: number[]; [k: string]: any };
  [k: string]: any;
}

export interface CashflowTimelineResult {
  opening_month?: number;
  horizon_months?: number;
  seasonality_curve?: number[];
  seasonality_source?: string;
  ramp?: number[];
  variable_cost_rate?: number;
  steady_monthly_revenue?: number;
  fixed_monthly_costs?: number;
  total_initial_investment?: number;
  monthly_series?: {
    month?: number;
    calendar_month?: number;
    revenue?: number;
    net_cashflow?: number;
    cumulative_cashflow?: number;
    [k: string]: any;
  }[];
  seasonal_payback_month?: number | null;
  payback_note?: string;
  peak_operating_deficit?: number;
  trough_month?: number | null;
  trough_calendar_month?: number | null;
  working_capital?: number;
  working_capital_breached?: boolean;
  note?: string;
  source?: SourceRef | null;
  [k: string]: any;
}

export interface LifecycleResult {
  enabled?: boolean;
  lease_enabled?: boolean;
  franchise_enabled?: boolean;
  lease_term_months?: number;
  pre_open_cash_burn?: number;
  peak_operating_deficit?: number;
  lease_term_net_profit?: number;
  lease_term_net_profit_with_deposit?: number;
  lifecycle_payback_month?: number | null;
  payback_within_lease?: boolean;
  lease_coverage_ratio?: number | null;
  peak_total_cash_need?: number;
  npv?: number | null;
  npv_without_deposit_refund?: number | null;
  irr_monthly?: number | null;
  irr_annual?: number | null;
  irr_note?: string;
  warnings?: string[];
  [k: string]: any;
}

export interface EvaluateResponse {
  effective_params: CostParams;
  revenue?: RevenueEstimate | null;
  peer_pairs?: { site: SiteSpec; snapshot?: SiteSnapshot | null; revenue: RevenueEstimate; calibration?: string }[];
  profile_rules?: ProfileRuleOutcome | null;
  calc?: CalcResult | null;
  decision_support?: DecisionSupport | null;
  monte_carlo?: MonteCarloResult | null;
  cashflow_timeline?: CashflowTimelineResult | null;
  lifecycle?: LifecycleResult | null;
  hints: string[];
  warnings: string[];
  validation_error?: string | null;
}

export interface ChannelDefaults {
  category_key?: string;
  default_delivery_share?: number;
  delivery_share_source?: string;
  delivery_aov_multiplier?: number;
  delivery_commission_rate_default?: number;
  packaging_cost_per_order?: number;
  max_orders_per_sqm_day?: number;
  max_orders_per_employee_day?: number;
  [k: string]: any;
}

export interface ApplyTemplateResponse {
  params: CostParams;
  template_label: string;
  detail: Record<string, any>;
  assumptions: Assumption[];
  summary_rows: (string[] | TemplateSummaryRow)[];
}

export interface RankingCandidate {
  candidate_id: string;
  label: string;
  site_name?: string;
  rank?: number;
  risk_preference?: string;
  gate_status: string;
  gate_label: string;
  gate_priority?: number;
  is_red_blocked?: boolean;
  score: number;
  dimensions: Record<string, number>;
  weights?: Record<string, number>;
  dimension_contributions?: Record<string, number>;
  deductions?: string[];
  talking_points?: string[];
  initial_investment?: number;
  monthly_net_profit?: number;
  payback_overall_p50?: number | null;
  first_year_loss_prob?: number;
  cash_crunch_prob?: number;
  safety_margin_pct?: number | null;
  annual_roi?: number | null;
  monthly_rent?: number;
  max_affordable_rent?: number | null;
  rent_margin?: number | null;
  calibration?: string;
  risk_codes?: string[];
  high_risk_count?: number;
  monte_carlo_available?: boolean;
  has_lifecycle?: boolean;
  is_pareto_optimal?: boolean;
  pareto_optimal?: boolean;
  [k: string]: any;
}

export interface FieldAuditPriority {
  priority: number;
  candidate_id?: string;
  label?: string;
  rank?: number;
  gate_status?: string;
  calibration?: string;
  needs_field_audit?: boolean;
  reason?: string;
}

export interface SiteRankingResult {
  risk_preference?: string;
  weights?: Record<string, number>;
  weights_validated?: boolean;
  gate_order?: string[];
  candidates?: RankingCandidate[];
  pareto_frontier?: string[];
  pareto_frontier_candidates?: RankingCandidate[];
  field_audit_priority?: FieldAuditPriority[];
  negotiation_points?: { candidate_id?: string; label?: string; talking_points?: string[] }[];
  counts?: Record<string, number>;
  disclaimer?: string;
  [k: string]: any;
}

export interface ScreenResponse {
  ranking: SiteRankingResult;
  evaluated_count: number;
  warnings: string[];
}

/* ------------------------------------------------------------------ */
/* Plans / Versions / Actuals                                         */
/* ------------------------------------------------------------------ */

export interface PlanSummary {
  plan_id: string;
  name: string;
  category?: string;
  brand?: string;
  notes?: string;
  created_at?: string;
  updated_at?: string;
  version_count?: number;
  latest_version_summary?: PlanVersion | null;
  [k: string]: any;
}

export type PlanVersionSummary = Partial<PlanVersion> & {
  version_id: string;
  plan_id: string;
  version_no: number;
};

export interface PlansListResponse {
  plans: PlanSummary[];
  all_versions: { plan_id: string; plan_name: string; version: PlanVersionSummary }[];
}

export interface PlanVersionsResponse {
  plan: PlanSummary;
  versions: PlanVersionSummary[];
}

export interface StoreActual {
  actual_id: string;
  plan_id: string;
  version_id: string;
  month: string;
  operating_days?: number;
  actual_daily_customers?: number;
  actual_aov?: number;
  actual_monthly_revenue?: number;
  actual_monthly_total_cost?: number;
  actual_monthly_net_profit?: number;
  actual_fixed_cost?: number | null;
  actual_material_cost?: number | null;
  actual_delivery_share?: number | null;
  notes?: string;
  created_at?: string;
  updated_at?: string;
  [k: string]: any;
}

export interface ActualAttribution {
  month?: string;
  predicted_profit?: number;
  actual_profit?: number;
  profit_error?: number;
  bias_direction?: string;
  diagnosis?: string;
  delta_customers?: number;
  delta_aov?: number;
  delta_variable_cost_rate?: number;
  delta_fixed_cost?: number;
  delta_revenue_structure?: number;
  delta_consistency?: number;
  delta_total?: number;
  dominant_factor?: string;
  dominant_factor_label?: string;
  dominant_contribution?: number;
  dominant_share?: number;
  components?: Record<string, number>;
  predicted_revenue_interval?: { low?: number; high?: number };
  actual?: Record<string, any>;
  [k: string]: any;
}

export interface ActualsReviewResult {
  latest?: ActualAttribution | null;
  records?: StoreActual[];
  empirical?: {
    n?: number;
    suggested_factor?: number;
    effective_factor?: number;
    sufficient_for_suggestion?: boolean;
    suggestion_available?: boolean;
    requires_user_confirmation?: boolean;
    confirmed?: boolean;
    applied?: boolean;
    note?: string;
    median_ratio?: number | null;
    mean_ratio?: number | null;
    std_ratio?: number | null;
    shrinkage_k?: number;
    sample_weight?: number;
    clamp_min?: number;
    clamp_max?: number;
    [k: string]: any;
  } | null;
  reference_store?: ReferenceStore | null;
  [k: string]: any;
}

export interface VersionDetailResponse {
  version: PlanVersion;
  parent_chain: PlanVersionSummary[];
  actuals: StoreActual[];
  actuals_review?: ActualsReviewResult | null;
}

export interface SaveVersionResponse {
  plan_id: string;
  version: PlanVersion;
}

export interface CompareResponse {
  comparison: ComparisonResult;
  table: { headers: string[]; rows: (string | number | null)[][] };
}

export interface ActualsResponse {
  actuals: StoreActual[];
  review?: ActualsReviewResult | null;
}

export interface RecordActualResponse {
  actual: StoreActual;
  actuals: StoreActual[];
  review?: ActualsReviewResult | null;
}

/* ------------------------------------------------------------------ */
/* Reports                                                            */
/* ------------------------------------------------------------------ */

export interface ReportBuildResponse {
  report: ReportData;
  filename: string;
  markdown: string;
  source_label: string;
  calibration: string;
  defaults_used: boolean | null;
  key_metrics_rows: (string | null)[][];
}

/* ------------------------------------------------------------------ */
/* Error envelope                                                     */
/* ------------------------------------------------------------------ */

export interface ApiErrorPayload {
  error: {
    code: string;
    message: string;
    hint?: string;
    field?: string;
  };
}
