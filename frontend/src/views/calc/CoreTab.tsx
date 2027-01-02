/**
 * Tab 1「核心参数与测算」：
 * 场景模板 → 成本参数来源核对 → 分组参数表单 → 位置营收区间（含 P0 诊断 / 参考店 / 横向校准）
 * → 招商口径核验 → 决策门禁与逆向底线 → 核心指标 / P&L / 三情景 / 现金流 / 敏感性与龙卷风
 * → 画像规则适配记录 → 数据来源。
 */
import { useEffect, useMemo, useState, type JSX, type ReactNode } from "react";
import Card from "@/components/ui/Card";
import Collapsible from "@/components/ui/Collapsible";
import Banner from "@/components/ui/Banner";
import PillButton from "@/components/ui/PillButton";
import Chip from "@/components/ui/Chip";
import { DecisionGateBanner, ProfileRulesTable, SourceList } from "@/components/shared";
import {
  CashflowTimelineChart,
  ScenarioBarChart,
  TornadoChart,
  type TornadoMetricKey,
} from "@/components/charts";
import type { RangeValue, RevenueEstimate, TornadoItem } from "@/types/api";
import {
  formatCalibration,
  formatMoney,
  formatMonths,
  formatNumber,
  formatPeople,
  formatPercent,
  formatRange,
  formatRuleValue,
  formatSourceLabel,
  formatSourceTag,
} from "@/utils/format";
import { MOCK_BADGE, LIVE_BADGE } from "@/utils/compliance";
import { useCalcContext } from "./context";
import { normalizeSummaryRows } from "./model";
import ParamForm from "./ParamForm";
import { CheckboxField, NumberInput, SelectInput, SimpleTable } from "./inputs";

const TORNADO_METRICS: { key: TornadoMetricKey; label: string }[] = [
  { key: "monthly_net_profit", label: "月净利" },
  { key: "payback_months", label: "回本周期" },
  { key: "break_even_daily_customers", label: "保本日客流" },
];

const TORNADO_METRIC_LABELS: Record<string, string> = {
  monthly_net_profit: "月净利（元/月）",
  payback_months: "回本周期（月）",
  break_even_daily_customers: "保本日客流（人/日）",
};

function signedPercent(ratio: number): string {
  const sign = ratio > 0 ? "+" : "";
  return `${sign}${(ratio * 100).toFixed(1)}%`;
}

function formatTornadoTarget(value: number | null | undefined, metric: string): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const numeric = Number(value);
  if (metric === "monthly_net_profit") return formatMoney(numeric);
  if (metric === "payback_months") return formatMonths(numeric);
  if (metric === "break_even_daily_customers") return formatPeople(numeric);
  return formatNumber(numeric, 1);
}

function budgetText(calc: {
  budget_status?: string | null;
  budget?: number | null;
  budget_remaining?: number | null;
  budget_exceeded?: number | null;
}): string {
  if (calc.budget_status === "within") {
    return `预算内（预算 ${formatMoney(calc.budget)}，剩余 ${formatMoney(calc.budget_remaining)}）`;
  }
  if (calc.budget_status === "over") {
    return `超出预算 ${formatMoney(calc.budget_exceeded)}（预算 ${formatMoney(calc.budget)}）`;
  }
  return "未设置预算";
}

function rangeText(range: RangeValue | null | undefined): string {
  return range ? formatRange(range) : "—";
}

function p0DiagnosticsRows(est: RevenueEstimate): string[][] {
  const extra = (est.extra ?? {}) as Record<string, any>;
  const rows: string[][] = [];
  const af = extra.audience_fit;
  if (af && typeof af === "object" && af.status === "ok") {
    rows.push([
      "客群-品类匹配度",
      `得分 ${af.score} ｜ 温和系数 ${af.factor} ｜ ${
        af.applied ? "已计入日客流" : "仅诊断提示（未乘入日客流）"
      }`,
      "客群匹配模型假设（config/category_profiles.yaml）",
    ]);
  }
  const ts = extra.time_slot_fit;
  if (ts && typeof ts === "object") {
    if (ts.status === "ok") {
      rows.push([
        "时段-业态对齐",
        `对齐率 ${ts.alignment_ratio}（覆盖率 ${formatPercent(Number(ts.coverage ?? 0))}；等级 ${ts.mismatch_level}）`,
        "时段对齐模型假设（config/category_profiles.yaml）",
      ]);
    } else if (ts.status === "insufficient_hours") {
      rows.push([
        "时段-业态对齐",
        "小时采样不足（不误报时段错配；建议补充早/午/晚代表时段采样）",
        "时段对齐模型假设（config/category_profiles.yaml）",
      ]);
    }
  }
  const pf = extra.price_tier_fit;
  if (pf && typeof pf === "object" && pf.expected_dining_spend !== null && pf.expected_dining_spend !== undefined) {
    rows.push([
      "餐饮价格带匹配",
      `商圈餐饮期望消费 ${pf.expected_dining_spend} 元 ｜ 客单价锚点 ${pf.anchor_aov} 元 ｜ 80% 累积上限约 ${pf.p80_upper_bound} 元 ｜ ${
        pf.mismatch ? "存在错配嫌疑" : "未见明显错配"
      }`,
      "价格带错配诊断（dining_consumption_level 价格区间桶）",
    ]);
  }
  const ca = extra.competition_analysis;
  if (ca && typeof ca === "object" && ca.effective_load !== null && ca.effective_load !== undefined) {
    rows.push([
      "竞争供需与集聚阶段",
      `供需分母 demand_support=${ca.demand_support} ｜ 有效竞争负荷 ${ca.effective_load} ｜ 集聚阶段 ${ca.agglomeration_stage}（${ca.agglomeration_label || ""}）`,
      "供需分母竞争模型假设（P0-3）",
    ]);
  }
  const sc = extra.self_cannibalization;
  if (
    sc &&
    typeof sc === "object" &&
    sc.status === "checked" &&
    (Number(sc.count_500 ?? 0) > 0 || Number(sc.count_1000 ?? 0) > 0)
  ) {
    rows.push([
      "同品牌近距蚕食",
      `500 米内 ${Number(sc.count_500 ?? 0)} 家 ｜ 1000 米内 ${Number(sc.count_1000 ?? 0)} 家同品牌门店`,
      "同品牌蚕食扫描（competition.items 品牌匹配）",
    ]);
  }
  return rows;
}

