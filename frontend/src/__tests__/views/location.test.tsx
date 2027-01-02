/**
 * F6 02 点位与位置数据视图单测：
 * 覆盖内置示例载入、位置快照查询与 4 分区 Tabs、MCP 503 中文错误与一键切回 mock、
 * 统计月份校验、P1-3 实地踩点硬伤实时预览与保存/清空（含依赖缓存失效）。
 */
import { useEffect } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui";
import { useWorkspace, WorkspaceProvider, type WorkspaceState } from "@/store/workspace";
import type {
  FieldAuditPreviewResponse,
  LocationDisplay,
  LocationSnapshotResponse,
  MetaResponse,
  SiteSnapshot,
  SiteSpec,
} from "@/types/api";
import LocationView from "@/views/location";
import { clearSnapshotDisplayCache, stripFieldAudit } from "@/views/location/helpers";

/* ------------------------------------------------------------------ */
/* 夹具                                                                */
/* ------------------------------------------------------------------ */

const metaFixture: MetaResponse = {
  default_provider_mode: "mock",
  default_month: "202609",
  llm_mode_text: "规则抽取模式",
  demo_sentence: "我想在成都春熙路开一家奶茶店",
  badges: {
    mock: "示例数据（mock，非实时）",
    live: "实时 MCP 数据",
    mock_mode: "示例数据（mock，离线）",
    mcp_mode: "实时 MCP（需凭证）",
    index_note: "指数不是人数 / 月均非实时：位置指数仅代表相对热度，不能当作人数使用。",
    disclaimer: "本工具与生成报告均不构成投资建议。",
  },
  cost_param_groups: {},
  param_field_meta: {},
  store_type_options: [
    { value: "mall", label: "商场店" },
    { value: "community", label: "社区店" },
    { value: "street", label: "街边店" },
  ],
  depreciable_key_labels: {},
  templates: [],
  field_audit_rules: {
    property_checks: {
      fire_safety: {
        label: "正规消防与产权清晰",
        required_for: "all",
        blocking: true,
        note: "核查消防验收/备案、产权与租赁资质；不可整改的硬伤按一票否决处理",
      },
      power_capacity: {
        label: "电力负荷达标或增容可控",
        required_for: "all",
        blocking: true,
        note: "核对进户容量（kW）与设备总负荷",
      },
      water_drainage: {
        label: "上下水/排污达标",
        required_for: "all",
        blocking: true,
        note: "核查给排水、隔油池/排污条件与物业限制",
      },
      rider_access: {
        label: "骑手临停与取餐动线通畅",
        required_for: "delivery",
        blocking: false,
        note: "外卖占比高时影响出单效率",
      },
    },
    micro_exposure: {
      weights: {
        visibility_cone: 0.35,
        main_flow_side: 0.3,
        storefront_width_access: 0.2,
        sun_shade_side: 0.15,
      },
      items: {
        visibility_cone: {
          label: "视线锥体（20m/10m/5m 视线无遮挡）",
          hint: "1 分=完全遮挡；3 分=部分可见；5 分=远距离正对主视角无遮挡",
        },
        main_flow_side: { label: "人流主动线顺路侧", hint: "3 分=可见但需折返" },
        storefront_width_access: { label: "面宽与无阶梯障碍", hint: "3 分=一般" },
        sun_shade_side: { label: "阳面/舒适侧", hint: "3 分=一般" },
      },
    },
  },
  contract_defaults: {},
  contract_rules: {},
  channel_defaults_sample: {},
};

const sampleSites: SiteSpec[] = [
  {
    id: "mock-community-jianshe",
    name: "示例·建设路社区店",
    type: "community",
    address: "成都市成华区建设路社区（示例点位）",
    city: "成都",
    business_district: "建设路",
    month: "202609",
    is_mock: true,
    extra: { fixture_id: "community", sample: true, match: "all" },
  },
  {
    id: "mock-mall-chunxi",
    name: "示例·春熙路商圈商场店",
    type: "mall",
    address: "成都市锦江区春熙路商圈（示例点位）",
    city: "成都",
    business_district: "春熙路",
    month: "202609",
    is_mock: true,
    extra: { fixture_id: "mall", sample: true, match: "keyword" },
  },
];

