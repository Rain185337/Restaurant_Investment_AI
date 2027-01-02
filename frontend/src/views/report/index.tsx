/**
 * 04 报告视图：选择报告来源（当前测算 / 已保存版本）→ POST /reports/build →
 * 报告头与合规徽标 → 双栏阅读（左侧 Sticky 目录 + 右侧全章节）→ 中文 Markdown 下载/复制。
 */
import { useEffect, useMemo, useRef, useState, type JSX } from "react";
import { PageHeader } from "@/components/layout";
import { Banner, Card, EmptyState, PillButton, useToast } from "@/components/ui";
import { api, ApiError, copyText, downloadPost } from "@/api/client";
import { useWorkspace } from "@/store/workspace";
import type {
  ComparisonResult,
  PlanVersionSummary,
  PlansListResponse,
  ReportBuildResponse,
} from "@/types/api";
import {
  DISCLAIMER_BANNER,
  INDEX_NOTE,
  LIVE_BADGE,
  MOCK_BADGE,
} from "@/utils/compliance";
import { formatVersionStatus } from "@/utils/format";
import ReportReader, { type ReportBadges } from "./ReportReader";
import "./report.css";

const CURRENT_SOURCE = "__current__";

interface SavedVersionOption {
  versionId: string;
  label: string;
  planId: string;
  planName: string;
  versionNo: number;
}

function buildVersionLabel(planName: string, version: PlanVersionSummary): string {
  const plan = planName || "未命名方案";
  const label = version.label ? ` · ${version.label}` : "";
  const status = version.status ? `（${formatVersionStatus(version.status)}）` : "";
  const record = version as unknown as Record<string, unknown>;
  const siteName = typeof record.site_name === "string" ? record.site_name : "";
  const site = siteName ? ` · ${siteName}` : "";
  return `${plan} · v${version.version_no}${label}${site}${status}`;
}

function normalizeVersions(res: PlansListResponse): SavedVersionOption[] {
  const options: SavedVersionOption[] = [];
  for (const item of res.all_versions || []) {
    const version = item?.version;
    if (!version?.version_id) continue;
    const planName = item.plan_name || "";
    options.push({
      versionId: version.version_id,
      label: buildVersionLabel(planName, version),
      planId: item.plan_id || version.plan_id || "",
      planName,
      versionNo: version.version_no ?? 1,
    });
  }
  return options;
}

