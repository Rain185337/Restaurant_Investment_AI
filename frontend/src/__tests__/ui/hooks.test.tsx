import { act, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useCountUp } from "@/hooks/useCountUp";
import { useDebounce } from "@/hooks/useDebounce";
import { useReducedMotion } from "@/hooks/useReducedMotion";
import { useReveal } from "@/hooks/useReveal";
import { useScrollSpy } from "@/hooks/useScrollSpy";
import { installManualIntersectionObserver, mockReducedMotion } from "./helpers";

describe("useReducedMotion", () => {
  it("读取系统偏好并在运行时跟随 matchMedia 结果", () => {
    const restore = mockReducedMotion(true);
    const { result, unmount } = renderHook(() => useReducedMotion());
    expect(result.current).toBe(true);
    unmount();
    restore();

    const restoreFalse = mockReducedMotion(false);
    const second = renderHook(() => useReducedMotion());
    expect(second.result.current).toBe(false);
    second.unmount();
    restoreFalse();
  });
});

describe("useDebounce", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("延迟后才更新防抖值", () => {
    const { result, rerender } = renderHook(({ value }) => useDebounce(value, 300), {
      initialProps: { value: "a" },
    });
    expect(result.current).toBe("a");

    rerender({ value: "b" });
    expect(result.current).toBe("a");

    act(() => {
      vi.advanceTimersByTime(299);
    });
    expect(result.current).toBe("a");

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(result.current).toBe("b");
  });

  it("连续输入只触发最后一次更新", () => {
    const { result, rerender } = renderHook(({ value }) => useDebounce(value, 300), {
      initialProps: { value: 1 },
    });
    rerender({ value: 2 });
    act(() => {
      vi.advanceTimersByTime(100);
    });
    rerender({ value: 3 });
    act(() => {
      vi.advanceTimersByTime(299);
    });
    expect(result.current).toBe(1);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(result.current).toBe(3);
  });
});

function CountUpHost({
  target,
  triggerOnView = false,
  animate = true,
  decimals = 0,
}: {
  target: number | null;
  triggerOnView?: boolean;
  animate?: boolean;
  decimals?: number;
}) {
  const count = useCountUp<HTMLSpanElement>(target, {
    triggerOnView,
    animate,
    decimals,
    duration: 1400,
  });
  return (
    <span ref={count.ref} data-testid="count" data-done={count.done ? "true" : "false"}>
      {count.text}
    </span>
  );
}

describe("useCountUp", () => {
  it("reduced-motion 下直接展示终值且终态 done=true", () => {
    const restore = mockReducedMotion(true);
    render(<CountUpHost target={214500} triggerOnView />);
    const node = screen.getByTestId("count");
    expect(node).toHaveTextContent("214,500");
    expect(node).toHaveAttribute("data-done", "true");
    restore();
  });

  it("animate=false 时无动画直接给终值（空值显示 —）", () => {
    const { unmount } = render(<CountUpHost target={55.5} animate={false} decimals={1} />);
    expect(screen.getByTestId("count")).toHaveTextContent("55.5");
    unmount();

    render(<CountUpHost target={null} animate={false} />);
    expect(screen.getByTestId("count")).toHaveTextContent("—");
  });

  it("进入视口后才开始跳数，1.4s 后落到终值", () => {
    vi.useFakeTimers({
      toFake: [
        "setTimeout",
        "clearTimeout",
        "setInterval",
        "clearInterval",
        "requestAnimationFrame",
        "cancelAnimationFrame",
        "Date",
      ],
    });
    const io = installManualIntersectionObserver();
    const restore = mockReducedMotion(false);
    try {
      render(<CountUpHost target={3865} triggerOnView />);
      const node = screen.getByTestId("count");
      // 未进入视口：停在起始值
      expect(node).toHaveTextContent("0");
      expect(node).toHaveAttribute("data-done", "false");

      io.emit(true);
      act(() => {
        // 1400ms 后首帧可能尚未落到 progress=1（rAF 按 16ms 步进），多推进一帧
        vi.advanceTimersByTime(1450);
      });
      expect(node).toHaveTextContent("3,865");
      expect(node).toHaveAttribute("data-done", "true");
    } finally {
      io.restore();
      restore();
      vi.useRealTimers();
    }
  });
});

function RevealHost({ index = 0 }: { index?: number }) {
  const reveal = useReveal<HTMLDivElement>({ index, stagger: 80 });
  return (
    <div ref={reveal.ref} {...reveal.attrs} data-testid="reveal">
      content
    </div>
  );
}

describe("useReveal", () => {
  it("reduced-motion 下立即显示（is-in），无错峰延迟", () => {
    const restore = mockReducedMotion(true);
    render(<RevealHost index={3} />);
    const node = screen.getByTestId("reveal");
    expect(node).toHaveAttribute("data-reveal", "true");
    expect(node).toHaveClass("is-in");
    expect(node.style.transitionDelay).toBe("");
    restore();
  });

  it("进入视口才加上 is-in，且只触发一次（触发后取消观察）", () => {
    const io = installManualIntersectionObserver();
    const restore = mockReducedMotion(false);
    try {
      render(<RevealHost index={2} />);
      const node = screen.getByTestId("reveal");
      expect(node).not.toHaveClass("is-in");
      // 错峰延迟 = min(index, 5) * stagger
      expect(node.style.transitionDelay).toBe("160ms");
      expect(io.observedCount()).toBe(1);

      io.emit(false);
      expect(node).not.toHaveClass("is-in");

      io.emit(true);
      expect(node).toHaveClass("is-in");
      expect(io.observedCount()).toBe(0);
    } finally {
      io.restore();
      restore();
    }
  });
});

function ScrollSpyHost({ ids, refreshKey }: { ids: string[]; refreshKey?: number }) {
  const active = useScrollSpy(ids, { refreshKey });
  return (
    <div>
      <span data-testid="active">{active}</span>
      {ids.map((id) => (
        <section key={id} id={id}>
          {id}
        </section>
      ))}
    </div>
  );
}

describe("useScrollSpy", () => {
  it("默认高亮首个章节，命中视口后切换为观察到的章节", () => {
    const io = installManualIntersectionObserver();
    try {
      render(<ScrollSpyHost ids={["sec-a", "sec-b"]} />);
      // 挂载时章节节点已在 DOM 中（同一渲染树），观察数 = 章节数
      expect(io.observedCount()).toBe(2);
      expect(screen.getByTestId("active")).toHaveTextContent("sec-a");

      io.emit(true);
      expect(screen.getByTestId("active")).toHaveTextContent("sec-a");
    } finally {
      io.restore();
    }
  });

  it("ids 为空时返回空串", () => {
    render(<ScrollSpyHost ids={[]} />);
    expect(screen.getByTestId("active")).toHaveTextContent("");
  });
});
