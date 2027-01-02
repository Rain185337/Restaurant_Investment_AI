import { useCallback, useEffect, useMemo, useState, type JSX } from "react";
import { ApiError } from "@/api/client";
import PageHeader from "@/components/layout/PageHeader";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import EmptyState from "@/components/ui/EmptyState";
import PillButton from "@/components/ui/PillButton";
import { useToast } from "@/components/ui/ToastProvider";
import { useWorkspace } from "@/store/workspace";
import type {
  ActualsReviewResult,
  ComparisonResult,
  PlanSummary,
  PlanVersionSummary,
  SiteSpec,
  StoreActual,
  VersionDetailResponse,
} from "@/types/api";
import { formatDateTime, formatVersionStatus } from "@/utils/format";
import ActualsPanel from "./ActualsPanel";
import CompareSection from "./CompareSection";
import SaveVersionPanel from "./SaveVersionPanel";
import VersionDetailPanel, { type ApplyRejection } from "./VersionDetailPanel";
import VersionTimeline from "./VersionTimeline";
import {
  applyVersion,
  compareVersions,
  confirmVersion,
  fetchPlans,
  fetchVersionDetail,
  rollbackVersion,
  saveVersion,
} from "./historyApi";
import { versionLabel, type VersionSummary } from "./historyLogic";
import "./history.css";

interface VersionEntry {
  plan_id: string;
  plan_name: string;
  version: PlanVersionSummary;
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    return err.hint ? `${err.message}（${err.hint}）` : err.message;
  }
  if (err instanceof Error) return err.message;
  return "请求失败，请稍后重试";
}

function dedupeSites(sites: SiteSpec[]): SiteSpec[] {
  const seen = new Set<string>();
  const out: SiteSpec[] = [];
  for (const site of sites) {
    if (!site?.id || seen.has(site.id)) continue;
    seen.add(site.id);
    out.push(site);
  }
  return out;
}

/**
 * 05 版本历史：从当前测算保存新版本、方案/版本谱系时间轴、
 * 确认 / 确认后应用（未确认 409 中文拦截）/ 回退生成新版本、
 * 可折叠完整详情、P2-3 投后实绩与四维归因自校准、底部跨版本对比。
 */
