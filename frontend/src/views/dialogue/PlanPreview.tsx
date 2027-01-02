import type { JSX, RefObject } from "react";
import { copyText } from "@/api/client";
import Banner from "@/components/ui/Banner";
import MetricCard from "@/components/ui/MetricCard";
import PillButton from "@/components/ui/PillButton";
import Tag from "@/components/ui/Tag";
import { useToast } from "@/components/ui/ToastProvider";
import { useWorkspace } from "@/store/workspace";
import type { CalcResult } from "@/types/api";
import { INDEX_NOTE, LIVE_BADGE, MOCK_BADGE } from "@/utils/compliance";
import {
  formatCalibration,
  formatMoney,
  formatMonths,
  formatNumber,
  formatPeople,
  formatPercent,
  formatRangeSpan,
  formatStoreType,
  gateStatusTone,
} from "@/utils/format";

export interface PlanPreviewProps {
  previewLoading: boolean;
  previewError: string | null;
  resultRef: RefObject<HTMLElement | null>;
}

const VERDICT_ICON: Record<string, string> = {
  bad: "!",
  warn: "!",
  info: "i",
  ok: "✓",
  neutral: "≡",
};

function budgetDetail(calc: CalcResult): string {
  if (calc.budget === null || calc.budget === undefined) return "未设置预算";
  if (calc.budget_exceeded) return `超预算 ${formatMoney(calc.budget_exceeded)}`;
  if (calc.budget_remaining !== null && calc.budget_remaining !== undefined) {
    return `预算 ${formatMoney(calc.budget)} · 余 ${formatMoney(calc.budget_remaining)}`;
  }
  return `预算 ${formatMoney(calc.budget)}`;
}

/**
 * 生成方案后的精简测算快览：结论卡（三层门禁）+ 4 个 count-up KPI + 前往点位 / 测算页。
 * 数值全部来自 `/api/v1/calc/evaluate`（前端不做任何财务计算）；测算不可用时给出下一步指引。
 */
