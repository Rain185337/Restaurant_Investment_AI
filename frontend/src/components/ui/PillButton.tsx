import type { ButtonHTMLAttributes, JSX, ReactNode } from "react";
import "./ui.css";

export interface PillButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** primary = 黑药丸（全页唯一重物）；secondary = 白底描边 */
  variant?: "primary" | "secondary";
  size?: "md" | "sm";
  /** 加载态：显示 spinner 并阻止重复点击 */
  loading?: boolean;
  children?: ReactNode;
  leading?: ReactNode;
}

/**
 * 药丸按钮：全站唯一主操作样式。默认 `type="button"`，键盘 Enter/Space 可触发。
 */
export default function PillButton({
  variant = "primary",
  size = "md",
  loading = false,
  disabled = false,
  className = "",
  children,
  leading,
  type = "button",
  ...rest
}: PillButtonProps): JSX.Element {
  const classes = [
    "pill",
    variant === "primary" ? "primary" : "",
    size === "sm" ? "sm" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <button
      type={type}
      className={classes}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? <span className="spinner" aria-hidden="true" /> : leading}
      {children}
    </button>
  );
}
