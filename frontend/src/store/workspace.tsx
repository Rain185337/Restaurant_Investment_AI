/** 跨 5 视图共享工作区状态（React Context + useReducer）。 */
import {
  createContext,
  useContext,
  useEffect,
  useReducer,
  type Dispatch,
  type JSX,
  type ReactNode,
} from "react";
import type {
  Assumption,
  CalcResult,
  ComparisonResult,
  Confirmation,
  CostParams,
  EvaluateResponse,
  GeneratedPlanPayload,
  MetaResponse,
  PlanVersion,
  ProviderMode,
  ReferenceStore,
  ReportData,
  RevenueEstimate,
  ScreenResponse,
  SessionSnapshot,
  SiteRankingResult,
  SiteSnapshot,
  SiteSpec,
  UserProfile,
  ViewKey,
} from "@/types/api";

export interface TemplateState {
  key: string;
  label: string;
  detail: Record<string, unknown> | null;
  assumptions: Assumption[];
  summaryRows?: unknown[];
}

export interface CalcOptionsState {
  useRef: boolean;
  referenceStore: ReferenceStore | null;
  usePeer: boolean;
  franchiseClaim: Record<string, unknown> | null;
  channelModel: Record<string, unknown> | null;
  seasonality: Record<string, unknown> | null;
  leaseContract: Record<string, unknown> | null;
  franchiseContract: Record<string, unknown> | null;
}

export interface ReportState {
  report: ReportData;
  filename: string;
  markdown: string;
  sourceLabel: string;
  calibration: string;
  defaultsUsed: boolean | null;
  keyMetricsRows?: (string | null)[][];
}

export interface WorkspaceState {
  activeView: ViewKey;
  meta: MetaResponse | null;
  providerMode: ProviderMode;
  dataMonth: string;
  session: SessionSnapshot | null;
  generated: boolean;
  planId: string | null;
  planName: string;
  profile: UserProfile | null;
  params: CostParams | null;
  defaultsConfirmed: boolean;
  assumptions: Assumption[];
  confirmations: Confirmation[];
  pendingFields: string[];
  template: TemplateState | null;
  candidates: SiteSpec[];
  savedSites: SiteSpec[];
  currentSite: SiteSpec | null;
  snapshot: SiteSnapshot | null;
  snapshotCache: Record<string, SiteSnapshot>;
  fieldAudit: Record<string, unknown> | null;
  calcOptions: CalcOptionsState;
  evalResult: EvaluateResponse | null;
  siteRanking: SiteRankingResult | null;
  screenResult: ScreenResponse | null;
  screenCandidates: unknown[];
  compareResult: ComparisonResult | null;
  reportState: ReportState | null;
  lastVersionId: string | null;
  histPlanId: string | null;
  savedVersionIds: string[];
}

export const initialCalcOptions: CalcOptionsState = {
  useRef: false,
  referenceStore: null,
  usePeer: false,
  franchiseClaim: null,
  channelModel: null,
  seasonality: null,
  leaseContract: null,
  franchiseContract: null,
};

export const initialWorkspaceState: WorkspaceState = {
  activeView: "dialogue",
  meta: null,
  providerMode: "mock",
  dataMonth: "202609",
  session: null,
  generated: false,
  planId: null,
  planName: "",
  profile: null,
  params: null,
  defaultsConfirmed: false,
  assumptions: [],
  confirmations: [],
  pendingFields: [],
  template: null,
  candidates: [],
  savedSites: [],
  currentSite: null,
  snapshot: null,
  snapshotCache: {},
  fieldAudit: null,
  calcOptions: { ...initialCalcOptions },
  evalResult: null,
  siteRanking: null,
  screenResult: null,
  screenCandidates: [],
  compareResult: null,
  reportState: null,
  lastVersionId: null,
  histPlanId: null,
  savedVersionIds: [],
};

