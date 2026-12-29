"""T4 对话状态机接口桩（由 T4 实现，签名冻结）。

T4 在 ria/agent/ 中定义 ConversationState / AgentTurn 等私有类型；
以下入口签名保持不变（可由 T4 追加 keyword-only 参数，但不得改默认行为）::

    new_state(profile_hint=None) -> ConversationState
    handle_message(state, text, llm=None) -> AgentTurn
    confirm_fields(state, field_ids, edits=None) -> ConversationState
    reject_fields(state, field_ids) -> ConversationState
    next_question(state) -> dict | None   # 下一个最关键缺项，含 {field_id,label,question,default}

约定：
- state.slots: dict[str, Slot]；state.profile: UserProfile；state.draft: PlanDraft
- state.confirmed_payload() 只返回用户输入或已确认值：
    {"fields": {field_id: value}, "profile": UserProfile, "cost_params": {...},
     "assumptions": [...], "sites": [...], "confirmations": [...]}
- 不调用位置/计算/报告/存储，不做财务计算。
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from ria.contracts import UserProfile


def new_state(profile_hint: Optional[UserProfile | Mapping[str, Any]] = None) -> Any:
    raise NotImplementedError("ria.agent.dialogue.new_state 由 T4 实现")


def handle_message(state: Any, text: str, llm: Any = None) -> Any:
    raise NotImplementedError("ria.agent.dialogue.handle_message 由 T4 实现")


def next_question(state: Any) -> Optional[dict[str, Any]]:
    raise NotImplementedError("ria.agent.dialogue.next_question 由 T4 实现")


def confirm_fields(
    state: Any, field_ids: Iterable[str], edits: Optional[Mapping[str, Any]] = None
) -> Any:
    raise NotImplementedError("ria.agent.dialogue.confirm_fields 由 T4 实现")


def reject_fields(state: Any, field_ids: Iterable[str]) -> Any:
    raise NotImplementedError("ria.agent.dialogue.reject_fields 由 T4 实现")