function p1DiagnosticsRows(est: RevenueEstimate): string[][] {
  const extra = (est.extra ?? {}) as Record<string, any>;
  const rows: string[][] = [];
  const fa = extra.field_audit;
  if (fa && typeof fa === "object" && fa.provided) {
    const prop = fa.property && typeof fa.property === "object" ? fa.property : {};
    if (prop.provided) {
      if (prop.blocked) {
        const viol = (prop.violations ?? [])
          .map((item: any) => String(item.label || item.key))
          .join("、");
        rows.push([
          "物业硬件核查",
          `不可整改硬伤（一票否决）：${viol}`,
          "PROPERTY_COMPLIANCE_BLOCK → 🔴 红线拦截",
        ]);
      } else {
        let tail = "";
        if (Array.isArray(prop.remediable) && prop.remediable.length) {
          tail += `；可整改：${prop.remediable.map((v: any) => v.label || v.key).join("、")}`;
        }
        if (Array.isArray(prop.key_risks) && prop.key_risks.length) {
          tail += `；关键风险：${prop.key_risks.map((v: any) => v.label || v.key).join("、")}`;
        }
        if (Array.isArray(prop.missing_required) && prop.missing_required.length) {
          tail += `；未核实必检项：${prop.missing_required.join("、")}`;
        }
        rows.push(["物业硬件核查", `未触发一票否决${tail}`, "实地踩点回填（P1-3）"]);
      }
    }
    const micro = fa.micro_exposure && typeof fa.micro_exposure === "object" ? fa.micro_exposure : {};
    if (micro.provided) {
      rows.push([
        "微观曝光评分",
        `得分 ${micro.score} → 修正系数 ${micro.factor}${fa.exposure_will_apply ? "（已温和修正日客流）" : ""}`,
        "实地踩点回填（P1-3）",
      ]);
    }
    if (fa.daily_range && typeof fa.daily_range === "object") {
      const dm = fa.daily_meta && typeof fa.daily_meta === "object" ? fa.daily_meta : {};
      rows.push([
        "实地客流校准（field_audit）",
        `${fa.daily_range.low} / ${fa.daily_range.base} / ${fa.daily_range.high} 人/日（${dm.mode}）`,
        "实地踩点回填（P1-3；不重复乘竞争/可达修正）",
      ]);
    }
  }
  const cap = extra.capacity;
  if (cap && typeof cap === "object" && cap.available) {
    const limiting =
      { area: "面积", employee: "员工数", area_and_employee: "面积与员工数" }[
        String(cap.limiting_factor || "")
      ] || "面积/员工";
    rows.push([
      "门店日产能上限（Q_max）",
      `${cap.max_daily_orders} 单/日（限制因素：${limiting}）｜ 中位利用率 ${formatPercent(
        Number(cap.utilization_ratio ?? 0),
      )} ｜ 中位 ${cap.daily_customers_base} / 高档 ${cap.daily_customers_high} 人/日 ｜ 状态：${
        cap.exceeded
      }${cap.capped ? "（已按上限封顶）" : "（仅诊断预警）"}`,
      "门店产能上限模型假设（config/category_profiles.yaml::capacity）",
    ]);
  } else {
    rows.push([
      "门店日产能上限（Q_max）",
      "未计算（需补充门店面积或员工数）",
      "config/category_profiles.yaml::capacity",
    ]);
  }
  const ch = extra.channels;
  if (ch && typeof ch === "object" && ch.enabled) {
    rows.push([
      "双渠道拆分（堂食 + 外卖）",
      `外卖占比 ${formatPercent(Number(ch.delivery_share ?? 0))} ｜ 外卖客单价系数 ×${Number(
        ch.delivery_aov_multiplier ?? 1,
      ).toFixed(2)} ｜ 骑行可达修正 ×${Number(ch.bike_reach_factor ?? 1).toFixed(3)}（骑行面积 ${
        ch.bike_area_km2
      } km²）`,
      "双渠道渠道参数（config/category_profiles.yaml::channel_defaults）",
    ]);
    rows.push([
      "双渠道营收 / 履约成本口径",
      `日单量 堂食 ${Number(ch.dine_in_daily_orders ?? 0).toFixed(1)} / 外卖 ${Number(
        ch.delivery_daily_orders ?? 0,
      ).toFixed(1)} 单 ｜ 外卖月营收 ${formatMoney(ch.monthly_delivery_revenue)}（占 ${formatPercent(
        Number(ch.delivery_revenue_share ?? 0),
      )}）｜ 外卖佣金率 ${formatPercent(Number(ch.delivery_commission_rate ?? 0))}（仅外卖计提）｜ 单均包材 ${Number(
        ch.packaging_cost_per_order ?? 0,
      ).toFixed(2)} 元/单`,
      "双渠道模型口径（P1-1）",
    ]);
  }
  return rows;
}

