import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  DailyTrafficChart,
  DistributionBarChart,
  HourlyTrafficChart,
  TgiChart,
} from "@/components/charts";
import type { SiteSnapshot } from "@/types/api";

describe("HourlyTrafficChart", () => {
  it("渲染 24 小时客流指数折线并标注峰值", () => {
    const { container } = render(
      <HourlyTrafficChart
        data={[
          { hour: 9, value: 40 },
          { hour: 12, value: 80 },
          { hour: 18, value: 120 },
          { hour: 21, value: 60 },
        ]}
      />,
    );
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("24 小时月均客流指数折线图");
    expect(img.getAttribute("aria-label")).toContain("峰值出现在 18 时（指数 120）");
    expect(container.textContent).toContain("峰值 18 时 · 指数 120");
    expect(container.querySelectorAll("path.chart-draw").length).toBe(1);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦后展示逐时 Tooltip，可用方向键切换小时", () => {
    const { container } = render(
      <HourlyTrafficChart
        data={[
          { hour: 9, value: 40 },
          { hour: 12, value: 80 },
        ]}
      />,
    );
    const overlay = container.querySelector('[data-chart-overlay="hourly"]') as SVGRectElement;
    fireEvent.focusIn(overlay);
    let tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("9 时");
    expect(tip?.textContent).toContain("月均客流指数");
    expect(tip?.textContent).toContain("指数为相对指数，不是人数");
    fireEvent.keyDown(overlay, { key: "ArrowRight" });
    tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("12 时");
    expect(tip?.textContent).toContain("80");
  });

  it("支持从 SiteSnapshot.hourly_traffic 字典读取", () => {
    const snapshot: Partial<SiteSnapshot> = {
      site: { id: "s1" },
      hourly_traffic: { "8": 20, "12": 90, "19": 130 },
    };
    const { container } = render(<HourlyTrafficChart snapshot={snapshot as SiteSnapshot} />);
    expect(container.textContent).toContain("峰值 19 时 · 指数 130");
    expect(container.querySelectorAll("circle").length).toBeGreaterThanOrEqual(3);
  });

  it("支持扁平均数组 number[] 输入", () => {
    const { container } = render(
      <HourlyTrafficChart data={[10, 20, 30, 25, 15]} />,
    );
    expect(container.innerHTML).not.toContain("NaN");
    expect(container.textContent).toContain("峰值 2 时 · 指数 30");
  });

  it("空数据与全零边界优雅处理", () => {
    const { container: empty, unmount } = render(<HourlyTrafficChart data={null} />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无数据");
    expect(empty.textContent).toContain("暂无小时客流数据");
    unmount();
    const { container: zero } = render(
      <HourlyTrafficChart
        data={[
          { hour: 0, value: 0 },
          { hour: 23, value: 0 },
        ]}
      />,
    );
    expect(zero.innerHTML).not.toContain("NaN");
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("共 2 个小时点");
  });
});

describe("DailyTrafficChart", () => {
  it("渲染工作日/周末/节假日柱状对比并过滤空值", () => {
    const { container } = render(
      <DailyTrafficChart
        data={[
          { day_type: "workday", label: "工作日", value: 100 },
          { day_type: "weekend", label: "周末", value: 130 },
          { day_type: "holiday", label: "节假日", value: null as unknown as number },
        ]}
      />,
    );
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("日型客流指数柱状图");
    expect(container.querySelectorAll("[data-day-type]").length).toBe(2);
    expect(container.textContent).toContain("工作日");
    expect(container.textContent).toContain("周末");
    expect(container.textContent).not.toContain("节假日");
    expect(container.querySelectorAll("rect.chart-grow-y").length).toBe(2);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦柱子展示 Tooltip", () => {
    const { container } = render(
      <DailyTrafficChart data={{ workday: 80, weekend: 95, holiday: 120 }} />,
    );
    const hit = container.querySelector('[data-day-type="weekend"] .chart-hit') as SVGRectElement;
    fireEvent.focusIn(hit);
    const tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("周末");
    expect(tip?.textContent).toContain("月均天级客流指数");
    expect(tip?.textContent).toContain("95");
    expect(tip?.textContent).toContain("不是人数");
  });

  it("支持 SiteSnapshot.daily_traffic 与 number[] 扁平均值", () => {
    const snapshot: Partial<SiteSnapshot> = {
      site: { id: "s1" },
      daily_traffic: { workday: 88, holiday: 140 },
    };
    const { container } = render(<DailyTrafficChart snapshot={snapshot as SiteSnapshot} />);
    expect(container.textContent).toContain("工作日");
    expect(container.textContent).toContain("节假日");
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("空数据与全零边界优雅处理", () => {
    const { container: empty, unmount } = render(<DailyTrafficChart data={null} />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无数据");
    expect(empty.textContent).toContain("暂无日型客流数据");
    unmount();
    const { container: zero } = render(<DailyTrafficChart data={[0, 0, 0]} />);
    expect(zero.innerHTML).not.toContain("NaN");
    expect(zero.textContent).toContain("工作日");
  });
});

describe("DistributionBarChart", () => {
  it("自动识别 0–1 比例并展示占比与横向占比条", () => {
    const { container } = render(
      <DistributionBarChart
        title="年龄分布"
        data={[
          { name: "18-24", value: 0.32 },
          { name: "25-34", value: 0.48 },
          { name: "35-44", value: 0.2 },
        ]}
      />,
    );
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("年龄分布：横向占比条图");
    expect(container.textContent).toContain("32.0%");
    expect(container.textContent).toContain("48.0%");
    expect(container.querySelectorAll("rect.chart-grow-x").length).toBe(3);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦条目展示占比 Tooltip 与口径说明", () => {
    const { container } = render(
      <DistributionBarChart
        data={[
          { name: "男", value: 0.54 },
          { name: "女", value: 0.46 },
        ]}
      />,
    );
    const hit = container.querySelector('[data-distribution-row="男"] .chart-hit') as SVGRectElement;
    fireEvent.focusIn(hit);
    const tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("男");
    expect(tip?.textContent).toContain("占比");
    expect(tip?.textContent).toContain("54.0%");
    expect(tip?.textContent).toContain("0–1 比例换算为百分比");
  });

  it("支持 tuple / Record 扁平均值数组与 percent=false 自定义单位", () => {
    const { container: tuple } = render(
      <DistributionBarChart
        items={[
          ["男", 0.54],
          ["女", 0.46],
        ]}
      />,
    );
    expect(tuple.textContent).toContain("54.0%");
    const { container: record } = render(
      <DistributionBarChart data={{ 奶茶: 0.35, 咖啡: 0.25 }} />,
    );
    expect(record.textContent).toContain("奶茶");
    expect(record.textContent).toContain("35.0%");
    const { container: indexMode } = render(
      <DistributionBarChart
        data={[{ name: "客流指数", value: 128.4 }]}
        percent={false}
        unit="指数"
      />,
    );
    expect(indexMode.textContent).toContain("128.4 指数");
    expect(indexMode.innerHTML).not.toContain("NaN");
  });

  it("空数据、全零与负值边界优雅处理", () => {
    const { container: empty, unmount } = render(<DistributionBarChart data={[]} />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无数据");
    expect(empty.textContent).toContain("暂无分布数据");
    unmount();
    const { container: zero } = render(<DistributionBarChart data={[{ name: "A", value: 0 }]} />);
    expect(zero.textContent).toContain("0.0%");
    expect(zero.innerHTML).not.toContain("NaN");
    const { container: negative } = render(
      <DistributionBarChart data={[{ name: "负值", value: -0.2 }]} />,
    );
    expect(negative.textContent).toContain("-20.0%");
    expect(negative.innerHTML).not.toContain("NaN");
  });
});

describe("TgiChart", () => {
  it("自动将 1.0 基准数据换算为 100 口径并绘制双向偏离条", () => {
    const { container } = render(
      <TgiChart
        data={[
          { name: "25-34 岁", value: 1.12 },
          { name: "男性", value: 0.86 },
          { name: "女性", value: 1.0 },
        ]}
      />,
    );
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toContain("TGI 目标群体指数双向偏离条形图（基准 100）");
    expect(container.textContent).toContain("基准 100");
    expect(container.textContent).toContain("112.0");
    expect(container.textContent).toContain("86.0");
    expect(container.querySelectorAll("rect.chart-grow-x").length).toBe(2);
    expect(container.innerHTML).not.toContain("NaN");
  });

  it("聚焦条目展示 TGI 与相对基准偏离", () => {
    const { container } = render(
      <TgiChart
        data={[
          { name: "25-34 岁", value: 1.12 },
          { name: "男性", value: 0.86 },
        ]}
      />,
    );
    const hit = container.querySelector('[data-tgi-row="25-34 岁"] .chart-hit') as SVGRectElement;
    fireEvent.focusIn(hit);
    let tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("25-34 岁");
    expect(tip?.textContent).toContain("TGI");
    expect(tip?.textContent).toContain("112.0");
    expect(tip?.textContent).toContain("+12.0");
    expect(tip?.textContent).toContain("TGI 不是百分比");
    fireEvent.blur(hit);
    const hitLow = container.querySelector('[data-tgi-row="男性"] .chart-hit') as SVGRectElement;
    fireEvent.focusIn(hitLow);
    tip = container.querySelector(".chart-tip");
    expect(tip?.textContent).toContain("-14.0");
  });

  it("支持 100 基准数据、Record 与 tuple 输入", () => {
    const { container } = render(<TgiChart items={[["指标A", 120], ["指标B", 90]]} />);
    expect(container.textContent).toContain("120.0");
    expect(container.textContent).toContain("90.0");
    const { container: record } = render(<TgiChart data={{ 指标C: 105 }} />);
    expect(record.textContent).toContain("105.0");
  });

  it("空数据与全基准边界优雅处理", () => {
    const { container: empty, unmount } = render(<TgiChart data={[]} />);
    expect(screen.getByRole("img").getAttribute("aria-label")).toContain("暂无数据");
    expect(empty.textContent).toContain("暂无 TGI 数据");
    unmount();
    const { container: flat } = render(
      <TgiChart
        data={[
          { name: "A", value: 1 },
          { name: "B", value: 1 },
        ]}
      />,
    );
    expect(flat.textContent).toContain("100.0");
    expect(flat.innerHTML).not.toContain("NaN");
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
      const { container } = render(<TgiChart data={[{ name: "A", value: 1.2 }]} />);
      expect(screen.getByRole("img")).toHaveAttribute("data-motion", "reduced");
      expect(container.querySelectorAll("[data-chart-anim]").length).toBe(0);
    } finally {
      window.matchMedia = original;
    }
  });
});