export type WorkspaceAction =
  | { type: "SET_ACTIVE_VIEW"; view: ViewKey }
  | { type: "SET_META"; meta: MetaResponse }
  | { type: "SET_PROVIDER_MODE"; mode: ProviderMode }
  | { type: "SET_DATA_MONTH"; month: string }
  | { type: "SET_SESSION"; session: SessionSnapshot | null }
  | { type: "APPLY_GENERATED_PLAN"; payload: GeneratedPlanPayload }
  | { type: "SET_PROFILE"; profile: UserProfile | null }
  | { type: "SET_PARAMS"; params: CostParams | null }
  | { type: "PATCH_PARAMS"; patch: Partial<CostParams> }
  | { type: "SET_DEFAULTS_CONFIRMED"; value: boolean }
  | { type: "SET_ASSUMPTIONS"; assumptions: Assumption[] }
  | { type: "SET_CONFIRMATIONS"; confirmations: Confirmation[] }
  | { type: "SET_PENDING_FIELDS"; pendingFields: string[] }
  | { type: "SET_TEMPLATE"; template: TemplateState | null }
  | { type: "SET_CANDIDATES"; candidates: SiteSpec[] }
  | { type: "SET_SAVED_SITES"; savedSites: SiteSpec[] }
  | { type: "ADD_SAVED_SITE"; site: SiteSpec }
  | { type: "REMOVE_SAVED_SITE"; siteId: string }
  | { type: "SET_CURRENT_SITE"; site: SiteSpec | null }
  | { type: "SET_SNAPSHOT"; snapshot: SiteSnapshot | null }
  | { type: "SET_SNAPSHOT_CACHE"; cache: Record<string, SiteSnapshot> }
  | { type: "UPSERT_SNAPSHOT_CACHE"; key: string; snapshot: SiteSnapshot }
  | { type: "SET_FIELD_AUDIT"; fieldAudit: Record<string, unknown> | null }
  | { type: "PATCH_CALC_OPTIONS"; patch: Partial<CalcOptionsState> }
  | { type: "SET_EVAL_RESULT"; result: EvaluateResponse | null }
  | { type: "SET_SITE_RANKING"; result: SiteRankingResult | null }
  | { type: "SET_SCREEN_RESULT"; result: ScreenResponse | null }
  | { type: "SET_COMPARE_RESULT"; result: ComparisonResult | null }
  | { type: "SET_REPORT_STATE"; state: ReportState | null }
  | { type: "SET_PLAN"; planId?: string | null; planName?: string }
  | { type: "SET_LAST_VERSION_ID"; versionId: string | null }
  | { type: "SET_HIST_PLAN_ID"; planId: string | null }
  | { type: "SET_SAVED_VERSION_IDS"; ids: string[] }
  | { type: "PATCH_STATE"; patch: Partial<WorkspaceState> }
  | { type: "RESET_WORKSPACE" };

function mergeSites(existing: SiteSpec[], incoming: SiteSpec[]): SiteSpec[] {
  const seen = new Set(existing.map((s) => s.id));
  const out = [...existing];
  for (const site of incoming) {
    if (!site?.id || seen.has(site.id)) continue;
    seen.add(site.id);
    out.push(site);
  }
  return out;
}

function applyGenerated(state: WorkspaceState, payload: GeneratedPlanPayload): WorkspaceState {
  const defaultsUsed = Boolean(payload.params?.extras?.defaults_used);
  return {
    ...state,
    generated: true,
    planName: payload.plan_name || state.planName || "未命名开店方案",
    profile: payload.profile ?? state.profile,
    params: payload.params ?? state.params,
    assumptions: payload.assumptions ?? [],
    confirmations: payload.confirmations ?? [],
    pendingFields: payload.pending_fields ?? [],
    defaultsConfirmed: defaultsUsed ? false : state.defaultsConfirmed,
    candidates: payload.sites?.length ? mergeSites(state.candidates, payload.sites) : state.candidates,
    evalResult: null,
    siteRanking: null,
    screenResult: null,
    reportState: null,
  };
}

