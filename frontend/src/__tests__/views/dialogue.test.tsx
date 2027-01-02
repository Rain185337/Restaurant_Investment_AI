import { useEffect, type JSX } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "@/api/client";
import { ToastProvider } from "@/components/ui";
import { useWorkspace, WorkspaceProvider } from "@/store/workspace";
import type {
  CalcResult,
  ChatMessage,
  EvaluateResponse,
  GeneratedPlanPayload,
  MetaResponse,
  NextQuestion,
  SessionSnapshot,
  SlotView,
} from "@/types/api";
import DialogueView from "@/views/dialogue";

vi.mock("@/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/client")>();
  return {
    ...actual,
    api: {
      get: vi.fn(),
      post: vi.fn(),
      put: vi.fn(),
      del: vi.fn(),
    },
    copyText: vi.fn().mockResolvedValue(true),
  };
});

/* ------------------------------------------------------------------ */
/* 固定夹具                                                           */
/* ------------------------------------------------------------------ */

const DEMO_SENTENCE =
  "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，第一次开店，我自己看店，不想冒太大风险";

const META: MetaResponse = {
  default_provider_mode: "mock",
  default_month: "202609",
  llm_mode_text: "规则抽取模式",
  demo_sentence: DEMO_SENTENCE,
  badges: {
    mock: "示例数据（mock，非实时）",
    live: "实时 MCP 数据",
    index_note: "指数不是人数 / 月均非实时：位置指数仅代表相对热度，不能当作人数使用。",
    disclaimer: "本工具与生成报告均不构成投资建议；请在签约前实地核实客流、租金、转让费与加盟条款。",
  },
  cost_param_groups: {},
  param_field_meta: {},
  store_type_options: [],
  depreciable_key_labels: {},
  templates: [],
  field_audit_rules: {},
  contract_defaults: {},
  contract_rules: {},
  channel_defaults_sample: {},
};

/** 展示顺序（与后端 `display.ordered_slot_ids` 一致）：10 项关键 + 5 项附加 */
const SLOT_DEFS: [string, string][] = [
  ["city", "城市"],
  ["business_district", "商圈/区域"],
  ["category", "品类"],
  ["brand", "品牌"],
  ["store_type", "店型"],
  ["area_sqm", "面积（㎡）"],
  ["budget", "总预算（元）"],
  ["experience", "经营经验"],
  ["involvement", "在店程度"],
  ["risk_preference", "风险偏好"],
  ["franchise_fee", "加盟费（元）"],
  ["monthly_rent", "月租金（元/月）"],
  ["average_salary", "人均月薪（元/月）"],
  ["candidate_sites", "候选点位"],
  ["reference_store", "参考店（可选）"],
];

/** 关键槽位追问优先级（与后端 `KEY_FIELD_ORDER` 一致） */
const KEY_FIELD_ORDER = [
  "budget",
  "city",
  "business_district",
  "category",
  "area_sqm",
  "store_type",
  "brand",
  "experience",
  "involvement",
  "risk_preference",
];

const KEY_SET = new Set(KEY_FIELD_ORDER);

/** 默认建议（与后端 `DEFAULT_FIELD_VALUES` 一致）：只有这几项能被「采用默认建议」补齐 */
const DEFAULTS: Record<string, [unknown, string]> = {
  budget: [300000, "30 万元（¥300,000）"],
  area_sqm: [40, "40 ㎡"],
  store_type: ["community", "社区店"],
  experience: ["first_time", "首次开店"],
  involvement: ["full_time", "本人全职在店"],
  risk_preference: ["balanced", "均衡"],
};

const STATUS_LABELS: Record<string, string> = {
  missing: "缺失",
  user_provided: "用户已填写",
  confirmed: "已确认",
  ai_inferred_unconfirmed: "AI 推断待确认",
};

const CALC: CalcResult = {
  total_initial_investment: 305000,
  monthly_revenue: 40097.24,
  monthly_total_cost: 49534.03,
  monthly_net_profit: 9436.79,
  profit_margin: 0.2354,
  payback_months: 32.3,
  cumulative_payback_month: 35.5,
  break_even_daily_customers: 135.76,
  break_even_daily_customers_rounded: 136,
  break_even_monthly_revenue: 54615.38,
  fixed_monthly_costs: 23000,
  initial_investment_items: [],
  monthly_cost_items: [],
  scenarios: {},
  sensitivity: [],
  tornado: [],
  budget: 300000,
  budget_status: "within_budget",
  budget_remaining: 85500,
  budget_exceeded: null,
};

