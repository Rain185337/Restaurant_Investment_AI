import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  MonteCarloHistChart,
  ParetoScatterChart,
  RankingRadarChart,
  TornadoChart,
  WaterfallChart,
} from "@/components/charts";
import type {
  ActualAttribution,
  MonteCarloResult,
  RankingCandidate,
  SiteRankingResult,
  TornadoItem,
} from "@/types/api";

const tornadoFixture: TornadoItem[] = [
  {
    factor: "daily_customers",
    factor_label: "日客流",
    low_value: 80,
    high_value: 120,
    base_value: 100,
    target_metric: "monthly_net_profit",
    low_target: -2000,
    high_target: 9000,
    base_target: 3865,
    swing: 11000,
  },
  {
    factor: "monthly_rent",
    factor_label: "月租金",
    low_value: 0,
    high_value: 20000,
    base_value: 10000,
    target_metric: "monthly_net_profit",
    low_target: 7000,
    high_target: 500,
    base_target: 3865,
    swing: 6500,
  },
  {
    factor: "payback_factor",
    factor_label: "回本期因素",
    low_value: 0.8,
    high_value: 1.2,
    base_value: 1,
    target_metric: "payback_months",
    low_target: 24,
    high_target: 40,
    base_target: 30,
    swing: 16,
  },
];

const monteCarloFixture: MonteCarloResult = {
  n_trials: 1000,
  threshold_months: 24,
  profit_p10: -1200,
  profit_p50: 3500,
  profit_p90: 8200,
  first_year_profit_p10: -25000,
  first_year_profit_p50: 12000,
  first_year_profit_p90: 52000,
  payback_p10: 18,
  payback_p50: 26,
  payback_p90: 36,
  histograms: {
    steady_profit: [
      { bin_start: -5000, bin_end: -2500, count: 120, ratio: 0.12 },
      { bin_start: -2500, bin_end: 0, count: 200, ratio: 0.2 },
      { bin_start: 0, bin_end: 2500, count: 300, ratio: 0.3 },
      { bin_start: 2500, bin_end: 5000, count: 380, ratio: 0.38 },
    ],
    first_year_profit: [
      { bin_start: -50000, bin_end: 0, count: 300, ratio: 0.3 },
      { bin_start: 0, bin_end: 50000, count: 700, ratio: 0.7 },
    ],
    payback: [
      { bin_start: 12, bin_end: 24, count: 400, ratio: 0.4 },
      { bin_start: 24, bin_end: 36, count: 600, ratio: 0.6 },
    ],
  },
};

const candidatesFixture: RankingCandidate[] = [
  {
    candidate_id: "cand_1",
    label: "春熙路社区店",
    rank: 1,
    gate_status: "green_conditional",
    gate_label: "🟢 条件式通过",
    score: 82.5,
    dimensions: {
      payback_speed: 82.5,
      downside_safety: 76,
      location_fit: 88,
      capital_efficiency: 70,
    },
    initial_investment: 214500,
    monthly_net_profit: 3865,
    first_year_loss_prob: 0.18,
    is_pareto_optimal: true,
  },
  {
    candidate_id: "cand_2",
    label: "滨江社区店",
    rank: 2,
    gate_status: "amber_negotiate",
    gate_label: "🟡 可谈判优化",
    score: 61.2,
    dimensions: {
      payback_speed: 45,
      downside_safety: 40,
      location_fit: 72,
      capital_efficiency: 80,
    },
    initial_investment: 180000,
    monthly_net_profit: -500,
    first_year_loss_prob: 0.46,
    is_pareto_optimal: false,
  },
  {
    candidate_id: "cand_3",
    label: "南山商场店",
    rank: 3,
    gate_status: "red_blocked",
    gate_label: "🔴 红线拦截",
    score: 32.4,
    dimensions: {
      payback_speed: 20,
      downside_safety: 15,
      location_fit: 50,
      capital_efficiency: 30,
    },
    initial_investment: 360000,
    monthly_net_profit: 6200,
    first_year_loss_prob: 0.62,
    is_pareto_optimal: true,
  },
  {
    candidate_id: "cand_4",
    label: "建设路街边店",
    rank: 4,
    gate_status: "blue_verify_first",
    gate_label: "🔵 前置核实",
    score: 48.9,
    dimensions: {
      payback_speed: 55,
      downside_safety: 58,
      location_fit: 60,
      capital_efficiency: 62,
    },
    initial_investment: 150000,
    monthly_net_profit: 900,
    first_year_loss_prob: 0.33,
    is_pareto_optimal: false,
  },
];

