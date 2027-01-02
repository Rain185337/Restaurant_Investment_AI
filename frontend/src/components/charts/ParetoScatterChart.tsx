import { useState } from "react";
import type { RankingCandidate, SiteRankingResult } from "@/types/api";
import ChartFrame, { type ChartTooltipState } from "./ChartFrame";
import {
  CHART_COLORS,
  GATE_STATUS_COLORS,
  GATE_STATUS_LABELS,
  buildDomain,
  formatMoney,
  formatMoneyCompact,
  formatNumber,
  formatPercentFromRatio,
  scaleLinear,
  toFiniteNumber,
  truncateText,
  usePrefersReducedMotion,
} from "./chartUtils";

export interface ParetoScatterChartProps {
  /** CalcScreenResponse.ranking（SiteRankingResult） */
  ranking?: SiteRankingResult | null;
  /** 扁平均值数组：可直接传 RankingCandidate[] */
  candidates?: RankingCandidate[] | null;
  height?: number;
  ariaLabel?: string;
  emptyText?: string;
  className?: string;
}

interface ParetoPoint {
  id: string;
  label: string;
  rank: number;
  x: number;
  y: number;
  score: number | null;
  gateStatus: string;
  gateLabel: string;
  pareto: boolean;
  lossProb: number | null;
  riskCodes: string[];
}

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

function resolveFrontierIds(ranking: SiteRankingResult | null | undefined): Set<string> {
  const ids = new Set<string>();
  if (!ranking || typeof ranking !== "object") return ids;
  const record = ranking as unknown as Record<string, unknown>;
  const frontier = record.pareto_frontier;
  if (Array.isArray(frontier)) {
    frontier.forEach((item) => {
      if (typeof item === "string" && item) ids.add(item);
    });
  }
  const frontierCandidates = record.pareto_frontier_candidates;
  if (Array.isArray(frontierCandidates)) {
    frontierCandidates.forEach((item) => {
      if (item && typeof item === "object") {
        const id = (item as Record<string, unknown>).candidate_id;
        if (typeof id === "string" && id) ids.add(id);
      }
    });
  }
  return ids;
}

const LEGEND_ITEMS: Array<{ color: string; label: string }> = [
  { color: GATE_STATUS_COLORS.green_conditional, label: "条件式通过" },
  { color: GATE_STATUS_COLORS.blue_verify_first, label: "前置核实" },
  { color: GATE_STATUS_COLORS.amber_negotiate, label: "可谈判优化" },
  { color: GATE_STATUS_COLORS.red_blocked, label: "红线拦截" },
  { color: CHART_COLORS.ink, label: "★ 帕累托前沿" },
];

