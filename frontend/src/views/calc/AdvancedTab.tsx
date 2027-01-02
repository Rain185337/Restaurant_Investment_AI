/**
 * Tab 2「概率压力与合同（P1 / P2-2）」：
 * 双渠道 / 产能上限 / 淡旺季开关与表单 → 蒙特卡洛概率指标 + 3 张分布直方图
 * → 淡旺季现金流时间轴 → 租约与加盟合同生命周期表单与 NPV / IRR / 覆盖比 / 空烧 / 峰值资金需求。
 * 所有开关默认关闭，并明确标注「不改动 P0 基线数字」。
 */
import type { JSX } from "react";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import MetricCard from "@/components/ui/MetricCard";
import {
  CashflowTimelineChart,
  MonteCarloHistChart,
} from "@/components/charts";
import { formatMoney, formatMonths, formatPercent } from "@/utils/format";
import { useCalcContext } from "./context";
import { CheckboxField, NumberInput, SimpleTable } from "./inputs";

function ChannelSeasonCard(): JSX.Element {
  const { forms, patchForms, meta } = useCalcContext();
  const sample = (meta?.channel_defaults_sample ?? {}) as Record<string, any>;
  const hasSample = Object.keys(sample).length > 0;
  const sampleText = hasSample
    ? `品类渠道默认：${sample.category_key ?? "generic"}（外卖占比 ${formatPercent(
        Number(sample.default_delivery_share ?? 0.3),
      )}；产能参考 面积×${Number(sample.max_orders_per_sqm_day ?? 8)} 单/㎡·日、员工×${Number(
        sample.max_orders_per_employee_day ?? 90,
      )} 单/人·日；骑行可达圈来自位置快照 reach.bike，修正范围 [0.85, 1.15]）。`
    : "";

  return (
    <Card
      heading="双渠道 / 产能上限 / 淡旺季（P1；默认关闭，不改动 P0 基线数字）"
      hint="开启后才进入双渠道拆分、产能封顶与 12 个月季节系数"
    >
      <div className="stack">
        <CheckboxField
          label="启用双渠道营收与成本联动（堂食 + 外卖；平台佣金仅对外卖营收计提、包材按外卖单量计）"
          checked={forms.channelEnabled}
          onChange={(checked) => patchForms({ channelEnabled: checked })}
          help="默认关闭：关闭时堂食/外卖不拆分，保持与 P0 基线数字逐位一致。"
        />
        <div className="calc-form-grid">
          <NumberInput
            label="外卖订单占比（%）"
            value={forms.deliverySharePct}
            min={0}
            max={100}
            step={5}
            onChange={(value) => patchForms({ deliverySharePct: value })}
          />
          <NumberInput
            label="外卖客单价系数（相对堂食）"
            value={forms.deliveryAovMultiplier}
            min={0.5}
            max={3}
            step={0.05}
            onChange={(value) => patchForms({ deliveryAovMultiplier: value })}
          />
          <NumberInput
            label="外卖平台有效扣点（%，仅外卖营收）"
            value={forms.deliveryCommissionPct}
            min={0}
            max={100}
            step={1}
            onChange={(value) => patchForms({ deliveryCommissionPct: value })}
          />
          <NumberInput
            label="单均外卖包材费（元/单）"
            value={forms.packagingCostPerOrder}
            min={0}
            max={50}
            step={0.1}
            onChange={(value) => patchForms({ packagingCostPerOrder: value })}
          />
        </div>
        <CheckboxField
          label="启用产能上限封顶（日客流超过 Q_max 时截断；默认仅诊断预警并触发 CAPACITY_EXCEEDED）"
          checked={forms.capAtCapacity}
          onChange={(checked) => patchForms({ capAtCapacity: checked })}
          help="默认关闭：不勾选时仅诊断预警、不截断日客流。"
        />
        {sampleText ? <p className="hint muted">{sampleText}</p> : null}

        <hr className="divider" />
        <CheckboxField
          label="启用淡旺季 12 个月季节系数与爬坡期逐月现金流时间轴（SEASONAL_CASH_CRUNCH）"
          checked={forms.seasonEnabled}
          onChange={(checked) => patchForms({ seasonEnabled: checked })}
          help="默认关闭：关闭时不生成淡旺季现金流时间轴，基线回本口径不变。"
        />
        <div className="calc-form-grid">
          <NumberInput
            label="开业月份（1~12 月；用于对齐 12 个月季节系数）"
            value={forms.openingMonth}
            min={1}
            max={12}
            step={1}
            onChange={(value) => patchForms({ openingMonth: value })}
          />
        </div>
        <p className="hint muted">
          季节系数来自 config/category_profiles.yaml（12 个月算术均值 = 1.0）；淡旺季与爬坡叠加后最大累计经营现金缺口超过流动资金时触发 SEASONAL_CASH_CRUNCH。
        </p>
      </div>
    </Card>
  );
}

