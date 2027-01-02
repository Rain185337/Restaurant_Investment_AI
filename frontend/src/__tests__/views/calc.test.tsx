import { useEffect, useState, type ReactNode } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ToastProvider from "@/components/ui/ToastProvider";
import CalcView from "@/views/calc";
import { useWorkspace, WorkspaceProvider, type WorkspaceState } from "@/store/workspace";
import type {
  CompareResponse,
  ComparisonResult,
  EvaluateResponse,
  GeneratedPlanPayload,
  MetaResponse,
  PlansListResponse,
  PlanVersion,
  ScreenResponse,
  SiteRankingResult,
  SiteSnapshot,
  SiteSpec,
  UserProfile,
} from "@/types/api";

/* ------------------------------------------------------------------ */
/* 测试夹具                                                           */
/* ------------------------------------------------------------------ */

const metaFixture: MetaResponse = {
  default_provider_mode: "mock",
  default_month: "202609",
  llm_mode_text: "规则抽取模式",
  demo_sentence: "我想在成都春熙路开一家 40 平米的奶茶店，预算 30 万。",
  badges: {
    mock: "示例数据（mock，非实时）",
    live: "实时 MCP 数据",
    mock_mode: "示例数据（mock，离线）",
    mcp_mode: "实时 MCP（需凭证）",
    index_note: "指数不是人数 / 月均非实时：位置指数仅代表相对热度，不能当作人数使用。",
    disclaimer: "本工具与生成报告均不构成投资建议；请在签约前实地核实客流、租金、转让费与加盟条款。",
  },
  cost_param_groups: {
    基础信息: ["brand_name", "store_type", "store_area", "employees", "budget"],
    月度经营: ["monthly_rent", "daily_customers", "average_order_value", "material_cost_ratio"],
    经营节奏: ["ramp_months", "depreciation_months"],
    扩展: ["extras"],
  },
  param_field_meta: {
    brand_name: { label: "品牌名称", group: "基础信息", type: "text", unit: "" },
    store_type: {
      label: "店型",
      group: "基础信息",
      type: "select",
      unit: "",
      options: [
        { value: "mall", label: "商场店" },
        { value: "community", label: "社区店" },
        { value: "street", label: "街边店" },
      ],
    },
    store_area: { label: "面积", group: "基础信息", type: "number", unit: "㎡", step: 1, min: 0 },
    employees: { label: "员工数", group: "基础信息", type: "int", unit: "人", step: 1, min: 0 },
    budget: { label: "总预算", group: "基础信息", type: "number", unit: "元", step: 1000, min: 0 },
    monthly_rent: { label: "月租金", group: "月度经营", type: "number", unit: "元/月", step: 100, min: 0 },
    daily_customers: { label: "日客流", group: "月度经营", type: "number", unit: "人/日", step: 1, min: 0 },
    average_order_value: { label: "客单价", group: "月度经营", type: "number", unit: "元/人", step: 0.5, min: 0 },
    material_cost_ratio: { label: "食材成本率", group: "月度经营", type: "number", unit: "", step: 0.01, min: 0, max: 1 },
    ramp_months: { label: "爬坡期月数", group: "经营节奏", type: "int", unit: "月", step: 1, min: 0 },
    depreciation_months: { label: "折旧摊销年限", group: "经营节奏", type: "int", unit: "月", step: 12, min: 0 },
    extras: { label: "扩展字段", group: "扩展", type: "object", unit: "" },
  },
  store_type_options: [
    { value: "mall", label: "商场店" },
    { value: "community", label: "社区店" },
    { value: "street", label: "街边店" },
  ],
  depreciable_key_labels: { decoration_cost: "装修工程", equipment_cost: "设备购置" },
  templates: [
    {
      key: "mall",
      label: "商场店",
      description: "商场店模板说明：高客流、高租金。",
      store_type: "mall",
      summary_rows: [
        ["位置范围", "商圈 AOI 内商场"],
        ["营业时段", "10:00-22:00"],
      ],
    },
    {
      key: "community",
      label: "社区店",
      description: "社区店模板说明：社区临街、晚市高峰。",
      store_type: "community",
      summary_rows: [
        ["位置范围", "社区临街商铺"],
        ["客流规律", "晚市高峰"],
      ],
    },
  ],
  field_audit_rules: {},
  contract_defaults: {
    discount_rate_annual: 0.08,
    lease: {
      lease_term_months: 36,
      pre_open_decoration_months: 2,
      rent_free_months: 1,
      annual_escalation_rate: 0.05,
      percentage_rent_rate: 0,
      property_fee_per_month: 0,
      annual_renewal_fee: 0,
      mandatory_renovation_cycle_months: 0,
      renovation_cost: 0,
      deposit_refundable_at_end: true,
      rent_free_covers_property: true,
    },
    franchise: {
      authorization_months: 36,
      protection_radius_m: 500,
      supply_chain_markup_pp: 0,
      mandatory_renovation_cycle_months: 0,
      renovation_cost: 0,
      annual_renewal_fee: 0,
      deposit_non_refundable: false,
      franchise_deposit: 0,
    },
  },
  contract_rules: {},
  channel_defaults_sample: {
    category_key: "milk_tea",
    default_delivery_share: 0.3,
    delivery_aov_multiplier: 1.1,
    delivery_commission_rate_default: 0.19,
    packaging_cost_per_order: 1.8,
    max_orders_per_sqm_day: 8,
    max_orders_per_employee_day: 90,
  },
};

const profileFixture: UserProfile = {
  budget: 300000,
  city: "成都",
  business_district: "春熙路",
  category: "奶茶",
  brand: "示例奶茶品牌",
  store_type: "mall",
  area_sqm: 40,
};

const baseParams = {
  brand_name: "示例奶茶品牌",
  store_type: "mall",
  store_area: 40,
  employees: 6,
  budget: 300000,
  monthly_rent: 15000,
  daily_customers: 90,
  average_order_value: 35,
  material_cost_ratio: 0.35,
  ramp_months: 3,
  depreciation_months: 36,
  extras: { defaults_used: true },
};

const siteMall: SiteSpec = {
  id: "site-mall",
  name: "春熙路商场店",
  type: "mall",
  longitude: 104.08,
  latitude: 30.65,
};

const siteCommunity: SiteSpec = {
  id: "site-community",
  name: "玉林社区店",
  type: "community",
  longitude: 104.06,
  latitude: 30.63,
};

const snapshotFixture: SiteSnapshot = {
  site: siteMall,
  is_mock: true,
  month: "202609",
  demographics: {},
  daily_traffic: { workday: 1200, weekend: 1800 },
  hourly_traffic: {},
  competition: {},
  reach: {},
  sources: [
    {
      kind: "mcp",
      label: "示例位置数据",
      tool: "mock",
      month: "202609",
      is_mock: true,
    },
  ],
};