const MOCK_BADGE = "示例数据（mock，非实时）";
const INDEX_NOTE = "指数不是人数 / 月均非实时：位置指数仅代表相对热度，不能当作人数使用。";
const MCP_UNAVAILABLE_MESSAGE =
  "真实 MCP 调用已被环境变量 RIA_REAL_MCP=0 关闭；请改用 mock 模式（LOCATION_PROVIDER=mock），或移除 RIA_REAL_MCP=0 后重试";
const MCP_UNAVAILABLE_HINT = "可切换为示例数据（mock，离线）继续体验";

function buildSnapshotResponse(site: SiteSpec, month: string): LocationSnapshotResponse {
  const snapshot: SiteSnapshot = {
    site,
    demographics: {
      uv_index: 6343,
      stats_type: "home",
      age_distribution: { "19-24": 0.0723, "25-29": 0.0978 },
      gender_distribution: { female: 0.424, male: 0.576 },
      consumption_level: { high: 0.09, mid: 0.5 },
      dining_consumption_level: { "0-49": 0.62, "50-99": 0.3 },
      dining_preference: { 快餐: 0.2, 早餐: 0.15 },
      tgi: {},
    },
    visitor_profile: {
      uv_index: 130159,
      age_distribution: { "19-24": 0.145, "25-29": 0.209 },
      gender_distribution: { female: 0.51, male: 0.49 },
    },
    daily_traffic: { workday: 80699, weekend: 130159, holiday: 143175 },
    hourly_traffic: { "17": 24951, "18": 25223, "19": 23069 },
    competition: {
      category_code: "050300",
      category_name: "快餐厅",
      radius_m: 500,
      count: 14,
      density_per_km2: 17.83,
      queried_count: 14,
      items: [],
      items_truncated: false,
    },
    reach: { walk: { "10": 0.62 }, bike: { "10": 4.2 } },
    sources: [
      {
        kind: "mcp",
        label: "常驻分析－自定义围栏－月级（示例数据）",
        tool: "amap_gapi_month_wkt_pmnt_insight",
        month,
        is_mock: true,
        note: "示例数据：非真实 MCP 返回非实时",
      },
    ],
    is_mock: true,
    month,
    warnings: [
      "所有「指数」均为相对指数，不是人数；月级 / 月均天级 / 月均小时级数据非实时",
      "示例数据（mock）：社区店示例夹具（mock），非真实 MCP 返回",
    ],
    extra: {},
  };

  const display: LocationDisplay = {
    badge: MOCK_BADGE,
    index_note: INDEX_NOTE,
    month,
    site_summary: [
      { label: "点位名称", value: site.name || site.id },
      { label: "点位编号", value: site.id },
      { label: "统计月份", value: month },
    ],
    demographics: {
      stats_type: "home",
      stats_type_label: "常驻客群",
      uv_index_home: 6343,
      uv_visitor: 130159,
      metrics: [
        { label: "常驻客群规模指数（uv_index）", value: "6,343.0（相对指数，不是人数）" },
        { label: "统计口径（stats_type）", value: "常驻客群" },
      ],
      age: [
        { name: "19-24", value: 0.0723 },
        { name: "25-29", value: 0.0978 },
      ],
      gender: [
        { name: "女", value: 0.424 },
        { name: "男", value: 0.576 },
      ],
      consumption: [
        { name: "高", value: 0.09 },
        { name: "中", value: 0.5 },
      ],
      dining_consumption: [
        { name: "0-49 元/人", value: 0.62 },
        { name: "50-99 元/人", value: 0.3 },
      ],
      dining_preference: [
        { name: "快餐", value: 0.2 },
        { name: "早餐", value: 0.15 },
      ],
      tgi: [{ name: "25-29", value: 112 }],
      visit_age: [
        { name: "19-24", value: 0.145 },
        { name: "25-29", value: 0.209 },
      ],
      visit_gender: [
        { name: "女", value: 0.51 },
        { name: "男", value: 0.49 },
      ],
    },
    daily_traffic: [
      { day_type: "workday", label: "工作日", value: 80699 },
      { day_type: "weekend", label: "周末", value: 130159 },
      { day_type: "holiday", label: "节假日", value: 143175 },
    ],
    hourly_traffic: [
      { hour: 17, value: 24951 },
      { hour: 18, value: 25223 },
      { hour: 19, value: 23069 },
    ],
    competition: {
      count: 14,
      density_per_km2: 17.83,
      radius_m: 500,
      category_name: "快餐厅",
      note: "点位数量可能包含同一商场分区，不等于独立门店数；竞争强弱仅作温和修正。点位明细由 poiDetail 控制（默认关闭以节省额度；底层最多 200 条，超出会截断）。",
      rows: [
        { label: "分类", value: "快餐厅" },
        { label: "统计半径（米）", value: "500" },
        { label: "同类点位数量", value: "14" },
        { label: "同类点位密度（个/km²）", value: "17.83" },
      ],
      items: [],
      items_truncated: false,
    },
    reach: {
      rows: [
        {
          mode: "walk",
          label: "步行",
          entries: [{ label: "10 分钟", value: "0.62 km²" }],
        },
        {
          mode: "bike",
          label: "骑行",
          entries: [{ label: "10 分钟", value: "4.20 km²" }],
        },
      ],
    },
    sources: [
      {
        kind: "mcp",
        label: "常驻分析－自定义围栏－月级（示例数据）",
        tool: "amap_gapi_month_wkt_pmnt_insight",
        month,
        is_mock: true,
        note: "示例数据：非真实 MCP 返回非实时",
        kind_label: "位置数据（MCP）",
        source_label: "位置数据（MCP）：常驻分析－自定义围栏－月级（示例数据）",
        month_text: month,
      },
      {
        kind: "mcp",
        label: "客流分析－自定义围栏－月均小时级（示例数据）",
        tool: "amap_gapi_month_hour_wkt_flow_insight",
        month,
        is_mock: true,
        note: "示例数据",
      },
    ],
  };

  return { snapshot, display };
}