const EVAL_RESULT: EvaluateResponse = {
  effective_params: {},
  revenue: {
    daily_customers: { low: 63, base: 96, high: 150, unit: "人/日" },
    average_order_value: { low: 20, base: 25, high: 30, unit: "元" },
    monthly_revenue: { low: 18900, base: 40097, high: 86000, unit: "元/月" },
    calibration: "uncalibrated",
  },
  profile_rules: null,
  calc: CALC,
  decision_support: {
    risks: [],
    decision_gate: {
      gate_status: "amber_negotiate",
      gate_label: "🟡 可谈判优化",
      gate_text: "能赚钱但回本偏慢：建议先谈租金与人工，再复核日客流。",
      counts: { amber: 1 },
      hard_kill: [],
      negotiable: [],
      verify_required: [],
    },
    reverse_stress: {},
    franchise_claim: { provided: false },
  },
  hints: [],
  warnings: [],
};

const QUICK_PAYLOAD: GeneratedPlanPayload = {
  plan_name: "示例奶茶品牌·春熙路商场店开店方案",
  profile: {
    budget: 300000,
    city: "成都",
    business_district: "春熙路",
    category: "奶茶",
    brand: "示例奶茶品牌",
    store_type: "mall",
    area_sqm: 40,
  },
  params: {
    store_area: 40,
    budget: 300000,
    daily_customers: 0,
    average_order_value: 0,
    extras: { defaults_used: true },
  },
  assumptions: [],
  sites: [],
  confirmations: [],
  pending_fields: [],
};

/* ------------------------------------------------------------------ */
/* 假后端（严格复刻 /api/v1/sessions/* 的响应形状）                     */
/* ------------------------------------------------------------------ */

interface FakeSessionState {
  id: string;
  slots: Map<string, SlotView>;
  messages: ChatMessage[];
}

function makeSlot(fieldId: string, label: string, overrides: Partial<SlotView> = {}): SlotView {
  const isKey = KEY_SET.has(fieldId);
  return {
    field_id: fieldId,
    label,
    value: null,
    display_value: "待补充",
    status: "missing",
    status_label: STATUS_LABELS.missing,
    source: null,
    source_label: "未标注来源",
    note: "",
    is_key: isKey,
    group: isKey ? "key" : "extra",
    is_pending: false,
    ...overrides,
  };
}

function newFakeSession(id: string): FakeSessionState {
  const slots = new Map<string, SlotView>();
  for (const [fieldId, label] of SLOT_DEFS) {
    slots.set(fieldId, makeSlot(fieldId, label));
  }
  return { id, slots, messages: [] };
}

function fillSlot(
  session: FakeSessionState,
  fieldId: string,
  value: unknown,
  display: string,
  status: string,
  sourceLabel: string,
  note = "",
): void {
  const slot = session.slots.get(fieldId);
  if (!slot) return;
  session.slots.set(fieldId, {
    ...slot,
    value,
    display_value: display,
    status,
    status_label: STATUS_LABELS[status] || status,
    source_label: sourceLabel,
    note,
    is_pending: status === "ai_inferred_unconfirmed",
  });
}

function nextQuestionOf(session: FakeSessionState): NextQuestion | null {
  for (const fieldId of KEY_FIELD_ORDER) {
    const slot = session.slots.get(fieldId);
    if (!slot || slot.value === null || slot.value === undefined || slot.status === "missing") {
      const slotMeta = SLOT_DEFS.find(([fid]) => fid === fieldId);
      const question: NextQuestion = {
        field_id: fieldId,
        label: slot?.label || slotMeta?.[1] || fieldId,
        question: `请补充「${slot?.label || fieldId}」？`,
      };
      const preset = DEFAULTS[fieldId];
      if (preset) question.default = preset[0];
      return question;
    }
  }
  for (const fieldId of KEY_FIELD_ORDER) {
    const slot = session.slots.get(fieldId);
    if (slot && slot.status === "ai_inferred_unconfirmed") {
      return {
        field_id: fieldId,
        label: slot.label || fieldId,
        question: `「${slot.label}」我暂按「${slot.display_value}」记录（AI 建议，待确认），请问确认吗？`,
        default: slot.value,
        confirm: true,
      };
    }
  }
  return null;
}

function snapshotOf(session: FakeSessionState): SessionSnapshot {
  const slots = [...session.slots.values()];
  const pending = slots.filter((slot) => slot.is_pending).map((slot) => slot.field_id);
  const confirmed = KEY_FIELD_ORDER.filter((fieldId) => {
    const slot = session.slots.get(fieldId);
    return (
      slot !== undefined &&
      slot.value !== null &&
      slot.value !== undefined &&
      (slot.status === "confirmed" || slot.status === "user_provided")
    );
  }).length;
  const llmText = fake?.llmModeText || "规则抽取模式";
  return {
    session_id: session.id,
    llm_mode_text: llmText,
    llm_mode: llmText.includes("LLM") ? "llm" : "rule",
    messages: session.messages.map((message) => ({ ...message })),
    slots,
    pending_fields: pending,
    next_question: nextQuestionOf(session),
    key_progress: { confirmed, total: KEY_FIELD_ORDER.length },
    can_generate: confirmed >= KEY_FIELD_ORDER.length,
    last_turn_note: fake?.llmNote || "",
    profile: null,
  };
}

