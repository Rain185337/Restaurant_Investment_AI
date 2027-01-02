import { createElement, useEffect, type ReactNode } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import ReportView from "@/views/report";
import ToastProvider from "@/components/ui/ToastProvider";
import { useWorkspace, WorkspaceProvider, type WorkspaceState } from "@/store/workspace";
import type {
  CalcResult,
  ComparisonResult,
  CostParams,
  EvaluateResponse,
  PlansListResponse,
  ReportBuildResponse,
  ReportData,
  SiteRankingResult,
  SiteSnapshot,
  SiteSpec,
  UserProfile,
} from "@/types/api";
import {
  DISCLAIMER_BANNER,
  INDEX_NOTE,
  LIVE_BADGE,
  MOCK_BADGE,
} from "@/utils/compliance";

/* ------------------------------------------------------------------ */
/* 测试环境辅助                                                        */
/* ------------------------------------------------------------------ */

const baseMatchMedia = window.matchMedia?.bind(window);
const CHINESE_FILENAME = "开店投资分析报告_春熙路商圈商场店_2026-09-20.md";
const baseCreateObjectURL = URL.createObjectURL;
const baseRevokeObjectURL = URL.revokeObjectURL;

beforeAll(() => {
  // 直接展示终值（MetricCard count-up / reveal 均降级为静态）
  window.matchMedia = ((query: string) => ({
    matches: query.includes("prefers-reduced-motion"),
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
  // jsdom 不实现 Blob URL：提供稳定桩（下载定时器 revoke 时也保持可用）
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    writable: true,
    value: vi.fn(() => "blob:report-download"),
  });
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    writable: true,
    value: vi.fn(),
  });
});

afterAll(() => {
  if (baseMatchMedia) window.matchMedia = baseMatchMedia as typeof window.matchMedia;
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    writable: true,
    value: baseCreateObjectURL,
  });
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    writable: true,
    value: baseRevokeObjectURL,
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

interface FetchCall {
  url: string;
  method: string;
  body: any;
}

interface MockHeaders {
  get: (name: string) => string | null;
}

function makeHeaders(record: Record<string, string>): MockHeaders {
  const lower: Record<string, string> = {};
  for (const [key, value] of Object.entries(record)) lower[key.toLowerCase()] = value;
  return { get: (name: string) => lower[name.toLowerCase()] ?? null };
}

function fakeResponse(options: {
  status?: number;
  body?: unknown;
  text?: string;
  headers?: Record<string, string>;
}): Response {
  const status = options.status ?? 200;
  const headers = options.headers ?? {};
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? "OK" : "Error",
    headers: makeHeaders(headers),
    json: async () => options.body,
    text: async () => options.text ?? JSON.stringify(options.body ?? {}),
  } as unknown as Response;
}

interface FetchHandlers {
  plans?: PlansListResponse;
  plansError?: string;
  build?: (body: any) => ReportBuildResponse;
  buildError?: { status: number; message: string; hint?: string };
  download?: (body: any) => { filename: string; markdown: string };
}

