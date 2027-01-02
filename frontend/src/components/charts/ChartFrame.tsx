import type { ReactNode } from "react";
import "./charts.css";
import { clamp, usePrefersReducedMotion } from "./chartUtils";

export interface ChartTipRow {
  label: string;
  value: string;
  color?: string;
  muted?: boolean;
}

export interface ChartTipContent {
  title: string;
  subtitle?: string;
  rows?: ChartTipRow[];
  note?: string;
}

export interface ChartTooltipState extends ChartTipContent {
  /** 提示锚点的 SVG 坐标（viewBox 坐标系） */
  x: number;
  y: number;
}

export interface ChartFrameProps {
  ariaLabel: string;
  viewBoxWidth: number;
  viewBoxHeight: number;
  reducedMotion?: boolean;
  isEmpty?: boolean;
  emptyText?: string;
  tooltip?: ChartTooltipState | null;
  className?: string;
  children?: ReactNode;
}

/**
 * 图表统一外壳：固定输出 role="img" + 中文 aria-label、空数据优雅占位、
 * 悬浮/聚焦中文 Tooltip；SVG 本体保持纯 SVG 渲染。
 */
export default function ChartFrame({
  ariaLabel,
  viewBoxWidth,
  viewBoxHeight,
  reducedMotion,
  isEmpty = false,
  emptyText,
  tooltip,
  className,
  children,
}: ChartFrameProps) {
  const prefersReduced = usePrefersReducedMotion();
  const reduced = reducedMotion ?? prefersReduced;
  const classes = ["chart", isEmpty ? "chart--empty" : "", className ?? ""].filter(Boolean).join(" ");
  const tipLeft = tooltip ? clamp((tooltip.x / Math.max(1, viewBoxWidth)) * 100, 10, 90) : 50;
  const tipTop = tooltip ? clamp((tooltip.y / Math.max(1, viewBoxHeight)) * 100, 6, 96) : 50;
  return (
    <figure className={classes} role="img" aria-label={ariaLabel} data-motion={reduced ? "reduced" : "full"}>
      {isEmpty ? (
        <div className="chart-empty">{emptyText || "暂无数据"}</div>
      ) : (
        <>
          <svg
            className="chart-svg"
            viewBox={`0 0 ${viewBoxWidth} ${viewBoxHeight}`}
            preserveAspectRatio="xMidYMid meet"
            focusable="false"
          >
            {children}
          </svg>
          {tooltip ? (
            <div
              className="chart-tip"
              role="status"
              aria-live="polite"
              data-chart-tooltip="true"
              style={{ left: `${tipLeft}%`, top: `${tipTop}%` }}
            >
              <div className="chart-tip-title">{tooltip.title}</div>
              {tooltip.subtitle ? <div className="chart-tip-sub">{tooltip.subtitle}</div> : null}
              {tooltip.rows && tooltip.rows.length ? (
                <div className="chart-tip-rows">
                  {tooltip.rows.map((row, index) => (
                    <div className="chart-tip-row" key={`${row.label}-${index}`}>
                      <span className="chart-tip-row-label">
                        {row.color ? (
                          <i className="chart-tip-swatch" style={{ background: row.color }} aria-hidden="true" />
                        ) : null}
                        {row.label}
                      </span>
                      <span className="chart-tip-row-value">{row.value}</span>
                    </div>
                  ))}
                </div>
              ) : null}
              {tooltip.note ? <div className="chart-tip-note">{tooltip.note}</div> : null}
            </div>
          ) : null}
        </>
      )}
    </figure>
  );
}
