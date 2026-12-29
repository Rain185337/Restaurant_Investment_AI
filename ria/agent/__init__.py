"""ria.agent — 对话状态机与中文信息抽取（T4 负责）。

对外入口（冻结签名，见 ria.agent.dialogue）::

    from ria.agent.dialogue import (
        new_state, handle_message, next_question, confirm_fields, reject_fields,
    )

辅助入口：
- ``ria.agent.dialogue.suggest_defaults(state)``：给缺失关键项填「默认建议」（待确认）；
- ``ria.agent.llm.OpenAICompatibleLLM`` / ``llm_from_env``：可选 LLM 适配器
  （默认 ``RIA_LLM_PROVIDER=none`` 时不启用、不联网）；
- ``ria.agent.extract.extract_message``：纯规则中文抽取器。
"""
from ria.agent.dialogue import (
    AgentTurn,
    ConversationState,
    confirm_fields,
    handle_message,
    new_state,
    next_question,
    reject_fields,
    suggest_defaults,
)

__all__ = [
    "AgentTurn",
    "ConversationState",
    "new_state",
    "handle_message",
    "next_question",
    "confirm_fields",
    "reject_fields",
    "suggest_defaults",
]
