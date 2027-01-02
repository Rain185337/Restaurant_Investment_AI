/**
 * F3 UI 单测辅助：reduced-motion 开关、可控 IntersectionObserver、act 刷帧。
 * 仅被 `src/__tests__/ui/*.test.tsx` 引用，不参与测试发现（文件名不含 .test）。
 */
import { act } from "@testing-library/react";

const baseMatchMedia = window.matchMedia?.bind(window);

/** 覆盖 `matchMedia`：`(prefers-reduced-motion: reduce)` 返回指定值。 */
export function mockReducedMotion(reduced: boolean): () => void {
  const impl = ((query: string) => ({
    matches: query.includes("prefers-reduced-motion") ? reduced : false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
  window.matchMedia = impl;
  return () => {
    window.matchMedia = baseMatchMedia as typeof window.matchMedia;
  };
}

interface ObserverRecord {
  callback: IntersectionObserverCallback;
  targets: Set<Element>;
}

export interface ManualIntersectionObserver {
  /** 立即回调所有已观察元素（默认 isIntersecting=true） */
  emit: (isIntersecting?: boolean) => void;
  /** 当前仍处于观察状态的元素数量 */
  observedCount: () => number;
  restore: () => void;
}

/**
 * 可控 IntersectionObserver：替换 jsdom 默认桩（默认桩会在 observe 时立刻触发相交），
 * 用于断言「未进入视口时不播动画」「相交后只触发一次」。
 */
export function installManualIntersectionObserver(): ManualIntersectionObserver {
  const original = window.IntersectionObserver;
  const records: ObserverRecord[] = [];

  class ManualObserver implements IntersectionObserver {
    readonly root: Element | Document | null = null;
    readonly rootMargin = "0px";
    readonly thresholds: ReadonlyArray<number> = [0];
    private readonly record: ObserverRecord;

    constructor(callback: IntersectionObserverCallback) {
      this.record = { callback, targets: new Set<Element>() };
      records.push(this.record);
    }

    observe(target: Element): void {
      this.record.targets.add(target);
    }

    unobserve(target: Element): void {
      this.record.targets.delete(target);
    }

    disconnect(): void {
      this.record.targets.clear();
    }

    takeRecords(): IntersectionObserverEntry[] {
      return [];
    }
  }

  (window as unknown as { IntersectionObserver: typeof IntersectionObserver }).IntersectionObserver =
    ManualObserver;
  (globalThis as unknown as { IntersectionObserver: typeof IntersectionObserver }).IntersectionObserver =
    ManualObserver;

  const emit = (isIntersecting = true) => {
    act(() => {
      for (const record of records) {
        const entries = [...record.targets].map(
          (target) =>
            ({
              isIntersecting,
              intersectionRatio: isIntersecting ? 1 : 0,
              target,
            }) as IntersectionObserverEntry,
        );
        if (!entries.length) continue;
        record.callback(entries, {} as IntersectionObserver);
      }
    });
  };

  return {
    emit,
    observedCount: () => records.reduce((total, record) => total + record.targets.size, 0),
    restore: () => {
      (window as unknown as { IntersectionObserver: typeof IntersectionObserver }).IntersectionObserver =
        original;
      (globalThis as unknown as { IntersectionObserver: typeof IntersectionObserver }).IntersectionObserver =
        original;
    },
  };
}
