"""/api/v1/sessions/*：对话开户、槽位确认门禁与方案生成载荷。

全部业务编排走 ``ria.ui.flows`` / ``ria.ui.display`` / ``ria.agent``：
- 抽取/确认/拒绝/默认建议/确认门禁都不在 API 层重写；
- 会话状态保存在进程内 ``SessionStore``（不写 SQLite、不发网络请求）。
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Body

from ria.api import deps
from ria.api.schemas import (
    EmptyRequest,
    SessionCreateRequest,
    SessionMessageRequest,
    SlotConfirmRequest,
)
from ria.api.session_store import SessionEntry, build_session_snapshot
from ria.contracts import RiaValidationError, now_iso, to_plain
from ria.ui import display, flows

router = APIRouter(tags=["dialogue"])


def _snapshot(entry: SessionEntry) -> dict[str, Any]:
    return build_session_snapshot(entry.session_id, entry)


def _append_message(entry: SessionEntry, role: str, text: str) -> None:
    entry.messages.append({"role": role, "text": text, "at": now_iso()})


def _turn_view(turn: Any) -> dict[str, Any]:
    """把 ``AgentTurn`` 序列化为前端 ``SessionTurn``（updated_fields 保序去重）。"""
    extracted = list(getattr(turn, "extracted_fields", None) or [])
    corrected = list(getattr(turn, "corrected_fields", None) or [])
    inferred = list(getattr(turn, "inferred_fields", None) or [])
    confirmed = list(getattr(turn, "confirmed_fields", None) or [])
    rejected = list(getattr(turn, "rejected_fields", None) or [])
    updated: list[str] = []
    for field_id in (*extracted, *corrected, *inferred, *confirmed, *rejected):
        if field_id not in updated:
            updated.append(field_id)
    return {
        "reply": str(getattr(turn, "reply", "") or ""),
        "updated_fields": updated,
        "extracted_fields": extracted,
        "corrected_fields": corrected,
        "inferred_fields": inferred,
        "confirmed_fields": confirmed,
        "rejected_fields": rejected,
        "pending_fields": list(getattr(turn, "pending_confirmations", None) or []),
        "next_question": to_plain(getattr(turn, "next_question", None)),
        "llm_used": bool(getattr(turn, "llm_used", False)),
        "llm_note": str(getattr(turn, "llm_note", "") or ""),
    }


def _plan_payload(plan: dict[str, Any]) -> dict[str, Any]:
    """把 ``flows.generate_plan_payload`` / ``quick_default_plan`` 结果转成 ``GeneratedPlanPayload``。"""
    return {
        "plan_name": str(plan.get("plan_name") or "未命名开店方案"),
        "profile": to_plain(plan.get("profile")),
        "params": to_plain(plan.get("params")),
        "assumptions": to_plain(plan.get("assumptions") or []),
        "sites": to_plain(plan.get("sites") or []),
        "confirmations": to_plain(plan.get("confirmations") or []),
        "pending_fields": list(plan.get("pending_fields") or []),
    }


# ---------------------------------------------------------------------------
# 会话创建 / 读取
# ---------------------------------------------------------------------------


@router.post("/sessions")
def create_session(payload: Optional[SessionCreateRequest] = Body(default=None)) -> dict:
    """新建对话会话（可选 ``profile_hint`` 作为已知画像，直接记为「用户已填写」）。"""
    store = deps.get_session_store()
    hint = payload.profile_hint if payload is not None else None
    entry = store.create(hint)
    return _snapshot(entry)


@router.get("/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    store = deps.get_session_store()
    entry = store.get(session_id)
    return _snapshot(entry)


# ---------------------------------------------------------------------------
# 对话消息
# ---------------------------------------------------------------------------


@router.post("/sessions/{session_id}/messages")
def send_session_message(session_id: str, payload: SessionMessageRequest) -> dict:
    """发送一条自然语言消息：规则/LLM 抽取 → 槽位流转 → 返回最新会话与本轮摘要。"""
    store = deps.get_session_store()
    entry = store.get(session_id)
    text = str(payload.text or "").strip()
    if not text:
        raise RiaValidationError("请先输入内容，再点击「发送」。")
    new_state, turn = flows.send_message(entry.state, text)
    entry.state = new_state
    _append_message(entry, "user", text)
    _append_message(entry, "assistant", str(getattr(turn, "reply", "") or "（本轮无回复文本）"))
    turn_view = _turn_view(turn)
    entry.last_turn = turn_view
    entry.llm_note = str(getattr(turn, "llm_note", "") or "")
    store.save(entry)
    return {"session": _snapshot(entry), "turn": turn_view}


# ---------------------------------------------------------------------------
# 槽位确认 / 拒绝 / 默认建议 / 清空
# ---------------------------------------------------------------------------


@router.post("/sessions/{session_id}/slots/{field_id}/confirm")
def confirm_session_slot(
    session_id: str,
    field_id: str,
    payload: Optional[SlotConfirmRequest] = Body(default=None),
) -> dict:
    """确认槽位；携带 ``new_value`` 时为「编辑后确认」（非法取值返回 422 中文错误）。"""
    store = deps.get_session_store()
    entry = store.get(session_id)
    fid = str(field_id or "").strip()
    new_value = payload.new_value if payload is not None else None
    if new_value is None:
        entry.state = flows.confirm_slot(entry.state, fid)
    else:
        parsed = display.parse_slot_edit_value(fid, new_value)
        entry.state = flows.confirm_slot(entry.state, fid, new_value=parsed)
    store.save(entry)
    return _snapshot(entry)


@router.post("/sessions/{session_id}/slots/{field_id}/reject")
def reject_session_slot(
    session_id: str,
    field_id: str,
    payload: Optional[EmptyRequest] = Body(default=None),
) -> dict:
    """拒绝槽位：清空取值并退回「缺失」，不进入方案与测算。"""
    store = deps.get_session_store()
    entry = store.get(session_id)
    entry.state = flows.reject_slot(entry.state, str(field_id or "").strip())
    store.save(entry)
    return _snapshot(entry)


@router.post("/sessions/{session_id}/suggest-defaults")
def suggest_session_defaults(
    session_id: str,
    payload: Optional[EmptyRequest] = Body(default=None),
) -> dict:
    """为缺失的关键槽位填入默认建议（状态均为「AI 推断待确认」，必须逐项确认才生效）。"""
    store = deps.get_session_store()
    entry = store.get(session_id)
    entry.state = flows.suggest_slot_defaults(entry.state)
    pending = list(entry.state.pending_confirmations())
    if pending:
        _append_message(
            entry,
            "assistant",
            "已按默认建议补齐缺失项（待确认），请逐项确认或修改。",
        )
    store.save(entry)
    return _snapshot(entry)


@router.post("/sessions/{session_id}/reset")
def reset_session(
    session_id: str,
    payload: Optional[EmptyRequest] = Body(default=None),
) -> dict:
    """清空对话记录与槽位（保留 session_id）。"""
    store = deps.get_session_store()
    entry = store.reset(session_id)
    return _snapshot(entry)


# ---------------------------------------------------------------------------
# 生成方案（确认门禁）/ 快速默认方案
# ---------------------------------------------------------------------------


@router.post("/sessions/quick-default")
def quick_default_session(payload: Optional[EmptyRequest] = Body(default=None)) -> dict:
    """快速体验用的示例方案（不依赖对话，走 ``flows.quick_default_plan``）。"""
    return _plan_payload(flows.quick_default_plan())


@router.post("/sessions/{session_id}/generate-plan")
def generate_session_plan(
    session_id: str,
    payload: Optional[EmptyRequest] = Body(default=None),
) -> dict:
    """生成方案载荷：只含已确认 / 用户已填写的信息（``flows.generate_plan_payload`` 确认门禁）。"""
    store = deps.get_session_store()
    entry = store.get(session_id)
    return _plan_payload(flows.generate_plan_payload(entry.state))