function applyDemoMessage(session: FakeSessionState, text: string): string {
  session.messages.push({ role: "user", text });
  fillSlot(session, "city", "成都", "成都", "user_provided", "用户输入");
  fillSlot(session, "business_district", "春熙路", "春熙路", "user_provided", "用户输入");
  fillSlot(session, "category", "奶茶", "奶茶", "user_provided", "用户输入");
  fillSlot(session, "area_sqm", 40, "40 ㎡", "user_provided", "用户输入");
  fillSlot(session, "budget", 300000, "30 万元（¥300,000）", "user_provided", "用户输入");
  fillSlot(session, "experience", "first_time", "首次开店", "user_provided", "用户输入");
  fillSlot(session, "involvement", "full_time", "本人全职在店", "user_provided", "用户输入");
  fillSlot(session, "risk_preference", "conservative", "保守", "user_provided", "用户输入");
  fillSlot(
    session,
    "store_type",
    "community",
    "社区店",
    "ai_inferred_unconfirmed",
    "模型假设：规则推断",
    "规则推断（待确认）",
  );
  const reply =
    "已记录：面积（㎡）＝40 ㎡、总预算（元）＝30 万元、品类＝奶茶、经营经验＝首次开店、在店程度＝本人全职在店、风险偏好＝保守、商圈/区域＝春熙路、城市＝成都。\n" +
    "AI 建议（待确认）：店型＝社区店。\n" +
    "考虑加盟哪个品牌？（例如：蜜雪冰城；还没想好可以回复“还没定”）";
  session.messages.push({ role: "assistant", text: reply });
  return reply;
}

function handleMessage(session: FakeSessionState, text: string): unknown {
  let reply: string;
  if (text.includes("还没定")) {
    session.messages.push({ role: "user", text });
    fillSlot(session, "brand", "待定", "待定", "user_provided", "用户输入");
    reply = "已记录：品牌＝待定。\n「店型」我暂按「社区店」记录（AI 建议，待确认），请问确认吗？";
    session.messages.push({ role: "assistant", text: reply });
  } else if (text === "确认") {
    session.messages.push({ role: "user", text });
    for (const slot of session.slots.values()) {
      if (!slot.is_pending) continue;
      fillSlot(session, slot.field_id, slot.value, slot.display_value, "confirmed", "用户确认");
    }
    reply = "已确认：店型＝社区店。\n关键信息已齐全并确认，可以生成选址与投资测算方案了。";
    session.messages.push({ role: "assistant", text: reply });
  } else {
    reply = applyDemoMessage(session, text);
  }
  return {
    session: snapshotOf(session),
    turn: {
      reply,
      updated_fields: [],
      next_question: nextQuestionOf(session),
      pending_fields: snapshotOf(session).pending_fields,
    },
  };
}

function handleConfirm(session: FakeSessionState, fieldId: string, newValue: unknown): unknown {
  const slot = session.slots.get(fieldId);
  if (!slot) {
    throw new ApiError(`未知槽位：${fieldId}`, { status: 422, code: "VALIDATION_ERROR" });
  }
  if (newValue !== undefined && newValue !== null) {
    const raw = String(newValue).trim();
    if (raw === "火星店") {
      throw new ApiError(
        `「${slot.label}」取值不合法：'火星店'，可选值为 mall（商场店）、community（社区店）、street（街边店）`,
        { status: 422, code: "VALIDATION_ERROR", field: fieldId },
      );
    }
    if (fieldId === "store_type") {
      const map: Record<string, [string, string]> = {
        商场店: ["mall", "商场店"],
        社区店: ["community", "社区店"],
        街边店: ["street", "街边店"],
      };
      const [value, display] = map[raw] || [raw, raw];
      fillSlot(session, fieldId, value, display, "confirmed", "用户编辑并确认", "用户编辑并确认");
    } else {
      fillSlot(session, fieldId, raw, raw, "confirmed", "用户编辑并确认", "用户编辑并确认");
    }
  } else {
    fillSlot(session, fieldId, slot.value, slot.display_value, "confirmed", "用户确认");
  }
  return snapshotOf(session);
}

function handleReject(session: FakeSessionState, fieldId: string): unknown {
  const slot = session.slots.get(fieldId);
  if (!slot) {
    throw new ApiError(`未知槽位：${fieldId}`, { status: 422, code: "VALIDATION_ERROR" });
  }
  fillSlot(session, fieldId, null, "待补充", "missing", "未标注来源");
  return snapshotOf(session);
}

