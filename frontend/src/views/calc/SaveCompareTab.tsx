/**
 * Tab 4「保存与多方案对比」：
 * 保存为新版本（可编辑标签 + 保存即确认）→ 已保存版本列表 → 勾选 2–3 个版本 compare
 * → ComparisonPanel → 下一步前往「04 报告」。
 */
import { useCallback, useEffect, useMemo, useRef, useState, type JSX, type ReactNode } from "react";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import Chip from "@/components/ui/Chip";
import PillButton from "@/components/ui/PillButton";
import Tag from "@/components/ui/Tag";
import { useToast } from "@/components/ui/ToastProvider";
import { ComparisonPanel } from "@/components/shared";
import { api, ApiError } from "@/api/client";
import type {
  CompareResponse,
  PlanVersion,
  PlanVersionSummary,
  PlansListResponse,
  SaveVersionResponse,
} from "@/types/api";
import {
  formatDateTime,
  formatMoney,
  formatMonths,
  formatVersionStatus,
  versionStatusTone,
} from "@/utils/format";
import { useCalcContext } from "./context";
import { dedupeSites } from "./model";
import { CheckboxField, SimpleTable, TextInput } from "./inputs";

type VersionSummaryRow = PlanVersionSummary & {
  summary?: string;
  defaults_badge?: string;
  site_name?: string;
  display_name?: string;
  status_label?: string;
  initial_investment?: number | null;
  monthly_net_profit?: number | null;
  payback_months?: number | null;
  defaults_used?: boolean;
};

interface VersionRow {
  plan_id: string;
  plan_name: string;
  version: VersionSummaryRow;
}

function errText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "操作失败";
}

function computeSummary(version: VersionSummaryRow): string {
  if (version.summary) {
    return version.defaults_badge ? `${version.summary} ｜ ${version.defaults_badge}` : version.summary;
  }
  const parts: string[] = [];
  if (version.initial_investment !== null && version.initial_investment !== undefined) {
    parts.push(`投入 ${formatMoney(version.initial_investment)}`);
  }
  if (version.monthly_net_profit !== null && version.monthly_net_profit !== undefined) {
    parts.push(`月净利 ${formatMoney(version.monthly_net_profit)}`);
  }
  if (version.payback_months !== undefined) {
    parts.push(`回本 ${formatMonths(version.payback_months)}`);
  } else if (!parts.length) {
    return version.defaults_badge ? `缺少测算结果 ｜ ${version.defaults_badge}` : "缺少测算结果";
  }
  const joined = parts.join(" / ");
  return version.defaults_badge ? `${joined} ｜ ${version.defaults_badge}` : joined;
}

function rowFromSaved(
  planId: string,
  planName: string,
  version: PlanVersion,
): VersionRow {
  const calc = version.calc ?? null;
  const defaultsUsed = Boolean(version.params?.extras?.defaults_used);
  const displayName = (version as unknown as { display_name?: string }).display_name;
  const summary = calc
    ? `初始投入 ${formatMoney(calc.total_initial_investment)} / 月净利 ${formatMoney(
        calc.monthly_net_profit,
      )} / 回本 ${formatMonths(calc.payback_months)}${defaultsUsed ? " ｜ 示例默认值（未核对）" : ""}`
    : "缺少测算结果";
  return {
    plan_id: planId,
    plan_name: planName,
    version: {
      ...(version as unknown as VersionSummaryRow),
      plan_id: planId,
      version_id: version.version_id,
      version_no: version.version_no,
      status_label: formatVersionStatus(version.status),
      display_name: displayName,
      site_name: version.site?.name,
      summary,
      defaults_used: defaultsUsed,
      defaults_badge: defaultsUsed ? "示例默认值（未核对）" : "",
      initial_investment: calc?.total_initial_investment ?? null,
      monthly_net_profit: calc?.monthly_net_profit ?? null,
      payback_months: calc?.payback_months ?? null,
    },
  };
}

