import { useEffect, useState, type JSX } from "react";
import { useReducedMotion } from "@/hooks/useReducedMotion";

export interface RotatorPillProps {
  /** 轮换词（2–3 个候选，首个常驻并用于无缝回环） */
  words: string[];
  /** 轮换间隔（毫秒），默认 2600 */
  intervalMs?: number;
  className?: string;
}

const LINE_HEIGHT_EM = 1.3;
const WRAP_RESET_MS = 650;

/**
 * 换词药丸：2.6s 轮换 + 无缝回环；`document.hidden` 时暂停，reduced-motion 下停留首词。
 * 视觉轨道 `aria-hidden`，同时输出 sr-only 全文兜底（读屏一次读全）。
 */
export default function RotatorPill({
  words,
  intervalMs = 2600,
  className = "",
}: RotatorPillProps): JSX.Element | null {
  const reduced = useReducedMotion();
  const [index, setIndex] = useState(0);
  const [instant, setInstant] = useState(false);
  const count = words.length;

  useEffect(() => {
    if (reduced || count < 2) return undefined;
    let timer: number | undefined;
    const start = () => {
      if (timer !== undefined) return;
      timer = window.setInterval(() => {
        setInstant(false);
        setIndex((prev) => prev + 1);
      }, intervalMs);
    };
    const stop = () => {
      if (timer !== undefined) {
        window.clearInterval(timer);
        timer = undefined;
      }
    };
    const onVisibility = () => {
      if (document.hidden) stop();
      else start();
    };
    if (!document.hidden) start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      stop();
    };
  }, [reduced, count, intervalMs]);

  // 走到克隆的首词后，无动效复位到第 0 项（无缝回环）
  useEffect(() => {
    if (reduced || count < 2 || index < count) return undefined;
    const timer = window.setTimeout(() => {
      setInstant(true);
      setIndex(0);
    }, WRAP_RESET_MS);
    return () => window.clearTimeout(timer);
  }, [index, count, reduced]);

  if (!count) return null;

  const items = count >= 2 ? [...words, words[0]] : words;
  // 取两位小数，避免浮点误差写成 -3.9000000000000004em
  const offset = Math.round(index * LINE_HEIGHT_EM * 100) / 100;

  return (
    <>
      <span className={`rotator${className ? ` ${className}` : ""}`} aria-hidden="true">
        <span
          className="rotator-track"
          style={{
            transform: `translateY(-${offset}em)`,
            transition: instant ? "none" : undefined,
          }}
        >
          {items.map((word, i) => (
            <span key={`${word}-${i}`}>{word}</span>
          ))}
        </span>
      </span>
      <span className="sr-only">{words.join("、")}</span>
    </>
  );
}
