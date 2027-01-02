/**
 * 05 版本历史视图（F9）Vitest 用例：确认 / 未确认应用 409 拦截 / 回退生成新版本 /
 * 从当前测算保存新版本 / P2-3 实绩录入与删除（含 replace 覆盖）/ 四维归因与瀑布图 /
 * 经验贝叶斯显式确认 / 实绩转「我的真实参考店」/ 跨版本对比与携带前往报告。
 */
import { useEffect } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ToastProvider from "@/components/ui/ToastProvider";
import { useWorkspace, WorkspaceProvider, type WorkspaceState } from "@/store/workspace";
import type {
  ActualsReviewResult,
  CalcResult,
  PlanVersion,
  SiteSpec,
  SiteSnapshot,
  StoreActual,
} from "@/types/api";
import { formatVersionStatus } from "@/utils/format";
import HistoryView from "@/views/history";
import type { VersionSummary } from "@/views/history/historyLogic";

/* ------------------------------------------------------------------ */
/* 夹具                                                                */
/* ------------------------------------------------------------------ */

const NOW = "2027-01-02T10:00:00";

const SITE: SiteSpec = {
  id: "site-1",
  name: "示例点位A",
  type: "社区底商",
  address: "成都市锦江区示例路 1 号",
  city: "成都",
  business_district: "春熙路",
  is_mock: true,
  month: "202609",
};

const SNAPSHOT: SiteSnapshot = {
  site: SITE,
  month: "202609",
  is_mock: true,
  daily_traffic: {},
  demographics: {},
  sources: [
    { kind: "mcp", label: "示例客流数据", tool: "mock_location", month: "202609", is_mock: true },
  ],
  warnings: [],
};

function makeCalc(overrides: Partial<CalcResult> = {}): CalcResult {
  return {
    total_initial_investment: 305000,
    monthly_revenue: 81000,
    monthly_total_cost: 63850,
    monthly_net_profit: 17150,
    profit_margin: 0.2117,
    payback_months: 17.78,
    cumulative_payback_month: 19,
    break_even_daily_customers: 101.14,
    break_even_daily_customers_rounded: 102,
    break_even_monthly_revenue: 54615.38,
    fixed_monthly_costs: 38000,
    initial_investment_items: [],
    monthly_cost_items: [],
    scenarios: {},
    sensitivity: [],
    tornado: [],
    params_snapshot: {
      daily_customers: 86,
      average_order_value: 31.4,
      operating_days_per_month: 30,
      extras: { defaults_used: false },
    },
    warnings: [],
    ...overrides,
  };
}

function makeVersion(
  versionId: string,
  planId: string,
  versionNo: number,
  patch: Partial<PlanVersion> = {},
): PlanVersion {
  const base: PlanVersion = {
    version_id: versionId,
    plan_id: planId,
    version_no: versionNo,
    label: "",
    parent_version_id: null,
    status: "draft",
    profile: {
      city: "成都",
      business_district: "春熙路",
      category: "奶茶",
      store_type: "community",
      area_sqm: 45,
      budget: 400000,
    },
    site: SITE,
    candidate_sites: [],
    snapshot: SNAPSHOT,
    params: {
      monthly_rent: 12000,
      store_area: 45,
      daily_customers: 86,
      average_order_value: 31.4,
      material_cost_ratio: 0.35,
      tax_rate: 0.03,
      operating_days_per_month: 30,
      extras: { defaults_used: false },
    },
    assumptions: [
      { text: "月租金按 12000 元估算", source: { kind: "assumption", label: "模型假设" } },
    ],
    revenue: {
      daily_customers: { low: 60, base: 86, high: 110, unit: "人/日" },
      average_order_value: { low: 28, base: 31.4, high: 35, unit: "元" },
      monthly_revenue: { low: 60000, base: 81000, high: 95000, unit: "元/月" },
      calibration: "category_benchmark",
      is_mock: true,
      warnings: [],
    },
    calc: makeCalc(),
    confirmations: [],
    created_at: NOW,
    applied_at: null,
    notes: "由 Web 前端保存",
    extra: { source: "Streamlit 界面保存", unconfirmed_fields: [] },
  };
  return { ...base, ...patch };
}

function makeActual(index: number, month: string): StoreActual {
  return {
    actual_id: `act-${index}`,
    plan_id: "plan-1",
    version_id: "ver-1",
    month,
    operating_days: 30,
    actual_daily_customers: 82,
    actual_aov: 31,
    actual_monthly_revenue: 76260,
    actual_monthly_total_cost: 66000,
    actual_monthly_net_profit: 10260,
    notes: "",
    created_at: NOW,
    updated_at: NOW,
  };
}

/* ------------------------------------------------------------------ */
/* 假后端（离线 mock，按真实 /api/v1 路由与错误体形状响应）              */
/* ------------------------------------------------------------------ */

interface SeedPlan {
  plan_id: string;
  name: string;
}

interface BackendOptions {
  plans: SeedPlan[];
  versions: PlanVersion[];
  actuals?: Record<string, StoreActual[]>;
}

interface CallRecord {
  method: string;
  path: string;
  search: string;
  body: any;
}

function errorBody(
  code: string,
  message: string,
  extra: Record<string, unknown> = {},
): Record<string, unknown> {
  return { error: { code, message, ...extra } };
}

function jsonResponse(payload: unknown, status = 200): Response {
  const text = JSON.stringify(payload);
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 409 ? "Conflict" : status === 404 ? "Not Found" : "OK",
    headers: {
      get: (name: string) => (name.toLowerCase() === "content-type" ? "application/json" : null),
    },
    json: async () => payload,
    text: async () => text,
  } as unknown as Response;
}

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

