import type { JSX, ReactNode } from "react";

export interface CardProps {
  /** 卡片标题（渲染为 h2/h3/h4，默认 h3） */
  heading?: ReactNode;
  /** 标题右侧的灰字说明 */
  hint?: ReactNode;
  /** 卡片右上角操作槽（按钮、标签等） */
  actions?: ReactNode;
  headingLevel?: "h2" | "h3" | "h4";
  headingId?: string;
  /** 是否给内容区套 `.card-body`（默认 true；自定义分区布局时设为 false） */
  bodyPadding?: boolean;
  className?: string;
  bodyClassName?: string;
  id?: string;
  children?: ReactNode;
}

/**
 * 白卡容器：24px 圆角 + 极淡描边 + 柔和投影（与原型 `.card` 一致）。
 */
export default function Card({
  heading,
  hint,
  actions,
  headingLevel = "h3",
  headingId,
  bodyPadding = true,
  className = "",
  bodyClassName = "",
  id,
  children,
}: CardProps): JSX.Element {
  const Heading = headingLevel;
  const hasHeader = Boolean(heading || hint || actions);
  return (
    <section className={`card${className ? ` ${className}` : ""}`} id={id}>
      {hasHeader ? (
        <div className="card-h">
          <div>
            {heading ? (
              <Heading id={headingId} className="card-title">
                {heading}
              </Heading>
            ) : null}
            {hint ? <span className="hint">{hint}</span> : null}
          </div>
          {actions ? <div className="row">{actions}</div> : null}
        </div>
      ) : null}
      {children === undefined || children === null ? null : bodyPadding ? (
        <div className={`card-body${bodyClassName ? ` ${bodyClassName}` : ""}`}>{children}</div>
      ) : (
        children
      )}
    </section>
  );
}