function TemplateCard(): JSX.Element {
  const { state, dispatch, templates, applyTemplate, templateApplying, templateError } =
    useCalcContext();
  const [selected, setSelected] = useState(
    state.template?.key || templates[0]?.key || "",
  );

  useEffect(() => {
    if (!templates.length) return;
    if (!selected || !templates.some((item) => item.key === selected)) {
      setSelected(state.template?.key || templates[0]?.key || "");
    }
  }, [templates, selected, state.template?.key]);

  const current = templates.find((item) => item.key === selected);
  const templateRows = normalizeSummaryRows(
    (state.template?.summaryRows as Array<string[] | { label: string; value: string }> | undefined) ?? [],
  );

  return (
    <Card heading="场景模板（商场店 / 社区店）" hint="一键套用场景假设，可继续编辑">
      {templates.length ? (
        <div className="stack">
          <div className="calc-inline-form">
            <SelectInput
              label="选择场景模板"
              value={selected}
              onChange={setSelected}
              options={templates.map((item) => ({ value: item.key, label: item.label }))}
            />
            <PillButton
              loading={templateApplying}
              disabled={!selected}
              onClick={() => applyTemplate(selected)}
            >
              套用模板参数（可继续编辑）
            </PillButton>
          </div>
          {current?.description ? <p className="hint muted">{current.description}</p> : null}
          {templateError ? <Banner tone="bad">{templateError}</Banner> : null}
          {state.template ? (
            <Collapsible
              heading={`已套用模板：${state.template.label}（查看模板要点）`}
              badge={`${templateRows.length} 条`}
              defaultOpen={false}
            >
              {templateRows.length ? (
                <SimpleTable
                  headers={["要点", "内容"]}
                  rows={templateRows.map((row) => [row.label, row.value])}
                  caption="场景模板要点"
                />
              ) : (
                <p className="muted">该模板无额外要点。</p>
              )}
              <p className="hint muted">
                模板参数为可编辑的模型假设（示例参考区间），需按实际报价核实；不会改写已确认的用户画像。
              </p>
            </Collapsible>
          ) : null}
        </div>
      ) : (
        <p className="muted">暂无场景模板（将使用当前参数与行业默认假设）。</p>
      )}
      {!templates.length && state.template ? (
        <p className="hint muted">已套用模板：{state.template.label}</p>
      ) : null}
    </Card>
  );
}

