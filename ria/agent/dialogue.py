"""T4 对话状态机入口（冻结签名，由 T4 实现）。

对外入口::

    new_state(profile_hint=None) -> ConversationState
    handle_message(state, text, llm=None) -> AgentTurn
    next_question(state) -> dict | None       # {"field_id","label","question","default"?}
    confirm_fields(state, field_ids, edits=None) -> ConversationState
    reject_fields(state, field_ids) -> ConversationState
    suggest_defaults(state, fields=None) -> ConversationState   # 追加：一键填默认建议（待确认）

约定：
- ``state.slots: dict[str, Slot]``；``state.profile: UserProfile``；``state.draft: PlanDraft``；
- ``state.confirmed_payload()`` 只返回 ``user_provided`` / ``confirmed`` 的值：
  ``{"fields", "profile", "cost_params", "assumptions", "sites", "confirmations"}``；
- 本模块只做信息抽取、槽位状态流转与确认门禁；**不调用位置/计算/报告/保存，不做任何
  财务计算**（回复文本里也不出现测算结果）。
"""
from __future__ import annotations

import copy
from typing import Any, Iterable, Mapping, Optional

from ria.contracts import (
    Confirmation,
    PlanDraft,
    ReferenceStore,
    RiaValidationError,
    Slot,
    SourceRef,
    UserProfile,
    now_iso,
)

from ria.agent.extract import (
    STORE_TYPE_BY_CATEGORY,
    Extraction,
    extract_message,
)
from ria.agent.fields import (
    DEFAULT_FIELD_VALUES,
    KEY_FIELD_ORDER,
    SLOT_ORDER,
    format_value,
    normalize_field_value,
    slot_label,
    validate_slot_status,
)
from ria.agent.llm import (
    LLMSuggestion,
    LLMUnavailableError,
    llm_from_env,
    validate_llm_payload,
)
from ria.agent.state import (
    AgentTurn,
    ConversationState,
    build_assumptions,
    build_candidate_sites,
    build_profile,
    default_draft_name,
)

#: 各关键字段的追问话术（含示例；default 由 _default_for 动态给出）
_QUESTIONS: dict[str, str] = {
    "budget": "您为这家店准备的总预算大概是多少？（例如：25 万，也就是 250000 元）",
    "city": "您计划在哪个城市开店？（例如：成都）",
    "business_district": "想重点看哪个商圈或区域？（例如：春熙路商圈）",
    "category": "打算做什么品类？（例如：奶茶、咖啡、火锅、快餐）",
    "area_sqm": "计划开多大面积？（例如：40 平，即 40 ㎡）",
    "store_type": "店型更接近哪一种？（商场店 / 社区店 / 街边店）",
    "brand": "考虑加盟哪个品牌？（例如：蜜雪冰城；还没想好可以回复“还没定”）",
    "experience": "您之前有餐饮开店经验吗？（首次开店 / 有开店经验）",
    "involvement": "开店后您打算怎么参与经营？（本人全职在店 / 兼职或家人看店 / 托管）",
    "risk_preference": "您的风险偏好更接近哪一种？（保守 / 均衡 / 进取）",
}


# ---------------------------------------------------------------------------
# 状态初始化与同步
# ---------------------------------------------------------------------------


def new_state(profile_hint: Optional[UserProfile | Mapping[str, Any]] = None) -> ConversationState:
    """创建空对话状态；``profile_hint`` 里的已知字段直接记为 ``user_provided``。"""
    now = now_iso()
    slots: dict[str, Slot] = {
        fid: Slot(field_id=fid, label=slot_label(fid), status="missing")
        for fid in SLOT_ORDER
    }
    state = ConversationState(
        slots=slots,
        profile=UserProfile(),
        draft=PlanDraft(),
        confirmations=[],
        history=[],
        awaiting_field=None,
        last_reply="",
        llm_mode="rule",
        created_at=now,
        updated_at=now,
    )
    if profile_hint is not None:
        profile = (
            profile_hint
            if isinstance(profile_hint, UserProfile)
            else UserProfile.from_dict(profile_hint)
        )
        _apply_profile_hint(state, profile)
    _sync_state(state)
    return state