function buildPreviewResponse(
  rawAudit: Record<string, any>,
  snapshot: SiteSnapshot | null,
): FieldAuditPreviewResponse {
  const props = (rawAudit.property_checks || {}) as Record<string, string>;
  const micro = (rawAudit.micro_exposure || {}) as Record<string, number>;
  const normalized: Record<string, unknown> = {};
  if (Object.keys(props).length) normalized.property_checks = props;
  if (Object.keys(micro).length) normalized.micro_exposure = micro;
  if (rawAudit.mode) normalized.mode = rawAudit.mode;
  if (rawAudit.daily_effective_footfall) {
    normalized.daily_effective_footfall = rawAudit.daily_effective_footfall;
  }
  if (rawAudit.competitor_daily_orders) {
    normalized.competitor_daily_orders = rawAudit.competitor_daily_orders;
    normalized.relative_factor = rawAudit.relative_factor || "base";
  }
  if (Object.keys(normalized).length === 0) {
    return {
      normalized_audit: {},
      preview: null,
      snapshot_with_audit: snapshot ? stripFieldAudit(snapshot) : null,
    };
  }

  const blocked = props.fire_safety === "fail_blocking";
  const preview = {
    provided: true,
    mode: rawAudit.mode || "footfall_funnel",
    property: {
      provided: true,
      blocked,
      blocking_count: blocked ? 1 : 0,
      violations: blocked
        ? [{ key: "fire_safety", label: "正规消防与产权清晰" }]
        : [],
      key_risks: [],
      missing_required: blocked ? [] : ["上下水/排污达标"],
      warnings: [],
    },
    micro_exposure: Object.keys(micro).length
      ? { provided: true, score: 3.9, factor: 1.0675 }
      : { provided: false },
    daily_range: rawAudit.daily_effective_footfall
      ? { low: 20.5, base: 49.19, high: 102.48, unit: "人/日" }
      : null,
    daily_meta: rawAudit.daily_effective_footfall ? { mode: "footfall_funnel" } : null,
    warnings: blocked
      ? [
          "物业硬件一票否决：存在不可整改的物业/消防/排烟/电力/上下水硬伤，需先整改或更换点位（触发 PROPERTY_COMPLIANCE_BLOCK）。",
        ]
      : [],
  };

  return {
    normalized_audit: normalized,
    preview,
    snapshot_with_audit: snapshot
      ? { ...snapshot, extra: { ...(snapshot.extra || {}), field_audit: normalized } }
      : null,
  };
}

