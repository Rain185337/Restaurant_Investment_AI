import { useEffect, useState, type JSX } from "react";
import { ApiError } from "@/api/client";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import Collapsible from "@/components/ui/Collapsible";
import DataTable, { type DataTableColumn } from "@/components/ui/DataTable";
import PillButton from "@/components/ui/PillButton";
import { useToast } from "@/components/ui/ToastProvider";
import WaterfallChart from "@/components/charts/WaterfallChart";
import { useWorkspace } from "@/store/workspace";
import type {
  ActualsReviewResult,
  PlanVersion,
  StoreActual,
} from "@/types/api";
import { formatMoney, formatNumber } from "@/utils/format";
import {
  actualsToReferenceStore,
  deleteActual,
  fetchActuals,
  recordActual,
} from "./historyApi";
import {
  asNumber,
  attributionRows,
  buildActualPayload,
  defaultActualForm,
  empiricalRows,
  referenceStoreRows,
  type ActualFormValues,
  type AttributionRow,
} from "./historyLogic";
import "./history.css";

export interface ActualsPanelProps {
  version: PlanVersion;
  actuals: StoreActual[];
  review: ActualsReviewResult | null;
  /** 统计月份兜底（工作区数据月份） */
  defaultMonth: string;
  /** 录入/删除/显式确认后回传最新实绩与复盘结果 */
  onChange: (actuals: StoreActual[], review: ActualsReviewResult | null) => void;
}

const EMPTY_FORM: ActualFormValues = {
  month: "",
  operatingDays: "30",
  dailyCustomers: "",
  aov: "",
  monthlyRevenue: "",
  monthlyTotalCost: "",
  monthlyNetProfit: "",
  fixedCost: "",
  materialCost: "",
  deliveryPercent: "",
  notes: "",
};

function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    return err.hint ? `${err.message}（${err.hint}）` : err.message;
  }
  if (err instanceof Error) return err.message;
  return "请求失败，请稍后重试";
}

const ATTRIBUTION_COLUMNS: DataTableColumn<AttributionRow>[] = [
  { key: "metric", header: "指标", className: "nowrap" },
  { key: "predicted", header: "预测", numeric: true },
  { key: "actual", header: "实绩", numeric: true },
  { key: "delta", header: "偏差 / 说明", numeric: true },
];

/**
 * P2-3 投后实绩回填与预测复盘：月度实绩录入（含 replace 覆盖开关）、已录实绩与删除、
 * 预测 vs 实绩四维利润偏差归因表 + 瀑布图、经验贝叶斯校准建议（显式确认，默认关闭）、
 * 一键「实绩转『我的真实参考店』」。
 */
