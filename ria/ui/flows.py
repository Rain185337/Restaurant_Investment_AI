"""界面流程辅助：只编排/调用 ``ria.*`` 服务层，不写财务公式、不直接访问 SQLite、不发网络请求。

各视图只负责渲染与收集控件值；可测试的业务编排（确认门禁、参数构建、位置查询、
营收/规则/测算、保存版本、对比）集中在这里，便于纯函数单测与 AppTest 复用。
"""
from __future__ import annotations

import copy
import os
from typing import Any, Mapping, Optional, Sequence

from ria.agent.dialogue import (
    confirm_fields,
    handle_message,
    new_state,
    reject_fields,
    suggest_defaults,
)
from ria.calc import (
    compute,
    make_legacy_params,
    param_warnings,
    revenue_inputs_order_value_is_valid,
    validate_params,
)
from ria.contracts import (
    STORE_TYPE_LABELS,
    Assumption,
    CalcResult,
    ComparisonResult,
    CostParams,
    PlanVersion,
    ProfileRuleOutcome,
    ReferenceStore,
    RevenueEstimate,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    UserProfile,
)
from ria.location import get_provider
from ria.plans.service import PlanService
from ria.report.builder import build_report
from ria.report.reverse_stress import (
    evaluate_franchise_claim,
    evaluate_reverse_stress,
    franchise_claim_from_params,
)
from ria.report.risks import classify_risk_tiers, evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import channels, estimate, estimate_batch, field_audit
from ria.revenue.benchmarks import CATEGORY_ALIASES
from ria.scenarios import build_plan_draft, get_template, list_templates

#: 5 个主视图（侧边导航顺序即演示顺序）。
VIEW_NAMES: tuple[str, ...] = (
    "对话开户",
    "点位与位置数据",
    "测算与方案对比",
    "报告",
    "版本历史",
)

#: 位置数据来源模式（界面下拉文案 ↔ Provider mode）。
MOCK_MODE_LABEL = "示例数据（mock，离线）"
MCP_MODE_LABEL = "实时 MCP（需凭证）"
MODE_LABELS: dict[str, str] = {"mock": MOCK_MODE_LABEL, "mcp": MCP_MODE_LABEL}

#: 对话示例原句（演示脚本与测试共用）。
DEMO_SENTENCE = (
    "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，"
    "第一次开店，我自己看店，不想冒太大风险"
)


# ---------------------------------------------------------------------------
# 环境 / 模式文案
# ---------------------------------------------------------------------------


def default_month() -> str:
    """默认统计月份（``RIA_DATA_MONTH``，缺省 202609）。"""
    return (os.getenv("RIA_DATA_MONTH") or "202609").strip()


def default_provider_mode() -> str:
    """默认位置数据来源模式（读 ``LOCATION_PROVIDER``，缺省 mock）。"""
    raw = (os.getenv("LOCATION_PROVIDER") or "mock").strip().lower()
    return "mcp" if raw in ("mcp", "real", "live") else "mock"


def mode_to_label(mode: str) -> str:
    return MODE_LABELS.get(str(mode or "mock"), MOCK_MODE_LABEL)


def label_to_mode(label: str) -> str:
    return "mcp" if str(label or "").strip() == MCP_MODE_LABEL else "mock"


def llm_mode_text(turn: Any = None, state: Any = None) -> str:
    """当前抽取模式中文文案：规则抽取模式 / LLM 增强模式。"""
    if turn is not None and bool(getattr(turn, "llm_used", False)):
        return "LLM 增强模式"
    mode = str(getattr(state, "llm_mode", "rule") or "rule").strip().lower()
    if mode in ("llm", "openai", "openai_compatible", "openai-compatible"):
        return "LLM 增强模式"
    return "规则抽取模式"


# ---------------------------------------------------------------------------
# 对话（T4 服务层）
# ---------------------------------------------------------------------------


def create_conversation_state() -> Any:
    return new_state()


def send_message(state: Any, text: str) -> tuple[Any, Any]:
    """发送一条消息并返回 (新状态, AgentTurn)。"""
    turn = handle_message(state, str(text))
    new_state_obj = turn.state or state
    return new_state_obj, turn


def confirm_slot(state: Any, field_id: str, *, new_value: Any = None) -> Any:
    """确认槽位；``new_value`` 不为 None 时为「编辑后确认」。"""
    if new_value is None:
        return confirm_fields(state, [field_id])
    return confirm_fields(state, [field_id], edits={field_id: new_value})


def reject_slot(state: Any, field_id: str) -> Any:
    return reject_fields(state, [field_id])


def suggest_slot_defaults(state: Any) -> Any:
    return suggest_defaults(state)