export default function ReportView(): JSX.Element {
  const { state, dispatch, navigate } = useWorkspace();
  const { toast } = useToast();

  const [versions, setVersions] = useState<SavedVersionOption[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(true);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const [source, setSource] = useState<string>(CURRENT_SOURCE);
  const [includeCompare, setIncludeCompare] = useState(true);
  const [building, setBuilding] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<{ message: string; hint?: string } | null>(null);
  const [lastComparison, setLastComparison] = useState<ComparisonResult | null>(null);
  const sourceTouchedRef = useRef(false);

  const hasCalc = Boolean(state.evalResult?.calc);
  const sourceVersion = versions.find((option) => option.versionId === source) || null;
  const canBuild = source === CURRENT_SOURCE ? hasCalc : Boolean(sourceVersion);
  const reportState = state.reportState;

  useEffect(() => {
    let alive = true;
    setVersionsLoading(true);
    api
      .get<PlansListResponse>("/plans")
      .then((res) => {
        if (!alive) return;
        setVersions(normalizeVersions(res));
        setVersionsError(null);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setVersions([]);
        setVersionsError(err instanceof Error ? err.message : "读取已保存版本失败");
      })
      .finally(() => {
        if (alive) setVersionsLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (versionsLoading) return;
    const ids = versions.map((option) => option.versionId);
    if (source !== CURRENT_SOURCE && !ids.includes(source)) {
      const preferred =
        state.lastVersionId && ids.includes(state.lastVersionId)
          ? state.lastVersionId
          : ids[0] || CURRENT_SOURCE;
      setSource(preferred);
      return;
    }
    if (!sourceTouchedRef.current && !hasCalc && ids.length) {
      const preferred =
        state.lastVersionId && ids.includes(state.lastVersionId)
          ? state.lastVersionId
          : ids[0];
      setSource(preferred);
    }
  }, [versions, versionsLoading, hasCalc, source, state.lastVersionId]);

  const badges = useMemo<ReportBadges>(
    () => ({
      mock: state.meta?.badges?.mock || MOCK_BADGE,
      live: state.meta?.badges?.live || LIVE_BADGE,
      index_note: state.meta?.badges?.index_note || INDEX_NOTE,
      disclaimer: state.meta?.badges?.disclaimer || DISCLAIMER_BANNER,
    }),
    [state.meta],
  );

  const paramFieldLabels = useMemo<Record<string, string> | undefined>(() => {
    const fieldMeta = state.meta?.param_field_meta;
    if (!fieldMeta) return undefined;
    const labels: Record<string, string> = {};
    for (const [key, value] of Object.entries(fieldMeta)) {
      if (value?.label) labels[key] = value.label;
    }
    return labels;
  }, [state.meta]);

  const isEmpty = !versionsLoading && !hasCalc && versions.length === 0;

  function buildRequestPayload(): Record<string, unknown> | null {
    const compare = includeCompare && state.compareResult ? state.compareResult : undefined;
    const common: Record<string, unknown> = {
      include_compare: includeCompare,
      comparison: compare,
      site_ranking: state.siteRanking ?? undefined,
      confirmed_empirical: false,
    };
    if (source === CURRENT_SOURCE) {
      const calc = state.evalResult?.calc;
      if (!calc) return null;
      return {
        ...common,
        current_payload: {
          profile: state.profile ?? undefined,
          params: state.params ?? state.evalResult?.effective_params ?? undefined,
          site: state.currentSite ?? state.snapshot?.site ?? undefined,
          candidate_sites: state.savedSites ?? [],
          snapshot: state.snapshot ?? undefined,
          revenue: state.evalResult?.revenue ?? undefined,
          calc,
          assumptions: state.assumptions ?? [],
          confirmations: state.confirmations ?? [],
          pending_fields: state.pendingFields ?? [],
          plan_id: state.planId ?? undefined,
          label: "当前测算（未保存）",
          site_ranking: state.siteRanking ?? undefined,
        },
      };
    }
    return { ...common, version_id: source };
  }

  async function handleBuild(): Promise<void> {
    const body = buildRequestPayload();
    if (!body) {
      const message =
        "当前没有可生成报告的测算结果：请先在「测算与方案对比」完成测算，或选择已保存版本";
      setError({ message });
      toast(`生成报告失败：${message}`, "bad");
      return;
    }
    setBuilding(true);
    setError(null);
    try {
      const res = await api.post<ReportBuildResponse>("/reports/build", body);
      dispatch({
        type: "SET_REPORT_STATE",
        state: {
          report: res.report,
          filename: res.filename,
          markdown: res.markdown,
          sourceLabel: res.source_label,
          calibration: res.calibration,
          defaultsUsed: res.defaults_used,
          keyMetricsRows: res.key_metrics_rows,
        },
      });
      setLastComparison(includeCompare && state.compareResult ? state.compareResult : null);
      toast(
        `已生成中文投资分析报告（${res.filename}）；报告保留 mock / 未校准 / 指数口径提示。`,
        "ok",
      );
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "生成报告失败";
      const hint = err instanceof ApiError ? err.hint : undefined;
      setError({ message, hint });
      toast(`生成报告失败：${message}`, "bad");
    } finally {
      setBuilding(false);
    }
  }

  async function handleDownload(): Promise<void> {
    if (!reportState) return;
    setDownloading(true);
    setError(null);
    try {
      const fallbackName = reportState.filename || "开店投资分析报告.md";
      const result = await downloadPost(
        "/reports/download",
        {
          filename: fallbackName,
          markdown: reportState.markdown || reportState.report.markdown || "",
        },
        fallbackName,
      );
      toast(`已开始下载 Markdown 报告：${result.filename}`, "ok");
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "下载 Markdown 报告失败";
      const hint = err instanceof ApiError ? err.hint : undefined;
      setError({ message, hint });
      toast(`下载失败：${message}`, "bad");
    } finally {
      setDownloading(false);
    }
  }

  async function handleCopy(): Promise<void> {
    if (!reportState) return;
    const text = reportState.markdown || reportState.report.markdown || "";
    const ok = await copyText(text);
    if (ok) {
      toast("已复制 Markdown 全文", "ok");
    } else {
      toast("复制失败，请手动选择 Markdown 全文复制", "bad");
    }
  }

  const sourceLabelText =
    source === CURRENT_SOURCE ? "当前测算（未保存）" : sourceVersion?.label || source;

  return (
    <div className="report-page">
      <PageHeader
        eyebrow="04 报告"
        title="投资分析报告"
        description="生成中文投资分析报告：关键指标、位置依据、成本拆分、回本与保本、三情景、敏感性、画像规则、风险清单、待核实三项、来源/假设附录与免责声明。报告不构成投资建议。"
      />

      <section className="card report-controls" aria-label="报告生成控制">
        <div className="report-controls-row">
          <div className="report-field">
            <label className="report-field-label" htmlFor="report-source">
              选择报告来源
            </label>
            <select
              id="report-source"
              className="select report-source-select"
              value={source}
              onChange={(event) => {
                sourceTouchedRef.current = true;
                setSource(event.target.value);
              }}
              disabled={building || versionsLoading}
            >
              <option value={CURRENT_SOURCE}>
                当前测算（未保存）{hasCalc ? "" : "（无测算结果）"}
              </option>
              {versions.map((option) => (
                <option key={option.versionId} value={option.versionId}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <label className="report-toggle" htmlFor="report-include-compare">
            <input
              id="report-include-compare"
              type="checkbox"
              checked={includeCompare}
              onChange={(event) => setIncludeCompare(event.target.checked)}
              disabled={building}
            />
            <span>附带当前多方案对比结果</span>
          </label>

          <div className="report-controls-actions">
            <PillButton onClick={handleBuild} loading={building} disabled={!canBuild}>
              生成报告
            </PillButton>
          </div>
        </div>

        <p className="report-controls-note muted">
          {state.compareResult
            ? includeCompare
              ? "已检测到当前多方案对比结果：将随报告附带方案对比章节与差值。"
              : "已关闭附带对比：报告仅按所选来源生成。"
            : "当前没有可附带的多方案对比结果；生成时将仅按所选来源输出报告。"}
          {!canBuild
            ? " 当前来源没有测算结果：请先在「测算与方案对比」完成测算，或改选已保存版本。"
            : ""}
        </p>
      </section>

      {versionsError ? (
        <Banner tone="warn" title="读取已保存版本失败">
          {versionsError}。仍可基于当前测算生成报告。
        </Banner>
      ) : null}

      {error ? (
        <Banner
          tone="bad"
          title="报告操作失败"
          actions={
            <PillButton size="sm" variant="secondary" onClick={() => setError(null)}>
              关闭
            </PillButton>
          }
        >
          {error.message}
          {error.hint ? `（${error.hint}）` : ""}
        </Banner>
      ) : null}

      {reportState ? (
        <ReportReader
          reportState={reportState}
          badges={badges}
          paramFieldLabels={paramFieldLabels}
          comparison={lastComparison ?? (includeCompare ? state.compareResult : null)}
          downloading={downloading}
          onDownload={handleDownload}
          onCopy={handleCopy}
          onNavigateHistory={() => navigate("history")}
        />
      ) : isEmpty ? (
        <EmptyState
          marker="04 报告"
          title="还没有可生成报告的测算或版本"
          description="请先在「测算与方案对比」完成测算（并可保存版本），或前往「对话开户」生成方案后再回来生成报告。"
          actions={
            <>
              <PillButton onClick={() => navigate("calc")}>前往测算与方案对比</PillButton>
              <PillButton variant="secondary" onClick={() => navigate("dialogue")}>
                前往对话开户
              </PillButton>
            </>
          }
        />
      ) : (
        <Card className="report-placeholder" bodyPadding={false}>
          <h3 className="section-title" style={{ margin: 0 }}>
            {versionsLoading && !hasCalc ? "正在读取已保存版本…" : "尚未生成报告"}
          </h3>
          <p className="muted">
            {versionsLoading && !hasCalc
              ? "如已有保存版本，将自动出现在上方来源选择中。"
              : "点击上方「生成报告」后在此预览并下载中文 Markdown 报告（含免责声明与来源附录）。"}
          </p>
          <p className="muted">当前来源：{sourceLabelText}</p>
          <PillButton variant="secondary" onClick={() => navigate("calc")}>
            前往测算与方案对比
          </PillButton>
        </Card>
      )}
    </div>
  );
}