def _apply_profile_hint(state: ConversationState, profile: UserProfile) -> None:
    source = SourceRef.user("初始画像（调用方提供）")
    data = profile.to_dict()
    for fid in SLOT_ORDER:
        if fid == "reference_store":
            if profile.reference_store is not None:
                _set_slot(state, fid, profile.reference_store, status="user_provided", source=source)
            continue
        val = data.get(fid)
        if val is None or val == "":
            continue
        _set_slot(state, fid, normalize_field_value(fid, val), status="user_provided", source=source)
    extra = profile.extra or {}
    candidates = extra.get("candidate_sites")
    if candidates:
        _set_slot(
            state,
            "candidate_sites",
            normalize_field_value("candidate_sites", candidates),
            status="user_provided",
            source=source,
        )


def _sync_state(state: ConversationState) -> ConversationState:
    """把槽位同步到 ``state.profile`` 与 ``state.draft``（当前全部已知值，含待确认）。"""
    now = now_iso()
    state.updated_at = now
    all_ids = state.filled_field_ids()
    confirmed_ids = state.confirmed_field_ids()
    state.profile = build_profile(state.slots, all_ids)
    state.draft.slots = {
        fid: Slot.from_dict(copy.deepcopy(slot.to_dict())) for fid, slot in state.slots.items()
    }
    state.draft.profile = state.profile
    state.draft.assumptions = build_assumptions(state.slots, confirmed_ids)
    state.draft.sites = build_candidate_sites(state.slots, confirmed_ids)
    state.draft.selected_site = state.draft.sites[0] if state.draft.sites else None
    state.draft.confirmations = list(state.confirmations)
    state.draft.updated_at = now
    if not state.draft.created_at:
        state.draft.created_at = state.created_at or now
    if not state.draft.name:
        state.draft.name = default_draft_name(state.profile)
    state.draft.extra = {
        "pending_confirmations": state.pending_confirmations(),
        "confirmed_fields": confirmed_ids,
        "llm_mode": state.llm_mode,
    }
    return state


# ---------------------------------------------------------------------------
# 槽位写入
# ---------------------------------------------------------------------------


def _set_slot(
    state: ConversationState,
    field_id: str,
    value: Any,
    *,
    status: str,
    source: Optional[SourceRef] = None,
    note: str = "",
) -> Slot:
    validate_slot_status(status)
    if field_id not in state.slots:
        state.slots[field_id] = Slot(field_id=field_id, label=slot_label(field_id))
    slot = state.slots[field_id]
    slot.value = value
    slot.status = status
    slot.source = source
    slot.note = note
    slot.updated_at = now_iso()
    return slot


def _can_infer(state: ConversationState, field_id: str) -> bool:
    slot = state.slots.get(field_id)
    if slot is None:
        return True
    return slot.value is None or slot.status in ("missing", "ai_inferred_unconfirmed")


def _apply_explicit(
    state: ConversationState, field_id: str, value: Any, *, note: str = "用户输入"
) -> Any:
    norm = normalize_field_value(field_id, value)
    if field_id == "reference_store":
        norm = _merge_reference_store(state, norm)
    _set_slot(
        state,
        field_id,
        norm,
        status="user_provided",
        source=SourceRef.user(note),
        note="" if note == "用户输入" else note,
    )
    return state.slots[field_id].value


def _apply_corrected(state: ConversationState, field_id: str, value: Any) -> Any:
    return _apply_explicit(state, field_id, value, note="用户纠正")


def _apply_inferred(state: ConversationState, field_id: str, value: Any, *, label: str) -> Any:
    norm = normalize_field_value(field_id, value)
    _set_slot(
        state,
        field_id,
        norm,
        status="ai_inferred_unconfirmed",
        source=SourceRef.assumption(label, note="AI 建议，需用户确认后生效"),
        note=f"{label}（待确认）",
    )
    return norm


def _reference_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, ReferenceStore):
        return value.to_dict()
    if isinstance(value, Mapping):
        return dict(value)
    raise RiaValidationError("「参考店」需要 ReferenceStore 或字典")


