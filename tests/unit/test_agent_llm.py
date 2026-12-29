"""T4 可选 LLM 适配器单测（全部离线：注入 fake / monkeypatch，不访问网络）。

覆盖：
- 提示词要求「不计算金额、不编造事实、不确定就给 null」；
- 返回 JSON 解析（含 ```json 代码围栏）与白名单 / 类型校验（非法字段被丢弃）；
- 无 key / provider=none / 超时 / 非法 JSON 时自动回落规则抽取；
- 异常信息不泄露 API Key 或带凭证 URL；
- LLM 建议落槽为 ``ai_inferred_unconfirmed``，确认后才进入 confirmed_payload。
"""
from __future__ import annotations

import json

import pytest

from ria.agent.dialogue import confirm_fields, handle_message, new_state
from ria.agent.llm import (
    LLMUnavailableError,
    OpenAICompatibleLLM,
    SYSTEM_PROMPT,
    llm_enabled,
    llm_from_env,
    validate_llm_payload,
)


# ---------------------------------------------------------------------------
# JSON / schema 校验
# ---------------------------------------------------------------------------


def test_validate_llm_payload_accepts_fenced_json_and_whitelists():
    content = (
        "```json\n"
        + json.dumps(
            {
                "slots": {
                    "city": "成都",
                    "business_district": "春熙路",
                    "category": "奶茶",
                    "store_type": "社区店",          # 中文别名归一
                    "budget": "25万",                # 金额字符串归一
                    "area_sqm": 40,
                    "monthly_rent": 10000,
                    "candidate_sites": ["春熙路店", "太古里店"],
                    "reference_store": {"daily_customers": 150, "average_order_value": 18},
                    "payback_months": 12,            # 白名单外 → 丢弃
                    "monthly_net_profit": 8888,      # 白名单外 → 丢弃
                    "unknown_field": "x",
                },
                "note": "抽取自用户描述",
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    result = validate_llm_payload(content)
    assert result.slots == {
        "city": "成都",
        "business_district": "春熙路",
        "category": "奶茶",
        "store_type": "community",
        "budget": 250000.0,
        "area_sqm": 40.0,
        "monthly_rent": 10000.0,
        "candidate_sites": ["春熙路店", "太古里店"],
        "reference_store": {"daily_customers": 150.0, "average_order_value": 18.0},
    }
    assert any("payback_months" in r for r in result.rejected)
    assert any("monthly_net_profit" in r for r in result.rejected)


def test_validate_llm_payload_drops_null_and_invalid_types():
    result = validate_llm_payload(
        {
            "slots": {
                "city": None,                 # null → 忽略（不确定就给 null）
                "budget": True,               # bool 不算数字
                "area_sqm": -5,
                "monthly_rent": [1],
                "store_type": "不存在的店型",
                "experience": "experienced",
                "risk_preference": None,
                "candidate_sites": [],
                "reference_store": {"daily_customers": "abc", "bad_key": 1},
            }
        }
    )
    assert result.slots == {"experience": "experienced"}
    joined = "、".join(result.rejected)
    for key in ("budget", "area_sqm", "monthly_rent", "store_type", "candidate_sites",
                "reference_store.daily_customers", "reference_store.bad_key"):
        assert key in joined


def test_validate_llm_payload_rejects_non_object_and_bad_json():
    with pytest.raises(LLMUnavailableError):
        validate_llm_payload("not json at all")
    with pytest.raises(LLMUnavailableError):
        validate_llm_payload(["a", "list"])
    with pytest.raises(LLMUnavailableError):
        validate_llm_payload({"slots": "not a mapping"})


def test_validate_llm_payload_flat_mapping_without_slots_key():
    result = validate_llm_payload({"city": "成都", "budget": 250000, "note": "ok"})
    assert result.slots == {"city": "成都", "budget": 250000.0}


# ---------------------------------------------------------------------------
# OpenAI-compatible 适配器（注入 http_post，不发网络请求）
# ---------------------------------------------------------------------------


def _fake_response(slots: dict, note: str = "") -> dict:
    content = "```json\n" + json.dumps({"slots": slots, "note": note}, ensure_ascii=False) + "\n```"
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def test_openai_compatible_request_shape_and_prompt():
    captured: dict = {}

    def http_post(url, body, headers, timeout):
        captured["url"] = url
        captured["body"] = body
        captured["headers"] = headers
        captured["timeout"] = timeout
        return _fake_response({"city": "成都", "budget": 250000}, note="ok")

    adapter = OpenAICompatibleLLM(
        base_url="https://llm.example.invalid/v1",
        api_key="demo-key-not-real",
        model="fake-model",
        timeout=3.0,
        http_post=http_post,
    )
    suggestion = adapter.suggest_slots(
        "我想在成都开奶茶店，预算25万",
        context={"known": {"category": "奶茶"}, "pending": ["store_type"], "next_field": "budget"},
    )

    assert captured["url"] == "https://llm.example.invalid/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer demo-key-not-real"
    assert captured["body"]["model"] == "fake-model"
    assert captured["body"]["stream"] is False
    assert captured["timeout"] == 3.0
    messages = captured["body"]["messages"]
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"
    assert "预算25万" in messages[1]["content"]
    assert "已知信息" in messages[1]["content"]

    # 提示词硬约束：不计算金额 / 不编造事实 / 不确定给 null / 白名单
    assert "禁止计算" in messages[0]["content"]
    assert "禁止编造" in messages[0]["content"]
    assert "null" in messages[0]["content"]
    assert "budget" in messages[0]["content"]

    assert suggestion.slots == {"city": "成都", "budget": 250000.0}
    assert suggestion.note == "ok"


def test_openai_compatible_error_does_not_leak_key_or_url():
    secret = "demo-key-not-real"
    url = "https://llm.example.invalid/v1?cred=not-to-leak"

    def http_post(*_args, **_kwargs):
        raise OSError("connection refused")

    adapter = OpenAICompatibleLLM(
        base_url=url, api_key=secret, model="fake-model", http_post=http_post
    )
    with pytest.raises(LLMUnavailableError) as excinfo:
        adapter.suggest_slots("预算25万")
    message = str(excinfo.value)
    assert "LLM 请求失败" in message
    assert secret not in message
    assert "not-to-leak" not in message
    assert "llm.example.invalid" not in message


def test_openai_compatible_invalid_content_raises():
    def http_post(*_args, **_kwargs):
        return {"choices": [{"message": {"content": "抱歉，我无法输出 JSON"}}]}

    adapter = OpenAICompatibleLLM(
        base_url="https://llm.example.invalid/v1",
        api_key="k",
        model="m",
        http_post=http_post,
    )
    with pytest.raises(LLMUnavailableError):
        adapter.suggest_slots("预算25万")


def test_openai_compatible_requires_config():
    with pytest.raises(LLMUnavailableError):
        OpenAICompatibleLLM(base_url="", api_key="k", model="m")
    with pytest.raises(LLMUnavailableError):
        OpenAICompatibleLLM(base_url="http://x", api_key="", model="m")


# ---------------------------------------------------------------------------
# 环境变量开关
# ---------------------------------------------------------------------------


def test_llm_from_env_disabled_by_default(monkeypatch):
    monkeypatch.setenv("RIA_LLM_PROVIDER", "none")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "m")
    assert llm_from_env() is None
    assert llm_enabled() is False


def test_llm_from_env_requires_all_keys(monkeypatch):
    monkeypatch.setenv("RIA_LLM_PROVIDER", "openai_compatible")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "m")
    assert llm_from_env() is None


def test_llm_from_env_enabled_when_configured(monkeypatch):
    monkeypatch.setenv("RIA_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_API_KEY", "demo-key-not-real")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "fake-model")
    adapter = llm_from_env()
    assert isinstance(adapter, OpenAICompatibleLLM)
    assert adapter.endpoint() == "https://llm.example.invalid/v1/chat/completions"
    assert llm_enabled() is True