export default function ParetoScatterChart({
  ranking,
  candidates,
  height,
  ariaLabel,
  emptyText,
  className,
}: ParetoScatterChartProps) {
  const reduced = usePrefersReducedMotion();
  const raw = resolveCandidates(ranking, candidates);
  const frontierIds = resolveFrontierIds(ranking);
  const points: ParetoPoint[] = raw
    .filter((item): item is RankingCandidate => Boolean(item) && typeof item === "object")
    .map((item, index) => {
      const id = String(item.candidate_id || `candidate-${index + 1}`);
      const label = item.label || item.site_name || id;
      const gateStatus = item.gate_status || "blue_verify_first";
      const gateLabel = item.gate_label || GATE_STATUS_LABELS[gateStatus] || gateStatus;
      const pareto =
        Boolean(item.is_pareto_optimal || item.pareto_optimal) || frontierIds.has(id);
      const riskCodes = Array.isArray(item.risk_codes) ? item.risk_codes.map(String) : [];
      return {
        id,
        label,
        rank: toFiniteNumber(item.rank) ?? index + 1,
        x: toFiniteNumber(item.initial_investment) ?? 0,
        y: toFiniteNumber(item.monthly_net_profit) ?? 0,
        score: toFiniteNumber(item.score),
        gateStatus,
        gateLabel,
        pareto,
        lossProb: toFiniteNumber(item.first_year_loss_prob),
        riskCodes,
      };
    });
  const hasData = points.length > 0;
  const [tooltip, setTooltip] = useState<ChartTooltipState | null>(null);

  const width = 640;
  const chartHeight = Math.max(300, Math.round(toFiniteNumber(height) ?? 380));
  const marginLeft = 64;
  const marginRight = 24;
  const marginTop = 26;
  const marginBottom = 76;
  const plotLeft = marginLeft;
  const plotRight = width - marginRight;
  const plotTop = marginTop;
  const plotBottom = chartHeight - marginBottom;

  const xDomain = buildDomain(points.map((point) => point.x), { count: 4, padRatio: 0.12 });
  const yDomain = buildDomain(points.map((point) => point.y), {
    includeZero: true,
    count: 4,
    padRatio: 0.12,
  });
  const xScale = (value: number) => scaleLinear(value, xDomain.min, xDomain.max, plotLeft, plotRight);
  const yScale = (value: number) => scaleLinear(value, yDomain.min, yDomain.max, plotBottom, plotTop);
  const zeroY = yScale(0);
  const frontierCount = points.filter((point) => point.pareto).length;
  const orderedPoints = [...points].sort((a, b) => Number(a.pareto) - Number(b.pareto));

  const openTooltip = (point: ParetoPoint, cx: number, cy: number) => {
    const rows: NonNullable<ChartTooltipState["rows"]> = [
      { label: "初始投入", value: formatMoney(point.x) },
      { label: "稳态月净利", value: formatMoney(point.y) },
    ];
    if (point.lossProb !== null) {
      rows.push({ label: "首年亏损概率", value: formatPercentFromRatio(point.lossProb, 1) });
    }
    if (point.score !== null) {
      rows.push({ label: "综合分", value: formatNumber(point.score, 1) });
    }
    rows.push({ label: "帕累托前沿", value: point.pareto ? "是 ★" : "否" });
    setTooltip({
      x: cx,
      y: cy,
      title: `#${point.rank} ${point.label}`,
      subtitle: `门禁：${point.gateLabel}`,
      rows,
      note: "★ 表示帕累托前沿；颜色表示三层决策门禁状态。",
    });
  };

  const computedAria = hasData
    ? `多候选点位帕累托散点图（初始投入 vs 稳态月净利）：共 ${points.length} 个候选点，${frontierCount} 个位于帕累托前沿；${points
        .slice()
        .sort((a, b) => a.rank - b.rank)
        .map(
          (point) =>
            `#${point.rank} ${point.label}（${point.gateLabel}，初始投入 ${formatMoneyCompact(
              point.x,
            )}，月净利 ${formatMoneyCompact(point.y)}${point.pareto ? "，★ 帕累托前沿" : ""}）`,
        )
        .join("、")}`
    : "多候选点位帕累托散点图：暂无候选点位数据";

  let legendX = plotLeft;
  const legendY = chartHeight - 12;

  return (
    <ChartFrame
      ariaLabel={ariaLabel || computedAria}
      viewBoxWidth={width}
      viewBoxHeight={chartHeight}
      reducedMotion={reduced}
      isEmpty={!hasData}
      emptyText={emptyText || "暂无候选点位筛选结果"}
      tooltip={tooltip}
      className={className}
    >
      {/* 网格与坐标轴 */}
      {yDomain.ticks.map((tick) => {
        const y = yScale(tick);
        return (
          <g key={`py-${tick}`}>
            <line x1={plotLeft} x2={plotRight} y1={y} y2={y} className="chart-grid-line" />
            <text x={plotLeft - 8} y={y + 3.5} textAnchor="end" className="chart-tick chart-num">
              {formatMoneyCompact(tick)}
            </text>
          </g>
        );
      })}
      {xDomain.ticks.map((tick) => {
        const x = xScale(tick);
        return (
          <g key={`px-${tick}`}>
            <line x1={x} x2={x} y1={plotTop} y2={plotBottom} className="chart-grid-line" />
            <text x={x} y={plotBottom + 17} textAnchor="middle" className="chart-tick chart-num">
              {formatMoneyCompact(tick)}
            </text>
          </g>
        );
      })}
      <line x1={plotLeft} x2={plotRight} y1={plotBottom} y2={plotBottom} className="chart-axis-line" />
      {yDomain.min <= 0 && yDomain.max >= 0 ? (
        <line x1={plotLeft} x2={plotRight} y1={zeroY} y2={zeroY} className="chart-zero-line" />
      ) : null}

      <text x={plotLeft} y={plotBottom + 36} className="chart-axis-title">
        横轴：初始投入（元，越左越好）｜纵轴：稳态月净利（元/月，越上越好）
      </text>

      {/* 图例 */}
      {LEGEND_ITEMS.map((item) => {
        const currentX = legendX;
        const isParetoLegend = item.label.startsWith("★");
        legendX += 14 + item.label.length * (isParetoLegend ? 8.5 : 11) + 14;
        return (
          <g key={item.label}>
            {isParetoLegend ? null : (
              <circle cx={currentX + 4} cy={legendY - 3} r={4} fill={item.color} />
            )}
            <text
              x={isParetoLegend ? currentX : currentX + 12}
              y={legendY}
              className="chart-tick"
              fill={isParetoLegend ? CHART_COLORS.ink : undefined}
              fontWeight={isParetoLegend ? 600 : 400}
            >
              {item.label}
            </text>
          </g>
        );
      })}

      {/* 散点 */}
      {orderedPoints.map((point, index) => {
        const cx = xScale(point.x);
        const cy = yScale(point.y);
        const color = GATE_STATUS_COLORS[point.gateStatus] ?? CHART_COLORS.muted;
        const labelText = `#${point.rank} ${truncateText(point.label, 7)}`;
        return (
          <g
            key={point.id}
            data-pareto-point={point.id}
            data-pareto={point.pareto ? "true" : "false"}
            className={reduced ? undefined : "chart-fade"}
            style={reduced ? undefined : { animationDelay: `${index * 45}ms` }}
          >
            {point.pareto ? (
              <>
                <circle cx={cx} cy={cy} r={9} fill={color} fillOpacity={0.14} />
                <text
                  x={cx}
                  y={cy + 5.5}
                  textAnchor="middle"
                  fontSize={18}
                  fontWeight={700}
                  fill={color}
                  stroke="#fff"
                  strokeWidth={0.8}
                >
                  ★
                </text>
              </>
            ) : (
              <circle cx={cx} cy={cy} r={6} fill={color} stroke="#fff" strokeWidth={1.5} />
            )}
            <text
              x={cx}
              y={cy - 13}
              textAnchor="middle"
              className="chart-tick chart-num"
              fontSize={10}
              fontWeight={point.pareto ? 600 : 400}
              fill={point.pareto ? CHART_COLORS.ink : CHART_COLORS.muted}
            >
              {labelText}
            </text>
            <circle
              className="chart-point"
              cx={cx}
              cy={cy}
              r={12}
              fill="transparent"
              tabIndex={0}
              aria-label={`#${point.rank} ${point.label}：${point.gateLabel}，初始投入 ${formatMoney(
                point.x,
              )}，稳态月净利 ${formatMoney(point.y)}，${
                point.pareto ? "帕累托前沿" : "非帕累托前沿"
              }`}
              onMouseEnter={() => openTooltip(point, cx, cy)}
              onFocus={() => openTooltip(point, cx, cy)}
              onMouseLeave={(event) => {
                if (typeof document !== "undefined" && document.activeElement === event.currentTarget) return;
                setTooltip(null);
              }}
              onBlur={() => setTooltip(null)}
            />
          </g>
        );
      })}
    </ChartFrame>
  );
}