export default function SaveCompareTab(): JSX.Element {
  const { state, dispatch, navigate } = useCalcContext();
  const { toast } = useToast();

  const [versions, setVersions] = useState<VersionRow[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const [label, setLabel] = useState("");
  const [saveConfirmed, setSaveConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const [selectedCompare, setSelectedCompare] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);
  const lastVersionKey = useRef("");

  const site = state.snapshot?.site ?? state.currentSite ?? null;
  const siteName = site?.name || "未选点";
  const planId = state.planId || null;
  const planName = state.planName || "未命名开店方案";

  const loadVersions = useCallback(async () => {
    setVersionsLoading(true);
    setVersionsError(null);
    try {
      const res = await api.get<PlansListResponse>("/plans");
      const rows: VersionRow[] = Array.isArray(res.all_versions)
        ? res.all_versions.map((row) => ({
            plan_id: row.plan_id,
            plan_name: row.plan_name,
            version: row.version as VersionSummaryRow,
          }))
        : [];
      setVersions(rows);
    } catch (err) {
      setVersionsError(`读取已保存版本失败：${errText(err)}`);
    } finally {
      setVersionsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadVersions();
  }, [loadVersions]);

  // 默认选择最近 2 个已保存版本（2–3 个版本对比）
  useEffect(() => {
    const key = versions.map((row) => row.version.version_id).join(",");
    if (key === lastVersionKey.current) return;
    lastVersionKey.current = key;
    const ids = versions.map((row) => row.version.version_id);
    setSelectedCompare(ids.length >= 2 ? ids.slice(-2) : []);
  }, [versions]);

  const planVersionCount = useMemo(
    () => (planId ? versions.filter((row) => row.plan_id === planId).length : 0),
    [versions, planId],
  );
  const derivedLabel = `${siteName}·第${(planId ? planVersionCount : 0) + 1}版`;

  const handleSave = useCallback(async () => {
    const result = state.evalResult;
    if (!result?.calc) {
      const message = "当前没有可保存的测算结果：请先解决参数校验错误并完成测算。";
      setSaveError(message);
      toast(message, "warn");
      return;
    }
    const finalLabel = label.trim() || derivedLabel;
    const params = state.params ?? {};
    const paramsWithDefaults = {
      ...params,
      extras: { ...((params.extras as Record<string, unknown> | undefined) ?? {}), defaults_used: !state.defaultsConfirmed },
    };
    setSaving(true);
    setSaveError(null);
    try {
      const res = await api.post<SaveVersionResponse>("/versions", {
        plan_id: planId || undefined,
        plan_name: planName,
        label: finalLabel,
        confirmed: saveConfirmed,
        profile: state.profile ?? {},
        params: paramsWithDefaults,
        site,
        candidate_sites: dedupeSites(state.savedSites, state.candidates),
        snapshot: state.snapshot ?? null,
        revenue: result.revenue ?? null,
        calc: result.calc,
        assumptions: [...state.assumptions, ...(state.template?.assumptions ?? [])],
        confirmations: state.confirmations,
        pending_fields: state.pendingFields,
        site_ranking: state.siteRanking ?? null,
      });
      dispatch({ type: "SET_PLAN", planId: res.plan_id, planName });
      dispatch({ type: "SET_LAST_VERSION_ID", versionId: res.version.version_id });
      dispatch({ type: "SET_HIST_PLAN_ID", planId: res.plan_id });
      const row = rowFromSaved(res.plan_id, planName, res.version);
      setVersions((prev) => {
        const next = prev.filter(
          (item) => item.version.version_id !== row.version.version_id,
        );
        next.push(row);
        next.sort((a, b) => {
          if (a.plan_id !== b.plan_id) return a.plan_id.localeCompare(b.plan_id);
          return Number(a.version.version_no) - Number(b.version.version_no);
        });
        return next;
      });
      const nextIds = [
        ...versions.map((item) => item.version.version_id),
        res.version.version_id,
      ];
      setSelectedCompare(
        Array.from(new Set(nextIds)).slice(-2),
      );
      setLabel("");
      setSaveConfirmed(false);
      setSaveError(null);
      toast(
        `已保存版本 v${res.version.version_no}（${
          res.version.label ||
          (res.version as unknown as { display_name?: string }).display_name ||
          finalLabel
        }，状态：${formatVersionStatus(
          res.version.status,
        )}）；可在「版本历史」中确认 / 应用 / 回退 / 对比。`,
        "ok",
      );
    } catch (err) {
      const message = errText(err);
      setSaveError(`保存版本失败：${message}`);
      toast(`保存版本失败：${message}`, "bad");
    } finally {
      setSaving(false);
    }
  }, [
    state.evalResult,
    state.params,
    state.defaultsConfirmed,
    state.profile,
    state.savedSites,
    state.candidates,
    state.snapshot,
    state.assumptions,
    state.template,
    state.confirmations,
    state.pendingFields,
    state.siteRanking,
    planId,
    planName,
    site,
    label,
    derivedLabel,
    saveConfirmed,
    versions,
    dispatch,
    toast,
  ]);

  const toggleCompare = useCallback((versionId: string) => {
    setCompareError(null);
    setSelectedCompare((prev) => {
      if (prev.includes(versionId)) return prev.filter((id) => id !== versionId);
      if (prev.length >= 3) {
        setCompareError("最多选择 3 个已保存版本进行并排对比。");
        return prev;
      }
      return [...prev, versionId];
    });
  }, []);

  const handleCompare = useCallback(async () => {
    if (selectedCompare.length < 2 || selectedCompare.length > 3) {
      const message = "请选择 2–3 个已保存版本进行对比。";
      setCompareError(message);
      toast(message, "warn");
      return;
    }
    setComparing(true);
    setCompareError(null);
    try {
      const res = await api.post<CompareResponse>("/versions/compare", {
        version_ids: selectedCompare,
      });
      dispatch({ type: "SET_COMPARE_RESULT", result: res.comparison });
      toast(`已生成对比结果（${res.comparison?.columns?.length ?? 0} 个版本）。`, "ok");
    } catch (err) {
      const message = errText(err);
      setCompareError(`对比失败：${message}`);
      toast(`对比失败：${message}`, "bad");
    } finally {
      setComparing(false);
    }
  }, [selectedCompare, dispatch, toast]);

  const versionTableRows: ReactNode[][] = versions.map((row) => {
    const v = row.version;
    return [
      row.plan_name || "—",
      `v${v.version_no}`,
      v.label || v.display_name || "—",
      <Tag key={`status-${v.version_id}`} tone={versionStatusTone(v.status)} dot>
        {formatVersionStatus(v.status)}
      </Tag>,
      v.created_at ? formatDateTime(v.created_at) : "—",
      computeSummary(v),
    ];
  });

  const versionsToneHint = versionsLoading ? "读取中…" : `${versions.length} 个已保存版本`;

  return (
    <div className="stack calc-tab-stack">
      <Card heading="保存为新版本" hint={`所属方案：${planName} ｜ 方案编号：${planId || "保存时自动创建"}`}>
        <div className="stack">
          <div className="calc-save-grid">
            <TextInput
              label="版本标签（可编辑）"
              value={label || derivedLabel}
              onChange={setLabel}
              placeholder={derivedLabel}
              help={state.defaultsConfirmed ? "成本参数已核对（defaults_used=False）" : "成本参数仍为示例默认值（defaults_used=True）"}
            />
            <CheckboxField
              label="保存时即确认版本（confirmed，之后可直接应用）"
              checked={saveConfirmed}
              onChange={setSaveConfirmed}
              help="不勾选则为草稿版本，需在版本历史中确认后才能应用。"
            />
          </div>
          <div className="calc-inline-controls">
            <PillButton loading={saving} onClick={handleSave}>
              保存为新版本
            </PillButton>
            <span className="hint muted">
              保存内容：画像、点位、参数、测算结果、画像规则、确认记录与当前多点位排名（如有）。
            </span>
          </div>
          {saveError ? <Banner tone="bad">{saveError}</Banner> : null}
        </div>
      </Card>

      <Card heading="已保存版本" hint={versionsToneHint}>
        <div className="stack">
          {versionsError ? (
            <Banner
              tone="warn"
              title="读取已保存版本失败"
              actions={
                <PillButton size="sm" variant="secondary" onClick={() => void loadVersions()}>
                  重试
                </PillButton>
              }
            >
              {versionsError}
            </Banner>
          ) : null}
          {versionTableRows.length ? (
            <SimpleTable
              headers={["方案", "版本", "标签", "状态", "创建时间", "关键摘要"]}
              rows={versionTableRows}
              caption="已保存版本列表"
            />
          ) : (
            <p className="hint muted">
              {versionsLoading
                ? "正在读取已保存版本…"
                : "暂无已保存版本：先在上方「保存为新版本」保存至少 2 个版本，再回来对比。"}
            </p>
          )}
        </div>
      </Card>

      <Card heading="多方案对比（2–3 个已保存版本）" hint="重复复用 ComparisonPanel 渲染并排表与较基准差值">
        <div className="stack">
          <p className="hint muted">
            勾选 2–3 个已保存版本进行并排对比（默认选中最近 2 个版本）；对比结果包含差异小结、告警与较基准差值。
          </p>
          {versions.length ? (
            <div className="calc-chips-wrap" role="group" aria-label="选择 2–3 个已保存版本进行对比">
              {versions.map((row) => {
                const v = row.version;
                const active = selectedCompare.includes(v.version_id);
                const text = `${row.plan_name || "未命名方案"} · v${v.version_no} ${
                  v.label || v.display_name || ""
                }`.trim();
                return (
                  <Chip
                    key={v.version_id}
                    active={active}
                    onClick={() => toggleCompare(v.version_id)}
                  >
                    {text}
                  </Chip>
                );
              })}
            </div>
          ) : (
            <p className="hint muted">暂无已保存版本可供对比：先保存至少 2 个版本。</p>
          )}
          <div className="calc-inline-controls">
            <PillButton loading={comparing} onClick={handleCompare} disabled={versions.length === 0}>
              生成对比
            </PillButton>
            <span className="hint muted">已选择 {selectedCompare.length} 个版本（2–3 个）</span>
          </div>
          {compareError ? <Banner tone="bad">{compareError}</Banner> : null}
          {state.compareResult ? (
            <ComparisonPanel
              comparison={state.compareResult}
              title="对比结果"
              hint="对比结果基于已保存的版本快照，不构成投资建议。"
            />
          ) : null}
        </div>
      </Card>

      <div className="calc-next-row">
        <PillButton onClick={() => navigate("report")}>下一步：前往报告</PillButton>
        <PillButton variant="secondary" onClick={() => navigate("history")}>
          查看版本历史
        </PillButton>
      </div>
    </div>
  );
}
