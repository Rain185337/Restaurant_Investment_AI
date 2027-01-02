"""/api/v1/health 与 /api/v1/meta：健康检查 + 前端启动元数据（零硬编码来源）。

只读取 ``ria.ui.flows`` / ``ria.ui.display`` / ``ria.contracts`` 中的既有元数据与中文文案，
不在 API 层写任何财务公式、不访问 SQLite、不发网络请求。
"""
from __future__ import annotations

from typing import Any, Mapping

from fastapi import APIRouter

from ria.agent.fields import KEY_FIELD_ORDER, SLOT_ORDER, slot_label
from ria.api import deps
from ria.contracts import (
    COST_PARAM_GROUPS,
    COST_PARAM_LABELS,
    DAY_TYPE_LABELS,
    EXPERIENCE_LABELS,
    INVOLVEMENT_LABELS,
    REACH_MODE_LABELS,
    RISK_LABELS,
    SLOT_STATUS_LABELS,
    SOURCE_KIND_LABELS,
    STORE_TYPE_LABELS,
    STORE_TYPES,
)
from ria.ui import display, flows

router = APIRouter(tags=["meta"])

#: 可折旧资产项（与旧 Streamlit 表单 DEPRECIABLE_KEY_OPTIONS 同口径，供前端多选渲染）。
_DEPRECIABLE_KEY_LABELS: dict[str, str] = {
    "decoration_cost": "装修工程",
    "equipment_cost": "设备购置",
    "software_system_cost": "软件系统",
    "other_initial_cost": "其他一次性",
    "initial_material_cost": "首批物料",
}

#: 参数表单字段类型（未列出的字段一律为数值 ``number``）。
_PARAM_TYPES: dict[str, str] = {
    "brand_name": "text",
    "store_type": "select",
    "employees": "int",
    "deposit_months": "int",
    "ramp_months": "int",
    "depreciation_months": "int",
    "ramp_curve": "list",
    "depreciable_asset_keys": "select",
    "extras": "object",
}

#: 比例类字段（0~1）。
_RATIO_PARAM_FIELDS: frozenset[str] = frozenset(
    {
        "material_cost_ratio",
        "tax_rate",
        "platform_commission_rate",
        "franchise_royalty_rate",
        "ramp_start_ratio",
    }
)

#: 食材率变动类字段（-1~1）。
_DELTA_PARAM_FIELDS: frozenset[str] = frozenset(
    {"optimistic_material_delta", "pessimistic_material_delta"}
)

#: 客流系数类字段（≥0）。
_MULTIPLIER_PARAM_FIELDS: frozenset[str] = frozenset(
    {"optimistic_traffic_multiplier", "pessimistic_traffic_multiplier"}
)

#: 数值字段的步长 / 上下限 / 提示（与旧测算页表单口径一致）。
_PARAM_NUMERIC_SPECS: dict[str, dict[str, Any]] = {
    "budget": {"step": 1000.0, "min": 0.0, "help": "预算填 0 表示未设置预算。"},
    "operating_days_per_month": {"step": 1.0, "min": 0.0, "max": 31.0},
    "store_area": {"step": 1.0, "min": 0.0},
    "daily_customers": {
        "step": 1.0,
        "min": 0.0,
        "help": "接入位置营收区间后，以营收区间的中位为准。",
    },
    "average_order_value": {"step": 0.5, "min": 0.0},
}

#: 可识别为「纯单位」的括号内容（其余括号内容视为字段名的一部分，保留在 label 中）。
_UNIT_TOKENS: frozenset[str] = frozenset(
    {"元", "元/月", "元/㎡", "元/人", "人", "人/日", "㎡", "月", "天/月"}
)

#: 场景模板要点分区中文标签（顺序即展示顺序）。
_TEMPLATE_SECTION_LABELS: dict[str, str] = {
    "location_scope": "位置范围",
    "business_hours": "营业时段",
    "traffic_pattern": "客流规律",
    "competition": "竞争",
    "delivery": "外卖",
    "customer_profile": "客群",
}