def test_default_handle_message_never_calls_network(monkeypatch):
    """默认配置（provider=none）下 handle_message 不触网。"""
    import urllib.request

    def _boom(*_args, **_kwargs):  # pragma: no cover - 被调用即失败
        raise AssertionError("默认配置下不应发起网络请求")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)
    monkeypatch.setenv("RIA_LLM_PROVIDER", "none")
    state = new_state()
    turn = handle_message(state, "在成都开奶茶店，预算25万")
    assert turn.llm_used is False
    assert turn.llm_note == ""
    assert state.slots["budget"].value == 250000.0


# ---------------------------------------------------------------------------
# handle_message 与 LLM 的协作：建议待确认、非法丢弃、异常回落
# ---------------------------------------------------------------------------


class FakeLLM:
    def __init__(self, payload=None, exc=None):
        self.payload = payload
        self.exc = exc
        self.calls: list[tuple[str, dict]] = []

    def suggest_slots(self, text, context=None):
        self.calls.append((text, dict(context or {})))
        if self.exc is not None:
            raise self.exc
        return self.payload


def test_llm_suggestions_are_pending_until_confirmed():
    fake = FakeLLM(
        payload={
            "slots": {
                "city": "成都",
                "franchise_fee": 80000,
                "monthly_rent": "1万",
                "store_type": "商场店",
                "payback_months": 12,
                "budget": "25万",
            },
            "note": "从描述中抽取",
        }
    )
    state = new_state()
    turn = handle_message(state, "我想在成都商场开奶茶店，品牌和成本还没顾上", llm=fake)
    assert len(fake.calls) == 1
    assert fake.calls[0][0] == "我想在成都商场开奶茶店，品牌和成本还没顾上"
    assert "known" in fake.calls[0][1]

    assert turn.llm_used is True
    # 规则抽取到的明确值仍是 user_provided
    assert state.slots["city"].status == "user_provided"
    assert state.slots["category"].status == "user_provided"
    assert state.slots["store_type"].value == "mall"
    assert state.slots["store_type"].status == "user_provided"
    # LLM 填补的字段是待确认
    for fid in ("franchise_fee", "monthly_rent", "budget"):
        assert state.slots[fid].status == "ai_inferred_unconfirmed"
        assert state.slots[fid].source is not None
        assert state.slots[fid].source.kind == "assumption"
    assert state.slots["monthly_rent"].value == 10000.0
    assert state.slots["budget"].value == 250000.0
    # 白名单外的 payback_months 不会落槽
    assert "payback_months" not in state.slots
    # 未确认的 AI 建议不进入 confirmed_payload
    payload = state.confirmed_payload()
    assert "franchise_fee" not in payload["fields"]
    assert "monthly_rent" not in payload["fields"]
    assert "franchise_fee" not in payload["cost_params"]
    # 确认后才生效（可编辑）
    confirm_fields(state, ["franchise_fee"], edits={"franchise_fee": 85000})
    payload = state.confirmed_payload()
    assert payload["fields"]["franchise_fee"] == 85000.0
    assert payload["cost_params"]["franchise_fee"] == 85000.0
    assert "monthly_rent" not in payload["fields"]