function MonteCarloCard(): JSX.Element {
  const { state } = useCalcContext();
  const mc = state.evalResult?.monte_carlo ?? null;

  if (!mc) {
    return (
      <Card heading="蒙特卡洛概率压力测试（P1-2）">
        <Banner tone="info">完成测算后展示概率指标与 3 张分布直方图（稳态月净利 / 首年累计经营利润 / 回本周期）。</Banner>
      </Card>
    );
  }

  const recoverableProb =
    mc.recoverable_prob !== null && mc.recoverable_prob !== undefined
      ? Number(mc.recoverable_prob)
      : Math.max(0, 1 - Number(mc.unrecoverable_prob ?? 0));
  const overallP50 = mc.payback_overall_p50;
  const overallP90 = mc.payback_overall_p90;
  const lossProbText = formatPercent(mc.first_year_loss_prob);
  const crunchProbText = formatPercent(mc.cash_crunch_prob);

  const rows: string[][] = [
    [
      "稳态月净利 P10 / P50 / P90",
      `${formatMoney(mc.profit_p10)} / ${formatMoney(mc.profit_p50)} / ${formatMoney(mc.profit_p90)}`,
    ],
    ["稳态月亏损概率", formatPercent(mc.monthly_loss_prob)],
    [
      "首年累计经营利润 P10 / P50 / P90",
      `${formatMoney(mc.first_year_profit_p10)} / ${formatMoney(mc.first_year_profit_p50)} / ${formatMoney(mc.first_year_profit_p90)}`,
    ],
    ["首年累计经营亏损概率", lossProbText],
    [
      "回本周期 P50 / P90（全样本，月）",
      `${overallP50 !== null && overallP50 !== undefined ? formatMonths(overallP50) : "不可回本"} / ${
        overallP90 !== null && overallP90 !== undefined ? formatMonths(overallP90) : "不可回本"
      }`,
    ],
    [
      `回本周期 P50 / P90（仅可回本样本，占比 ${formatPercent(recoverableProb)}，月）`,
      `${mc.payback_p50 !== null && mc.payback_p50 !== undefined ? formatMonths(mc.payback_p50) : "—"} / ${
        mc.payback_p90 !== null && mc.payback_p90 !== undefined ? formatMonths(mc.payback_p90) : "—"
      }`,
    ],
    [
      "不可回本概率 / 阈值内回本概率",
      `${formatPercent(mc.unrecoverable_prob)} / ${formatPercent(mc.payback_within_threshold_prob)}（阈值 ${Number(
        mc.threshold_months ?? 0,
      ).toFixed(0)} 个月）`,
    ],
    ["首年流动资金击穿概率", crunchProbText],
  ];

  const tone =
    Number(mc.first_year_loss_prob ?? 0) >= 0.4 || Number(mc.cash_crunch_prob ?? 0) >= 0.5
      ? "warn"
      : "info";

  return (
    <Card heading="蒙特卡洛概率压力测试（P1-2）" hint="固定随机种子可复现；不是真实发生概率">
      <div className="stack">
        <Banner tone={tone}>
          <strong>
            蒙特卡洛模拟（{mc.n_trials ?? "—"} 次，seed={mc.seed ?? "—"})
          </strong>
          ：首年累计经营亏损概率 <strong className="num">{lossProbText}</strong>（警戒线 25% / 40%）；首年流动资金击穿概率{" "}
          <strong className="num">{crunchProbText}</strong>（警戒线 30% / 50%）。
        </Banner>
        <SimpleTable headers={["概率指标", "结果"]} rows={rows} caption="蒙特卡洛概率指标" numericColumns={[1]} />
        <div className="calc-hist-grid">
          <div className="calc-chart-block">
            <h4 className="calc-subhead">稳态月净利分布</h4>
            <MonteCarloHistChart monteCarlo={mc} kind="steady_profit" />
          </div>
          <div className="calc-chart-block">
            <h4 className="calc-subhead">首年累计经营利润分布</h4>
            <MonteCarloHistChart monteCarlo={mc} kind="first_year_profit" />
          </div>
          <div className="calc-chart-block">
            <h4 className="calc-subhead">回本周期分布（可回本样本）</h4>
            <MonteCarloHistChart monteCarlo={mc} kind="payback" />
          </div>
        </div>
        <p className="hint muted">
          模拟概率基于所设输入分布假设（日客流/客单价/食材成本率/初始投入超支/外卖占比联合抽样，固定种子可复现），不是真实发生概率，也不构成投资建议。
        </p>
      </div>
    </Card>
  );
}

