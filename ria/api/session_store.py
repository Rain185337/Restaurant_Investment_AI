"""轻量内存会话存储（线程安全 + TTL 清理）。

保存对话 ``ConversationState``、消息流与最近一轮 AgentTurn 摘要；供多视图/刷新恢复使用。
不写 SQLite、不做财务计算；对话状态与确认门禁完全由 ``ria.agent`` / ``ria.ui.flows`` 负责。
"""
from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from ria.agent.dialogue import new_state, next_question as agent_next_question
from ria.agent.fields import KEY_FIELD_ORDER, slot_label
from ria.contracts import RiaNotFoundError, SLOT_STATUS_LABELS, to_plain
from ria.ui import display, flows

_DEFAULT_TTL_SECONDS = 6 * 60 * 60
_DEFAULT_MAX_SESSIONS = 500


@dataclass
class SessionEntry:
    session_id: str
    state: Any
    messages: list[dict[str, Any]] = field(default_factory=list)
    last_turn: Optional[dict[str, Any]] = None
    llm_note: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    profile_hint: Optional[dict[str, Any]] = None


def _ttl_seconds() -> float:
    raw = os.getenv("RIA_SESSION_TTL_SECONDS")
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except (TypeError, ValueError):
            pass
    return float(_DEFAULT_TTL_SECONDS)


class SessionStore:
    """线程安全的内存会话存储。"""

    def __init__(
        self,
        *,
        ttl_seconds: Optional[float] = None,
        max_sessions: int = _DEFAULT_MAX_SESSIONS,
    ) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, SessionEntry] = {}
        self._ttl = float(ttl_seconds) if ttl_seconds is not None else None
        self._max_sessions = int(max_sessions)

    # ---- 内部 ----
    def _effective_ttl(self) -> float:
        return self._ttl if self._ttl is not None else _ttl_seconds()

    def _purge_locked(self, now: Optional[float] = None) -> None:
        now_ts = time.time() if now is None else now
        ttl = self._effective_ttl()
        expired = [
            sid
            for sid, entry in self._sessions.items()
            if ttl > 0 and (now_ts - entry.updated_at) > ttl
        ]
        for sid in expired:
            self._sessions.pop(sid, None)
        if len(self._sessions) > self._max_sessions:
            ordered = sorted(self._sessions.values(), key=lambda e: e.updated_at)
            overflow = len(self._sessions) - self._max_sessions
            for entry in ordered[:overflow]:
                self._sessions.pop(entry.session_id, None)

    # ---- 公开 API ----
    def create(self, profile_hint: Optional[Mapping[str, Any]] = None) -> SessionEntry:
        with self._lock:
            self._purge_locked()
            session_id = f"sess-{uuid.uuid4().hex[:16]}"
            state = new_state(dict(profile_hint) if profile_hint else None)
            now = time.time()
            entry = SessionEntry(
                session_id=session_id,
                state=state,
                messages=[],
                last_turn=None,
                llm_note="",
                created_at=now,
                updated_at=now,
                profile_hint=dict(profile_hint) if profile_hint else None,
            )
            self._sessions[session_id] = entry
            return entry

    def get(self, session_id: str) -> SessionEntry:
        sid = str(session_id or "").strip()
        with self._lock:
            self._purge_locked()
            entry = self._sessions.get(sid)
            if entry is None:
                raise RiaNotFoundError(f"会话不存在或已过期：{session_id}")
            return entry

    def exists(self, session_id: str) -> bool:
        try:
            self.get(session_id)
            return True
        except RiaNotFoundError:
            return False

    def touch(self, entry: SessionEntry) -> SessionEntry:
        with self._lock:
            entry.updated_at = time.time()
            self._sessions[entry.session_id] = entry
            return entry

    def save(self, entry: SessionEntry) -> SessionEntry:
        with self._lock:
            entry.updated_at = time.time()
            self._sessions[entry.session_id] = entry
            self._purge_locked()
            return entry

    def reset(self, session_id: str) -> SessionEntry:
        """清空对话与槽位（保留 session_id 与创建时间）。"""
        with self._lock:
            entry = self.get(session_id)
            entry.state = new_state(entry.profile_hint)
            entry.messages = []
            entry.last_turn = None
            entry.llm_note = ""
            entry.updated_at = time.time()
            return entry

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(str(session_id or ""), None) is not None

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    def __len__(self) -> int:
        with self._lock:
            self._purge_locked()
            return len(self._sessions)


# ---------------------------------------------------------------------------
# 序列化辅助（供 dialogue 路由复用）
# ---------------------------------------------------------------------------


def _slot_view(field_id: str, slot: Any) -> dict[str, Any]:
    value = getattr(slot, "value", None)
    status = str(getattr(slot, "status", "missing") or "missing")
    source = getattr(slot, "source", None)
    is_pending = status == "ai_inferred_unconfirmed" and value is not None
    display_value = (
        display.slot_value_text(field_id, value) if value is not None else "待补充"
    )
    return {
        "field_id": field_id,
        "label": getattr(slot, "label", "") or slot_label(field_id),
        "value": to_plain(value),
        "display_value": display_value,
        "status": status,
        "status_label": SLOT_STATUS_LABELS.get(status, status),
        "source": source.to_dict() if source is not None and hasattr(source, "to_dict") else to_plain(source),
        "source_label": display.source_label(source),
        "note": getattr(slot, "note", "") or "",
        "is_key": field_id in KEY_FIELD_ORDER,
        "group": "key" if field_id in KEY_FIELD_ORDER else "extra",
        "is_pending": is_pending,
    }


def build_session_snapshot(session_id: str, entry: SessionEntry) -> dict[str, Any]:
    """把 SessionEntry 序列化为前端 ``SessionSnapshot``。"""
    state = entry.state
    slots: list[dict[str, Any]] = []
    for fid in display.ordered_slot_ids(state):
        slot = state.slots.get(fid)
        if slot is not None:
            slots.append(_slot_view(fid, slot))

    key_total = len(KEY_FIELD_ORDER)
    confirmed_key = 0
    for fid in KEY_FIELD_ORDER:
        slot = state.slots.get(fid)
        if (
            slot is not None
            and getattr(slot, "value", None) is not None
            and getattr(slot, "status", "missing") in ("user_provided", "confirmed")
        ):
            confirmed_key += 1
    pending_fields = list(state.pending_confirmations())
    try:
        nq = agent_next_question(state)
    except Exception:
        nq = None
    llm_text = flows.llm_mode_text(None, state)
    llm_mode = "llm" if llm_text == "LLM 增强模式" else "rule"
    last_turn_note = entry.llm_note or ""
    if not last_turn_note and isinstance(entry.last_turn, Mapping):
        last_turn_note = str(entry.last_turn.get("llm_note") or "")
    return {
        "session_id": session_id,
        "llm_mode_text": llm_text,
        "llm_mode": llm_mode,
        "messages": [dict(m) for m in entry.messages],
        "slots": slots,
        "pending_fields": pending_fields,
        "next_question": nq,
        "key_progress": {"confirmed": confirmed_key, "total": key_total},
        "can_generate": confirmed_key >= key_total,
        "last_turn_note": last_turn_note,
        "profile": state.profile.to_dict() if hasattr(state, "profile") else None,
    }


__all__ = [
    "SessionEntry",
    "SessionStore",
    "build_session_snapshot",
]