function createBackend(options: BackendOptions) {
  const plans: SeedPlan[] = options.plans.map((plan) => ({ ...plan }));
  const versions: PlanVersion[] = options.versions.map((version) => clone(version));
  const actualsByVersion: Record<string, StoreActual[]> = {};
  for (const version of versions) {
    actualsByVersion[version.version_id] = clone(options.actuals?.[version.version_id] ?? []);
  }
  const calls: CallRecord[] = [];
  const counters: Record<string, number> = {};
  const idTaken = (candidate: string) =>
    versions.some((version) => version.version_id === candidate) ||
    plans.some((plan) => plan.plan_id === candidate) ||
    Object.values(actualsByVersion).some((list) =>
      list.some((record) => record.actual_id === candidate),
    );
  const nextId = (prefix: string): string => {
    let candidate = "";
    do {
      counters[prefix] = (counters[prefix] || 0) + 1;
      candidate = `${prefix}-${counters[prefix]}`;
    } while (idTaken(candidate));
    return candidate;
  };
  const findVersion = (id: string) => versions.find((version) => version.version_id === id);
  const findPlanName = (planId: string) =>
    plans.find((plan) => plan.plan_id === planId)?.name || "";

  const summaryOf = (version: PlanVersion): VersionSummary => {
    const calc = version.calc || null;
    const defaultsUsed = Boolean(version.params?.extras?.defaults_used);
    return {
      ...clone(version),
      display_name: version.label || `版本 v${version.version_no}`,
      status_label: formatVersionStatus(version.status),
      summary: "摘要",
      site_name: version.site?.name || "",
      defaults_used: defaultsUsed,
      defaults_badge: defaultsUsed ? "示例默认值（成本参数未核对）" : "成本参数已核对",
      initial_investment: calc?.total_initial_investment ?? null,
      monthly_net_profit: calc?.monthly_net_profit ?? null,
      payback_months: calc?.payback_months ?? null,
      plan_name: findPlanName(version.plan_id),
    };
  };

  const plansPayload = () => ({
    plans: plans.map((plan) => {
      const list = versions
        .filter((version) => version.plan_id === plan.plan_id)
        .map(summaryOf);
      return {
        ...plan,
        created_at: NOW,
        updated_at: NOW,
        version_count: list.length,
        latest_version_summary: list[list.length - 1] ?? null,
      };
    }),
    all_versions: versions.map((version) => ({
      plan_id: version.plan_id,
      plan_name: findPlanName(version.plan_id),
      version: summaryOf(version),
    })),
  });

  const reviewFor = (version: PlanVersion, confirmed: boolean): ActualsReviewResult => {
    const records = actualsByVersion[version.version_id] || [];
    const predicted = version.calc?.monthly_net_profit ?? 0;
    const latest = records[records.length - 1];
    const active = records.length >= 3;
    const applied = confirmed && active;
    const actualProfit = Number(latest?.actual_monthly_net_profit ?? 0);
    const profitError = latest ? actualProfit - predicted : 0;
    const deltaCustomers = -3200;
    const deltaAov = 600;
    const deltaVariable = -1200;
    const deltaFixed = 0;
    const deltaStructure = 0;
    const consistency =
      profitError - (deltaCustomers + deltaAov + deltaVariable + deltaFixed + deltaStructure);
    return {
      latest: latest
        ? {
            month: latest.month,
            predicted_profit: predicted,
            actual_profit: actualProfit,
            profit_error: profitError,
            bias_direction: "over_predicted",
            diagnosis: `利润偏差 ${profitError.toFixed(2)} 元（预测 ${predicted.toFixed(
              2,
            )} → 实绩 ${actualProfit.toFixed(2)}）：主因在客流与营业天数。`,
            delta_customers: deltaCustomers,
            delta_aov: deltaAov,
            delta_variable_cost_rate: deltaVariable,
            delta_fixed_cost: deltaFixed,
            delta_revenue_structure: deltaStructure,
            delta_consistency: consistency,
            delta_total: profitError,
            identity_residual: 0,
            closed: true,
            within_predicted_interval: true,
            predicted_revenue_interval: { low: 60000, high: 95000 },
            actual: {
              monthly_revenue: Number(latest.actual_monthly_revenue ?? 0),
              monthly_net_profit: actualProfit,
            },
            note: "四维利润偏差按客流与营业天数 / 客单价 / 变动成本率 / 固定成本分解；实绩由用户回填，需核实小票/POS/账单。",
          }
        : null,
      records,
      empirical: latest
        ? {
            n: records.length,
            median_ratio: 0.92,
            mean_ratio: 0.93,
            suggested_factor: 0.9345,
            effective_factor: applied ? 0.9345 : 1,
            sufficient_for_suggestion: active,
            confirmed,
            applied,
            clamp_min: 0.6,
            clamp_max: 1.5,
            note: "经验贝叶斯收缩（k=6）：建议系数默认不生效，需用户显式确认。",
          }
        : null,
      reference_store: latest
        ? {
            store_name: "示例点位A（实绩参考店）",
            daily_customers: 92.5,
            average_order_value: 32.4,
            monthly_revenue: 86000,
            traffic_index: 88.5,
            note: "取自投后实绩近稳态月均值（需核实小票/POS）。",
          }
        : null,
    };
  };

  const handle = (
    method: string,
    path: string,
    search: string,
    body: any,
  ): { status: number; payload: unknown } => {
    if (method === "GET" && path === "/plans") {
      return { status: 200, payload: plansPayload() };
    }

    const versionMatch = /^\/versions\/([^/]+)$/.exec(path);
    if (method === "GET" && versionMatch) {
      const version = findVersion(versionMatch[1]);
      if (!version) {
        return { status: 404, payload: errorBody("NOT_FOUND", `版本不存在：${versionMatch[1]}`) };
      }
      const chain: VersionSummary[] = [];
      const seen = new Set<string>();
      let cursor: PlanVersion | undefined = version;
      while (cursor && !seen.has(cursor.version_id)) {
        seen.add(cursor.version_id);
        chain.push(summaryOf(cursor));
        cursor = cursor.parent_version_id ? findVersion(cursor.parent_version_id) : undefined;
      }
      chain.reverse();
      const records = actualsByVersion[version.version_id] || [];
      return {
        status: 200,
        payload: {
          version,
          parent_chain: chain,
          actuals: records,
          actuals_review: records.length ? reviewFor(version, false) : null,
        },
      };
    }

    if (method === "POST" && path === "/versions") {
      const planId = String(body?.plan_id || nextId("plan"));
      if (!plans.some((plan) => plan.plan_id === planId)) {
        plans.push({ plan_id: planId, name: body?.plan_name || "未命名开店方案" });
      }
      const no = versions.filter((version) => version.plan_id === planId).length + 1;
      const created: PlanVersion = {
        version_id: nextId("ver"),
        plan_id: planId,
        version_no: no,
        label: body?.label || "",
        parent_version_id: null,
        status: body?.confirmed ? "confirmed" : "draft",
        profile: body?.profile || {},
        site: body?.site || null,
        candidate_sites: body?.candidate_sites || [],
        snapshot: body?.snapshot || null,
        params: body?.params || null,
        assumptions: body?.assumptions || [],
        revenue: body?.revenue || null,
        calc: body?.calc || null,
        confirmations: body?.confirmed
          ? [
              {
                action: "confirm",
                timestamp: NOW,
                old_value: "draft",
                new_value: "confirmed",
                actor: "user",
                note: "保存时确认",
              },
            ]
          : [],
        created_at: NOW,
        applied_at: null,
        notes: "由 Web 前端保存",
        extra: { source: "Streamlit 界面保存", unconfirmed_fields: body?.pending_fields || [] },
      };
      versions.push(created);
      actualsByVersion[created.version_id] = [];
      return { status: 201, payload: { plan_id: planId, version: created } };
    }

    const actionMatch = /^\/versions\/([^/]+)\/(confirm|apply|rollback)$/.exec(path);
    if (method === "POST" && actionMatch) {
      const version = findVersion(actionMatch[1]);
      const action = actionMatch[2];
      if (!version) {
        return { status: 404, payload: errorBody("NOT_FOUND", `版本不存在：${actionMatch[1]}`) };
      }
      if (action === "confirm") {
        if (version.status === "applied") {
          return {
            status: 422,
            payload: errorBody(
              "VALIDATION_ERROR",
              `版本 ${version.version_id} 已应用（applied），不能再修改确认状态`,
            ),
          };
        }
        if (version.status === "draft") version.status = "confirmed";
        version.confirmations = [
          ...(version.confirmations || []),
          {
            action: "confirm",
            timestamp: NOW,
            version_id: version.version_id,
            old_value: "draft",
            new_value: "confirmed",
            actor: "user",
            note: "确认版本",
          },
        ];
        return { status: 200, payload: { version } };
      }
      if (action === "apply") {
        if (version.status === "draft") {
          return {
            status: 409,
            payload: errorBody(
              "CONFIRMATION_REQUIRED",
              `版本 ${version.version_id} 尚未确认（当前状态：draft），请先确认版本后再应用`,
              { hint: "请在版本历史中点击「确认该版本」，确认后再执行应用", field: "status" },
            ),
          };
        }
        version.status = "applied";
        version.applied_at = NOW;
        return { status: 200, payload: { version } };
      }
      const no = versions.filter((item) => item.plan_id === version.plan_id).length + 1;
      const created: PlanVersion = {
        ...clone(version),
        version_id: nextId("ver"),
        version_no: no,
        parent_version_id: version.version_id,
        status: "draft",
        applied_at: null,
        label: `${version.label || `版本 v${version.version_no}`}（回退）`,
        notes: `回退原因：${body?.label || "界面回退"}`,
        confirmations: [],
        created_at: NOW,
      };
      versions.push(created);
      actualsByVersion[created.version_id] = [];
      return { status: 200, payload: { version: created } };
    }

    if (method === "POST" && path === "/versions/compare") {
      const ids: string[] = Array.isArray(body?.version_ids) ? body.version_ids : [];
      if (ids.length < 2 || ids.length > 3) {
        return {
          status: 422,
          payload: errorBody(
            "VALIDATION_ERROR",
            `请选择 2–3 个版本进行对比（当前已选 ${ids.length} 个）`,
          ),
        };
      }
      const selected = ids.map((id) => findVersion(id));
      if (selected.some((item) => !item)) {
        return { status: 404, payload: errorBody("NOT_FOUND", "版本不存在") };
      }
      const resolved = selected as PlanVersion[];
      const columns = resolved.map((version, index) => ({
        id: version.version_id,
        label: version.label || `v${version.version_no}`,
        plan_name: findPlanName(version.plan_id),
        version_no: version.version_no,
        version_id: version.version_id,
        is_baseline: index === 0,
      }));
      const profits = resolved.map((version) => version.calc?.monthly_net_profit ?? null);
      const baseProfit = profits[0];
      const deltas = profits.map((profit, index) =>
        profit === null || baseProfit === null ? null : index === 0 ? 0 : profit - baseProfit,
      );
      return {
        status: 200,
        payload: {
          comparison: {
            columns,
            rows: [
              {
                key: "monthly_net_profit",
                label: "月净利",
                unit: "元/月",
                values: profits,
                delta_vs_baseline: deltas,
                kind: "number",
              },
              {
                key: "initial_investment",
                label: "初始投入",
                unit: "元",
                values: resolved.map((version) => version.calc?.total_initial_investment ?? null),
                delta_vs_baseline: resolved.map(() => 0),
                kind: "number",
              },
            ],
            baseline_index: 0,
            highlights: ["月净利最高：v2（¥17,150）"],
            warnings: ["v1 与 v2 成本参数来源不同，注意口径"],
            generated_at: NOW,
          },
          table: { headers: ["指标", ...columns.map((column) => column.label)], rows: [] },
        },
      };
    }

    const toRefMatch = /^\/versions\/([^/]+)\/actuals\/to-reference-store$/.exec(path);
    if (method === "POST" && toRefMatch) {
      const version = findVersion(toRefMatch[1]);
      if (!version) {
        return { status: 404, payload: errorBody("NOT_FOUND", `版本不存在：${toRefMatch[1]}`) };
      }
      const records = actualsByVersion[version.version_id] || [];
      if (!records.length) {
        return {
          status: 422,
          payload: errorBody(
            "VALIDATION_ERROR",
            "该版本尚未录入投后实绩：请先录入至少一条月度实绩后再转为参考店",
          ),
        };
      }
      return {
        status: 200,
        payload: { reference_store: reviewFor(version, false).reference_store },
      };
    }

    const actualsMatch = /^\/versions\/([^/]+)\/actuals$/.exec(path);
    if (actualsMatch) {
      const version = findVersion(actualsMatch[1]);
      if (!version) {
        return { status: 404, payload: errorBody("NOT_FOUND", `版本不存在：${actualsMatch[1]}`) };
      }
      const versionId = version.version_id;
      const records = actualsByVersion[versionId] || [];
      if (method === "GET") {
        const confirmed = search.includes("confirmed_empirical=true");
        return {
          status: 200,
          payload: {
            actuals: records,
            review: records.length ? reviewFor(version, confirmed) : null,
          },
        };
      }
      if (method === "POST") {
        const month = String(body?.month || "").trim();
        if (!/^\d{6}$/.test(month)) {
          return { status: 422, payload: errorBody("VALIDATION_ERROR", "月份需为 6 位 YYYYMM 格式") };
        }
        const existing = records.find((record) => record.month === month);
        if (existing && !body?.replace) {
          return {
            status: 409,
            payload: errorBody(
              "DUPLICATE_RECORD",
              `该版本 ${versionId} 在 ${month} 已录入实绩（actual_id=${existing.actual_id}）；如需修改请先删除或显式传 replace=True 受控更新`,
              { hint: "勾选「同月已有记录时覆盖更新（replace=True）」后再提交", field: "month" },
            ),
          };
        }
        const actual: StoreActual = {
          actual_id: existing?.actual_id || nextId("act"),
          plan_id: version.plan_id,
          version_id: versionId,
          month,
          operating_days: body?.operating_days,
          actual_daily_customers: body?.actual_daily_customers,
          actual_aov: body?.actual_aov,
          actual_monthly_revenue: body?.actual_monthly_revenue,
          actual_monthly_total_cost: body?.actual_monthly_total_cost,
          actual_monthly_net_profit: body?.actual_monthly_net_profit,
          actual_fixed_cost: body?.actual_fixed_cost ?? null,
          actual_material_cost: body?.actual_material_cost ?? null,
          actual_delivery_share: body?.actual_delivery_share ?? null,
          notes: body?.notes || "",
          created_at: NOW,
          updated_at: NOW,
        };
        if (existing) {
          records[records.indexOf(existing)] = actual;
        } else {
          records.push(actual);
        }
        actualsByVersion[versionId] = records;
        return {
          status: 200,
          payload: { actual, actuals: records, review: reviewFor(version, false) },
        };
      }
    }

    const deleteMatch = /^\/versions\/([^/]+)\/actuals\/([^/]+)$/.exec(path);
    if (method === "DELETE" && deleteMatch) {
      const version = findVersion(deleteMatch[1]);
      if (!version) {
        return { status: 404, payload: errorBody("NOT_FOUND", `版本不存在：${deleteMatch[1]}`) };
      }
      const records = actualsByVersion[version.version_id] || [];
      const index = records.findIndex((record) => record.actual_id === deleteMatch[2]);
      if (index < 0) {
        return {
          status: 404,
          payload: errorBody("NOT_FOUND", `实绩记录不存在：${deleteMatch[2]}`),
        };
      }
      records.splice(index, 1);
      actualsByVersion[version.version_id] = records;
      return {
        status: 200,
        payload: {
          deleted: true,
          actuals: records,
          review: records.length ? reviewFor(version, false) : null,
        },
      };
    }

    return { status: 404, payload: errorBody("NOT_FOUND", `未匹配的请求：${method} ${path}`) };
  };

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const parsed = new URL(String(input), "http://localhost");
    const path = parsed.pathname.replace(/^\/api\/v1/, "");
    const method = String(init?.method || "GET").toUpperCase();
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, search: parsed.search, body });
    const { status, payload } = handle(method, path, parsed.search, body);
    return jsonResponse(payload, status);
  });

  return { plans, versions, actualsByVersion, calls, fetchMock };
}