function RevenueSection(): JSX.Element {
  const { state, forms, patchForms, meta } = useCalcContext();
  const snapshot = state.snapshot;
  const est = state.evalResult?.revenue ?? null;
  const peerPairs = state.evalResult?.peer_pairs ?? [];
  const mockBadge = meta?.badges?.mock || MOCK_BADGE;
  const liveBadge = meta?.badges?.live || LIVE_BADGE;
  const p0Rows = useMemo(() => (est ? p0DiagnosticsRows(est) : []), [est]);
  const p1Rows = useMemo(() => (est ? p1DiagnosticsRows(est) : []), [est]);

  return (
    <Card
      heading="位置驱动营收区间"
      hint={snapshot ? "位置快照已接入：日客流 / 客单价 / 月营收以区间口径参与校验与测算" : "可选：查询点位后自动估算"}
    >
      {snapshot ? (
        <div className="stack">
          <p className="calc-point-line">
            <strong>点位</strong>：{snapshot.site?.name || snapshot.site?.id || "—"}
            <span className="sep">｜</span>
            <strong>统计月份</strong>：{snapshot.month || "—"}
            <span className="sep">｜</span>
            <strong>数据性质</strong>：
            <span className="tag warn">{snapshot.is_mock === false ? liveBadge : mockBadge}</span>
          </p>

          <Collapsible
            heading="参考店校准（可选，P0-1；默认关闭，不改基线）"
            badge={forms.useRef ? "已启用" : "默认关闭"}
            badgeTone={forms.useRef ? "ok" : "neutral"}
            defaultOpen={false}
          >
            <div className="calc-form-grid">
              <NumberInput
                label="参考店日客流"
                unit="人/日"
                value={forms.refCustomers}
                min={0}
                step={10}
                onChange={(value) => patchForms({ refCustomers: value })}
              />
              <NumberInput
                label="参考店同口径客流指数（日均）"
                value={forms.refIndex}
                min={0}
                step={100}
                onChange={(value) => patchForms({ refIndex: value })}
              />
              <NumberInput
                label="参考店客单价（可选）"
                unit="元/人"
                value={forms.refAov}
                min={0}
                step={1}
                onChange={(value) => patchForms({ refAov: value })}
              />
            </div>
            <CheckboxField
              label="使用参考店校准（日客流 + 同口径指数）"
              checked={forms.useRef}
              onChange={(checked) => patchForms({ useRef: checked })}
              help="参考店指数必须与候选点同口径 / 同尺度（示例 mock 夹具通常在 10^5~10^6 量级）；口径不一致会把客流放大或缩小。"
            />
          </Collapsible>

          <CheckboxField
            label="启用多点位横向相对校准（estimate_batch，P0-1；默认关闭，不改基线）"
            checked={forms.usePeer}
            onChange={(checked) => patchForms({ usePeer: checked })}
            help="示例数据下自动对照另一示例点位；peer_relative 为半校准，适用于点位横向对比排序，单点客流仍需参考店或实地计数核实。"
          />

          {peerPairs.length > 0 ? (
            <div className="stack">
              <h4 className="calc-subhead">多点位横向对比（estimate_batch → peer_relative 半校准）</h4>
              <SimpleTable
                headers={["点位", "校准方式", "相对热度", "日客流区间", "月营收区间"]}
                rows={peerPairs.map((pair) => [
                  pair.site?.name || pair.site?.id || "—",
                  formatCalibration(pair.revenue?.calibration),
                  rangeText(pair.revenue?.relative_heat),
                  rangeText(pair.revenue?.daily_customers),
                  rangeText(pair.revenue?.monthly_revenue),
                ])}
                caption="多点位横向相对校准对比"
              />
              <p className="hint muted">
                peer_relative 为半校准（未绑定真实参考店），适用于点位横向对比排序；单点客流仍需参考店或实地计数核实。指数为相对指数、非人数、非实时。
              </p>
            </div>
          ) : null}

          {est ? (
            <div className="stack">
              <p className="calc-point-line">
                <strong>校准方式</strong>：{formatCalibration(est.calibration)}
                <span className="sep">｜</span>
                <strong>数据性质</strong>：
                <span className="tag warn">{est.is_mock === false ? liveBadge : mockBadge}</span>
              </p>
              {est.calibration_note ? <p className="hint muted">{est.calibration_note}</p> : null}
              <SimpleTable
                headers={["营收指标", "区间", "来源"]}
                rows={[
                  ["日客流区间", rangeText(est.daily_customers), formatSourceLabel(est.daily_customers?.source)],
                  ["客单价区间", rangeText(est.average_order_value), formatSourceLabel(est.average_order_value?.source)],
                  ["月营收区间", rangeText(est.monthly_revenue), formatSourceLabel(est.monthly_revenue?.source)],
                ]}
                caption="位置驱动营收区间"
              />
              <SimpleTable
                headers={["修正项", "区间", "来源"]}
                rows={[
                  ["相对热度（relative_heat）", rangeText(est.relative_heat), formatSourceLabel(est.relative_heat?.source)],
                  ["竞争修正", rangeText(est.competition_adjustment), formatSourceLabel(est.competition_adjustment?.source)],
                  ["可达修正", rangeText(est.reach_adjustment), formatSourceLabel(est.reach_adjustment?.source)],
                  ["捕获率（每单位指数对应进店客流）", rangeText(est.capture_rate), formatSourceLabel(est.capture_rate?.source)],
                ]}
                caption="营收预估修正系数"
              />

              <Collapsible
                heading="P0 位置特征诊断（决策链路）"
                badge={`${p0Rows.length} 项`}
                defaultOpen={p0Rows.length > 0}
              >
                {p0Rows.length ? (
                  <>
                    <SimpleTable
                      headers={["诊断项", "结果", "来源"]}
                      rows={p0Rows}
                      caption="P0 位置特征诊断"
                    />
                    <p className="hint muted">
                      诊断结果为模型假设（指数/分布为相对画像、非实时、不是人数），需实地核实。
                    </p>
                  </>
                ) : (
                  <p className="muted">当前点位快照未返回位置特征诊断（可检查快照是否包含客群/时段/竞争字段）。</p>
                )}
              </Collapsible>

              <Collapsible
                heading="P1 诊断（实地踩点 / 产能上限 / 双渠道）"
                badge={`${p1Rows.length} 项`}
                defaultOpen={p1Rows.length > 0}
              >
                <SimpleTable
                  headers={["项目", "结果", "口径 / 来源"]}
                  rows={p1Rows}
                  caption="P1 诊断：产能上限、双渠道与实地踩点"
                />
                <p className="hint muted">
                  产能上限仅诊断预警（勾选「产能封顶」后才截断日客流）；双渠道与实地踩点均为模型/实测假设，需实地核实。
                </p>
              </Collapsible>

              {est.warnings?.length ? (
                <Banner tone="warn" title="营收预估提示（warnings）">
                  <ul className="calc-bullet-list">
                    {est.warnings.map((warning, index) => (
                      <li key={`${warning}-${index}`}>{warning}</li>
                    ))}
                  </ul>
                </Banner>
              ) : null}
              {est.assumptions?.length ? (
                <Collapsible heading="营收预估假设（assumptions）" badge={`${est.assumptions.length} 条`}>
                  <ul className="calc-bullet-list">
                    {est.assumptions.map((item, index) => (
                      <li key={`${item.text}-${index}`}>
                        {item.text}（来源：{formatSourceLabel(item.source)}）
                      </li>
                    ))}
                  </ul>
                </Collapsible>
              ) : null}
            </div>
          ) : (
            <p className="hint muted">正在根据位置快照估算营收区间与位置特征诊断…</p>
          )}
        </div>
      ) : (
        <Banner tone="info">
          尚未查询点位快照：可在「02 点位与位置数据」查询后再估算位置驱动营收；当前可直接使用手动日客流 / 客单价参数测算。
        </Banner>
      )}
    </Card>
  );
}

