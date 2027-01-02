import { useId, type JSX, type ReactNode } from "react";
import "./layout.css";

export interface PageHeaderProps {
  /** 眉题（小字灰色，如「03 测算与方案对比」） */
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  /** 右侧操作槽（按钮、标签等） */
  actions?: ReactNode;
  /** 标题元素 id；缺省自动生成，供 `aria-labelledby` 引用 */
  titleId?: string;
  className?: string;
}

/** 页面/区块头部：眉题 + 标题 + 右侧操作槽（`.sec-h` 视觉基准）。 */
export default function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  titleId,
  className = "",
}: PageHeaderProps): JSX.Element {
  const autoId = useId();
  const resolvedId = titleId || autoId;
  return (
    <header className={`sec-h page-header${className ? ` ${className}` : ""}`}>
      <div>
        {eyebrow ? <div className="eb">{eyebrow}</div> : null}
        <h2 id={resolvedId} className="page-header-title">
          {title}
        </h2>
        {description ? <p className="page-header-desc muted">{description}</p> : null}
      </div>
      {actions ? <div className="row page-header-actions">{actions}</div> : null}
    </header>
  );
}