function handleSuggestDefaults(session: FakeSessionState): unknown {
  let filled = 0;
  for (const fieldId of KEY_FIELD_ORDER) {
    const slot = session.slots.get(fieldId);
    const preset = DEFAULTS[fieldId];
    if (!slot || !preset) continue;
    const empty = slot.value === null || slot.value === undefined || slot.status === "missing";
    if (!empty) continue;
    fillSlot(
      session,
      fieldId,
      preset[0],
      preset[1],
      "ai_inferred_unconfirmed",
      "模型假设：默认建议",
      "默认建议（待确认）",
    );
    filled += 1;
  }
  if (filled > 0) {
    session.messages.push({
      role: "assistant",
      text: "已按默认建议补齐缺失项（待确认），请逐项确认或修改。",
    });
  }
  return snapshotOf(session);
}

function buildPlanPayload(session: FakeSessionState): GeneratedPlanPayload {
  const snapshot = snapshotOf(session);
  return {
    plan_name: "成都春熙路奶茶社区店开店方案",
    profile: {
      budget: 300000,
      city: "成都",
      business_district: "春熙路",
      category: "奶茶",
      brand: "待定",
      store_type: "community",
      area_sqm: 40,
      experience: "first_time",
      involvement: "full_time",
      risk_preference: "conservative",
    },
    params: {
      store_area: 40,
      budget: 300000,
      store_type: "community",
      brand_name: "待定",
      daily_customers: 0,
      average_order_value: 0,
      extras: { defaults_used: true },
    },
    assumptions: [
      {
        text: "城市：成都（用户输入）",
        source: { kind: "user", label: "用户输入" },
        field: "city",
        value: "成都",
      },
    ],
    sites: [],
    confirmations: [],
    pending_fields: snapshot.pending_fields,
  };
}

interface FakeBackend {
  sessions: Map<string, FakeSessionState>;
  quickPayload: GeneratedPlanPayload;
  evaluateResult: EvaluateResponse;
  evaluateError: ApiError | null;
  calls: { path: string; body: unknown }[];
  llmModeText: string;
  llmNote: string;
}

let fake: FakeBackend;

function handlePost(path: string, body: unknown): unknown {
  const payload = (body ?? {}) as Record<string, unknown>;
  if (path === "/sessions") {
    const session = newFakeSession(`sess-test-${fake.sessions.size + 1}`);
    fake.sessions.set(session.id, session);
    return snapshotOf(session);
  }
  if (path === "/sessions/quick-default") return fake.quickPayload;
  if (path === "/calc/evaluate") {
    if (fake.evaluateError) throw fake.evaluateError;
    return fake.evaluateResult;
  }
  const sessionMatch = /^\/sessions\/([^/]+)(\/.*)?$/.exec(path);
  if (!sessionMatch) throw new Error(`未预期的 POST 路径：${path}`);
  const session = fake.sessions.get(sessionMatch[1]);
  if (!session) {
    throw new ApiError(`会话不存在或已过期：${sessionMatch[1]}`, {
      status: 404,
      code: "NOT_FOUND",
    });
  }
  const rest = sessionMatch[2] || "";
  if (rest === "/messages") return handleMessage(session, String(payload.text ?? ""));
  if (rest === "/suggest-defaults") return handleSuggestDefaults(session);
  if (rest === "/reset") {
    session.messages = [];
    session.slots = newFakeSession(session.id).slots;
    return snapshotOf(session);
  }
  if (rest === "/generate-plan") return buildPlanPayload(session);
  const slotMatch = /^\/slots\/([^/]+)\/(confirm|reject)$/.exec(rest);
  if (slotMatch) {
    const [, fieldId, action] = slotMatch;
    return action === "confirm"
      ? handleConfirm(session, fieldId, payload.new_value)
      : handleReject(session, fieldId);
  }
  throw new Error(`未预期的 POST 路径：${path}`);
}

beforeEach(() => {
  fake = {
    sessions: new Map(),
    quickPayload: QUICK_PAYLOAD,
    evaluateResult: EVAL_RESULT,
    evaluateError: null,
    calls: [],
    llmModeText: "规则抽取模式",
    llmNote: "",
  };
  vi.mocked(api.post).mockImplementation((path: string, body?: unknown) => {
    fake.calls.push({ path, body });
    try {
      return Promise.resolve(handlePost(path, body));
    } catch (err) {
      return Promise.reject(err);
    }
  });
});

/* ------------------------------------------------------------------ */
/* 测试壳：Workspace + Toast + 状态探针                                 */
/* ------------------------------------------------------------------ */

interface ProbeState {
  view: string;
  sessionId: string | null;
  generated: boolean;
  planName: string;
  city: string | null;
  storeArea: number | null;
  pending: string[];
  hasEval: boolean;
}

