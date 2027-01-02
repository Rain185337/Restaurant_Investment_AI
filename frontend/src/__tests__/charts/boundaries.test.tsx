import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import * as Charts from "@/components/charts";
import {
  CashflowTimelineChart,
  DailyTrafficChart,
  DistributionBarChart,
  HourlyTrafficChart,
  MonteCarloHistChart,
  ParetoScatterChart,
  RankingRadarChart,
  ScenarioBarChart,
  TgiChart,
  TornadoChart,
  WaterfallChart,
} from "@/components/charts";

const CHINESE = /[\u4e00-\u9fff]/;

function renderAll(children: React.ReactNode) {
  return render(<div>{children}</div>);
}

describe("charts 套件统一出口与公共契约", () => {
  it("从 index.ts 统一导出 11 个图表组件", () => {
    const names = [
      "CashflowTimelineChart",
      "ScenarioBarChart",
      "HourlyTrafficChart",
      "DailyTrafficChart",
      "DistributionBarChart",
      "TgiChart",
      "TornadoChart",
      "MonteCarloHistChart",
      "ParetoScatterChart",
      "RankingRadarChart",
      "WaterfallChart",
    ] as const;
    for (const name of names) {
      expect(typeof Charts[name]).toBe("function");
    }
  });

  it("全部 11 个图表空数据时均输出 role=img + 中文 aria-label 与优雅空态", () => {
    const { container } = renderAll(
      <>
        <CashflowTimelineChart timeline={null} series={[]} />
        <ScenarioBarChart scenarios={{}} />
        <HourlyTrafficChart data={null} />
        <DailyTrafficChart data={null} />
        <DistributionBarChart data={[]} />
        <TgiChart data={[]} />
        <TornadoChart items={[]} />
        <MonteCarloHistChart monteCarlo={null} />
        <ParetoScatterChart ranking={null} />
        <RankingRadarChart ranking={null} />
        <WaterfallChart attribution={null} />
      </>,
    );
    const figures = screen.getAllByRole("img");
    expect(figures.length).toBe(11);
    for (const figure of figures) {
      const label = figure.getAttribute("aria-label") || "";
      expect(label.length).toBeGreaterThan(4);
      expect(CHINESE.test(label)).toBe(true);
      expect(label).toContain("暂无");
      expect(figure.getAttribute("data-motion")).toBe("full");
    }
    expect(container.querySelectorAll(".chart-empty").length).toBe(11);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("全部 11 个图表在全零与负值边界下不崩溃、不产生 NaN", () => {
    const { container } = renderAll(
      <>
        <CashflowTimelineChart
          initialInvestment={0}
          months={4}
          thresholdMonth={null}
          scenarios={{ neutral: 0 }}
        />
        <ScenarioBarChart items={[["悲观", -100], ["中性", 0]]} />
        <HourlyTrafficChart data={[{ hour: 0, value: 0 }, { hour: 1, value: 0 }]} />
        <DailyTrafficChart data={{ workday: 0, weekend: 0, holiday: 0 }} />
        <DistributionBarChart data={[{ name: "A", value: 0 }, { name: "B", value: -0.5 }]} />
        <TgiChart data={[{ name: "A", value: 0 }, { name: "B", value: 0 }]} />
        <TornadoChart
          items={[
            {
              factor: "rent",
              factor_label: "租金",
              target_metric: "monthly_net_profit",
              low_target: 0,
              high_target: 0,
              base_target: 0,
              swing: 0,
            },
          ]}
        />
        <MonteCarloHistChart
          monteCarlo={{ n_trials: 0 }}
          buckets={[
            { bin_start: -1, bin_end: 0, count: 0, ratio: 0 },
            { bin_start: 0, bin_end: 1, count: 0, ratio: 0 },
          ]}
        />
        <ParetoScatterChart
          candidates={[
            {
              candidate_id: "z1",
              label: "零点",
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
              label: "负点",
              rank: 2,
              gate_status: "red_blocked",
              gate_label: "红线拦截",
              score: 0,
              dimensions: {},
              initial_investment: 0,
              monthly_net_profit: -2000,
            },
          ]}
        />
        <RankingRadarChart
          candidates={[
            {
              candidate_id: "z1",
              label: "零分候选",
              rank: 1,
              gate_status: "green_conditional",
              gate_label: "条件式通过",
              score: 0,
              dimensions: {},
            },
          ]}
        />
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
        />
      </>,
    );
    expect(screen.getAllByRole("img").length).toBe(11);
    expect(container.innerHTML).not.toContain("NaN");
    expect(container.innerHTML).not.toContain("Infinity");
  });

  it("prefers-reduced-motion: reduce 下全部图表无动画类并直接呈现终态", () => {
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
      const { container } = renderAll(
        <>
          <CashflowTimelineChart
            timeline={{
              total_initial_investment: 1000,
              seasonal_payback_month: 2.6,
              monthly_series: [
                { month_index: 1, net_cashflow: 300, cumulative_operating: 300, cumulative_cashflow: -700 },
                { month_index: 2, net_cashflow: 400, cumulative_operating: 700, cumulative_cashflow: -300 },
                { month_index: 3, net_cashflow: 500, cumulative_operating: 1200, cumulative_cashflow: 200 },
              ],
            }}
          />
          <ScenarioBarChart items={[["悲观", -1000], ["中性", 2000], ["乐观", 4000]]} />
          <HourlyTrafficChart data={[{ hour: 9, value: 40 }, { hour: 18, value: 120 }]} />
          <DailyTrafficChart data={{ workday: 80, weekend: 110 }} />
          <DistributionBarChart data={[{ name: "男", value: 0.54 }, { name: "女", value: 0.46 }]} />
          <TgiChart data={[{ name: "指标A", value: 112 }, { name: "指标B", value: 88 }]} />
          <TornadoChart
            items={[
              {
                factor: "rent",
                factor_label: "月租金",
                target_metric: "monthly_net_profit",
                low_target: 5000,
                high_target: 1000,
                base_target: 3000,
                swing: 4000,
              },
            ]}
          />
          <MonteCarloHistChart
            monteCarlo={{
              n_trials: 100,
              profit_p10: -1000,
              profit_p50: 2000,
              profit_p90: 6000,
              histograms: {
                steady_profit: [
                  { bin_start: -2000, bin_end: 0, count: 30, ratio: 0.3 },
                  { bin_start: 0, bin_end: 2000, count: 70, ratio: 0.7 },
                ],
              },
            }}
          />
          <ParetoScatterChart
            ranking={{
              candidates: [
                {
                  candidate_id: "c1",
                  label: "候选一",
                  rank: 1,
                  gate_status: "green_conditional",
                  gate_label: "条件式通过",
                  score: 80,
                  dimensions: {},
                  initial_investment: 200000,
                  monthly_net_profit: 4000,
                  is_pareto_optimal: true,
                },
                {
                  candidate_id: "c2",
                  label: "候选二",
                  rank: 2,
                  gate_status: "amber_negotiate",
                  gate_label: "可谈判优化",
                  score: 60,
                  dimensions: {},
                  initial_investment: 180000,
                  monthly_net_profit: -500,
                },
              ],
            }}
          />
          <RankingRadarChart
            ranking={{
              candidates: [
                {
                  candidate_id: "c1",
                  label: "候选一",
                  rank: 1,
                  gate_status: "green_conditional",
                  gate_label: "条件式通过",
                  score: 80,
                  dimensions: {
                    payback_speed: 80,
                    downside_safety: 70,
                    location_fit: 90,
                    capital_efficiency: 75,
                  },
                },
              ],
            }}
          />
          <WaterfallChart
            attribution={{
              predicted_profit: 3000,
              actual_profit: 2000,
              delta_customers: -800,
              delta_aov: -300,
              delta_variable_cost_rate: 100,
              delta_fixed_cost: 0,
              delta_revenue_structure: 0,
              delta_consistency: 0,
            }}
          />
        </>,
      );

      const figures = screen.getAllByRole("img");
      expect(figures.length).toBe(11);
      for (const figure of figures) {
        expect(figure.getAttribute("data-motion")).toBe("reduced");
      }
      expect(container.querySelectorAll(".chart-svg").length).toBe(11);
      expect(container.querySelectorAll("[data-chart-anim]").length).toBe(0);
      expect(container.querySelectorAll(".chart-draw, .chart-grow-x, .chart-grow-y, .chart-fade").length).toBe(0);
    } finally {
      window.matchMedia = original;
    }
  });
});
