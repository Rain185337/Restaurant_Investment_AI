/**
 * 02 点位与位置数据视图（F6）：
 * 顶栏控制台（mock / MCP、统计月份 YYYYMM、关键词/城市/店型筛选、解析候选点位、载入示例）
 * → 候选点位卡片 + 当前点位查询 → 位置数据快照（4 分段 Tabs）→ P1-3 实地踩点回填 → 下一步测算。
 * 所有数据口径与硬伤判定均来自 /api/v1/location/* 与 meta，不在前端重写业务规则。
 */
import { useEffect, useRef, useState, type JSX, type ReactNode } from "react";
import { api } from "@/api/client";
import { PageHeader } from "@/components/layout";
import Banner from "@/components/ui/Banner";
import Card from "@/components/ui/Card";
import EmptyState from "@/components/ui/EmptyState";
import PillButton from "@/components/ui/PillButton";
import Tabs from "@/components/ui/Tabs";
import Tag from "@/components/ui/Tag";
import { useToast } from "@/components/ui/ToastProvider";
import { useReveal } from "@/hooks";
import { useWorkspace } from "@/store/workspace";
import type {
  FieldAuditPreview,
  LocationDisplay,
  LocationResolveResponse,
  LocationSamplesResponse,
  LocationSnapshotResponse,
  MetaResponse,
  ProviderMode,
  SiteSnapshot,
  SiteSpec,
} from "@/types/api";
import { LIVE_BADGE, MOCK_BADGE } from "@/utils/compliance";
import { formatStoreType } from "@/utils/format";
import FieldAuditForm from "./FieldAuditForm";
import LocationSnapshot from "./LocationSnapshot";
import {
  getSnapshotDisplay,
  matchLabel,
  rememberSnapshotDisplay,
  stripFieldAuditFromParams,
  toLocError,
  validateMonth,
  type FieldAuditFormMeta,
  type FieldAuditRules,
  type LocError,
  type SnapshotView,
} from "./helpers";
import "./location.css";

const FALLBACK_STORE_TYPES = [
  { value: "mall", label: "商场店" },
  { value: "community", label: "社区店" },
  { value: "street", label: "街边店" },
];

function SectionReveal({
  index,
  children,
}: {
  index: number;
  children: ReactNode;
}): JSX.Element {
  const reveal = useReveal<HTMLDivElement>({ index, stagger: 60 });
  return (
    <div ref={reveal.ref} {...reveal.attrs}>
      {children}
    </div>
  );
}