function setupBackend(options: BackendOptions) {
  const backend = createBackend(options);
  vi.stubGlobal("fetch", backend.fetchMock);
  return backend;
}

/* ------------------------------------------------------------------ */
/* 渲染辅助                                                            */
/* ------------------------------------------------------------------ */

function Seed({ patch }: { patch: Partial<WorkspaceState> }): null {
  const { dispatch } = useWorkspace();
  useEffect(() => {
    dispatch({ type: "PATCH_STATE", patch });
  }, [dispatch, patch]);
  return null;
}

function ViewProbe() {
  const { state } = useWorkspace();
  return (
    <div>
      <span data-testid="probe-view">{state.activeView}</span>
      <span data-testid="probe-last-version">{state.lastVersionId || ""}</span>
      <span data-testid="probe-reference">{state.calcOptions.referenceStore?.store_name || ""}</span>
      <span data-testid="probe-use-ref">{String(state.calcOptions.useRef)}</span>
      <span data-testid="probe-compare-ids">{state.savedVersionIds.join(",")}</span>
    </div>
  );
}

function renderView(seed?: Partial<WorkspaceState>) {
  return render(
    <WorkspaceProvider>
      <ToastProvider>
        {seed ? <Seed patch={seed} /> : null}
        <ViewProbe />
        <HistoryView />
      </ToastProvider>
    </WorkspaceProvider>,
  );
}

