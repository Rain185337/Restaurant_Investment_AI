import { useState } from "react";
import type { RankingCandidate, SiteRankingResult } from "@/types/api";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  clamp,
  formatNumber,
  polygonPoints,
  toFiniteNumber,
  truncateText,
  usePrefersReducedMotion,
} from "./chartUtils";

export interface RadarDimension {
  key: string;
  label: string;
}

export const RADAR_DIMENSIONS: RadarDimension[] = [
  { key: "payback_speed", label: "回本速度" },
  { key: "downside_safety", label: "下行安全" },
  { key: "location_fit", label: "位置契合" },
  { key: "capital_efficiency", label: "资金效率" },
];

export interface RankingRadarChartProps {
  /** CalcScreenResponse.ranking（SiteRankingResult） */
  ranking?: SiteRankingResult | null;
  /** 扁平均值数组：可直接传 RankingCandidate[] */
  candidates?: RankingCandidate[] | null;
  /** 取前 N 名（默认 3） */
  topN?: number;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
}

interface RadarCandidate {
  id: string;
  label: string;
  rank: number;
  score: number | null;
  color: string;
  values: number[];
}

const RADAR_COLORS = [CHART_COLORS.ink, CHART_COLORS.ok, CHART_COLORS.accent, CHART_COLORS.blue];

function resolveCandidates(
  ranking: SiteRankingResult | null | undefined,
  candidates: RankingCandidate[] | null | undefined,
): RankingCandidate[] {
  if (Array.isArray(candidates) && candidates.length) return candidates;
  if (!ranking || typeof ranking !== "object") return [];
  const record = ranking as unknown as Record<string, unknown>;
  const fromRanking = record.ranking;
  if (Array.isArray(fromRanking) && fromRanking.length) return fromRanking as RankingCandidate[];
  if (Array.isArray(ranking.candidates) && ranking.candidates.length) return ranking.candidates;
  return [];
}