function Probe(): JSX.Element {
  const { state, dispatch } = useWorkspace();
  useEffect(() => {
    dispatch({ type: "SET_META", meta: META });
  }, [dispatch]);
  const value: ProbeState = {
    view: state.activeView,
    sessionId: state.session?.session_id ?? null,
    generated: state.generated,
    planName: state.planName,
    city: state.profile?.city ?? null,
    storeArea: state.params?.store_area ?? null,
    pending: state.pendingFields,
    hasEval: Boolean(state.evalResult),
  };
  return <div data-testid="probe">{JSON.stringify(value)}</div>;
}

function renderDialogue() {
  return render(
    <WorkspaceProvider>
      <ToastProvider>
        <Probe />
        <DialogueView />
      </ToastProvider>
    </WorkspaceProvider>,
  );
}

function readProbe(): ProbeState {
  return JSON.parse(screen.getByTestId("probe").textContent || "{}") as ProbeState;
}

function postCalls(pathPart: string) {
  return fake.calls.filter((call) => call.path.includes(pathPart));
}

async function sendText(user: ReturnType<typeof userEvent.setup>, text: string): Promise<void> {
  const dock = screen.getByLabelText("输入你的开店需求或回答");
  await user.clear(dock);
  await user.type(dock, text);
  await user.click(screen.getByRole("button", { name: "发送" }));
}

/** 首屏点击示例芯片 → 发送示例原句，进入双栏工作台（8/10，店型待确认）。 */
async function startFromDemo(user: ReturnType<typeof userEvent.setup>): Promise<void> {
  await user.click(screen.getByRole("button", { name: "成都春熙路 · 40㎡ 奶茶" }));
  expect(screen.getByLabelText("输入你的开店需求或回答")).toHaveValue(DEMO_SENTENCE);
  await user.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByRole("group", { name: "待确认假设：店型" });
}

/** 补上品牌并确认 AI 推断的店型，让关键信息达到 10/10（可生成方案）。 */
async function reachReadyGate(user: ReturnType<typeof userEvent.setup>): Promise<void> {
  await sendText(user, "还没定");
  const confirmChip = await screen.findByRole("button", { name: "确认「社区店」" });
  await user.click(confirmChip);
  await waitFor(() => {
    expect(screen.getByText("关键信息已齐全并确认，可以生成方案")).toBeInTheDocument();
  });
}

/* ------------------------------------------------------------------ */
/* 用例                                                               */
/* ------------------------------------------------------------------ */

