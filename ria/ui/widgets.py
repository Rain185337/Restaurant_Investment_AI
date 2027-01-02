"""Streamlit 会话状态、控件默认值与通用回调辅助。

约定：
- 所有业务状态用 ``ria_*`` 前缀存 ``st.session_state``；
- 需要由按钮改写的控件 key 统一通过 ``on_click`` 回调在脚本执行前更新，
  避免「控件实例化后修改 session_state」的 Streamlit 限制；
- 不在此处写任何财务公式或网络访问。
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

import streamlit as st

from ria.agent.fields import format_value
from ria.contracts import COST_PARAM_GROUPS, CostParams
from ria.ui import flows

#: 可从界面编辑的 CostParams 字段（按 COST_PARAM_GROUPS 分组；扩展字段不做表单编辑）。
PARAM_FIELDS: list[str] = [
    field
    for group, fields in COST_PARAM_GROUPS.items()
    if group != "扩展"
    for field in fields
    if field != "extras"
]

TEXT_PARAM_FIELDS: frozenset[str] = frozenset({"brand_name"})
INT_PARAM_FIELDS: frozenset[str] = frozenset(
    {"employees", "deposit_months", "ramp_months", "depreciation_months"}
)
RATIO_PARAM_FIELDS: frozenset[str] = frozenset(
    {
        "material_cost_ratio",
        "tax_rate",
        "platform_commission_rate",
        "franchise_royalty_rate",
        "ramp_start_ratio",
    }
)
DELTA_PARAM_FIELDS: frozenset[str] = frozenset(
    {"optimistic_material_delta", "pessimistic_material_delta"}
)
MULTIPLIER_PARAM_FIELDS: frozenset[str] = frozenset(
    {"optimistic_traffic_multiplier", "pessimistic_traffic_multiplier"}
)

STORE_TYPE_OPTIONS: list[str] = ["未指定", "商场店", "社区店", "街边店"]
STORE_TYPE_OPTION_TO_CODE: dict[str, str] = {
    "未指定": "",
    "商场店": "mall",
    "社区店": "community",
    "街边店": "street",
}
STORE_TYPE_CODE_TO_OPTION: dict[str, str] = {
    code: option for option, code in STORE_TYPE_OPTION_TO_CODE.items()
}

#: 可折旧资产项下拉（与一次性投入明细 key 对应）。
DEPRECIABLE_KEY_OPTIONS: list[str] = [
    "decoration_cost",
    "equipment_cost",
    "software_system_cost",
    "other_initial_cost",
    "initial_material_cost",
]
DEPRECIABLE_KEY_LABELS: dict[str, str] = {
    "decoration_cost": "装修工程",
    "equipment_cost": "设备购置",
    "software_system_cost": "软件系统",
    "other_initial_cost": "其他一次性",
    "initial_material_cost": "首批物料",
}


# ---------------------------------------------------------------------------
# 会话状态初始化
# ---------------------------------------------------------------------------


def init_session_state() -> None:
    """首次运行时初始化全部界面状态键（幂等）。"""
    ss = st.session_state
    if ss.get("ria_initialized"):
        return
    ss["ria_initialized"] = True
    ss["ria_state"] = flows.create_conversation_state()
    ss["ria_messages"] = []
    ss["ria_last_turn"] = None
    ss["ria_generated"] = False
    ss["ria_profile"] = None
    ss["ria_params"] = None
    ss["ria_assumptions"] = []
    ss["ria_sites_confirmed"] = []
    ss["ria_confirmations"] = []
    ss["ria_pending_fields"] = []
    ss["ria_plan_id"] = None
    ss["ria_plan_name"] = ""
    ss["ria_template_label"] = ""
    ss["ria_template_detail"] = None
    ss["ria_template_assumptions"] = []
    ss["ria_saved_sites"] = []
    ss["ria_candidates"] = []
    ss["ria_site"] = None
    ss["ria_snapshot"] = None
    ss["ria_snapshot_month"] = ""
    ss["ria_loc_error"] = ""
    ss["ria_loc_last_action"] = None
    ss["ria_revenue"] = None
    ss["ria_calc"] = None
    ss["ria_profile_rules"] = None
    ss["ria_report"] = None
    ss["ria_report_source_label"] = ""
    ss["ria_report_calibration"] = ""
    ss["ria_report_defaults_used"] = None
    ss["ria_download_filename"] = ""
    ss["ria_download_markdown"] = ""
    ss["ria_compare_result"] = None
    ss["ria_site_ranking"] = None
    ss["ria_screen_candidates"] = None
    ss["ria_lifecycle"] = None
    ss["ria_snapshot_cache"] = {}
    ss["ria_actuals_review_cache"] = None
    ss["ria_last_version_id"] = None
    ss["ria_hist_plan_id"] = None
    ss["ria_flashes"] = []
    # 默认控件值（在控件实例化前写入 session_state 是安全的）
    ss["loc_month"] = flows.default_month()
    ss["loc_mode_select"] = flows.mode_to_label(flows.default_provider_mode())
    ss["loc_query"] = ""
    ss["loc_city"] = ""
    ss["loc_type"] = "不限"
    ss["calc_defaults_confirmed"] = False


# ---------------------------------------------------------------------------
# 提示消息（flash）
# ---------------------------------------------------------------------------


def push_flash(kind: str, text: str) -> None:
    """追加一条一次性提示（kind: info / success / warning / error）。"""
    flashes = st.session_state.setdefault("ria_flashes", [])
    flashes.append({"kind": kind, "text": str(text)})


def render_flashes() -> None:
    """渲染并清空一次性提示。"""
    flashes = st.session_state.pop("ria_flashes", []) or []
    for item in flashes:
        kind = item.get("kind", "info")
        text = item.get("text", "")
        if kind == "error":
            st.error(text)
        elif kind == "warning":
            st.warning(text)
        elif kind == "success":
            st.success(text)
        else:
            st.info(text)


def goto_view(view_name: str) -> None:
    """切换侧边导航视图（作为按钮回调使用）。"""
    st.session_state["nav_view"] = view_name


# ---------------------------------------------------------------------------
# 控件默认值辅助（避免 value 与 session_state 冲突）
# ---------------------------------------------------------------------------


def text_input(label: str, key: str, default: str = "", **kwargs: Any) -> str:
    if key not in st.session_state:
        st.session_state[key] = default
    return st.text_input(label, key=key, **kwargs)


def number_input(label: str, key: str, default: Any = 0.0, **kwargs: Any) -> Any:
    if key not in st.session_state and default is not None:
        st.session_state[key] = default
    return st.number_input(label, key=key, **kwargs)


def selectbox(
    label: str, key: str, options: Sequence[Any], default: Any = None, **kwargs: Any
) -> Any:
    opts = list(options)
    if key not in st.session_state or st.session_state.get(key) not in opts:
        if opts:
            st.session_state[key] = default if default in opts else opts[0]
    return st.selectbox(label, opts, key=key, **kwargs)


def multiselect(
    label: str, key: str, options: Sequence[Any], default: Optional[Sequence[Any]] = None, **kwargs: Any
) -> list[Any]:
    opts = list(options)
    if key not in st.session_state:
        st.session_state[key] = list(default or [])
    return st.multiselect(label, opts, key=key, **kwargs)


def checkbox(label: str, key: str, default: bool = False, **kwargs: Any) -> bool:
    if key not in st.session_state:
        st.session_state[key] = bool(default)
    return st.checkbox(label, key=key, **kwargs)


def radio(
    label: str, key: str, options: Sequence[Any], default: Any = None, **kwargs: Any
) -> Any:
    opts = list(options)
    if key not in st.session_state or st.session_state.get(key) not in opts:
        if opts:
            st.session_state[key] = default if default in opts else opts[0]
    return st.radio(label, opts, key=key, **kwargs)


# ---------------------------------------------------------------------------
# 参数表单状态同步
# ---------------------------------------------------------------------------


def widget_value_for_param(field: str, value: Any) -> Any:
    """把 CostParams 字段值转成控件值（店型用中文选项、爬坡序列用逗号文本）。"""
    if field == "store_type":
        return STORE_TYPE_CODE_TO_OPTION.get(str(value or ""), "未指定")
    if field == "brand_name":
        return str(value or "")
    if field == "ramp_curve":
        return ", ".join(f"{float(x):g}" for x in (value or []))
    if field == "depreciable_asset_keys":
        return [str(k) for k in (value or [])]
    if field == "budget":
        return float(value) if value is not None else 0.0
    if field in INT_PARAM_FIELDS:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def init_param_widgets(params: CostParams, *, overwrite: bool = True) -> None:
    """把 CostParams 写入 ``param_*`` 控件状态（对话生成方案 / 模板套用 / 快速体验时调用）。"""
    for field in PARAM_FIELDS:
        key = f"param_{field}"
        if not overwrite and key in st.session_state:
            continue
        st.session_state[key] = widget_value_for_param(field, getattr(params, field, None))


def parse_ramp_curve(raw: Any) -> list[float]:
    """解析爬坡系数文本（逗号/空格分隔）为浮点列表；非法项忽略。"""
    if isinstance(raw, (list, tuple)):
        tokens = [str(x) for x in raw]
    else:
        text = str(raw or "").replace("，", ",").replace(" ", ",")
        tokens = [t for t in text.split(",") if t.strip()]
    out: list[float] = []
    for token in tokens:
        try:
            out.append(float(token))
        except (TypeError, ValueError):
            continue
    return out


def collect_params_from_widgets(base_params: CostParams) -> CostParams:
    """从 ``param_*`` 控件收集并构造 CostParams（不覆盖未展示的 extras）。"""
    data = base_params.to_dict()
    for field in PARAM_FIELDS:
        key = f"param_{field}"
        if key not in st.session_state:
            continue
        raw = st.session_state.get(key)
        if field == "store_type":
            data[field] = STORE_TYPE_OPTION_TO_CODE.get(str(raw or "未指定"), "")
        elif field == "budget":
            try:
                budget_value = float(raw or 0.0)
            except (TypeError, ValueError):
                budget_value = 0.0
            data[field] = budget_value if budget_value > 0 else None
        elif field == "ramp_curve":
            data[field] = parse_ramp_curve(raw)
        elif field == "depreciable_asset_keys":
            data[field] = [str(k) for k in (raw or [])]
        elif field in INT_PARAM_FIELDS:
            try:
                data[field] = int(raw or 0)
            except (TypeError, ValueError):
                data[field] = 0
        elif field == "brand_name":
            data[field] = str(raw or "")
        else:
            try:
                data[field] = float(raw or 0.0)
            except (TypeError, ValueError):
                data[field] = 0.0
    return CostParams.from_dict(data)


def init_reference_widgets(profile: Any) -> None:
    """按 profile.reference_store 初始化参考店校准控件。"""
    ref = getattr(profile, "reference_store", None) if profile is not None else None
    st.session_state["calc_ref_customers"] = (
        float(ref.daily_customers) if ref is not None and ref.daily_customers else 0.0
    )
    st.session_state["calc_ref_index"] = (
        float(ref.traffic_index) if ref is not None and ref.traffic_index else 0.0
    )
    st.session_state["calc_ref_aov"] = (
        float(ref.average_order_value)
        if ref is not None and ref.average_order_value
        else 0.0
    )
    st.session_state["calc_use_ref"] = bool(
        ref is not None and ref.daily_customers and ref.traffic_index
    )


def ensure_reference_widgets(profile: Any) -> None:
    """仅在控件尚未初始化时写入参考店默认值。"""
    if "calc_ref_customers" in st.session_state:
        return
    init_reference_widgets(profile)


def profile_summary_rows(profile: Any) -> list[tuple[str, str]]:
    """用户画像摘要 → [(中文标签, 值)]（用于对话/测算/版本详情）。"""
    if profile is None:
        return []
    from ria.agent.fields import MONEY_FIELDS, slot_label
    from ria.ui.display import slot_value_text

    fields = [
        "city",
        "business_district",
        "category",
        "brand",
        "store_type",
        "area_sqm",
        "budget",
        "experience",
        "involvement",
        "risk_preference",
        "franchise_fee",
        "monthly_rent",
        "average_salary",
        "reference_store",
    ]
    rows: list[tuple[str, str]] = []
    for field in fields:
        value = getattr(profile, field, None)
        if value is None or value == "":
            continue
        text = (
            slot_value_text(field, value)
            if field in MONEY_FIELDS
            else format_value(field, value)
        )
        rows.append((slot_label(field), text))
    return rows


__all__ = [
    "PARAM_FIELDS",
    "TEXT_PARAM_FIELDS",
    "INT_PARAM_FIELDS",
    "RATIO_PARAM_FIELDS",
    "DELTA_PARAM_FIELDS",
    "MULTIPLIER_PARAM_FIELDS",
    "STORE_TYPE_OPTIONS",
    "STORE_TYPE_OPTION_TO_CODE",
    "STORE_TYPE_CODE_TO_OPTION",
    "DEPRECIABLE_KEY_OPTIONS",
    "DEPRECIABLE_KEY_LABELS",
    "init_session_state",
    "push_flash",
    "render_flashes",
    "goto_view",
    "text_input",
    "number_input",
    "selectbox",
    "multiselect",
    "checkbox",
    "radio",
    "widget_value_for_param",
    "init_param_widgets",
    "parse_ramp_curve",
    "collect_params_from_widgets",
    "init_reference_widgets",
    "ensure_reference_widgets",
    "profile_summary_rows",
]
