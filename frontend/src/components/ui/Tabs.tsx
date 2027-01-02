import { useRef, type JSX, type KeyboardEvent, type ReactNode } from "react";
import "./ui.css";

export interface TabItem {
  key: string;
  label: ReactNode;
}

export interface TabsProps {
  tabs: TabItem[];
  /** 当前选中 key */
  value: string;
  onChange: (key: string) => void;
  /** tablist 的无障碍名称 */
  ariaLabel?: string;
  /** 传入后为每个 tab 生成 `aria-controls="{panelIdBase}-{key}"`，与内容面板配套 */
  panelIdBase?: string;
  className?: string;
}

/** 与 `Tabs` 配套的内容面板 id（`<div role="tabpanel" id={tabPanelId("calc", "core")}>`） */
export function tabPanelId(panelIdBase: string, key: string): string {
  return `${panelIdBase}-${key}`;
}

/**
 * 药丸分段切换：`role="tablist"` + roving tabindex。
 * 键盘：← → 切换并激活，Home / End 跳首尾。
 */
export default function Tabs({
  tabs,
  value,
  onChange,
  ariaLabel,
  panelIdBase,
  className = "",
}: TabsProps): JSX.Element {
  const listRef = useRef<HTMLDivElement | null>(null);

  const focusTab = (index: number) => {
    const buttons = listRef.current?.querySelectorAll<HTMLButtonElement>("button[role='tab']");
    if (!buttons || !buttons.length) return;
    const bounded = Math.max(0, Math.min(buttons.length - 1, index));
    buttons[bounded].focus();
    const key = tabs[bounded]?.key;
    if (key !== undefined && key !== value) onChange(key);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const currentIndex = Math.max(
      0,
      tabs.findIndex((tab) => tab.key === value),
    );
    switch (event.key) {
      case "ArrowRight":
        event.preventDefault();
        focusTab((currentIndex + 1) % tabs.length);
        break;
      case "ArrowLeft":
        event.preventDefault();
        focusTab((currentIndex - 1 + tabs.length) % tabs.length);
        break;
      case "Home":
        event.preventDefault();
        focusTab(0);
        break;
      case "End":
        event.preventDefault();
        focusTab(tabs.length - 1);
        break;
      default:
        break;
    }
  };

  return (
    <div
      ref={listRef}
      className={`tabs${className ? ` ${className}` : ""}`}
      role="tablist"
      aria-label={ariaLabel}
      onKeyDown={onKeyDown}
    >
      {tabs.map((tab) => {
        const selected = tab.key === value;
        return (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            aria-controls={panelIdBase ? tabPanelId(panelIdBase, tab.key) : undefined}
            onClick={() => {
              if (!selected) onChange(tab.key);
            }}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}