def build_params_from_confirmed(state: Any, base: Optional[CostParams] = None) -> CostParams:
    """按 ``state.confirmed_payload()`` 构建 CostParams（待确认值不会进入）。

    - 只读取 ``confirmed_payload()["cost_params"]``；
    - 未确认的店型 / 品牌 / 预算不使用示例基线冒充（置空 / None）；
    - ``daily_customers`` / ``average_order_value`` 默认置 ``0.0``：不把示例基线当成
      「用户输入锚点」，交 T3 品类基准 / 消费画像或参考店校准决定（R3）；
    - 其余成本数值使用 ``make_legacy_params()`` 作为示例默认值，并以
      ``extras["defaults_used"] = True`` 标记「成本参数初始为示例默认值，需按实际核实」。
    """
    payload = state.confirmed_payload()
    confirmed = dict(payload.get("cost_params") or {})
    base_params = base if isinstance(base, CostParams) else make_legacy_params()
    data = base_params.to_dict()
    for key, value in confirmed.items():
        if value is not None:
            data[key] = value
    if "store_type" not in confirmed:
        data["store_type"] = ""
    if "brand_name" not in confirmed:
        data["brand_name"] = ""
    if "budget" not in confirmed:
        data["budget"] = None
    data["daily_customers"] = 0.0
    data["average_order_value"] = 0.0
    extras = dict(data.get("extras") or {})
    extras["defaults_used"] = True
    data["extras"] = extras
    return CostParams.from_dict(data)


def _plan_name_from_profile(profile: UserProfile) -> str:
    parts = [
        part
        for part in (
            profile.city,
            profile.business_district,
            profile.category,
            STORE_TYPE_LABELS.get(profile.store_type or "", profile.store_type or ""),
        )
        if part
    ]
    return ("".join(str(p) for p in parts) + "开店方案") if parts else "未命名开店方案"


def generate_plan_payload(state: Any) -> dict[str, Any]:
    """生成方案所需的确认门禁载荷（只含已确认/用户已填写的值）。"""
    payload = state.confirmed_payload()
    profile = payload["profile"]
    params = build_params_from_confirmed(state)
    # 方案名也只由已确认画像生成（避免把待确认的店型等带进方案名）
    raw_name = _plan_name_from_profile(profile)
    return {
        "payload": payload,
        "profile": profile,
        "params": params,
        "assumptions": list(payload.get("assumptions") or []),
        "sites": list(payload.get("sites") or []),
        "confirmations": list(payload.get("confirmations") or []),
        "pending_fields": list(state.pending_confirmations()),
        "plan_name": raw_name,
    }


def quick_default_plan() -> dict[str, Any]:
    """快速体验用的示例方案（不依赖对话，参数为示例基线）。"""
    profile = UserProfile(
        budget=300000.0,
        city="成都",
        business_district="春熙路",
        category="奶茶",
        brand="示例奶茶品牌",
        store_type="mall",
        area_sqm=40.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="balanced",
    )
    params = make_legacy_params()
    params.daily_customers = 0.0
    params.average_order_value = 0.0
    params.extras = {**dict(params.extras or {}), "defaults_used": True}
    return {
        "profile": profile,
        "params": params,
        "assumptions": [],
        "sites": [],
        "confirmations": [],
        "pending_fields": [],
        "plan_name": "示例奶茶品牌·春熙路商场店开店方案",
    }


# ---------------------------------------------------------------------------
# 位置数据（T2 服务层）
# ---------------------------------------------------------------------------


def resolve_candidates(
    provider_mode: str,
    query: str = "",
    city: Optional[str] = None,
    type_keyword: str = "",
) -> list[SiteSpec]:
    """解析候选点位（走 ``get_provider(...).resolve_sites``）。"""
    provider = get_provider(provider_mode)
    text = (query or "").strip()
    if type_keyword and type_keyword != "不限":
        text = f"{text} {type_keyword}".strip()
    city_text = (city or "").strip() or None
    return list(provider.resolve_sites(text, city_text))


def load_sample_candidates() -> list[SiteSpec]:
    """内置示例候选点（固定走 mock，离线）。"""
    provider = get_provider("mock")
    return list(provider.resolve_sites("", None))


def fetch_location_snapshot(
    provider_mode: str, site: SiteSpec, month: str
) -> SiteSnapshot:
    """查询点位快照（走 ``get_provider(...).fetch_snapshot``）。"""
    provider = get_provider(provider_mode)
    return provider.fetch_snapshot(site, month)


# ---------------------------------------------------------------------------
# 场景模板 / 营收 / 规则 / 测算（T3 / T1 / T6 服务层）
# ---------------------------------------------------------------------------


