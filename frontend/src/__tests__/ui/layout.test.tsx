import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect, type ReactNode } from "react";
import { describe, expect, it } from "vitest";
import Footer from "@/components/layout/Footer";
import PageHeader from "@/components/layout/PageHeader";
import TopNav from "@/components/layout/TopNav";
import { useWorkspace, WorkspaceProvider } from "@/store/workspace";

function ActiveViewProbe() {
  const { state } = useWorkspace();
  return <span data-testid="active-view">{state.activeView}</span>;
}

function LiveModeProbe() {
  const { dispatch, state } = useWorkspace();
  useEffect(() => {
    dispatch({ type: "SET_PROVIDER_MODE", mode: "mcp" });
  }, [dispatch]);
  return <span data-testid="provider-mode">{state.providerMode}</span>;
}

function renderNav(extra?: ReactNode) {
  return render(
    <WorkspaceProvider>
      <TopNav />
      <ActiveViewProbe />
      {extra}
    </WorkspaceProvider>,
  );
}

describe("TopNav", () => {
  it("渲染品牌标与 5 步药丸导航（01–05 序号 + aria-current）", () => {
    renderNav();
    expect(screen.getByRole("button", { name: "开店测算 首页" })).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "流程导航" });
    const steps = Array.from(nav.querySelectorAll("button"));
    expect(steps).toHaveLength(5);
    expect(steps.map((step) => step.textContent)).toEqual([
      "01对话开户",
      "02点位数据",
      "03测算对比",
      "04报告",
      "05版本历史",
    ]);
    expect(steps[0]).toHaveAttribute("aria-current", "page");
    expect(steps[1]).not.toHaveAttribute("aria-current");
  });

  it("点击步骤与品牌标可切换视图", async () => {
    const user = userEvent.setup();
    renderNav();
    expect(screen.getByTestId("active-view")).toHaveTextContent("dialogue");

    await user.click(screen.getByRole("button", { name: /测算对比/ }));
    expect(screen.getByTestId("active-view")).toHaveTextContent("calc");
    expect(screen.getByRole("button", { name: /测算对比/ })).toHaveAttribute(
      "aria-current",
      "page",
    );

    await user.click(screen.getByRole("button", { name: "开店测算 首页" }));
    expect(screen.getByTestId("active-view")).toHaveTextContent("dialogue");
  });

  it("快捷「生成报告」黑药丸跳转到报告视图", async () => {
    const user = userEvent.setup();
    renderNav();
    const cta = screen.getByRole("button", { name: "生成报告" });
    expect(cta).toHaveClass("pill", "primary", "sm");
    await user.click(cta);
    expect(screen.getByTestId("active-view")).toHaveTextContent("report");
  });

  it("滚动后加上毛玻璃态 scrolled", () => {
    renderNav();
    const header = document.querySelector("header.nav") as HTMLElement;
    expect(header).not.toHaveClass("scrolled");

    Object.defineProperty(window, "scrollY", { value: 120, configurable: true });
    fireEvent.scroll(window);
    expect(header).toHaveClass("scrolled");

    Object.defineProperty(window, "scrollY", { value: 0, configurable: true });
    fireEvent.scroll(window);
    expect(header).not.toHaveClass("scrolled");
  });

  it("mock / live 状态点文案与无障碍标注随 providerMode 切换", async () => {
    renderNav();
    const mockMode = document.querySelector(".mode") as HTMLElement;
    expect(mockMode).toHaveTextContent("示例数据 · 离线");
    expect(mockMode).toHaveAttribute("title", expect.stringContaining("示例数据（mock，非实时）"));
    expect(mockMode).toHaveAttribute("aria-label", expect.stringContaining("数据模式"));
    expect(mockMode).not.toHaveClass("live");

    render(
      <WorkspaceProvider>
        <LiveModeProbe />
        <TopNav />
      </WorkspaceProvider>,
    );
    const liveModes = document.querySelectorAll(".mode");
    const liveMode = liveModes[liveModes.length - 1] as HTMLElement;
    expect(liveMode).toHaveTextContent("实时 MCP");
    expect(liveMode).toHaveClass("live");
    expect(liveMode).toHaveAttribute("title", expect.stringContaining("实时 MCP 数据"));
  });
});

describe("Footer", () => {
  it("固定透出合规提示四要素与版本号", () => {
    render(<Footer />);
    const footer = screen.getByRole("contentinfo");
    expect(footer).toHaveTextContent("示例数据（mock，离线）");
    expect(footer).toHaveTextContent("指数不是人数");
    expect(footer).toHaveTextContent("月均数据非实时");
    expect(footer).toHaveTextContent("不构成投资建议");
    expect(footer).toHaveTextContent("v0.2.0");
  });
});

describe("PageHeader", () => {
  it("渲染眉题、标题、说明与右侧操作槽，标题带可引用 id", () => {
    render(
      <PageHeader
        eyebrow="03 测算与方案对比"
        title="测算与方案对比"
        description="修改任意参数后自动重算"
        titleId="calc-title"
        actions={<button type="button">保存为新版本</button>}
      />,
    );
    expect(screen.getByText("03 测算与方案对比")).toHaveClass("eb");
    const heading = screen.getByRole("heading", { level: 2, name: "测算与方案对比" });
    expect(heading).toHaveAttribute("id", "calc-title");
    expect(screen.getByText("修改任意参数后自动重算")).toHaveClass("page-header-desc");
    expect(screen.getByRole("button", { name: "保存为新版本" })).toBeInTheDocument();
    expect(document.querySelector("header.sec-h.page-header")).not.toBeNull();
  });
});