function CashflowTimelineCard(): JSX.Element {
  const { state, forms } = useCalcContext();
  const timeline = state.evalResult?.cashflow_timeline ?? null;

  if (!timeline) {
    return (
      <Card heading="淡旺季与爬坡期现金流时间轴（P1-1）">
        <Banner tone="info">
          {forms.seasonEnabled
            ? "已启用淡旺季，但当前尚无时间轴结果（请先完成有效测算）。"
            : "淡旺季现金流时间轴未启用：可勾选上方「启用淡旺季 12 个月季节系数与爬坡期逐月现金流时间轴」后查看。"}
        </Banner>
      </Card>
    );
  }

  const pb = timeline.seasonal_payback_month;
  const pbText = pb !== null && pb !== undefined ? `${Number(pb).toFixed(2)} 个月` : "600 个月内未转正";
  const curve = timeline.seasonality_curve ?? [];
  const rows: string[][] = [
    ["开业月份", `${Number(timeline.opening_month ?? 1)} 月`],
    ["12 个月季节系数", `[${curve.map((x) => String(Number(x))).join(", ")}]`],
    ["含爬坡 + 淡旺季累计回本", pbText],
    ["最大累计经营现金缺口", formatMoney(timeline.peak_operating_deficit)],
    [
      "现金流谷底",
      timeline.trough_month !== null && timeline.trough_month !== undefined
        ? `第 ${timeline.trough_month} 个经营月（${timeline.trough_calendar_month} 月）`
        : "未出现累计经营现金缺口",
    ],
    [
      "流动资金 / 是否击穿",
      `${formatMoney(timeline.working_capital)} / ${
        timeline.working_capital_breached ? "已击穿（SEASONAL_CASH_CRUNCH）" : "未击穿"
      }`,
    ],
  ];

  return (
    <Card heading="淡旺季与爬坡期现金流时间轴（P1-1）" hint={`开业月份 ${timeline.opening_month ?? 1} 月`}>
      <div className="stack">
        <p className="calc-point-line">
          <strong>含淡旺季累计回本</strong>：{pbText}
          <span className="sep">｜</span>
          <strong>最大累计经营现金缺口</strong>：{formatMoney(timeline.peak_operating_deficit)}
          <span className="sep">｜</span>
          {timeline.working_capital_breached ? "已超过流动资金" : "在流动资金可覆盖范围内"}
          {timeline.seasonality_source ? (
            <>
              <span className="sep">｜</span>
              <span className="muted">季节系数来源：{timeline.seasonality_source}</span>
            </>
          ) : null}
        </p>
        <SimpleTable headers={["项目", "结果"]} rows={rows} caption="淡旺季现金流指标" numericColumns={[1]} />
        <CashflowTimelineChart timeline={timeline} title="淡旺季 + 爬坡期累计现金流" />
        <p className="hint muted">
          逐月现金流口径与确定性测算一致（变动成本率 =（月总成本 − 固定成本）÷ 月营收），为模型假设不构成承诺。
        </p>
      </div>
    </Card>
  );
}

