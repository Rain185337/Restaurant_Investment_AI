"""T4 可选 LLM 适配器（OpenAI-compatible /chat/completions，只输出 JSON 槽位建议）。

约束（见 并行开发计划.md 与 tests/conftest.py）：
- 默认 ``RIA_LLM_PROVIDER=none``，**不构造适配器、不访问网络**；
- 仅当 ``RIA_LLM_PROVIDER=openai_compatible`` 且 ``LLM_BASE_URL`` / ``LLM_API_KEY`` /
  ``LLM_MODEL`` 齐全时才启用；
- 提示词明确「不计算金额、不编造事实、不确定就给 null」；
- 对返回做 JSON + 白名单校验（未知字段/非法类型直接丢弃并记录），任何异常都抛
  ``LLMUnavailableError``，由 dialogue 回落到规则抽取；
- 异常消息与 note 中绝不出现 API Key 或带凭证的 URL。
"""
from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

from ria.agent.fields import (
    ENUM_FIELDS,
    ENUM_VALUE_ALIASES,
    MONEY_FIELDS,
    TEXT_FIELDS,
    parse_amount_text,
)
from ria.contracts import ReferenceStore

LLM_PROVIDER_ENV = "RIA_LLM_PROVIDER"
ENABLED_PROVIDERS: tuple[str, ...] = ("openai_compatible", "openai-compatible", "openai")

SYSTEM_PROMPT = """你是餐饮开店对话的信息抽取助手，只做信息抽取。
规则：
1) 只输出一个 JSON 对象：{"slots": {字段: 值, ...}, "note": "简短中文说明"}；
2) 禁止计算任何金额、收入、成本、利润或回本周期，禁止编造用户没说过的事实；
3) 不确定的字段直接省略或填 null；
4) 只能使用以下白名单字段：
   budget(总预算,元)、city(城市)、business_district(商圈/区域)、category(品类)、brand(品牌)、
   store_type(mall/community/street)、area_sqm(面积,㎡)、
   experience(first_time/experienced)、involvement(full_time/part_time/managed)、
   risk_preference(conservative/balanced/aggressive)、
   franchise_fee(加盟费,元)、monthly_rent(月租金,元/月)、average_salary(人均月薪,元/月)、
   candidate_sites(候选点位,字符串数组)、
   reference_store(参考店对象：daily_customers/average_order_value/monthly_revenue/
   monthly_rent/traffic_index/store_name/city)；
5) 数值字段只写数字并换算到元/㎡（例如「25万」写 250000），不要带单位文本；
   白名单之外的字段（如什么测算结果）一律不要输出。"""


class LLMUnavailableError(RuntimeError):
    """LLM 未配置、超时、网络错误或返回非法（消息不含凭证/URL）。"""


@dataclass
class LLMSuggestion:
    """LLM 校验后的槽位建议。"""

    slots: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    rejected: list[str] = field(default_factory=list)


@dataclass
class LLMValidationResult:
    slots: dict[str, Any]
    rejected: list[str]
    notes: list[str]


_LLM_NUMERIC: frozenset[str] = frozenset(MONEY_FIELDS) | {"area_sqm"}
_LLM_TEXT: frozenset[str] = frozenset(TEXT_FIELDS)
_LLM_ENUMS: dict[str, tuple[str, ...]] = dict(ENUM_FIELDS)
_REF_NUMERIC_KEYS = (
    "daily_customers",
    "traffic_index",
    "average_order_value",
    "monthly_revenue",
    "monthly_rent",
)
_REF_TEXT_KEYS = ("store_name", "city", "month", "note")


def parse_llm_content(content: Any) -> Any:
    """解析模型返回的 content（容忍 ```json 代码围栏）；非法抛 LLMUnavailableError。"""
    if isinstance(content, Mapping):
        return content
    if not isinstance(content, str):
        raise LLMUnavailableError("LLM 返回内容不是文本或对象")
    text = content.strip()
    if text.startswith("```"):
        lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    if not text:
        raise LLMUnavailableError("LLM 返回内容为空")
    try:
        return json.loads(text)
    except (ValueError, TypeError) as exc:
        raise LLMUnavailableError("LLM 返回内容不是合法 JSON") from exc