def template_options() -> dict[str, str]:
    """场景模板下拉：{中文标签: store_type}（来自 ``list_templates()``）。"""
    options: dict[str, str] = {}
    for item in list_templates():
        label = str(item.get("label") or item.get("store_type") or "")
        store_type = str(item.get("store_type") or "")
        if label and store_type:
            options[label] = store_type
    return options


def template_descriptions() -> dict[str, str]:
    return {
        str(item.get("label") or item.get("store_type") or ""): str(item.get("description") or "")
        for item in list_templates()
    }


def apply_template_params(
    store_type: str, profile: Optional[UserProfile] = None
) -> tuple[CostParams, list[Assumption], dict[str, Any]]:
    """套用场景模板参数（可继续编辑）：返回 (params, assumptions, template)。"""
    draft = build_plan_draft(store_type, profile)
    template = get_template(store_type)
    params = draft.params if isinstance(draft.params, CostParams) else make_legacy_params()
    # 模板不提供日客流/客单价（交位置营收或用户手工填写），参数为示例默认值
    params.daily_customers = 0.0
    params.average_order_value = 0.0
    params.extras = {**dict(params.extras or {}), "defaults_used": True}
    return params, list(draft.assumptions), template


def make_reference_store(
    daily_customers: Any,
    traffic_index: Any,
    average_order_value: Any = None,
    store_name: str = "界面输入参考店",
) -> Optional[ReferenceStore]:
    """由界面输入构建参考店校准对象（缺日客流或指数时返回 None）。"""
    try:
        dc = float(daily_customers or 0.0)
        idx = float(traffic_index or 0.0)
        aov = float(average_order_value or 0.0)
    except (TypeError, ValueError):
        return None
    if dc <= 0 or idx <= 0:
        return None
    return ReferenceStore(
        daily_customers=dc,
        traffic_index=idx,
        average_order_value=aov if aov > 0 else None,
        store_name=store_name,
        source=SourceRef.user("参考店校准参数（用户输入）"),
        note="来自界面「参考店校准」输入；指数须与候选点同口径/同尺度",
    )


def estimate_revenue(
    snapshot: SiteSnapshot,
    profile: UserProfile,
    params: CostParams,
    reference_store: Optional[ReferenceStore] = None,
) -> RevenueEstimate:
    return estimate(snapshot, profile, params, reference_store=reference_store)


def estimate_revenue_batch(
    snapshots: Sequence[SiteSnapshot],
    profile: UserProfile,
    params: CostParams,
    reference_store: Optional[ReferenceStore] = None,
) -> list[RevenueEstimate]:
    """P0-1 多点位同口径相对校准（estimate_batch → peer_relative，半校准）。"""
    return estimate_batch(list(snapshots), profile, params, reference_store=reference_store)


def peer_batch_estimates(
    current_snapshot: SiteSnapshot,
    profile: UserProfile,
    params: CostParams,
    reference_store: Optional[ReferenceStore] = None,
    *,
    extra_snapshots: Optional[Sequence[SiteSnapshot]] = None,
) -> tuple[Optional[RevenueEstimate], list[tuple[SiteSnapshot, RevenueEstimate]]]:
    """多点位横向对比：把当前快照与其它对照快照（或示例数据下的 mock 候选点）一起做 estimate_batch。

    - 优先复用调用方传入的 ``extra_snapshots``（不额外消耗 MCP 积分）；
    - 当当前快照为示例数据（``is_mock=True``）或默认 mock 模式且对照不足时，自动补充 mock 示例候选点；
    - 返回 (当前点位估算, [(快照, 估算), ...])；失败由调用方兜底回退到单点 ``estimate_revenue``。
    """
    snapshots: list[SiteSnapshot] = [current_snapshot]
    seen_ids: set[str] = {current_snapshot.site.id}
    for snap in extra_snapshots or []:
        if isinstance(snap, SiteSnapshot) and snap.site.id not in seen_ids:
            snapshots.append(snap)
            seen_ids.add(snap.site.id)
    if len(snapshots) < 2 and (bool(current_snapshot.is_mock) or default_provider_mode() == "mock"):
        provider = get_provider("mock")
        month = current_snapshot.month or current_snapshot.site.month or default_month()
        try:
            candidates = provider.resolve_sites("", city=None)
        except Exception:
            candidates = []
        for site in candidates:
            if site.id in seen_ids:
                continue
            try:
                other = provider.fetch_snapshot(site, month)
            except Exception:
                continue
            snapshots.append(other)
            seen_ids.add(site.id)
    ests = estimate_batch(snapshots, profile, params, reference_store=reference_store)
    pairs = list(zip(snapshots, ests))
    current_est = next(
        (est for snap, est in pairs if snap.site.id == current_snapshot.site.id), None
    )
    return current_est, pairs


