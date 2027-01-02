import { useId, useState, type JSX, type ReactNode } from "react";
import Tag, { type TagTone } from "@/components/ui/Tag";
import "./ui.css";

export interface CollapsibleProps {
  /** 抽屉标题 */
  heading: ReactNode;
  /** 标题右侧的灰字说明 */
  hint?: ReactNode;
  /** 数量/状态角标（如「3 项」「已启用」） */
  badge?: ReactNode;
  /** 角标语义色，默认 neutral */
  badgeTone?: TagTone;
  /** 非受控初始展开态 */
  defaultOpen?: boolean;
  /** 受控展开态（与 onOpenChange 配合） */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  className?: string;
  /** 内容区额外类名（默认套 `.collapsible-body`） */
  bodyClassName?: string;
  children: ReactNode;
}

/**
 * 平滑展开/折叠抽屉：标题为原生按钮（Enter/Space 可切换，`aria-expanded` + `aria-controls`）。
 * 收起时内容加 `inert`，不可聚焦、不进无障碍树。
 */
export default function Collapsible({
  heading,
  hint,
  badge,
  badgeTone = "neutral",
  defaultOpen = false,
  open,
  onOpenChange,
  className = "",
  bodyClassName = "",
  children,
}: CollapsibleProps): JSX.Element {
  const panelId = useId();
  const [innerOpen, setInnerOpen] = useState(defaultOpen);
  const isControlled = open !== undefined;
  const isOpen = isControlled ? Boolean(open) : innerOpen;

  const toggle = () => {
    const next = !isOpen;
    if (!isControlled) setInnerOpen(next);
    onOpenChange?.(next);
  };

  return (
    <div className={`collapsible${className ? ` ${className}` : ""}`}>
      <button
        type="button"
        className="collapsible-head ui-collapsible-toggle"
        aria-expanded={isOpen}
        aria-controls={panelId}
        onClick={toggle}
      >
        <span className="ui-collapsible-title">
          <span>{heading}</span>
          {badge !== undefined && badge !== null ? (
            <Tag tone={badgeTone}>{badge}</Tag>
          ) : null}
        </span>
        <span className="ui-collapsible-aside">
          {hint}
          <span className="ui-collapsible-chevron" aria-hidden="true" />
        </span>
      </button>
      <div id={panelId} className="ui-collapse-panel" data-open={isOpen ? "true" : "false"}>
        <div>
          <div
            className={`collapsible-body${bodyClassName ? ` ${bodyClassName}` : ""}`}
            // 收起时彻底移出无障碍树与 Tab 顺序（React 19 原生 inert）
            inert={!isOpen}
          >
            {children}
          </div>
        </div>
      </div>
    </div>
  );
}