function installFetch(handlers: FetchHandlers = {}) {
  const calls: FetchCall[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method || "GET").toUpperCase();
    const rawBody = typeof init?.body === "string" ? init.body : undefined;
    const body = rawBody ? JSON.parse(rawBody) : undefined;
    calls.push({ url, method, body });

    if (url.endsWith("/plans")) {
      if (handlers.plansError) {
        return fakeResponse({
          status: 500,
          body: { error: { code: "INTERNAL_ERROR", message: handlers.plansError } },
          headers: { "content-type": "application/json" },
        });
      }
      return fakeResponse({
        body: handlers.plans ?? { plans: [], all_versions: [] },
        headers: { "content-type": "application/json" },
      });
    }
    if (url.endsWith("/reports/build")) {
      if (handlers.buildError) {
        return fakeResponse({
          status: handlers.buildError.status,
          body: {
            error: {
              code: handlers.buildError.status === 422 ? "VALIDATION_ERROR" : "INTERNAL_ERROR",
              message: handlers.buildError.message,
              hint: handlers.buildError.hint,
            },
          },
          headers: { "content-type": "application/json" },
        });
      }
      const payload = handlers.build ? handlers.build(body) : makeBuildResponse();
      return fakeResponse({
        body: payload,
        headers: { "content-type": "application/json" },
      });
    }
    if (url.endsWith("/reports/download")) {
      const payload = handlers.download
        ? handlers.download(body)
        : {
            filename: body?.filename || CHINESE_FILENAME,
            markdown: body?.markdown || "# report",
          };
      return fakeResponse({
        text: payload.markdown,
        headers: {
          "content-type": "text/markdown; charset=utf-8",
          "content-disposition": `attachment; filename="report.md"; filename*=UTF-8''${encodeURIComponent(
            payload.filename,
          )}`,
        },
      });
    }
    return fakeResponse({
      status: 404,
      body: { error: { code: "NOT_FOUND", message: "not found" } },
      headers: { "content-type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

/* ------------------------------------------------------------------ */
/* 固定业务夹具                                                        */
/* ------------------------------------------------------------------ */

const siteFixture: SiteSpec = {
  id: "site-1",
  name: "春熙路商圈商场店",
  type: "mall",
  city: "成都",
  business_district: "春熙路商圈",
  is_mock: true,
};

const snapshotFixture: SiteSnapshot = {
  site: siteFixture,
  is_mock: true,
  month: "202609",
  sources: [],
};

const profileFixture: UserProfile = {
  city: "成都",
  store_type: "mall",
  business_district: "春熙路商圈",
  budget: 300000,
  risk_preference: "balanced",
};

const paramsFixture: CostParams = {
  store_type: "mall",
  monthly_rent: 42000,
  daily_customers: 95,
  average_order_value: 20,
  extras: { defaults_used: true },
};

const calcFixture: CalcResult = {
  total_initial_investment: 305000,
  monthly_revenue: 40097,
  monthly_total_cost: 36232,
  monthly_net_profit: 3865,
  profit_margin: 0.096,
  payback_months: 78.9,
  cumulative_payback_month: 78.9,
  break_even_daily_customers: 86,
  break_even_daily_customers_rounded: 86,
  break_even_monthly_revenue: 36000,
  fixed_monthly_costs: 24000,
  initial_investment_items: [],
  monthly_cost_items: [],
  scenarios: {},
  sensitivity: [],
  tornado: [],
};

const evalResultFixture: EvaluateResponse = {
  effective_params: paramsFixture,
  revenue: null,
  profile_rules: null,
  calc: calcFixture,
  decision_support: null,
  monte_carlo: null,
  cashflow_timeline: null,
  lifecycle: null,
  hints: [],
  warnings: [],
};

const comparisonFixture: ComparisonResult = {
  columns: [
    { id: "v1", label: "基准版本", plan_name: "成都春熙路奶茶店", version_no: 1, is_baseline: true },
    { id: "v2", label: "优化版本", plan_name: "成都春熙路奶茶店", version_no: 2 },
  ],
  baseline_index: 0,
  rows: [
    {
      key: "monthly_net_profit",
      label: "月净利",
      unit: "元/月",
      values: [3865, 9200],
      delta_vs_baseline: [0, 5335],
      kind: "number",
    },
  ],
  highlights: ["优化版本月净利较基准版本高 ¥5,335"],
  warnings: [],
  generated_at: "2026-09-20T10:00:00",
};

const rankingFixture: SiteRankingResult = {
  risk_preference: "balanced",
  ranking: [
    {
      candidate_id: "cand-1",
      label: "春熙路商圈商场店",
      rank: 1,
      gate_status: "blue_verify_first",
      gate_label: "🔵 前置核实",
      score: 82.5,
      dimensions: {
        payback_speed: 80,
        downside_safety: 70,
        location_fit: 90,
        capital_efficiency: 85,
      },
      monthly_net_profit: 12000,
      first_year_loss_prob: 0.15,
      is_pareto_optimal: true,
    },
    {
      candidate_id: "cand-2",
      label: "社区店候选点",
      rank: 2,
      gate_status: "amber_negotiate",
      gate_label: "🟡 可谈判优化",
      score: 68,
      dimensions: {
        payback_speed: 70,
        downside_safety: 60,
        location_fit: 70,
        capital_efficiency: 72,
      },
      monthly_net_profit: 6000,
      first_year_loss_prob: 0.3,
      is_pareto_optimal: false,
    },
  ],
  pareto_frontier: ["cand-1"],
  negotiation_points: [
    {
      candidate_id: "cand-1",
      label: "春熙路商圈商场店",
      talking_points: ["要求免租期 2 个月", "物业费按 50% 计"],
    },
  ],
  disclaimer: "多候选排序仅用于内部评估，不构成投资建议。",
};

const SAMPLE_MARKDOWN = "# 奶茶店 开店投资分析报告\n\n## 免责声明\n\n本报告不构成投资建议。\n";

function makeReport(metaOverrides: Record<string, any> = {}): ReportData {
  return {
    title: "奶茶店 开店投资分析报告",
    subtitle: "商场店 · 春熙路商圈商场店 · 统计月份 202609 · 示例数据（mock）— 非真实 MCP 返回",
    generated_at: "2026-09-20T10:30:00+08:00",
    summary: "执行摘要：初始投入 305,000 元，稳态月净利 3,865 元。",
    key_metrics: [
      { label: "初始投入", value: "305,000", unit: "元", source: "[S1] 用户输入" },
      { label: "月营收（中性）", value: "40,097", unit: "元/月", source: "[S2] 确定性测算口径" },
      { label: "月净利（中性）", value: "3,865", unit: "元/月", source: "[S2] 确定性测算口径" },
      { label: "静态回本", value: "78.9 个月", unit: "", source: "[S2] 确定性测算口径" },
      { label: "保本日客流", value: "86.0", unit: "人/日", source: "[S3] 保本口径" },
    ],
    sections: [
      {
        key: "comparison",
        title: "方案对比",
        body: "对比表并列展示各方案/版本的测算结果。",
        level: 2,
        tables: [
          {
            title: "方案对比",
            headers: ["指标", "基准版本", "优化版本"],
            rows: [["月净利", "¥3,865", "¥9,200"]],
            note: "",
          },
        ],
      },
    ],
    risks: [
      {
        code: "PAYBACK_TOO_LONG",
        title: "回本周期偏长",
        severity: "high",
        message: "静态回本超过目标阈值",
        evidence: "回本 78.9 个月",
        suggestion: "压缩初始投入或重谈租金",
      },
      {
        code: "COST_DEFAULTS_USED",
        title: "成本参数为示例默认值",
        severity: "medium",
        message: "部分成本参数尚未按实际报价核对",
        evidence: "defaults_used=True",
        suggestion: "核对加盟 / 租金 / 装修报价",
      },
      {
        code: "MOCK_DATA",
        title: "位置数据为示例数据",
        severity: "low",
        message: "mock 数据仅用于体验",
        evidence: "is_mock=True",
        suggestion: "实地复核客流",
      },
    ],
    verification_checklist: [
      "到店实地数 3 个工作日过路客流",
      "向商场招商索取真实租金与免租条款",
      "核对品牌方直营店 POS 流水",
    ],
    sources: [
      { kind: "user", label: "用户输入：初始投入与月度经营参数" },
      {
        kind: "mcp",
        label: "位置数据快照",
        tool: "mock_snapshot",
        month: "202609",
        is_mock: true,
        note: "mock 位置数据",
      },
      { kind: "assumption", label: "确定性测算口径", is_mock: true },
    ],
    assumptions: [
      {
        text: "三情景假设：乐观/中性/悲观由客流系数与食材成本率变动构造",
        source: { kind: "assumption", label: "三情景假设", is_mock: true },
        field: "scenarios",
      },
      {
        text: "静态回本 = 初始投入 ÷ 稳态月净利（未折现）",
        source: { kind: "assumption", label: "回本口径" },
        field: "payback_months",
        note: "未折现",
      },
    ],
    applied_rules: [
      {
        rule: "PAYBACK_THRESHOLD",
        label: "回本阈值提示",
        field: "payback_months",
        before: 24,
        after: 36,
        reason: "风险偏好保守",
        severity: "medium",
        source: { kind: "assumption", label: "profile_rules", is_mock: true },
      },
    ],
    disclaimer: DISCLAIMER_BANNER,
    markdown: SAMPLE_MARKDOWN,
    meta: {
      is_mock: true,
      defaults_used: true,
      site_name: "春熙路商圈商场店",
      has_comparison: true,
      decision_gate: {
        gate_status: "red_blocked",
        gate_label: "🔴 红线拦截",
        gate_text: "存在不可整改硬伤或高风险项，不建议直接签约",
        counts: { hard_kill: 1, negotiable: 1, verify_required: 1 },
        hard_kill: [{ code: "PAYBACK_TOO_LONG", title: "回本周期偏长", severity: "high" }],
        negotiable: [{ code: "RENT_HIGH", title: "租金偏高", severity: "medium" }],
        verify_required: [{ code: "MOCK_DATA", title: "位置数据为示例数据", severity: "low" }],
      },
      reverse_stress: {
        target_payback_months: 24,
        max_affordable_rent: 30000,
        rent_gap: 12000,
        rent_cut_pct: 0.2857,
        required_daily_customers: 120,
        safety_margin_pct: -0.25,
        stress_monthly_net_cashflow: -10851,
        working_capital_runway_months: 6.5,
        budget_buffer_runway_months: 8.2,
        rent: { note: "含押金联动的逆向保本闭式解" },
        cash_runway: { stress_revenue_ratio: 0.6 },
      },
      franchise_claim: {
        provided: true,
        claimed_monthly_revenue: 90000,
        ratio_vs_base: 2.2,
        ratio_vs_high: 1.3,
        implied_sales_per_sqm: 3000,
        over_optimistic: true,
        due_diligence: "索取直营店近 6 个月 POS 流水与租金合同",
      },
      monte_carlo: {
        n_trials: 5000,
        seed: 42,
        threshold_months: 24,
        profit_p10: -9000,
        profit_p50: 3600,
        profit_p90: 15000,
        monthly_loss_prob: 0.22,
        first_year_profit_p10: -80000,
        first_year_profit_p50: 12000,
        first_year_profit_p90: 140000,
        first_year_loss_prob: 0.35,
        payback_overall_p50: 60,
        payback_overall_p90: 120,
        payback_p50: 48,
        payback_p90: 84,
        recoverable_prob: 0.65,
        unrecoverable_prob: 0.35,
        payback_within_threshold_prob: 0.2,
        cash_crunch_prob: 0.18,
        histograms: {
          steady_profit: { bin_edges: [-10000, 0, 10000], counts: [100, 400] },
          first_year_profit: { bin_edges: [-100000, 0, 100000], counts: [120, 380] },
          payback: { bin_edges: [0, 48, 96], counts: [200, 300] },
        },
      },
      channel_summary: {
        enabled: true,
        delivery_share: 0.3,
        delivery_share_source: "品类默认",
        delivery_aov_multiplier: 1.15,
        bike_area_km2: 4.2,
        bike_reach_factor: 1.05,
        levels: {
          base: {
            dine_in_daily_orders: 80.5,
            delivery_daily_orders: 34.5,
            dine_in_monthly_revenue: 28000,
            delivery_monthly_revenue: 12000,
          },
        },
        delivery_commission_rate: 0.18,
        monthly_delivery_revenue: 12000,
        monthly_delivery_orders: 1000,
        packaging_cost_per_order: 1.5,
      },
      field_audit: {
        provided: true,
        property: {
          provided: true,
          blocked: false,
          remediable: [{ key: "power", label: "电路容量" }],
          key_risks: [{ key: "exhaust", label: "排烟" }],
        },
        micro_exposure: { provided: true, score: 3.8, factor: 0.92 },
        daily_range: { low: 70, base: 95, high: 130 },
        daily_meta: { mode: "footfall_funnel" },
      },
      cashflow_timeline: {
        opening_month: 3,
        horizon_months: 24,
        seasonality_source: "品类季节系数（示例）",
        seasonal_payback_month: 55.5,
        peak_operating_deficit: -45000,
        trough_month: 4,
        trough_calendar_month: 6,
        working_capital: 50000,
        working_capital_breached: false,
        payback_note: "含 6 个月爬坡与淡旺季系数",
        monthly_series: [],
      },
      lifecycle_cashflow: {
        enabled: true,
        lease_term_months: 36,
        pre_open_decoration_months: 1.5,
        rent_free_months: 1,
        pre_open_cash_burn: 12000,
        lifecycle_payback_month: 30.5,
        lease_coverage_ratio: 0.85,
        post_payback_profit_months: 5.5,
        lease_term_net_profit: 210000,
        lease_term_net_profit_with_deposit: 240000,
        npv: 38000,
        irr_annual: 0.21,
        peak_total_cash_need: 320000,
        payback_note: "租期内可回本",
        annual_summaries: [
          {
            year_number: 1,
            months: 12,
            revenue: 420000,
            rent_paid: 120000,
            net_cashflow: 30000,
            profit_margin: 0.07,
          },
        ],
      },
      site_ranking: rankingFixture,
      actuals_review: {
        latest: {
          month: "202610",
          predicted_profit: 3865,
          actual_profit: 1200,
          profit_error: -2665,
          delta_total: -2665,
          dominant_factor_label: "客流与营业天数",
          dominant_contribution: -1800,
          identity_residual: 0,
          diagnosis: "实绩低于预测，主因是日客流不足。",
          delta_customers: -1800,
          delta_aov: -200,
          delta_variable_cost_rate: -300,
          delta_fixed_cost: -100,
          delta_revenue_structure: -200,
          delta_consistency: -65,
        },
        empirical: {
          n: 3,
          suggested_factor: 0.92,
          applied: false,
        },
      },
      ...metaOverrides,
    },
  };
}

function makeBuildResponse(overrides: Partial<ReportBuildResponse> = {}): ReportBuildResponse {
  const report = makeReport();
  return {
    report,
    filename: CHINESE_FILENAME,
    markdown: report.markdown,
    source_label: "当前测算（未保存）",
    calibration: "uncalibrated",
    defaults_used: true,
    key_metrics_rows: report.key_metrics.map((metric) => [
      metric.label ?? "",
      metric.value ?? "",
      metric.unit ?? "",
      metric.source ?? "",
    ]),
    ...overrides,
  };
}

const workspacePatch: Partial<WorkspaceState> = {
  evalResult: evalResultFixture,
  profile: profileFixture,
  params: paramsFixture,
  currentSite: siteFixture,
  snapshot: snapshotFixture,
  assumptions: [],
  confirmations: [],
  pendingFields: [],
  planId: "plan-1",
  compareResult: comparisonFixture,
  siteRanking: rankingFixture,
};

const plansWithVersion: PlansListResponse = {
  plans: [{ plan_id: "plan-1", name: "成都春熙路奶茶店" }],
  all_versions: [
    {
      plan_id: "plan-1",
      plan_name: "成都春熙路奶茶店",
      version: {
        version_id: "ver-1",
        plan_id: "plan-1",
        version_no: 2,
        label: "优化版本",
        status: "confirmed",
      },
    },
  ],
};

function Seeder({ patch }: { patch: Partial<WorkspaceState> }) {
  const { dispatch } = useWorkspace();
  useEffect(() => {
    dispatch({ type: "PATCH_STATE", patch });
  }, [dispatch, patch]);
  return null;
}

function ActiveViewProbe() {
  const { state } = useWorkspace();
  return <div data-testid="active-view">{state.activeView}</div>;
}

function Harness({ patch, children }: { patch?: Partial<WorkspaceState>; children?: ReactNode }) {
  return createElement(
    WorkspaceProvider,
    null,
    createElement(ToastProvider, null, patch ? createElement(Seeder, { patch }) : null, children ?? createElement(ReportView), createElement(ActiveViewProbe)),
  );
}

function renderReport(patch?: Partial<WorkspaceState>) {
  return render(<Harness patch={patch} />);
}

function sectionById(id: string): HTMLElement {
  const node = document.getElementById(id);
  if (!node) throw new Error(`未找到章节 #${id}`);
  return node;
}

function buildCalls(calls: FetchCall[]): FetchCall[] {
  return calls.filter((call) => call.url.endsWith("/reports/build"));
}

function seedReportStateResponse(response: ReportBuildResponse, sourceLabel = "当前测算（未保存）") {
  return {
    reportState: {
      report: response.report,
      filename: response.filename,
      markdown: response.markdown,
      sourceLabel,
      calibration: response.calibration,
      defaultsUsed: response.defaults_used,
      keyMetricsRows: response.key_metrics_rows,
    },
  };
}

/* ------------------------------------------------------------------ */
/* 用例                                                                */
/* ------------------------------------------------------------------ */

describe("04 报告视图", () => {
  it("无测算也无已保存版本时展示 EmptyState，并可跳转测算 / 对话页", async () => {
    const { calls } = installFetch();
    renderReport();

    const emptyTitle = await screen.findByRole("heading", { name: "还没有可生成报告的测算或版本" });
    expect(emptyTitle).toBeInTheDocument();
    expect(
      screen.getByText(/或前往「对话开户」生成方案后再回来生成报告/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "生成报告" })).toBeDisabled();
    expect(calls.some((call) => call.url.endsWith("/plans"))).toBe(true);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "前往测算与方案对比" }));
    expect(screen.getByTestId("active-view")).toHaveTextContent("calc");

    await user.click(screen.getByRole("button", { name: "前往对话开户" }));
    expect(screen.getByTestId("active-view")).toHaveTextContent("dialogue");
  });

  it("当前测算生成报告：POST /reports/build 附带 current_payload 与方案对比", async () => {
    let captured: any = null;
    const { calls } = installFetch({
      build: (body) => {
        captured = body;
        return makeBuildResponse();
      },
    });
    renderReport(workspacePatch);

    const buildButton = screen.getByRole("button", { name: "生成报告" });
    await waitFor(() => expect(buildButton).toBeEnabled());
    expect(screen.getByText(/已检测到当前多方案对比结果/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "附带当前多方案对比结果" })).toBeChecked();

    const user = userEvent.setup();
    await user.click(buildButton);

    const title = await screen.findByRole("heading", { name: "奶茶店 开店投资分析报告" });
    expect(title).toBeInTheDocument();

    const buildCall = buildCalls(calls)[0];
    expect(buildCall).toBeTruthy();
    expect(buildCall.method).toBe("POST");
    expect(captured.include_compare).toBe(true);
    expect(captured.comparison).toEqual(comparisonFixture);
    expect(captured.site_ranking).toEqual(rankingFixture);
    expect(captured.current_payload.label).toBe("当前测算（未保存）");
    expect(captured.current_payload.calc).toEqual(calcFixture);
    expect(captured.current_payload.params).toEqual(paramsFixture);
    expect(captured.current_payload.site).toEqual(siteFixture);
    expect(captured.current_payload.site_ranking).toEqual(rankingFixture);

    // 报告头：标题 / 时间 / 徽标 / 固定合规提示
    expect(screen.getByText(/生成时间：/)).toHaveTextContent("2026-09-20 10:30");
    expect(screen.getAllByText(MOCK_BADGE).length).toBeGreaterThan(0);
    expect(screen.getByText("未校准（缺少参考店与同口径基准）")).toBeInTheDocument();
    expect(screen.getByText("示例默认值（成本参数未核对）")).toBeInTheDocument();
    expect(screen.getAllByText(new RegExp(DISCLAIMER_BANNER.slice(0, 12))).length).toBeGreaterThan(0);
    expect(screen.getByText(INDEX_NOTE)).toBeInTheDocument();
    expect(screen.getByText(/本报告基于示例数据（mock，非实时）生成/)).toBeInTheDocument();

    // 中文文件名在界面标出且符合命名正则
    expect(CHINESE_FILENAME).toMatch(/^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$/);
    expect(screen.getByText(CHINESE_FILENAME)).toBeInTheDocument();

    // 首屏 KPI 卡片（首屏 count-up 在 reduced-motion 下直接展示终值）
    const kpiGrid = document.querySelector(".report-kpis") as HTMLElement;
    expect(kpiGrid).not.toBeNull();
    expect(within(kpiGrid).getByText("初始投入")).toBeInTheDocument();
    expect(within(kpiGrid).getByText(/305,000/)).toBeInTheDocument();
    expect(within(kpiGrid).getByText("月净利（中性）")).toBeInTheDocument();
  });

  it("选择已保存版本并把关闭对比开关的结果发给后端", async () => {
    let captured: any = null;
    installFetch({
      plans: plansWithVersion,
      build: (body) => {
        captured = body;
        return makeBuildResponse({
          source_label: "优化版本",
          calibration: "reference_store",
          defaults_used: false,
        });
      },
    });
    renderReport(workspacePatch);

    const select = (await screen.findByRole("option", {
      name: /成都春熙路奶茶店 · v2 · 优化版本/,
    })).closest("select") as HTMLSelectElement;
    expect(select).not.toBeNull();
    const user = userEvent.setup();
    await user.selectOptions(select, "ver-1");

    const compareToggle = screen.getByRole("checkbox", { name: "附带当前多方案对比结果" });
    expect(compareToggle).toBeChecked();
    await user.click(compareToggle);
    expect(compareToggle).not.toBeChecked();

    await user.click(screen.getByRole("button", { name: "生成报告" }));
    await screen.findByRole("heading", { name: "奶茶店 开店投资分析报告" });

    expect(captured.version_id).toBe("ver-1");
    expect(captured.include_compare).toBe(false);
    expect(captured.comparison).toBeUndefined();

    expect(screen.getByText("参考店校准")).toBeInTheDocument();
    expect(screen.getByText("成本参数已核对")).toBeInTheDocument();
    expect(screen.getAllByText(/来源：优化版本/).length).toBeGreaterThan(0);
  });

  it("完整渲染全部结构化章节、目录高亮与免责声明", async () => {
    installFetch({ build: () => makeBuildResponse() });
    renderReport(workspacePatch);

    const buildButton = screen.getByRole("button", { name: "生成报告" });
    await waitFor(() => expect(buildButton).toBeEnabled());
    const user = userEvent.setup();
    await user.click(buildButton);
    await screen.findByRole("heading", { name: "奶茶店 开店投资分析报告" });

    const expectedHeadings = [
      "关键指标",
      "风险清单",
      "决策门禁（三层）",
      "逆向底线与安全边际",
      "招商口径核验",
      "概率压力测试（蒙特卡洛）",
      "双渠道营收与成本联动",
      "实地踩点回填",
      "淡旺季与爬坡期现金流",
      "租约与加盟合同生命周期",
      "方案对比",
      "多点位筛选与帕累托前沿",
      "投后实绩复盘与四维偏差归因",
      "最值得先核实的三件事",
      "数据来源附录",
      "假设清单",
      "画像规则适配记录",
      "Markdown 全文预览",
      "免责声明",
    ];
    for (const heading of expectedHeadings) {
      expect(screen.getAllByRole("heading", { name: heading }).length).toBeGreaterThan(0);
    }

    // 左侧 Sticky 目录：覆盖全部章节，首个章节默认高亮
    const toc = screen.getByRole("navigation", { name: "报告章节目录" });
    const tocButtons = within(toc).getAllByRole("button");
    expect(tocButtons).toHaveLength(expectedHeadings.length);
    expect(tocButtons[0]).toHaveTextContent("关键指标");
    expect(tocButtons[0]).toHaveAttribute("aria-current", "location");
    expect(tocButtons[0]).toHaveClass("active");

    // 关键指标：完整来源表
    const metricsSection = sectionById("sec-key-metrics");
    expect(within(metricsSection).getAllByText("[S1] 用户输入").length).toBeGreaterThan(0);
    expect(within(metricsSection).getAllByText("保本日客流").length).toBeGreaterThan(0);

    // 风险清单：高/中/低统计与条目
    const risksSection = sectionById("sec-risks");
    expect(within(risksSection).getByText(/共 3 条风险，其中高严重级 1 条/)).toBeInTheDocument();
    expect(within(risksSection).getByText(/PAYBACK_TOO_LONG/)).toBeInTheDocument();
    expect(within(risksSection).getByText(/MOCK_DATA/)).toBeInTheDocument();

    // 三层门禁
    const gateSection = sectionById("sec-decision-gate");
    expect(within(gateSection).getByText("存在不可整改硬伤或高风险项，不建议直接签约")).toBeInTheDocument();
    expect(within(gateSection).getAllByText("红线拦截").length).toBeGreaterThan(0);
    expect(within(gateSection).getAllByText("可谈判优化").length).toBeGreaterThan(0);
    expect(within(gateSection).getAllByText("前置核实").length).toBeGreaterThan(0);

    // 逆向底线与安全边际
    const reverseSection = sectionById("sec-reverse-stress");
    expect(within(reverseSection).getByText("¥30,000 元/月")).toBeInTheDocument();
    expect(within(reverseSection).getByText("6.5 个月 / 8.2 个月")).toBeInTheDocument();
    expect(within(reverseSection).getByText("-25.0%")).toBeInTheDocument();

    // 招商口径核验
    const claimSection = sectionById("sec-franchise-claim");
    expect(within(claimSection).getByText(/CLAIM_OVER_OPTIMISTIC/)).toBeInTheDocument();
    expect(within(claimSection).getByText("索取直营店近 6 个月 POS 流水与租金合同")).toBeInTheDocument();

    // 蒙特卡洛：概率指标表 + 3 张直方图
    const mcSection = sectionById("sec-monte-carlo");
    expect(within(mcSection).getByText(/5,000 次模拟/)).toBeInTheDocument();
    expect(within(mcSection).getAllByText("35.0%").length).toBeGreaterThan(0);
    expect(within(mcSection).getAllByRole("img")).toHaveLength(3);

    // 双渠道
    const channelSection = sectionById("sec-channel");
    expect(within(channelSection).getByText(/品类默认/)).toBeInTheDocument();
    expect(within(channelSection).getByText(/80\.5 \/ 34\.5 单\/日/)).toBeInTheDocument();

    // 实地踩点回填
    const fieldAuditSection = sectionById("sec-field-audit");
    expect(within(fieldAuditSection).getByText(/未触发一票否决/)).toBeInTheDocument();
    expect(within(fieldAuditSection).getByText(/得分 3\.8/)).toBeInTheDocument();

    // 淡旺季与爬坡期现金流 + 时间轴图
    const cashflowSection = sectionById("sec-cashflow");
    expect(within(cashflowSection).getByText("55.50 个月")).toBeInTheDocument();
    expect(within(cashflowSection).getByText(/第 4 个经营月（6 月）/)).toBeInTheDocument();
    expect(within(cashflowSection).getAllByRole("img")).toHaveLength(1);

    // 租约生命周期
    const lifecycleSection = sectionById("sec-lifecycle");
    expect(within(lifecycleSection).getByText("30.50 个月 / 0.85")).toBeInTheDocument();
    expect(within(lifecycleSection).getByText(/21\.0%/)).toBeInTheDocument();
    expect(within(lifecycleSection).getByText("第 1 年")).toBeInTheDocument();

    // 方案对比面板
    const comparisonSection = sectionById("sec-comparison");
    expect(within(comparisonSection).getByText(/以「基准版本」为基准列/)).toBeInTheDocument();
    expect(within(comparisonSection).getByText(/优化版本月净利较基准版本高/)).toBeInTheDocument();

    // 多点位筛选与帕累托前沿：排名表 + 帕累托散点 + TOP3 雷达
    const rankingSection = sectionById("sec-site-ranking");
    expect(within(rankingSection).getAllByText("82.5").length).toBeGreaterThan(0);
    expect(within(rankingSection).getAllByText("★").length).toBeGreaterThan(0);
    expect(within(rankingSection).getByText(/要求免租期 2 个月/)).toBeInTheDocument();
    expect(within(rankingSection).getAllByRole("img")).toHaveLength(2);

    // 投后实绩复盘与瀑布图
    const actualsSection = sectionById("sec-actuals-review");
    expect(within(actualsSection).getByText(/实绩低于预测，主因是日客流不足/)).toBeInTheDocument();
    expect(within(actualsSection).getByText(/经验贝叶斯建议系数 0\.9200/)).toBeInTheDocument();
    expect(within(actualsSection).getAllByRole("img")).toHaveLength(1);

    // 最值得先核实的三件事（编号卡片）
    const checklistSection = sectionById("sec-checklist");
    expect(within(checklistSection).getAllByRole("listitem")).toHaveLength(3);
    expect(within(checklistSection).getByText("到店实地数 3 个工作日过路客流")).toBeInTheDocument();

    // 数据来源附录
    const sourcesSection = sectionById("sec-sources");
    expect(within(sourcesSection).getByText("S1")).toBeInTheDocument();
    expect(within(sourcesSection).getByText("用户输入：初始投入与月度经营参数")).toBeInTheDocument();
    expect(within(sourcesSection).getByText("mock_snapshot")).toBeInTheDocument();
    expect(within(sourcesSection).getByText("2026-09")).toBeInTheDocument();

    // 假设清单
    const assumptionsSection = sectionById("sec-assumptions");
    expect(within(assumptionsSection).getByText(/三情景假设：乐观\/中性\/悲观/)).toBeInTheDocument();
    expect(within(assumptionsSection).getByText("未折现")).toBeInTheDocument();

    // 画像规则适配记录
    const rulesSection = sectionById("sec-rules");
    expect(within(rulesSection).getByText("PAYBACK_THRESHOLD")).toBeInTheDocument();
    expect(within(rulesSection).getByText("回本阈值提示")).toBeInTheDocument();

    // 可折叠 Markdown 全文：默认折叠，展开后可见全文
    const markdownSection = sectionById("sec-markdown");
    const markdownToggle = within(markdownSection).getByRole("button", { name: /Markdown 原文/ });
    const pre = screen.getByTestId("report-markdown");
    expect(pre).toHaveTextContent("# 奶茶店 开店投资分析报告");
    expect(pre.closest(".collapsible-body")).toHaveAttribute("inert");
    expect(markdownToggle).toHaveAttribute("aria-expanded", "false");
    await user.click(markdownToggle);
    expect(markdownToggle).toHaveAttribute("aria-expanded", "true");
    expect(pre.closest(".collapsible-body")).not.toHaveAttribute("inert");

    // 免责声明
    const disclaimerSection = sectionById("sec-disclaimer");
    expect(within(disclaimerSection).getByText(new RegExp(DISCLAIMER_BANNER.slice(0, 16)))).toBeInTheDocument();

    // 底部跳转版本历史
    await user.click(screen.getByRole("button", { name: "下一步：前往版本历史" }));
    expect(screen.getByTestId("active-view")).toHaveTextContent("history");
  });

  it("下载 Markdown 报告：POST /reports/download 触发中文文件名下载并弹 Toast", async () => {
    const build = makeBuildResponse();
    const { calls } = installFetch();
    let downloadedName = "";
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      downloadedName = this.download;
    });

    renderReport(seedReportStateResponse(build));
    await screen.findByRole("heading", { name: "奶茶店 开店投资分析报告" });

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "下载 Markdown 报告" }));

    await waitFor(() => {
      expect(downloadedName).not.toBe("");
    });
    expect(downloadedName).toBe(CHINESE_FILENAME);
    expect(downloadedName).toMatch(/^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$/);

    const downloadCall = calls.find((call) => call.url.endsWith("/reports/download"));
    expect(downloadCall).toBeTruthy();
    expect(downloadCall?.body).toEqual({ filename: CHINESE_FILENAME, markdown: SAMPLE_MARKDOWN });
    await waitFor(() => {
      expect(screen.getByText(/已开始下载 Markdown 报告/)).toBeInTheDocument();
    });
  });

  it("复制 Markdown 全文成功弹 Toast", async () => {
    const build = makeBuildResponse();
    installFetch();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    renderReport(seedReportStateResponse(build));
    await screen.findByRole("heading", { name: "奶茶店 开店投资分析报告" });

    // 使用 fireEvent 避免 userEvent.setup() 覆盖 navigator.clipboard 桩
    fireEvent.click(screen.getByRole("button", { name: "复制 Markdown 全文" }));

    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(SAMPLE_MARKDOWN);
    });
    expect(await screen.findByText("已复制 Markdown 全文")).toBeInTheDocument();
  });

  it("生成失败时展示中文错误提示与建议", async () => {
    installFetch({
      buildError: {
        status: 422,
        message: "当前没有可生成报告的测算结果：请先在「测算与方案对比」完成测算，或选择已保存版本",
        hint: "请先完成测算",
      },
    });
    renderReport(workspacePatch);

    const buildButton = screen.getByRole("button", { name: "生成报告" });
    await waitFor(() => expect(buildButton).toBeEnabled());
    const user = userEvent.setup();
    await user.click(buildButton);

    expect(await screen.findByText("报告操作失败")).toBeInTheDocument();
    expect(screen.getAllByText(/当前没有可生成报告的测算结果/).length).toBeGreaterThan(0);
    expect(screen.getByText(/请先完成测算/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "奶茶店 开店投资分析报告" })).toBeNull();
  });

  it("已保存版本存在但无当前测算时，读取版本下拉并自动选中", async () => {
    installFetch({ plans: plansWithVersion });
    renderReport();

    const option = await screen.findByRole("option", {
      name: /成都春熙路奶茶店 · v2 · 优化版本/,
    });
    expect(option).toBeInTheDocument();
    await waitFor(() => {
      const select = document.getElementById("report-source") as HTMLSelectElement;
      expect(select.value).toBe("ver-1");
    });
    expect(screen.getByRole("button", { name: "生成报告" })).toBeEnabled();
    expect(screen.queryByRole("heading", { name: "还没有可生成报告的测算或版本" })).toBeNull();
  });
});