function buildEvaluateResponse(body: any = {}): EvaluateResponse {
  const rent = Number(body.params?.monthly_rent ?? 15000);
  const profit = 17150 - Math.max(0, rent - 15000);
  const payback = profit > 0 ? Math.round((305000 / profit) * 100) / 100 : null;
  const contractEnabled = Boolean(body.lease_contract?.enabled || body.franchise_contract?.enabled);
  const seasonEnabled = Boolean(body.seasonality?.enabled);
  const channelEnabled = Boolean(body.channel_model?.enabled);
  const claim = body.franchise_claim && typeof body.franchise_claim === "object" ? body.franchise_claim : null;

  const revenueExtra: Record<string, any> = {
    audience_fit: { status: "ok", score: 82, factor: 0.97, applied: true },
    time_slot_fit: { status: "ok", alignment_ratio: 0.86, coverage: 0.75, mismatch_level: "low" },
    price_tier_fit: {
      expected_dining_spend: 32,
      anchor_aov: 35,
      p80_upper_bound: 45,
      mismatch: false,
    },
    competition_analysis: {
      demand_support: 1.25,
      effective_load: 0.82,
      agglomeration_stage: "growth",
      agglomeration_label: "成长集聚",
    },
    capacity: {
      available: true,
      max_daily_orders: 320,
      limiting_factor: "area",
      utilization_ratio: 0.56,
      daily_customers_base: 90,
      daily_customers_high: 120,
      exceeded: false,
      capped: false,
    },
  };
  if (channelEnabled) {
    revenueExtra.channels = {
      enabled: true,
      delivery_share: body.channel_model?.delivery_share ?? 0.3,
      delivery_aov_multiplier: body.channel_model?.delivery_aov_multiplier ?? 1.1,
      delivery_commission_rate: body.channel_model?.delivery_commission_rate ?? 0.19,
      packaging_cost_per_order: body.channel_model?.packaging_cost_per_order ?? 1.8,
      bike_reach_factor: 1.03,
      bike_area_km2: 5.2,
      dine_in_daily_orders: 63,
      delivery_daily_orders: 27,
      monthly_delivery_revenue: 21000,
      delivery_revenue_share: 0.26,
    };
  }

  const revenue = {
    daily_customers: { low: 72, base: 90, high: 110, unit: "人/日" },
    average_order_value: { low: 31, base: 35, high: 39, unit: "元/人" },
    monthly_revenue: {
      low: 50000,
      base: 60000,
      high: 72000,
      unit: "元/月",
      source: { kind: "mcp", label: "示例位置数据", is_mock: true, month: "202609" },
    },
    calibration: body.reference_store ? "reference_store" : "category_benchmark",
    calibration_note: body.reference_store
      ? "已绑定参考店校准：日均客流 × 相对热度比例。"
      : "品类基准 × 相对热度（显式锚点）。",
    relative_heat: { low: 0.9, base: 1.0, high: 1.12, unit: "", source: { kind: "assumption", label: "相对热度" } },
    competition_adjustment: { low: 0.85, base: 0.92, high: 1.0, unit: "" },
    reach_adjustment: { low: 0.95, base: 1.0, high: 1.05, unit: "" },
    capture_rate: { low: 0.00001, base: 0.000012, high: 0.000015, unit: "" },
    is_mock: true,
    warnings: [],
    assumptions: [
      {
        text: "示例位置数据为相对指数、非人数、非实时。",
        source: { kind: "assumption", label: "模型假设" },
      },
    ],
    sources: [
      { kind: "mcp", label: "示例位置数据", tool: "mock", month: "202609", is_mock: true },
    ],
    extra: revenueExtra,
  };

  const calc = {
    total_initial_investment: 305000,
    monthly_revenue: 81000,
    monthly_total_cost: 63850,
    monthly_net_profit: profit,
    profit_margin: profit / 81000,
    payback_months: payback,
    payback_note: "静态回本 = 初始投入 ÷ 稳态月净利（旧口径，不计爬坡期与时间价值）。",
    cumulative_payback_month: payback,
    monthly_roi: 0.056,
    annual_roi: 0.675,
    break_even_daily_customers: 101.14,
    break_even_daily_customers_rounded: 102,
    break_even_monthly_revenue: 54615.38,
    fixed_monthly_costs: 30000,
    initial_investment_items: [
      {
        key: "decoration_cost",
        label: "装修工程",
        amount: 90000,
        note: "40㎡ × 2250 元/㎡",
        source: { kind: "assumption", label: "行业基准" },
      },
      {
        key: "equipment_cost",
        label: "设备购置",
        amount: 60000,
        note: "含吧台/制冰/收银",
        source: { kind: "user", label: "用户输入" },
      },
    ],
    monthly_cost_items: [
      {
        key: "monthly_rent",
        label: "月租金",
        amount: rent,
        note: "租约月租",
        source: { kind: "user", label: "用户输入" },
      },
      {
        key: "material_cost",
        label: "食材成本",
        amount: 28350,
        note: "35% × 月营收",
        source: { kind: "assumption", label: "行业基准" },
      },
    ],
    monthly_revenue_range: { low: 50000, base: 60000, high: 72000, unit: "元/月" },
    monthly_net_profit_range: { low: 4000, base: 12000, high: 21000, unit: "元/月" },
    payback_months_range: { low: 14.5, base: 20.1, high: 40.2, unit: "月" },
    scenarios: {
      pessimistic: {
        name: "pessimistic",
        label: "悲观",
        daily_customers: 68,
        monthly_revenue: 62000,
        monthly_total_cost: 64000,
        monthly_net_profit: -2000,
        payback_months: null,
        cumulative_payback_month: null,
        break_even_daily_customers: 110,
        note: "客流 -20% 且食材率 +2pp",
      },
      neutral: {
        name: "neutral",
        label: "中性",
        daily_customers: 90,
        monthly_revenue: 81000,
        monthly_total_cost: 63850,
        monthly_net_profit: profit,
        payback_months: payback,
        cumulative_payback_month: payback,
        break_even_daily_customers: 101.14,
        note: "基准情景",
      },
      optimistic: {
        name: "optimistic",
        label: "乐观",
        daily_customers: 108,
        monthly_revenue: 97000,
        monthly_total_cost: 66000,
        monthly_net_profit: 31000,
        payback_months: 9.84,
        cumulative_payback_month: 9.2,
        break_even_daily_customers: 101.14,
        note: "客流 +20% 且食材率 -2pp",
      },
    },
    sensitivity: [
      {
        factor: "monthly_rent",
        factor_label: "月租金",
        value: 15000,
        monthly_revenue: 81000,
        monthly_net_profit: profit,
        payback_months: payback,
        break_even_daily_customers: 101.14,
        is_base: true,
        note: "基准档",
      },
      {
        factor: "monthly_rent",
        factor_label: "月租金",
        value: 18000,
        monthly_revenue: 81000,
        monthly_net_profit: 14150,
        payback_months: 21.55,
        break_even_daily_customers: 108.5,
        is_base: false,
        note: "租金 +20%",
      },
    ],
    tornado: [
      {
        factor: "monthly_rent",
        factor_label: "月租金",
        low_value: 12000,
        high_value: 18000,
        base_value: 15000,
        target_metric: "monthly_net_profit",
        low_target: 20150,
        base_target: 17150,
        high_target: 14150,
        swing: 6000,
        note: "租金 ±20%",
      },
      {
        factor: "daily_customers",
        factor_label: "日客流",
        low_value: 72,
        high_value: 108,
        base_value: 90,
        target_metric: "monthly_net_profit",
        low_target: 7000,
        base_target: 17150,
        high_target: 27000,
        swing: 20000,
        note: "客流 ±20%",
      },
    ],
    budget: 300000,
    budget_status: "within",
    budget_remaining: 0,
    budget_exceeded: null,
    ramp: [0.6, 0.8, 1.0],
    warnings: [],
    sources: [
      {
        kind: "benchmark",
        label: "行业基准租金",
        tool: "mock",
        month: "202609",
        is_mock: true,
      },
    ],
  };

  const decisionSupport = {
    risks: [
      {
        code: "RENT_HIGH",
        title: "租金偏高",
        severity: "medium",
        message: "当前租金高于同商圈中位。",
        suggestion: "尝试谈判降租或缩短租期。",
      },
    ],
    decision_gate: {
      gate_status: "amber_negotiate",
      gate_label: "🟡 可谈判优化",
      gate_text: "存在可通过谈判或前置核实消化的条件性风险，建议先核实再推进。",
      counts: { hard_kill: 0, negotiable: 1, verify_required: 1, green_conditional: 0 },
      hard_kill: [],
      negotiable: [{ code: "RENT_HIGH", title: "租金偏高", severity: "medium" }],
      verify_required: [{ code: "VERIFY_TRAFFIC", title: "需实地核实客流", severity: "low" }],
      unmapped: [],
    },
    reverse_stress: {
      target_payback_months: 24,
      max_affordable_rent: 35000,
      rent_gap: 2000,
      rent_cut_pct: 0.055,
      required_daily_customers: 110.5,
      safety_margin_pct: -0.18,
      stress_monthly_net_cashflow: -1200,
      working_capital_runway_months: 4.2,
      budget_buffer_runway_months: 6.5,
      rent: { note: "含押金联动的逆向闭式解" },
      customers: { current_daily_customers: 90 },
      cash_runway: { stress_revenue_ratio: 0.6, note: "按流动资金 / 月度缺口推算" },
    },
    franchise_claim: claim
      ? {
          provided: true,
          claimed_monthly_revenue: claim.monthly_revenue ?? null,
          claimed_daily_customers: claim.daily_customers ?? null,
          claimed_payback_months: claim.payback_months ?? null,
          ratio_vs_base: 2.2,
          ratio_vs_high: 1.6,
          implied_sales_per_sqm: 4200,
          over_optimistic: true,
          due_diligence: "要求提供同商圈同品类门店近 6 个月流水与真实租约。",
        }
      : { provided: false },
  };

  const monteCarlo = {
    n_trials: 1000,
    seed: 42,
    enabled: true,
    threshold_months: 24,
    working_capital: 80000,
    profit_p10: -2000,
    profit_p50: 12000,
    profit_p90: 28000,
    profit_mean: 13000,
    monthly_loss_prob: 0.08,
    first_year_profit_p10: -30000,
    first_year_profit_p50: 90000,
    first_year_profit_p90: 260000,
    first_year_loss_prob: 0.12,
    payback_p50: 18,
    payback_p90: 24,
    payback_overall_p50: 19,
    payback_overall_p90: 30,
    recoverable_prob: 0.88,
    unrecoverable_prob: 0.12,
    payback_within_threshold_prob: 0.72,
    cash_crunch_prob: 0.09,
    histograms: {
      steady_profit: {
        bin_edges: [-3000, 0, 5000, 10000, 15000, 20000, 25000, 30000],
        counts: [1, 2, 4, 6, 5, 3, 1],
      },
      first_year_profit: {
        bin_edges: [-40000, 0, 60000, 120000, 180000, 240000, 300000],
        counts: [1, 3, 5, 4, 2, 1],
      },
      payback: {
        bin_edges: [6, 12, 18, 24, 30, 36],
        counts: [2, 4, 4, 3, 1],
      },
    },
  };

  const cashflowTimeline = seasonEnabled
    ? {
        opening_month: body.seasonality?.opening_month ?? 4,
        horizon_months: 12,
        seasonality_curve: [0.9, 1.05, 0.95, 1.1, 1.0, 1.08, 0.92, 0.98, 1.02, 1.06, 0.94, 1.0],
        seasonality_source: "config/category_profiles.yaml",
        seasonal_payback_month: 15.2,
        peak_operating_deficit: 40000,
        trough_month: 3,
        trough_calendar_month: 6,
        working_capital: 80000,
        working_capital_breached: false,
        total_initial_investment: 305000,
        monthly_series: Array.from({ length: 12 }, (_, index) => ({
          month: index + 1,
          calendar_month: ((4 + index - 1) % 12) + 1,
          revenue: 60000 + index * 1500,
          net_cashflow: 5000 + index * 800,
          cumulative_cashflow: -305000 + (index + 1) * 12000,
          cumulative_operating: (index + 1) * 12000,
        })),
      }
    : null;

  const lifecycle = contractEnabled
    ? {
        enabled: true,
        lease_enabled: Boolean(body.lease_contract?.enabled),
        franchise_enabled: Boolean(body.franchise_contract?.enabled),
        lease_term_months: body.lease_contract?.lease_term_months ?? 36,
        pre_open_decoration_months: body.lease_contract?.pre_open_decoration_months ?? 2,
        rent_free_months: body.lease_contract?.rent_free_months ?? 1,
        discount_rate_annual: body.lease_contract?.discount_rate_annual ?? 0.08,
        pre_open_cash_burn: 12000,
        pre_open_rent_burn: 4000,
        peak_operating_deficit: 30000,
        lease_term_net_profit: 180000,
        lease_term_net_profit_with_deposit: 190000,
        lifecycle_payback_month: 20.5,
        payback_within_lease: true,
        post_payback_profit_months: 15.5,
        lease_coverage_ratio: 1.75,
        peak_total_cash_need: 345000,
        npv: 95000,
        npv_without_deposit_refund: 93000,
        irr_annual: 0.28,
        irr_note: "纯标准库二分法",
        warnings: [],
      }
    : { enabled: false };

  return {
    effective_params: body.params ?? baseParams,
    revenue,
    peer_pairs: body.use_peer
      ? [
          {
            site: siteCommunity,
            snapshot: { ...snapshotFixture, site: siteCommunity },
            revenue: { ...revenue, calibration: "peer_relative", site_id: siteCommunity.id, site_name: siteCommunity.name },
            calibration: "peer_relative",
          },
        ]
      : [],
    profile_rules: {
      params: body.params ?? baseParams,
      rules: [
        {
          rule: "risk_payback_target",
          label: "风险偏好回本目标",
          field: "pessimistic_traffic_multiplier",
          before: 0.8,
          after: 0.75,
          reason: "平衡型风险偏好采用温和保守情景",
          severity: "medium",
          source: { kind: "benchmark", label: "画像规则" },
        },
      ],
      warnings: [],
    },
    calc,
    decision_support: decisionSupport,
    monte_carlo: monteCarlo,
    cashflow_timeline: cashflowTimeline,
    lifecycle,
    hints: ["日客流与客单价已取位置营收区间中位。"],
    warnings: [],
    validation_error: null,
  };
}