def _merge_reference_store(state: ConversationState, incoming: Any) -> ReferenceStore:
    existing_slot = state.slots.get("reference_store")
    existing = (
        existing_slot.value
        if existing_slot is not None and isinstance(existing_slot.value, ReferenceStore)
        else None
    )
    new_data = _reference_dict(incoming)
    if existing is None:
        ref = ReferenceStore.from_dict(new_data)
    else:
        data = existing.to_dict()
        for key, val in new_data.items():
            if key == "source":
                continue
            if val not in (None, ""):
                data[key] = val
        ref = ReferenceStore.from_dict(data)
    if not ref.store_name:
        ref.store_name = "参考店"
    if not ref.city:
        city = state.slots.get("city")
        if city is not None and city.value:
            ref.city = str(city.value)
    ref.source = SourceRef.user("参考店（用户提供）")
    return ref


# ---------------------------------------------------------------------------
# 下一问
# ---------------------------------------------------------------------------


def next_question(state: ConversationState) -> Optional[dict[str, Any]]:
    """返回下一个最关键缺项；关键项全部齐全（user_provided/confirmed）时返回 None。

    优先问 ``missing`` 的关键字段（预算→城市→商圈→品类→面积→店型→品牌→经验→
    在店程度→风险偏好）；都填了但仍有 AI 推断未确认时，返回一条确认式问句
    （带 ``"confirm": True``）；已确认/用户自己填过的字段不会重复追问。
    """
    if not isinstance(state, ConversationState):
        raise RiaValidationError("next_question 需要 ConversationState，请先调用 new_state()")
    for fid in KEY_FIELD_ORDER:
        slot = state.slots.get(fid)
        if slot is None or slot.value is None or slot.status == "missing":
            return _missing_question(state, fid)
    for fid in KEY_FIELD_ORDER:
        slot = state.slots[fid]
        if slot.status == "ai_inferred_unconfirmed":
            return _confirm_question(slot)
    return None


def _default_for(state: ConversationState, field_id: str) -> Any:
    if field_id == "store_type":
        cat_slot = state.slots.get("category")
        cat = cat_slot.value if cat_slot is not None else None
        if isinstance(cat, str) and cat in STORE_TYPE_BY_CATEGORY:
            return STORE_TYPE_BY_CATEGORY[cat]
        return DEFAULT_FIELD_VALUES.get("store_type")
    return DEFAULT_FIELD_VALUES.get(field_id)


def _missing_question(state: ConversationState, field_id: str) -> dict[str, Any]:
    question: dict[str, Any] = {
        "field_id": field_id,
        "label": slot_label(field_id),
        "question": _QUESTIONS.get(field_id, f"请补充「{slot_label(field_id)}」？"),
    }
    default = _default_for(state, field_id)
    if default is not None:
        question["default"] = default
    return question


def _confirm_question(slot: Slot) -> dict[str, Any]:
    label = slot.label or slot_label(slot.field_id)
    return {
        "field_id": slot.field_id,
        "label": label,
        "question": (
            f"「{label}」我暂按「{format_value(slot.field_id, slot.value)}」记录（AI 建议，待确认），"
            "请问确认吗？回复“确认”即可，或直接告诉我正确值。"
        ),
        "default": slot.value,
        "confirm": True,
    }


# ---------------------------------------------------------------------------
# 默认建议 / 确认 / 拒绝
# ---------------------------------------------------------------------------


def suggest_defaults(
    state: ConversationState, fields: Optional[Iterable[str]] = None
) -> ConversationState:
    """给缺失的关键槽位填「默认建议」（状态 ``ai_inferred_unconfirmed``，必须经确认才生效）。

    这是显式的「使用默认建议」动作；``handle_message`` 不会自动调用它。
    """
    targets = list(fields) if fields is not None else list(KEY_FIELD_ORDER)
    for fid in targets:
        slot = state.slots.get(fid)
        if slot is None or slot.value is not None or slot.status != "missing":
            continue
        default = _default_for(state, fid)
        if default is None:
            continue
        _apply_inferred(state, fid, default, label="默认建议")
    _sync_state(state)
    return state


def _confirmed_source(label: str, old_source: Optional[SourceRef]) -> SourceRef:
    if old_source is None:
        return SourceRef.user(label)
    if old_source.kind == "user":
        return SourceRef(
            kind="user",
            label=old_source.label or label,
            note=old_source.note,
            params=dict(old_source.params or {}),
        )
    return SourceRef(
        kind="user",
        label=label,
        note=f"原始来源：{old_source.label or old_source.kind}",
        params={"previous_source": old_source.kind, "previous_label": old_source.label},
    )


