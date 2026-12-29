"""T4 对话状态、轮次结果与确认门禁载荷（ConversationState / AgentTurn）。

- ``ConversationState.slots`` 保存每个槽位的值 + 来源 + 状态 + 更新时间；
- ``ConversationState.confirmed_payload()`` **只**输出 ``user_provided`` / ``confirmed``
  的值（AI 推断 / 默认建议的 ``ai_inferred_unconfirmed`` 不会出现）；
- ``state.profile`` / ``state.draft`` 是「当前全部已知值」的预览视图（可含待确认项），
  下游拿去做计算/报告前应使用 ``confirmed_payload()``（其中的 ``profile`` 已过滤）。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

from ria.contracts import (
    Assumption,
    Confirmation,
    PlanDraft,
    ReferenceStore,
    STORE_TYPE_LABELS,
    SiteSpec,
    Slot,
    SourceRef,
    UserProfile,
    now_iso,
)

from ria.agent.fields import (
    COST_PARAM_FIELD_MAP,
    FIELD_UNITS,
    SLOT_ORDER,
    format_value,
    slot_label,
)

#: 视为「可用于下游」的槽位状态（用户自己填的，或经用户确认的）
CONFIRMED_STATUSES: tuple[str, ...] = ("user_provided", "confirmed")


# ---------------------------------------------------------------------------
# 由槽位构建契约对象（profile / assumptions / sites）
# ---------------------------------------------------------------------------


def _opt_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _opt_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def build_profile(slots: Mapping[str, Slot], field_ids: Iterable[str]) -> UserProfile:
    """按给定槽位集合构造 ``UserProfile``（参考店为空时自动补城市线索）。"""
    values: dict[str, Any] = {}
    for fid in field_ids:
        slot = slots.get(fid)
        if slot is None or slot.value is None:
            continue
        values[fid] = slot.value

    city = _opt_str(values.get("city"))
    ref_raw = values.get("reference_store")
    ref: Optional[ReferenceStore] = None
    if isinstance(ref_raw, ReferenceStore):
        ref = ReferenceStore.from_dict(ref_raw.to_dict())
        if not ref.city and city:
            ref.city = city
    elif isinstance(ref_raw, Mapping):
        ref = ReferenceStore.from_dict(ref_raw)
        if not ref.city and city:
            ref.city = city

    extra: dict[str, Any] = {}
    candidates = values.get("candidate_sites")
    if isinstance(candidates, (list, tuple)) and candidates:
        extra["candidate_sites"] = [str(x) for x in candidates]

    return UserProfile(
        budget=_opt_float(values.get("budget")),
        city=city,
        business_district=_opt_str(values.get("business_district")),
        category=_opt_str(values.get("category")),
        brand=_opt_str(values.get("brand")),
        store_type=_opt_str(values.get("store_type")),
        area_sqm=_opt_float(values.get("area_sqm")),
        experience=_opt_str(values.get("experience")),
        involvement=_opt_str(values.get("involvement")),
        risk_preference=_opt_str(values.get("risk_preference")),
        franchise_fee=_opt_float(values.get("franchise_fee")),
        monthly_rent=_opt_float(values.get("monthly_rent")),
        average_salary=_opt_float(values.get("average_salary")),
        reference_store=ref,
        extra=extra,
    )


def build_assumptions(slots: Mapping[str, Slot], field_ids: Iterable[str]) -> list[Assumption]:
    """每个已确认槽位生成一条带 ``SourceRef`` 的假设记录。"""
    out: list[Assumption] = []
    for fid in field_ids:
        slot = slots.get(fid)
        if slot is None or slot.value is None:
            continue
        label = slot.label or slot_label(fid)
        status_text = "用户确认" if slot.status == "confirmed" else "用户输入"
        out.append(
            Assumption(
                text=f"{label}：{format_value(fid, slot.value)}（{status_text}）",
                source=slot.source or SourceRef.user("用户输入"),
                field=fid,
                value=slot.value,
                unit=FIELD_UNITS.get(fid, ""),
                note=slot.note or "",
            )
        )
    return out


def build_candidate_sites(slots: Mapping[str, Slot], field_ids: Iterable[str]) -> list[SiteSpec]:
    """把已确认的候选点位 / 城市+商圈转成 ``SiteSpec`` 列表（只做点位定义，不查数据）。"""
    ids = list(field_ids)

    def _val(fid: str) -> Any:
        slot = slots.get(fid)
        if slot is None or slot.value is None or fid not in ids:
            return None
        return slot.value

    city = _opt_str(_val("city"))
    district = _opt_str(_val("business_district"))
    store_type = _opt_str(_val("store_type")) or "community"
    candidates = _val("candidate_sites")

    sites: list[SiteSpec] = []
    if isinstance(candidates, (list, tuple)) and candidates:
        for idx, name in enumerate(candidates, start=1):
            name_text = str(name).strip()
            if not name_text:
                continue
            sites.append(
                SiteSpec(
                    id=f"candidate-{idx}",
                    name=name_text,
                    type=store_type,
                    city=city,
                    business_district=district,
                    source=SourceRef.user("候选点位（用户输入）"),
                    extra={"origin": "dialogue"},
                )
            )
        return sites
    if city or district:
        name = "·".join(x for x in (city, district) if x)
        sites.append(
            SiteSpec(
                id="candidate-1",
                name=name,
                type=store_type,
                city=city,
                business_district=district,
                source=SourceRef.user("城市/商圈（用户输入）"),
                extra={"origin": "dialogue"},
            )
        )
    return sites


# ---------------------------------------------------------------------------
# ConversationState
# ---------------------------------------------------------------------------


@dataclass
class ConversationState:
    """一次对话的状态：槽位（值/来源/状态）、画像、方案草稿与确认审计。"""

    slots: dict[str, Slot] = field(default_factory=dict)
    profile: UserProfile = field(default_factory=UserProfile)
    draft: PlanDraft = field(default_factory=PlanDraft)
    confirmations: list[Confirmation] = field(default_factory=list)
    history: list[dict[str, str]] = field(default_factory=list)
    awaiting_field: Optional[str] = None
    last_reply: str = ""
    llm_mode: str = "rule"
    created_at: str = ""
    updated_at: str = ""

    # ---- 查询 ----

    def _ordered_ids(self) -> list[str]:
        """槽位顺序：规范槽位优先，其后是追加的自定义 field_id。"""
        known = [fid for fid in SLOT_ORDER if fid in self.slots]
        extra = [fid for fid in self.slots if fid not in SLOT_ORDER]
        return known + extra

    def filled_field_ids(self) -> list[str]:
        """所有有值的槽位（含待确认），按稳定顺序。"""
        return [
            fid for fid in self._ordered_ids()
            if self.slots[fid].value is not None
        ]

    def confirmed_field_ids(self) -> list[str]:
        """可用于下游的槽位：``user_provided`` / ``confirmed`` 且有值。"""
        return [
            fid for fid in self._ordered_ids()
            if self.slots[fid].value is not None
            and self.slots[fid].status in CONFIRMED_STATUSES
        ]

    def pending_confirmations(self) -> list[str]:
        """待用户确认的槽位（``ai_inferred_unconfirmed`` 且有值），按稳定顺序。"""
        return [
            fid for fid in self._ordered_ids()
            if self.slots[fid].value is not None
            and self.slots[fid].status == "ai_inferred_unconfirmed"
        ]

    def slot_values(self) -> dict[str, Any]:
        return {
            fid: slot.value
            for fid, slot in self.slots.items()
            if slot.value is not None
        }

    def get_value(self, field_id: str, default: Any = None) -> Any:
        slot = self.slots.get(field_id)
        if slot is None or slot.value is None:
            return default
        return slot.value

    # ---- 确认门禁 ----

    def confirmed_profile(self) -> UserProfile:
        """只含 user_provided / confirmed 槽位的画像（可直接给 T3/T6 消费）。"""
        return build_profile(self.slots, self.confirmed_field_ids())

    def confirmed_payload(self) -> dict[str, Any]:
        """确认门禁载荷：**只**包含用户输入或已确认的值。

        形状（与 docs/notes/T0.md 一致）::

            {
              "fields": {field_id: value},
              "profile": UserProfile,
              "cost_params": {CostParams 兼容键: 值},   # 可直接 CostParams.from_dict
              "assumptions": [Assumption, ...],
              "sites": [SiteSpec, ...],
              "confirmations": [Confirmation, ...],
            }

        ``ai_inferred_unconfirmed`` 的槽位不会出现在任何字段中。
        """
        ids = self.confirmed_field_ids()
        fields = {
            fid: copy.deepcopy(self.slots[fid].value)
            for fid in ids
        }
        profile = build_profile(self.slots, ids)
        cost_params: dict[str, Any] = {}
        for fid in ids:
            key = COST_PARAM_FIELD_MAP.get(fid)
            if key:
                cost_params[key] = copy.deepcopy(self.slots[fid].value)
        assumptions = build_assumptions(self.slots, ids)
        sites = build_candidate_sites(self.slots, ids)
        confirmations = [Confirmation.from_dict(c.to_dict()) for c in self.confirmations]
        return {
            "fields": fields,
            "profile": profile,
            "cost_params": cost_params,
            "assumptions": assumptions,
            "sites": sites,
            "confirmations": confirmations,
        }

    # ---- 草稿 ----

    def build_draft(self) -> PlanDraft:
        """由当前状态生成一份新的 ``PlanDraft``（slots/profile/assumptions/sites…）。"""
        now = now_iso()
        ids = self.confirmed_field_ids()
        all_ids = self.filled_field_ids()
        draft = PlanDraft(
            plan_id=None,
            name=default_draft_name(build_profile(self.slots, all_ids)),
            profile=build_profile(self.slots, all_ids),
            slots={fid: Slot.from_dict(copy.deepcopy(self.slots[fid].to_dict())) for fid in self.slots},
            sites=build_candidate_sites(self.slots, ids),
            selected_site=None,
            assumptions=build_assumptions(self.slots, ids),
            confirmations=list(self.confirmations),
            created_at=self.created_at or now,
            updated_at=now,
            extra={
                "pending_confirmations": self.pending_confirmations(),
                "confirmed_fields": ids,
                "llm_mode": self.llm_mode,
            },
        )
        draft.selected_site = draft.sites[0] if draft.sites else None
        return draft


# ---------------------------------------------------------------------------
# AgentTurn
# ---------------------------------------------------------------------------


@dataclass
class AgentTurn:
    """一次 ``handle_message`` 的结果。"""

    reply: str = ""
    state: Optional[ConversationState] = None
    next_question: Optional[dict[str, Any]] = None
    pending_confirmations: list[str] = field(default_factory=list)
    extracted_fields: list[str] = field(default_factory=list)
    corrected_fields: list[str] = field(default_factory=list)
    inferred_fields: list[str] = field(default_factory=list)
    confirmed_fields: list[str] = field(default_factory=list)
    rejected_fields: list[str] = field(default_factory=list)
    llm_used: bool = False
    llm_note: str = ""

    @property
    def assistant_message(self) -> str:
        """``.reply`` 的别名（T0 建议两者都提供）。"""
        return self.reply


def default_draft_name(profile: UserProfile) -> str:
    """草稿默认名称：城市 + 商圈 + 品类 + 店型 +「开店方案」。"""
    parts: list[str] = [
        p
        for p in (
            profile.city,
            profile.business_district,
            profile.category,
            STORE_TYPE_LABELS.get(profile.store_type or "", profile.store_type or ""),
        )
        if p
    ]
    return ("".join(parts) + "开店方案") if parts else "未命名开店方案"


__all__ = [
    "CONFIRMED_STATUSES",
    "ConversationState",
    "AgentTurn",
    "build_profile",
    "build_assumptions",
    "build_candidate_sites",
    "default_draft_name",
]