const quickDefaultPayload: GeneratedPlanPayload = {
  plan_name: "示例奶茶品牌·春熙路商场店开店方案",
  profile: profileFixture,
  params: baseParams,
  assumptions: [],
  sites: [],
  confirmations: [],
  pending_fields: [],
};

const screenRanking: SiteRankingResult = {
  risk_preference: "balanced",
  weights: { payback_speed: 0.3, downside_safety: 0.3, location_fit: 0.2, capital_efficiency: 0.2 },
  candidates: [
    {
      candidate_id: "site-mall",
      label: "春熙路商场店（商场店）",
      rank: 1,
      gate_status: "green_conditional",
      gate_label: "🟢 条件式通过",
      score: 82.4,
      dimensions: { payback_speed: 88, downside_safety: 74, location_fit: 91, capital_efficiency: 76 },
      initial_investment: 305000,
      monthly_net_profit: 17150,
      first_year_loss_prob: 0.12,
      payback_overall_p50: 18.2,
      is_pareto_optimal: true,
    },
    {
      candidate_id: "site-community",
      label: "玉林社区店（社区店）",
      rank: 2,
      gate_status: "amber_negotiate",
      gate_label: "🟡 可谈判优化",
      score: 71.2,
      dimensions: { payback_speed: 62, downside_safety: 80, location_fit: 70, capital_efficiency: 73 },
      initial_investment: 240000,
      monthly_net_profit: 12000,
      first_year_loss_prob: 0.18,
      payback_overall_p50: 20,
      is_pareto_optimal: true,
    },
  ],
  pareto_frontier: ["site-mall", "site-community"],
  field_audit_priority: [
    {
      priority: 1,
      candidate_id: "site-mall",
      label: "春熙路商场店",
      rank: 1,
      calibration: "category_benchmark",
      needs_field_audit: true,
      reason: "校准方式较弱，建议实地核实客流",
    },
  ],
  negotiation_points: [
    {
      candidate_id: "site-community",
      label: "玉林社区店",
      talking_points: ["月租金高于目标回本上限，可要求降租 8%", "竞品密度较高，可要求免租期 2 个月"],
    },
  ],
  counts: { green_conditional: 1, amber_negotiate: 1 },
  disclaimer: "排序为条件式优先级参考，不构成投资建议。",
};

