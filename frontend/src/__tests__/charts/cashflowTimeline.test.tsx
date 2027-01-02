import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CashflowTimelineChart } from "@/components/charts";
import type { CashflowTimelineResult } from "@/types/api";

const timelineFixture: CashflowTimelineResult = {
  total_initial_investment: 1000,
  seasonal_payback_month: 2.6,
  trough_month: 1,
  peak_operating_deficit: 0,
  monthly_series: [
    { month_index: 1, calendar_month: 1, net_cashflow: 300, cumulative_operating: 300, cumulative_cashflow: -700 },
    { month_index: 2, calendar_month: 2, net_cashflow: 400, cumulative_operating: 700, cumulative_cashflow: -300 },
    { month_index: 3, calendar_month: 3, net_cashflow: 500, cumulative_operating: 1200, cumulative_cashflow: 200 },
    { month_index: 4, calendar_month: 4, net_cashflow: 600, cumulative_operating: 1800, cumulative_cashflow: 800 },
  ],
};

describe("CashflowTimelineChart", () => {
  it("渲染淡旺季逐月累计现金流、回正点与谷底缺口标注", () => {
    const { container } = render(<CashflowTimelineChart timeline={timelineFixture} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("累计净现金流折线图");
    expect(img.getAttribute("aria-label")).toContain("第 2.6 月回正");
    expect(container.textContent).toContain("累计现金流 第 2.6 月回正");
    expect(container.textContent).toContain("24 个月阈值");
    expect(container.textContent).toContain("谷底 第 1 月 · 缺口 ¥700");
    expect(container.querySelectorAll("[data-chart-series]").length).toBe(2);
    expect(container.querySelectorAll("path.chart-draw").length).toBe(2);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦后展示中文 Tooltip，并可用方向键切换经营月", () => {
    const { container } = render(<CashflowTimelineChart timeline={timelineFixture} />);
    const overlay = container.querySelector('[data-chart-overlay="cashflow"]') as SVGRectElement;
    expect(overlay).toBeTruthy();
    fireEvent.focusIn(overlay);
    let tip = container.querySelector(".chart-tip");
    expect(tip).not.toBeNull();
    expect(tip?.textContent).toContain("第 1 经营月");
    expect(tip?.textContent).toContain("自然月 1 月");
    expect(tip?.textContent).toContain("-¥700");
    expect(tip?.textContent).toContain("当月净现金流");
    fireEvent.keyDown(overlay, { key: "ArrowRight" });
    tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("第 2 经营月");
    expect(tip?.textContent).toContain("-¥300");
    fireEvent.blur(overlay);
    expect(container.querySelector(".chart-tip")).toBeNull();
  });

  it("支持中性/乐观逐月情景与爬坡系数，两条线分别标注回正月", () => {
    const { container } = render(
      <CashflowTimelineChart
        initialInvestment={100000}
        months={12}
        thresholdMonth={6}
        ramp={[0.5, 1]}
        scenarios={{
          neutral: { monthly_net_profit: 10000 },
          optimistic: { monthly_net_profit: 20000 },
        }}
      />,
    );
    expect(container.querySelectorAll("[data-chart-series]").length).toBe(2);
    expect(container.textContent).toContain("中性");
    expect(container.textContent).toContain("乐观");
    expect(container.textContent).toContain("6 个月阈值");
    // 中性：首月 5000、次月 10000，之后 10000/月 → 第 10 月 -5000、第 11 月 +5000 → 第 10.5 月回正
    expect(container.textContent).toContain("中性 第 10.5 月回正");
    // 乐观：首月 10000、次月 20000，之后 20000/月 → 第 5 月 -10000、第 6 月 +10000 → 第 5.5 月回正
    expect(container.textContent).toContain("乐观 第 5.5 月回正");
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("支持自定义累计序列与逐月序列扁平均值数组", () => {
    const { container } = render(
      <CashflowTimelineChart
        thresholdMonth={null}
        series={[
          { label: "累计序列", values: [-1000, -400, 0, 900] },
          { label: "逐月序列", monthly: [200, 300, 400], tone: "secondary" },
        ]}
        initialInvestment={500}
      />,
    );
    expect(container.querySelectorAll("[data-chart-series]").length).toBe(2);
    expect(container.textContent).toContain("累计序列 第 3 月回正");
    expect(container.textContent).not.toContain("24 个月阈值");
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("空数据优雅降级并保留 role=img 中文 aria-label", () => {
    const { container } = render(<CashflowTimelineChart timeline={null} series={[]} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("暂无数据");
    expect(container.textContent).toContain("暂无现金流时间轴数据");
  });

  it("全零与负值边界不产生 NaN，不误判回正", () => {
    const { container: zero } = render(
      <CashflowTimelineChart
        initialInvestment={0}
        months={6}
        thresholdMonth={null}
        scenarios={{ neutral: 0 }}
      />,
    );
    expect(zero.innerHTML).not.toContain("NaN");
    expect(screen.getAllByRole("img").length).toBeGreaterThan(0);

    const { container: negative } = render(
      <CashflowTimelineChart
        initialInvestment={1000}
        months={6}
        thresholdMonth={null}
        scenarios={{ neutral: -200 }}
      />,
    );
    expect(negative.innerHTML).not.toContain("NaN");
    expect(
      screen.getAllByRole("img").some((el) => (el.getAttribute("aria-label") || "").includes("未回本")),
    ).toBe(true);
  });

  it("prefers-reduced-motion 下直接呈现终态且无绘制动效", () => {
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
      const { container } = render(<CashflowTimelineChart timeline={timelineFixture} />);
      const figure = screen.getByRole("img");
      expect(figure).toHaveAttribute("data-motion", "reduced");
      expect(container.querySelectorAll("[data-chart-anim]").length).toBe(0);
      expect(container.querySelectorAll(".chart-draw").length).toBe(0);
    } finally {
      window.matchMedia = original;
    }
  });
});
