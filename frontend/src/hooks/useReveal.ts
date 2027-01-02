import { useEffect, useRef, useState, type CSSProperties, type RefObject } from "react";
import { useReducedMotion } from "@/hooks/useReducedMotion";

export interface UseRevealOptions {
  /** 进入视口触发比例（0~1），默认 0.2（与原型一致） */
  threshold?: number;
  rootMargin?: string;
  /** 同组元素中的序号，用于错峰入场，默认 0 */
  index?: number;
  /** 每个序号的错峰毫秒，默认 80 */
  stagger?: number;
  /** 错峰序号上限，默认 5 */
  maxStagger?: number;
  /** 禁用观察（直接视为已进场） */
  disabled?: boolean;
}

/** 可直接展开到元素上的 DOM 属性（只含合法属性，避免 React 未知属性告警） */
export interface RevealAttributes {
  "data-reveal": "true";
  className: string;
  style: CSSProperties;
}

export interface RevealBinding<T extends HTMLElement> {
  ref: RefObject<T | null>;
  /** 是否已进场（只触发一次，之后不再回退） */
  revealed: boolean;
  /** className / data-reveal / 错峰 transitionDelay */
  attrs: RevealAttributes;
}

/**
 * 滚动进场 reveal（IntersectionObserver，只触发一次 + stagger 错峰）。
 * `prefers-reduced-motion: reduce` 下立即视为已进场，不留半透明残留。
 *
 * 用法：`const reveal = useReveal({ index: i }); <div ref={reveal.ref} {...reveal.attrs}>…</div>`。
 */
export function useReveal<T extends HTMLElement = HTMLDivElement>(
  options: UseRevealOptions = {},
): RevealBinding<T> {
  const {
    threshold = 0.2,
    rootMargin = "0px 0px -6% 0px",
    index = 0,
    stagger = 80,
    maxStagger = 5,
    disabled = false,
  } = options;

  const ref = useRef<T | null>(null);
  const reduced = useReducedMotion();
  const [revealed, setRevealed] = useState<boolean>(reduced || disabled);

  useEffect(() => {
    if (reduced || disabled) {
      setRevealed(true);
      return undefined;
    }
    const node = ref.current;
    if (!node) return undefined;
    if (typeof IntersectionObserver === "undefined") {
      setRevealed(true);
      return undefined;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          setRevealed(true);
          observer.unobserve(entry.target);
        }
      },
      { threshold, rootMargin },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [reduced, disabled, threshold, rootMargin]);

  const delay = reduced || disabled ? 0 : Math.min(Math.max(index, 0), maxStagger) * stagger;

  return {
    ref,
    revealed,
    attrs: {
      "data-reveal": "true",
      className: revealed ? "is-in" : "",
      style: delay > 0 ? { transitionDelay: `${delay}ms` } : {},
    },
  };
}

export default useReveal;
