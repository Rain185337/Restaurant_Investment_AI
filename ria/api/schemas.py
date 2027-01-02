"""冻结的 API 请求 / 响应模型（Pydantic v2）与序列化辅助。

契约约定：
- 所有路径位于 ``/api/v1``；金额单位统一为元；日期时间 ISO-8601；
- 领域对象（UserProfile / CostParams / SiteSnapshot / CalcResult / PlanVersion / ReportData 等）
  统一通过 ``ria.contracts.ContractBase.to_dict()`` / ``to_plain()`` 输出，不在 API 层重算业务字段；
- 请求模型允许忽略未声明的扩展字段（extra="allow" + 路由按需取用），保证向后兼容；
- 响应体字段以本文件 + ``frontend/src/types/api.ts`` 为唯一前端契约。
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ria.contracts import to_plain


class Schema(BaseModel):
    """API Schema 基类：允许扩展字段，字段名按 Python 习惯书写。"""

    model_config = ConfigDict(extra="allow", populate_by_name=True)


# ---------------------------------------------------------------------------
# 序列化辅助
# ---------------------------------------------------------------------------


def api_plain(value: Any) -> Any:
    """把契约对象 / 容器转换为纯 JSON 结构。"""
    if isinstance(value, Schema):
        return value.model_dump(mode="json")
    return to_plain(value)


# ---------------------------------------------------------------------------
# 统一错误体
# ---------------------------------------------------------------------------


class ErrorDetail(Schema):
    code: str
    message: str
    hint: Optional[str] = None
    field: Optional[str] = None


class ErrorResponse(Schema):
    error: ErrorDetail


# ---------------------------------------------------------------------------
# A. 系统与元数据
# ---------------------------------------------------------------------------


class HealthResponse(Schema):
    status: str = "ok"
    version: str = "0.2.0"
    provider_mode: str = "mock"
    llm_mode: str = "rule"


class BadgesMeta(Schema):
    mock: str = "示例数据（mock，非实时）"
    live: str = "实时 MCP 数据"
    mock_mode: str = "示例数据（mock，离线）"
    mcp_mode: str = "实时 MCP（需凭证）"
    index_note: str = ""
    disclaimer: str = ""


class ParamFieldMeta(Schema):
    label: str = ""
    group: str = ""
    type: str = "number"  # number / int / text / list / select / boolean / object
    unit: str = ""
    step: Optional[float] = None
    min: Optional[float] = None
    max: Optional[float] = None
    options: list[dict[str, Any]] = Field(default_factory=list)
    help: str = ""


class StoreTypeOption(Schema):
    value: str
    label: str


class TemplateSummaryMeta(Schema):
    key: str
    label: str
    description: str = ""
    store_type: str = ""
    summary_rows: list[list[str]] = Field(default_factory=list)


class MetaResponse(Schema):
    default_provider_mode: str = "mock"
    default_month: str = "202609"
    llm_mode_text: str = "规则抽取模式"
    demo_sentence: str = ""
    badges: BadgesMeta = Field(default_factory=BadgesMeta)
    cost_param_groups: dict[str, list[str]] = Field(default_factory=dict)
    param_field_meta: dict[str, ParamFieldMeta] = Field(default_factory=dict)
    store_type_options: list[StoreTypeOption] = Field(default_factory=list)
    depreciable_key_labels: dict[str, str] = Field(default_factory=dict)
    templates: list[TemplateSummaryMeta] = Field(default_factory=list)
    field_audit_rules: dict[str, Any] = Field(default_factory=dict)
    contract_defaults: dict[str, Any] = Field(default_factory=dict)
    contract_rules: dict[str, Any] = Field(default_factory=dict)
    channel_defaults_sample: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# B. 对话开户
# ---------------------------------------------------------------------------


class SessionCreateRequest(Schema):
    profile_hint: Optional[dict[str, Any]] = None


class SessionSnapshot(Schema):
    session_id: str
    llm_mode_text: str = "规则抽取模式"
    llm_mode: str = "rule"
    messages: list[dict[str, Any]] = Field(default_factory=list)
    slots: list[dict[str, Any]] = Field(default_factory=list)
    pending_fields: list[str] = Field(default_factory=list)
    next_question: Optional[dict[str, Any]] = None
    key_progress: dict[str, int] = Field(default_factory=lambda: {"confirmed": 0, "total": 10})
    can_generate: bool = False
    last_turn_note: str = ""
    profile: Optional[dict[str, Any]] = None


class SessionMessageRequest(Schema):
    text: str


class SessionMessageResponse(Schema):
    session: SessionSnapshot
    turn: dict[str, Any]


class SlotConfirmRequest(Schema):
    new_value: Any = None


class EmptyRequest(Schema):
    pass


class GeneratedPlanPayload(Schema):
    plan_name: str = "未命名开店方案"
    profile: dict[str, Any]
    params: dict[str, Any]
    assumptions: list[dict[str, Any]] = Field(default_factory=list)
    sites: list[dict[str, Any]] = Field(default_factory=list)
    confirmations: list[dict[str, Any]] = Field(default_factory=list)
    pending_fields: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# C. 点位与位置数据
# ---------------------------------------------------------------------------


class LocationResolveRequest(Schema):
    query: str = ""
    city: Optional[str] = None
    store_type: Optional[str] = None
    type_keyword: Optional[str] = None
    mode: Optional[str] = None


class LocationSnapshotRequest(Schema):
    site: dict[str, Any]
    month: Optional[str] = None
    mode: Optional[str] = None
    field_audit: Optional[dict[str, Any]] = None


class FieldAuditPreviewRequest(Schema):
    raw_audit: dict[str, Any]
    profile: Optional[dict[str, Any]] = None
    snapshot: Optional[dict[str, Any]] = None
    store_type: Optional[str] = None
    params: Optional[dict[str, Any]] = None


# ---------------------------------------------------------------------------
# D. 测算 / 场景模板 / 批量筛选
# ---------------------------------------------------------------------------


class ApplyTemplateRequest(Schema):
    template_key: str
    profile: dict[str, Any] = Field(default_factory=dict)
    base_params: Optional[dict[str, Any]] = None


class ChannelDefaultsRequest(Schema):
    profile: dict[str, Any] = Field(default_factory=dict)
    store_type: Optional[str] = None


class EvaluateRequest(Schema):
    profile: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, Any]
    snapshot: Optional[dict[str, Any]] = None
    reference_store: Optional[dict[str, Any]] = None
    use_peer: bool = False
    field_audit: Optional[dict[str, Any]] = None
    franchise_claim: Optional[dict[str, Any]] = None
    channel_model: Optional[dict[str, Any]] = None
    seasonality: Optional[dict[str, Any]] = None
    lease_contract: Optional[dict[str, Any]] = None
    franchise_contract: Optional[dict[str, Any]] = None
    defaults_confirmed: bool = False
    pending_fields: list[str] = Field(default_factory=list)
    include_monte_carlo: bool = True
    include_cashflow: bool = True
    include_lifecycle: bool = True


class ScreenRequest(Schema):
    sites: list[dict[str, Any]] = Field(default_factory=list)
    profile: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, Any]
    month: Optional[str] = None
    mode: Optional[str] = None
    snapshot_cache: dict[str, dict[str, Any]] = Field(default_factory=dict)
    reference_store: Optional[dict[str, Any]] = None
    field_audit: Optional[dict[str, Any]] = None


# ---------------------------------------------------------------------------
# E. 方案版本库 / 对比 / 投后实绩
# ---------------------------------------------------------------------------


class SaveVersionRequest(Schema):
    plan_id: Optional[str] = None
    plan_name: str = ""
    label: str = ""
    confirmed: bool = False
    profile: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    site: Optional[dict[str, Any]] = None
    candidate_sites: list[dict[str, Any]] = Field(default_factory=list)
    snapshot: Optional[dict[str, Any]] = None
    revenue: Optional[dict[str, Any]] = None
    calc: Optional[dict[str, Any]] = None
    assumptions: list[dict[str, Any]] = Field(default_factory=list)
    confirmations: list[dict[str, Any]] = Field(default_factory=list)
    pending_fields: list[str] = Field(default_factory=list)
    site_ranking: Optional[dict[str, Any]] = None
    actuals_review: Optional[dict[str, Any]] = None


class CompareVersionsRequest(Schema):
    version_ids: list[str] = Field(default_factory=list)


class RollbackRequest(Schema):
    label: Optional[str] = None


class RecordActualRequest(Schema):
    month: str
    operating_days: float = 30.0
    actual_daily_customers: float
    actual_aov: float
    actual_monthly_revenue: float
    actual_monthly_total_cost: float
    actual_monthly_net_profit: float
    actual_fixed_cost: Optional[float] = None
    actual_material_cost: Optional[float] = None
    actual_delivery_share: Optional[float] = None
    notes: str = ""
    replace: bool = False


# ---------------------------------------------------------------------------
# F. 报告
# ---------------------------------------------------------------------------


class ReportBuildRequest(Schema):
    version_id: Optional[str] = None
    current_payload: Optional[dict[str, Any]] = None
    include_compare: bool = False
    comparison: Optional[dict[str, Any]] = None
    site_ranking: Optional[dict[str, Any]] = None
    confirmed_empirical: bool = False


class ReportDownloadRequest(Schema):
    version_id: Optional[str] = None
    current_payload: Optional[dict[str, Any]] = None
    include_compare: bool = False
    comparison: Optional[dict[str, Any]] = None
    site_ranking: Optional[dict[str, Any]] = None
    confirmed_empirical: bool = False
    filename: Optional[str] = None
    markdown: Optional[str] = None


__all__ = [name for name in globals() if name.endswith("Request") or name.endswith("Response")] + [
    "Schema",
    "api_plain",
    "ErrorDetail",
    "BadgesMeta",
    "ParamFieldMeta",
    "StoreTypeOption",
    "TemplateSummaryMeta",
    "SessionSnapshot",
    "GeneratedPlanPayload",
]