def test_llm_values_do_not_override_user_provided_values():
    fake = FakeLLM(payload={"slots": {"budget": 999999, "city": "重庆"}})
    state = new_state()
    handle_message(state, "在成都开奶茶店，预算25万", llm=fake)
    assert state.slots["budget"].value == 250000.0
    assert state.slots["budget"].status == "user_provided"
    assert state.slots["city"].value == "成都"
    assert state.slots["city"].status == "user_provided"


def test_llm_exception_falls_back_to_rules():
    fake = FakeLLM(exc=TimeoutError("timed out"))
    state = new_state()
    turn = handle_message(state, "在成都开奶茶店，预算25万，面积40平", llm=fake)
    assert turn.llm_used is False
    assert "规则抽取" in turn.llm_note
    assert "规则抽取" in turn.reply
    # 规则抽取仍然生效
    assert state.slots["budget"].value == 250000.0
    assert state.slots["city"].value == "成都"
    assert state.slots["area_sqm"].value == 40.0
    assert turn.pending_confirmations == ["store_type"]


def test_llm_invalid_json_falls_back_to_rules():
    fake = FakeLLM(payload="这不是 JSON")
    state = new_state()
    turn = handle_message(state, "在成都开奶茶店，预算25万", llm=fake)
    assert turn.llm_used is False
    assert "规则抽取" in turn.llm_note
    assert state.slots["budget"].value == 250000.0


def test_llm_callable_adapter_supported():
    def llm(text, context):
        return {"slots": {"franchise_fee": 60000}}

    state = new_state()
    turn = handle_message(state, "加盟奶茶品牌，加盟费6万", llm=llm)
    assert turn.llm_used is True
    assert state.slots["franchise_fee"].value == 60000.0
    # 规则已识别（加盟费6万）→ 状态为 user_provided，不被 LLM 覆盖
    assert state.slots["franchise_fee"].status == "user_provided"


def test_llm_is_not_called_for_confirm_or_reject_short_replies():
    fake = FakeLLM(payload={"slots": {"city": "重庆"}})
    state = new_state()
    handle_message(state, "在成都开奶茶店，预算25万，面积40平", llm=fake)
    turn = handle_message(state, "确认", llm=fake)
    assert len(fake.calls) == 1
    assert turn.llm_used is False
    assert turn.confirmed_fields == ["store_type"]


def test_system_prompt_mentions_no_calculation_and_whitelist():
    assert "不要带单位文本" in SYSTEM_PROMPT
    assert "禁止计算" in SYSTEM_PROMPT
    assert "不确定的字段直接省略或填 null" in SYSTEM_PROMPT
    for fid in ("budget", "store_type", "risk_preference", "franchise_fee", "average_salary"):
        assert fid in SYSTEM_PROMPT
