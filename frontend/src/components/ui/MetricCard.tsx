import type { JSX, ReactNode } from "react";
import { useCountUp } from "@/hooks/useCountUp";
import { formatNumber } from "@/utils/format";
import "./ui.css";

export interface MetricCardProps {
  /** 指标名（如「初始投入」） */
  label: ReactNode;
  /** 数值：进入视口后 1.4s count-up；null/undefined 显示 `—` 或 `text` */
  value?: number | null;
  /** 非数值文本（优先于 value，如「不可回本」） */
  text?: ReactNode;
  /** 数值前缀（如 `¥`） */
  prefix?: ReactNode;
  /** 数值后缀单位（小字，如「个月」） */
  unit?: ReactNode;
  /** 小数位，默认 0 */
  decimals?: number;
  /** 语义色：warn / ok / bad（配合数值含义，不只靠颜色表意） */
  tone?: "neutral" | "ok" | "warn" | "bad";
  /** 底部口径说明 */
  detail?: ReactNode;
  /** 是否启用 count-up（默认 true；false = 直接展示终值） */
  countUp?: boolean;
  className?: string;
}

/**
 * 核心 KPI 卡：count-up 跳数 + 等宽数字（tabular-nums），数值宽度不抖。
 * `prefers-reduced-motion: reduce` 下直接给出终值。
 */
export default function MetricCard({
  label,
  value,
  text,
  prefix,
  unit,
  decimals = 0,
  tone = "neutral",
  detail,
  countUp = true,
  className = "",
}: MetricCardProps): JSX.Element {
  const hasText = text !== undefined && text !== null;
  const count = useCountUp<HTMLDivElement>(hasText ? null : value, {
    decimals,
    triggerOnView: countUp,
    animate: countUp,
  });

  const numericText =
    hasText || value === null || value === undefined
      ? null
      : countUp
        ? count.text
        : formatNumber(value, decimals);
  const display = hasText ? text : numericText === null ? "—" : numericText;

  const toneClass = tone === "neutral" ? "" : ` ${tone}`;

  return (
    <div ref={count.ref} className={`card kpi metric-card${toneClass}${className ? ` ${className}` : ""}`}>
      <div className="l">{label}</div>
      <div className="v num">
        {hasText ? null : prefix}
        {display}
        {unit ? <small className="kpi-value-tail">{unit}</small> : null}
      </div>
      {detail ? <div className="d">{detail}</div> : null}
    </div>
  );
}