const rankingFixture: SiteRankingResult = {
  risk_preference: "balanced",
  candidates: candidatesFixture,
  pareto_frontier: ["cand_1", "cand_3"],
};

const attributionFixture: ActualAttribution = {
  predicted_profit: 3865,
  actual_profit: 1200,
  delta_customers: -1500,
  delta_aov: -800,
  delta_variable_cost_rate: -300,
  delta_fixed_cost: 200,
  delta_revenue_structure: 100,
  delta_consistency: -365,
  delta_total: -2665,
  dominant_factor: "customers",
  dominant_factor_label: "客流/营业天数",
};

describe("TornadoChart", () => {
  it("默认月净利模式按摆幅降序渲染并标注基准值与上下浮动", () => {
    const { container } = render(<TornadoChart items={tornadoFixture} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("月净利（元/月）多因素敏感性龙卷风图");
    expect(container.textContent).toContain("基准目标：¥3,865");
    expect(container.textContent).toContain("低档情景");
    expect(container.textContent).toContain("高档情景");
    const rows = container.querySelectorAll("[data-tornado-row]");
    expect(rows.length).toBe(2);
    expect(rows[0].getAttribute("data-tornado-row")).toBe("日客流");
    expect(container.textContent).toContain("摆幅 ¥11,000");
    expect(container.textContent).toContain("摆幅 ¥6,500");
    expect(container.querySelectorAll("rect.chart-grow-x").length).toBe(4);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦因素行展示低档/基准/高档与摆幅 Tooltip", () => {
    const { container } = render(<TornadoChart items={tornadoFixture} />);
    const hit = container.querySelector(
      '[data-tornado-row="日客流"] .chart-hit',
    ) as SVGRectElement;
    fireEvent.focusIn(hit);
    const tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("日客流");
    expect(tip?.textContent).toContain("低档情景");
    expect(tip?.textContent).toContain("-¥2,000");
    expect(tip?.textContent).toContain("基准目标");
    expect(tip?.textContent).toContain("¥3,865");
    expect(tip?.textContent).toContain("高档情景");
    expect(tip?.textContent).toContain("¥9,000");
    expect(tip?.textContent).toContain("摆幅");
    expect(tip?.textContent).toContain("¥11,000");
  });

  it("支持回本周期双模式切换", () => {
    const { container } = render(<TornadoChart items={tornadoFixture} metric="payback_months" />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("回本周期（月）");
    const rows = container.querySelectorAll("[data-tornado-row]");
    expect(rows.length).toBe(1);
    expect(rows[0].getAttribute("data-tornado-row")).toBe("回本期因素");
    expect(container.textContent).toContain("基准目标：30 个月");
    expect(container.textContent).toContain("摆幅 16 个月");
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("空数据、缺失低高档与全零偏差边界优雅处理", () => {
    const { container: empty, unmount } = render(<TornadoChart items={[]} />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无数据");
    expect(empty.textContent).toContain("暂无敏感性龙卷风数据");
    unmount();

    const { container: missing } = render(
      <TornadoChart
        items={[
          {
            factor: "only_missing",
            factor_label: "缺失数据因素",
            target_metric: "monthly_net_profit",
            low_target: null,
            high_target: null,
            base_target: null,
          },
        ]}
      />,
    );
    expect(missing.textContent).toContain("暂无敏感性龙卷风数据");

    const { container: zero } = render(
      <TornadoChart
        items={[
          {
            factor: "flat",
            factor_label: "零偏差因素",
            target_metric: "monthly_net_profit",
            low_target: 1000,
            high_target: 1000,
            base_target: 1000,
            swing: 0,
          },
        ]}
      />,
    );
    expect(zero.innerHTML).not.toContain("NaN");
    expect(zero.textContent).toContain("摆幅 ¥0");
  });

  it("prefers-reduced-motion 下无生长动效", () => {
    const original = window.matchMedia;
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
    try {
      const { container } = render(<TornadoChart items={tornadoFixture} />);
      expect(screen.getByRole("img")).toHaveAttribute("data-motion", "reduced");
      expect(container.querySelectorAll("[data-chart-anim]").length).toBe(0);
    } finally {
      window.matchMedia = original;
    }
  });
});

describe("MonteCarloHistChart", () => {
  it("渲染稳态月净利分布直方图、P10/P50/P90 与 0 参考线", () => {
    const { container } = render(<MonteCarloHistChart monteCarlo={monteCarloFixture} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("稳态月净利分布");
    expect(img.getAttribute("aria-label")).toContain("P10 -¥1,200");
    expect(img.getAttribute("aria-label")).toContain("P50 ¥3,500");
    expect(img.getAttribute("aria-label")).toContain("P90 ¥8,200");
    expect(container.textContent).toContain("P10 -¥1,200");
    expect(container.textContent).toContain("P50 ¥3,500");
    expect(container.textContent).toContain("P90 ¥8,200");
    expect(container.querySelectorAll("[data-hist-bucket]").length).toBe(4);
    expect(container.querySelectorAll("[data-chart-zero-line]").length).toBe(1);
    expect(container.querySelectorAll("rect.chart-grow-y").length).toBe(4);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("支持 first_year_profit / payback 模式与阈值参考线", () => {
    const { container: firstYear } = render(
      <MonteCarloHistChart monteCarlo={monteCarloFixture} kind="first_year_profit" />,
    );
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("首年累计经营利润分布");
    expect(firstYear.textContent).toContain("P50 ¥12,000");
    expect(firstYear.querySelectorAll("[data-hist-bucket]").length).toBe(2);

    const { container: payback } = render(
      <MonteCarloHistChart monteCarlo={monteCarloFixture} kind="payback" />,
    );
    expect(screen.getAllByRole("img")[1].getAttribute("aria-label")).toContain("回本周期分布");
    expect(payback.textContent).toContain("阈值 24 个月");
    expect(payback.querySelectorAll("[data-chart-threshold]").length).toBe(1);
    expect(payback.textContent).toContain("P50 26 个月");
    expect(payback.innerHTML).not.toContain("NaN");
  });

  it("聚焦分箱展示占比与样本数中文 Tooltip", () => {
    const { container } = render(<MonteCarloHistChart monteCarlo={monteCarloFixture} />);
    const hit = container.querySelector('[data-hist-bucket="0"] .chart-hit') as SVGRectElement;
    fireEvent.focusIn(hit);
    const tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("12.0%");
    expect(tip?.textContent).toContain("120 次");
    expect(tip?.textContent).toContain("共 1,000 次模拟");
    expect(tip?.textContent).toContain("不是真实发生概率");
  });

  it("支持直接传分箱桶与 bin_edges/counts 结构", () => {
    const { container: buckets } = render(
      <MonteCarloHistChart
        kind="steady_profit"
        buckets={[
          { bin_start: -10, bin_end: 0, count: 20 },
          { bin_start: 0, bin_end: 10, count: 80 },
        ]}
      />,
    );
    expect(buckets.querySelectorAll("[data-hist-bucket]").length).toBe(2);
    expect(buckets.innerHTML).not.toContain("NaN");

    const { container: edges } = render(
      <MonteCarloHistChart
        kind="first_year_profit"
        buckets={{ bin_edges: [-1, 0, 1], counts: [10, 90] }}
      />,
    );
    expect(edges.querySelectorAll("[data-hist-bucket]").length).toBe(2);
    const hit = edges.querySelector('[data-hist-bucket="0"] .chart-hit') as SVGRectElement;
    fireEvent.focusIn(hit);
    expect(edges.querySelector(".chart-tip")?.textContent).toContain("10.0%");
  });

  it("空数据、全零与无分位数边界优雅处理", () => {
    const { container: empty } = render(<MonteCarloHistChart monteCarlo={null} />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无分布数据");
    expect(empty.textContent).toContain("暂无蒙特卡洛分布数据");

    const { container: zero } = render(
      <MonteCarloHistChart
        monteCarlo={{ n_trials: 0 }}
        buckets={[{ bin_start: 0, bin_end: 10, count: 0, ratio: 0 }]}
      />,
    );
    expect(zero.innerHTML).not.toContain("NaN");
    expect(zero.querySelectorAll("[data-hist-bucket]").length).toBe(1);
  });
});

describe("ParetoScatterChart", () => {
  it("渲染候选点散点、★ 帕累托前沿与门禁图例", () => {
    const { container } = render(<ParetoScatterChart ranking={rankingFixture} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("多候选点位帕累托散点图");
    expect(img.getAttribute("aria-label")).toContain("4 个候选点，2 个位于帕累托前沿");
    expect(container.querySelectorAll("[data-pareto-point]").length).toBe(4);
    expect(container.querySelectorAll('[data-pareto="true"]').length).toBe(2);
    expect(container.textContent).toContain("★");
    expect(container.textContent).toContain("条件式通过");
    expect(container.textContent).toContain("前置核实");
    expect(container.textContent).toContain("可谈判优化");
    expect(container.textContent).toContain("红线拦截");
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦候选点展示门禁、投入、月净利与帕累托 Tooltip", () => {
    const { container } = render(<ParetoScatterChart ranking={rankingFixture} />);
    const point = container.querySelector(
      '[data-pareto-point="cand_1"] .chart-point',
    ) as SVGCircleElement;
    fireEvent.focusIn(point);
    const tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("#1 春熙路社区店");
    expect(tip?.textContent).toContain("门禁：🟢 条件式通过");
    expect(tip?.textContent).toContain("初始投入");
    expect(tip?.textContent).toContain("¥214,500");
    expect(tip?.textContent).toContain("¥3,865");
    expect(tip?.textContent).toContain("18.0%");
    expect(tip?.textContent).toContain("82.5");
    expect(tip?.textContent).toContain("是 ★");
  });

  it("支持扁平候选数组、空数据与全零/负值边界", () => {
    const { container: flat, unmount: unmountFlat } = render(
      <ParetoScatterChart candidates={candidatesFixture} />,
    );
    expect(flat.querySelectorAll("[data-pareto-point]").length).toBe(4);
    unmountFlat();

    const { container: empty, unmount: unmountEmpty } = render(<ParetoScatterChart ranking={null} />);
    expect(empty.textContent).toContain("暂无候选点位筛选结果");
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无候选点位数据");
    unmountEmpty();

    const { container: zero } = render(
      <ParetoScatterChart
        candidates={[
          {
            candidate_id: "z1",
            label: "零值点",
            rank: 1,
            gate_status: "blue_verify_first",
            gate_label: "前置核实",
            score: 0,
            dimensions: {},
            initial_investment: 0,
            monthly_net_profit: 0,
          },
          {
            candidate_id: "z2",
            label: "负值点",
            rank: 2,
            gate_status: "red_blocked",
            gate_label: "红线拦截",
            score: 0,
            dimensions: {},
            initial_investment: 0,
            monthly_net_profit: -3000,
          },
        ]}
      />,
    );
    expect(zero.innerHTML).not.toContain("NaN");
    expect(zero.querySelectorAll("[data-pareto-point]").length).toBe(2);
  });
});

describe("RankingRadarChart", () => {
  it("渲染 TOP3 候选点四维雷达图与图例", () => {
    const { container } = render(<RankingRadarChart ranking={rankingFixture} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("TOP 3 候选点四维评分雷达图");
    expect(img.getAttribute("aria-label")).toContain("回本速度");
    expect(container.querySelectorAll("[data-radar-candidate]").length).toBe(3);
    expect(container.querySelectorAll("[data-radar-legend]").length).toBe(3);
    expect(container.textContent).toContain("回本速度");
    expect(container.textContent).toContain("下行安全");
    expect(container.textContent).toContain("位置契合");
    expect(container.textContent).toContain("资金效率");
    expect(container.textContent).toContain("#1 春熙路社区店");
    expect(container.textContent).not.toContain("建设路街边店");
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦顶点展示维度得分与综合分 Tooltip", () => {
    const { container } = render(<RankingRadarChart ranking={rankingFixture} />);
    const vertex = container.querySelector(
      '[data-radar-candidate]',
    ) as SVGPolygonElement;
    expect(vertex).toBeTruthy();
    // 第一个候选点的顶点按维度顺序渲染：第 1 个为回本速度
    const hit = container.querySelectorAll(".chart-point")[0] as SVGCircleElement;
    fireEvent.focusIn(hit);
    const tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("#1 春熙路社区店");
    expect(tip?.textContent).toContain("维度：回本速度");
    expect(tip?.textContent).toContain("回本速度得分");
    expect(tip?.textContent).toContain("82.5 / 100");
    expect(tip?.textContent).toContain("综合分");
    expect(tip?.textContent).toContain("82.5");
  });

  it("支持 topN、扁平候选数组、空数据与全零边界", () => {
    const { container: two, unmount: unmountTwo } = render(
      <RankingRadarChart candidates={candidatesFixture.slice(1)} topN={2} />,
    );
    expect(two.querySelectorAll("[data-radar-candidate]").length).toBe(2);
    unmountTwo();

    const { container: empty, unmount: unmountEmpty } = render(<RankingRadarChart ranking={null} />);
    expect(empty.textContent).toContain("暂无候选点位评分数据");
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无候选点位数据");
    unmountEmpty();

    const { container: zero } = render(
      <RankingRadarChart
        candidates={[
          {
            candidate_id: "z1",
            label: "全零候选",
            rank: 1,
            gate_status: "green_conditional",
            gate_label: "条件式通过",
            score: 0,
            dimensions: { payback_speed: 0, downside_safety: 0, location_fit: 0, capital_efficiency: 0 },
          },
        ]}
      />,
    );
    expect(zero.innerHTML).not.toContain("NaN");
    expect(zero.querySelectorAll("[data-radar-candidate]").length).toBe(1);
  });
});

describe("WaterfallChart", () => {
  it("渲染预测→六项偏差→实绩的 8 阶梯瀑布并标注差额", () => {
    const { container } = render(<WaterfallChart attribution={attributionFixture} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("投后实绩四维利润偏差归因瀑布图");
    expect(img.getAttribute("aria-label")).toContain("预测月净利 ¥3,865");
    expect(img.getAttribute("aria-label")).toContain("实绩月净利 ¥1,200");
    expect(img.getAttribute("aria-label")).toContain("差额 -¥2,665");
    expect(img.getAttribute("aria-label")).toContain("最大偏差项为客流/营业天数 -¥1,500");
    expect(container.querySelectorAll("[data-waterfall-step]").length).toBe(8);
    expect(container.textContent).toContain("-¥1,500");
    expect(container.textContent).toContain("-¥800");
    expect(container.textContent).toContain("-¥300");
    expect(container.textContent).toContain("+¥200");
    expect(container.textContent).toContain("+¥100");
    expect(container.textContent).toContain("-¥365");
    expect(container.textContent).toContain("口径闭合");
    expect(container.querySelectorAll("rect.chart-grow-y").length).toBe(8);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦偏差项展示偏差与累计 Tooltip", () => {
    const { container } = render(<WaterfallChart attribution={attributionFixture} />);
    const hit = container.querySelector(
      '[data-waterfall-step="delta_customers"] .chart-hit',
    ) as SVGRectElement;
    fireEvent.focusIn(hit);
    const tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("客流/营业天数");
    expect(tip?.textContent).toContain("偏差");
    expect(tip?.textContent).toContain("-¥1,500");
    expect(tip?.textContent).toContain("累计至");
    expect(tip?.textContent).toContain("¥2,365");
    fireEvent.blur(hit);
    const totalHit = container.querySelector(
      '[data-waterfall-step="predicted"] .chart-hit',
    ) as SVGRectElement;
    fireEvent.focusIn(totalHit);
    expect(container.querySelector(".chart-tip")?.textContent).toContain("预测基准");
  });

  it("支持 components 兜底字段与 predicted/actual 嵌套字段", () => {
    const { container } = render(
      <WaterfallChart
        attribution={{
          predicted: { monthly_net_profit: 5000 },
          actual: { monthly_net_profit: 4200 },
          components: {
            customers: -1000,
            aov: 400,
            variable_cost_rate: -200,
            fixed_cost: 0,
            revenue_structure: 0,
            consistency: 0,
          },
        }}
      />,
    );
    expect(container.querySelectorAll("[data-waterfall-step]").length).toBe(8);
    expect(container.textContent).toContain("-¥1,000");
    expect(container.textContent).toContain("+¥400");
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("空数据与全零边界优雅处理", () => {
    const { container: empty, unmount } = render(<WaterfallChart attribution={null} />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无数据");
    expect(empty.textContent).toContain("暂无可归因的实绩与预测数据");
    unmount();

    const { container: partial } = render(
      <WaterfallChart attribution={{ predicted_profit: 1000 }} />,
    );
    expect(partial.textContent).toContain("暂无可归因的实绩与预测数据");

    const { container: zero } = render(
      <WaterfallChart
        attribution={{
          predicted_profit: 0,
          actual_profit: 0,
          delta_customers: 0,
          delta_aov: 0,
          delta_variable_cost_rate: 0,
          delta_fixed_cost: 0,
          delta_revenue_structure: 0,
          delta_consistency: 0,
        }}
      />,
    );
    expect(zero.innerHTML).not.toContain("NaN");
    expect(zero.querySelectorAll("[data-waterfall-step]").length).toBe(8);
  });

  it("prefers-reduced-motion 下无生长动效", () => {
    const original = window.matchMedia;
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
    try {
      const { container } = render(<WaterfallChart attribution={attributionFixture} />);
      expect(screen.getByRole("img")).toHaveAttribute("data-motion", "reduced");
      expect(container.querySelectorAll("[data-chart-anim]").length).toBe(0);
    } finally {
      window.matchMedia = original;
    }
  });
});