/* ------------------------------------------------------------------ */
/* fetch mock                                                         */
/* ------------------------------------------------------------------ */

interface RecordedCall {
  url: string;
  method: string;
  body: Record<string, any> | undefined;
}

const recordedCalls: RecordedCall[] = [];

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
  const method = (init?.method || "GET").toUpperCase();
  let body: Record<string, any> | undefined;
  if (typeof init?.body === "string") {
    try {
      body = JSON.parse(init.body) as Record<string, any>;
    } catch {
      body = undefined;
    }
  }
  recordedCalls.push({ url, method, body });

  if (url.endsWith("/api/v1/location/samples") && method === "GET") {
    return jsonResponse({ sites: sampleSites });
  }
  if (url.endsWith("/api/v1/location/resolve") && method === "POST") {
    if (body?.mode === "mcp") {
      return jsonResponse(
        {
          error: {
            code: "UNAVAILABLE",
            message: MCP_UNAVAILABLE_MESSAGE,
            hint: MCP_UNAVAILABLE_HINT,
          },
        },
        503,
      );
    }
    return jsonResponse({
      sites: sampleSites,
      mode: body?.mode || "mock",
      mode_label: "示例数据（mock，离线）",
    });
  }
  if (url.endsWith("/api/v1/location/snapshot") && method === "POST") {
    if (body?.mode === "mcp") {
      return jsonResponse(
        {
          error: {
            code: "UNAVAILABLE",
            message: MCP_UNAVAILABLE_MESSAGE,
            hint: MCP_UNAVAILABLE_HINT,
          },
        },
        503,
      );
    }
    const site = (body?.site || sampleSites[0]) as SiteSpec;
    return jsonResponse(
      buildSnapshotResponse(site, String(body?.month || site.month || "202609")),
    );
  }
  if (url.endsWith("/api/v1/location/field-audit/preview") && method === "POST") {
    return jsonResponse(
      buildPreviewResponse(
        (body?.raw_audit || {}) as Record<string, any>,
        (body?.snapshot || null) as SiteSnapshot | null,
      ),
    );
  }
  throw new Error(`Unexpected fetch: ${method} ${url}`);
});

/* ------------------------------------------------------------------ */
/* 测试壳层：注入 meta / 暴露工作区状态                                */
/* ------------------------------------------------------------------ */

function Boot({ preset }: { preset?: Record<string, unknown> }) {
  const { state, dispatch } = useWorkspace();
  (window as typeof window & { __riaTestDispatch?: typeof dispatch }).__riaTestDispatch = dispatch;
  useEffect(() => {
    dispatch({ type: "SET_META", meta: metaFixture });
    dispatch({ type: "SET_DATA_MONTH", month: metaFixture.default_month });
    if (preset) dispatch({ type: "PATCH_STATE", patch: preset as Partial<WorkspaceState> });
  }, [dispatch, preset]);
  return (
    <>
      <div data-testid="ws-state">
        {JSON.stringify({
          fieldAudit: state.fieldAudit,
          snapshotExtra: state.snapshot?.extra ?? null,
          evalResult: state.evalResult,
          compareResult: state.compareResult,
          activeView: state.activeView,
          providerMode: state.providerMode,
        })}
      </div>
      <LocationView />
    </>
  );
}

function renderView(preset?: Record<string, unknown>) {
  return render(
    <WorkspaceProvider>
      <ToastProvider>
        <Boot preset={preset} />
      </ToastProvider>
    </WorkspaceProvider>,
  );
}

function workspaceState() {
  return JSON.parse(screen.getByTestId("ws-state").textContent || "{}") as {
    fieldAudit: Record<string, any> | null;
    snapshotExtra: Record<string, any> | null;
    evalResult: unknown;
    compareResult: unknown;
    activeView: string;
    providerMode: string;
  };
}