def _clean_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        num = parse_amount_text(value)
        if num is None:
            return None
    else:
        return None
    return num if num > 0 else None


def validate_llm_payload(payload: Any) -> LLMValidationResult:
    """白名单 + 类型校验 LLM 返回；非法字段被丢弃并记入 ``rejected``。

    - 接受 ``{"slots": {...}, "note": "..."}``；也接受扁平 ``{field: value}``；
    - 数值字段必须为正数（接受数字或可解析的金额字符串）；
    - 枚举字段必须落在 contracts 常量内（兼容中文别名归一）；
    - 白名单之外的键（例如任何测算结果字段）一律丢弃。
    """
    data = parse_llm_content(payload) if isinstance(payload, str) else payload
    if not isinstance(data, Mapping):
        raise LLMUnavailableError("LLM 返回的 JSON 顶层必须是对象")
    if "slots" in data:
        raw_slots = data.get("slots")
        if not isinstance(raw_slots, Mapping):
            raise LLMUnavailableError("LLM 返回的 slots 必须是对象")
    else:
        raw_slots = {k: v for k, v in data.items() if k not in ("note", "explanation")}

    slots: dict[str, Any] = {}
    rejected: list[str] = []
    notes: list[str] = []
    for key, value in raw_slots.items():
        fid = str(key)
        if value is None:
            continue
        if fid in _LLM_NUMERIC:
            num = _clean_number(value)
            if num is None:
                rejected.append(f"{fid}（数值非法）")
                continue
            slots[fid] = round(num, 2)
        elif fid in _LLM_ENUMS:
            raw = str(value).strip()
            if raw in _LLM_ENUMS[fid]:
                slots[fid] = raw
            elif raw in ENUM_VALUE_ALIASES.get(fid, {}):
                slots[fid] = ENUM_VALUE_ALIASES[fid][raw]
            elif raw.lower() in ENUM_VALUE_ALIASES.get(fid, {}):
                slots[fid] = ENUM_VALUE_ALIASES[fid][raw.lower()]
            else:
                rejected.append(f"{fid}（枚举值非法）")
        elif fid in _LLM_TEXT:
            if not isinstance(value, str) or not value.strip():
                rejected.append(f"{fid}（文本非法）")
                continue
            slots[fid] = value.strip()
        elif fid == "candidate_sites":
            if not isinstance(value, (list, tuple)):
                rejected.append(f"{fid}（应为字符串数组）")
                continue
            names = [str(x).strip() for x in value if isinstance(x, str) and x.strip()]
            if not names:
                rejected.append(f"{fid}（空数组）")
                continue
            slots[fid] = names
        elif fid == "reference_store":
            if not isinstance(value, Mapping):
                rejected.append(f"{fid}（应为对象）")
                continue
            ref: dict[str, Any] = {}
            for rk, rv in value.items():
                if rv is None:
                    continue
                if rk in _REF_NUMERIC_KEYS:
                    num = _clean_number(rv)
                    if num is None:
                        rejected.append(f"{fid}.{rk}（数值非法）")
                        continue
                    ref[rk] = round(num, 2)
                elif rk in _REF_TEXT_KEYS:
                    if isinstance(rv, str) and rv.strip():
                        ref[rk] = rv.strip()
                    else:
                        rejected.append(f"{fid}.{rk}（文本非法）")
                else:
                    rejected.append(f"{fid}.{rk}（未知键）")
            if ref:
                # 用契约类型校验一次（数值字段语义与 ReferenceStore 一致）
                ReferenceStore.from_dict(ref)
                slots[fid] = ref
        else:
            rejected.append(f"{fid}（不在白名单）")
    if rejected:
        notes.append("已丢弃非法/非白名单字段：" + "、".join(rejected))
    return LLMValidationResult(slots=slots, rejected=rejected, notes=notes)


