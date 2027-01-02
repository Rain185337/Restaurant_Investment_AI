/**
 * Tab 3「多点位批量筛选（P2-1）」：
 * 勾选 2–10 个候选点 → POST /calc/screen（优先复用缓存，不重复取数）
 * → 门禁优先排名表 + ParetoScatterChart + RankingRadarChart + 实地踩点优先级 + 谈判筹码。
 */
import { useCallback, useEffect, useMemo, useState, type JSX, type ReactNode } from "react";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import Chip from "@/components/ui/Chip";
import PillButton from "@/components/ui/PillButton";
import { useToast } from "@/components/ui/ToastProvider";
import { ParetoScatterChart, RankingRadarChart } from "@/components/charts";
import { api, ApiError } from "@/api/client";
import type {
  LocationSamplesResponse,
  RankingCandidate,
  ScreenResponse,
  SiteRankingResult,
  SiteSpec,
} from "@/types/api";
import {
  formatCalibration,
  formatGateStatus,
  formatMoney,
  formatNumber,
  formatPercent,
  formatStoreType,
} from "@/utils/format";
import { useCalcContext } from "./context";
import { buildReferenceStore, dedupeSites } from "./model";
import { SimpleTable } from "./inputs";

function candidateLabel(site: SiteSpec): string {
  return `${site.name || site.id}（${formatStoreType(site.type)}）`;
}

function errText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "多候选点位批量筛选失败";
}

function rankingCandidates(ranking: SiteRankingResult | null): RankingCandidate[] {
  if (!ranking) return [];
  if (Array.isArray(ranking.candidates) && ranking.candidates.length) return ranking.candidates;
  const list = (ranking as unknown as { ranking?: RankingCandidate[] }).ranking;
  return Array.isArray(list) ? list : [];
}