export default function HistoryView(): JSX.Element {
  const { state, dispatch, navigate } = useWorkspace();
  const { toast } = useToast();

  const [plans, setPlans] = useState<PlanSummary[]>([]);
  const [versionEntries, setVersionEntries] = useState<VersionEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [filterPlanId, setFilterPlanId] = useState<string>(
    () => state.histPlanId || state.planId || "all",
  );
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(state.lastVersionId);
  const [detail, setDetail] = useState<VersionDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailTick, setDetailTick] = useState(0);
  const [actuals, setActuals] = useState<StoreActual[]>([]);
  const [review, setReview] = useState<ActualsReviewResult | null>(null);
  const [busy, setBusy] = useState<"confirm" | "apply" | "rollback" | null>(null);
  const [applyRejection, setApplyRejection] = useState<ApplyRejection | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [comparison, setComparison] = useState<ComparisonResult | null>(state.compareResult);
  const [comparing, setComparing] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);

  const loadPlans = useCallback(async () => {
    try {
      const res = await fetchPlans();
      setPlans(res.plans || []);
      setVersionEntries(res.all_versions || []);
      setLoadError(null);
    } catch (err) {
      setLoadError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPlans();
  }, [loadPlans]);

  // 方案筛选默认落在工作区当前方案（或最新方案），且不覆盖用户的显式选择
  useEffect(() => {
    if (!plans.length) return;
    const ids = new Set(plans.map((plan) => plan.plan_id));
    setFilterPlanId((prev) => {
      if (prev !== "all" && ids.has(prev)) return prev;
      const preferred = state.histPlanId || state.planId;
      if (preferred && ids.has(preferred)) return preferred;
      return plans[plans.length - 1].plan_id;
    });
  }, [plans, state.histPlanId, state.planId]);

  const allVersions = useMemo<VersionSummary[]>(
    () => versionEntries.map((entry) => ({ ...entry.version, plan_name: entry.plan_name })),
    [versionEntries],
  );

  const visibleVersions = useMemo<VersionSummary[]>(
    () =>
      filterPlanId === "all"
        ? allVersions
        : allVersions.filter((version) => version.plan_id === filterPlanId),
    [allVersions, filterPlanId],
  );

  const selectedVersion = useMemo<VersionSummary | null>(() => {
    const byId = new Map(allVersions.map((version) => [version.version_id, version]));
    if (selectedVersionId && byId.has(selectedVersionId)) {
      return byId.get(selectedVersionId) || null;
    }
    if (state.lastVersionId && byId.has(state.lastVersionId)) {
      return byId.get(state.lastVersionId) || null;
    }
    if (visibleVersions.length) return visibleVersions[visibleVersions.length - 1];
    return null;
  }, [allVersions, visibleVersions, selectedVersionId, state.lastVersionId]);

  const effectiveSelectedId = selectedVersion?.version_id ?? null;

  const selectVersion = useCallback(
    (versionId: string) => {
      setSelectedVersionId(versionId);
      setApplyRejection(null);
      dispatch({ type: "SET_LAST_VERSION_ID", versionId });
    },
    [dispatch],
  );

  const handleFilterChange = (planId: string) => {
    setFilterPlanId(planId);
    const list = planId === "all" ? allVersions : allVersions.filter((v) => v.plan_id === planId);
    if (list.length && !list.some((v) => v.version_id === effectiveSelectedId)) {
      selectVersion(list[list.length - 1].version_id);
    }
  };

  // 选中版本详情 + 实绩复盘
  useEffect(() => {
    if (!effectiveSelectedId) {
      setDetail(null);
      setDetailError(null);
      setActuals([]);
      setReview(null);
      return;
    }
    let alive = true;
    setDetailLoading(true);
    fetchVersionDetail(effectiveSelectedId)
      .then((res) => {
        if (!alive) return;
        setDetail(res);
        setActuals(res.actuals || []);
        setReview(res.actuals_review ?? null);
        setDetailError(null);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setDetail(null);
        setDetailError(errorText(err));
      })
      .finally(() => {
        if (alive) setDetailLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [effectiveSelectedId, detailTick]);

  // 对比勾选默认取当前筛选下最新 2 个版本
  useEffect(() => {
    const ids = visibleVersions.map((version) => version.version_id);
    setCompareIds((prev) => {
      const kept = prev.filter((id) => ids.includes(id));
      if (kept.length >= 2) return kept;
      return ids.slice(-2);
    });
  }, [visibleVersions]);

  const handleSave = async (label: string, confirmed: boolean) => {
    const calc = state.evalResult?.calc ?? null;
    if (!calc) {
      throw new Error("当前没有可保存的测算结果：请先在「03 测算与方案对比」完成测算。");
    }
    const siteName = state.currentSite?.name || "未选点";
    const resolvedLabel = label.trim() || `${siteName}·新版本`;
    const planName = state.planName || "未命名开店方案";
    const candidateSites = dedupeSites([
      ...state.savedSites,
      ...state.candidates,
      ...(state.currentSite ? [state.currentSite] : []),
    ]);
    const targetPlanId = state.planId || (filterPlanId !== "all" ? filterPlanId : null) || undefined;
    try {
      const res = await saveVersion({
        plan_id: targetPlanId,
        plan_name: planName,
        label: resolvedLabel,
        confirmed,
        profile: state.profile ?? {},
        params: state.params ?? {},
        site: state.currentSite ?? null,
        candidate_sites: candidateSites,
        snapshot: state.snapshot ?? null,
        revenue: state.evalResult?.revenue ?? null,
        calc,
        assumptions: state.assumptions ?? [],
        confirmations: state.confirmations ?? [],
        pending_fields: state.pendingFields ?? [],
      });
      dispatch({ type: "SET_PLAN", planId: res.plan_id, planName });
      dispatch({ type: "SET_HIST_PLAN_ID", planId: res.plan_id });
      dispatch({ type: "SET_LAST_VERSION_ID", versionId: res.version.version_id });
      setSelectedVersionId(res.version.version_id);
      setFilterPlanId(res.plan_id);
      setApplyRejection(null);
      await loadPlans();
      setDetailTick((tick) => tick + 1);
      toast(
        `已保存版本 v${res.version.version_no}（${res.version.label || resolvedLabel}，状态：${formatVersionStatus(
          res.version.status,
        )}）。`,
        "ok",
      );
    } catch (err) {
      throw new Error(errorText(err));
    }
  };

  const handleConfirm = async () => {
    if (!effectiveSelectedId) return;
    setBusy("confirm");
    try {
      const res = await confirmVersion(effectiveSelectedId);
      setApplyRejection(null);
      setDetail((prev) =>
        prev && prev.version.version_id === res.version.version_id
          ? { ...prev, version: res.version }
          : prev,
      );
      await loadPlans();
      toast(
        `已确认版本 v${res.version.version_no}（状态：${formatVersionStatus(res.version.status)}）。`,
        "ok",
      );
    } catch (err) {
      toast(`确认失败：${errorText(err)}`, "bad");
    } finally {
      setBusy(null);
    }
  };

  const handleApply = async () => {
    if (!effectiveSelectedId) return;
    setBusy("apply");
    setApplyRejection(null);
    try {
      const res = await applyVersion(effectiveSelectedId);
      setDetail((prev) =>
        prev && prev.version.version_id === res.version.version_id
          ? { ...prev, version: res.version }
          : prev,
      );
      await loadPlans();
      toast(
        `已应用版本 v${res.version.version_no}（状态：${formatVersionStatus(res.version.status)}，应用时间：${formatDateTime(
          res.version.applied_at,
        )}）。`,
        "ok",
      );
    } catch (err) {
      if (err instanceof ApiError && (err.status === 409 || err.code === "CONFIRMATION_REQUIRED")) {
        setApplyRejection({ message: err.message, hint: err.hint });
        toast(`应用被拒绝：${err.message}`, "bad");
      } else {
        setApplyRejection({ message: errorText(err) });
        toast(`应用失败：${errorText(err)}`, "bad");
      }
    } finally {
      setBusy(null);
    }
  };

  const handleRollback = async () => {
    if (!effectiveSelectedId) return;
    const sourceNo = detail?.version.version_no ?? selectedVersion?.version_no ?? "?";
    setBusy("rollback");
    try {
      const res = await rollbackVersion(effectiveSelectedId, "界面回退");
      await loadPlans();
      setSelectedVersionId(res.version.version_id);
      dispatch({ type: "SET_LAST_VERSION_ID", versionId: res.version.version_id });
      setApplyRejection(null);
      setDetailTick((tick) => tick + 1);
      toast(
        `已回退到 v${sourceNo}：生成新版本 v${res.version.version_no}（parent=v${sourceNo}）；历史版本全部保留，不删除、不改写。`,
        "ok",
      );
    } catch (err) {
      toast(`回退失败：${errorText(err)}`, "bad");
    } finally {
      setBusy(null);
    }
  };

  const handleToggleCompare = (versionId: string) => {
    setCompareError(null);
    if (compareIds.includes(versionId)) {
      setCompareIds(compareIds.filter((id) => id !== versionId));
      return;
    }
    if (compareIds.length >= 3) {
      toast("最多选择 3 个版本进行对比，请先取消一个已选版本。", "warn");
      return;
    }
    setCompareIds([...compareIds, versionId]);
  };

  const handleCompare = async () => {
    if (compareIds.length < 2 || compareIds.length > 3) {
      setCompareError(`请选择 2–3 个版本进行对比（当前已选 ${compareIds.length} 个）`);
      return;
    }
    setComparing(true);
    setCompareError(null);
    try {
      const res = await compareVersions(compareIds);
      setComparison(res.comparison);
      dispatch({ type: "SET_COMPARE_RESULT", result: res.comparison });
      dispatch({ type: "SET_SAVED_VERSION_IDS", ids: compareIds });
      toast(`已生成对比结果（${res.comparison.columns?.length ?? compareIds.length} 个版本）。`, "ok");
    } catch (err) {
      setCompareError(errorText(err));
    } finally {
      setComparing(false);
    }
  };

  const handleGoReport = () => {
    if (!effectiveSelectedId) return;
    dispatch({ type: "SET_LAST_VERSION_ID", versionId: effectiveSelectedId });
    if (compareIds.length >= 2 && compareIds.length <= 3) {
      dispatch({ type: "SET_SAVED_VERSION_IDS", ids: compareIds });
    }
    toast(
      `已携带 v${selectedVersion?.version_no ?? "?"}（${selectedVersion ? versionLabel(selectedVersion) : "选中版本"}）前往「04 报告」。`,
      "ok",
    );
    navigate("report");
  };

  const calc = state.evalResult?.calc ?? null;
  const hasVersions = allVersions.length > 0;
  const showEmpty = !loading && !loadError && !hasVersions;

  return (
    <div className="hist-view">
      <PageHeader
        className="hist-header"
        eyebrow="05 版本历史"
        title="版本历史"
        description="查看已保存的方案版本（v1 / v2 …）、父子链与确认审计；支持确认、确认后应用、回退到该版本（生成新版本，历史保留）、投后实绩回填与四维归因复盘，以及跨版本对比。"
      />

      <SaveVersionPanel
        calc={calc}
        siteName={state.currentSite?.name || "社区店"}
        onSave={handleSave}
        onGoCalc={() => navigate("calc")}
      />

      {loadError ? (
        <Banner
          tone="bad"
          title="读取方案库失败"
          actions={
            <PillButton size="sm" variant="secondary" onClick={() => void loadPlans()}>
              重试
            </PillButton>
          }
        >
          {loadError}
        </Banner>
      ) : null}

      {showEmpty ? (
        <Card>
          <EmptyState
            marker="05"
            title="还没有已保存的方案版本"
            description="请先在「01 对话开户」生成需求画像并在「03 测算与方案对比」完成测算，再用上方「从当前测算保存为新版本」保存第一个版本。"
            actions={
              <>
                <PillButton onClick={() => navigate("dialogue")}>前往对话开户</PillButton>
                <PillButton variant="secondary" onClick={() => navigate("calc")}>
                  前往测算与方案对比
                </PillButton>
              </>
            }
          />
        </Card>
      ) : null}

      {!showEmpty ? (
        <>
          <div className="hist-body">
            <div className="hist-col">
              <VersionTimeline
                plans={plans}
                filterPlanId={filterPlanId}
                onFilterChange={handleFilterChange}
                versions={visibleVersions}
                allVersions={allVersions}
                selectedVersionId={effectiveSelectedId}
                onSelect={selectVersion}
                loading={loading}
              />
            </div>
            <div className="hist-col">
              <VersionDetailPanel
                summary={selectedVersion}
                detail={detail}
                loading={detailLoading}
                error={detailError}
                busy={busy}
                applyRejection={applyRejection}
                onConfirm={() => void handleConfirm()}
                onApply={() => void handleApply()}
                onRollback={() => void handleRollback()}
                paramFieldMeta={state.meta?.param_field_meta ?? null}
              />
              {detail ? (
                <ActualsPanel
                  key={detail.version.version_id}
                  version={detail.version}
                  actuals={actuals}
                  review={review}
                  defaultMonth={state.dataMonth || state.meta?.default_month || "202610"}
                  onChange={(nextActuals, nextReview) => {
                    setActuals(nextActuals);
                    setReview(nextReview);
                  }}
                />
              ) : null}
            </div>
          </div>

          <CompareSection
            versions={visibleVersions}
            selectedVersion={selectedVersion}
            compareIds={compareIds}
            onToggle={handleToggleCompare}
            comparison={comparison}
            comparing={comparing}
            error={compareError}
            onCompare={() => void handleCompare()}
            onGoReport={handleGoReport}
          />
        </>
      ) : null}
    </div>
  );
}
