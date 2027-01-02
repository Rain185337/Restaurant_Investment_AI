import type { JSX } from "react";
import "./ui.css";

export interface ProgressRingProps {
  /** 已完成数量（与 total 配合）或 0~1 的比率（total 缺省为 1） */
  value: number;
  /** 总量，默认 1 */
  total?: number;
  /** 直径（px），默认 44（与原型一致） */
  size?: number;
  strokeWidth?: number;
  /** 无障碍名称（如「关键信息完成度」） */
  label?: string;
  /** 圆环中心文案；默认 `已完成/总量` */
  text?: string;
  className?: string;
}

/**
 * SVG 环形进度：`stroke-dashoffset` 平滑推进（reduced-motion 下瞬时到位）。
 * 中心文案字号随尺寸缩放，保证 `10/10` 不挤压。
 */
export default function ProgressRing({
  value,
  total = 1,
  size = 44,
  strokeWidth = 4,
  label = "完成度",
  text,
  className = "",
}: ProgressRingProps): JSX.Element {
  const safeTotal = total > 0 ? total : 1;
  const clamped = Math.max(0, Math.min(safeTotal, value));
  const ratio = clamped / safeTotal;
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - ratio);
  const centerText = text ?? `${Math.round(clamped)}/${Math.round(safeTotal)}`;
  const fontSize = Math.max(8, Math.min(size * 0.24, size / Math.max(3, centerText.length) + 3));

  return (
    <div
      className={`ring ui-ring${className ? ` ${className}` : ""}`}
      style={{ width: size, height: size }}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={safeTotal}
      aria-valuenow={clamped}
      aria-valuetext={centerText}
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
        <circle className="bg" cx={size / 2} cy={size / 2} r={radius} strokeWidth={strokeWidth} />
        <circle
          className="fg"
          cx={size / 2}
          cy={size / 2}
          r={radius}
          strokeWidth={strokeWidth}
          strokeDasharray={circumference.toFixed(2)}
          strokeDashoffset={offset.toFixed(2)}
        />
      </svg>
      <b style={{ fontSize }} aria-hidden="true">
        {centerText}
      </b>
    </div>
  );
}
