/**
 * 03 测算与方案对比视图。
 * 无方案空态 → 顶部 Sticky KPI 实时条（300ms 防抖调用 /calc/evaluate）→ 4 个分段 Tab：
 * ① 核心参数与测算 ② 概率压力与合同（P1 / P2-2）③ 多点位批量筛选（P2-1）④ 保存与多方案对比。
 */
import { useCallback, useEffect, useMemo, useRef, useState, type JSX } from "react";
import PageHeader from "@/components/layout/PageHeader";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import EmptyState from "@/components/ui/EmptyState";
import PillButton from "@/components/ui/PillButton";
import Tabs, { tabPanelId } from "@/components/ui/Tabs";
import Tag from "@/components/ui/Tag";
import { useToast } from "@/components/ui/ToastProvider";
import { useDebounce } from "@/hooks";
import { api, ApiError } from "@/api/client";
import { useWorkspace } from "@/store/workspace";
import type {
  ApplyTemplateResponse,
  EvaluateResponse,
  GeneratedPlanPayload,
  MetaResponse,
  TemplateMeta,
} from "@/types/api";
import {
  formatGateStatus,
  formatMoney,
  formatMonths,
  formatPercent,
  formatPeople,
  gateStatusTone,
} from "@/utils/format";
import { CalcContext, type CalcContextValue, type CalcEvalError } from "./context";
import {
  buildEvaluatePayload,
  calcOptionsFromForms,
  defaultCalcForms,
  hydrateFormsFromOptions,
  mergeTemplates,
  type CalcForms,
} from "./model";
import CoreTab from "./CoreTab";
import AdvancedTab from "./AdvancedTab";
import ScreeningTab from "./ScreeningTab";
import SaveCompareTab from "./SaveCompareTab";
import "./calc.css";

const TABS = [
  { key: "core", label: "核心参数与测算" },
  { key: "advanced", label: "概率压力与合同" },
  { key: "screening", label: "多点位批量筛选" },
  { key: "save", label: "保存与多方案对比" },
];

function errorMessageOf(err: unknown, fallback: string): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

interface KpiRibbonProps {
  result: EvaluateResponse | null;
  evalError: CalcEvalError | null;
  evaluating: boolean;
  pending: boolean;
  totalWarnings: number;
}

function StickyKpiRibbon({
  result,
  evalError,
  evaluating,
  pending,
  totalWarnings,
}: KpiRibbonProps): JSX.Element {
  const calc = result?.calc ?? null;
  const gate = result?.decision_support?.decision_gate ?? null;
  const statusText = evalError
    ? "校验未通过，已保留上次有效结果"
    : pending
      ? "参数已变更，300ms 后自动重算"
      : evaluating
        ? "正在重算…"
        : result
          ? "已与最新参数同步"
          : "等待首次测算…";
  const statusTone = evalError ? "bad" : evaluating || pending ? "warn" : "ok";

  return (
    <section className="calc-ribbon" aria-label="测算实时 KPI 摘要">
      <div className="calc-ribbon-track">
        <div className="calc-kpi">
          <div className="l">初始投入</div>
          <div className="v num">{calc ? formatMoney(calc.total_initial_investment) : "—"}</div>
          <div className="d">一次性投入合计</div>
        </div>
        <div className="calc-kpi">
          <div className="l">月净利（中性）</div>
          <div className={`v num${calc && calc.monthly_net_profit < 0 ? " bad" : ""}`}>
            {calc ? formatMoney(calc.monthly_net_profit) : "—"}
          </div>
          <div className="d">
            {calc ? `净利率 ${formatPercent(calc.profit_margin)}` : "稳态月口径"}
          </div>
        </div>
        <div className="calc-kpi">
          <div className="l">静态 / 累计回本</div>
          <div className="v num">{calc ? formatMonths(calc.payback_months) : "—"}</div>
          <div className="d">累计 {calc ? formatMonths(calc.cumulative_payback_month) : "—"}</div>
        </div>
        <div className="calc-kpi">
          <div className="l">保本日客流</div>
          <div className="v num">
            {calc ? formatPeople(calc.break_even_daily_customers) : "—"}
          </div>
          <div className="d">
            {calc?.break_even_daily_customers_rounded != null
              ? `约 ${calc.break_even_daily_customers_rounded} 人/日`
              : "完整固定成本口径"}
          </div>
        </div>
        <div className="calc-kpi calc-kpi-gate">
          <div className="l">三层门禁状态</div>
          <div className="v">
            {gate ? (
              <Tag tone={gateStatusTone(gate.gate_status)} dot>
                {formatGateStatus(gate.gate_status)}
              </Tag>
            ) : (
              <span className="muted">—</span>
            )}
          </div>
          <div className="d">
            {gate
              ? `红线 ${gate.counts?.hard_kill ?? 0} / 可谈判 ${gate.counts?.negotiable ?? 0} / 前置核实 ${gate.counts?.verify_required ?? 0}`
              : "等待决策门禁结果"}
          </div>
        </div>
        <div className="calc-kpi calc-kpi-status">
          <div className="l">重算状态</div>
          <div className={`calc-ribbon-status tone-${statusTone}`} role="status" aria-live="polite">
            <span className="calc-status-dot" aria-hidden="true" />
            <span>{statusText}</span>
          </div>
          <div className="d">
            {totalWarnings > 0 ? `含 ${totalWarnings} 条模型提示，请查看各折叠区` : "无阻断提示"}
          </div>
        </div>
      </div>
    </section>
  );
}

