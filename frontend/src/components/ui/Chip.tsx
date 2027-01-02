import type { ButtonHTMLAttributes, JSX, ReactNode } from "react";

export interface ChipProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** 选中态（黑底反相）；不传则按普通按钮渲染（不输出 aria-pressed） */
  active?: boolean;
  children: ReactNode;
}

/**
 * 快捷回复 / 筛选芯片。以按钮渲染，带 `aria-pressed` 供读屏识别选中态。
 */
export default function Chip({
  active,
  className = "",
  children,
  type = "button",
  ...rest
}: ChipProps): JSX.Element {
  return (
    <button
      type={type}
      className={`chip${active ? " active" : ""}${className ? ` ${className}` : ""}`}
      aria-pressed={active === undefined ? undefined : active}
      {...rest}
    >
      {children}
    </button>
  );
}
