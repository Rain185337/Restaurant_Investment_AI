/**
 * F4 纯 SVG 图表套件统一出口（11 个中文交互图表）。
 * 所有图表零外部图表库依赖，支持空数据 / 全零 / 负值边界与 prefers-reduced-motion。
 */
export { default as CashflowTimelineChart } from "./CashflowTimelineChart";
export type {
  CashflowScenarioProfits,
  CashflowSeriesInput,
  CashflowTimelineChartProps,
} from "./CashflowTimelineChart";

export { default as ScenarioBarChart } from "./ScenarioBarChart";
export type { ScenarioBarChartProps, ScenarioBarDatum } from "./ScenarioBarChart";

export { default as HourlyTrafficChart } from "./HourlyTrafficChart";
export type { HourlyTrafficChartProps } from "./HourlyTrafficChart";

export { default as DailyTrafficChart } from "./DailyTrafficChart";
export type { DailyTrafficChartProps } from "./DailyTrafficChart";

export { default as DistributionBarChart } from "./DistributionBarChart";
export type { DistributionBarChartProps } from "./DistributionBarChart";

export { default as TgiChart } from "./TgiChart";
export type { TgiChartProps } from "./TgiChart";

export { default as TornadoChart } from "./TornadoChart";
export type { TornadoChartProps, TornadoMetricKey } from "./TornadoChart";

export { default as MonteCarloHistChart } from "./MonteCarloHistChart";
export type {
  MonteCarloHistBucket,
  MonteCarloHistChartProps,
  MonteCarloHistKind,
  MonteCarloHistSeries,
} from "./MonteCarloHistChart";

export { default as ParetoScatterChart } from "./ParetoScatterChart";
export type { ParetoScatterChartProps } from "./ParetoScatterChart";

export { default as RankingRadarChart, RADAR_DIMENSIONS } from "./RankingRadarChart";
export type { RadarDimension, RankingRadarChartProps } from "./RankingRadarChart";

export { default as WaterfallChart } from "./WaterfallChart";
export type { WaterfallChartProps } from "./WaterfallChart";

export { default as ChartFrame } from "./ChartFrame";
export type {
  ChartFrameProps,
  ChartTipContent,
  ChartTipRow,
  ChartTooltipState,
} from "./ChartFrame";

export {
  CHART_COLORS,
  DAY_TYPE_LABELS,
  GATE_STATUS_COLORS,
  GATE_STATUS_LABELS,
  TORNADO_METRIC_LABELS,
  buildDomain,
  clamp,
  formatIndexValue,
  formatMetricValue,
  formatMoney,
  formatMoneyAxis,
  formatMoneyCompact,
  formatMonths,
  formatNumber,
  formatPercentFromRatio,
  formatPercentValue,
  formatSignedMoney,
  metricLabel,
  metricTitle,
  normalizeDistribution,
  toFiniteNumber,
  truncateText,
  usePrefersReducedMotion,
} from "./chartUtils";
export type { Domain, NormalizedDatum } from "./chartUtils";
