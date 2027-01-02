import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import Chip from "@/components/ui/Chip";
import Collapsible from "@/components/ui/Collapsible";
import DataTable from "@/components/ui/DataTable";
import EmptyState from "@/components/ui/EmptyState";
import GlowBackdrop from "@/components/ui/GlowBackdrop";
import MetricCard from "@/components/ui/MetricCard";
import PillButton from "@/components/ui/PillButton";
import ProgressRing from "@/components/ui/ProgressRing";
import RotatorPill from "@/components/ui/RotatorPill";
import Tag from "@/components/ui/Tag";
import Tabs from "@/components/ui/Tabs";
import ToastProvider, { useToast } from "@/components/ui/ToastProvider";
import { mockReducedMotion } from "./helpers";

afterEach(() => {
  vi.useRealTimers();
});

describe("PillButton / Chip / Tag", () => {
  it("PillButton 提供黑药丸主操作、白底次操作、sm 尺寸与 loading spinner", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    const { rerender } = render(<PillButton onClick={onClick}>生成方案</PillButton>);
    const button = screen.getByRole("button", { name: "生成方案" });
    expect(button).toHaveClass("pill", "primary");
    expect(button).toHaveAttribute("type", "button");
    await user.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);

    rerender(
      <PillButton variant="secondary" size="sm" onClick={onClick}>
        重新测算
      </PillButton>,
    );
    const secondary = screen.getByRole("button", { name: "重新测算" });
    expect(secondary).toHaveClass("pill", "sm");
    expect(secondary).not.toHaveClass("primary");

    rerender(
      <PillButton loading onClick={onClick}>
        测算中
      </PillButton>,
    );
    const loading = screen.getByRole("button", { name: "测算中" });
    expect(loading).toBeDisabled();
    expect(loading).toHaveAttribute("aria-busy", "true");
    expect(loading.querySelector(".spinner")).not.toBeNull();
  });

  it("PillButton 键盘 Enter 可触发（原生按钮语义）", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(<PillButton onClick={onClick}>发送</PillButton>);
    await user.tab();
    expect(screen.getByRole("button", { name: "发送" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("Chip 用 aria-pressed 表达选中态", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(
      <Chip active onClick={onClick}>
        商场店
      </Chip>,
    );
    const chip = screen.getByRole("button", { name: "商场店" });
    expect(chip).toHaveClass("chip", "active");
    expect(chip).toHaveAttribute("aria-pressed", "true");
    await user.click(chip);
    expect(onClick).toHaveBeenCalled();
  });

  it("Chip 未传 active 时不输出 aria-pressed（普通快捷回复芯片）", () => {
    render(<Chip>成都春熙路 · 40㎡ 奶茶</Chip>);
    const chip = screen.getByRole("button", { name: "成都春熙路 · 40㎡ 奶茶" });
    expect(chip).toHaveClass("chip");
    expect(chip).not.toHaveAttribute("aria-pressed");
  });

  it("Tag 语义色档位 + 可选圆点", () => {
    const { rerender } = render(<Tag tone="warn">AI 推断</Tag>);
    expect(screen.getByText("AI 推断")).toHaveClass("tag", "warn");
    rerender(
      <Tag tone="bad" dot>
        高
      </Tag>,
    );
    const tag = screen.getByText("高");
    expect(tag).toHaveClass("tag", "bad");
    expect(tag.querySelector(".dot")).not.toBeNull();
  });
});

describe("Card / Collapsible / EmptyState", () => {
  it("Card 渲染标题、提示、右侧操作槽与内容区", () => {
    render(
      <Card heading="成本明细" hint="固定月成本" actions={<button type="button">复制</button>}>
        <p>内容</p>
      </Card>,
    );
    expect(screen.getByRole("heading", { level: 3, name: "成本明细" })).toBeInTheDocument();
    expect(screen.getByText("固定月成本")).toHaveClass("hint");
    expect(screen.getByRole("button", { name: "复制" })).toBeInTheDocument();
    expect(screen.getByText("内容").parentElement).toHaveClass("card-body");
  });

  it("Card 可按 headingLevel 提升标题层级，bodyPadding=false 时不套内容区", () => {
    render(
      <Card heading="三情景" headingLevel="h2" bodyPadding={false}>
        <p>内容</p>
      </Card>,
    );
    expect(screen.getByRole("heading", { level: 2, name: "三情景" })).toBeInTheDocument();
    expect(document.querySelector(".card-body")).toBeNull();
  });

  it("Collapsible 默认收起且内容 inert，点击/键盘均可展开", async () => {
    const user = userEvent.setup();
    const onOpenChange = vi.fn();
    render(
      <Collapsible heading="高级参数" hint="默认关闭" badge="3 项" badgeTone="warn" onOpenChange={onOpenChange}>
        <p>抽屉内容</p>
      </Collapsible>,
    );
    const toggle = screen.getByRole("button", { name: /高级参数/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("3 项")).toHaveClass("tag", "warn");
    const panel = document.getElementById(toggle.getAttribute("aria-controls") || "");
    expect(panel).not.toBeNull();
    expect(panel).toHaveAttribute("data-open", "false");
    expect(document.querySelector(".collapsible-body")).toHaveAttribute("inert");

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(panel).toHaveAttribute("data-open", "true");
    expect(document.querySelector(".collapsible-body")).not.toHaveAttribute("inert");
    expect(onOpenChange).toHaveBeenLastCalledWith(true);

    // 键盘 Enter 收起
    toggle.focus();
    await user.keyboard("{Enter}");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
  });

  it("Collapsible 支持受控 open/defaultOpen", async () => {
    const user = userEvent.setup();
    render(
      <Collapsible heading="数据来源" defaultOpen>
        <p>来源表</p>
      </Collapsible>,
    );
    const toggle = screen.getByRole("button", { name: /数据来源/ });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  it("EmptyState 给出标题、说明与下一步操作", () => {
    render(
      <EmptyState
        title="还没有测算结果"
        description="先去对话开户补齐关键信息"
        marker="01"
        actions={<button type="button">前往对话开户</button>}
      />,
    );
    expect(screen.getByRole("heading", { level: 3, name: "还没有测算结果" })).toBeInTheDocument();
    expect(screen.getByText("先去对话开户补齐关键信息")).toBeInTheDocument();
    expect(screen.getByText("01")).toHaveClass("empty-state-marker");
    expect(screen.getByRole("button", { name: "前往对话开户" })).toBeInTheDocument();
  });
});

describe("MetricCard", () => {
  it("reduced-motion 下直接展示终值与单位、语义色", () => {
    const restore = mockReducedMotion(true);
    try {
      render(
        <MetricCard
          label="初始投入"
          value={214500}
          prefix="¥"
          tone="warn"
          detail="预算 ¥300,000 · 余 28.5%"
        />,
      );
      const value = document.querySelector(".kpi .v");
      expect(value).toHaveTextContent("¥214,500");
      expect(document.querySelector(".kpi")).toHaveClass("warn");
      expect(screen.getByText("初始投入")).toHaveClass("l");
      expect(screen.getByText("预算 ¥300,000 · 余 28.5%")).toHaveClass("d");
    } finally {
      restore();
    }
  });

  it("支持小数位 + 单位小字，也支持直接展示文本（如不可回本）", () => {
    const restore = mockReducedMotion(true);
    try {
      const { rerender } = render(
        <MetricCard label="静态回本" value={55.5} decimals={1} unit="个月" />,
      );
      const value = document.querySelector(".kpi .v");
      expect(value).toHaveTextContent("55.5个月");
      expect(value?.querySelector("small")).toHaveTextContent("个月");

      rerender(<MetricCard label="静态回本" value={null} text="不可回本" />);
      expect(document.querySelector(".kpi .v")).toHaveTextContent("不可回本");
    } finally {
      restore();
    }
  });

  it("countUp=false 时不做动画，直接显示终值", () => {
    render(<MetricCard label="保本日客流" value={86} unit="人/日" countUp={false} />);
    expect(document.querySelector(".kpi .v")).toHaveTextContent("86人/日");
  });
});

describe("ProgressRing", () => {
  it("以 progressbar 语义暴露完成度，满格时偏移归零", () => {
    const { rerender } = render(<ProgressRing value={10} total={10} label="关键信息完成度" />);
    const ring = screen.getByRole("progressbar", { name: "关键信息完成度" });
    expect(ring).toHaveAttribute("aria-valuemin", "0");
    expect(ring).toHaveAttribute("aria-valuemax", "10");
    expect(ring).toHaveAttribute("aria-valuenow", "10");
    expect(ring).toHaveAttribute("aria-valuetext", "10/10");
    expect(ring.textContent).toContain("10/10");
    const fg = ring.querySelector("circle.fg");
    expect(Number(fg?.getAttribute("stroke-dashoffset"))).toBeCloseTo(0, 1);

    rerender(<ProgressRing value={0} total={10} label="关键信息完成度" />);
    const empty = screen.getByRole("progressbar", { name: "关键信息完成度" });
    const fgEmpty = empty.querySelector("circle.fg");
    expect(Number(fgEmpty?.getAttribute("stroke-dashoffset"))).toBeGreaterThan(100);
    expect(empty.textContent).toContain("0/10");
  });

  it("中心文案字号随尺寸与字符数缩放，10/10 不挤压", () => {
    render(<ProgressRing value={10} total={10} size={44} label="完成度" />);
    const text = screen.getByRole("progressbar").querySelector("b");
    const fontSize = Number.parseFloat(text?.style.fontSize || "0");
    expect(fontSize).toBeGreaterThanOrEqual(8);
    expect(fontSize).toBeLessThanOrEqual(44);
  });
});

describe("RotatorPill", () => {
  const words = ["能不能开", "多久回本", "风险在哪"];

  it("输出 sr-only 全文兜底，视觉轨道 aria-hidden", () => {
    render(<RotatorPill words={words} />);
    const sr = document.querySelector(".sr-only");
    expect(sr).toHaveTextContent("能不能开、多久回本、风险在哪");
    expect(document.querySelector(".rotator")).toHaveAttribute("aria-hidden", "true");
  });

  it("每 2.6s 换词并在走到克隆首词后无缝复位", () => {
    vi.useFakeTimers();
    render(<RotatorPill words={words} intervalMs={2600} />);
    const track = document.querySelector(".rotator-track") as HTMLElement;
    expect(track.style.transform).toBe("translateY(-0em)");

    act(() => {
      vi.advanceTimersByTime(2600);
    });
    expect(track.style.transform).toBe("translateY(-1.3em)");

    act(() => {
      vi.advanceTimersByTime(2600);
    });
    expect(track.style.transform).toBe("translateY(-2.6em)");

    act(() => {
      vi.advanceTimersByTime(2600);
    });
    expect(track.style.transform).toBe("translateY(-3.9em)");

    act(() => {
      vi.advanceTimersByTime(700);
    });
    expect(track.style.transform).toBe("translateY(-0em)");
    expect(track.style.transition).toBe("none");
  });

  it("reduced-motion 下停留首词，不轮换", () => {
    vi.useFakeTimers();
    const restore = mockReducedMotion(true);
    try {
      render(<RotatorPill words={words} intervalMs={2600} />);
      const track = document.querySelector(".rotator-track") as HTMLElement;
      act(() => {
        vi.advanceTimersByTime(8000);
      });
      expect(track.style.transform).toBe("translateY(-0em)");
    } finally {
      restore();
    }
  });

  it("document.hidden 时暂停，重新可见后继续轮换", () => {
    vi.useFakeTimers();
    const hiddenSpy = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    try {
      render(<RotatorPill words={words} intervalMs={2600} />);
      const track = document.querySelector(".rotator-track") as HTMLElement;
      act(() => {
        vi.advanceTimersByTime(6000);
      });
      expect(track.style.transform).toBe("translateY(-0em)");

      hiddenSpy.mockReturnValue(false);
      act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
      });
      act(() => {
        vi.advanceTimersByTime(2600);
      });
      expect(track.style.transform).toBe("translateY(-1.3em)");
    } finally {
      hiddenSpy.mockRestore();
    }
  });
});

describe("GlowBackdrop / Banner / DataTable", () => {
  it("GlowBackdrop 渲染三枚 aria-hidden 光团", () => {
    render(<GlowBackdrop />);
    const glow = document.querySelector(".glow");
    expect(glow).toHaveAttribute("aria-hidden", "true");
    expect(glow?.querySelectorAll("i")).toHaveLength(3);
  });

  it("Banner 按 tone 选择 role 与配色类", () => {
    const { rerender } = render(<Banner tone="warn" title="示例默认值">成本参数尚未核对</Banner>);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveClass("banner", "warn");
    expect(screen.getByText("示例默认值")).toHaveClass("banner-title");

    rerender(
      <Banner tone="info" actions={<button type="button">知道了</button>}>
        指数不是人数
      </Banner>,
    );
    expect(screen.getByRole("status")).toHaveClass("banner", "info");
    expect(screen.getByRole("button", { name: "知道了" })).toBeInTheDocument();
  });

  it("DataTable 数值列右对齐等宽、空数据给出占位、可高亮行", () => {
    interface Row {
      name: string;
      amount: number;
      note?: string | null;
    }
    const rows: Row[] = [
      { name: "房租", amount: 12000, note: "月付" },
      { name: "人工", amount: 8600, note: null },
    ];
    const { rerender } = render(
      <DataTable<Row>
        caption="成本明细"
        columns={[
          { key: "name", header: "项目" },
          { key: "amount", header: "金额（元）", numeric: true },
          { key: "note", header: "备注" },
        ]}
        rows={rows}
        rowKey={(row) => row.name}
        highlightKey="人工"
      />,
    );
    const table = screen.getByRole("table", { name: "成本明细" });
    expect(table.querySelectorAll("thead th")[1]).toHaveClass("num");
    const bodyRows = table.querySelectorAll("tbody tr");
    expect(bodyRows).toHaveLength(2);
    expect(bodyRows[0].querySelectorAll("td")[1]).toHaveClass("num");
    expect(bodyRows[1]).toHaveClass("ui-row-highlight");
    expect(bodyRows[1].textContent).toContain("—");

    rerender(
      <DataTable<Row>
        columns={[{ key: "name", header: "项目" }]}
        rows={[]}
        emptyText="暂无成本项"
      />,
    );
    expect(screen.getByText("暂无成本项")).toBeInTheDocument();
  });

  it("DataTable 行点击回调可用", async () => {
    const user = userEvent.setup();
    const onRowClick = vi.fn();
    render(
      <DataTable<{ id: string; name: string }>
        columns={[
          { key: "name", header: "项目" },
          { key: "id", header: "编号" },
        ]}
        rows={[{ id: "a1", name: "房租" }]}
        onRowClick={onRowClick}
      />,
    );
    await user.click(screen.getByText("房租"));
    expect(onRowClick).toHaveBeenCalledWith({ id: "a1", name: "房租" }, 0);
  });
});

function ToastHost() {
  const { toast } = useToast();
  return (
    <div>
      <button type="button" onClick={() => toast("已复制测算摘要", "ok")}>
        复制
      </button>
      <button type="button" onClick={() => toast("复制失败，请手动选择文本", "bad")}>
        失败
      </button>
    </div>
  );
}

describe("ToastProvider / useToast", () => {
  it("底部黑药丸提示按 tone 标注并在 2.4s 后隐藏", () => {
    vi.useFakeTimers();
    render(
      <ToastProvider>
        <ToastHost />
      </ToastProvider>,
    );
    const toastEl = document.querySelector(".toast") as HTMLElement;
    expect(toastEl).toHaveAttribute("role", "status");
    expect(toastEl).not.toHaveClass("show");

    act(() => {
      fireEvent.click(screen.getByRole("button", { name: "复制" }));
    });
    expect(toastEl).toHaveTextContent("已复制测算摘要");
    expect(toastEl).toHaveClass("show");
    expect(toastEl).toHaveAttribute("data-tone", "ok");
    expect(toastEl.querySelector(".toast-dot")).not.toBeNull();

    act(() => {
      vi.advanceTimersByTime(2400);
    });
    expect(toastEl).not.toHaveClass("show");
  });

  it("连续触发会重置计时并保持最新文案", () => {
    vi.useFakeTimers();
    render(
      <ToastProvider>
        <ToastHost />
      </ToastProvider>,
    );
    const toastEl = document.querySelector(".toast") as HTMLElement;
    act(() => {
      fireEvent.click(screen.getByRole("button", { name: "复制" }));
    });
    act(() => {
      vi.advanceTimersByTime(1200);
    });
    act(() => {
      fireEvent.click(screen.getByRole("button", { name: "失败" }));
    });
    act(() => {
      vi.advanceTimersByTime(1200);
    });
    expect(toastEl).toHaveClass("show");
    expect(toastEl).toHaveTextContent("复制失败，请手动选择文本");
    expect(toastEl).toHaveAttribute("data-tone", "bad");
  });

  it("未包裹 ToastProvider 时 useToast 安全空转不抛错", async () => {
    const user = userEvent.setup();
    render(<ToastHost />);
    await user.click(screen.getByRole("button", { name: "复制" }));
    expect(document.querySelector(".toast")).toBeNull();
  });
});

function TabsHost({ onChange }: { onChange?: (key: string) => void }) {
  const [value, setValue] = useState("core");
  return (
    <Tabs
      ariaLabel="测算分区"
      panelIdBase="calc"
      value={value}
      onChange={(key) => {
        setValue(key);
        onChange?.(key);
      }}
      tabs={[
        { key: "core", label: "核心测算" },
        { key: "stress", label: "压力测试" },
        { key: "screen", label: "多点位筛选" },
      ]}
    />
  );
}

describe("Tabs", () => {
  it("渲染 tablist/tab 语义，点击切换并同步 aria-selected", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<TabsHost onChange={onChange} />);
    const tablist = screen.getByRole("tablist", { name: "测算分区" });
    expect(tablist).toBeInTheDocument();
    const tabs = screen.getAllByRole("tab");
    expect(tabs).toHaveLength(3);
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");
    expect(tabs[0]).toHaveAttribute("aria-controls", "calc-core");
    expect(tabs[0]).toHaveAttribute("tabindex", "0");
    expect(tabs[1]).toHaveAttribute("tabindex", "-1");

    await user.click(tabs[1]);
    expect(onChange).toHaveBeenCalledWith("stress");
    expect(screen.getAllByRole("tab")[1]).toHaveAttribute("aria-selected", "true");
  });

  it("键盘 ← → / Home / End 可切换并自动激活", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<TabsHost onChange={onChange} />);
    await user.tab();
    expect(screen.getAllByRole("tab")[0]).toHaveFocus();

    await user.keyboard("{ArrowRight}");
    expect(onChange).toHaveBeenLastCalledWith("stress");
    expect(screen.getAllByRole("tab")[1]).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{End}");
    expect(onChange).toHaveBeenLastCalledWith("screen");

    await user.keyboard("{Home}");
    expect(onChange).toHaveBeenLastCalledWith("core");

    await user.keyboard("{ArrowLeft}");
    expect(onChange).toHaveBeenLastCalledWith("screen");
    await waitFor(() =>
      expect(screen.getAllByRole("tab")[2]).toHaveAttribute("aria-selected", "true"),
    );
  });
});
