/**
 * 报告阅读区：报告头与动作栏 + 左侧 Sticky 目录（Scroll-Spy）+ 右侧结构化章节。
 * 所有数字与章节内容均来自 POST /reports/build 返回的 ReportData，不在前端重算财务口径。
 */
import { Fragment, type JSX, type ReactNode } from "react";
import {
  Banner,
  Collapsible,
  DataTable,
  MetricCard,
  PillButton,
  Tag,
  type DataTableColumn,
} from "@/components/ui";
import {
  ComparisonPanel,
  DecisionGateBanner,
  ProfileRulesTable,
} from "@/components/shared";
import {
  CashflowTimelineChart,
  MonteCarloHistChart,
  ParetoScatterChart,
  RankingRadarChart,
  WaterfallChart,
} from "@/components/charts";
import { useReveal, useScrollSpy } from "@/hooks";
import type { ReportState } from "@/store/workspace";
import type {
  ActualAttribution,
  CashflowTimelineResult,
  ComparisonResult,
  DecisionGate,
  MonteCarloResult,
  ReportSection as ReportSectionData,
  SiteRankingResult,
} from "@/types/api";
import { DISCLAIMER_BANNER } from "@/utils/compliance";
import {
  DASH,
  formatCalibration,
  formatDateTime,
  formatMoney,
  formatMonth,
  formatNumber,
  formatPeople,
  formatPercent,
  formatRuleValue,
  formatSeverity,
  formatSourceKind,
  formatSourceLabel,
  severityTone,
  sourceKindTone,
} from "@/utils/format";
import "./report.css";

type AnyRecord = Record<string, any>;

export interface ReportBadges {
  mock: string;
  live: string;
  index_note: string;
  disclaimer: string;
}

export interface ReportReaderProps {
  reportState: ReportState;
  badges: ReportBadges;
  paramFieldLabels?: Record<string, string>;
  comparison?: ComparisonResult | null;
  downloading?: boolean;
  onDownload: () => void;
  onCopy: () => void;
  onNavigateHistory: () => void;
}