export default function CalcView(): JSX.Element {
  const { state, dispatch, navigate } = useWorkspace();
  const { toast } = useToast();
  const hasPlan = Boolean(state.params);

  const [forms, setForms] = useState<CalcForms>(() =>
    hydrateFormsFromOptions(defaultCalcForms(state.meta), state.calcOptions),
  );
  const formsRef = useRef(forms);
  formsRef.current = forms;
  const metaReadyRef = useRef(Boolean(state.meta));

  const patchForms = useCallback(
    (patch: Partial<CalcForms>) => {
      const next = { ...formsRef.current, ...patch };
      formsRef.current = next;
      setForms(next);
      dispatch({ type: "PATCH_CALC_OPTIONS", patch: calcOptionsFromForms(next) });
    },
    [dispatch],
  );

  // meta 到达后按 meta 默认值填充合同/渠道预填（只执行一次）
  useEffect(() => {
    if (!state.meta || metaReadyRef.current) return;
    metaReadyRef.current = true;
    const next = hydrateFormsFromOptions(defaultCalcForms(state.meta), state.calcOptions);
    formsRef.current = next;
    setForms(next);
  }, [state.meta, state.calcOptions]);

  // 其他视图（如版本历史「实绩转参考店」）写入 calcOptions.referenceStore 时同步到表单并启用校准
  useEffect(() => {
    const external = state.calcOptions.referenceStore;
    if (!external) return;
    const customers = Number(external.daily_customers ?? 0);
    const index = Number(external.traffic_index ?? 0);
    const aov = Number(external.average_order_value ?? 0);
    const cur = formsRef.current;
    const sameValues =
      cur.refCustomers === customers && cur.refIndex === index && cur.refAov === aov;
    if (sameValues) return;
    patchForms({ refCustomers: customers, refIndex: index, refAov: aov, useRef: true });
  }, [state.calcOptions.referenceStore, patchForms]);

  // 模板清单（优先 /meta，其次 /calc/templates）
  const [fetchedTemplates, setFetchedTemplates] = useState<TemplateMeta[]>([]);
  const templates = useMemo(
    () => mergeTemplates(state.meta?.templates, fetchedTemplates),
    [state.meta?.templates, fetchedTemplates],
  );
  useEffect(() => {
    if (!hasPlan || (state.meta?.templates?.length ?? 0) > 0) return undefined;
    let alive = true;
    api
      .get<{ templates: TemplateMeta[] }>("/calc/templates")
      .then((res) => {
        if (alive) setFetchedTemplates(Array.isArray(res.templates) ? res.templates : []);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [hasPlan, state.meta?.templates]);

  const [templateApplying, setTemplateApplying] = useState(false);
  const [templateError, setTemplateError] = useState<string | null>(null);

  const applyTemplate = useCallback(
    async (key: string) => {
      if (!key) return;
      setTemplateApplying(true);
      setTemplateError(null);
      try {
        const res = await api.post<ApplyTemplateResponse>("/calc/apply-template", {
          template_key: key,
          profile: state.profile ?? {},
          base_params: state.params ?? {},
        });
        dispatch({ type: "SET_PARAMS", params: res.params });
        dispatch({
          type: "SET_TEMPLATE",
          template: {
            key,
            label: res.template_label,
            detail: res.detail,
            assumptions: res.assumptions ?? [],
            summaryRows: res.summary_rows ?? [],
          },
        });
        dispatch({ type: "SET_DEFAULTS_CONFIRMED", value: false });
        toast(
          `已套用「${res.template_label}」模板参数（来自 config/scenarios.yaml，示例假设，可继续编辑）。`,
          "ok",
        );
      } catch (err) {
        const msg = errorMessageOf(err, "套用模板失败");
        setTemplateError(msg);
        toast(`套用模板失败：${msg}`, "bad");
      } finally {
        setTemplateApplying(false);
      }
    },
    [dispatch, state.profile, state.params, toast],
  );

  // 300ms 防抖：任何可影响测算的 state/表单变化都经 /calc/evaluate 统一重算
  const evalInputs = useMemo(() => {
    if (!state.params) return null;
    return { payload: buildEvaluatePayload(state, forms) };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    state.profile,
    state.params,
    state.snapshot,
    state.fieldAudit,
    state.defaultsConfirmed,
    state.pendingFields,
    forms,
  ]);
  const debouncedInputs = useDebounce(evalInputs, 300);
  const pending = evalInputs !== debouncedInputs;

  const [evalError, setEvalError] = useState<CalcEvalError | null>(null);
  const [evaluating, setEvaluating] = useState(false);

  useEffect(() => {
    if (!hasPlan || !debouncedInputs) return undefined;
    const controller = new AbortController();
    let cancelled = false;
    setEvaluating(true);
    api
      .post<EvaluateResponse>("/calc/evaluate", debouncedInputs.payload, controller.signal)
      .then((result) => {
        if (cancelled) return;
        setEvalError(null);
        dispatch({ type: "SET_EVAL_RESULT", result });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if ((err as { name?: string })?.name === "AbortError") return;
        if (err instanceof ApiError) {
          setEvalError({
            message: err.message,
            hint: err.hint,
            status: err.status,
            field: err.field,
          });
        } else {
          setEvalError({ message: errorMessageOf(err, "测算失败，请稍后重试") });
        }
      })
      .finally(() => {
        if (!cancelled) setEvaluating(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [debouncedInputs, hasPlan, dispatch]);

  // 无方案空态：快速体验示例默认方案
  const [quickLoading, setQuickLoading] = useState(false);
  const [quickError, setQuickError] = useState<string | null>(null);
  const handleQuickDefault = useCallback(async () => {
    setQuickLoading(true);
    setQuickError(null);
    try {
      const payload = await api.post<GeneratedPlanPayload>("/sessions/quick-default", {});
      const fresh = defaultCalcForms(state.meta);
      formsRef.current = fresh;
      setForms(fresh);
      dispatch({ type: "PATCH_CALC_OPTIONS", patch: calcOptionsFromForms(fresh) });
      dispatch({ type: "SET_TEMPLATE", template: null });
      dispatch({ type: "SET_DEFAULTS_CONFIRMED", value: false });
      dispatch({ type: "APPLY_GENERATED_PLAN", payload });
      toast("已载入示例默认方案（商场店基线参数，可在下方继续编辑）。", "ok");
    } catch (err) {
      const msg = errorMessageOf(err, "载入示例默认方案失败");
      setQuickError(msg);
      toast(`载入示例默认方案失败：${msg}`, "bad");
    } finally {
      setQuickLoading(false);
    }
  }, [dispatch, state.meta, toast]);

  const [activeTab, setActiveTab] = useState("core");

  const totalWarnings =
    (state.evalResult?.warnings?.length ?? 0) + (state.evalResult?.revenue?.warnings?.length ?? 0);

  const contextValue = useMemo<CalcContextValue>(
    () => ({
      state,
      dispatch,
      navigate,
      forms,
      patchForms,
      templates,
      templateApplying,
      templateError,
      applyTemplate,
      evalError,
      evaluating,
      pending,
      meta: state.meta as MetaResponse | null,
    }),
    [
      state,
      dispatch,
      navigate,
      forms,
      patchForms,
      templates,
      templateApplying,
      templateError,
      applyTemplate,
      evalError,
      evaluating,
      pending,
    ],
  );

  const header = (
    <PageHeader
      eyebrow="03 测算与方案对比"
      title="测算与方案对比"
      description="修改任意参数自动重算；高级 P0 / P1 / P2 选项默认关闭且不改动基线数字。"
      actions={
        <div className="row">
          <Tag tone="neutral">参数改动自动重算</Tag>
          <Tag tone="warn">指数不是人数</Tag>
        </div>
      }
    />
  );

  if (!hasPlan) {
    return (
      <div className="calc-view">
        {header}
        <Card bodyPadding={false} className="calc-empty-card">
          <EmptyState
            marker="03"
            title="还没有可测算的开店方案"
            description="请先在「01 对话开户」完成信息确认并生成方案，或直接使用示例默认方案快速体验（不依赖对话，默认示例参数与示例数据）。"
            actions={
              <>
                <PillButton variant="secondary" onClick={() => navigate("dialogue")}>
                  前往对话开户
                </PillButton>
                <PillButton loading={quickLoading} onClick={handleQuickDefault}>
                  使用示例默认方案（快速体验）
                </PillButton>
              </>
            }
          />
          {quickError ? (
            <div className="calc-empty-error">
              <Banner tone="bad" title="载入示例方案失败">
                {quickError}
              </Banner>
            </div>
          ) : null}
        </Card>
      </div>
    );
  }

  return (
    <CalcContext.Provider value={contextValue}>
      <div className="calc-view">
        {header}
        <StickyKpiRibbon
          result={state.evalResult}
          evalError={evalError}
          evaluating={evaluating}
          pending={pending}
          totalWarnings={totalWarnings}
        />
        {evalError ? (
          <div className="calc-error-line">
            <Banner tone="bad" title="参数校验未通过（已保留上次有效结果）">
              <span>{evalError.message}</span>
              {evalError.hint ? <span className="calc-error-hint">建议：{evalError.hint}</span> : null}
              {evalError.field ? <span className="calc-error-field">字段：{evalError.field}</span> : null}
            </Banner>
          </div>
        ) : null}
        <div className="calc-tabs-row">
          <Tabs
            tabs={TABS}
            value={activeTab}
            onChange={setActiveTab}
            ariaLabel="测算与方案对比分区"
            panelIdBase="calc"
          />
          <span className="hint muted">高级 P0 / P1 / P2 开关默认关闭，开启后才会改变对应结果</span>
        </div>
        <div
          className="calc-panel"
          role="tabpanel"
          id={tabPanelId("calc", activeTab)}
          aria-label={TABS.find((tab) => tab.key === activeTab)?.label}
        >
          {activeTab === "core" ? <CoreTab /> : null}
          {activeTab === "advanced" ? <AdvancedTab /> : null}
          {activeTab === "screening" ? <ScreeningTab /> : null}
          {activeTab === "save" ? <SaveCompareTab /> : null}
        </div>
      </div>
    </CalcContext.Provider>
  );
}