_TEMPLATE_SUB_LABELS: dict[str, str] = {
    "label": "类型",
    "level": "等级",
    "open": "开门",
    "close": "关门",
    "peak_periods": "高峰时段",
    "note": "说明",
}

#: P1-3 实地踩点表单选项（与旧点位页下拉选项同口径）。
_FIELD_AUDIT_FORM: dict[str, Any] = {
    "property_status_options": [
        {"value": "unknown", "label": "未核实"},
        {"value": "pass", "label": "通过"},
        {"value": "fail_blocking", "label": "不可整改硬伤"},
        {"value": "fail_remediable", "label": "可整改"},
    ],
    "mode_options": [
        {"value": "auto", "label": "自动判断"},
        {"value": "footfall_funnel", "label": "过路客流漏斗法"},
        {"value": "competitor_ticket", "label": "竞品小票对标法"},
    ],
    "relative_factor_options": [
        {"value": "low", "label": "0.70（保守）"},
        {"value": "base", "label": "0.85（默认）"},
        {"value": "high", "label": "1.00（不折算）"},
    ],
}


def _llm_mode_text() -> str:
    return "规则抽取模式" if deps.get_llm_mode() == "rule" else "LLM 增强模式"


def _split_label_unit(raw_label: str) -> tuple[str, str]:
    """把「面积（㎡）」拆成 (label, unit)；括号内非计量单位时原样保留在 label 中。"""
    text = str(raw_label or "").strip()
    if text.endswith("）") and "（" in text:
        head, _, tail = text.rpartition("（")
        unit = tail[:-1].strip()
        if head.strip() and unit in _UNIT_TOKENS:
            return head.strip(), unit
    return text, ""


def _numeric_spec(field_id: str) -> dict[str, Any]:
    """数值字段的 (step, min, max, help)；按字段类别给出与旧表单一致的口径。"""
    if field_id in _RATIO_PARAM_FIELDS:
        spec: dict[str, Any] = {"step": 0.01, "min": 0.0, "max": 1.0}
    elif field_id in _DELTA_PARAM_FIELDS:
        spec = {"step": 0.01, "min": -1.0, "max": 1.0}
    elif field_id in _MULTIPLIER_PARAM_FIELDS:
        spec = {"step": 0.05, "min": 0.0, "max": None}
    else:
        spec = {"step": 100.0, "min": 0.0, "max": None}
    spec.update(_PARAM_NUMERIC_SPECS.get(field_id, {}))
    return spec


def _param_options(field_id: str) -> list[dict[str, str]]:
    if field_id == "store_type":
        return [
            {"value": code, "label": STORE_TYPE_LABELS.get(code, code)} for code in STORE_TYPES
        ]
    if field_id == "depreciable_asset_keys":
        return [{"value": key, "label": label} for key, label in _DEPRECIABLE_KEY_LABELS.items()]
    return []


def _param_field_meta() -> dict[str, dict[str, Any]]:
    group_of: dict[str, str] = {}
    for group, keys in COST_PARAM_GROUPS.items():
        for key in keys:
            group_of[key] = group
    out: dict[str, dict[str, Any]] = {}
    for key, raw_label in COST_PARAM_LABELS.items():
        label, unit = _split_label_unit(raw_label)
        field_type = _PARAM_TYPES.get(key, "number")
        if field_type == "number":
            spec = _numeric_spec(key)
        elif field_type == "int":
            spec = {"step": 1.0, "min": 0.0, "max": None}
        else:
            spec = {"step": None, "min": None, "max": None}
        out[key] = {
            "label": label,
            "group": group_of.get(key, ""),
            "type": field_type,
            "unit": unit,
            "step": spec.get("step"),
            "min": spec.get("min"),
            "max": spec.get("max"),
            "options": _param_options(key),
            "help": str(spec.get("help") or ""),
        }
    return out