function isRecord(value: unknown): value is AnyRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function numOf(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function textOf(value: unknown, fallback: string = DASH): string {
  if (value === null || value === undefined) return fallback;
  const text = String(value).trim();
  return text || fallback;
}

function moneyOf(value: unknown): string {
  return formatMoney(numOf(value));
}

function pctOf(value: unknown): string {
  return formatPercent(numOf(value));
}

function monthsOf(value: unknown): string {
  const num = numOf(value);
  return num === null ? "不可回本" : `${formatNumber(num, 1)} 个月`;
}

/* ------------------------------------------------------------------ */
/* 通用小组件                                                          */
/* ------------------------------------------------------------------ */

interface SimpleTableProps {
  headers: string[];
  rows: ReactNode[][];
  caption?: string;
  note?: ReactNode;
  emptyText?: string;
}

function SimpleTable({ headers, rows, caption, note, emptyText = "暂无数据" }: SimpleTableProps): JSX.Element {
  const tableRows: AnyRecord[] = rows.map((cells, index) => {
    const record: AnyRecord = { __key: index };
    cells.forEach((cell, cellIndex) => {
      record[`c${cellIndex}`] = cell;
    });
    return record;
  });
  const columns: DataTableColumn<AnyRecord>[] = headers.map((header, cellIndex) => ({
    key: `c${cellIndex}`,
    header,
    render: (row) => row[`c${cellIndex}`] ?? DASH,
  }));
  return (
    <div className="report-table-block">
      <DataTable
        columns={columns}
        rows={tableRows}
        rowKey={(row) => row.__key}
        caption={caption}
        emptyText={emptyText}
      />
      {note ? <p className="report-table-note muted">{note}</p> : null}
    </div>
  );
}

interface ReportSectionProps {
  id: string;
  title?: ReactNode;
  hint?: ReactNode;
  index: number;
  framed?: boolean;
  children: ReactNode;
}

function ReportSection({
  id,
  title,
  hint,
  index,
  framed = true,
  children,
}: ReportSectionProps): JSX.Element {
  const reveal = useReveal<HTMLElement>({ index, stagger: 60 });
  return (
    <section
      id={id}
      ref={reveal.ref}
      data-reveal="true"
      className={`report-section${framed ? " card" : " report-section-bare"}${
        reveal.attrs.className ? ` ${reveal.attrs.className}` : ""
      }`}
      style={reveal.attrs.style}
    >
      {title ? (
        <header className="report-section-head">
          <h3 className="report-section-title">{title}</h3>
          {hint ? <span className="report-section-hint muted">{hint}</span> : null}
        </header>
      ) : null}
      <div className="report-section-body">{children}</div>
    </section>
  );
}

interface SectionEntry {
  id: string;
  label: string;
  node: ReactNode;
}

interface ParsedKpi {
  text?: string;
  value?: number;
  prefix?: string;
  unit?: string;
  decimals: number;
}

function parseKpiMetric(metric: AnyRecord): ParsedKpi {
  const raw = textOf(metric?.value, "");
  const unit = textOf(metric?.unit, "");
  const clean = raw.replace(/,/g, "");
  if (/^-?\d+(\.\d+)?$/.test(clean)) {
    const numeric = Number(clean);
    const decimals = (clean.split(".")[1] || "").length;
    const isMoney = unit.startsWith("元");
    let tail: string | undefined;
    if (isMoney) {
      const rest = unit.replace(/^元/, "");
      tail = rest === "/月" ? "/月" : undefined;
    } else if (unit === "个月") {
      tail = " 个月";
    } else if (unit) {
      tail = ` ${unit}`;
    }
    return {
      value: numeric,
      prefix: isMoney ? "¥" : undefined,
      unit: tail,
      decimals,
    };
  }
  const text = raw ? `${raw}${unit && !raw.includes(unit) ? ` ${unit}` : ""}` : DASH;
  return { text, decimals: 0 };
}

/* ------------------------------------------------------------------ */
/* 报告阅读区                                                          */
/* ------------------------------------------------------------------ */

export default function ReportReader({
  reportState,
  badges,
  paramFieldLabels,
  comparison,
  downloading = false,
  onDownload,
  onCopy,
  onNavigateHistory,
}: ReportReaderProps): JSX.Element {
  const { report, filename, sourceLabel, calibration } = reportState;
  const meta: AnyRecord = report.meta || {};
  const markdown = reportState.markdown || report.markdown || "";
  const effectiveCalibration = calibration || "";
  const defaultsUsed =
    reportState.defaultsUsed !== null && reportState.defaultsUsed !== undefined
      ? reportState.defaultsUsed
      : typeof meta.defaults_used === "boolean"
        ? (meta.defaults_used as boolean)
        : null;
  const isMock = meta.is_mock === undefined ? true : Boolean(meta.is_mock);
  const disclaimerText = report.disclaimer || badges.disclaimer || DISCLAIMER_BANNER;
  const calibrationText = effectiveCalibration
    ? formatCalibration(effectiveCalibration)
    : "校准状态未标注";
  const calibrationTone =
    !effectiveCalibration || effectiveCalibration === "uncalibrated" ? "warn" : "info";

  const sections: SectionEntry[] = [];
  const addSection = (
    id: string,
    label: string,
    title: ReactNode,
    content: ReactNode,
    options: { hint?: ReactNode; framed?: boolean } = {},
  ): void => {
    sections.push({
      id,
      label,
      node: (
        <ReportSection
          id={id}
          title={title}
          hint={options.hint}
          index={sections.length}
          framed={options.framed}
        >
          {content}
        </ReportSection>
      ),
    });
  };

  /* ---------------- 1. 关键指标 ---------------- */
  const metrics = report.key_metrics || [];
  const preferredKpiLabels = ["初始投入", "月净利（中性）", "静态回本", "保本日客流"];
  const preferredKpis: AnyRecord[] = [];
  for (const label of preferredKpiLabels) {
    const found = metrics.find((metric) => String(metric.label || "") === label);
    if (found) preferredKpis.push(found as AnyRecord);
  }
  const kpiMetrics: AnyRecord[] = preferredKpis.length
    ? preferredKpis.slice(0, 4)
    : metrics.slice(0, 4);
  const metricRows: ReactNode[][] = metrics.map((metric) => [
    textOf(metric.label),
    textOf(metric.value),
    textOf(metric.unit),
    textOf(metric.source),
  ]);
  const keyMetricRows: ReactNode[][] = reportState.keyMetricsRows?.length
    ? reportState.keyMetricsRows.map((row) => row.map((cell) => textOf(cell)))
    : metricRows;

  const kpiContent = kpiMetrics.length ? (
    <div className="kpis report-kpis">
      {kpiMetrics.map((metric, index) => {
        const parsed = parseKpiMetric(metric);
        return (
          <MetricCard
            key={`${textOf(metric.label, "kpi")}-${index}`}
            label={textOf(metric.label, "指标")}
            text={parsed.text}
            value={parsed.value}
            prefix={parsed.prefix}
            unit={parsed.unit}
            decimals={parsed.decimals}
            detail={metric.source ? textOf(metric.source, "") : undefined}
            countUp={parsed.text === undefined}
          />
        );
      })}
    </div>
  ) : (
    <p className="report-lead">报告未提供关键指标。</p>
  );

  addSection(
    "sec-key-metrics",
    "关键指标",
    "关键指标",
    <>
      {kpiContent}
      <SimpleTable
        headers={["指标", "数值", "单位", "来源"]}
        rows={keyMetricRows}
        caption="关键指标完整来源表"
        emptyText="报告未提供关键指标。"
      />
    </>,
  );

  /* ---------------- 2. 风险清单 ---------------- */
  const risks = report.risks || [];
  const riskCounts = { high: 0, medium: 0, low: 0 };
  for (const risk of risks) {
    const severity = String(risk.severity || "").toLowerCase();
    if (severity === "high") riskCounts.high += 1;
    else if (severity === "medium") riskCounts.medium += 1;
    else if (severity === "low") riskCounts.low += 1;
  }
  const riskRows: ReactNode[][] = risks.map((risk) => [
    <Tag tone={severityTone(risk.severity)} dot>
      {formatSeverity(risk.severity)}
    </Tag>,
    `${risk.title || risk.code || "未命名风险"}${risk.code ? `（${risk.code}）` : ""}`,
    textOf(risk.message),
    textOf(risk.evidence),
    textOf(risk.suggestion),
  ]);
  addSection(
    "sec-risks",
    "风险清单",
    "风险清单",
    <>
      <p className="report-lead">
        共 {risks.length} 条风险，其中高严重级 {riskCounts.high} 条 / 中 {riskCounts.medium} 条 / 低{" "}
        {riskCounts.low} 条。
      </p>
      <SimpleTable
        headers={["严重级", "风险", "说明", "证据", "核实建议"]}
        rows={riskRows}
        caption="风险清单"
        emptyText="报告未识别到风险项。"
      />
    </>,
  );

  /* ---------------- 3. 决策门禁（三层） ---------------- */
  const gate =
    isRecord(meta.decision_gate) && Object.keys(meta.decision_gate).length
      ? meta.decision_gate
      : null;
  if (gate) {
    addSection(
      "sec-decision-gate",
      "决策门禁（三层）",
      undefined,
      <DecisionGateBanner
        gate={gate as DecisionGate}
        title="决策门禁（三层）"
        hint="红线拦截 → 可谈判优化 → 前置核实"
      />,
    );
  }

  /* ---------------- 4. 逆向底线与安全边际 ---------------- */
  const reverseStress =
    isRecord(meta.reverse_stress) && Object.keys(meta.reverse_stress).length
      ? meta.reverse_stress
      : null;
  if (reverseStress) {
    const rentInfo = isRecord(reverseStress.rent) ? reverseStress.rent : {};
    const runwayInfo = isRecord(reverseStress.cash_runway) ? reverseStress.cash_runway : {};
    const stressRatio = numOf(runwayInfo.stress_revenue_ratio) ?? 0.6;
    const targetMonths = numOf(reverseStress.target_payback_months) ?? 0;
    const rentGap = numOf(reverseStress.rent_gap) ?? 0;
    const maxRent = numOf(reverseStress.max_affordable_rent);
    const safetyMargin = numOf(reverseStress.safety_margin_pct);
    const wcRunway = numOf(reverseStress.working_capital_runway_months);
    const budgetRunway = numOf(reverseStress.budget_buffer_runway_months);
    let runwayText = "该压力情景下无月度现金净流出";
    if (wcRunway !== null) {
      runwayText = `${formatNumber(wcRunway, 1)} 个月`;
      if (budgetRunway !== null) runwayText += ` / ${formatNumber(budgetRunway, 1)} 个月`;
    }
    const rows: ReactNode[][] = [
      [
        "目标回本（按风险偏好）",
        `${formatNumber(targetMonths, 0)} 个月`,
        "config/profile_rules.yaml::risks.payback_threshold_months",
      ],
      [
        "最高可承受月租金（含押金联动）",
        maxRent !== null ? `${formatMoney(maxRent)} 元/月` : "即使免租也无法在目标回本内收回投入",
        textOf(rentInfo.note),
      ],
      [
        "需降租金额 / 比例",
        rentGap > 0
          ? `${formatMoney(rentGap)} 元/月（约 ${formatPercent(numOf(reverseStress.rent_cut_pct))}）`
          : "当前租金在目标回本上限内，无需降租",
        "逆向保本闭式解",
      ],
      [
        "目标回本所需最低日客流",
        formatPeople(numOf(reverseStress.required_daily_customers)),
        "目标回本所需日客流公式",
      ],
      [
        "客流安全边际",
        safetyMargin !== null ? `${safetyMargin >= 0 ? "+" : ""}${formatPercent(safetyMargin)}` : DASH,
        "（预估中位日客流 - 保本日客流）÷ 预估中位日客流",
      ],
      [
        `营收压力情景（${formatPercent(stressRatio, 0)}）月净现金流`,
        `${moneyOf(reverseStress.stress_monthly_net_cashflow)} 元/月`,
        `reverse_stress.stress_revenue_ratio（当前 ${stressRatio.toFixed(2)}）`,
      ],
      [
        "低谷期现金存活月数（流动资金 / 含预算缓冲）",
        runwayText,
        "现金存活月数公式",
      ],
    ];
    addSection(
      "sec-reverse-stress",
      "逆向底线与安全边际",
      "逆向底线与安全边际",
      <SimpleTable headers={["指标", "数值", "口径 / 说明"]} rows={rows} caption="逆向底线与安全边际" />,
    );
  }

  /* ---------------- 5. 招商口径核验 ---------------- */
  const claim = isRecord(meta.franchise_claim) ? meta.franchise_claim : null;
  if (claim && claim.provided) {
    const claimRows: ReactNode[][] = [
      ["宣称月营收", `${moneyOf(claim.claimed_monthly_revenue)} 元/月`],
      [
        "相对模型中位 / 高档",
        `${textOf(claim.ratio_vs_base)} 倍 / ${textOf(claim.ratio_vs_high)} 倍`,
      ],
      ["隐含月坪效", `${moneyOf(claim.implied_sales_per_sqm)} 元/㎡·月`],
      [
        "核验结论",
        claim.over_optimistic
          ? "明显偏乐观（触发 CLAIM_OVER_OPTIMISTIC）"
          : "未明显偏离模型区间（仍需实地核实）",
      ],
      ["尽调要求", textOf(claim.due_diligence)],
    ];
    addSection(
      "sec-franchise-claim",
      "招商口径核验",
      "招商口径核验",
      <>
        <SimpleTable headers={["项目", "数值 / 说明"]} rows={claimRows} caption="招商口径核验" />
        {claim.over_optimistic ? (
          <Banner tone="warn" title="宣称口径明显偏乐观">
            请按「尽调要求」核对品牌方直营店真实 POS 流水、租金与实际投入，再决定是否推进。
          </Banner>
        ) : null}
      </>,
    );
  }

  /* ---------------- 6. 概率压力测试（蒙特卡洛） ---------------- */
  const mc = isRecord(meta.monte_carlo) ? meta.monte_carlo : null;
  const mcTrials = mc ? numOf(mc.n_trials) : null;
  if (mc && mcTrials !== null && mcTrials > 0) {
    const recoverableProb =
      numOf(mc.recoverable_prob) ?? Math.max(0, 1 - (numOf(mc.unrecoverable_prob) ?? 0));
    const mcRows: ReactNode[][] = [
      [
        "稳态月净利 P10 / P50 / P90",
        `${moneyOf(mc.profit_p10)} / ${moneyOf(mc.profit_p50)} / ${moneyOf(mc.profit_p90)}`,
      ],
      ["稳态月亏损概率", pctOf(mc.monthly_loss_prob)],
      [
        "首年累计经营利润 P10 / P50 / P90",
        `${moneyOf(mc.first_year_profit_p10)} / ${moneyOf(mc.first_year_profit_p50)} / ${moneyOf(mc.first_year_profit_p90)}`,
      ],
      ["首年累计经营亏损概率", pctOf(mc.first_year_loss_prob)],
      [
        "回本周期 P50 / P90（全样本，月）",
        `${monthsOf(mc.payback_overall_p50)} / ${monthsOf(mc.payback_overall_p90)}`,
      ],
      [
        `回本周期 P50 / P90（仅可回本样本，占比 ${formatPercent(recoverableProb)}，月）`,
        `${monthsOf(mc.payback_p50)} / ${monthsOf(mc.payback_p90)}`,
      ],
      [
        "不可回本概率 / 阈值内回本概率",
        `${pctOf(mc.unrecoverable_prob)} / ${pctOf(mc.payback_within_threshold_prob)}（阈值 ${formatNumber(
          numOf(mc.threshold_months) ?? 0,
          0,
        )} 个月）`,
      ],
      ["首年流动资金击穿概率", pctOf(mc.cash_crunch_prob)],
    ];
    const mcCast = mc as MonteCarloResult;
    addSection(
      "sec-monte-carlo",
      "概率压力测试（蒙特卡洛）",
      "概率压力测试（蒙特卡洛）",
      <>
        <p className="report-lead">
          {formatNumber(mcTrials, 0)} 次模拟（seed={textOf(mc.seed)}）：首年累计经营亏损概率{" "}
          {pctOf(mc.first_year_loss_prob)}；首年流动资金击穿概率 {pctOf(mc.cash_crunch_prob)}；全样本回本周期
          P50/P90 = {monthsOf(mc.payback_overall_p50)} / {monthsOf(mc.payback_overall_p90)}
          （仅可回本样本占比 {formatPercent(recoverableProb)}：{monthsOf(mc.payback_p50)} /{" "}
          {monthsOf(mc.payback_p90)} 个月）。
        </p>
        <SimpleTable
          headers={["概率指标", "结果"]}
          rows={mcRows}
          caption="概率压力测试指标"
          note="模拟概率基于所设输入分布假设，不是真实发生概率，也不构成投资建议。"
        />
        <div className="report-chart-stack">
          <MonteCarloHistChart monteCarlo={mcCast} kind="steady_profit" />
          <MonteCarloHistChart monteCarlo={mcCast} kind="first_year_profit" />
          <MonteCarloHistChart monteCarlo={mcCast} kind="payback" />
        </div>
      </>,
    );
  }

  /* ---------------- 7. 双渠道营收与成本联动（P1-1） ---------------- */
  const channel = isRecord(meta.channel_summary) ? meta.channel_summary : null;
  if (channel && channel.enabled) {
    const levels = isRecord(channel.levels) ? channel.levels : {};
    const baseLevel = isRecord(levels.base) ? levels.base : {};
    const channelRows: ReactNode[][] = [
      [
        "外卖订单占比",
        `${formatPercent(numOf(channel.delivery_share))}（${textOf(channel.delivery_share_source)}）`,
      ],
      [
        "外卖客单价系数",
        `×${formatNumber(numOf(channel.delivery_aov_multiplier) ?? 1, 2)}`,
      ],
      [
        "骑行可达圈（10 分钟）",
        `${textOf(channel.bike_area_km2)} km² → 外卖可达修正 ×${formatNumber(
          numOf(channel.bike_reach_factor) ?? 1,
          3,
        )}`,
      ],
      [
        "日单量（堂食 / 外卖）",
        `${formatNumber(numOf(baseLevel.dine_in_daily_orders), 1)} / ${formatNumber(
          numOf(baseLevel.delivery_daily_orders),
          1,
        )} 单/日`,
      ],
      [
        "月营收（堂食 / 外卖）",
        `${moneyOf(baseLevel.dine_in_monthly_revenue)} / ${moneyOf(baseLevel.delivery_monthly_revenue)}`,
      ],
      [
        "外卖平台佣金率（仅外卖营收）",
        `${formatPercent(numOf(channel.delivery_commission_rate))} × 外卖月营收 ${moneyOf(
          channel.monthly_delivery_revenue,
        )}`,
      ],
      [
        "外卖包材",
        `外卖月单量 ${formatNumber(numOf(channel.monthly_delivery_orders), 0)} 单 × ${formatNumber(
          numOf(channel.packaging_cost_per_order),
          2,
        )} 元/单`,
      ],
    ];
    addSection(
      "sec-channel",
      "双渠道营收与成本联动",
      "双渠道营收与成本联动",
      <SimpleTable
        headers={["项目", "数值 / 口径"]}
        rows={channelRows}
        caption="双渠道营收与成本联动"
        note="平台佣金仅按外卖营收计提；包材 = 固定包材 + 外卖单量 × 单均包材；外卖单量受骑行可达圈调节。"
      />,
    );
  }

  /* ---------------- 8. 实地踩点回填（P1-3） ---------------- */
  const fieldAudit = isRecord(meta.field_audit) ? meta.field_audit : null;
  if (fieldAudit && fieldAudit.provided) {
    const faRows: ReactNode[][] = [];
    const property = isRecord(fieldAudit.property) ? fieldAudit.property : {};
    const labelOf = (item: unknown): string =>
      isRecord(item) ? textOf(item.label ?? item.key, "") : textOf(item, "");
    if (property.provided) {
      if (property.blocked) {
        const violations = Array.isArray(property.violations) ? property.violations : [];
        const text = violations.map(labelOf).filter(Boolean).join("、") || DASH;
        faRows.push([
          "物业硬件核查",
          `不可整改硬伤（一票否决）：${text}（PROPERTY_COMPLIANCE_BLOCK）`,
        ]);
      } else {
        let text = "未触发一票否决";
        const remediable = Array.isArray(property.remediable) ? property.remediable : [];
        const keyRisks = Array.isArray(property.key_risks) ? property.key_risks : [];
        if (remediable.length) {
          text += `；可整改：${remediable.map(labelOf).filter(Boolean).join("、")}`;
        }
        if (keyRisks.length) {
          text += `；关键风险：${keyRisks.map(labelOf).filter(Boolean).join("、")}`;
        }
        faRows.push(["物业硬件核查", text]);
      }
    }
    const micro = isRecord(fieldAudit.micro_exposure) ? fieldAudit.micro_exposure : {};
    if (micro.provided) {
      faRows.push([
        "微观曝光评分",
        `得分 ${textOf(micro.score)} → 修正系数 ${textOf(micro.factor)}`,
      ]);
    }
    const dailyRange = isRecord(fieldAudit.daily_range) ? fieldAudit.daily_range : null;
    const dailyMeta = isRecord(fieldAudit.daily_meta) ? fieldAudit.daily_meta : {};
    if (dailyRange) {
      faRows.push([
        "实地客流校准（field_audit）",
        `${textOf(dailyRange.low)} / ${textOf(dailyRange.base)} / ${textOf(dailyRange.high)} 人/日（${textOf(
          dailyMeta.mode,
        )}）`,
      ]);
    }
    if (!faRows.length) {
      faRows.push(["实地踩点回填", "已回填（未提供可展示项）"]);
    }
    addSection(
      "sec-field-audit",
      "实地踩点回填",
      "实地踩点回填",
      <SimpleTable headers={["项目", "结果"]} rows={faRows} caption="实地踩点回填" />,
    );
  }

  /* ---------------- 9. 淡旺季与爬坡期现金流（P1-1） ---------------- */
  const timeline =
    isRecord(meta.cashflow_timeline) && Object.keys(meta.cashflow_timeline).length
      ? meta.cashflow_timeline
      : null;
  if (timeline) {
    const payback = numOf(timeline.seasonal_payback_month);
    const troughMonth = timeline.trough_month;
    const timelineRows: ReactNode[][] = [
      ["开业月份", `${formatNumber(numOf(timeline.opening_month) ?? 1, 0)} 月`],
      ["季节系数来源", textOf(timeline.seasonality_source)],
      [
        "含爬坡 + 淡旺季累计回本",
        payback !== null ? `${formatNumber(payback, 2)} 个月` : "600 个月内未转正",
      ],
      ["最大累计经营现金缺口", moneyOf(timeline.peak_operating_deficit)],
      [
        "现金流谷底",
        troughMonth !== null && troughMonth !== undefined
          ? `第 ${textOf(troughMonth)} 个经营月（${textOf(timeline.trough_calendar_month)} 月）`
          : "未出现累计经营现金缺口",
      ],
      [
        "流动资金 / 是否击穿",
        `${moneyOf(timeline.working_capital)} / ${
          timeline.working_capital_breached ? "已击穿（SEASONAL_CASH_CRUNCH）" : "未击穿"
        }`,
      ],
    ];
    addSection(
      "sec-cashflow",
      "淡旺季与爬坡期现金流",
      "淡旺季与爬坡期现金流",
      <>
        <SimpleTable
          headers={["项目", "结果"]}
          rows={timelineRows}
          caption="淡旺季与爬坡期现金流"
          note={textOf(timeline.payback_note ?? timeline.note, "")}
        />
        <CashflowTimelineChart timeline={timeline as CashflowTimelineResult} />
      </>,
    );
  }

  /* ---------------- 10. 租约与加盟合同生命周期（P2-2） ---------------- */
  const lifecycle = isRecord(meta.lifecycle_cashflow) ? meta.lifecycle_cashflow : null;
  if (lifecycle && lifecycle.enabled) {
    const lifecyclePayback = numOf(lifecycle.lifecycle_payback_month);
    const coverage = numOf(lifecycle.lease_coverage_ratio);
    const irr = numOf(lifecycle.irr_annual);
    const lifecycleRows: ReactNode[][] = [
      [
        "租期 / 装修期 / 免租期（月）",
        `${textOf(lifecycle.lease_term_months)} / ${formatRuleValue(
          numOf(lifecycle.pre_open_decoration_months) ?? 0,
        )} / ${formatRuleValue(numOf(lifecycle.rent_free_months) ?? 0)}`,
      ],
      ["开业前空烧（元）", moneyOf(lifecycle.pre_open_cash_burn)],
      [
        "生命周期真实回本 / 租期覆盖比",
        `${lifecyclePayback !== null ? `${formatNumber(lifecyclePayback, 2)} 个月` : "租期内不可回本"} / ${
          coverage !== null ? formatNumber(coverage, 2) : DASH
        }`,
      ],
      [
        "回本后剩余盈利窗口（月）",
        formatNumber(numOf(lifecycle.post_payback_profit_months) ?? 0, 2),
      ],
      [
        "租期累计净收益（不含 / 含退押金）",
        `${moneyOf(lifecycle.lease_term_net_profit)} / ${moneyOf(
          lifecycle.lease_term_net_profit_with_deposit,
        )}`,
      ],
      [
        "NPV / 年化 IRR",
        `${moneyOf(lifecycle.npv)} / ${irr !== null ? formatPercent(irr) : DASH}`,
      ],
      ["峰值总资金需求（元）", moneyOf(lifecycle.peak_total_cash_need)],
    ];
    const annual = Array.isArray(lifecycle.annual_summaries)
      ? lifecycle.annual_summaries.filter(isRecord).slice(0, 12)
      : [];
    const annualRows: ReactNode[][] = annual.map((row) => [
      `第 ${textOf(row.year_number, "0")} 年`,
      `${textOf(row.months, "0")} 个月`,
      moneyOf(row.revenue),
      moneyOf(row.rent_paid),
      moneyOf(row.net_cashflow),
      numOf(row.profit_margin) !== null ? formatPercent(numOf(row.profit_margin)) : DASH,
    ]);
    addSection(
      "sec-lifecycle",
      "租约与加盟合同生命周期",
      "租约与加盟合同生命周期",
      <>
        <SimpleTable
          headers={["项目", "结果"]}
          rows={lifecycleRows}
          caption="租约与加盟合同生命周期"
          note={`${textOf(lifecycle.payback_note, "")}；合同条款与生命周期现金流为回填假设下的确定性推算，不构成承诺，需按真实合同文本核实。`}
        />
        {annualRows.length ? (
          <SimpleTable
            headers={["年度", "月数", "营收", "租金及物业", "经营净现金流", "净利率"]}
            rows={annualRows}
            caption="租约生命周期年度汇总"
            note="年度净现金流为经营现金流口径（未扣初始投入，未含期末退押金）；最多展示前 12 年。"
          />
        ) : null}
      </>,
    );
  }

  /* ---------------- 11. 方案对比（可选） ---------------- */
  const comparisonSection = (report.sections || []).find(
    (section: ReportSectionData) => section.key === "comparison",
  );
  const hasComparison = Boolean(meta.has_comparison) || Boolean(comparisonSection);
  if (hasComparison) {
    if (comparison) {
      addSection(
        "sec-comparison",
        "方案对比",
        undefined,
        <ComparisonPanel comparison={comparison} title="方案对比" />,
        { framed: false },
      );
    } else if (comparisonSection) {
      addSection(
        "sec-comparison",
        "方案对比",
        "方案对比",
        <>
          {comparisonSection.body ? <p className="report-lead">{comparisonSection.body}</p> : null}
          {(comparisonSection.tables || []).map((table, tableIndex) => {
            const headers = Array.isArray(table.headers) ? table.headers.map(String) : [];
            const rows = Array.isArray(table.rows)
              ? table.rows.map((row) => (Array.isArray(row) ? row.map((cell) => textOf(cell)) : [textOf(row)]))
              : [];
            return (
              <SimpleTable
                key={tableIndex}
                headers={headers}
                rows={rows}
                caption={textOf(table.title, "方案对比")}
                note={table.note ? textOf(table.note) : undefined}
              />
            );
          })}
        </>,
      );
    }
  }

  /* ---------------- 12. 多候选点位综合筛选与帕累托前沿（P2-1） ---------------- */
  const ranking = isRecord(meta.site_ranking) ? meta.site_ranking : null;
  const rankingList: AnyRecord[] = ranking
    ? Array.isArray(ranking.ranking)
      ? ranking.ranking.filter(isRecord)
      : Array.isArray(ranking.candidates)
        ? ranking.candidates.filter(isRecord)
        : []
    : [];
  if (ranking && rankingList.length) {
    const rankingRows: ReactNode[][] = rankingList.map((cand) => {
      const dims = isRecord(cand.dimensions) ? cand.dimensions : {};
      return [
        `#${textOf(cand.rank)}`,
        textOf(cand.label ?? cand.candidate_id),
        textOf(cand.gate_label ?? cand.gate_status),
        formatNumber(numOf(cand.score), 1),
        `${formatNumber(numOf(dims.payback_speed), 0)} / ${formatNumber(
          numOf(dims.downside_safety),
          0,
        )} / ${formatNumber(numOf(dims.location_fit), 0)} / ${formatNumber(
          numOf(dims.capital_efficiency),
          0,
        )}`,
        moneyOf(cand.monthly_net_profit),
        pctOf(cand.first_year_loss_prob),
        cand.is_pareto_optimal || cand.pareto_optimal ? "★" : DASH,
      ];
    });
    const negotiation = Array.isArray(ranking.negotiation_points)
      ? ranking.negotiation_points.filter(isRecord)
      : [];
    const rankingCast = ranking as SiteRankingResult;
    addSection(
      "sec-site-ranking",
      "多点位筛选与帕累托前沿",
      "多点位筛选与帕累托前沿",
      <>
        <SimpleTable
          headers={[
            "排名",
            "候选点位",
            "门禁",
            "综合分",
            "四维分",
            "月净利",
            "首年亏损概率",
            "帕累托前沿",
          ]}
          rows={rankingRows}
          caption="多候选点位综合筛选排名"
        />
        <div className="report-chart-stack">
          <ParetoScatterChart ranking={rankingCast} />
          <RankingRadarChart ranking={rankingCast} />
        </div>
        {negotiation.length ? (
          <div>
            <h4 className="report-table-title">候选点位核心谈判筹码</h4>
            <ul className="report-notes">
              {negotiation.map((entry, index) => {
                const points = Array.isArray(entry.talking_points)
                  ? entry.talking_points.map(String)
                  : [];
                if (!points.length) return null;
                return (
                  <li key={`${textOf(entry.candidate_id, "cand")}-${index}`}>
                    <strong>{textOf(entry.label ?? entry.candidate_id)}</strong>：{points.join("；")}
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}
        {ranking.disclaimer ? (
          <p className="report-table-note muted">{String(ranking.disclaimer)}</p>
        ) : null}
      </>,
      { hint: `${rankingList.length} 个候选点` },
    );
  }

  /* ---------------- 13. 投后实绩复盘与四维偏差归因（P2-3） ---------------- */
  const actualsReview = isRecord(meta.actuals_review) ? meta.actuals_review : null;
  let actualsLatest: AnyRecord | null = null;
  if (actualsReview) {
    const candidate = isRecord(actualsReview.latest) ? actualsReview.latest : actualsReview;
    if (isRecord(candidate) && "delta_total" in candidate) actualsLatest = candidate;
  }
  if (actualsReview && actualsLatest) {
    const latest = actualsLatest;
    const reviewRows: ReactNode[][] = [
      [
        "月净利",
        `${moneyOf(latest.predicted_profit)} / ${moneyOf(latest.actual_profit)} / ${moneyOf(
          latest.profit_error,
        )}`,
      ],
      [
        "主因",
        `${textOf(latest.dominant_factor_label)}（${moneyOf(latest.dominant_contribution)}）`,
      ],
      ["恒等式残差", `${formatNumber(numOf(latest.identity_residual) ?? 0, 6)} 元`],
    ];
    const empirical = isRecord(actualsReview.empirical) ? actualsReview.empirical : null;
    addSection(
      "sec-actuals-review",
      "投后实绩复盘",
      "投后实绩复盘与四维偏差归因",
      <>
        <SimpleTable
          headers={["指标", "预测 / 实绩 / 偏差"]}
          rows={reviewRows}
          caption="投后实绩复盘摘要"
        />
        {latest.diagnosis ? <Banner tone="info">{String(latest.diagnosis)}</Banner> : null}
        <WaterfallChart attribution={latest as ActualAttribution} />
        {empirical ? (
          <p className="report-table-note muted">
            经验贝叶斯建议系数 {formatNumber(numOf(empirical.suggested_factor) ?? 1, 4)}
            （n={textOf(empirical.n, "0")}；
            {empirical.applied ? "已按用户确认生效" : "默认未生效，需用户显式确认"}）。
          </p>
        ) : null}
      </>,
    );
  }

  /* ---------------- 14. 最值得先核实的三件事 ---------------- */
  const checklist = report.verification_checklist || [];
  addSection(
    "sec-checklist",
    "最值得先核实的三件事",
    "最值得先核实的三件事",
    checklist.length ? (
      <ol className="report-checklist">
        {checklist.map((item, index) => (
          <li key={`${index}-${item}`}>
            <span className="report-checklist-num num">{index + 1}</span>
            <span>{item}</span>
          </li>
        ))}
      </ol>
    ) : (
      <p className="report-lead">报告未提供核实清单。</p>
    ),
  );

  /* ---------------- 15. 数据来源附录 ---------------- */
  const sources = report.sources || [];
  const sourceRows: ReactNode[][] = sources.map((source, index) => [
    `S${index + 1}`,
    <Tag tone={sourceKindTone(source.kind)}>{formatSourceKind(source.kind)}</Tag>,
    formatSourceLabel(source),
    textOf(source.tool),
    source.month ? formatMonth(source.month) : DASH,
    source.is_mock ? (
      <Tag tone="warn">{badges.mock}</Tag>
    ) : (
      <Tag tone="ok">{badges.live}</Tag>
    ),
    textOf(source.note),
  ]);
  addSection(
    "sec-sources",
    "数据来源附录",
    "数据来源附录",
    <Collapsible heading="来源明细" badge={`${sources.length} 条`} defaultOpen>
      <SimpleTable
        headers={["编号", "来源类型", "标签", "工具", "统计月份", "数据性质", "备注"]}
        rows={sourceRows}
        caption="数据来源附录"
        emptyText="报告未附带来源记录。"
      />
    </Collapsible>,
    { hint: `共 ${sources.length} 条` },
  );

  /* ---------------- 16. 假设清单 ---------------- */
  const assumptions = report.assumptions || [];
  const assumptionRows: ReactNode[][] = assumptions.map((item) => [
    textOf(item.text),
    formatSourceLabel(item.source),
    textOf(item.field),
    textOf(item.note),
  ]);
  addSection(
    "sec-assumptions",
    "假设清单",
    "假设清单",
    <Collapsible heading="假设条目" badge={`${assumptions.length} 条`} defaultOpen>
      <SimpleTable
        headers={["假设", "来源", "字段", "备注"]}
        rows={assumptionRows}
        caption="假设清单"
        emptyText="报告未附带额外假设。"
      />
    </Collapsible>,
    { hint: `共 ${assumptions.length} 条` },
  );

  /* ---------------- 17. 画像规则适配记录 ---------------- */
  const rules = report.applied_rules || [];
  addSection(
    "sec-rules",
    "画像规则适配记录",
    "画像规则适配记录",
    <Collapsible heading="规则明细" badge={`${rules.length} 条`} defaultOpen>
      <ProfileRulesTable
        rules={rules}
        fieldLabels={paramFieldLabels}
        title="规则适配表"
        emptyText="本次测算未触发画像规则适配"
      />
    </Collapsible>,
    { hint: `共 ${rules.length} 条` },
  );

  /* ---------------- 18. Markdown 全文预览 ---------------- */
  addSection(
    "sec-markdown",
    "Markdown 全文预览",
    "Markdown 全文预览",
    <Collapsible heading="Markdown 原文" badge={`${markdown.length} 字符`}>
      <pre className="report-markdown" data-testid="report-markdown">
        {markdown}
      </pre>
    </Collapsible>,
  );

  /* ---------------- 19. 免责声明 ---------------- */
  addSection(
    "sec-disclaimer",
    "免责声明",
    "免责声明",
    <Banner tone="warn" role="alert">
      重要提示：{disclaimerText}
    </Banner>,
  );

  /* ---------------- 阅读布局 ---------------- */
  const sectionIds = sections.map((entry) => entry.id);
  const activeId = useScrollSpy(sectionIds, {
    refreshKey: `${report.generated_at}:${sectionIds.length}`,
  });

  const jumpToSection = (id: string): void => {
    if (typeof document === "undefined") return;
    const node = document.getElementById(id);
    if (node && typeof node.scrollIntoView === "function") {
      const reduce =
        typeof window !== "undefined" &&
        Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
      node.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
    }
  };

  return (
    <div className="report-reader">
      <section className="card report-hero" aria-labelledby="report-title">
        <header className="report-hero-head">
          <div>
            <div className="eyebrow">中文投资分析报告</div>
            <h2 id="report-title" className="report-hero-title">
              {report.title || "开店投资分析报告"}
            </h2>
            {report.subtitle ? (
              <p className="report-hero-subtitle muted">{report.subtitle}</p>
            ) : null}
            <p className="report-hero-meta muted">
              生成时间：
              <span className="num" title={report.generated_at}>
                {formatDateTime(report.generated_at)}
              </span>
              {sourceLabel ? <> ｜ 来源：{sourceLabel}</> : null}
            </p>
          </div>
          <div className="report-actions">
            <PillButton onClick={onDownload} loading={downloading}>
              下载 Markdown 报告
            </PillButton>
            <PillButton variant="secondary" onClick={onCopy}>
              复制 Markdown 全文
            </PillButton>
          </div>
        </header>

        <div className="report-badges">
          <Tag tone={isMock ? "warn" : "ok"} dot>
            {isMock ? badges.mock : badges.live}
          </Tag>
          <Tag tone={calibrationTone}>{calibrationText}</Tag>
          {defaultsUsed === true ? (
            <Tag tone="warn">示例默认值（成本参数未核对）</Tag>
          ) : defaultsUsed === false ? (
            <Tag tone="ok">成本参数已核对</Tag>
          ) : null}
          {sourceLabel ? <Tag tone="neutral">来源：{sourceLabel}</Tag> : null}
        </div>

        <Banner tone="warn" title="重要提示">
          {disclaimerText}
        </Banner>
        <Banner tone="info">{badges.index_note}</Banner>

        {isMock ? (
          <Banner tone="warn">
            本报告基于示例数据（mock，非实时）生成：mock / 未校准 / 指数不是人数 等提示已保留在正文与来源附录中。
          </Banner>
        ) : null}
        {defaultsUsed === true ? (
          <Banner tone="warn">
            示例默认值：本报告的成本参数来自示例默认值（defaults_used=True），尚未按实际加盟 / 租金 / 装修 /
            人工报价核对，请核实后再作决策。
          </Banner>
        ) : null}

        <p className="report-filename-note muted">
          下载文件名：<code className="report-filename">{filename}</code>
          （中文文件名；内容为完整 Markdown 报告，含免责声明与来源附录）。
        </p>
      </section>

      <div className="report-layout">
        <aside className="report-toc">
          <nav aria-label="报告章节目录">
            <div className="report-toc-title">报告目录</div>
            <ol className="report-toc-list">
              {sections.map((entry, index) => {
                const active = activeId === entry.id;
                return (
                  <li key={entry.id}>
                    <button
                      type="button"
                      className={`report-toc-link${active ? " active" : ""}`}
                      aria-current={active ? "location" : undefined}
                      onClick={() => jumpToSection(entry.id)}
                    >
                      <span className="report-toc-index num">
                        {String(index + 1).padStart(2, "0")}
                      </span>
                      <span>{entry.label}</span>
                    </button>
                  </li>
                );
              })}
            </ol>
          </nav>
        </aside>

        <div className="report-body">
          {sections.map((entry) => (
            <Fragment key={entry.id}>{entry.node}</Fragment>
          ))}
          <div className="report-footer-actions">
            <PillButton onClick={onNavigateHistory}>下一步：前往版本历史</PillButton>
          </div>
        </div>
      </div>
    </div>
  );
}