function ClaimSection(): JSX.Element {
  const { forms, patchForms, state } = useCalcContext();
  const support = state.evalResult?.decision_support;
  const claimInfo = support?.franchise_claim;
  const provided = Boolean(claimInfo && claimInfo.provided);

  return (
    <Collapsible
      heading="招商口径核验（P0-4，可选：填写品牌方招商宣称的日客流 / 月营收 / 回本，进行客观对照）"
      badge={provided ? "已核验" : "默认关闭"}
      badgeTone={provided ? "info" : "neutral"}
      defaultOpen={false}
    >
      <div className="stack">
        <div className="calc-form-grid">
          <NumberInput
            label="招商宣称日客流（可选）"
            unit="人/日"
            value={forms.claimDaily}
            min={0}
            step={10}
            onChange={(value) => patchForms({ claimDaily: value })}
          />
          <NumberInput
            label="招商宣称月营收（可选）"
            unit="元/月"
            value={forms.claimMonthly}
            min={0}
            step={1000}
            onChange={(value) => patchForms({ claimMonthly: value })}
          />
          <NumberInput
            label="招商宣称回本周期（可选）"
            unit="月"
            value={forms.claimPayback}
            min={0}
            step={1}
            onChange={(value) => patchForms({ claimPayback: value })}
          />
        </div>
        <p className="hint muted">招商宣称口径仅作对照（不进入确定性测算）；三项均留 0 表示不做核验。</p>
        {provided && claimInfo ? (
          <div className="stack">
            <h4 className="calc-subhead">招商口径核验（照妖镜）</h4>
            <SimpleTable
              headers={["项目", "数值 / 说明"]}
              rows={[
                ["宣称月营收", `${formatMoney(claimInfo.claimed_monthly_revenue as number)} 元/月`],
                ["相对模型中位 / 高档", `${claimInfo.ratio_vs_base} 倍 / ${claimInfo.ratio_vs_high} 倍`],
                ["隐含月坪效", `${formatMoney(claimInfo.implied_sales_per_sqm as number)} 元/㎡·月`],
                [
                  "核验结论",
                  claimInfo.over_optimistic
                    ? "明显偏乐观（触发 CLAIM_OVER_OPTIMISTIC）"
                    : "未明显偏离模型区间（仍需实地核实）",
                ],
                ["尽调要求", String(claimInfo.due_diligence ?? "")],
              ]}
              caption="招商宣称口径核验"
            />
          </div>
        ) : (
          <p className="hint muted">尚未填写招商宣称口径（三项均为 0 时不触发对照）。</p>
        )}
      </div>
    </Collapsible>
  );
}

function DecisionSupportSection(): JSX.Element {
  const { state } = useCalcContext();
  const support = state.evalResult?.decision_support ?? null;
  if (!support) {
    return (
      <Card heading="决策门禁与逆向底线（P0-4）">
        <Banner tone="info">完成首次测算后展示三层决策门禁与逆向底线安全边际。</Banner>
      </Card>
    );
  }
  const gate = support.decision_gate;
  const rs = support.reverse_stress ?? {};
  const rent = (rs.rent ?? {}) as Record<string, any>;
  const cust = (rs.customers ?? {}) as Record<string, any>;
  const runway = (rs.cash_runway ?? {}) as Record<string, any>;
  const stressRatio = Number(runway.stress_revenue_ratio ?? 0.6) || 0.6;
  const rentGap = Number(rs.rent_gap ?? 0);
  const safety = rs.safety_margin_pct;
  const safetyText =
    safety === null || safety === undefined
      ? "—"
      : `${signedPercent(Number(safety))}${Number(safety) < 0 ? "（预估中位低于保本线）" : ""}`;
  const runwayText =
    rs.working_capital_runway_months === null || rs.working_capital_runway_months === undefined
      ? "该压力情景下无月度现金净流出，无需按缺口推算"
      : `${Number(rs.working_capital_runway_months).toFixed(1)} 个月${
          rs.budget_buffer_runway_months !== null && rs.budget_buffer_runway_months !== undefined
            ? ` / ${Number(rs.budget_buffer_runway_months).toFixed(1)} 个月`
            : ""
        }`;

  const reverseRows: ReactNode[][] = [
    [
      "目标回本（按风险偏好）",
      `${Number(rs.target_payback_months ?? 0).toFixed(0)} 个月`,
      "config/profile_rules.yaml::risks.payback_threshold_months",
    ],
    [
      "最高可承受月租金（含押金联动）",
      rs.max_affordable_rent !== null && rs.max_affordable_rent !== undefined
        ? `${formatMoney(rs.max_affordable_rent)} 元/月`
        : "即使免租也无法在目标回本内收回投入",
      String(rent.note ?? ""),
    ],
    [
      "需降租金额 / 比例",
      rentGap > 0
        ? `${formatMoney(rs.rent_gap)} 元/月（约 ${formatPercent(Number(rs.rent_cut_pct ?? 0))}）`
        : "当前租金在目标回本上限内，无需降租",
      "逆向保本闭式解",
    ],
    [
      "目标回本所需最低日客流",
      `${formatPeople(rs.required_daily_customers)}（当前预估中位 ${formatPeople(cust.current_daily_customers)}）`,
      "目标回本所需日客流公式",
    ],
    ["客流安全边际", safetyText, "（预估中位日客流 - 保本日客流）÷ 预估中位日客流"],
    [
      `营收压力情景（${(stressRatio * 100).toFixed(0)}%）月净现金流`,
      `${formatMoney(rs.stress_monthly_net_cashflow as number)} 元/月`,
      `reverse_stress.stress_revenue_ratio（当前 ${stressRatio.toFixed(2)}）`,
    ],
    [
      "低谷期现金存活月数（流动资金 / 含预算缓冲）",
      runwayText,
      String(runway.note ?? ""),
    ],
  ];

  return (
    <div className="stack">
      <DecisionGateBanner gate={gate} />
      <Card heading="逆向底线与安全边际" hint="P0-4 逆向保本闭式解">
        <SimpleTable
          headers={["指标", "数值", "口径 / 说明"]}
          rows={reverseRows}
          caption="逆向底线与安全边际"
        />
        {support.risks?.length ? (
          <Collapsible heading="风险清单（决策门禁输入）" badge={`${support.risks.length} 项`}>
            <SimpleTable
              headers={["风险代码", "标题", "严重级", "说明 / 建议"]}
              rows={support.risks.map((risk) => [
                risk.code,
                risk.title || "—",
                risk.severity,
                risk.suggestion || risk.message || risk.evidence || "—",
              ])}
              caption="风险清单"
            />
          </Collapsible>
        ) : null}
      </Card>
    </div>
  );
}