def franchise_claim_from_inputs(
    daily_customers: Any,
    monthly_revenue: Any,
    payback_months: Any,
    source_note: str = "",
) -> Optional[dict[str, Any]]:
    """把界面输入的招商宣称口径组装为 ``franchise_claim`` 字典（全空返回 None）。"""
    claim: dict[str, Any] = {}
    for key, raw in (
        ("daily_customers", daily_customers),
        ("monthly_revenue", monthly_revenue),
        ("payback_months", payback_months),
    ):
        try:
            num = float(raw or 0.0)
        except (TypeError, ValueError):
            num = 0.0
        if num > 0:
            claim[key] = num
    if not claim:
        return None
    if source_note:
        claim["source_note"] = str(source_note)
    return claim


def apply_franchise_claim(
    params: CostParams, claim: Optional[Mapping[str, Any]]
) -> CostParams:
    """返回带/不带 ``franchise_claim`` 的 CostParams 副本（不修改入参）。"""
    new_params = copy.deepcopy(params)
    extras = dict(new_params.extras or {})
    if claim:
        extras["franchise_claim"] = dict(claim)
    else:
        extras.pop("franchise_claim", None)
    new_params.extras = extras
    return new_params


# ---------------------------------------------------------------------------
# P1 辅助：双渠道 / 季节性 / 实地踩点 / 蒙特卡洛 / 现金流时间轴
# ---------------------------------------------------------------------------


def _category_key(profile: Any) -> str:
    raw = getattr(profile, "category", None) or ""
    return channels.resolve_category_key(raw)


def channel_defaults_for(profile: Any, store_type: Optional[str] = None) -> dict[str, Any]:
    """品类渠道/产能默认参考（用于界面预填；不修改任何参数）。"""
    key = _category_key(profile)
    cfg = channels.resolve_category_p1_config(key)
    st = store_type or getattr(profile, "store_type", None) or ""
    share, share_source = channels.resolve_delivery_share(cfg["channel_defaults"], st)
    channel = cfg["channel_defaults"]
    cap = cfg["capacity"]
    return {
        "category_key": key,
        "default_delivery_share": float(share),
        "delivery_share_source": share_source,
        "delivery_aov_multiplier": float(channel.get("delivery_aov_multiplier") or 1.0),
        "delivery_commission_rate_default": float(
            channel.get("delivery_commission_rate_default") or 0.0
        ),
        "packaging_cost_per_order": float(channel.get("packaging_cost_per_order") or 0.0),
        "max_orders_per_sqm_day": float(cap.get("max_orders_per_sqm_day") or 0.0),
        "max_orders_per_employee_day": float(cap.get("max_orders_per_employee_day") or 0.0),
    }


def channel_model_from_inputs(
    profile: Any,
    store_type: Optional[str],
    *,
    enabled: bool,
    delivery_share_pct: Any,
    delivery_aov_multiplier: Any,
    delivery_commission_rate_pct: Any,
    packaging_cost_per_order: Any,
    cap_at_capacity: bool = False,
) -> Optional[dict[str, Any]]:
    """把界面输入组装为 ``params.extras["channel_model"]``；未开启且不封顶时返回 None。"""
    if not enabled and not cap_at_capacity:
        return None

    def _num(value: Any, default: float) -> float:
        try:
            num = float(value)
        except (TypeError, ValueError):
            return default
        if num != num:  # NaN
            return default
        return num

    model: dict[str, Any] = {"enabled": bool(enabled), "cap_at_capacity": bool(cap_at_capacity)}
    defaults = channel_defaults_for(profile, store_type)
    if enabled:
        share_pct = max(0.0, min(100.0, _num(delivery_share_pct, defaults["default_delivery_share"] * 100)))
        comm_pct = max(
            0.0,
            min(100.0, _num(delivery_commission_rate_pct, defaults["delivery_commission_rate_default"] * 100)),
        )
        model.update(
            {
                "delivery_share": round(share_pct / 100.0, 6),
                "delivery_aov_multiplier": max(0.1, _num(delivery_aov_multiplier, defaults["delivery_aov_multiplier"])),
                "delivery_commission_rate": round(comm_pct / 100.0, 6),
                "packaging_cost_per_order": max(0.0, _num(packaging_cost_per_order, defaults["packaging_cost_per_order"])),
            }
        )
    return model


def apply_channel_model(params: CostParams, model: Optional[Mapping[str, Any]]) -> CostParams:
    """返回带/不带 ``channel_model`` 的 CostParams 副本（不修改入参）。"""
    new_params = copy.deepcopy(params)
    extras = dict(new_params.extras or {})
    if model:
        extras["channel_model"] = dict(model)
    else:
        extras.pop("channel_model", None)
    new_params.extras = extras
    return new_params


