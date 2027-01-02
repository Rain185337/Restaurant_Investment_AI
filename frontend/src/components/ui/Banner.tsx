import type { JSX, ReactNode } from "react";
import "./ui.css";

export type BannerTone = "neutral" | "info" | "ok" | "warn" | "bad";

export interface BannerProps {
  tone?: BannerTone;
  /** 可选粗体标题 */
  title?: ReactNode;
  children?: ReactNode;
  /** 右侧操作槽（如「重试」「切回示例数据」） */
  actions?: ReactNode;
  /** 默认：warn/bad 用 alert，其余 status */
  role?: "alert" | "status" | "note";
  className?: string;
}

/**
 * 提示条：info / warn / bad / ok（低饱和底 + 高对比字）。
 * warn/bad 默认以 `role="alert"` 播报，避免只靠颜色表意（同时给出文字说明）。
 */
export default function Banner({
  tone = "neutral",
  title,
  children,
  actions,
  role,
  className = "",
}: BannerProps): JSX.Element {
  const resolvedRole = role ?? (tone === "warn" || tone === "bad" ? "alert" : "status");
  const classNameTone = tone === "neutral" ? "" : ` ${tone}`;
  return (
    <div
      className={`banner${classNameTone}${className ? ` ${className}` : ""}`}
      role={resolvedRole === "note" ? undefined : resolvedRole}
    >
      <div className="grow">
        {title ? <strong className="banner-title">{title}</strong> : null}
        {children ? <div className="banner-body">{children}</div> : null}
      </div>
      {actions ? <div className="row banner-actions">{actions}</div> : null}
    </div>
  );
}