const screenResponse: ScreenResponse = {
  ranking: screenRanking,
  evaluated_count: 2,
  warnings: [],
};

const versionSummaryRows = [
  {
    plan_id: "plan-1",
    plan_name: "示例奶茶品牌·春熙路商场店开店方案",
    version: {
      version_id: "ver-1",
      plan_id: "plan-1",
      version_no: 1,
      label: "商场店·第1版",
      display_name: "v1 商场店·第1版",
      status: "confirmed",
      created_at: "2026-01-02T10:00:00",
      summary: "初始投入 ¥305,000 / 月净利 ¥17,150 / 回本 17.8 个月",
      defaults_badge: "示例默认值（未核对）",
      initial_investment: 305000,
      monthly_net_profit: 17150,
      payback_months: 17.78,
    },
  },
  {
    plan_id: "plan-1",
    plan_name: "示例奶茶品牌·春熙路商场店开店方案",
    version: {
      version_id: "ver-2",
      plan_id: "plan-1",
      version_no: 2,
      label: "社区店·第2版",
      display_name: "v2 社区店·第2版",
      status: "draft",
      created_at: "2026-01-02T11:00:00",
      summary: "初始投入 ¥240,000 / 月净利 ¥12,000 / 回本 20.0 个月",
      defaults_badge: "示例默认值（未核对）",
      initial_investment: 240000,
      monthly_net_profit: 12000,
      payback_months: 20,
    },
  },
];

const plansFixture = {
  plans: [
    {
      plan_id: "plan-1",
      name: "示例奶茶品牌·春熙路商场店开店方案",
      version_count: 2,
    },
  ],
  all_versions: versionSummaryRows,
} as unknown as PlansListResponse;

const comparisonFixture: ComparisonResult = {
  columns: [
    {
      id: "ver-2",
      label: "社区店·第2版",
      plan_name: "示例奶茶品牌·春熙路商场店开店方案",
      version_no: 2,
      version_id: "ver-2",
      is_baseline: true,
    },
    {
      id: "ver-3",
      label: "社区店·第3版",
      plan_name: "示例奶茶品牌·春熙路商场店开店方案",
      version_no: 3,
      version_id: "ver-3",
    },
  ],
  baseline_index: 0,
  rows: [
    {
      key: "monthly_net_profit",
      label: "月净利",
      unit: "元/月",
      values: [12000, 17150],
      delta_vs_baseline: [0, 5150],
      kind: "number",
    },
    {
      key: "payback_months",
      label: "静态回本",
      unit: "月",
      values: [20, 17.78],
      delta_vs_baseline: [0, -2.22],
      kind: "number",
    },
  ],
  highlights: ["商场店月净利较社区店高 ¥5,150", "商场店回本更快"],
  warnings: ["对比含示例默认参数版本，结论仅供内部评估"],
  generated_at: "2026-01-02T12:30:00",
};

const compareFixture: CompareResponse = {
  comparison: comparisonFixture,
  table: { headers: ["指标"], rows: [] },
};

/* ------------------------------------------------------------------ */
/* 渲染与 fetch mock 辅助                                             */
/* ------------------------------------------------------------------ */

function ViewProbe() {
  const { state } = useWorkspace();
  return (
    <span role="status" aria-label="当前视图">
      {state.activeView}
    </span>
  );
}