def confirm_fields(
    state: ConversationState,
    field_ids: Iterable[str],
    edits: Optional[Mapping[str, Any]] = None,
) -> ConversationState:
    """确认槽位（可同时编辑）；置 ``confirmed`` 并写 ``Confirmation`` 审计。原地修改并返回 state。

    - ``edits`` 里的字段视为「编辑后确认」（action="edit"）；未在 ``field_ids`` 中的
      ``edits`` 键也会被确认；
    - 确认一个尚无取值（``missing``）的字段且没有给 ``edits`` → 抛 ``RiaValidationError``；
    - 未知槽位且无 ``edits`` → 抛 ``RiaValidationError``。
    """
    if not isinstance(state, ConversationState):
        raise RiaValidationError("confirm_fields 需要 ConversationState，请先调用 new_state()")
    ids = [field_ids] if isinstance(field_ids, str) else list(field_ids or [])
    edit_map = dict(edits or {})
    for fid in edit_map:
        if fid not in ids:
            ids.append(fid)

    for fid in ids:
        if fid not in state.slots:
            if fid not in edit_map:
                raise RiaValidationError(f"未知槽位：{fid!r}")
            state.slots[fid] = Slot(field_id=fid, label=slot_label(fid))
        slot = state.slots[fid]
        old_value = copy.deepcopy(slot.value)
        if fid in edit_map:
            new_value = normalize_field_value(fid, edit_map[fid])
            _set_slot(
                state,
                fid,
                new_value,
                status="confirmed",
                source=_confirmed_source("用户编辑并确认", slot.source),
                note="用户编辑并确认",
            )
            state.confirmations.append(
                Confirmation(
                    field_id=fid,
                    action="edit",
                    old_value=old_value,
                    new_value=new_value,
                    actor="user",
                    note="用户编辑并确认",
                )
            )
        else:
            if slot.value is None:
                raise RiaValidationError(
                    f"「{slot_label(fid)}」尚无取值，无法确认；如需填写请通过 edits 提供"
                )
            value = normalize_field_value(fid, slot.value)
            _set_slot(
                state,
                fid,
                value,
                status="confirmed",
                source=_confirmed_source("用户确认", slot.source),
                note="用户确认",
            )
            state.confirmations.append(
                Confirmation(
                    field_id=fid,
                    action="confirm",
                    old_value=old_value,
                    new_value=value,
                    actor="user",
                    note="用户确认",
                )
            )
    _sync_state(state)
    return state


def reject_fields(state: ConversationState, field_ids: Iterable[str]) -> ConversationState:
    """拒绝槽位：清空取值、状态退回 ``missing``，并写 ``Confirmation(action="reject")`` 审计。"""
    if not isinstance(state, ConversationState):
        raise RiaValidationError("reject_fields 需要 ConversationState，请先调用 new_state()")
    ids = [field_ids] if isinstance(field_ids, str) else list(field_ids or [])
    for fid in ids:
        if fid not in state.slots:
            raise RiaValidationError(f"未知槽位：{fid!r}")
        slot = state.slots[fid]
        if slot.value is None and slot.status == "missing":
            continue
        old_value = copy.deepcopy(slot.value)
        _set_slot(state, fid, None, status="missing", source=None, note="用户拒绝，已清空")
        state.confirmations.append(
            Confirmation(
                field_id=fid,
                action="reject",
                old_value=old_value,
                new_value=None,
                actor="user",
                note="用户拒绝",
            )
        )
    _sync_state(state)
    return state


# ---------------------------------------------------------------------------
# 消息处理
# ---------------------------------------------------------------------------