function CoreResultsSection(): JSX.Element {
  const { state, meta } = useCalcContext();
  const result = state.evalResult;
  const calc = result?.calc ?? null;
  const est = result?.revenue ?? null;

  if (!result) {
    return (
      <Card heading="核心测算结果（P&L 与成本明细）">
        <Banner tone="info">保存方案后首次自动测算完成后展示核心 KPI、P&L、成本明细、三情景、敏感性与现金流。</Banner>
      </Card>
    );
  }
  if (!calc) {
    return (
      <Card heading="核心测算结果（P&L 与成本明细）">
        <Banner tone="warn">当前尚无确定性测算结果：请修正参数校验错误后查看。</Banner>
      </Card>
    );
  }

  const revenueSrc =
    est?.monthly_revenue?.source ? formatSourceTag(est.monthly_revenue.source) : "用户输入（日客流 × 客单价）";
  const breakEvenText =
    calc.break_even_daily_customers === null || calc.break_even_daily_customers === undefined
      ? "—"
      : `${formatPeople(calc.break_even_daily_customers)}${
          calc.break_even_daily_customers_rounded !== null &&
          calc.break_even_daily_customers_rounded !== undefined
            ? `（约 ${calc.break_even_daily_customers_rounded} 人/日）`
            : ""
        }`;

  const keyMetricRows: ReactNode[][] = [
    ["初始投入", formatMoney(calc.total_initial_investment), "用户输入（表单参数）+ 模型假设（口径）"],
    ["月营收（中性，稳态）", formatMoney(calc.monthly_revenue), revenueSrc],
    ["月总成本（中性）", formatMoney(calc.monthly_total_cost), "模型假设（确定性测算口径）"],
    ["月净利（中性）", formatMoney(calc.monthly_net_profit), "模型假设（确定性测算口径）"],
    ["净利率", formatPercent(calc.profit_margin), "模型假设（确定性测算口径）"],
    ["静态回本", formatMonths(calc.payback_months), "模型假设（确定性测算口径）"],
    ["累计回本（含爬坡）", formatMonths(calc.cumulative_payback_month), "模型假设（确定性测算口径）"],
    ["保本日客流", breakEvenText, "模型假设（完整固定成本口径）"],
    ["保本月营收", formatMoney(calc.break_even_monthly_revenue), "模型假设（完整固定成本口径）"],
    ["预算评估", budgetText(calc), "用户输入（预算）"],
    ["月 ROI / 年化 ROI", `${formatPercent(calc.monthly_roi)} / ${formatPercent(calc.annual_roi)}`, "模型假设（确定性测算口径）"],
  ];

  const rangeRows: string[][] = [];
  if (calc.monthly_revenue_range) rangeRows.push(["月营收区间", formatRange(calc.monthly_revenue_range)]);
  if (calc.monthly_net_profit_range) rangeRows.push(["月净利区间", formatRange(calc.monthly_net_profit_range)]);
  if (calc.payback_months_range) rangeRows.push(["回本周期区间", formatRange(calc.payback_months_range)]);

  const initialRows: ReactNode[][] = (calc.initial_investment_items ?? []).map((item) => [
    item.label || item.key,
    formatMoney(item.amount),
    item.note || "—",
    item.source ? formatSourceLabel(item.source) : "—",
  ]);
  initialRows.push(["初始投入合计", formatMoney(calc.total_initial_investment), "一次性投入合计", "—"]);

  const monthlyRows: ReactNode[][] = (calc.monthly_cost_items ?? []).map((item) => [
    item.label || item.key,
    formatMoney(item.amount),
    item.note || "—",
    item.source ? formatSourceLabel(item.source) : "—",
  ]);
  monthlyRows.push(["月总成本（合计）", formatMoney(calc.monthly_total_cost), "稳态月口径（由计算引擎给出）", "—"]);
  monthlyRows.push(["月净利", formatMoney(calc.monthly_net_profit), "稳态月口径（由计算引擎给出）", "—"]);

  const scenarioLabels: Record<string, string> = {
    optimistic: "乐观",
    neutral: "中性",
    pessimistic: "悲观",
  };
  const scenarioRows: ReactNode[][] = ["optimistic", "neutral", "pessimistic"].flatMap((key) => {
    const scenario = calc.scenarios?.[key];
    if (!scenario) return [];
    return [
      [
        scenario.label || scenarioLabels[key] || key,
        formatPeople(scenario.daily_customers),
        formatMoney(scenario.monthly_revenue),
        formatMoney(scenario.monthly_total_cost),
        formatMoney(scenario.monthly_net_profit),
        formatMonths(scenario.payback_months),
        formatMonths(scenario.cumulative_payback_month),
        formatPeople(scenario.break_even_daily_customers),
        scenario.note || "—",
      ],
    ];
  });

  const hints = result.hints ?? [];
  const warnings = result.warnings ?? [];

  return (
    <div className="stack">
      {hints.length ? (
        <Banner tone="info" title="参数提示（不阻断）">
          <ul className="calc-bullet-list">
            {hints.map((hint, index) => (
              <li key={`${hint}-${index}`}>{hint}</li>
            ))}
          </ul>
        </Banner>
      ) : null}
      {warnings.length ? (
        <Banner tone="warn" title="测算提示（warnings）">
          <ul className="calc-bullet-list">
            {warnings.map((warning, index) => (
              <li key={`${warning}-${index}`}>{warning}</li>
            ))}
          </ul>
        </Banner>
      ) : null}

      <Card heading="核心关键指标（附来源标记）" hint="每次参数变动自动重算">
        <div className="stack">
          {rangeRows.length ? (
            <SimpleTable
              headers={["区间结果（低 / 中 / 高）", "结果"]}
              rows={rangeRows}
              caption="区间结果"
            />
          ) : null}
          <SimpleTable
            headers={["关键指标", "数值", "来源标记"]}
            rows={keyMetricRows}
            caption="核心关键指标"
            numericColumns={[1]}
          />
          {calc.payback_note ? <Banner tone="info">{calc.payback_note}</Banner> : null}
          <p className="hint muted">
            静态回本 = 初始投入 ÷ 稳态月净利（旧口径，不计爬坡期与时间价值）；累计回本 = 计入爬坡期后累计净现金流首次转正的月份（未启用爬坡时二者相同）。
          </p>
          {calc.ramp?.length ? (
            <p className="hint muted">
              已启用爬坡期系数：{calc.ramp.map((x) => String(Number(x))).join("、")}
            </p>
          ) : null}
          {calc.budget_status === "within" ? (
            <Banner tone="ok">预算评估：{budgetText(calc)}</Banner>
          ) : calc.budget_status === "over" ? (
            <Banner tone="warn">预算评估：{budgetText(calc)}</Banner>
          ) : (
            <p className="hint muted">预算评估：未设置预算。</p>
          )}
        </div>
      </Card>

      <Card heading="初始投入明细与月度损益表（稳态月，P&L）" hint="数值来自计算引擎，不在前端重算">
        <div className="stack">
          <h4 className="calc-subhead">初始投入明细</h4>
          <SimpleTable
            headers={["项目", "金额", "说明", "来源"]}
            rows={initialRows}
            caption="初始投入明细"
            numericColumns={[1]}
          />
          <h4 className="calc-subhead">月度损益表（稳态月，P&L）</h4>
          <SimpleTable
            headers={["项目", "金额", "说明", "来源"]}
            rows={monthlyRows}
            caption="月度损益表"
            numericColumns={[1]}
          />
        </div>
      </Card>

      <Card heading="三情景（乐观 / 中性 / 悲观）" hint="双向条形图：负值表示月亏损">
        <div className="stack">
          <ScenarioBarChart scenarios={calc.scenarios} />
          {scenarioRows.length ? (
            <SimpleTable
              headers={["情景", "日客流（人/日）", "月营收", "月总成本", "月净利", "静态回本", "累计回本", "保本日客流", "说明"]}
              rows={scenarioRows}
              caption="三情景测算结果"
              numericColumns={[1, 2, 3, 4, 5, 6, 7]}
            />
          ) : (
            <p className="hint muted">无三情景结果。</p>
          )}
          <p className="hint muted">
            情景由客流系数与食材率变动驱动；保守风险偏好会采用更保守的悲观情景参数（见画像规则）。
          </p>
        </div>
      </Card>

      <Card heading="累计净现金流（中性 / 乐观，基线情景）" hint="按当前爬坡系数与三情景月净利生成可视化">
        <div className="stack">
          <CashflowTimelineChart
            scenarios={calc.scenarios}
            ramp={calc.ramp}
            initialInvestment={calc.total_initial_investment}
            months={72}
            title="累计净现金流"
          />
          <p className="hint muted">
            折线仅作可视化呈现；淡旺季逐月口径见「概率压力与合同」Tab 中启用后的时间轴与指标。
          </p>
        </div>
      </Card>

      <SensitivityCard />

      <Collapsible
        heading="画像规则适配记录（按画像调整参数）"
        badge={`${result.profile_rules?.rules?.length ?? 0} 条`}
        defaultOpen
      >
        {result.profile_rules ? (
          <>
            <ProfileRulesTable
              rules={result.profile_rules.rules ?? []}
              fieldLabels={Object.fromEntries(
                Object.entries(meta?.param_field_meta ?? {}).map(([key, info]) => [key, info.label]),
              )}
            />
            {result.profile_rules.warnings?.length ? (
              <Banner tone="warn" title="规则提示">
                <ul className="calc-bullet-list">
                  {result.profile_rules.warnings.map((warning, index) => (
                    <li key={`${warning}-${index}`}>{warning}</li>
                  ))}
                </ul>
              </Banner>
            ) : null}
          </>
        ) : (
          <p className="muted">尚未获取画像规则适配结果。</p>
        )}
      </Collapsible>
    </div>
  );
}

