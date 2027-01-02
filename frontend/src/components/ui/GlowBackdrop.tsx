import type { JSX } from "react";

export interface GlowBackdropProps {
  className?: string;
}

/**
 * 首屏呼吸光场：三枚低对比慢飘光团（14s/17s/19s alternate）。
 * 仅用于首屏（每屏唯一「哇」点）；reduced-motion 下由 global.css 关闭动画并保留静态柔光。
 */
export default function GlowBackdrop({ className = "" }: GlowBackdropProps): JSX.Element {
  return (
    <div className={`glow${className ? ` ${className}` : ""}`} aria-hidden="true">
      <i />
      <i />
      <i />
    </div>
  );
}