export default function PlanPreview({
  previewLoading,
  previewError,
  resultRef,
}: PlanPreviewProps): JSX.Element | null {
  const { state, navigate } = useWorkspace();
  const { toast } = useToast();

  if (!state.generated) return null;

  const calc = state.evalResult?.calc ?? null;
  const revenue = state.evalResult?.revenue ?? null;
  const gate = state.evalResult?.decision_support?.decision_gate ?? null;
  const warnings = state.evalResult?.warnings ?? [];
  const hints = state.evalResult?.hints ?? [];

  const profile = state.profile;
  const badges = state.meta?.badges;
  const isMock = state.snapshot?.is_mock !== false;
  const badgeText = isMock ? badges?.mock || MOCK_BADGE : badges?.live || LIVE_BADGE;
  const indexNote = badges?.index_note || INDEX_NOTE;

  const pendingLabels = state.pendingFields.map((fieldId) => {
    const slot = state.session?.slots.find((item) => item.field_id === fieldId);
    return slot?.label || fieldId;
  });

  const facts = [
    profile?.city ? `城市 ${profile.city}` : null,
    profile?.business_district ? `商圈 ${profile.business_district}` : null,
    profile?.category ? `品类 ${profile.category}` : null,
    profile?.store_type ? `店型 ${formatStoreType(profile.store_type)}` : null,
    profile?.area_sqm !== null && profile?.area_sqm !== undefined
      ? `面积 ${formatNumber(profile.area_sqm, 0)}㎡`
      : null,
    profile?.budget !== null && profile?.budget !== undefined
      ? `预算 ${formatMoney(profile.budget)}`
      : null,
    state.assumptions.length > 0 ? `已确认假设 ${state.assumptions.length} 项` : null,
  ].filter(Boolean) as string[];

  const resolvedTone = gate ? gateStatusTone(gate.gate_status) : "user";
  const verdictTone = resolvedTone === "user" ? "neutral" : resolvedTone;
  const verdictIcon = VERDICT_ICON[verdictTone] || "≡";
  const verdictTitle = gate
    ? gate.gate_label.replace(/^[^\u4e00-\u9fa5A-Za-z0-9]+/u, "") || gate.gate_label
    : "测算快览已完成";
  const verdictText =
    gate?.gate_text ||
    (calc
      ? `中性情景月净利 ${formatMoney(calc.monthly_net_profit)}，静态回本 ${formatMonths(
          calc.payback_months,
        )}。`
      : "");

  const payback = calc?.payback_months ?? null;
  const breakEvenDetail =
    revenue?.daily_customers
      ? `预估 ${formatRangeSpan(revenue.daily_customers)}`
      : `月保本营收 ${formatMoney(calc?.break_even_monthly_revenue)}`;

  const handleCopy = async () => {
    const parts = [`方案：${state.planName || "未命名开店方案"}`];
    if (calc) {
      parts.push(`初始投入 ${formatMoney(calc.total_initial_investment)}`);
      parts.push(`月净利 ${formatMoney(calc.monthly_net_profit)}（中性）`);
      parts.push(`静态回本 ${formatMonths(calc.payback_months)}`);
      parts.push(`保本日客流 ${formatPeople(calc.break_even_daily_customers)}`);
    }
    if (gate) parts.push(`结论：${gate.gate_label}`);
    parts.push("（示例数据口径，不构成投资建议）");
    const ok = await copyText(parts.join("｜"));
    toast(ok ? "已复制测算摘要" : "复制失败，请手动选择文本", ok ? "ok" : "bad");
  };

  return (
    <section className="result dialogue-result" ref={resultRef} aria-labelledby="dialogueResultTitle">
      <div className="sec-h">
        <div>
          <div className="eb">方案已写入工作区 · 稳态月口径 · {badgeText}</div>
          <h2 id="dialogueResultTitle">{state.planName || "未命名开店方案"}</h2>
        </div>
        <div className="row">
          <PillButton variant="secondary" size="sm" onClick={() => void handleCopy()}>
            复制摘要
          </PillButton>
        </div>
      </div>

      {facts.length > 0 ? <p className="plan-facts muted">{facts.join(" · ")}</p> : null}

      {pendingLabels.length > 0 ? (
        <Banner
          tone="warn"
          title={`仍有 ${pendingLabels.length} 项待确认未纳入本方案`}
          className="dialogue-preview-banner"
        >
          未纳入：{pendingLabels.join("、")}。如需纳入方案与测算，请先在右侧待确认假设卡片中确认。
        </Banner>
      ) : null}

      {warnings.length > 0 ? (
        <Banner tone="warn" title="测算告警" className="dialogue-preview-banner">
          <ul>
            {warnings.map((warning, index) => (
              <li key={`${warning}-${index}`}>{warning}</li>
            ))}
          </ul>
        </Banner>
      ) : null}

      {previewLoading ? (
        <div className="card dialogue-preview-skeleton" role="status">
          正在生成精简测算快览…
        </div>
      ) : calc ? (
        <>
          <div className={`card verdict dialogue-verdict`} data-tone={verdictTone}>
            <div className="badge" aria-hidden="true">
              {verdictIcon}
            </div>
            <div>
              <h3>{verdictTitle}</h3>
              <p>{verdictText}</p>
              <p className="verdict-meta">
                <Tag tone={isMock ? "warn" : "ok"} dot>
                  {badgeText}
                </Tag>
                <span>校准方式：{formatCalibration(revenue?.calibration)}</span>
                {state.defaultsConfirmed ? <span>成本参数已核对</span> : <span>成本参数含示例默认值，待核对</span>}
              </p>
            </div>
          </div>

          <div className="kpis dialogue-kpis">
            <MetricCard
              label="初始投入"
              prefix="¥"
              value={calc.total_initial_investment}
              detail={budgetDetail(calc)}
            />
            <MetricCard
              label="月净利（中性）"
              prefix="¥"
              value={calc.monthly_net_profit}
              tone={calc.monthly_net_profit < 0 ? "bad" : "neutral"}
              detail={`净利率 ${formatPercent(calc.profit_margin)} · 月营收 ${formatMoney(
                calc.monthly_revenue,
              )}`}
            />
            <MetricCard
              label="静态回本"
              text={payback === null ? "不可回本" : undefined}
              value={payback}
              unit={payback === null ? undefined : "个月"}
              decimals={1}
              tone={payback === null ? "bad" : "neutral"}
              detail={
                calc.cumulative_payback_month === null ||
                calc.cumulative_payback_month === undefined
                  ? "累计现金流未回正"
                  : `累计现金流回正 ${formatMonths(calc.cumulative_payback_month, 0)}`
              }
            />
            <MetricCard
              label="保本日客流"
              value={calc.break_even_daily_customers}
              decimals={1}
              unit="人/日"
              detail={breakEvenDetail}
            />
          </div>

          <p className="preview-compliance">
            {badgeText} · {indexNote}
          </p>
          {hints.length > 0 ? (
            <p className="preview-compliance">提示：{hints.join("；")}</p>
          ) : null}
        </>
      ) : (
        <Banner
          tone="info"
          title="方案已写入工作区，测算快览暂不可用"
          className="dialogue-preview-banner"
        >
          <p>{previewError || "尚未获得测算结果。"}</p>
          <p>
            对话只确定了开店画像；日客流与客单价需要位置快照或参考店校准提供。
            下一步：前往「02 点位数据」查询位置快照，再到「03 测算对比」完成完整测算。
          </p>
        </Banner>
      )}

      <div className="next dialogue-next">
        <PillButton
          variant={calc ? "secondary" : "primary"}
          onClick={() => navigate("location")}
        >
          前往 02 点位数据
        </PillButton>
        <PillButton variant={calc ? "primary" : "secondary"} onClick={() => navigate("calc")}>
          前往 03 测算对比
        </PillButton>
      </div>
    </section>
  );
}
