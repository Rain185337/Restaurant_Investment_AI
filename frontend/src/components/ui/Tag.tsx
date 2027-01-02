import type { JSX, ReactNode } from "react";
import type { SemanticTone } from "@/utils/format";
import "./ui.css";

/** user=灰(你填写) / ok=绿(已确认) / warn=琥珀(AI 推断) / bad=红 / info=蓝 / neutral=灰 */
export type TagTone = SemanticTone | "neutral";

export interface TagProps {
  tone?: TagTone;
  /** 是否在文字前显示状态圆点 */
  dot?: boolean;
  title?: string;
  className?: string;
  children: ReactNode;
}

/**
 * 状态标签：低饱和底 + 高对比字（满足 WCAG ≥4.5:1），不只靠颜色表意（文字 + 可选圆点）。
 */
export default function Tag({
  tone = "user",
  dot = false,
  title,
  className = "",
  children,
}: TagProps): JSX.Element {
  return (
    <span
      className={`tag ${tone}${className ? ` ${className}` : ""}`}
      title={title}
    >
      {dot ? <span className="dot" aria-hidden="true" /> : null}
      {children}
    </span>
  );
}