const TIMELINE = "版本演化时间轴";

function timelineList(): HTMLElement {
  return screen.getByRole("list", { name: TIMELINE });
}

function timelineNode(versionNo: number): HTMLElement {
  return within(timelineList()).getByText(`v${versionNo}`).closest("button") as HTMLElement;
}

/** 等待「版本基本信息」表加载到指定版本（避免与探针文本竞争）。 */
async function waitForVersionDetail(versionId: string): Promise<HTMLElement> {
  const table = await screen.findByRole("table", { name: "版本基本信息" });
  await waitFor(() => {
    expect(within(table).getByText(versionId)).toBeInTheDocument();
  });
  return table;
}

const PLAN_1: SeedPlan = { plan_id: "plan-1", name: "成都春熙路奶茶" };

describe("05 版本历史视图（F9）", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("空方案库展示 EmptyState 并引导前往对话/测算页", async () => {
    setupBackend({ plans: [], versions: [] });
    renderView();

    expect(await screen.findByText("还没有已保存的方案版本")).toBeInTheDocument();
    const empty = screen.getByText("还没有已保存的方案版本").closest(".empty-state") as HTMLElement;
    expect(within(empty).getByRole("button", { name: "前往对话开户" })).toBeInTheDocument();

    fireEvent.click(within(empty).getByRole("button", { name: "前往测算与方案对比" }));
    expect(screen.getByTestId("probe-view")).toHaveTextContent("calc");
    fireEvent.click(within(empty).getByRole("button", { name: "前往对话开户" }));
    expect(screen.getByTestId("probe-view")).toHaveTextContent("dialogue");
  });

  it("版本谱系时间轴展示状态徽章、回退来源与关键摘要，并支持按方案筛选", async () => {
    setupBackend({
      plans: [
        { plan_id: "plan-2", name: "重庆观音桥" },
        PLAN_1,
      ],
      versions: [
        makeVersion("ver-1", "plan-1", 1, { label: "社区店方案", status: "applied", applied_at: NOW }),
        makeVersion("ver-2", "plan-1", 2, { label: "商场店方案", status: "confirmed" }),
        makeVersion("ver-3", "plan-1", 3, { label: "", parent_version_id: "ver-1", status: "draft" }),
        makeVersion("ver-9", "plan-2", 1, { label: "观音桥店", status: "draft" }),
      ],
    });
    renderView({ histPlanId: "plan-1" });

    await waitFor(() => {
      expect(within(timelineList()).getAllByRole("button")).toHaveLength(3);
    });
    expect(within(timelineList()).getByText("社区店方案")).toBeInTheDocument();
    expect(within(timelineList()).getByText("商场店方案")).toBeInTheDocument();
    expect(within(timelineList()).getByText("已应用")).toBeInTheDocument();
    expect(within(timelineList()).getByText("已确认")).toBeInTheDocument();
    expect(within(timelineList()).getByText("草稿")).toBeInTheDocument();
    expect(
      within(timelineList()).getByText("回退来源：v1 · 社区店方案"),
    ).toBeInTheDocument();
    expect(within(timelineList()).getAllByText("初始版本（无父版本）")).toHaveLength(2);
    expect(
      within(timelineList()).getAllByText("初始投入 ¥305,000 ｜ 月净利 ¥17,150 ｜ 回本 17.8 个月"),
    ).toHaveLength(3);

    const planFilter = screen.getByRole("group", { name: "按方案筛选版本" });
    fireEvent.click(within(planFilter).getByRole("button", { name: /重庆观音桥/ }));
    await waitFor(() => {
      expect(within(timelineList()).getAllByRole("button")).toHaveLength(1);
    });
    expect(screen.queryByText("回退来源：v1 · 社区店方案")).not.toBeInTheDocument();
    expect(within(timelineList()).getByText("观音桥店")).toBeInTheDocument();

    fireEvent.click(within(planFilter).getByRole("button", { name: "全部方案" }));
    await waitFor(() => {
      expect(within(timelineList()).getAllByRole("button")).toHaveLength(4);
    });
    expect(screen.getByText("所属方案：重庆观音桥")).toBeInTheDocument();
  });

  it("确认草稿版本：调用 confirm 接口、刷新时间轴徽章并写入确认审计", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [
        makeVersion("ver-1", "plan-1", 1, { label: "社区店方案", status: "confirmed" }),
        makeVersion("ver-2", "plan-1", 2, { label: "商场店方案", status: "draft" }),
      ],
    });
    renderView({ planId: "plan-1" });

    await waitForVersionDetail("ver-2");
    fireEvent.click(screen.getByRole("button", { name: "确认该版本" }));

    await waitFor(() => {
      expect(
        backend.calls.some((call) => call.method === "POST" && call.path === "/versions/ver-2/confirm"),
      ).toBe(true);
    });
    await waitFor(() => {
      expect(within(timelineNode(2)).getByText("已确认")).toBeInTheDocument();
    });
    expect(await screen.findByText("确认版本")).toBeInTheDocument();
    expect(await screen.findByText("已确认版本 v2（状态：已确认）。")).toBeInTheDocument();
  });

  it("未确认草稿调用应用收到 409：醒目展示中文拒绝提示且不放行", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [makeVersion("ver-1", "plan-1", 1, { label: "草稿方案", status: "draft" })],
    });
    renderView({ planId: "plan-1" });

    await waitForVersionDetail("ver-1");
    fireEvent.click(screen.getByRole("button", { name: "确认后应用该版本" }));

    const title = await screen.findByText("应用被拒绝：未确认版本不可应用");
    const banner = title.closest(".banner") as HTMLElement;
    expect(title.closest(".banner.bad")).not.toBeNull();
    expect(
      within(banner).getByText(/版本 ver-1 尚未确认（当前状态：draft），请先确认版本后再应用/),
    ).toBeInTheDocument();
    expect(
      within(banner).getByText(/请在版本历史中点击「确认该版本」，确认后再执行应用/),
    ).toBeInTheDocument();
    expect(backend.calls.some((call) => call.path === "/versions/ver-1/apply")).toBe(true);
    // 状态未被放行
    expect(within(timelineNode(1)).getByText("草稿")).toBeInTheDocument();
    expect(within(timelineNode(1)).queryByText("已应用")).not.toBeInTheDocument();
  });

  it("已确认版本可应用：状态变为已应用并写入应用时间", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [makeVersion("ver-1", "plan-1", 1, { label: "已确认方案", status: "confirmed" })],
    });
    renderView({ planId: "plan-1" });

    await waitForVersionDetail("ver-1");
    fireEvent.click(screen.getByRole("button", { name: "确认后应用该版本" }));

    await waitFor(() => {
      expect(within(timelineNode(1)).getByText("已应用")).toBeInTheDocument();
    });
    expect(
      backend.calls.some((call) => call.method === "POST" && call.path === "/versions/ver-1/apply"),
    ).toBe(true);
    expect(await screen.findByText(/已应用版本 v1（状态：已应用，应用时间：2027-01-02 10:00）/)).toBeInTheDocument();
  });

  it("回退到历史版本：生成新版本并保留全部历史，parent_version_id 指向来源", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [
        makeVersion("ver-1", "plan-1", 1, { label: "社区店方案", status: "applied", applied_at: NOW }),
        makeVersion("ver-2", "plan-1", 2, { label: "商场店方案", status: "confirmed" }),
      ],
    });
    renderView({ planId: "plan-1", lastVersionId: "ver-1" });

    await waitForVersionDetail("ver-1");
    fireEvent.click(screen.getByRole("button", { name: "回退到该版本（生成新版本）" }));

    await waitFor(() => {
      expect(within(timelineList()).getAllByRole("button")).toHaveLength(3);
    });
    const rollbackCall = backend.calls.find((call) => call.path === "/versions/ver-1/rollback");
    expect(rollbackCall?.method).toBe("POST");
    expect(rollbackCall?.body).toEqual({ label: "界面回退" });
    expect(within(timelineList()).getByText("回退来源：v1 · 社区店方案")).toBeInTheDocument();
    expect(within(timelineList()).getByText("社区店方案（回退）")).toBeInTheDocument();
    expect(within(timelineList()).getByText("商场店方案")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByTestId("probe-last-version")).toHaveTextContent("ver-3");
    });
    expect(await screen.findByText(/历史版本全部保留，不删除、不改写/)).toBeInTheDocument();
  });

  it("从当前测算保存为新版本：提交标签与保存即确认，并出现在时间轴", async () => {
    const backend = setupBackend({ plans: [], versions: [] });
    renderView({
      planName: "成都春熙路奶茶",
      profile: { city: "成都", category: "奶茶" },
      params: { monthly_rent: 12000, store_area: 45 },
      currentSite: SITE,
      snapshot: SNAPSHOT,
      evalResult: {
        effective_params: {},
        calc: makeCalc(),
        revenue: null,
        hints: [],
        warnings: [],
      },
      pendingFields: ["monthly_rent"],
    });

    expect(await screen.findByText("还没有已保存的方案版本")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /从当前测算保存为新版本/ }));
    fireEvent.change(screen.getByLabelText(/新版本标签（可选）/), {
      target: { value: "社区店方案" },
    });
    fireEvent.click(screen.getByLabelText(/保存时即确认版本（confirmed）/));
    fireEvent.click(screen.getByRole("button", { name: "保存为新版本" }));

    await waitFor(() => {
      expect(backend.calls.some((call) => call.method === "POST" && call.path === "/versions")).toBe(
        true,
      );
    });
    const saveCall = backend.calls.find(
      (call) => call.method === "POST" && call.path === "/versions",
    ) as CallRecord;
    expect(saveCall.body).toMatchObject({
      plan_name: "成都春熙路奶茶",
      label: "社区店方案",
      confirmed: true,
      pending_fields: ["monthly_rent"],
    });
    expect(saveCall.body.calc.total_initial_investment).toBe(305000);
    expect(saveCall.body.site.name).toBe("示例点位A");

    expect(await screen.findByText(/已保存版本 v1（社区店方案，状态：已确认）/)).toBeInTheDocument();
    await waitFor(() => {
      expect(within(timelineList()).getByText("社区店方案")).toBeInTheDocument();
    });
    expect(within(timelineList()).getByText("已确认")).toBeInTheDocument();
  });

  it("录入月度实绩（默认值来自预测）并可删除，随后展示归因表与瀑布图", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [makeVersion("ver-1", "plan-1", 1, { label: "社区店方案", status: "confirmed" })],
    });
    renderView({ planId: "plan-1", dataMonth: "202609" });

    await waitForVersionDetail("ver-1");
    expect(screen.getByText(/该版本尚未录入投后实绩/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /录入月度实绩/ }));
    const monthInput = screen.getByLabelText(/统计月份（YYYYMM）/);
    expect(monthInput).toHaveValue("202609");
    expect(screen.getByLabelText(/营业天数（天）/)).toHaveValue("30");
    expect(screen.getByLabelText(/实际日客流/)).toHaveValue("86");
    expect(screen.getByLabelText(/实际客单价/)).toHaveValue("31.4");
    expect(screen.getByLabelText(/实际月营收/)).toHaveValue("81000");
    expect(screen.getByLabelText(/实际月总成本/)).toHaveValue("63850");
    expect(screen.getByLabelText(/实际月净利/)).toHaveValue("17150");

    fireEvent.change(monthInput, { target: { value: "202610" } });
    fireEvent.change(screen.getByLabelText(/实际固定成本/), { target: { value: "38000" } });
    fireEvent.click(screen.getByRole("button", { name: "录入该月实绩" }));

    await waitFor(() => {
      expect(
        backend.calls.some(
          (call) => call.method === "POST" && call.path === "/versions/ver-1/actuals",
        ),
      ).toBe(true);
    });
    const postCall = backend.calls.find(
      (call) => call.method === "POST" && call.path === "/versions/ver-1/actuals",
    ) as CallRecord;
    expect(postCall.body).toEqual({
      month: "202610",
      operating_days: 30,
      actual_daily_customers: 86,
      actual_aov: 31.4,
      actual_monthly_revenue: 81000,
      actual_monthly_total_cost: 63850,
      actual_monthly_net_profit: 17150,
      actual_fixed_cost: 38000,
      notes: "",
      replace: false,
    });

    const actualsTable = await screen.findByRole("table", { name: "已录入投后实绩" });
    expect(within(actualsTable).getByText("202610")).toBeInTheDocument();
    expect(screen.queryByText(/该版本尚未录入投后实绩/)).not.toBeInTheDocument();
    expect(
      screen.getByRole("table", { name: "预测 vs 实绩四维利润偏差归因表" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /投后实绩四维利润偏差归因瀑布图/ }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "删除 202610 实绩" }));
    await waitFor(() => {
      expect(
        backend.calls.some(
          (call) => call.method === "DELETE" && call.path === "/versions/ver-1/actuals/act-1",
        ),
      ).toBe(true);
    });
    await waitFor(() => {
      expect(screen.queryByRole("table", { name: "已录入投后实绩" })).not.toBeInTheDocument();
    });
    expect(screen.getByText(/该版本尚未录入投后实绩/)).toBeInTheDocument();
  });

  it("同月实绩未勾选覆盖返回 409 中文拒绝；勾选 replace 后受控覆盖更新", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [makeVersion("ver-1", "plan-1", 1, { label: "社区店方案", status: "confirmed" })],
      actuals: { "ver-1": [makeActual(1, "202610")] },
    });
    renderView({ planId: "plan-1" });

    await waitForVersionDetail("ver-1");
    fireEvent.click(screen.getByRole("button", { name: /录入月度实绩/ }));
    fireEvent.change(screen.getByLabelText(/统计月份（YYYYMM）/), { target: { value: "202610" } });
    fireEvent.click(screen.getByRole("button", { name: "录入该月实绩" }));

    const errorBanner = (await screen.findByText("实绩操作失败")).closest(".banner") as HTMLElement;
    expect(
      within(errorBanner).getByText(/该版本 ver-1 在 202610 已录入实绩/),
    ).toBeInTheDocument();
    expect(
      within(errorBanner).getByText(/勾选「同月已有记录时覆盖更新（replace=True）」后再提交/),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/同月已有记录时覆盖更新（replace=true）/));
    fireEvent.click(screen.getByRole("button", { name: "录入该月实绩" }));

    await waitFor(() => {
      const posts = backend.calls.filter(
        (call) => call.method === "POST" && call.path === "/versions/ver-1/actuals",
      );
      expect(posts).toHaveLength(2);
      expect(posts[1].body.replace).toBe(true);
    });
    await waitFor(() => {
      expect(screen.queryByText("实绩操作失败")).not.toBeInTheDocument();
    });
    const actualsTable = screen.getByRole("table", { name: "已录入投后实绩" });
    // 表头 + 1 条实绩（受控覆盖，不新增同月记录）
    expect(within(actualsTable).getAllByRole("row")).toHaveLength(2);
  });

  it("展示四维利润偏差归因表与瀑布图；经验贝叶斯建议默认关闭、显式确认后才生效", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [
        makeVersion("ver-1", "plan-1", 1, { label: "社区店方案", status: "applied", applied_at: NOW }),
      ],
      actuals: {
        "ver-1": [makeActual(1, "202608"), makeActual(2, "202609"), makeActual(3, "202610")],
      },
    });
    renderView({ planId: "plan-1" });

    const attribution = await screen.findByRole("table", {
      name: "预测 vs 实绩四维利润偏差归因表",
    });
    expect(within(attribution).getByText("客流与营业天数贡献")).toBeInTheDocument();
    expect(within(attribution).getByText("客单价贡献")).toBeInTheDocument();
    expect(within(attribution).getByText("变动成本率贡献")).toBeInTheDocument();
    expect(within(attribution).getByText("固定成本贡献")).toBeInTheDocument();
    expect(within(attribution).getByText("恒等式残差 / 是否闭合")).toBeInTheDocument();
    expect(within(attribution).getByText("0.000000 元 / 闭合")).toBeInTheDocument();
    expect(within(attribution).getByText("¥60,000 ~ ¥95,000")).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /投后实绩四维利润偏差归因瀑布图/ }),
    ).toBeInTheDocument();

    // 经验贝叶斯：默认不勾选、不自动生效
    const checkbox = (await screen.findByLabelText(
      /我确认采用经验贝叶斯建议系数/,
    )) as HTMLInputElement;
    expect(checkbox).not.toBeChecked();
    expect(screen.getByText("未生效（默认不自动生效）")).toBeInTheDocument();
    expect(screen.getByText("建议系数尚未生效")).toBeInTheDocument();
    expect(screen.getByText("未生效")).toBeInTheDocument();

    fireEvent.click(checkbox);

    await waitFor(() => {
      expect(
        backend.calls.some(
          (call) =>
            call.method === "GET" &&
            call.path === "/versions/ver-1/actuals" &&
            call.search.includes("confirmed_empirical=true"),
        ),
      ).toBe(true);
    });
    expect(
      await screen.findByText(
        /已按用户显式确认应用建议系数（effective_factor=0\.9345，仅本次会话展示）/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/我确认采用经验贝叶斯建议系数/)).toBeChecked();
    expect(screen.getByText("已生效（显式确认）")).toBeInTheDocument();
  });

  it("实绩转「我的真实参考店」：写入 workspace.calcOptions.referenceStore 并提示前往测算页", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [makeVersion("ver-1", "plan-1", 1, { label: "社区店方案", status: "confirmed" })],
      actuals: { "ver-1": [makeActual(1, "202610")] },
    });
    renderView({ planId: "plan-1" });

    await screen.findByRole("table", { name: "实绩生成的参考店候选" });
    fireEvent.click(screen.getByRole("button", { name: "实绩转「我的真实参考店」" }));

    await waitFor(() => {
      expect(
        backend.calls.some(
          (call) =>
            call.method === "POST" &&
            call.path === "/versions/ver-1/actuals/to-reference-store",
        ),
      ).toBe(true);
    });
    await waitFor(() => {
      expect(screen.getByTestId("probe-reference")).toHaveTextContent("示例点位A（实绩参考店）");
    });
    expect(screen.getByTestId("probe-use-ref")).toHaveTextContent("true");
    expect(await screen.findByText("已写入「我的真实参考店」")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "前往测算页校准" }));
    expect(screen.getByTestId("probe-view")).toHaveTextContent("calc");
  });

  it("跨版本对比：勾选 2–3 个版本生成对比，并可携带选中版本前往「04 报告」", async () => {
    const backend = setupBackend({
      plans: [PLAN_1],
      versions: [
        makeVersion("ver-1", "plan-1", 1, { label: "社区店方案", status: "applied", applied_at: NOW }),
        makeVersion("ver-2", "plan-1", 2, {
          label: "商场店方案",
          status: "confirmed",
          calc: makeCalc({ monthly_net_profit: 21500 }),
        }),
      ],
    });
    renderView({ planId: "plan-1" });

    const picker = await screen.findByRole("group", { name: "可选对比版本" });
    await waitFor(() => {
      expect(within(picker).getByRole("button", { name: "v1 · 社区店方案" })).toHaveAttribute(
        "aria-pressed",
        "true",
      );
      expect(within(picker).getByRole("button", { name: "v2 · 商场店方案" })).toHaveAttribute(
        "aria-pressed",
        "true",
      );
    });

    // 仅剩 1 个版本时不发请求并给出中文提示
    fireEvent.click(within(picker).getByRole("button", { name: "v1 · 社区店方案" }));
    fireEvent.click(screen.getByRole("button", { name: "生成对比" }));
    expect(
      await screen.findByText("请选择 2–3 个版本进行对比（当前已选 1 个）"),
    ).toBeInTheDocument();
    expect(backend.calls.some((call) => call.path === "/versions/compare")).toBe(false);

    fireEvent.click(within(picker).getByRole("button", { name: "v1 · 社区店方案" }));
    fireEvent.click(screen.getByRole("button", { name: "生成对比" }));

    await waitFor(() => {
      const call = backend.calls.find(
        (item) => item.method === "POST" && item.path === "/versions/compare",
      );
      expect([...(call?.body.version_ids ?? [])].sort()).toEqual(["ver-1", "ver-2"]);
    });
    const panelTitle = await screen.findByText("版本对比结果");
    const panel = panelTitle.closest("section") as HTMLElement;
    expect(within(panel).getByText("差异小结")).toBeInTheDocument();
    expect(within(panel).getByText("月净利最高：v2（¥17,150）")).toBeInTheDocument();
    expect(within(panel).getByText("v1 与 v2 成本参数来源不同，注意口径")).toBeInTheDocument();
    expect(within(panel).getByText("月净利（元/月）")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "携带选中版本前往「04 报告」" }));
    expect(screen.getByTestId("probe-view")).toHaveTextContent("report");
    expect(screen.getByTestId("probe-last-version")).toHaveTextContent("ver-2");
  });
});
