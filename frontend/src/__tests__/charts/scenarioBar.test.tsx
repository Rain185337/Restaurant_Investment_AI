import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ScenarioBarChart } from "@/components/charts";
import type { ScenarioResult } from "@/types/api";

const scenariosFixture: Record<string, ScenarioResult> = {
  optimistic: {
    name: "optimistic",
    label: "乐观",
    daily_customers: 120,
    monthly_revenue: 48000,
    monthly_net_profit: 10200,
    payback_months: 21,
  },
  neutral: {
    name: "neutral",
    label: "中性",
    daily_customers: 100,
    monthly_revenue: 40000,
    monthly_net_profit: 3865,
    payback_months: 55.5,
  },
  pessimistic: {
    name: "pessimistic",
    label: "悲观",
    daily_customers: 75,
    monthly_revenue: 30000,
    monthly_net_profit: -10851,
    payback_months: null,
  },
};

describe("ScenarioBarChart", () => {
  it("按悲观→中性→乐观渲染双向零轴条形并透出金额与回本", () => {
    const { container } = render(<ScenarioBarChart scenarios={scenariosFixture} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("三情景月净利双向条形图");
    const rows = container.querySelectorAll("[data-scenario-row]");
    expect(Array.from(rows).map((row) => row.getAttribute("data-scenario-row"))).toEqual([
      "悲观",
      "中性",
      "乐观",
    ]);
    expect(container.textContent).toContain("-¥10,851");
    expect(container.textContent).toContain("¥3,865");
    expect(container.textContent).toContain("¥10,200");
    expect(container.textContent).toContain("静态回本 不可回本");
    expect(container.textContent).toContain("静态回本 55.5 个月");
    // 负向条为红色语义，正向条为黑色主干
    const bars = container.querySelectorAll("rect.chart-grow-x");
    expect(bars.length).toBe(3);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦/悬浮行展示中文 Tooltip（含月净利、回本与客流）", () => {
    const { container } = render(<ScenarioBarChart scenarios={scenariosFixture} />);
    const hit = container.querySelector(
      '[data-scenario-row="悲观"] .chart-hit',
    ) as SVGRectElement;
    fireEvent.focusIn(hit);
    const tip = container.querySelector(".chart-tip");
    expect(tip).not.toBeNull();
    expect(tip?.textContent).toContain("悲观");
    expect(tip?.textContent).toContain("月净利");
    expect(tip?.textContent).toContain("-¥10,851");
    expect(tip?.textContent).toContain("不可回本");
    expect(tip?.textContent).toContain("75.0 人/日");
    fireEvent.blur(hit);
    expect(container.querySelector(".chart-tip")).toBeNull();
  });

  it("鼠标悬停同样展示中文 Tooltip（悬停后移出隐藏）", () => {
    const { container } = render(<ScenarioBarChart scenarios={scenariosFixture} />);
    const hit = container.querySelector(
      '[data-scenario-row="中性"] .chart-hit',
    ) as SVGRectElement;
    fireEvent.mouseEnter(hit);
    const tip = container.querySelector(".chart-tip");
    expect(tip).not.toBeNull();
    expect(tip?.textContent).toContain("中性");
    expect(tip?.textContent).toContain("¥3,865");
    expect(tip?.textContent).toContain("55.5 个月");
    fireEvent.mouseLeave(hit);
    expect(container.querySelector(".chart-tip")).toBeNull();
  });

  it("支持扁平均值数组 items（元组）输入", () => {
    const { container } = render(
      <ScenarioBarChart
        items={[
          ["悲观", -5000],
          ["中性", 3000],
        ]}
      />,
    );
    const rows = container.querySelectorAll("[data-scenario-row]");
    expect(rows.length).toBe(2);
    expect(container.textContent).toContain("悲观");
    expect(container.textContent).toContain("-¥5,000");
    expect(container.textContent).toContain("¥3,000");
  });

  it("空数据优雅占位", () => {
    const { container } = render(<ScenarioBarChart scenarios={{}} />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("暂无数据");
    expect(container.textContent).toContain("暂无情景测算数据");
  });

  it("全零与全负值边界不产生 NaN", () => {
    const { container: zero } = render(<ScenarioBarChart items={[["中性", 0]]} />);
    expect(zero.innerHTML).not.toContain("NaN");
    expect(zero.textContent).toContain("¥0");

    const { container: negative } = render(
      <ScenarioBarChart items={[["悲观", -3000], ["中性", -1200]]} />,
    );
    expect(negative.innerHTML).not.toContain("NaN");
    expect(negative.textContent).toContain("-¥1,200");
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
      const { container } = render(<ScenarioBarChart scenarios={scenariosFixture} />);
      expect(screen.getByRole("img")).toHaveAttribute("data-motion", "reduced");
      expect(container.querySelectorAll("[data-chart-anim]").length).toBe(0);
      expect(container.querySelectorAll(".chart-grow-x").length).toBe(0);
    } finally {
      window.matchMedia = original;
    }
  });
});