export default function LocationView(): JSX.Element {
  const { state, dispatch, navigate } = useWorkspace();
  const { toast } = useToast();
  const meta = state.meta;
  const metaExt = meta as (MetaResponse & { field_audit_form?: FieldAuditFormMeta }) | null;
  const rules = (meta?.field_audit_rules || {}) as FieldAuditRules;
  const formMeta = metaExt?.field_audit_form || {};

  const mockBadge = meta?.badges?.mock || MOCK_BADGE;
  const liveBadge = meta?.badges?.live || LIVE_BADGE;
  const mockModeLabel = meta?.badges?.mock_mode || "示例数据（mock，离线）";
  const mcpModeLabel = meta?.badges?.mcp_mode || "实时 MCP（需凭证）";
  const storeTypes = meta?.store_type_options?.length
    ? meta.store_type_options
    : FALLBACK_STORE_TYPES;

  const [mode, setMode] = useState<ProviderMode>(state.providerMode === "mcp" ? "mcp" : "mock");
  const [month, setMonth] = useState<string>(state.dataMonth || "202609");
  const [monthTouched, setMonthTouched] = useState(false);
  const [query, setQuery] = useState("");
  const [city, setCity] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [resolving, setResolving] = useState(false);
  const [loadingSamples, setLoadingSamples] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [error, setError] = useState<LocError | null>(null);
  const [auditRevision, setAuditRevision] = useState(0);
  const [snapshotView, setSnapshotView] = useState<SnapshotView | null>(() => {
    const snap = state.snapshot;
    if (!snap) return null;
    const cached = getSnapshotDisplay(snap.site.id, snap.month);
    return cached ? { snapshot: snap, display: cached.display, preview: cached.preview } : null;
  });

  const lastActionRef = useRef<"resolve" | "fetch" | null>(null);
  const currentSiteRef = useRef<SiteSpec | null>(state.currentSite);
  const savedSitesRef = useRef<SiteSpec[]>(state.savedSites);
  const paramsRef = useRef(state.params);
  currentSiteRef.current = state.currentSite;
  savedSitesRef.current = state.savedSites;
  paramsRef.current = state.params;

  // 元数据异步到达时同步默认数据源与月份
  useEffect(() => {
    setMode(state.providerMode === "mcp" ? "mcp" : "mock");
  }, [state.providerMode]);

  useEffect(() => {
    if (state.dataMonth) setMonth(state.dataMonth);
  }, [state.dataMonth]);

  useEffect(() => {
    if (!state.snapshot && snapshotView) {
      setSnapshotView(null);
    }
  }, [state.snapshot, snapshotView]);

  const monthError = validateMonth(month);
  const showMonthError = Boolean(monthError) && (monthTouched || month.trim() !== "");
  const modeTabs = [
    { key: "mock", label: mockModeLabel },
    { key: "mcp", label: mcpModeLabel },
  ];

  const handleModeChange = (next: ProviderMode) => {
    setMode(next);
    dispatch({ type: "SET_PROVIDER_MODE", mode: next });
    setError(null);
  };

  const clearFieldAuditDeps = () => {
    dispatch({ type: "SET_FIELD_AUDIT", fieldAudit: null });
    const params = paramsRef.current;
    if (params?.extras && "field_audit" in params.extras) {
      dispatch({ type: "SET_PARAMS", params: stripFieldAuditFromParams(params) });
    }
  };

  const applySites = (sites: SiteSpec[]) => {
    dispatch({ type: "SET_CANDIDATES", candidates: sites });
    if (!currentSiteRef.current && sites.length) {
      const first = sites[0];
      currentSiteRef.current = first;
      dispatch({ type: "SET_CURRENT_SITE", site: first });
    }
  };

  const doResolve = async (overrideMode?: ProviderMode) => {
    const usedMode = overrideMode ?? mode;
    lastActionRef.current = "resolve";
    setError(null);
    setResolving(true);
    try {
      const body: Record<string, unknown> = { query: query.trim(), mode: usedMode };
      if (city.trim()) body.city = city.trim();
      if (typeFilter) body.store_type = typeFilter;
      const res = await api.post<LocationResolveResponse>("/location/resolve", body);
      applySites(res.sites || []);
      dispatch({ type: "SET_PROVIDER_MODE", mode: usedMode });
      setMode(usedMode);
      const modeLabel =
        res.mode_label || (usedMode === "mock" ? mockModeLabel : mcpModeLabel);
      toast(`解析到 ${res.sites?.length ?? 0} 个候选点位（来源模式：${modeLabel}）。`, "ok");
    } catch (err: unknown) {
      setError(toLocError("resolve", err));
    } finally {
      setResolving(false);
    }
  };

  const loadSamples = async () => {
    setError(null);
    setLoadingSamples(true);
    try {
      setMode("mock");
      dispatch({ type: "SET_PROVIDER_MODE", mode: "mock" });
      setQuery("");
      setCity("");
      setTypeFilter("");
      const res = await api.get<LocationSamplesResponse>("/location/samples");
      applySites(res.sites || []);
      toast(
        `已载入 ${res.sites?.length ?? 0} 个内置示例候选点（${mockModeLabel}，离线示例数据，非实时）。`,
        "ok",
      );
    } catch (err: unknown) {
      setError(toLocError("resolve", err));
    } finally {
      setLoadingSamples(false);
    }
  };

  const selectCandidate = (site: SiteSpec) => {
    const previous = currentSiteRef.current;
    setError(null);
    currentSiteRef.current = site;
    dispatch({ type: "SET_CURRENT_SITE", site });
    if (!savedSitesRef.current.some((item) => item.id === site.id)) {
      savedSitesRef.current = [...savedSitesRef.current, site];
      dispatch({ type: "ADD_SAVED_SITE", site });
    }
    if (!previous || previous.id !== site.id) {
      dispatch({ type: "SET_SNAPSHOT", snapshot: null });
      clearFieldAuditDeps();
      dispatch({ type: "SET_COMPARE_RESULT", result: null });
      setSnapshotView(null);
      toast(
        `已选择当前点位：${site.name || site.id}（${
          site.is_mock === false ? liveBadge : mockBadge
        }）。`,
        "ok",
      );
    }
  };

  const addToSaved = (site: SiteSpec) => {
    if (savedSitesRef.current.some((item) => item.id === site.id)) {
      toast(`「${site.name || site.id}」已在候选列表中。`, "default");
      return;
    }
    savedSitesRef.current = [...savedSitesRef.current, site];
    dispatch({ type: "ADD_SAVED_SITE", site });
    toast(`已加入候选列表：${site.name || site.id}。`, "ok");
  };

  const removeSaved = (site: SiteSpec) => {
    savedSitesRef.current = savedSitesRef.current.filter((item) => item.id !== site.id);
    dispatch({ type: "REMOVE_SAVED_SITE", siteId: site.id });
    toast(`已从候选列表移除：${site.name || site.id}。`, "default");
  };

  const doFetch = async (overrideMode?: ProviderMode, overrideMonth?: string) => {
    const site = currentSiteRef.current;
    if (!site) {
      setError({
        scope: "fetch",
        message: "尚未选择当前点位：请先解析候选点位，并在候选卡片中点击「设为当前点位」。",
      });
      return;
    }
    const usedMode = overrideMode ?? mode;
    const rawMonth = (overrideMonth ?? month).trim();
    const monthProblem = validateMonth(rawMonth);
    if (monthProblem) {
      setMonthTouched(true);
      setError(null);
      return;
    }
    lastActionRef.current = "fetch";
    setError(null);
    setFetching(true);
    try {
      const res = await api.post<LocationSnapshotResponse>("/location/snapshot", {
        site,
        month: rawMonth,
        mode: usedMode,
      });
      const preview = res.field_audit_preview ?? null;
      dispatch({ type: "SET_SNAPSHOT", snapshot: res.snapshot });
      dispatch({ type: "SET_DATA_MONTH", month: rawMonth });
      dispatch({ type: "SET_PROVIDER_MODE", mode: usedMode });
      clearFieldAuditDeps();
      dispatch({ type: "SET_COMPARE_RESULT", result: null });
      setMode(usedMode);
      setSnapshotView({ snapshot: res.snapshot, display: res.display, preview });
      rememberSnapshotDisplay(
        res.snapshot.site.id,
        res.snapshot.month || rawMonth,
        res.display,
        preview,
      );
      setAuditRevision((value) => value + 1);
      toast(
        `已查询位置数据：${site.name || site.id}（统计月份 ${
          res.display.month || rawMonth
        }，${res.display.badge || mockBadge}）。`,
        "ok",
      );
    } catch (err: unknown) {
      setError(toLocError("fetch", err));
    } finally {
      setFetching(false);
    }
  };

  const retryLastAction = () => {
    if (lastActionRef.current === "fetch" && currentSiteRef.current) {
      void doFetch();
    } else {
      void doResolve();
    }
  };

  const switchToMock = () => {
    setMode("mock");
    dispatch({ type: "SET_PROVIDER_MODE", mode: "mock" });
    setError(null);
    if (lastActionRef.current === "fetch" && currentSiteRef.current) {
      void doFetch("mock");
    } else {
      void doResolve("mock");
    }
  };

  const applySnapshotUpdate = (
    nextSnapshot: SiteSnapshot,
    preview: FieldAuditPreview | null,
  ) => {
    setSnapshotView((prev) => {
      if (!prev) return prev;
      rememberSnapshotDisplay(
        nextSnapshot.site.id,
        nextSnapshot.month || prev.display.month || null,
        prev.display,
        preview,
      );
      return { ...prev, snapshot: nextSnapshot, preview };
    });
    dispatch({ type: "SET_SNAPSHOT", snapshot: nextSnapshot });
    dispatch({ type: "SET_COMPARE_RESULT", result: null });
  };

  const currentSite = state.currentSite;
  const candidates = state.candidates;
  const savedSites = state.savedSites;
  const busy = resolving || fetching || loadingSamples;
  const isUnavailable = error?.status === 503 || error?.code === "UNAVAILABLE";
  const errorTitle = isUnavailable
    ? "实时 MCP 不可用（HTTP 503）"
    : error?.scope === "resolve"
      ? "解析候选点位失败"
      : "查询位置数据失败";
  const canSwitchMock = Boolean(error) && (isUnavailable || mode === "mcp");
  const snapshotSite = snapshotView?.snapshot;
  const snapshotDisplay: LocationDisplay | null = snapshotView?.display ?? null;

  return (
    <div className="loc-view">
      <PageHeader
        eyebrow="02 点位与位置数据"
        title="点位与位置数据"
        description="先选点位，再看位置数据快照：客群画像、日型与小时客流、竞争供给与可达圈；支持 P1-3 线下实地踩点回填校准。"
        actions={
          <div className="loc-steps" role="group" aria-label="操作步骤">
            <span className={`loc-step${snapshotView ? "" : " active"}`}>01 选点</span>
            <span className="loc-step-sep" aria-hidden="true">
              →
            </span>
            <span className={`loc-step${snapshotView ? " active" : ""}`}>02 看数</span>
          </div>
        }
      />

      <SectionReveal index={0}>
        <Card
          heading="位置数据查询"
          hint="选择数据源与统计月份，再解析候选点位或载入内置示例"
          className="loc-console"
        >
          <div className="stack">
            <div className="loc-mode-row">
              <span className="loc-label">位置数据源</span>
              <Tabs
                tabs={modeTabs}
                value={mode}
                onChange={(key) => handleModeChange(key === "mcp" ? "mcp" : "mock")}
                ariaLabel="位置数据源"
              />
              <span className="loc-mode-hint muted">
                {mode === "mock"
                  ? "当前模式：示例数据（mock，离线，非实时）——使用内置示例夹具，不访问网络；指数不是人数。"
                  : "当前模式：实时 MCP（需在 .env 配置 AMAP_MCP_URL / AMAP_MCP_TOKEN；会消耗调用积分）；指数不是人数。"}
              </span>
            </div>

            <div className="loc-console-grid">
              <label className="field">
                <span>地址 / 商圈 / 关键词</span>
                <input
                  className="input"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="例如：成都春熙路"
                  autoComplete="off"
                />
              </label>
              <label className="field">
                <span>城市</span>
                <input
                  className="input"
                  value={city}
                  onChange={(event) => setCity(event.target.value)}
                  placeholder="例如：成都"
                  autoComplete="off"
                />
              </label>
              <label className="field">
                <span>候选点类型筛选（可选）</span>
                <select
                  className="select"
                  value={typeFilter}
                  onChange={(event) => setTypeFilter(event.target.value)}
                >
                  <option value="">不限</option>
                  {storeTypes.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>统计月份（YYYYMM）</span>
                <input
                  className="input"
                  value={month}
                  onChange={(event) => setMonth(event.target.value)}
                  onBlur={() => setMonthTouched(true)}
                  placeholder="例如：202609"
                  inputMode="numeric"
                  maxLength={6}
                  aria-invalid={showMonthError ? "true" : undefined}
                  aria-describedby="loc-month-hint"
                />
              </label>
            </div>
            {showMonthError ? (
              <p id="loc-month-hint" className="loc-field-error" role="alert">
                {monthError}
              </p>
            ) : (
              <p id="loc-month-hint" className="loc-caption">
                统计月份格式 YYYYMM（例如 202609）；参数越界或服务不可用会给出中文提示，可重试或切换示例数据。
              </p>
            )}

            <div className="loc-actions">
              <PillButton
                onClick={() => void doResolve()}
                loading={resolving}
                disabled={loadingSamples || fetching}
              >
                解析候选点位
              </PillButton>
              <PillButton
                variant="secondary"
                onClick={() => void loadSamples()}
                loading={loadingSamples}
                disabled={resolving || fetching}
              >
                载入内置示例候选点
              </PillButton>
            </div>

            {error ? (
              <Banner
                tone="bad"
                role="alert"
                title={errorTitle}
                actions={
                  <>
                    <PillButton
                      variant="secondary"
                      size="sm"
                      onClick={retryLastAction}
                      loading={resolving || fetching}
                    >
                      重试
                    </PillButton>
                    {canSwitchMock ? (
                      <PillButton size="sm" onClick={switchToMock} disabled={resolving || fetching}>
                        一键切回示例数据（mock）
                      </PillButton>
                    ) : null}
                  </>
                }
              >
                <div>{error.message}</div>
                <div className="loc-error-hint">
                  {error.hint ||
                    "可修改参数后点「重试」，或切换到示例数据（mock，离线）；任何情况下演示不会卡死。"}
                </div>
              </Banner>
            ) : null}
          </div>
        </Card>
      </SectionReveal>

      <SectionReveal index={1}>
        <Card
          heading="候选点位"
          hint={
            candidates.length
              ? `共 ${candidates.length} 个 · ${
                  currentSite ? `当前点位：${currentSite.name || currentSite.id}` : "尚未选择当前点位"
                }`
              : undefined
          }
          className="loc-candidates"
        >
          <div className="stack">
            {candidates.length === 0 ? (
              <EmptyState
                marker="02 · 选点"
                title="还没有候选点位"
                description="点击上方「载入内置示例候选点」离线体验（mock，非实时），或填写关键词 / 城市 / 店型后点击「解析候选点位」。"
              />
            ) : (
              <div className="loc-candidates-grid">
                {candidates.map((site) => {
                  const isCurrent = currentSite?.id === site.id;
                  const isSaved = savedSites.some((item) => item.id === site.id);
                  const isMock = site.is_mock !== false;
                  const metaLine = [
                    formatStoreType(site.type),
                    [site.city, site.business_district].filter(Boolean).join(" / "),
                    site.month ? `统计月份 ${site.month}` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <article
                      key={site.id}
                      className={`loc-site-card${isCurrent ? " selected" : ""}`}
                      aria-current={isCurrent ? "true" : undefined}
                    >
                      <div className="loc-site-head">
                        <div className="grow">
                          <div className="loc-site-title">{site.name || site.id}</div>
                          <div className="loc-site-meta">{metaLine || "—"}</div>
                        </div>
                        <div className="loc-tags">
                          {isCurrent ? (
                            <Tag tone="ok" dot>
                              当前点位
                            </Tag>
                          ) : null}
                          <Tag tone={isMock ? "warn" : "ok"}>
                            {isMock ? mockBadge : liveBadge}
                          </Tag>
                        </div>
                      </div>
                      <div className="loc-site-address muted">{site.address || "地址未提供"}</div>
                      {site.extra?.match ? (
                        <div className="loc-site-meta">
                          匹配方式：{matchLabel(site.extra.match)}
                        </div>
                      ) : null}
                      <div className="loc-site-actions">
                        <PillButton
                          size="sm"
                          variant="secondary"
                          disabled={isCurrent}
                          onClick={() => selectCandidate(site)}
                        >
                          {isCurrent ? "当前点位" : "设为当前点位"}
                        </PillButton>
                        <PillButton
                          size="sm"
                          variant="secondary"
                          disabled={isSaved}
                          onClick={() => addToSaved(site)}
                        >
                          {isSaved ? "已加入候选列表" : "加入候选列表（供多点位筛选）"}
                        </PillButton>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}

            {savedSites.length ? (
              <div className="loc-saved">
                <div className="loc-saved-head">
                  <strong>已保存候选列表（{savedSites.length}）</strong>
                  <span className="loc-caption muted">供 P2-1 多点位批量筛选使用</span>
                </div>
                <ul className="loc-saved-list">
                  {savedSites.map((site) => (
                    <li key={site.id} className="loc-saved-item">
                      <span className="loc-saved-name">{site.name || site.id}</span>
                      <Tag tone="neutral">{formatStoreType(site.type)}</Tag>
                      <Tag tone={site.is_mock === false ? "ok" : "warn"}>
                        {site.is_mock === false ? liveBadge : mockBadge}
                      </Tag>
                      <PillButton
                        size="sm"
                        variant="secondary"
                        aria-label={`移除候选点位 ${site.name || site.id}`}
                        onClick={() => removeSaved(site)}
                      >
                        移除
                      </PillButton>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            <div className="loc-current-bar">
              <div className="grow">
                <div className="loc-current-title">
                  当前点位：{currentSite ? currentSite.name || currentSite.id : "尚未选择"}
                </div>
                <div className="loc-caption muted">
                  {currentSite
                    ? `统计月份 ${month || "—"} · ${mode === "mock" ? mockModeLabel : mcpModeLabel}`
                    : "请先在候选卡片中点击「设为当前点位」，再查询位置数据。"}
                </div>
              </div>
              <PillButton
                onClick={() => void doFetch()}
                loading={fetching}
                disabled={!currentSite || resolving || loadingSamples}
              >
                查询位置数据
              </PillButton>
            </div>
          </div>
        </Card>
      </SectionReveal>

      <SectionReveal index={2}>
        {snapshotView && snapshotSite && snapshotDisplay ? (
          <Card
            className="loc-snapshot-card"
            bodyPadding={false}
            heading="位置数据快照"
            hint={`${snapshotSite.site.name || snapshotSite.site.id} · 统计月份 ${
              snapshotDisplay.month || snapshotSite.site.month || month || "—"
            }`}
            actions={
              <div className="loc-tags">
                <Tag tone={snapshotSite.is_mock === false ? "ok" : "warn"} dot>
                  {snapshotDisplay.badge ||
                    (snapshotSite.is_mock === false ? liveBadge : mockBadge)}
                </Tag>
              </div>
            }
          >
            <div className="loc-snapshot-body">
              <LocationSnapshot snapshot={snapshotSite} display={snapshotDisplay} />
            </div>
          </Card>
        ) : (
          <Card className="loc-snapshot-empty">
            <EmptyState
              marker="02 · 看数"
              title="尚未查询位置数据"
              description={
                currentSite
                  ? "填写统计月份 YYYYMM 后点击「查询位置数据」，即可查看客群画像、日型与小时客流、竞争供给与可达圈。"
                  : "请先载入或解析候选点位并设为当前点位，再点击「查询位置数据」。"
              }
            />
          </Card>
        )}
      </SectionReveal>

      {snapshotView && snapshotSite ? (
        <SectionReveal index={3}>
          <FieldAuditForm
            key={`${snapshotSite.site.id}|${
              snapshotView.display.month || snapshotSite.site.month || month
            }|${auditRevision}`}
            snapshot={snapshotSite}
            currentSite={currentSite}
            rules={rules}
            formMeta={formMeta}
            onSnapshotUpdate={applySnapshotUpdate}
          />
        </SectionReveal>
      ) : null}

      <SectionReveal index={4}>
        <div className="loc-next">
          <div className="loc-caption muted">
            {snapshotView
              ? "位置快照与实地踩点已就绪，继续进入测算查看位置驱动营收区间与三情景。"
              : "查询位置数据后，将自动带入位置驱动营收区间。"}
          </div>
          <PillButton onClick={() => navigate("calc")}>下一步：前往测算与方案对比</PillButton>
        </div>
      </SectionReveal>
    </div>
  );
}