describe("01 对话开户视图", () => {
  it("首屏展示呼吸光场、换词药丸、命令 Dock、3 个示例芯片与 5 步流程预览", () => {
    renderDialogue();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("一句话，算清这家店");
    // 换词药丸 sr-only 全文
    expect(screen.getByText("能不能开、多久回本、风险在哪")).toBeInTheDocument();
    // 3 个示例芯片（首个 = 后端 meta.demo_sentence）
    expect(screen.getByRole("button", { name: "成都春熙路 · 40㎡ 奶茶" })).toHaveAttribute(
      "title",
      DEMO_SENTENCE,
    );
    expect(screen.getByRole("button", { name: "杭州滨江 · 60㎡ 面馆" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "深圳南山 · 80㎡ 轻食" })).toBeInTheDocument();
    // 5 步流程预览
    const flow = screen.getByLabelText("工作流程");
    for (const step of ["对话开户", "点位数据", "测算对比", "报告", "版本历史"]) {
      expect(within(flow).getByText(step)).toBeInTheDocument();
    }
    // 次级文字链
    expect(screen.getByRole("button", { name: "跳过对话，直接体验示例方案" })).toBeInTheDocument();
    // 未发送前不显示工作台
    expect(screen.queryByRole("heading", { name: "对话" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "发送" })).toBeDisabled();
  });

  it("发送示例原句后收拢 Hero 并进入双栏工作台（消息、槽位、待确认琥珀卡与 8/10 环形进度）", async () => {
    const user = userEvent.setup();
    renderDialogue();

    await user.click(screen.getByRole("button", { name: "成都春熙路 · 40㎡ 奶茶" }));
    const sendBtn = screen.getByRole("button", { name: "发送" });
    expect(sendBtn).toBeEnabled();
    await user.click(sendBtn);

    // 先 POST /sessions 再 POST /sessions/{id}/messages
    await screen.findByRole("group", { name: "待确认假设：店型" });
    expect(postCalls("/messages")[0].path).toBe("/sessions/sess-test-1/messages");
    expect(postCalls("/messages")[0].body).toEqual({ text: DEMO_SENTENCE });
    expect(readProbe().sessionId).toBe("sess-test-1");

    // Hero 收拢：示例 / 流程预览区退出无障碍树与 Tab 顺序
    expect(document.querySelector(".dialogue-hero")).toHaveClass("compact");
    expect(document.querySelector(".examples")).toHaveAttribute("inert");
    expect(document.querySelector(".hero-extras")).toHaveAttribute("inert");

    // 消息气泡（用户 + 助手）
    const msgs = screen.getByLabelText("对话记录");
    expect(within(msgs).getByText(DEMO_SENTENCE)).toBeInTheDocument();
    expect(
      within(msgs).getByText(/AI 建议（待确认）：店型＝社区店/),
    ).toBeInTheDocument();

    // 左侧抽取模式说明
    expect(screen.getAllByText("规则抽取模式").length).toBeGreaterThan(0);
    expect(screen.getByText(/当前仅使用规则抽取（离线，不访问网络）/)).toBeInTheDocument();

    // 下一问提示
    expect(screen.getByLabelText("下一个问题")).toHaveTextContent("品牌");

    // 右侧环形进度 8/10
    const ring = screen.getByRole("progressbar", { name: "关键信息完成度" });
    expect(ring).toHaveAttribute("aria-valuenow", "8");
    expect(ring).toHaveAttribute("aria-valuemax", "10");

    // 槽位卡片：已填写 + 待确认 + 缺失 + 来源
    const slots = screen.getByLabelText("关键信息槽位");
    expect(within(slots).getByText("成都")).toBeInTheDocument();
    expect(within(slots).getByText("30 万元（¥300,000）")).toBeInTheDocument();
    expect(within(slots).getByText("待补充")).toBeInTheDocument();
    expect(within(slots).getAllByText("用户已填写").length).toBeGreaterThan(0);
    expect(within(slots).getAllByText("AI 推断待确认").length).toBeGreaterThan(0);
    expect(within(slots).getAllByText("用户输入").length).toBeGreaterThan(0);

    // 待确认琥珀卡提示「未经确认不进入方案与测算」
    const card = screen.getByRole("group", { name: "待确认假设：店型" });
    expect(within(card).getByText(/未经确认不会进入方案、测算与报告/)).toBeInTheDocument();
    expect(within(card).getByText("来源：模型假设：规则推断")).toBeInTheDocument();

    // 确认门禁未就绪
    expect(screen.getByText(/还差 2 项：/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "生成方案" })).toBeDisabled();

    // 附加槽位折叠区存在
    expect(screen.getByRole("button", { name: /附加信息（可选）/ })).toBeInTheDocument();
  });

  it("LLM 增强模式下展示抽取模式标识与 LLM 说明", async () => {
    fake.llmModeText = "LLM 增强模式";
    fake.llmNote = "AI 增强不可用（TimeoutError），已回落到规则抽取";
    const user = userEvent.setup();
    renderDialogue();
    await startFromDemo(user);

    expect(screen.getAllByText("LLM 增强模式").length).toBeGreaterThan(0);
    expect(
      screen.getByText("当前使用 LLM 适配器建议（仍为待确认，需逐项确认后才生效）。"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("LLM 说明：AI 增强不可用（TimeoutError），已回落到规则抽取"),
    ).toBeInTheDocument();
  });

  it("快捷键：`/` 聚焦命令 Dock，Enter 发送当前输入", async () => {
    const user = userEvent.setup();
    renderDialogue();
    const dock = screen.getByLabelText("输入你的开店需求或回答");
    await user.keyboard("/");
    expect(dock).toHaveFocus();
    await user.type(dock, "我想开奶茶店");
    await user.keyboard("{Enter}");
    await screen.findByRole("group", { name: "待确认假设：店型" });
    expect(postCalls("/messages")[0].body).toEqual({ text: "我想开奶茶店" });
    expect(screen.getByRole("button", { name: "发送" })).toBeDisabled();
  });

  it("待确认卡片：确认后置为已确认并推进环形进度", async () => {
    const user = userEvent.setup();
    renderDialogue();
    await startFromDemo(user);

    const card = screen.getByRole("group", { name: "待确认假设：店型" });
    await user.click(within(card).getByRole("button", { name: "确认「店型」" }));

    await waitFor(() => {
      expect(screen.queryByRole("group", { name: "待确认假设：店型" })).not.toBeInTheDocument();
    });
    expect(postCalls("/slots/store_type/confirm")[0].body).toEqual({});
    expect(screen.getByRole("progressbar", { name: "关键信息完成度" })).toHaveAttribute(
      "aria-valuenow",
      "9",
    );
    const slot = document.querySelector('[data-field="store_type"]');
    expect(slot).toHaveAttribute("data-status", "confirmed");
    expect(slot).toHaveTextContent("✓ 已确认");
    expect(screen.getByText("已确认「店型」：社区店")).toBeInTheDocument();
    // 还差品牌 1 项
    expect(screen.getByText(/还差 1 项：品牌/)).toBeInTheDocument();
  });

  it("待确认卡片：修改后确认成功（后端规范化中文枚举）", async () => {
    const user = userEvent.setup();
    renderDialogue();
    await startFromDemo(user);

    const card = screen.getByRole("group", { name: "待确认假设：店型" });
    await user.click(within(card).getByRole("button", { name: "修改后确认「店型」" }));
    const input = within(card).getByLabelText("修改「店型」的值");
    expect(input).toHaveValue("社区店");
    await user.clear(input);
    await user.type(input, "商场店");
    await user.click(within(card).getByRole("button", { name: "确认修改" }));

    await waitFor(() => {
      expect(screen.queryByRole("group", { name: "待确认假设：店型" })).not.toBeInTheDocument();
    });
    expect(postCalls("/slots/store_type/confirm")[0].body).toEqual({ new_value: "商场店" });
    const slot = document.querySelector('[data-field="store_type"]');
    expect(slot).toHaveTextContent("商场店");
    expect(slot).toHaveAttribute("data-status", "confirmed");
  });

  it("待确认卡片：修改后确认遇到后端 422 时展示中文报错且不写入脏值", async () => {
    const user = userEvent.setup();
    renderDialogue();
    await startFromDemo(user);

    const card = screen.getByRole("group", { name: "待确认假设：店型" });
    await user.click(within(card).getByRole("button", { name: "修改后确认「店型」" }));
    const input = within(card).getByLabelText("修改「店型」的值");
    await user.clear(input);
    await user.type(input, "火星店");
    await user.click(within(card).getByRole("button", { name: "确认修改" }));

    const alert = await within(card).findByRole("alert");
    expect(alert).toHaveTextContent("「店型」取值不合法：'火星店'");
    // 仍在编辑态，未写入脏值
    expect(within(card).getByLabelText("修改「店型」的值")).toHaveValue("火星店");
    expect(card).toHaveTextContent("社区店");
    expect(screen.getByRole("progressbar", { name: "关键信息完成度" })).toHaveAttribute(
      "aria-valuenow",
      "8",
    );
    expect(document.querySelector('[data-field="store_type"]')).toHaveAttribute(
      "data-status",
      "ai_inferred_unconfirmed",
    );
  });

  it("待确认卡片：拒绝后槽位退回待补充，不会进入方案与测算", async () => {
    const user = userEvent.setup();
    renderDialogue();
    await startFromDemo(user);

    const card = screen.getByRole("group", { name: "待确认假设：店型" });
    await user.click(within(card).getByRole("button", { name: "拒绝「店型」" }));

    await waitFor(() => {
      expect(screen.queryByRole("group", { name: "待确认假设：店型" })).not.toBeInTheDocument();
    });
    expect(postCalls("/slots/store_type/reject")).toHaveLength(1);
    const slot = document.querySelector('[data-field="store_type"]');
    expect(slot).toHaveAttribute("data-status", "missing");
    expect(slot).toHaveTextContent("待补充");
    expect(screen.getByRole("progressbar", { name: "关键信息完成度" })).toHaveAttribute(
      "aria-valuenow",
      "8",
    );
    expect(screen.getByText(/还差 2 项：/)).toBeInTheDocument();
  });

  it("采用默认建议：仅为缺失的关键槽位填入待确认默认值", async () => {
    const user = userEvent.setup();
    renderDialogue();
    await startFromDemo(user);

    // 先拒绝店型，让它回到缺失（有默认建议「社区店」）
    const card = screen.getByRole("group", { name: "待确认假设：店型" });
    await user.click(within(card).getByRole("button", { name: "拒绝「店型」" }));
    await waitFor(() => {
      expect(screen.queryByRole("group", { name: "待确认假设：店型" })).not.toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: "采用默认建议" }));

    const filled = await screen.findByRole("group", { name: "待确认假设：店型" });
    expect(filled).toHaveTextContent("社区店");
    expect(filled).toHaveTextContent("默认建议（待确认）");
    expect(postCalls("/suggest-defaults")).toHaveLength(1);
    // 仍是待确认：未计入已确认进度
    expect(screen.getByRole("progressbar", { name: "关键信息完成度" })).toHaveAttribute(
      "aria-valuenow",
      "8",
    );
    expect(screen.getByText(/采用默认建议补齐/)).toBeInTheDocument();
  });

  it("清空对话：重置会话并回到首屏 Hero（点位快照等保留在 workspace）", async () => {
    const user = userEvent.setup();
    renderDialogue();
    await startFromDemo(user);

    await user.click(screen.getByRole("button", { name: "清空对话" }));

    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: "对话" })).not.toBeInTheDocument();
    });
    expect(postCalls("/reset")).toHaveLength(1);
    expect(readProbe().sessionId).toBe("sess-test-1");
    expect(document.querySelector(".dialogue-hero")).not.toHaveClass("compact");
    expect(readProbe().generated).toBe(false);
  });

  it("确认门禁就绪后可用 Ctrl+Enter 生成方案，并展示精简快览（4 个 KPI + 结论卡）", async () => {
    const user = userEvent.setup();
    renderDialogue();
    await startFromDemo(user);
    await reachReadyGate(user);

    // 门禁条点亮 + 生成方案可点
    const gate = screen.getByText("关键信息已齐全并确认，可以生成方案");
    expect(gate).toBeInTheDocument();
    const generateBtn = screen.getByRole("button", { name: "生成方案" });
    expect(generateBtn).toBeEnabled();
    expect(screen.getByRole("progressbar", { name: "关键信息完成度" })).toHaveAttribute(
      "aria-valuenow",
      "10",
    );

    await user.keyboard("{Control>}{Enter}{/Control}");

    const heading = await screen.findByRole("heading", {
      level: 2,
      name: "成都春熙路奶茶社区店开店方案",
    });
    expect(heading).toBeInTheDocument();
    expect(postCalls("/generate-plan")).toHaveLength(1);
    const evaluateCall = postCalls("/calc/evaluate")[0];
    expect(evaluateCall).toBeDefined();
    expect(evaluateCall.body).toMatchObject({
      profile: { city: "成都", store_type: "community" },
      defaults_confirmed: false,
      include_monte_carlo: false,
      include_cashflow: false,
      include_lifecycle: false,
    });

    // workspace 写入
    const state = readProbe();
    expect(state.generated).toBe(true);
    expect(state.planName).toBe("成都春熙路奶茶社区店开店方案");
    expect(state.city).toBe("成都");
    expect(state.storeArea).toBe(40);
    expect(state.hasEval).toBe(true);
    expect(state.pending).toEqual([]);

    // 结论卡（三层门禁标签）+ 4 个 KPI
    expect(screen.getByRole("heading", { level: 3, name: "可谈判优化" })).toBeInTheDocument();
    expect(
      screen.getByText("能赚钱但回本偏慢：建议先谈租金与人工，再复核日客流。"),
    ).toBeInTheDocument();
    for (const label of ["初始投入", "月净利（中性）", "静态回本", "保本日客流"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.getAllByText(/示例数据（mock，非实时）/).length).toBeGreaterThan(0);
    expect(screen.getByText(/指数不是人数 \/ 月均非实时/)).toBeInTheDocument();

    // 前往 03 测算对比
    await user.click(screen.getByRole("button", { name: "前往 03 测算对比" }));
    expect(readProbe().view).toBe("calc");
  });

  it("生成方案后测算快览 422 时给出中文原因与下一步指引（不阻塞方案写入）", async () => {
    const user = userEvent.setup();
    fake.evaluateError = new ApiError(
      "参数校验失败：客单价必须大于 0（当前 0.0）；客单价为 0 会把月营收算成 0，无法估算回本与保本客流",
      { status: 422, code: "VALIDATION_ERROR" },
    );
    renderDialogue();
    await startFromDemo(user);
    await reachReadyGate(user);

    await user.click(screen.getByRole("button", { name: "生成方案" }));

    expect(
      await screen.findByText("方案已写入工作区，测算快览暂不可用"),
    ).toBeInTheDocument();
    expect(screen.getByText(/客单价必须大于 0/)).toBeInTheDocument();
    expect(screen.getByText(/前往「02 点位数据」查询位置快照/)).toBeInTheDocument();

    // 方案已写入工作区，仍可一键前往点位页
    const state = readProbe();
    expect(state.generated).toBe(true);
    expect(state.hasEval).toBe(false);
    expect(screen.queryByText("初始投入")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "前往 02 点位数据" }));
    expect(readProbe().view).toBe("location");
  });

  it("跳过对话，直接体验示例方案：调用 quick-default 写入 workspace 并展示快览", async () => {
    const user = userEvent.setup();
    renderDialogue();

    await user.click(screen.getByRole("button", { name: "跳过对话，直接体验示例方案" }));

    const heading = await screen.findByRole("heading", {
      level: 2,
      name: "示例奶茶品牌·春熙路商场店开店方案",
    });
    expect(heading).toBeInTheDocument();
    expect(postCalls("/sessions/quick-default")).toHaveLength(1);
    expect(postCalls("/calc/evaluate")).toHaveLength(1);

    const state = readProbe();
    expect(state.generated).toBe(true);
    expect(state.planName).toBe("示例奶茶品牌·春熙路商场店开店方案");
    expect(state.city).toBe("成都");
    expect(state.storeArea).toBe(40);
    expect(state.hasEval).toBe(true);
    // 未创建对话会话，也未进入双栏工作台
    expect(state.sessionId).toBeNull();
    expect(screen.queryByRole("heading", { name: "对话" })).not.toBeInTheDocument();
    expect(screen.getByText("初始投入")).toBeInTheDocument();
    expect(screen.getByText("保本日客流")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "前往 02 点位数据" }));
    expect(readProbe().view).toBe("location");
  });
});