function SensitivityCard(): JSX.Element {
  const { state } = useCalcContext();
  const calc = state.evalResult?.calc;
  const [metric, setMetric] = useState<TornadoMetricKey>("monthly_net_profit");
  if (!calc) return <></>;

  const sensitivityRows: ReactNode[][] = (calc.sensitivity ?? []).map((point) => [
    point.factor_label || point.factor,
    formatRuleValue(point.value),
    formatMoney(point.monthly_revenue),
    formatMoney(point.monthly_net_profit),
    formatMonths(point.payback_months),
    formatPeople(point.break_even_daily_customers),
    point.is_base ? "是" : "",
    point.note || "—",
  ]);

  const tornadoRows: ReactNode[][] = (calc.tornado ?? []).map((item: TornadoItem) => {
    const itemMetric = item.target_metric || "monthly_net_profit";
    return [
      item.factor_label || item.factor,
      TORNADO_METRIC_LABELS[itemMetric] || itemMetric,
      formatRuleValue(item.low_value),
      formatRuleValue(item.high_value),
      formatTornadoTarget(item.low_target, itemMetric),
      formatTornadoTarget(item.base_target, itemMetric),
      formatTornadoTarget(item.high_target, itemMetric),
      item.swing !== null && item.swing !== undefined
        ? formatTornadoTarget(Math.abs(Number(item.swing)), itemMetric)
        : "—",
      item.note || "—",
    ];
  });

  return (
    <Card heading="多因素敏感性（单因素表 + 龙卷风图）" hint="按摆幅降序；单位不混用">
      <div className="stack">
        {sensitivityRows.length ? (
          <>
            <SimpleTable
              headers={["因子", "取值", "月营收", "月净利", "静态回本", "保本日客流", "基准档", "说明"]}
              rows={sensitivityRows}
              caption="多因素敏感性表"
              numericColumns={[1, 2, 3, 4, 5]}
            />
            <p className="hint muted">档位围绕基准自适应；基准档以「基准档=是」标注。</p>
          </>
        ) : (
          <p className="hint muted">无敏感性结果。</p>
        )}
        <div className="calc-inline-controls">
          <span className="hint muted">龙卷风目标指标</span>
          {TORNADO_METRICS.map((item) => (
            <Chip
              key={item.key}
              active={metric === item.key}
              onClick={() => setMetric(item.key)}
            >
              {item.label}
            </Chip>
          ))}
        </div>
        <TornadoChart items={calc.tornado} metric={metric} />
        <p className="hint muted">
          龙卷风按摆幅降序；月净利（元/月）与回本周期（月）分图展示，避免单位混用。
        </p>
        {tornadoRows.length ? (
          <SimpleTable
            headers={["因素", "目标指标", "低档取值", "高档取值", "低档目标", "基准目标", "高档目标", "摆幅", "说明"]}
            rows={tornadoRows}
            caption="龙卷风敏感性数据表"
            numericColumns={[2, 3]}
          />
        ) : null}
      </div>
    </Card>
  );
}