async function loadSamples() {
  fireEvent.click(screen.getByRole("button", { name: /载入内置示例候选点/ }));
  await waitFor(() => {
    expect(screen.getByText("示例·春熙路商圈商场店")).toBeInTheDocument();
  });
}

async function querySnapshot() {
  fireEvent.click(screen.getByRole("button", { name: "查询位置数据" }));
  await waitFor(() => {
    expect(screen.getByRole("heading", { name: "位置数据快照" })).toBeInTheDocument();
  });
}

beforeEach(() => {
  recordedCalls.length = 0;
  fetchMock.mockClear();
  clearSnapshotDisplayCache();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/* ------------------------------------------------------------------ */
/* 用例                                                                */
/* ------------------------------------------------------------------ */

describe("02 点位与位置数据视图", () => {
  it("载入内置示例候选点：展示候选卡片、当前点位高亮与候选列表", async () => {
    renderView();
    expect(screen.getByRole("button", { name: "查询位置数据" })).toBeDisabled();

    await loadSamples();

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/location/samples"),
      expect.objectContaining({ method: "GET" }),
    );
    expect(screen.getAllByText("示例·建设路社区店").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/示例数据（mock，非实时）/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("当前点位").length).toBeGreaterThan(0);
    expect(screen.queryByText(/已保存候选列表/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "查询位置数据" })).toBeEnabled();
    expect(
      screen.getAllByRole("button", { name: "加入候选列表（供多点位筛选）" }),
    ).toHaveLength(2);

    // 切换到第二个候选点：加入已保存候选列表
    fireEvent.click(screen.getByRole("button", { name: "设为当前点位" }));
    await waitFor(() => {
      expect(screen.getByText("已保存候选列表（1）")).toBeInTheDocument();
    });
    expect(screen.getAllByText(/当前点位：示例·春熙路商圈商场店/).length).toBeGreaterThan(0);

    // 再把第一个候选点加入候选列表（供多点位筛选）
    fireEvent.click(screen.getByRole("button", { name: "加入候选列表（供多点位筛选）" }));
    await waitFor(() => {
      expect(screen.getByText("已保存候选列表（2）")).toBeInTheDocument();
    });

    // 移除已保存候选点
    fireEvent.click(screen.getByRole("button", { name: "移除候选点位 示例·春熙路商圈商场店" }));
    await waitFor(() => {
      expect(screen.getByText("已保存候选列表（1）")).toBeInTheDocument();
    });
    expect(
      screen.getByRole("button", { name: "移除候选点位 示例·建设路社区店" }),
    ).toBeInTheDocument();
  });

  it("查询位置快照：强制徽标与口径提示、4 个分段 Tabs 与下一步前往测算", async () => {
    renderView();
    await loadSamples();
    await querySnapshot();

    const snapshotCall = recordedCalls.find((call) => call.url.includes("/location/snapshot"));
    expect(snapshotCall?.body).toMatchObject({ month: "202609", mode: "mock" });
    expect((snapshotCall?.body?.site as SiteSpec)?.id).toBe("mock-community-jianshe");

    // 强制透出 mock 徽标与固定口径提示
    expect(screen.getAllByText(MOCK_BADGE).length).toBeGreaterThan(1);
    expect(screen.getAllByText(new RegExp(INDEX_NOTE.slice(0, 12))).length).toBeGreaterThan(0);

    // 客群画像（默认 Tab）
    expect(screen.getByText("常驻客群规模指数（uv_index）")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /年龄分布（常驻客群）/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /性别分布（常驻客群）/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /^消费水平（常驻客群）/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /餐饮消费水平（常驻客群）/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /餐饮偏好（品类占比）/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /TGI 目标群体指数/ })).toBeInTheDocument();
    expect(screen.getByText("到访客群画像（visitor_profile）")).toBeInTheDocument();

    // 日型与小时客流
    fireEvent.click(screen.getByRole("tab", { name: "日型与小时客流" }));
    expect(screen.getByRole("img", { name: /日型客流指数柱状图/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /24 小时月均客流指数折线图/ })).toBeInTheDocument();
    expect(
      screen.getByText("指数仅代表相对热度，不是人数；月均天级数据非实时。"),
    ).toBeInTheDocument();

    // 竞争供给与可达圈（含商场分区口径提示 + walk/bike 表）
    fireEvent.click(screen.getByRole("tab", { name: "竞争供给与可达圈" }));
    expect(screen.getByText(/点位数量可能包含同一商场分区/)).toBeInTheDocument();
    expect(screen.getByText("步行")).toBeInTheDocument();
    expect(screen.getByText("骑行")).toBeInTheDocument();
    expect(screen.getByText("10 分钟：0.62 km²")).toBeInTheDocument();
    expect(screen.getByText("10 分钟：4.20 km²")).toBeInTheDocument();
    expect(screen.getByText(/可达圈为覆盖面积估算/)).toBeInTheDocument();

    // 数据来源（SourceList 标注 tool / month / mock）
    fireEvent.click(screen.getByRole("tab", { name: "数据来源" }));
    expect(screen.getByText("调用工具")).toBeInTheDocument();
    expect(screen.getByText("amap_gapi_month_wkt_pmnt_insight")).toBeInTheDocument();
    expect(screen.getByText("amap_gapi_month_hour_wkt_flow_insight")).toBeInTheDocument();

    // 下一步：前往测算
    fireEvent.click(screen.getByRole("button", { name: "下一步：前往测算与方案对比" }));
    expect(workspaceState().activeView).toBe("calc");
  });

  it("MCP 解析 503：展示中文错误、重试与一键切回示例数据（mock）", async () => {
    renderView();
    fireEvent.click(screen.getByRole("tab", { name: /实时 MCP（需凭证）/ }));
    fireEvent.change(screen.getByLabelText(/地址 \/ 商圈 \/ 关键词/), {
      target: { value: "成都春熙路" },
    });
    fireEvent.click(screen.getByRole("button", { name: "解析候选点位" }));

    await waitFor(() => {
      expect(screen.getByText(MCP_UNAVAILABLE_MESSAGE)).toBeInTheDocument();
    });
    expect(screen.getByText("实时 MCP 不可用（HTTP 503）")).toBeInTheDocument();
    expect(screen.getByText(MCP_UNAVAILABLE_HINT)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "重试" })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "一键切回示例数据（mock）" }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "一键切回示例数据（mock）" }));
    await waitFor(() => {
      expect(screen.getByText("示例·春熙路商圈商场店")).toBeInTheDocument();
    });

    const resolveCalls = recordedCalls.filter((call) => call.url.includes("/location/resolve"));
    expect(resolveCalls[0]?.body).toMatchObject({ mode: "mcp", query: "成都春熙路" });
    expect(resolveCalls[resolveCalls.length - 1]?.body).toMatchObject({
      mode: "mock",
      query: "成都春熙路",
    });
    expect(screen.queryByText(MCP_UNAVAILABLE_MESSAGE)).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /示例数据（mock，离线）/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("MCP 查询快照 503：一键切回 mock 重试成功并展示快照", async () => {
    renderView();
    await loadSamples();
    fireEvent.click(screen.getByRole("tab", { name: /实时 MCP（需凭证）/ }));
    fireEvent.click(screen.getByRole("button", { name: "查询位置数据" }));

    await waitFor(() => {
      expect(screen.getByText(MCP_UNAVAILABLE_MESSAGE)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "一键切回示例数据（mock）" }));

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "位置数据快照" })).toBeInTheDocument();
    });
    const snapshotCalls = recordedCalls.filter((call) => call.url.includes("/location/snapshot"));
    expect(snapshotCalls[0]?.body).toMatchObject({ mode: "mcp", month: "202609" });
    expect(snapshotCalls[snapshotCalls.length - 1]?.body).toMatchObject({
      mode: "mock",
      month: "202609",
    });
    expect(screen.getAllByText(MOCK_BADGE).length).toBeGreaterThan(0);
  });

  it("非法统计月份在前端校验拦截且不发起快照请求", async () => {
    renderView();
    await loadSamples();
    const monthInput = screen.getByLabelText(/统计月份（YYYYMM）/);
    fireEvent.change(monthInput, { target: { value: "202613" } });
    expect(screen.getByText(/月份需在 01–12 之间/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "查询位置数据" }));
    expect(screen.getByText(/月份需在 01–12 之间/)).toBeInTheDocument();
    expect(recordedCalls.some((call) => call.url.includes("/location/snapshot"))).toBe(false);
  });

  it("实地踩点回填：硬伤实时预览、保存写入工作区并清空依赖缓存、支持清空", async () => {
    renderView();
    await loadSamples();
    await querySnapshot();

    // 模拟已有测算/筛结果，验证保存会清空依赖缓存
    const testDispatch = (window as typeof window & { __riaTestDispatch?: (action: any) => void })
      .__riaTestDispatch;
    expect(testDispatch).toBeTypeOf("function");
    act(() => {
      testDispatch?.({ type: "SET_EVAL_RESULT", result: { effective_params: {}, hints: [], warnings: [] } });
      testDispatch?.({
        type: "SET_COMPARE_RESULT",
        result: { columns: [], rows: [], baseline_index: 0, highlights: [], warnings: [] },
      });
    });
    expect(workspaceState().evalResult).not.toBeNull();
    expect(workspaceState().compareResult).not.toBeNull();

    // 展开 P1-3 实地踩点抽屉
    fireEvent.click(screen.getByRole("button", { name: /实地踩点回填（P1-3/ }));

    // 物业硬伤：不可整改 → 实时红线拦截预览
    fireEvent.change(screen.getByLabelText(/正规消防与产权清晰/), {
      target: { value: "fail_blocking" },
    });
    fireEvent.change(screen.getByLabelText(/视线锥体/), { target: { value: "4" } });
    fireEvent.change(screen.getByLabelText(/日均有效过路客流/), { target: { value: "3200" } });
    fireEvent.change(screen.getByLabelText(/实地校准模式/), {
      target: { value: "footfall_funnel" },
    });

    await waitFor(
      () => {
        expect(screen.getByText(/🔴 红线拦截预览：PROPERTY_COMPLIANCE_BLOCK/)).toBeInTheDocument();
      },
      { timeout: 2500 },
    );
    expect(screen.getAllByText(/正规消防与产权清晰/).length).toBeGreaterThan(1);
    expect(screen.getByText(/实地客流校准（field_audit）：20.5 \/ 49.19 \/ 102.48 人\/日/)).toBeInTheDocument();

    // 保存实地踩点回填
    fireEvent.click(screen.getByRole("button", { name: "保存实地踩点回填并应用到当前快照" }));
    await waitFor(() => {
      const ws = workspaceState();
      expect(ws.fieldAudit).toMatchObject({
        property_checks: { fire_safety: "fail_blocking" },
        micro_exposure: { visibility_cone: 4 },
        daily_effective_footfall: 3200,
      });
      expect(ws.snapshotExtra?.field_audit).toMatchObject({
        property_checks: { fire_safety: "fail_blocking" },
      });
      // 保存后依赖缓存（evalResult / compareResult 等）被清空
      expect(ws.evalResult).toBeNull();
      expect(ws.compareResult).toBeNull();
    });

    const previewCalls = recordedCalls.filter((call) =>
      call.url.includes("/location/field-audit/preview"),
    );
    const saveCall = previewCalls[previewCalls.length - 1];
    expect(saveCall?.body).toMatchObject({
      raw_audit: {
        property_checks: { fire_safety: "fail_blocking" },
        micro_exposure: { visibility_cone: 4 },
        daily_effective_footfall: 3200,
        mode: "footfall_funnel",
      },
    });
    expect(saveCall?.body?.snapshot).toBeTruthy();

    // 清空实地踩点回填
    fireEvent.click(screen.getByRole("button", { name: "清空实地踩点回填" }));
    await waitFor(() => {
      const ws = workspaceState();
      expect(ws.fieldAudit).toBeNull();
      expect(ws.snapshotExtra?.field_audit).toBeUndefined();
    });
  });
});