def _template_summary_rows(template: Mapping[str, Any]) -> list[list[str]]:
    """模板要点 → ``[[要点, 内容], ...]``（与旧测算页模板要点表同口径）。"""
    rows: list[list[str]] = []
    description = template.get("description")
    if description:
        rows.append(["说明", str(description)])
    for key, label in _TEMPLATE_SECTION_LABELS.items():
        block = template.get(key)
        if isinstance(block, Mapping):
            parts: list[str] = []
            for sub_key, sub_label in _TEMPLATE_SUB_LABELS.items():
                value = block.get(sub_key)
                if value:
                    if isinstance(value, (list, tuple)):
                        value = "、".join(str(item) for item in value)
                    parts.append(f"{sub_label}：{value}")
            rows.append([label, "；".join(parts) or "—"])
        elif block:
            rows.append([label, str(block)])
    return rows


def _templates_meta() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in flows.list_templates():
        label = str(item.get("label") or item.get("store_type") or "")
        store_type = str(item.get("store_type") or "")
        out.append(
            {
                "key": store_type or label,
                "label": label,
                "description": str(item.get("description") or ""),
                "store_type": store_type,
                "summary_rows": _template_summary_rows(item),
            }
        )
    return out


@router.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "version": deps.get_app_version(),
        "provider_mode": deps.get_provider_mode(),
        "llm_mode": deps.get_llm_mode(),
    }


@router.get("/meta")
def meta() -> dict:
    try:
        channel_sample = flows.channel_defaults_for(None)
    except Exception:  # 渠道默认参考为可选展示信息，缺失不影响启动
        channel_sample = {}
    template_list: list[dict[str, Any]] = []
    try:
        template_list = _templates_meta()
    except Exception:
        template_list = []
    return {
        "default_provider_mode": deps.get_provider_mode(),
        "default_month": flows.default_month(),
        "llm_mode_text": _llm_mode_text(),
        "demo_sentence": flows.DEMO_SENTENCE,
        "badges": {
            "mock": display.MOCK_BADGE,
            "live": display.LIVE_BADGE,
            "mock_mode": flows.MOCK_MODE_LABEL,
            "mcp_mode": flows.MCP_MODE_LABEL,
            "index_note": display.INDEX_NOTE,
            "disclaimer": display.DISCLAIMER_BANNER,
        },
        "cost_param_groups": COST_PARAM_GROUPS,
        "param_field_meta": _param_field_meta(),
        "store_type_options": [
            {"value": code, "label": STORE_TYPE_LABELS.get(code, code)} for code in STORE_TYPES
        ],
        "depreciable_key_labels": dict(_DEPRECIABLE_KEY_LABELS),
        "templates": template_list,
        "field_audit_rules": flows.field_audit_rules(),
        "contract_defaults": flows.contract_defaults(),
        "contract_rules": flows.contract_rules_config(),
        "channel_defaults_sample": channel_sample,
        # ---- 前端渲染所需的固定标签表（避免各视图硬编码中文）----
        "slot_order": list(KEY_FIELD_ORDER),
        "slot_labels": {fid: slot_label(fid) for fid in SLOT_ORDER},
        "view_names": list(flows.VIEW_NAMES),
        "enum_labels": {
            "store_type": STORE_TYPE_LABELS,
            "experience": EXPERIENCE_LABELS,
            "involvement": INVOLVEMENT_LABELS,
            "risk_preference": RISK_LABELS,
            "slot_status": SLOT_STATUS_LABELS,
            "day_type": DAY_TYPE_LABELS,
            "reach_mode": REACH_MODE_LABELS,
            "stats_type": display.STATS_TYPE_LABELS,
            "consumption": display.CONSUMPTION_LABELS,
            "gender": display.GENDER_LABELS,
            "calibration": display.CALIBRATION_LABELS,
            "version_status": display.VERSION_STATUS_LABELS,
            "severity": display.SEVERITY_LABEL_ALL,
            "confirm_action": display.CONFIRM_ACTION_LABELS,
            "source_kind": SOURCE_KIND_LABELS,
        },
        "field_audit_form": _FIELD_AUDIT_FORM,
    }