export default function ScreeningTab(): JSX.Element {
  const { state, dispatch, forms } = useCalcContext();
  const { toast } = useToast();

  const [samples, setSamples] = useState<SiteSpec[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [running, setRunning] = useState(false);
  const [screenError, setScreenError] = useState<string | null>(null);

  const allowSample = state.providerMode === "mock" || state.snapshot?.is_mock === true;

  useEffect(() => {
    if (!allowSample) return undefined;
    let alive = true;
    api
      .get<LocationSamplesResponse>("/location/samples")
      .then((res) => {
        if (alive) setSamples(Array.isArray(res.sites) ? res.sites : []);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [allowSample]);

  const options = useMemo(
    () =>
      dedupeSites(
        state.snapshot?.site ? [state.snapshot.site] : [],
        state.currentSite ? [state.currentSite] : [],
        state.savedSites,
        state.candidates,
        allowSample ? samples : [],
      ),
    [state.snapshot?.site, state.currentSite, state.savedSites, state.candidates, allowSample, samples],
  );

  useEffect(() => {
    setSelectedIds((prev) => {
      const valid = prev.filter((id) => options.some((site) => site.id === id));
      if (valid.length) return valid;
      return options.slice(0, Math.min(3, options.length)).map((site) => site.id);
    });
  }, [options]);

  const toggleSite = useCallback((id: string) => {
    setScreenError(null);
    setSelectedIds((prev) => {
      if (prev.includes(id)) return prev.filter((item) => item !== id);
      if (prev.length >= 10) {
        setScreenError("最多选择 10 个候选点位进行批量筛选。");
        return prev;
      }
      return [...prev, id];
    });
  }, []);

  const currentSiteId = state.snapshot?.site?.id || state.currentSite?.id || null;

  const runScreening = useCallback(async () => {
    const selectedSites = options.filter((site) => selectedIds.includes(site.id));
    if (selectedSites.length < 2) {
      const message = "请至少选择 2 个候选点位后再进行批量筛选。";
      setScreenError(message);
      toast(message, "warn");
      return;
    }
    if (selectedSites.length > 10) {
      const message = "最多选择 10 个候选点位进行批量筛选。";
      setScreenError(message);
      toast(message, "warn");
      return;
    }
    // F2 约定：sites[0] 视为当前点位（顶层 field_audit 仅应用到当前点位快照）
    const ordered = currentSiteId
      ? [
          ...selectedSites.filter((site) => site.id === currentSiteId),
          ...selectedSites.filter((site) => site.id !== currentSiteId),
        ]
      : selectedSites;
    const snapshotCache: Record<string, unknown> = { ...state.snapshotCache };
    if (state.snapshot?.site?.id) snapshotCache[state.snapshot.site.id] = state.snapshot;
    const referenceStore = forms.useRef ? buildReferenceStore(forms) : null;

    setRunning(true);
    setScreenError(null);
    try {
      const result = await api.post<ScreenResponse>("/calc/screen", {
        sites: ordered,
        profile: state.profile ?? {},
        params: state.params ?? {},
        month: state.snapshot?.month || state.dataMonth,
        mode: state.providerMode,
        snapshot_cache: snapshotCache,
        reference_store: referenceStore ?? undefined,
        field_audit: state.fieldAudit ?? undefined,
      });
      dispatch({ type: "SET_SCREEN_RESULT", result });
      toast(
        `已完成 ${result.evaluated_count ?? ordered.length} 个候选点位批量筛选（门禁优先排序 + 帕累托前沿；结果可在下方查看并带入报告）。`,
        "ok",
      );
    } catch (err) {
      const message = errText(err);
      setScreenError(message);
      toast(`多候选点位批量筛选失败：${message}`, "bad");
    } finally {
      setRunning(false);
    }
  }, [
    options,
    selectedIds,
    currentSiteId,
    state.snapshotCache,
    state.snapshot,
    state.profile,
    state.params,
    state.dataMonth,
    state.providerMode,
    state.fieldAudit,
    forms,
    dispatch,
    toast,
  ]);

  const ranking = state.screenResult?.ranking ?? state.siteRanking ?? null;
  const candidates = rankingCandidates(ranking);
  const evaluatedCount = state.screenResult?.evaluated_count ?? candidates.length;
  const priority = ranking?.field_audit_priority ?? [];
  const negotiation = ranking?.negotiation_points ?? [];
  const counts = ranking?.counts ?? {};
  const warningList = state.screenResult?.warnings ?? [];

  const rankingRows: ReactNode[][] = candidates.map((candidate) => {
    const dims = candidate.dimensions ?? {};
    const dim = (key: string) => formatNumber(Number(dims[key] ?? 0), 0);
    const pareto =
      candidate.is_pareto_optimal || candidate.pareto_optimal ? "★ 帕累托前沿" : "—";
    return [
      `#${candidate.rank ?? "—"}`,
      candidate.label || candidate.candidate_id,
      candidate.gate_label || formatGateStatus(candidate.gate_status),
      formatNumber(Number(candidate.score ?? 0), 1),
      `${dim("payback_speed")} / ${dim("downside_safety")} / ${dim("location_fit")} / ${dim("capital_efficiency")}`,
      formatMoney(candidate.initial_investment),
      formatMoney(candidate.monthly_net_profit),
      formatPercent(candidate.first_year_loss_prob),
      pareto,
    ];
  });

  const priorityRows: ReactNode[][] = priority.map((entry, index) => [
    String(entry.priority ?? index + 1),
    entry.label || entry.candidate_id || "—",
    entry.rank !== null && entry.rank !== undefined ? String(entry.rank) : "—",
    entry.calibration ? formatCalibration(entry.calibration) : "—",
    entry.needs_field_audit ? "是" : "否",
    entry.reason || "—",
  ]);

  const countSummary = Object.keys(counts).length
    ? `门禁分布：${Object.entries(counts)
        .map(([key, value]) => `${formatGateStatus(key)} ${value}`)
        .join(" ｜ ")}`
    : "";

  const selectedCount = selectedIds.filter((id) => options.some((site) => site.id === id)).length;

  return (
    <div className="stack calc-tab-stack">
      <Card
        heading="多候选点位一键批量筛选（P2-1；门禁优先排序 + 风险偏好加权分 + 帕累托前沿）"
        hint="2–10 个候选点；优先复用缓存/示例快照，不追加网络请求"
      >
        <div className="stack">
          <p className="hint muted">
            勾选 2–10 个候选点位（默认复用已缓存/示例快照，不追加网络请求；真实 MCP 需先在「02 点位与位置数据」查询缓存），批量跑估值→规则→测算→蒙特卡洛→合同生命周期→风险→门禁→帕累托排序。
          </p>
          {options.length >= 2 ? (
            <>
              <div className="calc-site-picker" role="group" aria-label="选择 2–10 个候选点位进行批量筛选">
                {options.map((site) => {
                  const active = selectedIds.includes(site.id);
                  return (
                    <Chip
                      key={site.id}
                      active={active}
                      onClick={() => toggleSite(site.id)}
                    >
                      {candidateLabel(site)}
                    </Chip>
                  );
                })}
              </div>
              <div className="calc-inline-controls">
                <PillButton loading={running} onClick={runScreening}>
                  运行多候选点位批量筛选
                </PillButton>
                <span className="hint muted">
                  已选择 {selectedCount} / 最多 10 个（至少 2 个）｜ 当前数据源：{state.providerMode === "mock" ? "示例数据（mock，离线）" : "实时 MCP"}
                </span>
              </div>
            </>
          ) : (
            <Banner tone="info">
              当前可用候选点位不足 2 个：请先在「02 点位与位置数据」解析 / 载入示例候选点位，或使用示例数据模式。
            </Banner>
          )}
          {screenError ? <Banner tone="bad">{screenError}</Banner> : null}
          {warningList.length ? (
            <Banner tone="warn" title="批量筛选提示">
              <ul className="calc-bullet-list">
                {warningList.map((warning, index) => (
                  <li key={`${warning}-${index}`}>{warning}</li>
                ))}
              </ul>
            </Banner>
          ) : null}
        </div>
      </Card>

      {ranking && candidates.length ? (
        <Card
          heading="候选点综合筛选排名（门禁优先字典序）"
          hint={`共评估 ${evaluatedCount} 个候选点位${countSummary ? ` ｜ ${countSummary}` : ""}`}
        >
          <div className="stack">
            <SimpleTable
              headers={[
                "排名",
                "候选点位",
                "门禁",
                "综合分",
                "回本/下行/位置/资金",
                "初始投入",
                "月净利",
                "首年亏损概率",
                "帕累托",
              ]}
              rows={rankingRows}
              caption="候选点综合筛选排名"
              numericColumns={[3, 5, 6, 7]}
            />
            {ranking.disclaimer ? <p className="hint muted">{ranking.disclaimer}</p> : null}
            <div className="calc-chart-grid-2">
              <div className="calc-chart-block">
                <h4 className="calc-subhead">帕累托前沿（初始投入 vs 稳态月净利）</h4>
                <ParetoScatterChart ranking={ranking} />
              </div>
              <div className="calc-chart-block">
                <h4 className="calc-subhead">TOP 3 候选点四维评分雷达</h4>
                <RankingRadarChart ranking={ranking} />
              </div>
            </div>

            <div className="stack">
              <h4 className="calc-subhead">实地踩点优先级清单</h4>
              {priorityRows.length ? (
                <SimpleTable
                  headers={["优先级", "候选点位", "综合排名", "校准方式", "需实地踩点", "说明"]}
                  rows={priorityRows}
                  caption="实地踩点优先级清单"
                />
              ) : (
                <p className="hint muted">
                  当前所有候选点均触发红线拦截，不生成实地踩点优先级清单；请先消除红线项或调整参数后重新筛选。
                </p>
              )}
            </div>

            {negotiation.length ? (
              <div className="stack">
                <h4 className="calc-subhead">谈判筹码</h4>
                <div className="calc-negotiation-grid">
                  {negotiation.map((entry, index) => {
                    if (!entry || !Array.isArray(entry.talking_points) || !entry.talking_points.length) {
                      return null;
                    }
                    return (
                      <Card
                        key={`${entry.candidate_id || index}`}
                        heading={`${entry.label || entry.candidate_id || "候选点位"} · 谈判筹码`}
                        headingLevel="h4"
                      >
                        <ul className="calc-bullet-list">
                          {entry.talking_points.map((point, i) => (
                            <li key={`${point}-${i}`}>{point}</li>
                          ))}
                        </ul>
                      </Card>
                    );
                  })}
                </div>
              </div>
            ) : null}
            <p className="hint muted">
              排序为条件式优先级参考，不构成投资建议，也不替用户作出决策；完整结果会随当前报告一并展示。
            </p>
          </div>
        </Card>
      ) : (
        <Card heading="筛选结果">
          <Banner tone="info">
            尚未运行批量筛选：选择 2–10 个候选点位后点击「运行多候选点位批量筛选」，结果将展示排名表、帕累托散点图、TOP3 雷达图、实地踩点优先级与谈判筹码。
          </Banner>
        </Card>
      )}
    </div>
  );
}