function Seed({
  seed,
  children,
}: {
  seed: Partial<WorkspaceState>;
  children: ReactNode;
}) {
  const { dispatch } = useWorkspace();
  const [ready, setReady] = useState(false);
  useEffect(() => {
    dispatch({ type: "PATCH_STATE", patch: seed });
    setReady(true);
    // 仅在挂载时注入一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return ready ? <>{children}</> : null;
}

function renderCalc(seed?: Partial<WorkspaceState>) {
  return render(
    <WorkspaceProvider>
      <ToastProvider>
        {seed ? (
          <Seed seed={seed}>
            <CalcView />
            <ViewProbe />
          </Seed>
        ) : (
          <>
            <CalcView />
            <ViewProbe />
          </>
        )}
      </ToastProvider>
    </WorkspaceProvider>,
  );
}

function makeSeed(overrides: Partial<WorkspaceState> = {}): Partial<WorkspaceState> {
  return {
    meta: metaFixture,
    providerMode: "mock",
    dataMonth: "202609",
    profile: profileFixture,
    params: { ...baseParams },
    generated: true,
    planName: "示例奶茶品牌·春熙路商场店开店方案",
    defaultsConfirmed: false,
    snapshot: snapshotFixture,
    snapshotCache: { [siteMall.id]: snapshotFixture },
    currentSite: siteMall,
    candidates: [siteCommunity],
    ...overrides,
  };
}

function jsonResponse(payload: unknown, status = 200): Response {
  const text = JSON.stringify(payload);
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 422 ? "Unprocessable Entity" : status === 404 ? "Not Found" : "OK",
    headers: {
      get: (name: string) =>
        name.toLowerCase() === "content-type" ? "application/json" : null,
    },
    json: async () => payload,
    text: async () => text,
  } as unknown as Response;
}

interface MockCall {
  method: string;
  path: string;
  body: any;
  url: string;
}

type MockHandler = (body: any, call: MockCall) => { status?: number; body: any } | Promise<{ status?: number; body: any }>;

function installFetch(routes: Record<string, MockHandler>) {
  const calls: MockCall[] = [];
  const mock = vi.fn(async (input: any, init?: RequestInit) => {
    const url =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.toString()
          : String(input?.url ?? input);
    const path = url.replace(/^https?:\/\/[^/]+/, "").replace(/^\/api\/v1/, "");
    const method = (init?.method || "GET").toUpperCase();
    let body: any;
    if (typeof init?.body === "string") {
      try {
        body = JSON.parse(init.body);
      } catch {
        body = init.body;
      }
    }
    const call: MockCall = { method, path, body, url };
    calls.push(call);
    const handler = routes[`${method} ${path}`];
    if (!handler) {
      return jsonResponse({ error: { code: "NOT_FOUND", message: `未 mock 的请求：${method} ${path}` } }, 404);
    }
    const result = await handler(body, call);
    const status = result?.status ?? 200;
    return jsonResponse(result?.body ?? result, status);
  });
  vi.stubGlobal("fetch", mock);
  return { mock, calls };
}

function evalCalls(calls: MockCall[]): MockCall[] {
  return calls.filter((call) => call.method === "POST" && call.path === "/calc/evaluate");
}

function baseRoutes(overrides: Record<string, MockHandler> = {}): Record<string, MockHandler> {
  return {
    "POST /calc/evaluate": (body) => ({ body: buildEvaluateResponse(body) }),
    "POST /sessions/quick-default": () => ({ body: quickDefaultPayload }),
    "POST /calc/apply-template": (body) => ({
      body: {
        params: {
          ...baseParams,
          store_type: "community",
          monthly_rent: 9000,
          extras: { defaults_used: true },
        },
        template_label: body.template_key === "community" ? "社区店" : "商场店",
        detail: { location_scope: { label: "社区临街" } },
        assumptions: [{ text: "社区店模板假设", source: { kind: "assumption", label: "模板" } }],
        summary_rows: [
          ["位置范围", "社区临街商铺"],
          ["客流规律", "晚市高峰"],
        ],
      },
    }),
    "GET /location/samples": () => ({ body: { sites: [siteMall, siteCommunity] } }),
    "POST /calc/screen": () => ({ body: screenResponse }),
    "GET /plans": () => ({ body: plansFixture }),
    "POST /versions": (body) => {
      const version: PlanVersion = {
        version_id: "ver-3",
        plan_id: body.plan_id || "plan-1",
        version_no: 3,
        label: body.label,
        status: body.confirmed ? "confirmed" : "draft",
        profile: body.profile,
        site: body.site,
        snapshot: body.snapshot,
        params: body.params,
        assumptions: body.assumptions,
        revenue: body.revenue,
        calc: body.calc,
        confirmations: body.confirmations,
        created_at: "2026-01-02T12:00:00",
        extra: {},
      };
      return { body: { plan_id: version.plan_id, version } };
    },
    "POST /versions/compare": () => ({ body: compareFixture }),
    ...overrides,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

/* ------------------------------------------------------------------ */
/* 测试用例                                                           */
/* ------------------------------------------------------------------ */

describe("03 测算与方案对比视图", () => {
  it("无方案空态：提供前往对话与 quick-default 快速体验入口", async () => {
    const { calls } = installFetch(baseRoutes());
    renderCalc({ activeView: "calc" });

    expect(screen.getByRole("heading", { name: "测算与方案对比" })).toBeInTheDocument();
    expect(screen.getByText("还没有可测算的开店方案")).toBeInTheDocument();
    const toDialogue = screen.getByRole("button", { name: "前往对话开户" });
    const quick = screen.getByRole("button", { name: "使用示例默认方案（快速体验）" });
    expect(toDialogue).toBeInTheDocument();
    expect(quick).toBeInTheDocument();

    fireEvent.click(toDialogue);
    await waitFor(() =>
      expect(screen.getByRole("status", { name: "当前视图" })).toHaveTextContent("dialogue"),
    );

    fireEvent.click(quick);
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/sessions/quick-default")).toBe(true));
    const quickCall = calls.find((c) => c.path === "/sessions/quick-default");
    expect(quickCall?.body).toEqual({});

    // 载入示例方案后进入工作台并自动测算
    expect(await screen.findByRole("tab", { name: "核心参数与测算" })).toBeInTheDocument();
    await waitFor(() => expect(evalCalls(calls).length).toBeGreaterThanOrEqual(1), { timeout: 2000 });
    expect((await screen.findAllByText("¥17,150")).length).toBeGreaterThan(0);
  });

  it("首次自动测算 + 任意参数修改经 300ms 防抖重算（无闪烁），核对开关切换默认值", async () => {
    const { calls } = installFetch(baseRoutes());
    renderCalc(makeSeed());

    await waitFor(() => expect(evalCalls(calls)).toHaveLength(1));
    const initialBody = evalCalls(calls)[0].body;
    expect(initialBody.params.monthly_rent).toBe(15000);
    expect(initialBody.defaults_confirmed).toBe(false);
    expect(initialBody.use_peer).toBe(false);
    expect(initialBody.channel_model).toBeUndefined();
    expect(initialBody.seasonality).toBeUndefined();
    expect(await screen.findAllByText("¥17,150")).not.toHaveLength(0);

    // 展开「月度经营」分组（默认仅基础信息展开）
    const monthlyToggle = screen.getByRole("button", { name: /月度经营/ });
    expect(monthlyToggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(monthlyToggle);
    expect(monthlyToggle).toHaveAttribute("aria-expanded", "true");

    const rentInput = screen.getByRole("spinbutton", { name: "月租金（元/月）" });
    fireEvent.change(rentInput, { target: { value: "18000" } });
    // 300ms 内不立即重算
    expect(evalCalls(calls)).toHaveLength(1);
    fireEvent.change(rentInput, { target: { value: "19000" } });
    expect(evalCalls(calls)).toHaveLength(1);

    await waitFor(() => expect(evalCalls(calls)).toHaveLength(2), { timeout: 2000 });
    const secondBody = evalCalls(calls)[1].body;
    expect(secondBody.params.monthly_rent).toBe(19000);
    // 两次快速输入合并为一次重算，KPI 平滑刷新为 ¥13,150（17150 - 4000）
    expect((await screen.findAllByText("¥13,150")).length).toBeGreaterThan(0);
    // 页面未卸载：分段 Tab 始终存在
    expect(screen.getByRole("tab", { name: "核心参数与测算" })).toBeInTheDocument();

    // 成本参数来源核对开关：勾选后 defaults_confirmed=True
    const confirmCheckbox = screen.getByLabelText(/我已按实际加盟/);
    expect(confirmCheckbox).not.toBeChecked();
    fireEvent.click(confirmCheckbox);
    await waitFor(() => expect(evalCalls(calls).length).toBe(3), { timeout: 2000 });
    expect(evalCalls(calls)[2].body.defaults_confirmed).toBe(true);
    expect(await screen.findByText(/成本参数已核对：来源按「用户输入 \/ 已核对」标注/)).toBeInTheDocument();
  });

  it("422 参数校验错误行内中文提示，并保留上次有效结果", async () => {
    let failNext = false;
    const { calls } = installFetch(
      baseRoutes({
        "POST /calc/evaluate": (body) => {
          if (failNext && Number(body.params?.monthly_rent) >= 20000) {
            return {
              status: 422,
              body: {
                error: {
                  code: "VALIDATION_ERROR",
                  message: "参数校验失败：月租金必须小于 20000 元/月",
                  hint: "请降低月租金或调整预算",
                  field: "monthly_rent",
                },
              },
            };
          }
          return { body: buildEvaluateResponse(body) };
        },
      }),
    );
    renderCalc(makeSeed());
    await waitFor(() => expect(evalCalls(calls)).toHaveLength(1));
    expect(await screen.findAllByText("¥17,150")).not.toHaveLength(0);

    const monthlyToggle = screen.getByRole("button", { name: /月度经营/ });
    fireEvent.click(monthlyToggle);
    failNext = true;
    fireEvent.change(screen.getByRole("spinbutton", { name: "月租金（元/月）" }), {
      target: { value: "25000" },
    });

    await waitFor(() => expect(evalCalls(calls)).toHaveLength(2), { timeout: 2000 });
    const alert = await screen.findByText("参数校验失败：月租金必须小于 20000 元/月");
    expect(alert).toBeInTheDocument();
    expect(screen.getByText(/建议：请降低月租金或调整预算/)).toBeInTheDocument();
    expect(screen.getByText(/字段：monthly_rent/)).toBeInTheDocument();
    // 旧结果保留，无闪烁/不清空
    expect(screen.getAllByText("¥17,150").length).toBeGreaterThan(0);
    expect(screen.getByText(/校验未通过，已保留上次有效结果/)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "核心参数与测算" })).toBeInTheDocument();
  });

  it("场景模板套用：请求体、参数替换、要点折叠与自动重算", async () => {
    const { calls } = installFetch(baseRoutes());
    renderCalc(makeSeed());
    await waitFor(() => expect(evalCalls(calls)).toHaveLength(1));

    const templateSelect = screen.getByLabelText("选择场景模板");
    fireEvent.change(templateSelect, { target: { value: "community" } });
    fireEvent.click(screen.getByRole("button", { name: "套用模板参数（可继续编辑）" }));

    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.path === "/calc/apply-template")).toBe(true),
    );
    const applyCall = calls.find((c) => c.path === "/calc/apply-template")!;
    expect(applyCall.body.template_key).toBe("community");
    expect(applyCall.body.base_params.monthly_rent).toBe(15000);

    // 套用后参数被替换，并在 300ms 防抖后用新参数重算
    await waitFor(
      () => {
        const list = evalCalls(calls);
        expect(list.length).toBe(2);
        expect(list[1].body.params.monthly_rent).toBe(9000);
        expect(list[1].body.params.store_type).toBe("community");
      },
      { timeout: 2000 },
    );

    const pointsToggle = screen.getByRole("button", { name: /已套用模板：社区店（查看模板要点）/ });
    fireEvent.click(pointsToggle);
    expect(await screen.findByText("社区临街商铺")).toBeInTheDocument();
    expect(screen.getByText("晚市高峰")).toBeInTheDocument();
    expect(screen.getByLabelText(/我已按实际加盟/)).not.toBeChecked();
  });

  it("P1/P2-2 高级开关默认关闭且注明不改基线，开启后进入请求体并渲染蒙特卡洛/淡旺季/合同结果", async () => {
    const { calls } = installFetch(baseRoutes());
    renderCalc(makeSeed());
    await waitFor(() => expect(evalCalls(calls)).toHaveLength(1));

    fireEvent.click(screen.getByRole("tab", { name: "概率压力与合同" }));

    expect(screen.getByText(/P1 \/ P2-2 高级开关默认关闭/)).toBeInTheDocument();
    const channelBox = screen.getByLabelText(/启用双渠道营收与成本联动/);
    const seasonBox = screen.getByLabelText(/启用淡旺季 12 个月季节系数/);
    const leaseBox = screen.getByLabelText(/启用租约生命周期/);
    const franchiseBox = screen.getByLabelText(/启用加盟合同体检/);
    expect(channelBox).not.toBeChecked();
    expect(seasonBox).not.toBeChecked();
    expect(leaseBox).not.toBeChecked();
    expect(franchiseBox).not.toBeChecked();
    expect(screen.getByText("淡旺季现金流时间轴未启用：可勾选上方「启用淡旺季 12 个月季节系数与爬坡期逐月现金流时间轴」后查看。")).toBeInTheDocument();
    expect(screen.getByText(/未启用合同生命周期/)).toBeInTheDocument();

    // 蒙特卡洛 3 张直方图始终可用
    expect(screen.getByRole("img", { name: /稳态月净利分布/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /首年累计经营利润分布/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /回本周期分布/ })).toBeInTheDocument();
    expect(screen.getAllByText(/首年累计经营亏损概率/).length).toBeGreaterThan(0);

    fireEvent.click(channelBox);
    fireEvent.click(seasonBox);
    fireEvent.click(leaseBox);
    fireEvent.click(franchiseBox);

    await waitFor(() => expect(evalCalls(calls).length).toBe(2), { timeout: 2000 });
    const body = evalCalls(calls)[1].body;
    expect(body.channel_model).toMatchObject({ enabled: true, cap_at_capacity: false });
    expect(body.channel_model.delivery_share).toBeCloseTo(0.3, 5);
    expect(body.seasonality).toEqual({ enabled: true, opening_month: 4 });
    expect(body.lease_contract).toMatchObject({
      enabled: true,
      lease_term_months: 36,
      pre_open_decoration_months: 2,
      rent_free_months: 1,
      discount_rate_annual: 0.08,
    });
    expect(body.franchise_contract).toMatchObject({ enabled: true, authorization_months: 36, protection_radius_m: 500 });

    // 结果区渲染：淡旺季时间轴 + 合同生命周期指标卡/表格
    expect(await screen.findByText("合同生命周期结果（P2-2）")).toBeInTheDocument();
    expect(screen.getAllByText("¥95,000").length).toBeGreaterThan(0);
    expect(screen.getAllByText("28.0%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("1.75").length).toBeGreaterThan(0);
    expect(screen.getAllByText("¥12,000").length).toBeGreaterThan(0);
    expect(screen.getAllByText("¥345,000").length).toBeGreaterThan(0);
    expect(screen.getByRole("img", { name: /淡旺季 \+ 爬坡期累计现金流/ })).toBeInTheDocument();
    expect(screen.getAllByText(/15\.20/).length).toBeGreaterThan(0);
  });

  it("P0 开关默认关闭：参考店校准、多点位横向校准与招商口径核验开启后才进入请求体并渲染结果", async () => {
    const { calls } = installFetch(baseRoutes());
    renderCalc(makeSeed({ fieldAudit: { property_status: "pass" } }));
    await waitFor(() => expect(evalCalls(calls)).toHaveLength(1));
    const firstBody = evalCalls(calls)[0].body;
    expect(firstBody.use_peer).toBe(false);
    expect(firstBody.reference_store).toBeUndefined();
    expect(firstBody.franchise_claim).toBeUndefined();

    expect(screen.getByText(/参考店校准（可选，P0-1；默认关闭，不改基线）/)).toBeInTheDocument();
    const peerBox = screen.getByLabelText(/启用多点位横向相对校准/);
    expect(peerBox).not.toBeChecked();

    // 展开参考店校准并填写 → 勾选启用
    const refToggle = screen.getByRole("button", { name: /参考店校准（可选，P0-1；默认关闭，不改基线）/ });
    fireEvent.click(refToggle);
    fireEvent.change(screen.getByLabelText("参考店日客流"), { target: { value: "120" } });
    fireEvent.change(screen.getByLabelText("参考店同口径客流指数（日均）"), { target: { value: "200000" } });
    fireEvent.change(screen.getByLabelText("参考店客单价（可选）"), { target: { value: "36" } });
    fireEvent.click(screen.getByLabelText(/使用参考店校准/));
    fireEvent.click(peerBox);

    // 招商口径核验折叠抽屉
    const claimToggle = screen.getByRole("button", { name: /招商口径核验（P0-4/ });
    fireEvent.click(claimToggle);
    fireEvent.change(screen.getByLabelText("招商宣称月营收（可选）"), { target: { value: "200000" } });
    fireEvent.change(screen.getByLabelText("招商宣称日客流（可选）"), { target: { value: "260" } });

    await waitFor(() => expect(evalCalls(calls).length).toBe(2), { timeout: 2000 });
    const body = evalCalls(calls)[1].body;
    expect(body.use_peer).toBe(true);
    expect(body.reference_store).toMatchObject({
      daily_customers: 120,
      traffic_index: 200000,
      average_order_value: 36,
    });
    expect(body.franchise_claim).toMatchObject({ daily_customers: 260, monthly_revenue: 200000 });
    expect(body.field_audit).toEqual({ property_status: "pass" });

    // 渲染 P0 结果：横向对比、营收区间、位置诊断、招商照妖镜
    expect(await screen.findByText("多点位横向对比（estimate_batch → peer_relative 半校准）")).toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) =>
          element?.tagName === "P" &&
          Boolean(element.textContent?.includes("校准方式：参考店校准")),
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/¥50,000 ~ ¥72,000（中位 ¥60,000）/).length).toBeGreaterThan(0);
    expect(screen.getByText(/P0 位置特征诊断（决策链路）/)).toBeInTheDocument();
    expect(screen.getByText(/客群-品类匹配度/)).toBeInTheDocument();
    expect(screen.getByText(/明显偏乐观（触发 CLAIM_OVER_OPTIMISTIC）/)).toBeInTheDocument();
  });

  it("核心参数与测算：决策门禁、逆向底线、P&L、三情景/现金流/龙卷风、画像规则与来源", async () => {
    const { calls } = installFetch(baseRoutes());
    renderCalc(makeSeed());
    await waitFor(() => expect(evalCalls(calls)).toHaveLength(1));
    expect((await screen.findAllByText("¥17,150")).length).toBeGreaterThan(0);

    // 三层决策门禁与逆向底线
    expect(screen.getByRole("heading", { name: "三层决策门禁" })).toBeInTheDocument();
    expect(screen.getAllByText("可谈判优化").length).toBeGreaterThan(0);
    expect(screen.getAllByText("红线拦截").length).toBeGreaterThan(0);
    expect(screen.getAllByText("前置核实").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/租金偏高/).length).toBeGreaterThan(0);
    expect(screen.getByRole("heading", { name: "逆向底线与安全边际" })).toBeInTheDocument();
    expect(screen.getByText("最高可承受月租金（含押金联动）")).toBeInTheDocument();
    expect(screen.getByText("¥35,000 元/月")).toBeInTheDocument();
    expect(screen.getByText("-18.0%（预估中位低于保本线）")).toBeInTheDocument();

    // 核心 KPI 与 P&L / 成本明细
    expect(screen.getAllByText("¥305,000").length).toBeGreaterThan(0);
    expect(screen.getAllByText("初始投入明细").length).toBeGreaterThan(0);
    expect(screen.getByText("月度损益表（稳态月，P&L）")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "初始投入明细" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "月度损益表" })).toBeInTheDocument();
    expect(screen.getByText("月总成本（合计）")).toBeInTheDocument();

    // 图表：三情景条形 / 累计现金流 / 龙卷风与敏感性表
    expect(screen.getByRole("img", { name: /三情景月净利双向条形图/ })).toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: /累计净现金流/ }).length).toBeGreaterThan(0);
    expect(screen.getByRole("img", { name: /多因素敏感性龙卷风图/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "基准档" })).toBeInTheDocument();
    const paybackChip = screen.getByRole("button", { name: "回本周期" });
    fireEvent.click(paybackChip);
    expect(paybackChip).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("img", { name: /多因素敏感性龙卷风图：暂无数据/ })).toBeInTheDocument();

    // 画像规则表与来源
    expect(screen.getByText("画像规则适配记录（按画像调整参数）")).toBeInTheDocument();
    expect(screen.getByText("风险偏好回本目标")).toBeInTheDocument();
    expect(screen.getByText("平衡型风险偏好采用温和保守情景")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /数据来源与测算来源/ }));
    expect(await screen.findByText(/行业基准租金/)).toBeInTheDocument();
  });

  it("P2-1 多点位批量筛选：2–10 候选点调用 /calc/screen，渲染排名、帕累托、雷达、踩点优先级与谈判筹码", async () => {
    const { calls } = installFetch(baseRoutes());
    renderCalc(makeSeed({ fieldAudit: { property_status: "pass" } }));
    await waitFor(() => expect(evalCalls(calls)).toHaveLength(1));

    fireEvent.click(screen.getByRole("tab", { name: "多点位批量筛选" }));
    await waitFor(() => expect(calls.some((c) => c.method === "GET" && c.path === "/location/samples")).toBe(true));

    const mallChip = await screen.findByRole("button", { name: /春熙路商场店（商场店）/ });
    const communityChip = screen.getByRole("button", { name: /玉林社区店（社区店）/ });
    await waitFor(() => {
      expect(mallChip).toHaveAttribute("aria-pressed", "true");
      expect(communityChip).toHaveAttribute("aria-pressed", "true");
    });

    // 少于 2 个候选点时行内提示
    fireEvent.click(communityChip);
    expect(communityChip).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(screen.getByRole("button", { name: "运行多候选点位批量筛选" }));
    expect((await screen.findAllByText("请至少选择 2 个候选点位后再进行批量筛选。")).length).toBeGreaterThan(0);
    fireEvent.click(communityChip);

    fireEvent.click(screen.getByRole("button", { name: "运行多候选点位批量筛选" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/calc/screen")).toBe(true));
    const screenCall = calls.find((c) => c.path === "/calc/screen")!;
    expect(screenCall.body.sites).toHaveLength(2);
    // 当前点位排在 sites[0]（顶层 field_audit 只应用于当前点）
    expect(screenCall.body.sites[0].id).toBe("site-mall");
    expect(screenCall.body.sites[1].id).toBe("site-community");
    expect(screenCall.body.mode).toBe("mock");
    expect(screenCall.body.month).toBe("202609");
    expect(screenCall.body.snapshot_cache["site-mall"].site.id).toBe("site-mall");
    expect(screenCall.body.field_audit).toEqual({ property_status: "pass" });

    // 排名表
    expect(await screen.findByRole("heading", { name: /候选点综合筛选排名（门禁优先字典序）/ })).toBeInTheDocument();
    expect(screen.getByText("#1")).toBeInTheDocument();
    expect(screen.getAllByText("春熙路商场店（商场店）").length).toBeGreaterThan(0);
    expect(screen.getByText("82.4")).toBeInTheDocument();
    expect(screen.getAllByText("★ 帕累托前沿").length).toBeGreaterThan(0);
    // 帕累托散点图 + TOP3 雷达图
    expect(screen.getByRole("img", { name: /帕累托/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /雷达图/ })).toBeInTheDocument();
    // 实地踩点优先级与谈判筹码
    expect(screen.getByRole("heading", { name: "实地踩点优先级清单" })).toBeInTheDocument();
    expect(screen.getByText("校准方式较弱，建议实地核实客流")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /玉林社区店 · 谈判筹码/ })).toBeInTheDocument();
    expect(screen.getByText(/月租金高于目标回本上限，可要求降租 8%/)).toBeInTheDocument();
  });

  it("保存新版本（标签 + 保存即确认）与 2–3 版本对比，并可前往报告", async () => {
    const { calls } = installFetch(baseRoutes());
    renderCalc(makeSeed({ planId: "plan-1", planName: "示例奶茶品牌·春熙路商场店开店方案" }));
    await waitFor(() => expect(evalCalls(calls)).toHaveLength(1));
    expect((await screen.findAllByText("¥17,150")).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("tab", { name: "保存与多方案对比" }));
    await waitFor(() => expect(calls.some((c) => c.method === "GET" && c.path === "/plans")).toBe(true));

    // 已保存版本列表
    expect(await screen.findByText("商场店·第1版")).toBeInTheDocument();
    expect(screen.getByText("社区店·第2版")).toBeInTheDocument();

    const labelInput = screen.getByLabelText("版本标签（可编辑）");
    await waitFor(() => expect(labelInput).toHaveValue("春熙路商场店·第3版"));
    fireEvent.change(labelInput, { target: { value: "社区店·第3版" } });
    const confirmBox = screen.getByLabelText(/保存时即确认版本/);
    fireEvent.click(confirmBox);
    expect(confirmBox).toBeChecked();

    fireEvent.click(screen.getByRole("button", { name: "保存为新版本" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/versions")).toBe(true));
    const saveCall = calls.find((c) => c.path === "/versions")!;
    expect(saveCall.body.label).toBe("社区店·第3版");
    expect(saveCall.body.confirmed).toBe(true);
    expect(saveCall.body.plan_id).toBe("plan-1");
    expect(saveCall.body.calc.total_initial_investment).toBe(305000);
    expect(saveCall.body.params.extras.defaults_used).toBe(true);
    expect(saveCall.body.site.id).toBe("site-mall");

    // 新版本进入列表，标签与状态徽章可见
    await waitFor(() => expect(screen.getByText("社区店·第3版")).toBeInTheDocument());
    const table = screen.getByRole("table", { name: "已保存版本列表" });
    expect(within(table).getByText("v3")).toBeInTheDocument();
    expect(within(table).getByText("社区店·第3版")).toBeInTheDocument();
    expect(within(table).getAllByText("已确认").length).toBeGreaterThan(0);

    // 默认选中最近 2 个版本（含新保存的 v3）→ 生成对比 → ComparisonPanel
    const v3Chip = await screen.findByRole("button", { name: /v3 社区店·第3版/ });
    await waitFor(() => expect(v3Chip).toHaveAttribute("aria-pressed", "true"));
    const compareButton = screen.getByRole("button", { name: "生成对比" });
    fireEvent.click(compareButton);
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/versions/compare")).toBe(true));
    const compareCall = calls.find((c) => c.path === "/versions/compare")!;
    expect(compareCall.body.version_ids).toHaveLength(2);
    expect(compareCall.body.version_ids).toContain("ver-3");

    expect(await screen.findByRole("heading", { name: "对比结果" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: /多方案对比表/ })).toBeInTheDocument();
    expect(screen.getByText("商场店月净利较社区店高 ¥5,150")).toBeInTheDocument();
    expect(screen.getByText("+¥5,150")).toBeInTheDocument();

    // 下一步前往报告
    fireEvent.click(screen.getByRole("button", { name: "下一步：前往报告" }));
    await waitFor(() =>
      expect(screen.getByRole("status", { name: "当前视图" })).toHaveTextContent("report"),
    );
  });
});