def sync_channel_model(params: CostParams, est: Optional[RevenueEstimate]) -> CostParams:
    """把 estimate 解析出的双渠道参数（外卖占比/客单价系数/骑行修正/佣金/包材）同步到 params.extras。

    计算引擎按同一口径联动平台佣金（仅外卖营收）与包材（外卖单量 × 单均包材）；未启用时原样返回副本。
    """
    new_params = copy.deepcopy(params)
    extras = dict(new_params.extras or {})
    info = None
    if est is not None and isinstance(getattr(est, "extra", None), Mapping):
        info = est.extra.get("channels")
    if isinstance(info, Mapping) and info.get("enabled"):
        existing = extras.get("channel_model") if isinstance(extras.get("channel_model"), Mapping) else {}
        merged = dict(existing)
        merged.update(channels.channel_calc_payload(info))
        merged["enabled"] = True
        extras["channel_model"] = merged
    new_params.extras = extras
    return new_params


def seasonality_from_inputs(enabled: bool, opening_month: Any) -> Optional[dict[str, Any]]:
    """把界面输入组装为 ``params.extras["seasonality"]``（未开启返回 None）。"""
    if not enabled:
        return None
    try:
        month = int(opening_month)
    except (TypeError, ValueError):
        month = 1
    month = max(1, min(12, month))
    return {"enabled": True, "opening_month": month}


def apply_seasonality(params: CostParams, season_cfg: Optional[Mapping[str, Any]]) -> CostParams:
    """返回带/不带 ``seasonality`` 的 CostParams 副本（不修改入参）。"""
    new_params = copy.deepcopy(params)
    extras = dict(new_params.extras or {})
    if season_cfg:
        extras["seasonality"] = dict(season_cfg)
    else:
        extras.pop("seasonality", None)
    new_params.extras = extras
    return new_params


def field_audit_rules() -> dict[str, Any]:
    """实地踩点规则配置（供界面渲染标签/权重/提示）。"""
    return field_audit.load_field_audit_rules_config()