function SourcesCard(): JSX.Element {
  const { state } = useCalcContext();
  const sources = useMemo(() => {
    const result = state.evalResult;
    const peerSources = (result?.peer_pairs ?? []).flatMap((pair) => pair.revenue?.sources ?? []);
    const list = [
      ...(result?.calc?.sources ?? []),
      ...(result?.revenue?.sources ?? []),
      ...peerSources,
    ];
    const seen = new Set<string>();
    return list.filter((source) => {
      if (!source) return false;
      const key = `${source.kind ?? ""}|${source.label ?? ""}|${source.month ?? ""}|${source.tool ?? ""}|${source.is_mock ? "m" : "l"}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [state.evalResult]);

  return (
    <Collapsible heading="数据来源与测算来源" badge={`${sources.length} 条`} defaultOpen={false}>
      <SourceList sources={sources} />
      <p className="hint muted">
        数据来源均标注来源类型、调用工具、统计月份与数据性质（示例数据 mock / 实时）；指数不是人数，月均非实时。
      </p>
    </Collapsible>
  );
}

export default function CoreTab(): JSX.Element {
  const { state, meta, dispatch } = useCalcContext();
  if (!state.params) return <></>;

  return (
    <div className="stack calc-tab-stack">
      <TemplateCard />
      <Card heading="成本参数来源核对" hint="R3：示例默认值 → 用户核对">
        <div className="stack">
          <CheckboxField
            label="我已按实际加盟 / 租金 / 装修 / 人工报价核对成本参数（勾选后不再标注为示例默认值）"
            checked={state.defaultsConfirmed}
            onChange={(checked) => dispatch({ type: "SET_DEFAULTS_CONFIRMED", value: checked })}
          />
          {state.defaultsConfirmed ? (
            <Banner tone="ok">
              成本参数已核对：来源按「用户输入 / 已核对」标注（defaults_used=False）。
            </Banner>
          ) : (
            <Banner tone="warn" title="示例默认值">
              成本参数初始为示例默认值，需按实际加盟 / 租金 / 装修 / 人工报价核实（defaults_used=True；核对后请勾选上方确认项）。
            </Banner>
          )}
        </div>
      </Card>

      <Card heading="成本参数表单（分组）" hint="仅「基础信息」默认展开；修改任意字段 300ms 防抖自动重算">
        <ParamForm
          meta={meta}
          params={state.params}
          onChange={(patch) => dispatch({ type: "PATCH_PARAMS", patch })}
        />
      </Card>

      <RevenueSection />
      <ClaimSection />
      <DecisionSupportSection />
      <CoreResultsSection />
      <SourcesCard />
    </div>
  );
}