def _run_llm(
    state: ConversationState, text: str, llm: Any
) -> tuple[dict[str, Any], bool, str]:
    """调用 LLM 适配器；任何异常都回落（返回空建议 + 中文提示，不含凭证/URL）。"""
    adapter = llm if llm is not None else llm_from_env()
    if adapter is None:
        return {}, False, ""
    context = {
        "known": {
            fid: format_value(fid, state.slots[fid].value)
            for fid in state.confirmed_field_ids()
        },
        "pending": state.pending_confirmations(),
        "next_field": state.awaiting_field,
    }
    try:
        if hasattr(adapter, "suggest_slots"):
            raw = adapter.suggest_slots(text, context=context)
        elif callable(adapter):
            raw = adapter(text, context)
        else:
            raise LLMUnavailableError("LLM 适配器缺少 suggest_slots 方法")
        if isinstance(raw, LLMSuggestion):
            return dict(raw.slots), True, ""
        result = validate_llm_payload(raw)
        return dict(result.slots), True, ""
    except Exception as exc:  # noqa: BLE001 - 超时/网络/JSON 异常统一回落规则抽取
        return {}, False, f"AI 增强不可用（{type(exc).__name__}），已回落到规则抽取"


def handle_message(state: ConversationState, text: str, llm: Any = None) -> AgentTurn:
    """处理一条用户消息：抽取 → 落槽（保留来源与状态）→ 确认/拒绝 → 下一问 → 回复。

    ``llm``：可注入适配器（有 ``suggest_slots(text, context=...)`` 或可调用）；
    不传时按 ``RIA_LLM_PROVIDER`` 决定是否启用（默认 ``none``，纯规则抽取、不联网）。
    """
    if not isinstance(state, ConversationState):
        raise RiaValidationError("handle_message 需要 ConversationState，请先调用 new_state()")
    raw_text = "" if text is None else str(text).strip()
    expected = state.awaiting_field

    ex = extract_message(
        raw_text,
        expected_field=expected,
        existing_values=state.slot_values(),
    )

    applied_explicit: dict[str, Any] = {}
    applied_corrected: dict[str, Any] = {}
    applied_inferred: dict[str, Any] = {}
    confirmed_now: list[str] = []
    rejected_now: list[str] = []
    llm_used = False
    llm_note = ""

    # 1) 纠正句（覆盖旧值，优先级最高）
    for fid, val in ex.corrections.items():
        applied_corrected[fid] = _apply_corrected(state, fid, val)

    # 2) 用户明确提供
    for fid, val in ex.explicit.items():
        if fid in ex.corrections:
            continue
        applied_explicit[fid] = _apply_explicit(state, fid, val)

    # 3) 规则推断（只填空 / 更新待确认项，不覆盖用户已填值）
    for fid, val in ex.inferred.items():
        if fid in ex.corrections or fid in ex.explicit:
            continue
        if _can_infer(state, fid):
            applied_inferred[fid] = _apply_inferred(state, fid, val, label="规则推断")

    # 4) 采用默认建议（「默认」「按默认」）：沿用当前问句给出的 default（含确认式问句）
    if ex.use_default and not ex.has_values:
        question = next_question(state)
        if (
            question is not None
            and "default" in question
            and (expected is None or question["field_id"] == expected)
        ):
            fid = question["field_id"]
            default = question["default"]
        else:
            fid = expected
            default = _default_for(state, fid) if fid else None
        if fid and default is not None:
            applied_explicit[fid] = _apply_explicit(
                state, fid, default, note="用户采用默认建议"
            )

    # 5) 可选 LLM 建议（仅填缺失/待确认项；确认/拒绝等短回复不打扰 LLM）
    if raw_text and not (ex.confirm or ex.reject or ex.use_default):
        suggestions, llm_used, llm_note = _run_llm(state, raw_text, llm)
        for fid, val in suggestions.items():
            if fid in ex.corrections or fid in ex.explicit or fid in ex.inferred:
                continue
            if not _can_infer(state, fid):
                continue
            try:
                applied_inferred[fid] = _apply_inferred(state, fid, val, label="AI 建议（LLM）")
            except RiaValidationError:
                continue

    # 6) 确认 / 拒绝回复
    if ex.confirm:
        if ex.confirm_targets:
            targets = [
                f for f in ex.confirm_targets
                if f in state.slots
                and state.slots[f].is_filled
                and state.slots[f].status in ("ai_inferred_unconfirmed", "user_provided")
            ]
        else:
            targets = state.pending_confirmations()
        if targets:
            confirm_fields(state, targets)
            confirmed_now = targets
    elif ex.reject:
        targets = ex.confirm_targets or state.pending_confirmations()
        targets = [
            f for f in targets
            if f in state.slots and state.slots[f].is_filled
        ]
        if targets:
            reject_fields(state, targets)
            rejected_now = targets

    state.llm_mode = "llm" if llm_used else "rule"
    _sync_state(state)

    nq = next_question(state)
    state.awaiting_field = nq["field_id"] if nq is not None else None

    reply = _build_reply(
        state=state,
        ex=ex,
        text=raw_text,
        applied_explicit=applied_explicit,
        applied_corrected=applied_corrected,
        applied_inferred=applied_inferred,
        confirmed_now=confirmed_now,
        rejected_now=rejected_now,
        llm_note=llm_note,
        nq=nq,
    )
    now = now_iso()
    state.last_reply = reply
    state.history.append({"role": "user", "text": raw_text, "at": now})
    state.history.append({"role": "assistant", "text": reply, "at": now})

    return AgentTurn(
        reply=reply,
        state=state,
        next_question=nq,
        pending_confirmations=state.pending_confirmations(),
        extracted_fields=list(applied_explicit),
        corrected_fields=list(applied_corrected),
        inferred_fields=list(applied_inferred),
        confirmed_fields=confirmed_now,
        rejected_fields=rejected_now,
        llm_used=llm_used,
        llm_note=llm_note,
    )


