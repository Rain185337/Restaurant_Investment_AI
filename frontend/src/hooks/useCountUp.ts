import { useEffect, useRef, useState, type RefObject } from "react";
import { useReducedMotion } from "@/hooks/useReducedMotion";
import { formatNumber } from "@/utils/format";

export interface UseCountUpOptions {
  /** 动画时长（毫秒），默认 1400（原型口径） */
  duration?: number;
  /** 小数位，默认 0 */
  decimals?: number;
  /** 是否等元素进入视口后才开始计数，默认 true */
  triggerOnView?: boolean;
  /** 起始值，默认 0 */
  from?: number;
  /** 是否插值动画；false = 直接展示终值（无动画） */
  animate?: boolean;
}

export interface CountUpState<T extends HTMLElement> {
  /** 挂到被观察元素（MetricCard 卡片本体）上的 ref */
  ref: RefObject<T | null>;
  /** 当前插值结果 */
  value: number | null;
  /** 千分位格式化后的展示文本；目标为空时显示 `—` */
  text: string;
  /** 是否已到达目标值 */
  done: boolean;
}

function easeOutQuart(progress: number): number {
  return 1 - Math.pow(1 - progress, 4);
}

/**
 * 进入视口后的数字跳数（1.4s ease-out quart，与原型 countUp 同曲线）。
 * `prefers-reduced-motion: reduce` 下直接给出终值，不做任何插值。
 */
export function useCountUp<T extends HTMLElement = HTMLSpanElement>(
  target: number | null | undefined,
  options: UseCountUpOptions = {},
): CountUpState<T> {
  const { duration = 1400, decimals = 0, triggerOnView = true, from = 0, animate = true } = options;
  const ref = useRef<T | null>(null);
  const reduced = useReducedMotion();
  const instant = reduced || !animate;
  const [started, setStarted] = useState(!triggerOnView);
  const hasTarget = typeof target === "number" && Number.isFinite(target);
  const finalValue = hasTarget ? (target as number) : null;
  const [value, setValue] = useState<number | null>(
    finalValue === null ? null : instant ? finalValue : from,
  );
  const [done, setDone] = useState<boolean>(finalValue === null || instant);

  // 进入视口后启动（只触发一次）
  useEffect(() => {
    if (started || instant) return undefined;
    const node = ref.current;
    if (!node) return undefined;
    if (typeof IntersectionObserver === "undefined") {
      setStarted(true);
      return undefined;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          setStarted(true);
          observer.unobserve(entry.target);
        }
      },
      { threshold: 0.2, rootMargin: "0px 0px -6% 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [started, instant]);

  // 插值动画
  useEffect(() => {
    if (finalValue === null) {
      setValue(null);
      setDone(true);
      return undefined;
    }
    if (instant) {
      setValue(finalValue);
      setDone(true);
      return undefined;
    }
    if (!started) {
      setValue(from);
      setDone(false);
      return undefined;
    }
    if (finalValue === from) {
      setValue(finalValue);
      setDone(true);
      return undefined;
    }
    let frame = 0;
    let startTime: number | null = null;
    let cancelled = false;
    const tick = (timestamp: number) => {
      if (cancelled) return;
      if (startTime === null) startTime = timestamp;
      const progress = duration <= 0 ? 1 : Math.min(1, (timestamp - startTime) / duration);
      const eased = easeOutQuart(progress);
      setValue(from + (finalValue - from) * eased);
      if (progress < 1) {
        frame = requestAnimationFrame(tick);
      } else {
        setValue(finalValue);
        setDone(true);
      }
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
    };
  }, [finalValue, from, duration, instant, started]);

  const text = value === null ? "—" : formatNumber(value, decimals);

  return { ref, value, text, done };
}

export default useCountUp;