export default function RankingRadarChart({
  ranking,
  candidates,
  topN = 3,
  height,
  ariaLabel,
  emptyText,
  className,
}: RankingRadarChartProps) {
  const reduced = usePrefersReducedMotion();
  const raw = resolveCandidates(ranking, candidates);
  const sorted = raw
    .filter((item): item is RankingCandidate => Boolean(item) && typeof item === "object")
    .slice()
    .sort((a, b) => {
      const rankA = toFiniteNumber(a.rank);
      const rankB = toFiniteNumber(b.rank);
      if (rankA !== null && rankB !== null) return rankA - rankB;
      const scoreA = toFiniteNumber(a.score) ?? -Infinity;
      const scoreB = toFiniteNumber(b.score) ?? -Infinity;
      return scoreB - scoreA;
    });
  const limitRaw = toFiniteNumber(topN);
  const limit = Math.max(1, Math.round(limitRaw ?? 3));
  const top: RadarCandidate[] = sorted.slice(0, limit).map((item, index) => {
    const dims = item.dimensions && typeof item.dimensions === "object" ? item.dimensions : {};
    const id = String(item.candidate_id || `candidate-${index + 1}`);
    const label = item.label || item.site_name || id;
    return {
      id,
      label,
      rank: toFiniteNumber(item.rank) ?? index + 1,
      score: toFiniteNumber(item.score),
      color: RADAR_COLORS[index % RADAR_COLORS.length],
      values: RADAR_DIMENSIONS.map((dim) => clamp(toFiniteNumber(dims[dim.key]) ?? 0, 0, 100)),
    };
  });
  const hasData = top.length > 0;
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const width = 480;
  const legendRowHeight = 21;
  const chartHeight = Math.max(320, Math.round(toFiniteNumber(height) ?? 324 + top.length * legendRowHeight + 10));
  const cx = width / 2;
  const cy = clamp(chartHeight * 0.42, 136, 172);
  const radius = 98;
  const legendStartY = Math.min(
    chartHeight - top.length * legendRowHeight - 10,
    cy + radius + 62,
  );

  const vertices = (values: number[], scale: number): Array<[number, number]> => [
    [cx, cy - scale * (values[0] / 100)],
    [cx + scale * (values[1] / 100), cy],
    [cx, cy + scale * (values[2] / 100)],
    [cx - scale * (values[3] / 100), cy],
  ];

  const openTooltip = (candidate: RadarCandidate, dimIndex: number, x: number, y: number) => {
    const dim = RADAR_DIMENSIONS[dimIndex];
    const value = candidate.values[dimIndex];
    setTooltip({
      x,
      y,
      title: `#${candidate.rank} ${candidate.label}`,
      subtitle: `维度：${dim.label}`,
      rows: [
        { label: `${dim.label}得分`, value: `${formatNumber(value, 1)} / 100`, color: candidate.color },
        {
          label: "综合分",
          value: candidate.score !== null ? formatNumber(candidate.score, 1) : "—",
        },
      ],
      note: "四维评分均为 0–100 分制，越高越好；雷达图展示 TOP 候选点对比。",
    });
  };

  const dimLabels: Array<{ x: number; y: number; anchor: "start" | "middle" | "end" }> = [
    { x: cx, y: cy - radius - 14, anchor: "middle" },
    { x: cx + radius + 10, y: cy + 4, anchor: "start" },
    { x: cx, y: cy + radius + 20, anchor: "middle" },
    { x: cx - radius - 10, y: cy + 4, anchor: "end" },
  ];

  const computedAria = hasData
    ? `TOP ${top.length} 候选点四维评分雷达图（回本速度、下行安全、位置契合、资金效率，0–100 分）：${top
        .map(
          (candidate) =>
            `#${candidate.rank} ${candidate.label} 综合分 ${
              candidate.score !== null ? formatNumber(candidate.score, 1) : "—"
            }，${RADAR_DIMENSIONS.map(
              (dim, index) => `${dim.label} ${formatNumber(candidate.values[index], 1)}`,
            ).join("、")}`,
        )
        .join("；")}`
    : "TOP 候选点四维评分雷达图：暂无候选点位数据";

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无候选点位评分数据"}
      tooltip={tooltip}
      className={className}
    >
      {/* 网格环与轴线 */}
      {[0.25, 0.5, 0.75, 1].map((fraction) => {
        const points: Array<[number, number]> = [
          [cx, cy - radius * fraction],
          [cx + radius * fraction, cy],
          [cx, cy + radius * fraction],
          [cx - radius * fraction, cy],
        ];
        return (
          <polygon
            key={`ring-${fraction}`}
            points={polygonPoints(points)}
            fill="none"
            stroke={fraction === 1 ? "rgba(10, 10, 11, 0.24)" : CHART_COLORS.grid}
            strokeWidth={fraction === 1 ? 1.2 : 1}
          />
        );
      })}
      {[0, 1, 2, 3].map((axis) => {
        const target: [number, number] = [
          axis === 0 ? cx : axis === 1 ? cx + radius : axis === 2 ? cx : cx - radius,
          axis === 1 || axis === 3 ? cy : axis === 0 ? cy - radius : cy + radius,
        ];
        return (
          <line
            key={`axis-${axis}`}
            x1={cx}
            y1={cy}
            x2={target[0]}
            y2={target[1]}
            className="chart-grid-line"
          />
        );
      })}
      <text x={cx + 5} y={cy - radius + 4} className="chart-tick chart-num" fontSize={9}>
        100
      </text>
      <text x={cx + 5} y={cy - radius * 0.5 + 3} className="chart-tick chart-num" fontSize={9}>
        50
      </text>

      {/* 维度名称 */}
      {RADAR_DIMENSIONS.map((dim, index) => (
        <text
          key={dim.key}
          x={dimLabels[index].x}
          y={dimLabels[index].y}
          textAnchor={dimLabels[index].anchor}
          className="chart-label"
          fontWeight={600}
          fontSize={12}
        >
          {dim.label}
        </text>
      ))}

      {/* 候选点多边形 */}
      {top.map((candidate, index) => {
        const points = vertices(candidate.values, radius);
        return (
          <polygon
            key={`poly-${candidate.id}`}
            points={polygonPoints(points)}
            fill={candidate.color}
            fillOpacity={0.12}
            stroke={candidate.color}
            strokeWidth={2}
            strokeLinejoin="round"
            className={reduced ? undefined : "chart-fade"}
            style={reduced ? undefined : { animationDelay: `${index * 90}ms` }}
            data-chart-anim={reduced ? undefined : "fade"}
            data-radar-candidate={candidate.id}
          />
        );
      })}

      {/* 顶点与悬浮热区 */}
      {top.map((candidate) => {
        const points = vertices(candidate.values, radius);
        return (
          <g key={`points-${candidate.id}`}>
            {points.map(([x, y], dimIndex) => (
              <g key={`${candidate.id}-${dimIndex}`}>
                <circle cx={x} cy={y} r={3.6} fill={candidate.color} stroke="#fff" strokeWidth={1.5} />
                <circle
                  className="chart-point"
                  cx={x}
                  cy={y}
                  r={10}
                  fill="transparent"
                  tabIndex={0}
                  aria-label={`#${candidate.rank} ${candidate.label}：${RADAR_DIMENSIONS[dimIndex].label} ${formatNumber(
                    candidate.values[dimIndex],
                    1,
                  )} 分`}
                  onMouseEnter={() => openTooltip(candidate, dimIndex, x, y)}
                  onFocus={() => openTooltip(candidate, dimIndex, x, y)}
                  onMouseLeave={(event) => {
                    if (typeof document !== "undefined" && document.activeElement === event.currentTarget) return;
                    setTooltip(null);
                  }}
                  onBlur={() => setTooltip(null)}
                />
              </g>
            ))}
          </g>
        );
      })}

      {/* 图例 */}
      {top.map((candidate, index) => {
        const legendY = legendStartY + index * legendRowHeight;
        const text = `#${candidate.rank} ${truncateText(candidate.label, 10)} · 综合分 ${
          candidate.score !== null ? formatNumber(candidate.score, 1) : "—"
        }`;
        return (
          <g key={`legend-${candidate.id}`} data-radar-legend={candidate.id}>
            <line
              x1={84}
              x2={106}
              y1={legendY - 4}
              y2={legendY - 4}
              stroke={candidate.color}
              strokeWidth={3}
              strokeLinecap="round"
            />
            <circle cx={95} cy={legendY - 4} r={3} fill={candidate.color} />
            <text x={114} y={legendY} className="chart-tick" fill={CHART_COLORS.ink} fontSize={11.5}>
              {text}
            </text>
          </g>
        );
      })}
    </ChartFrame>
  );
}