def _default_http_post(url: str, body: Mapping[str, Any], headers: Mapping[str, str], timeout: float) -> Any:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=dict(headers), method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - 仅显式开启真实模式时才会走到
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def _extract_content(data: Any) -> Any:
    if isinstance(data, Mapping):
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], Mapping):
            message = choices[0].get("message")
            if isinstance(message, Mapping) and "content" in message:
                return parse_llm_content(message.get("content"))
        if "slots" in data:
            return data
    raise LLMUnavailableError("LLM 响应缺少 choices[0].message.content")


class OpenAICompatibleLLM:
    """最小 OpenAI-compatible 适配器；只发一次 chat/completions 请求。

    ``http_post`` 可注入用于测试（不访问网络）；默认实现使用 urllib。
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 8.0,
        temperature: float = 0.0,
        http_post: Optional[Callable[[str, Mapping[str, Any], Mapping[str, str], float], Any]] = None,
    ) -> None:
        self.base_url = (base_url or "").strip()
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip()
        self.timeout = float(timeout)
        self.temperature = float(temperature)
        self._http_post = http_post or _default_http_post
        if not (self.base_url and self.api_key and self.model):
            raise LLMUnavailableError("LLM 未配置完整（需要 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL）")

    def endpoint(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"

    def build_messages(self, text: str, context: Optional[Mapping[str, Any]] = None) -> list[dict[str, str]]:
        lines: list[str] = []
        ctx = context or {}
        known = ctx.get("known") or {}
        if known:
            lines.append("已知信息：" + "；".join(f"{k}={v}" for k, v in known.items()))
        pending = ctx.get("pending") or []
        if pending:
            lines.append("待确认字段：" + "、".join(str(x) for x in pending))
        next_field = ctx.get("next_field")
        if next_field:
            lines.append(f"当前追问字段：{next_field}")
        lines.append("用户最新消息：")
        lines.append(str(text or ""))
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "\n".join(lines)},
        ]

    def suggest_slots(self, text: str, context: Optional[Mapping[str, Any]] = None) -> LLMSuggestion:
        body = {
            "model": self.model,
            "messages": self.build_messages(text, context),
            "temperature": self.temperature,
            "stream": False,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        try:
            data = self._http_post(self.endpoint(), body, headers, self.timeout)
        except Exception as exc:  # noqa: BLE001 - 超时/网络/解析异常统一回落
            raise LLMUnavailableError(f"LLM 请求失败（{type(exc).__name__}）") from exc
        content = _extract_content(data)
        result = validate_llm_payload(content)
        note = ""
        if isinstance(content, Mapping) and isinstance(content.get("note"), str):
            note = content["note"]
        return LLMSuggestion(slots=result.slots, note=note, rejected=result.rejected)


def llm_from_env() -> Optional[OpenAICompatibleLLM]:
    """按环境变量构造适配器；``RIA_LLM_PROVIDER=none`` 或缺 key 时返回 None（不联网）。"""
    provider = (os.environ.get(LLM_PROVIDER_ENV) or "none").strip().lower()
    if provider in ("", "none", "off", "disabled"):
        return None
    if provider not in ENABLED_PROVIDERS:
        return None
    base_url = os.environ.get("LLM_BASE_URL") or ""
    api_key = os.environ.get("LLM_API_KEY") or ""
    model = os.environ.get("LLM_MODEL") or ""
    if not (base_url.strip() and api_key.strip() and model.strip()):
        return None
    try:
        return OpenAICompatibleLLM(base_url=base_url, api_key=api_key, model=model)
    except LLMUnavailableError:
        return None


def llm_enabled() -> bool:
    """当前环境是否启用了 LLM 抽取（只读环境变量，不发请求）。"""
    return llm_from_env() is not None


__all__ = [
    "LLM_PROVIDER_ENV",
    "SYSTEM_PROMPT",
    "LLMUnavailableError",
    "LLMSuggestion",
    "LLMValidationResult",
    "OpenAICompatibleLLM",
    "llm_from_env",
    "llm_enabled",
    "parse_llm_content",
    "validate_llm_payload",
]