function ContractCard(): JSX.Element {
  const { forms, patchForms, meta, state } = useCalcContext();
  const defaults = (meta?.contract_defaults ?? {}) as Record<string, any>;
  const leaseDefaults = (defaults.lease ?? {}) as Record<string, any>;
  const frDefaults = (defaults.franchise ?? {}) as Record<string, any>;
  const lifecycle = state.evalResult?.lifecycle ?? null;
  const enabled = Boolean(lifecycle?.enabled);

  const defaultNote = `以下预填值为行业常见参考（示例假设，非官方统计）：租期 ${
    leaseDefaults.lease_term_months ?? 36
  } 个月、装修期 ${leaseDefaults.pre_open_decoration_months ?? 2} 个月、免租 ${
    leaseDefaults.rent_free_months ?? 1
  } 个月、年递增 ${(Number(leaseDefaults.annual_escalation_rate ?? 0.05) * 100).toFixed(0)}%；启用后才进入生命周期现金流与合同风险规则，不启用时与 P0/P1 结果逐位一致。`;

  const pb = lifecycle?.lifecycle_payback_month;
  const ratio = lifecycle?.lease_coverage_ratio;
  const irr = lifecycle?.irr_annual;
  const lifecycleRows: string[][] = enabled && lifecycle
    ? [
        [
          "租期 / 装修期 / 免租期（月）",
          `${lifecycle.lease_term_months ?? "—"} / ${Number(lifecycle.pre_open_decoration_months ?? 0)} / ${Number(
            lifecycle.rent_free_months ?? 0,
          )}`,
        ],
        [
          "开业前空烧（元）",
          `${formatMoney(lifecycle.pre_open_cash_burn)}（租金 ${formatMoney(lifecycle.pre_open_rent_burn)}）`,
        ],
        [
          "生命周期真实回本 / 租期覆盖比",
          `${pb !== null && pb !== undefined ? `${Number(pb).toFixed(2)} 个月` : "租期内不可回本"} / ${
            ratio !== null && ratio !== undefined ? Number(ratio).toFixed(2) : "—"
          }`,
        ],
        [
          "回本后剩余盈利窗口",
          `${Number(lifecycle.post_payback_profit_months ?? 0).toFixed(2)} 个月${
            lifecycle.payback_within_lease ? "" : "（租期内尚未回本）"
          }`,
        ],
        [
          "租期累计净收益（不含 / 含退押金）",
          `${formatMoney(lifecycle.lease_term_net_profit)} / ${formatMoney(lifecycle.lease_term_net_profit_with_deposit)}`,
        ],
        [
          "NPV / 年化 IRR",
          `${formatMoney(lifecycle.npv)} / ${
            irr !== null && irr !== undefined ? formatPercent(Number(irr)) : "—（无有效实根）"
          }`,
        ],
        [
          "峰值总资金需求（元）",
          `${formatMoney(lifecycle.peak_total_cash_need)}（经营谷底缺口 ${formatMoney(
            lifecycle.peak_operating_deficit,
          )}）`,
        ],
      ]
    : [];

  return (
    <Card
      heading="租约与加盟合同生命周期（P2-2；默认关闭）"
      hint="启用后测算免租期 / 递增 / 抽成取高 / NPV / IRR 与合同风险"
    >
      <div className="stack">
        <p className="hint muted">{defaultNote}</p>
        <div className="calc-form-grid">
          <CheckboxField
            label="启用租约生命周期（lease_contract）"
            checked={forms.leaseEnabled}
            onChange={(checked) => patchForms({ leaseEnabled: checked })}
            help="默认关闭：不勾选时与 P0/P1 结果逐位一致。"
          />
          <CheckboxField
            label="启用加盟合同体检（franchise_contract）"
            checked={forms.franchiseEnabled}
            onChange={(checked) => patchForms({ franchiseEnabled: checked })}
            help="默认关闭：不勾选时与 P0/P1 结果逐位一致。"
          />
          <NumberInput
            label="年化折现率（%，用于 NPV）"
            value={forms.discountPct}
            min={0}
            max={50}
            step={0.5}
            onChange={(value) => patchForms({ discountPct: value })}
          />
        </div>

        <h4 className="calc-subhead">租约条款（lease_contract）</h4>
        <div className="calc-form-grid">
          <NumberInput label="租期（月）" value={forms.leaseTerm} min={1} max={120} step={1} onChange={(v) => patchForms({ leaseTerm: v })} />
          <NumberInput label="装修期（月）" value={forms.leaseDecoration} min={0} max={24} step={0.5} onChange={(v) => patchForms({ leaseDecoration: v })} />
          <NumberInput label="免租期（月）" value={forms.leaseRentFree} min={0} max={24} step={0.5} onChange={(v) => patchForms({ leaseRentFree: v })} />
          <NumberInput label="年租金递增（%）" value={forms.leaseEscalationPct} min={0} max={50} step={0.5} onChange={(v) => patchForms({ leaseEscalationPct: v })} />
          <NumberInput label="商场抽成率（%，与保底取高）" value={forms.leasePctRentPct} min={0} max={50} step={0.5} onChange={(v) => patchForms({ leasePctRentPct: v })} />
          <NumberInput label="独立物业费（元/月）" value={forms.leasePropertyFee} min={0} step={100} onChange={(v) => patchForms({ leasePropertyFee: v })} />
          <NumberInput label="年度续约/管理费（元/年）" value={forms.leaseRenewalFee} min={0} step={500} onChange={(v) => patchForms({ leaseRenewalFee: v })} />
          <NumberInput label="强制翻新成本（元）" value={forms.leaseRenovCost} min={0} step={1000} onChange={(v) => patchForms({ leaseRenovCost: v })} />
          <NumberInput label="强制翻新周期（月，0=不翻新）" value={forms.leaseRenovCycle} min={0} max={120} step={1} onChange={(v) => patchForms({ leaseRenovCycle: v })} />
        </div>
        <div className="calc-form-grid">
          <CheckboxField
            label="租期末退还租金押金"
            checked={forms.leaseDepositRefundable}
            onChange={(checked) => patchForms({ leaseDepositRefundable: checked })}
          />
          <CheckboxField
            label="免租期同时免物业费"
            checked={forms.leaseFreeCoversProperty}
            onChange={(checked) => patchForms({ leaseFreeCoversProperty: checked })}
          />
        </div>

        <h4 className="calc-subhead">加盟合同条款（franchise_contract）</h4>
        <div className="calc-form-grid">
          <NumberInput label="加盟授权期（月）" value={forms.frAuth} min={1} max={120} step={1} onChange={(v) => patchForms({ frAuth: v })} />
          <NumberInput label="区域保护半径（米，0=无保护）" value={forms.frRadius} min={0} max={5000} step={50} onChange={(v) => patchForms({ frRadius: v })} />
          <NumberInput label="强制供应链加价（百分点，如 4 = +4pp）" value={forms.frMarkupPp} min={0} max={50} step={0.5} onChange={(v) => patchForms({ frMarkupPp: v })} />
          <NumberInput label="加盟年度管理/续约费（元/年，与租约择一）" value={forms.frRenewalFee} min={0} step={500} onChange={(v) => patchForms({ frRenewalFee: v })} />
          <NumberInput label="加盟强制翻新成本（元）" value={forms.frRenovCost} min={0} step={1000} onChange={(v) => patchForms({ frRenovCost: v })} />
          <NumberInput label="加盟强制翻新周期（月）" value={forms.frRenovCycle} min={0} max={120} step={1} onChange={(v) => patchForms({ frRenovCycle: v })} />
          <NumberInput label="品牌履约押金（元）" value={forms.frDeposit} min={0} step={1000} onChange={(v) => patchForms({ frDeposit: v })} />
        </div>
        <CheckboxField
          label="品牌履约押金不可退还"
          checked={forms.frDepositNonRefund}
          onChange={(checked) => patchForms({ frDepositNonRefund: checked })}
        />

        {enabled && lifecycle ? (
          <div className="stack calc-lifecycle-result">
            <h4 className="calc-subhead">合同生命周期结果（P2-2）</h4>
            <div className="calc-metric-grid">
              <MetricCard
                label="NPV（净现值）"
                text={formatMoney(lifecycle.npv)}
                detail={`年化折现率 ${formatPercent(Number(lifecycle.discount_rate_annual ?? 0.08))}`}
                countUp={false}
              />
              <MetricCard
                label="年化 IRR"
                text={irr !== null && irr !== undefined ? formatPercent(Number(irr)) : "—（无有效实根）"}
                detail={lifecycle.irr_note || "纯标准库二分法"}
                countUp={false}
              />
              <MetricCard
                label="租期覆盖比"
                text={ratio !== null && ratio !== undefined ? Number(ratio).toFixed(2) : "—"}
                detail={lifecycle.payback_within_lease ? "租期内已回本" : "租期内未回本"}
                countUp={false}
              />
              <MetricCard
                label="开业前空烧"
                text={formatMoney(lifecycle.pre_open_cash_burn)}
                detail={`其中租金空烧 ${formatMoney(lifecycle.pre_open_rent_burn)}`}
                countUp={false}
              />
              <MetricCard
                label="峰值资金需求"
                text={formatMoney(lifecycle.peak_total_cash_need)}
                detail={`经营谷底缺口 ${formatMoney(lifecycle.peak_operating_deficit)}`}
                countUp={false}
              />
              <MetricCard
                label="生命周期真实回本"
                text={pb !== null && pb !== undefined ? `${Number(pb).toFixed(2)} 个月` : "租期内不可回本"}
                detail={`租期 ${lifecycle.lease_term_months ?? "—"} 个月`}
                countUp={false}
              />
            </div>
            <SimpleTable
              headers={["项目", "结果", "口径"]}
              rows={lifecycleRows}
              caption="租约与加盟合同生命周期结果"
            />
            {(lifecycle.warnings ?? []).length ? (
              <Banner tone="warn" title="合同生命周期提示">
                <ul className="calc-bullet-list">
                  {(lifecycle.warnings ?? []).map((warning, index) => (
                    <li key={`${warning}-${index}`}>{warning}</li>
                  ))}
                </ul>
              </Banner>
            ) : null}
            <p className="hint muted">
              合同生命周期为逐月确定性推算（含淡旺季/爬坡/递增/抽成/续约/翻新），合同条款为回填假设，不构成承诺，需按真实文本核实。
            </p>
          </div>
        ) : (
          <p className="hint muted">
            未启用合同生命周期：勾选「启用租约生命周期 / 启用加盟合同体检」后展示 NPV / IRR / 租期覆盖比 / 开业前空烧 / 峰值资金需求。
          </p>
        )}
      </div>
    </Card>
  );
}

export default function AdvancedTab(): JSX.Element {
  const { state } = useCalcContext();
  const calc = state.evalResult?.calc ?? null;

  return (
    <div className="stack calc-tab-stack">
      <Banner tone="info" title="P1 / P2-2 高级开关默认关闭">
        双渠道、产能封顶、淡旺季与租约/加盟合同生命周期均默认关闭且不改动 P0 基线数字；开启后 300ms 防抖自动重算。
      </Banner>
      <ChannelSeasonCard />
      <MonteCarloCard />
      <CashflowTimelineCard />
      <ContractCard />
      {!calc ? (
        <Banner tone="warn">当前尚无确定性测算结果：修正参数校验错误后，概率压力与合同结果会自动刷新。</Banner>
      ) : null}
    </div>
  );
}
