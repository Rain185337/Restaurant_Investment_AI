import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ComparisonPanel from "@/components/shared/ComparisonPanel";
import DecisionGateBanner from "@/components/shared/DecisionGateBanner";
import ProfileRulesTable from "@/components/shared/ProfileRulesTable";
import SourceList from "@/components/shared/SourceList";
import type {
  AppliedRule,
  ComparisonResult,
  DecisionGate,
  SourceRef,
} from "@/types/api";

const comparison: ComparisonResult = {
  columns: [
    {
      id: "v1",
      label: "社区店",
      plan_name: "成都春熙路奶茶",
      version_no: 1,
      version_id: "ver-1",
      is_baseline: true,
    },
    {
      id: "v2",
      label: "商场店",
      plan_name: "成都春熙路奶茶",
      version_no: 2,
      version_id: "ver-2",
    },
  ],
  baseline_index: 0,
  rows: [
    {
      key: "monthly_net_profit",
      label: "月净利",
      unit: "元/月",
      values: [3865, 10200],
      delta_vs_baseline: [0, 6335],
      kind: "number",
    },
    {
      key: "payback_months",
      label: "静态回本",
      unit: "月",
      values: [55.5, null],
      delta_vs_baseline: [0, null],
      kind: "number",
    },
    {
      key: "monthly_revenue",
      label: "月营收区间",
      unit: "元/月",
      values: [{ low: 18132, base: 40097, high: 86244, unit: "元/月" }, null],
      delta_vs_baseline: [0, null],
      kind: "range",
    },
    {
      key: "risk_tags",
      label: "主要风险",
      values: [["回本过慢", "竞争拥挤"], ["租金偏高"]],
      kind: "list",
    },
  ],
  highlights: ["商场店月净利较社区店高 ¥6,335", "商场店回本更快但租金压力更大"],
  warnings: ["对比含示例默认参数版本，结论仅供内部评估"],
  generated_at: "2026-01-02T10:00:00",
};

describe("ComparisonPanel", () => {
  it("渲染并排表、基准列标记与口径说明", () => {
    render(<ComparisonPanel comparison={comparison} />);
    expect(screen.getByRole("heading", { level: 3, name: "多方案对比" })).toBeInTheDocument();
    const table = screen.getByRole("table", { name: /多方案对比表/ });
    const headers = within(table).getAllByRole("columnheader");
    expect(headers.map((h) => h.textContent)).toEqual([
      "指标",
      "成都春熙路奶茶 · 社区店（基准）",
      "成都春熙路奶茶 · 商场店",
    ]);
    // 口径说明
    expect(screen.getByText(/以「社区店」为基准列/)).toBeInTheDocument();
    // 区间值按低 ~ 高（中位）展示
    expect(within(table).getByText("¥18,132 ~ ¥86,244（中位 ¥40,097）")).toBeInTheDocument();
    // 回本月数：正常值与 null（不可回本 / 无数据）
    expect(within(table).getByText("55.5 个月")).toBeInTheDocument();
    expect(within(table).getByText("不可回本 / 无数据")).toBeInTheDocument();
  });

  it("数值行生成「较基准差值」子行，列表行不生成", () => {
    render(<ComparisonPanel comparison={comparison} />);
    const table = screen.getByRole("table", { name: /多方案对比表/ });
    const deltaRows = within(table).getAllByText(/·较基准差值$/);
    // 月净利 + 静态回本 + 月营收区间各一行；风险标签为 list 不生成
    expect(deltaRows).toHaveLength(3);
    expect(within(table).getByText("+¥6,335")).toBeInTheDocument();
    expect(within(table).getAllByText("基准")).toHaveLength(3);
    expect(within(table).queryByText("+¥6,335 元/月")).toBeNull();

    // 列表值用分号连接
    expect(within(table).getByText("回本过慢；竞争拥挤")).toBeInTheDocument();
  });

  it("展示差异小结与告警横幅", () => {
    render(<ComparisonPanel comparison={comparison} />);
    const highlights = screen.getByLabelText("差异小结");
    expect(within(highlights).getByText("商场店月净利较社区店高 ¥6,335")).toBeInTheDocument();
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("对比含示例默认参数版本，结论仅供内部评估");
    expect(screen.getByText(/生成于 2026-01-02T10:00:00/)).toBeInTheDocument();
  });

  it("无指标时给出空表占位", () => {
    render(
      <ComparisonPanel
        comparison={{
          columns: [{ id: "v1", label: "v1" }],
          rows: [],
          baseline_index: 0,
          highlights: [],
          warnings: [],
        }}
      />,
    );
    expect(screen.getByText("暂无可对比指标")).toBeInTheDocument();
  });
});