# ---------------------------------------------------------------------------
# 中文回复
# ---------------------------------------------------------------------------


def _join_fields(state: ConversationState, values: Mapping[str, Any]) -> str:
    return "、".join(
        f"{slot_label(fid)}＝{format_value(fid, val)}" for fid, val in values.items()
    )


def _build_reply(
    *,
    state: ConversationState,
    ex: Extraction,
    text: str,
    applied_explicit: Mapping[str, Any],
    applied_corrected: Mapping[str, Any],
    applied_inferred: Mapping[str, Any],
    confirmed_now: Iterable[str],
    rejected_now: Iterable[str],
    llm_note: str,
    nq: Optional[dict[str, Any]],
) -> str:
    confirmed_list = list(confirmed_now)
    rejected_list = list(rejected_now)
    lines: list[str] = []
    if llm_note:
        lines.append(llm_note + "。")
    if applied_corrected:
        lines.append("已更正：" + _join_fields(state, applied_corrected) + "。")
    if applied_explicit:
        lines.append("已记录：" + _join_fields(state, applied_explicit) + "。")
    if applied_inferred:
        lines.append("AI 建议（待确认）：" + _join_fields(state, applied_inferred) + "。")
    if confirmed_list:
        lines.append(
            "已确认："
            + _join_fields(state, {fid: state.slots[fid].value for fid in confirmed_list})
            + "。"
        )
    elif ex.confirm:
        lines.append("当前没有需要确认的建议值。")
    if rejected_list:
        lines.append("已清空：" + "、".join(slot_label(fid) for fid in rejected_list) + "。")
    elif ex.reject:
        lines.append("当前没有可清空的待确认内容。")
    if ex.use_default and not applied_explicit:
        lines.append("这一项没有默认建议，麻烦您直接告诉我。")

    pending = [
        fid for fid in state.pending_confirmations() if fid not in applied_inferred
    ]
    if pending:
        lines.append(
            "待确认："
            + _join_fields(state, {fid: state.slots[fid].value for fid in pending})
            + "；可回复“确认”，或直接告诉我正确值。"
        )

    recognized = bool(
        applied_explicit
        or applied_corrected
        or applied_inferred
        or confirmed_list
        or rejected_list
        or ex.confirm
        or ex.reject
        or ex.use_default
        or llm_note
    )

    if nq is not None:
        lines.append(nq["question"])
    elif state.pending_confirmations():
        lines.append("这些 AI 建议确认后，关键信息就齐全了。")
    else:
        lines.append("关键信息已齐全并确认，可以生成选址与投资测算方案了。")

    if not recognized and text and nq is not None:
        lines.insert(0, "抱歉，我没太理解您的意思，可以换个说法，或直接回答下面的问题。")
    return "\n".join(lines)


__all__ = [
    "ConversationState",
    "AgentTurn",
    "new_state",
    "handle_message",
    "next_question",
    "confirm_fields",
    "reject_fields",
    "suggest_defaults",
]