def build_field_audit_raw(
    property_checks: Optional[Mapping[str, Any]] = None,
    micro_exposure: Optional[Mapping[str, Any]] = None,
    *,
    mode: Optional[str] = None,
    daily_effective_footfall: Any = 0.0,
    competitor_daily_orders: Any = 0.0,
    relative_factor_level: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """把界面实地踩点表单组装为原始 ``field_audit`` 字典（全空返回 None）。"""
    raw: dict[str, Any] = {}
    if isinstance(property_checks, Mapping):
        cleaned = {
            str(k): str(v)
            for k, v in property_checks.items()
            if str(v) not in ("", "unknown", "未知", "未核实")
        }
        if cleaned:
            raw["property_checks"] = cleaned
    if isinstance(micro_exposure, Mapping):
        scores: dict[str, float] = {}
        for key, value in micro_exposure.items():
            try:
                num = float(value)
            except (TypeError, ValueError):
                continue
            if num >= 1.0:
                scores[str(key)] = num
        if scores:
            raw["micro_exposure"] = scores
    if mode in ("footfall_funnel", "competitor_ticket"):
        raw["mode"] = mode
    try:
        footfall = float(daily_effective_footfall or 0.0)
    except (TypeError, ValueError):
        footfall = 0.0
    if footfall > 0:
        raw["daily_effective_footfall"] = footfall
    try:
        peer_orders = float(competitor_daily_orders or 0.0)
    except (TypeError, ValueError):
        peer_orders = 0.0
    if peer_orders > 0:
        raw["competitor_daily_orders"] = peer_orders
        if relative_factor_level in ("low", "base", "high"):
            raw["relative_factor"] = relative_factor_level
    return raw or None


def apply_field_audit_to_snapshot(
    snapshot: Optional[SiteSnapshot], raw: Optional[Mapping[str, Any]]
) -> Optional[SiteSnapshot]:
    """返回带/不带 ``snapshot.extra["field_audit"]`` 的快照副本（不修改入参）。"""
    if snapshot is None:
        return snapshot
    new_snapshot = copy.deepcopy(snapshot)
    extra = dict(getattr(new_snapshot, "extra", None) or {})
    if raw:
        extra["field_audit"] = copy.deepcopy(dict(raw))
    else:
        extra.pop("field_audit", None)
    try:
        new_snapshot.extra = extra
    except Exception:
        pass
    return new_snapshot


def apply_field_audit_to_params(params: CostParams, raw: Optional[Mapping[str, Any]]) -> CostParams:
    """返回带/不带 ``params.extras["field_audit"]`` 的参数副本（不修改入参）。"""
    new_params = copy.deepcopy(params)
    extras = dict(new_params.extras or {})
    if raw:
        extras["field_audit"] = copy.deepcopy(dict(raw))
    else:
        extras.pop("field_audit", None)
    new_params.extras = extras
    return new_params


def field_audit_preview(
    raw: Optional[Mapping[str, Any]],
    profile: Any,
    snapshot: Optional[SiteSnapshot] = None,
    *,
    store_type: Optional[str] = None,
    params: Optional[CostParams] = None,
) -> Optional[dict[str, Any]]:
    """实地踩点回填的诊断预览（物业/曝光/区间，供界面展示；不改变测算状态）。"""
    if not raw:
        return None
    key = _category_key(profile)
    st = store_type or getattr(profile, "store_type", None) or ""
    channel_override = None
    if isinstance(params, CostParams) and isinstance(params.extras, Mapping):
        channel_override = params.extras.get("channel_model")
    if channel_override is None and snapshot is not None and isinstance(snapshot.extra, Mapping):
        channel_override = snapshot.extra.get("channel_model")
    cfg = channels.normalize_channel_model_overrides(
        channel_override,
        store_type=st,
        category_key=key,
    )
    result = field_audit.evaluate_field_audit(
        raw, category_key=key, delivery_share=float(cfg.get("delivery_share") or 0.0)
    )
    return field_audit.to_extra(result)


def monte_carlo_for(
    profile: Any,
    params: CostParams,
    calc: CalcResult,
    est: Optional[RevenueEstimate] = None,
    *,
    n_trials: Optional[int] = None,
) -> dict[str, Any]:
    """测算页/报告共用的蒙特卡洛模拟（默认配置 2000 次、固定种子）。"""
    from ria.calc.montecarlo import run_monte_carlo

    category_key = None
    if est is not None and isinstance(getattr(est, "extra", None), Mapping):
        category_key = est.extra.get("category_key")
    if not category_key and getattr(profile, "category", None):
        category_key = _category_key(profile)
    return run_monte_carlo(
        calc, est, params, profile=profile, n_trials=n_trials, category_key=category_key
    )


def cashflow_timeline_for(
    params: CostParams,
    calc: CalcResult,
    est: Optional[RevenueEstimate] = None,
    *,
    profile: Any = None,
) -> dict[str, Any]:
    """测算页/报告共用的淡旺季 + 爬坡现金流时间轴（需 params.extras["seasonality"] 已启用）。"""
    from ria.calc.cashflow import simulate_cashflow_timeline

    category_key = None
    if est is not None and isinstance(getattr(est, "extra", None), Mapping):
        category_key = est.extra.get("category_key")
    if not category_key and getattr(profile, "category", None):
        category_key = _category_key(profile)
    return simulate_cashflow_timeline(calc, params, category_key=category_key)


def decision_support_for(
    profile: UserProfile,
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    snapshot: Optional[SiteSnapshot],
    params: CostParams,
    *,
    unconfirmed_fields: Optional[Sequence[str]] = None,
    monte_carlo: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """P0-4/P1 界面辅助：风险 → 三层门禁 / 逆向底线 / 招商宣称核验（全部复用 report 层确定性函数）。

    ``monte_carlo``：可选蒙特卡洛结果（界面默认传入，与报告口径一致）。
    """
    risks = evaluate_risks(
        profile,
        calc,
        revenue=revenue,
        snapshot=snapshot,
        params=params,
        unconfirmed_fields=list(unconfirmed_fields or []),
        monte_carlo=monte_carlo,
    )
    claim_raw = franchise_claim_from_params(params)
    claim_info = (
        evaluate_franchise_claim(claim_raw, calc, revenue, params)
        if claim_raw
        else {"provided": False}
    )
    return {
        "risks": risks,
        "decision_gate": classify_risk_tiers(risks),
        "reverse_stress": evaluate_reverse_stress(
            calc, params, profile=profile, revenue=revenue
        ),
        "franchise_claim": claim_info,
    }


def apply_rules(profile: UserProfile, params: CostParams) -> ProfileRuleOutcome:
    """计算用画像规则（不带 calc，避免循环依赖）。"""
    return apply_profile_rules(profile, params)


def apply_rules_with_calc(
    profile: UserProfile, params: CostParams, calc: CalcResult
) -> ProfileRuleOutcome:
    """展示/记录用画像规则（带 calc，含 ``budget_over`` 等预算规则，与报告一致）。"""
    return apply_profile_rules(profile, params, calc=calc)


def compute_with_rules(
    profile: UserProfile,
    params: CostParams,
    revenue: Optional[RevenueEstimate] = None,
) -> tuple[ProfileRuleOutcome, CalcResult]:
    """按画像规则调整参数后计算（返回规则记录与实际使用的计算结果）。"""
    outcome = apply_profile_rules(profile, params)
    revenue_inputs = revenue.to_financial_inputs() if revenue is not None else None
    calc = compute(
        outcome.params,
        profile,
        revenue_inputs=revenue_inputs,
        level="base",
    )
    return outcome, calc


def validate_cost_params(
    params: CostParams, revenue_inputs: Optional[Mapping[str, Any]] = None
) -> tuple[Optional[CostParams], Optional[str]]:
    """提交前校验；返回 (规范化参数, 中文错误消息)。

    已接入有效位置营收区间（客单价三档均 > 0）时，允许 ``params.average_order_value == 0``
    （T1 D3：客单价/日客流由 ``revenue_inputs`` 提供；模板或对话默认不再冒充用户锚点）。
    """
    try:
        allow_zero = bool(
            revenue_inputs is not None
            and revenue_inputs_order_value_is_valid(revenue_inputs)
        )
        return validate_params(params, allow_zero_order_value=allow_zero), None
    except RiaValidationError as exc:
        return None, str(exc)


def param_hints(params: CostParams) -> list[str]:
    """不阻断的业务提示（中文）。"""
    try:
        return list(param_warnings(params))
    except RiaValidationError:
        return []


# ---------------------------------------------------------------------------
# 方案库（T5 服务层）
# ---------------------------------------------------------------------------


def plan_service() -> PlanService:
    """按默认 ``RIA_DB_PATH``（测试用 tmp_path）构建方案库服务。"""
    return PlanService()


def list_all_versions(svc: PlanService) -> list[tuple[dict[str, Any], PlanVersion]]:
    """所有方案的已保存版本（按方案创建顺序 + version_no 升序）。"""
    out: list[tuple[dict[str, Any], PlanVersion]] = []
    for plan in svc.list_plans():
        plan_id = str(plan.get("plan_id") or "")
        if not plan_id:
            continue
        for version in svc.list_versions(plan_id):
            out.append((plan, version))
    return out


def version_option_label(plan_name: str, version: PlanVersion) -> str:
    """版本下拉文案（唯一可读）：方案名 · vN · 标签（状态）。"""
    from ria.ui.display import version_status_label

    label = version.label or version.display_name or "未命名版本"
    prefix = f"{plan_name} · " if plan_name else ""
    return f"{prefix}v{version.version_no} · {label}（{version_status_label(version.status)}）"


def save_version_from_state(
    svc: PlanService,
    *,
    plan_id: Optional[str] = None,
    plan_name: str = "",
    label: str = "",
    profile: Optional[UserProfile] = None,
    params: Optional[CostParams] = None,
    site: Optional[SiteSpec] = None,
    candidate_sites: Optional[Sequence[SiteSpec]] = None,
    snapshot: Optional[SiteSnapshot] = None,
    revenue: Optional[RevenueEstimate] = None,
    calc: Optional[CalcResult] = None,
    assumptions: Optional[Sequence[Assumption]] = None,
    confirmations: Optional[Sequence[Any]] = None,
    confirmed: bool = False,
    pending_fields: Optional[Sequence[str]] = None,
    notes: str = "",
) -> tuple[str, PlanVersion]:
    """把当前测算状态保存为新版本（必要时先创建方案）；返回 (plan_id, PlanVersion)。"""
    resolved_plan_id = plan_id
    if not resolved_plan_id:
        name = (plan_name or "").strip() or "未命名开店方案"
        resolved_plan_id = svc.create_plan(
            name,
            category=getattr(profile, "category", "") or "",
            brand=getattr(profile, "brand", "") or "",
            notes=notes or "由 Streamlit 界面创建",
        )
    extra = {
        "unconfirmed_fields": list(pending_fields or []),
        "source": "Streamlit 界面保存",
    }
    if params is not None and isinstance(getattr(params, "extras", None), Mapping):
        if "defaults_used" in params.extras:
            extra["defaults_used"] = bool(params.extras.get("defaults_used"))
    version = svc.save_version(
        resolved_plan_id,
        label=label,
        profile=profile,
        site=site,
        candidate_sites=list(candidate_sites or []),
        snapshot=snapshot,
        params=params,
        assumptions=list(assumptions or []),
        revenue=revenue,
        calc=calc,
        confirmed=confirmed,
        confirmations=list(confirmations or []),
        notes=notes,
        extra=extra,
    )
    return resolved_plan_id, version


def compare_versions(
    svc: PlanService, version_ids: Sequence[str]
) -> ComparisonResult:
    """对比 2–3 个版本（数量不符合时抛中文 ``RiaValidationError``）。"""
    ids = [str(v) for v in (version_ids or []) if str(v)]
    if len(ids) < 2 or len(ids) > 3:
        raise RiaValidationError(
            f"请选择 2–3 个版本进行对比（当前已选 {len(ids)} 个）"
        )
    return svc.compare(ids)


def confirm_version(svc: PlanService, version_id: str) -> PlanVersion:
    return svc.confirm_version(version_id)


def apply_version(svc: PlanService, version_id: str) -> PlanVersion:
    return svc.apply_version(version_id)


def rollback_version(
    svc: PlanService, plan_id: str, version_id: str, *, reason: str = "界面回退"
) -> PlanVersion:
    return svc.rollback(plan_id, version_id, reason=reason)


def parent_chain(svc: PlanService, version: PlanVersion) -> list[PlanVersion]:
    """版本父子链（从最早父版本到当前版本；防御环）。"""
    chain: list[PlanVersion] = []
    seen: set[str] = set()
    current: Optional[PlanVersion] = version
    while current is not None and current.version_id not in seen:
        seen.add(current.version_id)
        chain.append(current)
        if not current.parent_version_id:
            break
        parent = svc.get_version(current.parent_version_id)
        if parent is None:
            break
        current = parent
    chain.reverse()
    return chain


# ---------------------------------------------------------------------------
# 报告（T6 服务层）
# ---------------------------------------------------------------------------


def build_current_version(
    *,
    profile: Optional[UserProfile],
    params: Optional[CostParams],
    site: Optional[SiteSpec],
    candidate_sites: Optional[Sequence[SiteSpec]],
    snapshot: Optional[SiteSnapshot],
    revenue: Optional[RevenueEstimate],
    calc: Optional[CalcResult],
    assumptions: Optional[Sequence[Assumption]],
    confirmations: Optional[Sequence[Any]],
    pending_fields: Optional[Sequence[str]],
    plan_id: Optional[str] = None,
    label: str = "当前测算（未保存）",
) -> PlanVersion:
    """把当前界面测算状态组装成 PlanVersion（供 build_report 消费，不落库）。"""
    from ria.contracts import now_iso

    return PlanVersion(
        version_id="current-draft",
        plan_id=plan_id or "",
        version_no=0,
        label=label,
        status="draft",
        profile=profile or UserProfile(),
        site=site,
        candidate_sites=list(candidate_sites or []),
        snapshot=snapshot,
        params=params,
        assumptions=list(assumptions or []),
        revenue=revenue,
        calc=calc,
        confirmations=list(confirmations or []),
        created_at=now_iso(),
        notes="当前界面测算状态（未保存为版本）",
        extra={"unconfirmed_fields": list(pending_fields or []), "source": "Streamlit 当前测算"},
    )


def build_report_for_version(
    version: PlanVersion,
    *,
    comparisons: Optional[ComparisonResult] = None,
) -> Any:
    """调用 T6 ``build_report``：数字全部取自版本的 calc / revenue 快照。"""
    return build_report(
        version,
        version.calc,
        revenue=version.revenue,
        comparisons=comparisons,
    )


__all__ = [
    "VIEW_NAMES",
    "MOCK_MODE_LABEL",
    "MCP_MODE_LABEL",
    "MODE_LABELS",
    "DEMO_SENTENCE",
    "default_month",
    "default_provider_mode",
    "mode_to_label",
    "label_to_mode",
    "llm_mode_text",
    "create_conversation_state",
    "send_message",
    "confirm_slot",
    "reject_slot",
    "suggest_slot_defaults",
    "build_params_from_confirmed",
    "generate_plan_payload",
    "quick_default_plan",
    "resolve_candidates",
    "load_sample_candidates",
    "fetch_location_snapshot",
    "template_options",
    "template_descriptions",
    "apply_template_params",
    "make_reference_store",
    "estimate_revenue",
    "estimate_revenue_batch",
    "peer_batch_estimates",
    "franchise_claim_from_inputs",
    "apply_franchise_claim",
    "channel_defaults_for",
    "channel_model_from_inputs",
    "apply_channel_model",
    "sync_channel_model",
    "seasonality_from_inputs",
    "apply_seasonality",
    "field_audit_rules",
    "build_field_audit_raw",
    "apply_field_audit_to_snapshot",
    "apply_field_audit_to_params",
    "field_audit_preview",
    "monte_carlo_for",
    "cashflow_timeline_for",
    "decision_support_for",
    "apply_rules",
    "apply_rules_with_calc",
    "compute_with_rules",
    "validate_cost_params",
    "param_hints",
    "plan_service",
    "list_all_versions",
    "version_option_label",
    "save_version_from_state",
    "compare_versions",
    "confirm_version",
    "apply_version",
    "rollback_version",
    "parent_chain",
    "build_current_version",
    "build_report_for_version",
]