describe("ProfileRulesTable", () => {
  const rules: AppliedRule[] = [
    {
      rule: "conservative_rent_cap",
      label: "保守偏好：月租上限校验",
      field: "monthly_rent",
      before: 18000,
      after: 15000,
      reason: "月租超过保守阈值，自动下调到可承受区间",
      severity: "high",
      source: { kind: "benchmark", label: "行业基准", is_mock: true, month: "202609" },
    },
    {
      rule: "experience_buffer",
      label: "首次开店：预留缓冲",
      field: "working_capital",
      before: 50000,
      after: 80000,
      reason: "首次开店需更多流动资金",
      severity: "medium",
    },
  ];

  it("渲染规则表全部列，severity 用标签映射，来源带 mock 标注", () => {
    render(
      <ProfileRulesTable
        rules={rules}
        fieldLabels={{ monthly_rent: "月租金" }}
        hint="共 2 条"
      />,
    );
    expect(screen.getByRole("heading", { level: 3, name: "画像规则适配记录" })).toBeInTheDocument();
    expect(screen.getByText("共 2 条")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "画像规则适配记录" });
    expect(within(table).getByText("conservative_rent_cap")).toBeInTheDocument();
    expect(within(table).getByText("月租金")).toBeInTheDocument();
    // 未提供中文映射时回退字段名
    expect(within(table).getByText("working_capital")).toBeInTheDocument();
    expect(within(table).getByText("15,000")).toBeInTheDocument();
    expect(within(table).getByText("高")).toHaveClass("tag", "bad");
    expect(within(table).getByText("中")).toHaveClass("tag", "warn");
    expect(within(table).getByText("行业基准·示例数据（mock）")).toBeInTheDocument();
  });

  it("无规则时展示空态文案", () => {
    render(<ProfileRulesTable rules={[]} />);
    expect(screen.getByText("本次测算未触发画像规则适配")).toBeInTheDocument();
  });
});

describe("DecisionGateBanner", () => {
  const gate: DecisionGate = {
    gate_status: "amber_negotiate",
    gate_label: "🟡 可谈判优化",
    gate_text: "存在可通过降租解决的项目，建议先谈判再决策",
    counts: { hard_kill: 0, negotiable: 1, verify_required: 1 },
    hard_kill: [],
    negotiable: [{ code: "RENT_TOO_HIGH", title: "租金高于可承受上限" }],
    verify_required: [{ code: "TRAFFIC_NOT_AUDITED", title: "客流未经实地核实" }],
    unmapped: [{ code: "CUSTOM_RISK", title: "自定义风险项" }],
  };

  it("按 🔴/🟡/🔵 三层分层展示并给出总体结论", () => {
    render(<DecisionGateBanner gate={gate} />);
    expect(screen.getByRole("heading", { level: 3, name: "三层决策门禁" })).toBeInTheDocument();
    const summary = screen.getByRole("status");
    expect(summary).toHaveTextContent("可谈判优化");
    expect(summary).toHaveTextContent("存在可通过降租解决的项目，建议先谈判再决策");
    expect(summary).toHaveTextContent("共 2 项");

    // 三层标题
    expect(screen.getByRole("heading", { level: 4, name: "红线拦截" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 4, name: "可谈判优化" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 4, name: "前置核实" })).toBeInTheDocument();

    // 未触发层给出明确提示，触发层展示条目与代码
    expect(screen.getByText("本层未触发")).toBeInTheDocument();
    expect(screen.getByText("租金高于可承受上限")).toBeInTheDocument();
    expect(screen.getByText("RENT_TOO_HIGH")).toBeInTheDocument();
    expect(screen.getByText("客流未经实地核实")).toBeInTheDocument();
    // 未归层风险仍需人工可见
    expect(screen.getByText(/以下风险项未归入三层/)).toBeInTheDocument();
    expect(screen.getByText("自定义风险项")).toBeInTheDocument();
  });

  it("红线拦截结论使用 bad 语义", () => {
    const redGate: DecisionGate = {
      ...gate,
      gate_status: "red_blocked",
      gate_label: "🔴 红线拦截",
      gate_text: "存在不可整改硬伤",
      hard_kill: [{ code: "PROPERTY_COMPLIANCE_BLOCK", title: "物业不可整改硬伤" }],
      unmapped: [],
    };
    render(<DecisionGateBanner gate={redGate} />);
    const summary = screen.getByRole("status");
    expect(summary).toHaveClass("gate-bad");
    expect(summary).toHaveTextContent("共 3 项");
    expect(screen.getByRole("heading", { level: 4, name: "红线拦截" })).toBeInTheDocument();
    expect(screen.getByText("物业不可整改硬伤")).toBeInTheDocument();
  });
});

describe("SourceList", () => {
  const sources: SourceRef[] = [
    {
      kind: "mcp",
      label: "春熙路客流指数",
      tool: "amap.traffic_hourly",
      month: "202609",
      is_mock: false,
      retrieved_at: "2026-09-01T08:00:00Z",
    },
    {
      kind: "assumption",
      label: "平台佣金率假设",
      is_mock: true,
      note: "缺少真实合同条款时的保守假设",
    },
  ];

  it("突出 mock/工具/月份列并渲染来源类型标签", () => {
    render(<SourceList sources={sources} />);
    const table = screen.getByRole("table", { name: "数据来源清单" });
    expect(within(table).getByText("位置数据（MCP）")).toBeInTheDocument();
    expect(within(table).getByText("模型假设")).toHaveClass("tag", "warn");
    expect(within(table).getByText("amap.traffic_hourly")).toHaveClass("num");
    expect(within(table).getByText("2026-09")).toBeInTheDocument();
    expect(within(table).getByText("示例数据（mock，非实时）")).toHaveClass("tag", "warn");
    expect(within(table).getByText("实时 MCP 数据")).toHaveClass("tag", "ok");
    expect(within(table).getByText(/缺少真实合同条款时的保守假设/)).toBeInTheDocument();
  });

  it("空来源列表给出占位", () => {
    render(<SourceList sources={[]} />);
    expect(screen.getByText("暂无来源记录")).toBeInTheDocument();
  });
});