export default function ActualsPanel({
  version,
  actuals,
  review,
  defaultMonth,
  onChange,
}: ActualsPanelProps): JSX.Element {
  const { dispatch, navigate } = useWorkspace();
  const { toast } = useToast();

  const [form, setForm] = useState<ActualFormValues>(() => ({
    ...EMPTY_FORM,
    ...defaultActualForm(version, defaultMonth),
  }));
  const [replace, setReplace] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [empiricalConfirmed, setEmpiricalConfirmed] = useState(false);
  const [empiricalBusy, setEmpiricalBusy] = useState(false);
  const [refSaving, setRefSaving] = useState(false);
  const [refSavedName, setRefSavedName] = useState<string | null>(null);

  // 实绩集合变化（录入/删除/切换版本）后，经验贝叶斯显式确认回到默认关闭（绝不自动生效）
  const actualsSignature = actuals.map((item) => `${item.actual_id}:${item.month}`).join("|");
  useEffect(() => {
    setEmpiricalConfirmed(false);
  }, [actualsSignature]);

  const setField = (key: keyof ActualFormValues, value: string) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const handleRecord = async () => {
    const { payload, error: validationError } = buildActualPayload(form, replace);
    if (!payload) {
      setError(validationError || "请检查月度实绩表单");
      return;
    }
    setError(null);
    setSaving(true);
    try {
      const res = await recordActual(version.version_id, payload);
      onChange(res.actuals || [], res.review ?? null);
      setHighlightId(res.actual?.actual_id ?? null);
      setReplace(false);
      toast(
        `已录入 v${version.version_no} 的 ${payload.month} 月度实绩；可在下方查看预测 vs 实绩与四维偏差归因。`,
        "ok",
      );
    } catch (err) {
      const message = describeError(err);
      setError(message);
      toast(`录入实绩失败：${message}`, "bad");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (actual: StoreActual) => {
    setError(null);
    setDeletingId(actual.actual_id);
    try {
      const res = await deleteActual(version.version_id, actual.actual_id);
      onChange(res.actuals || [], res.review ?? null);
      if (highlightId === actual.actual_id) setHighlightId(null);
      toast(`已删除实绩记录：${actual.month}。`, "ok");
    } catch (err) {
      const message = describeError(err);
      setError(message);
      toast(`删除实绩失败：${message}`, "bad");
    } finally {
      setDeletingId(null);
    }
  };

  const handleToggleEmpirical = async (next: boolean) => {
    setError(null);
    setEmpiricalBusy(true);
    try {
      const res = await fetchActuals(version.version_id, next);
      setEmpiricalConfirmed(next);
      onChange(res.actuals || actuals, res.review ?? null);
      toast(
        next
          ? "已按你的显式确认应用经验贝叶斯建议系数（仅本次会话展示）。"
          : "已取消应用经验贝叶斯建议系数（恢复为未生效）。",
        next ? "ok" : "default",
      );
    } catch (err) {
      const message = describeError(err);
      setError(message);
      toast(`经验贝叶斯确认失败：${message}`, "bad");
    } finally {
      setEmpiricalBusy(false);
    }
  };

  const handleToReferenceStore = async () => {
    setError(null);
    setRefSaving(true);
    try {
      const res = await actualsToReferenceStore(version.version_id);
      const reference = res.reference_store;
      dispatch({
        type: "PATCH_CALC_OPTIONS",
        patch: { referenceStore: reference, useRef: true },
      });
      setRefSavedName(reference.store_name || "实绩参考店");
      toast(
        `已将「${reference.store_name || "实绩参考店"}」写入「我的真实参考店」并勾选使用参考店。`,
        "ok",
      );
    } catch (err) {
      const message = describeError(err);
      setError(message);
      toast(`实绩转参考店失败：${message}`, "bad");
    } finally {
      setRefSaving(false);
    }
  };

  const latest = review?.latest ?? null;
  const empirical = review?.empirical ?? null;
  const empiricalApplied = Boolean(empirical?.applied);
  const empiricalSufficient = Boolean(empirical?.sufficient_for_suggestion);
  const effectiveFactor = asNumber(empirical?.effective_factor) ?? 1;
  const reference = review?.reference_store ?? null;

  const actualColumns: DataTableColumn<StoreActual>[] = [
    { key: "month", header: "月份", className: "nowrap" },
    {
      key: "operating_days",
      header: "营业天数",
      numeric: true,
      render: (row) => formatNumber(asNumber(row.operating_days), 1),
    },
    {
      key: "actual_daily_customers",
      header: "日客流",
      numeric: true,
      render: (row) => formatNumber(asNumber(row.actual_daily_customers), 1),
    },
    {
      key: "actual_aov",
      header: "客单价",
      numeric: true,
      render: (row) => formatMoney(asNumber(row.actual_aov), { digits: 2 }),
    },
    {
      key: "actual_monthly_revenue",
      header: "月营收",
      numeric: true,
      render: (row) => formatMoney(asNumber(row.actual_monthly_revenue)),
    },
    {
      key: "actual_monthly_total_cost",
      header: "月总成本",
      numeric: true,
      render: (row) => formatMoney(asNumber(row.actual_monthly_total_cost)),
    },
    {
      key: "actual_monthly_net_profit",
      header: "月净利",
      numeric: true,
      render: (row) => formatMoney(asNumber(row.actual_monthly_net_profit)),
    },
    {
      key: "actual_fixed_cost",
      header: "固定成本",
      numeric: true,
      render: (row) =>
        row.actual_fixed_cost === null || row.actual_fixed_cost === undefined
          ? "—（按预测固定成本假设）"
          : formatMoney(asNumber(row.actual_fixed_cost)),
    },
    { key: "notes", header: "备注", render: (row) => row.notes || "—" },
    {
      key: "actions",
      header: "操作",
      render: (row) => (
        <PillButton
          size="sm"
          variant="secondary"
          loading={deletingId === row.actual_id}
          aria-label={`删除 ${row.month} 实绩`}
          onClick={() => void handleDelete(row)}
        >
          删除
        </PillButton>
      ),
    },
  ];

  return (
    <Card
      heading="投后实绩回填与预测复盘（P2-3）"
      hint="月度实绩 → 预测 vs 实绩 → 四维利润归因 → 经验贝叶斯自校准（需显式确认）"
    >
      <div className="hist-review">
        <p className="hist-form-note">
          录入已开业门店的月度真实流水/单量/成本 → 自动做预测 vs 实绩四维利润偏差归因（客流与营业天数 / 客单价 /
          变动成本率 / 固定成本）→ 积累 ≥3 条同品类实绩后展示经验贝叶斯校准建议（默认不自动生效，需显式确认）；
          可一键把实绩转为最高优先级参考店（reference_store）供新选址复用。
        </p>

        <Collapsible
          heading="录入月度实绩"
          hint="月份 YYYYMM + 实际流水/成本"
          badge={actuals.length ? `已录 ${actuals.length} 条` : undefined}
          badgeTone="neutral"
        >
          <div className="stack">
            <div className="hist-form-grid">
              <label className="field" htmlFor="hist-actual-month">
                <span>统计月份（YYYYMM）</span>
                <input
                  id="hist-actual-month"
                  className="input"
                  type="text"
                  inputMode="numeric"
                  maxLength={6}
                  placeholder="例如：202610"
                  value={form.month}
                  onChange={(event) => setField("month", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-days">
                <span>营业天数（天）</span>
                <input
                  id="hist-actual-days"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.operatingDays}
                  onChange={(event) => setField("operatingDays", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-customers">
                <span>实际日客流（人/日）</span>
                <input
                  id="hist-actual-customers"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.dailyCustomers}
                  onChange={(event) => setField("dailyCustomers", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-aov">
                <span>实际客单价（元）</span>
                <input
                  id="hist-actual-aov"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.aov}
                  onChange={(event) => setField("aov", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-revenue">
                <span>实际月营收（元）</span>
                <input
                  id="hist-actual-revenue"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.monthlyRevenue}
                  onChange={(event) => setField("monthlyRevenue", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-cost">
                <span>实际月总成本（元）</span>
                <input
                  id="hist-actual-cost"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.monthlyTotalCost}
                  onChange={(event) => setField("monthlyTotalCost", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-profit">
                <span>实际月净利（元）</span>
                <input
                  id="hist-actual-profit"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.monthlyNetProfit}
                  onChange={(event) => setField("monthlyNetProfit", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-fixed">
                <span>实际固定成本（元，可选）</span>
                <input
                  id="hist-actual-fixed"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.fixedCost}
                  onChange={(event) => setField("fixedCost", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-material">
                <span>实际食材成本（元，可选）</span>
                <input
                  id="hist-actual-material"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.materialCost}
                  onChange={(event) => setField("materialCost", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-delivery">
                <span>实际外卖占比（%，可选）</span>
                <input
                  id="hist-actual-delivery"
                  className="input"
                  type="text"
                  inputMode="decimal"
                  value={form.deliveryPercent}
                  onChange={(event) => setField("deliveryPercent", event.target.value)}
                />
              </label>
              <label className="field" htmlFor="hist-actual-notes">
                <span>备注（可选）</span>
                <input
                  id="hist-actual-notes"
                  className="input"
                  type="text"
                  placeholder="例如：POS 导出 / 活动月"
                  value={form.notes}
                  onChange={(event) => setField("notes", event.target.value)}
                />
              </label>
            </div>

            <div className="hist-check-row">
              <label className="hist-check" htmlFor="hist-actual-replace">
                <input
                  id="hist-actual-replace"
                  type="checkbox"
                  checked={replace}
                  onChange={(event) => setReplace(event.target.checked)}
                />
                同月已有记录时覆盖更新（replace=true）
              </label>
            </div>

            {error ? (
              <Banner tone="bad" title="实绩操作失败">
                {error}
              </Banner>
            ) : null}

            <div className="hist-form-actions">
              <PillButton onClick={() => void handleRecord()} loading={saving}>
                录入该月实绩
              </PillButton>
              <span className="hist-form-note">
                实绩由用户回填，需按 POS / 小票 / 账单核实；同版本同月份默认拒绝重复录入（409），勾选覆盖后受控更新。
              </span>
            </div>
          </div>
        </Collapsible>

        {actuals.length ? (
          <>
            <h4 className="hist-sub">已录入实绩（按月份升序）</h4>
            <DataTable
              columns={actualColumns}
              rows={actuals}
              rowKey={(row) => row.actual_id}
              highlightKey={highlightId}
              caption="已录入投后实绩"
            />
          </>
        ) : (
          <Banner tone="neutral">
            该版本尚未录入投后实绩：请展开上方「录入月度实绩」填写一个月度流水后查看归因与自校准。
          </Banner>
        )}

        {latest ? (
          <>
            <h4 className="hist-sub">预测 vs 实绩与四维利润偏差归因</h4>
            <DataTable
              columns={ATTRIBUTION_COLUMNS}
              rows={attributionRows(latest)}
              rowKey={(row) => row.key}
              caption="预测 vs 实绩四维利润偏差归因表"
            />
            {latest.diagnosis ? (
              <Banner tone="info">
                <span className="hist-diagnosis">{latest.diagnosis}</span>
              </Banner>
            ) : null}
            <div className="hist-chart-wrap">
              <WaterfallChart attribution={latest} height={320} />
            </div>
            {latest.note ? <p className="hist-form-note">{latest.note}</p> : null}
          </>
        ) : null}

        {empirical ? (
          <Collapsible
            heading="经验贝叶斯自校准建议（P2-3）"
            hint={`n=${asNumber(empirical.n) ?? 0}`}
            badge={empiricalApplied ? "已生效（显式确认）" : "未生效"}
            badgeTone={empiricalApplied ? "ok" : "warn"}
            defaultOpen
          >
            <div className="stack">
              <DataTable
                columns={[
                  { key: "label", header: "指标", className: "nowrap" },
                  { key: "value", header: "结果" },
                ]}
                rows={empiricalRows(empirical)}
                rowKey={(row) => row.key}
                caption="经验贝叶斯自校准建议"
              />
              {empirical.note ? <p className="hist-form-note">{empirical.note}</p> : null}
              {empiricalSufficient ? (
                <div className="hist-check-row">
                  <label className="hist-check" htmlFor="hist-empirical-confirm">
                    <input
                      id="hist-empirical-confirm"
                      type="checkbox"
                      checked={empiricalConfirmed}
                      disabled={empiricalBusy}
                      onChange={(event) => void handleToggleEmpirical(event.target.checked)}
                    />
                    我确认采用经验贝叶斯建议系数（显式确认；不改写全局 YAML 配置）
                  </label>
                  {empiricalConfirmed && empiricalApplied ? (
                    <Banner tone="ok">
                      已按用户显式确认应用建议系数（effective_factor=
                      {formatNumber(effectiveFactor, 4)}，仅本次会话展示）。
                    </Banner>
                  ) : (
                    <Banner tone="warn" title="建议系数尚未生效">
                      默认不自动生效：需勾选上方显式确认后才会按建议系数展示（仅本次会话，不改写全局配置）。
                    </Banner>
                  )}
                </div>
              ) : (
                <p className="hist-form-note">
                  当前仅 {asNumber(empirical.n) ?? 0} 条实绩（&lt; 3 条门槛）：暂不展示经验贝叶斯确认项，
                  继续积累实绩后再评估。
                </p>
              )}
            </div>
          </Collapsible>
        ) : null}

        {reference ? (
          <>
            <h4 className="hist-sub">实绩转「我的真实参考店」（reference_store 最高优先级）</h4>
            <div className="hist-ref-rows">
              <DataTable
                columns={[
                  { key: "label", header: "字段", className: "nowrap" },
                  { key: "value", header: "值" },
                ]}
                rows={referenceStoreRows(reference)}
                rowKey={(row) => row.key}
                caption="实绩生成的参考店候选"
              />
              <div className="hist-form-actions">
                <PillButton onClick={() => void handleToReferenceStore()} loading={refSaving}>
                  实绩转「我的真实参考店」
                </PillButton>
                <span className="hist-form-note">
                  写入工作区参考店校准输入（calcOptions.referenceStore）并勾选「使用参考店」，供新选址复用。
                </span>
              </div>
              {refSavedName ? (
                <Banner
                  tone="ok"
                  title="已写入「我的真实参考店」"
                  actions={
                    <PillButton size="sm" variant="secondary" onClick={() => navigate("calc")}>
                      前往测算页校准
                    </PillButton>
                  }
                >
                  已将「{refSavedName}」写入工作区参考店并启用参考店校准；前往「03 测算与方案对比」
                  测算新候选点时将按参考店最高优先级校准。
                </Banner>
              ) : null}
            </div>
          </>
        ) : null}
      </div>
    </Card>
  );
}
