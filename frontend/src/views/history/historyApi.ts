/**
 * 05 版本历史视图的 API 封装：只编排既有 `/api/v1/plans`、`/versions` 端点，
 * 不新增契约字段、不在前端重写任何业务/财务口径。
 */
import { api } from "@/api/client";
import type {
  ActualsResponse,
  ActualsReviewResult,
  Assumption,
  CalcResult,
  CompareResponse,
  Confirmation,
  CostParams,
  PlanVersion,
  PlansListResponse,
  RecordActualResponse,
  ReferenceStore,
  RevenueEstimate,
  SaveVersionResponse,
  SiteSnapshot,
  SiteSpec,
  StoreActual,
  UserProfile,
  VersionDetailResponse,
} from "@/types/api";
import type { ActualPayload } from "./historyLogic";

export function fetchPlans(): Promise<PlansListResponse> {
  return api.get<PlansListResponse>("/plans");
}

export function fetchVersionDetail(versionId: string): Promise<VersionDetailResponse> {
  return api.get<VersionDetailResponse>(`/versions/${encodeURIComponent(versionId)}`);
}

export interface SaveVersionPayload {
  plan_id?: string;
  plan_name: string;
  label: string;
  confirmed: boolean;
  profile: UserProfile;
  params: CostParams;
  site?: SiteSpec | null;
  candidate_sites?: SiteSpec[];
  snapshot?: SiteSnapshot | null;
  revenue?: RevenueEstimate | null;
  calc?: CalcResult | null;
  assumptions?: Assumption[];
  confirmations?: Confirmation[];
  pending_fields?: string[];
}

export function saveVersion(payload: SaveVersionPayload): Promise<SaveVersionResponse> {
  return api.post<SaveVersionResponse>("/versions", payload);
}

export function confirmVersion(versionId: string): Promise<{ version: PlanVersion }> {
  return api.post<{ version: PlanVersion }>(
    `/versions/${encodeURIComponent(versionId)}/confirm`,
    {},
  );
}

export function applyVersion(versionId: string): Promise<{ version: PlanVersion }> {
  return api.post<{ version: PlanVersion }>(`/versions/${encodeURIComponent(versionId)}/apply`, {});
}

export function rollbackVersion(
  versionId: string,
  reason: string,
): Promise<{ version: PlanVersion }> {
  return api.post<{ version: PlanVersion }>(
    `/versions/${encodeURIComponent(versionId)}/rollback`,
    { label: reason },
  );
}

export function compareVersions(versionIds: string[]): Promise<CompareResponse> {
  return api.post<CompareResponse>("/versions/compare", { version_ids: versionIds });
}

export function fetchActuals(
  versionId: string,
  confirmedEmpirical: boolean,
): Promise<ActualsResponse> {
  const query = confirmedEmpirical ? "?confirmed_empirical=true" : "?confirmed_empirical=false";
  return api.get<ActualsResponse>(`/versions/${encodeURIComponent(versionId)}/actuals${query}`);
}

export function recordActual(
  versionId: string,
  payload: ActualPayload,
): Promise<RecordActualResponse> {
  return api.post<RecordActualResponse>(
    `/versions/${encodeURIComponent(versionId)}/actuals`,
    payload,
  );
}

export interface DeleteActualResponse {
  deleted: boolean;
  actuals: StoreActual[];
  review?: ActualsReviewResult | null;
}

export function deleteActual(versionId: string, actualId: string): Promise<DeleteActualResponse> {
  return api.del<DeleteActualResponse>(
    `/versions/${encodeURIComponent(versionId)}/actuals/${encodeURIComponent(actualId)}`,
  );
}

export function actualsToReferenceStore(
  versionId: string,
): Promise<{ reference_store: ReferenceStore }> {
  return api.post<{ reference_store: ReferenceStore }>(
    `/versions/${encodeURIComponent(versionId)}/actuals/to-reference-store`,
    {},
  );
}
