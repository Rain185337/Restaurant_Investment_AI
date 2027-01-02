import type { JSX, ReactNode } from "react";
import "./ui.css";

export interface EmptyStateProps {
  /** 主标题（如「还没有可对比的方案」） */
  title: ReactNode;
  /** 一句说明：告诉用户下一步做什么 */
  description?: ReactNode;
  /** 操作槽（主/次按钮） */
  actions?: ReactNode;
  /** 顶部图标或标记（如「01」） */
  marker?: ReactNode;
  className?: string;
}

/** 空态占位：标题 + 说明 + 明确下一步操作。 */
export default function EmptyState({
  title,
  description,
  actions,
  marker,
  className = "",
}: EmptyStateProps): JSX.Element {
  return (
    <div className={`empty-state${className ? ` ${className}` : ""}`}>
      {marker ? <div className="empty-state-marker">{marker}</div> : null}
      <h3>{title}</h3>
      {description ? <p className="muted">{description}</p> : null}
      {actions ? <div className="row">{actions}</div> : null}
    </div>
  );
}