export function workspaceReducer(
  state: WorkspaceState,
  action: WorkspaceAction,
): WorkspaceState {
  switch (action.type) {
    case "SET_ACTIVE_VIEW":
      return { ...state, activeView: action.view };
    case "SET_META":
      return { ...state, meta: action.meta };
    case "SET_PROVIDER_MODE":
      return { ...state, providerMode: action.mode };
    case "SET_DATA_MONTH":
      return { ...state, dataMonth: action.month };
    case "SET_SESSION":
      return { ...state, session: action.session };
    case "APPLY_GENERATED_PLAN":
      return applyGenerated(state, action.payload);
    case "SET_PROFILE":
      return { ...state, profile: action.profile };
    case "SET_PARAMS":
      return { ...state, params: action.params };
    case "PATCH_PARAMS":
      return { ...state, params: { ...(state.params || {}), ...action.patch } };
    case "SET_DEFAULTS_CONFIRMED":
      return { ...state, defaultsConfirmed: action.value };
    case "SET_ASSUMPTIONS":
      return { ...state, assumptions: action.assumptions };
    case "SET_CONFIRMATIONS":
      return { ...state, confirmations: action.confirmations };
    case "SET_PENDING_FIELDS":
      return { ...state, pendingFields: action.pendingFields };
    case "SET_TEMPLATE":
      return { ...state, template: action.template };
    case "SET_CANDIDATES":
      return { ...state, candidates: action.candidates };
    case "SET_SAVED_SITES":
      return { ...state, savedSites: action.savedSites };
    case "ADD_SAVED_SITE":
      return { ...state, savedSites: mergeSites(state.savedSites, [action.site]) };
    case "REMOVE_SAVED_SITE":
      return {
        ...state,
        savedSites: state.savedSites.filter((s) => s.id !== action.siteId),
      };
    case "SET_CURRENT_SITE":
      return { ...state, currentSite: action.site };
    case "SET_SNAPSHOT": {
      const snap = action.snapshot;
      const cache = snap?.site?.id
        ? { ...state.snapshotCache, [snap.site.id]: snap }
        : state.snapshotCache;
      return {
        ...state,
        snapshot: snap,
        snapshotCache: cache,
        evalResult: null,
        siteRanking: null,
        screenResult: null,
        reportState: null,
      };
    }
    case "SET_SNAPSHOT_CACHE":
      return { ...state, snapshotCache: action.cache };
    case "UPSERT_SNAPSHOT_CACHE":
      return {
        ...state,
        snapshotCache: { ...state.snapshotCache, [action.key]: action.snapshot },
      };
    case "SET_FIELD_AUDIT":
      return { ...state, fieldAudit: action.fieldAudit };
    case "PATCH_CALC_OPTIONS":
      return { ...state, calcOptions: { ...state.calcOptions, ...action.patch } };
    case "SET_EVAL_RESULT":
      return { ...state, evalResult: action.result };
    case "SET_SITE_RANKING":
      return { ...state, siteRanking: action.result };
    case "SET_SCREEN_RESULT":
      return {
        ...state,
        screenResult: action.result,
        siteRanking: action.result?.ranking ?? state.siteRanking,
        screenCandidates: action.result ? state.screenCandidates : [],
      };
    case "SET_COMPARE_RESULT":
      return { ...state, compareResult: action.result };
    case "SET_REPORT_STATE":
      return { ...state, reportState: action.state };
    case "SET_PLAN":
      return {
        ...state,
        planId: action.planId !== undefined ? action.planId : state.planId,
        planName: action.planName !== undefined ? action.planName : state.planName,
      };
    case "SET_LAST_VERSION_ID":
      return { ...state, lastVersionId: action.versionId };
    case "SET_HIST_PLAN_ID":
      return { ...state, histPlanId: action.planId, planId: action.planId ?? state.planId };
    case "SET_SAVED_VERSION_IDS":
      return { ...state, savedVersionIds: action.ids };
    case "PATCH_STATE":
      return { ...state, ...action.patch };
    case "RESET_WORKSPACE":
      return {
        ...initialWorkspaceState,
        activeView: state.activeView,
        meta: state.meta,
        providerMode: state.providerMode,
        dataMonth: state.dataMonth,
      };
    default:
      return state;
  }
}

interface WorkspaceContextValue {
  state: WorkspaceState;
  dispatch: Dispatch<WorkspaceAction>;
  navigate: (view: ViewKey) => void;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function WorkspaceProvider({ children }: { children: ReactNode }): JSX.Element {
  const [state, dispatch] = useReducer(workspaceReducer, initialWorkspaceState);

  // 会话 ID 写入 sessionStorage，便于刷新后恢复（不持久化敏感数据）
  useEffect(() => {
    try {
      if (state.session?.session_id) {
        window.sessionStorage.setItem("ria_session_id", state.session.session_id);
      }
    } catch {
      // sessionStorage unavailable in private mode
    }
  }, [state.session?.session_id]);

  const navigate = (view: ViewKey) => dispatch({ type: "SET_ACTIVE_VIEW", view });

  return (
    <WorkspaceContext.Provider value={{ state, dispatch, navigate }}>
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error("useWorkspace 必须在 <WorkspaceProvider> 内使用");
  }
  return ctx;
}

export type { CalcResult, RevenueEstimate, PlanVersion };
