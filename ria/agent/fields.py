"""T4 对话槽位元数据、取值归一与中文展示（只依赖 ria.contracts）。

本模块集中定义：
- 槽位顺序（``contracts.SLOT_FIELDS`` 的 13 个规范 field_id + T4 追加的
  ``candidate_sites`` / ``reference_store`` 两个自定义槽位）；
- ``next_question`` 使用的关键信息优先级与默认建议；
- 数字解析（阿拉伯数字 / 中文数字 / 万 / 千 口语简写）；
- 槽位取值归一与校验（非法值抛 ``RiaValidationError``，中文消息）；
- 中文展示格式（金额按万元/元、面积按 ㎡、枚举按 contracts 中文标签）。
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional

from ria.contracts import (
    EXPERIENCE_LABELS,
    EXPERIENCE_VALUES,
    INVOLVEMENT_LABELS,
    INVOLVEMENT_VALUES,
    RISK_LABELS,
    RISK_VALUES,
    ReferenceStore,
    RiaValidationError,
    SLOT_FIELDS,
    SLOT_STATUSES,
    STORE_TYPE_LABELS,
    STORE_TYPES,
)

# ---------------------------------------------------------------------------
# 槽位注册表
# ---------------------------------------------------------------------------

#: T4 自定义槽位（不在 contracts.SLOT_FIELDS 中，自带中文标签）。
CUSTOM_SLOT_LABELS: dict[str, str] = {
    "candidate_sites": "候选点位",
    "reference_store": "参考店（可选）",
}

#: 全部槽位的稳定顺序（展示 / 待确认列表 / 草稿都按此顺序）。
SLOT_ORDER: tuple[str, ...] = tuple(SLOT_FIELDS.keys()) + tuple(CUSTOM_SLOT_LABELS.keys())

#: 关键信息槽位（按追问优先级）：全部为 user_provided/confirmed 时 next_question 返回 None。
KEY_FIELD_ORDER: tuple[str, ...] = (
    "budget",
    "city",
    "business_district",
    "category",
    "area_sqm",
    "store_type",
    "brand",
    "experience",
    "involvement",
    "risk_preference",
)
KEY_FIELD_SET: frozenset[str] = frozenset(KEY_FIELD_ORDER)

MONEY_FIELDS: tuple[str, ...] = ("budget", "franchise_fee", "monthly_rent", "average_salary")
TEXT_FIELDS: tuple[str, ...] = ("city", "business_district", "category", "brand")

ENUM_FIELDS: dict[str, tuple[str, ...]] = {
    "store_type": STORE_TYPES,
    "experience": EXPERIENCE_VALUES,
    "involvement": INVOLVEMENT_VALUES,
    "risk_preference": RISK_VALUES,
}
ENUM_LABELS: dict[str, dict[str, str]] = {
    "store_type": STORE_TYPE_LABELS,
    "experience": EXPERIENCE_LABELS,
    "involvement": INVOLVEMENT_LABELS,
    "risk_preference": RISK_LABELS,
}

#: 中文别名 → 枚举规范值（抽取、确认编辑、LLM 输出归一都走此表）。
ENUM_VALUE_ALIASES: dict[str, dict[str, str]] = {
    "store_type": {
        "商场": "mall", "商场店": "mall", "购物中心": "mall", "综合体": "mall", "mall": "mall",
        "社区": "community", "社区店": "community", "小区": "community", "住宅区": "community",
        "community": "community",
        "街边": "street", "街边店": "street", "临街": "street", "临街店": "street",
        "街铺": "street", "路边店": "street", "street": "street",
    },
    "experience": {
        "首次": "first_time", "首次开店": "first_time", "第一次": "first_time",
        "第一次开店": "first_time", "新手": "first_time", "小白": "first_time",
        "没经验": "first_time", "没有经验": "first_time", "无经验": "first_time",
        "零基础": "first_time", "first_time": "first_time",
        "有经验": "experienced", "有开店经验": "experienced", "开过店": "experienced",
        "老手": "experienced", "experienced": "experienced",
    },
    "involvement": {
        "全职": "full_time", "自己看店": "full_time", "自己守店": "full_time",
        "本人全职在店": "full_time", "自己经营": "full_time", "full_time": "full_time",
        "兼职": "part_time", "兼职在店": "part_time", "家人看店": "part_time",
        "部分时间在店": "part_time", "part_time": "part_time",
        "托管": "managed", "托管经营": "managed", "委托管理": "managed",
        "managed": "managed",
    },
    "risk_preference": {
        "保守": "conservative", "稳健": "conservative", "求稳": "conservative",
        "保守型": "conservative", "conservative": "conservative",
        "均衡": "balanced", "适中": "balanced", "稳健均衡": "balanced",
        "平衡": "balanced", "balanced": "balanced",
        "激进": "aggressive", "进取": "aggressive", "激进型": "aggressive",
        "aggressive": "aggressive",
    },
}

#: 默认建议（suggest_defaults / next_question["default"] 用；一律先待确认）。
DEFAULT_FIELD_VALUES: dict[str, Any] = {
    "budget": 300000.0,
    "area_sqm": 40.0,
    "store_type": "community",
    "experience": "first_time",
    "involvement": "full_time",
    "risk_preference": "balanced",
}

#: 槽位取值 → CostParams 字段映射（confirmed_payload()["cost_params"]）。
COST_PARAM_FIELD_MAP: dict[str, str] = {
    "budget": "budget",
    "store_type": "store_type",
    "area_sqm": "store_area",
    "brand": "brand_name",
    "franchise_fee": "franchise_fee",
    "monthly_rent": "monthly_rent",
    "average_salary": "average_salary",
}

FIELD_UNITS: dict[str, str] = {
    "budget": "元",
    "franchise_fee": "元",
    "monthly_rent": "元/月",
    "average_salary": "元/月",
    "area_sqm": "㎡",
}


def slot_label(field_id: str) -> str:
    """槽位中文标签：contracts.SLOT_FIELDS → T4 自定义标签 → 原样回落。"""
    return SLOT_FIELDS.get(field_id) or CUSTOM_SLOT_LABELS.get(field_id) or field_id


def validate_slot_status(status: str) -> str:
    if status not in SLOT_STATUSES:
        raise RiaValidationError(
            f"槽位状态不合法：{status!r}，可选值为 {list(SLOT_STATUSES)}"
        )
    return status


# ---------------------------------------------------------------------------
# 数字解析（中文 / 阿拉伯 / 万 / 千 口语简写）
# ---------------------------------------------------------------------------

_CN_DIGITS: dict[str, int] = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS: dict[str, int] = {"十": 10, "百": 100, "千": 1000}
#: 「一万五」= 15000 这类口语省略：尾随数字的量级
_SHORTHAND_TAIL_UNITS: dict[str, float] = {"万": 1000.0, "千": 100.0, "百": 10.0}

UNIT_MULTIPLIERS: dict[str, float] = {
    "万元": 10000.0, "万块": 10000.0, "万": 10000.0,
    "千元": 1000.0, "千": 1000.0,
    "元": 1.0, "块钱": 1.0, "块": 1.0,
}
_AMOUNT_SUFFIXES: tuple[str, ...] = ("万元", "万块", "万元", "千元", "块钱", "万", "千", "元", "块")
_NUMBER_TOKEN = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+)"


def parse_number(token: Any) -> Optional[float]:
    """解析单个数字（阿拉伯数字或中文数字，不含单位换算）。

    支持「二十五」「两万五」「一万五」「三千五」「1.5」等写法；无法解析返回 None。
    """
    if token is None or isinstance(token, bool):
        return None
    if isinstance(token, (int, float)):
        return float(token)
    s = str(token).strip().replace(",", "").replace("，", "").replace(" ", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        pass
    # 口语省略：「一万五」/「两万五」/「三千五」/「一百五」
    m = re.fullmatch(r"(.+)([万千百])([一二两三四五六七八九])", s)
    if m:
        base = parse_number(m.group(1) + m.group(2))
        if base is not None:
            return base + _CN_DIGITS[m.group(3)] * _SHORTHAND_TAIL_UNITS[m.group(2)]
    total = 0.0
    section = 0.0
    number = 0.0
    seen = False
    for ch in s:
        if ch in _CN_DIGITS:
            number = float(_CN_DIGITS[ch])
            seen = True
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if number == 0:
                number = 1.0
            section += number * unit
            number = 0.0
            seen = True
        elif ch == "万":
            section += number
            total += (section if section else 1.0) * 10000.0
            section = 0.0
            number = 0.0
            seen = True
        elif ch == "亿":
            total = (total + section + number) * 100000000.0
            section = 0.0
            number = 0.0
            seen = True
        else:
            return None
    if not seen:
        return None
    return total + section + number


def parse_amount_text(text: Any, *, default_multiplier: float = 1.0) -> Optional[float]:
    """从文本中解析金额（支持 万/千/元/块 与「1万2」简写）。

    仅做单位归一（万→×10000），不做任何业务计算；解析不到返回 None。
    """
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return float(text) * default_multiplier
    s = str(text).strip().replace(",", "").replace("，", "").replace(" ", "")
    if not s:
        return None
    # 「1万2」= 12000（阿拉伯口语简写）
    m = re.fullmatch(r"(\d+(?:\.\d+)?)万([1-9])(?:[^\d]*)", s)
    if m:
        return float(m.group(1)) * 10000.0 + float(m.group(2)) * 1000.0
    # 纯中文数字整体（含「一万五千」「两万五」「二十万」）：先整体解析，
    # 避免把数字内部的「千」误当成后缀单位。
    val = parse_number(s)
    if val is not None:
        return val * default_multiplier
    # 后缀单位
    for suffix in _AMOUNT_SUFFIXES:
        if s.endswith(suffix):
            core = s[: -len(suffix)].rstrip("左右上下吧的预算")
            if suffix in ("万元", "万", "万块") and re.fullmatch(r"\d+(?:\.\d+)?万?[1-9]", core):
                m2 = re.fullmatch(r"(\d+(?:\.\d+)?)万([1-9])", core)
                if m2:
                    return float(m2.group(1)) * 10000.0 + float(m2.group(2)) * 1000.0
            val = parse_number(core)
            if val is not None:
                return val * UNIT_MULTIPLIERS[suffix]
    # 文本中第一个「数字 + 可选单位」
    m = re.search(rf"({_NUMBER_TOKEN})\s*(万元|万块|万|千元|千|元|块钱|块)?", s)
    if m:
        val = parse_number(m.group(1))
        if val is not None:
            return val * UNIT_MULTIPLIERS.get(m.group(2) or "", default_multiplier)
    return None


# ---------------------------------------------------------------------------
# 取值归一 / 校验 / 展示
# ---------------------------------------------------------------------------


def coerce_number(value: Any) -> Optional[float]:
    """把数值/数值字符串（支持 万 单位）转成 float；失败返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        return parse_amount_text(value)
    return None


def normalize_enum(field_id: str, value: Any) -> Optional[str]:
    """把枚举值（规范值或中文别名）归一到 contracts 枚举常量；失败返回 None。"""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw in ENUM_FIELDS.get(field_id, ()):
        return raw
    aliases = ENUM_VALUE_ALIASES.get(field_id, {})
    if raw in aliases:
        return aliases[raw]
    if raw.lower() in aliases:
        return aliases[raw.lower()]
    return None


def normalize_field_value(field_id: str, value: Any) -> Any:
    """归一 + 校验槽位取值；不合法抛 ``RiaValidationError``（中文消息）。"""
    label = slot_label(field_id)
    if value is None:
        raise RiaValidationError(f"「{label}」的取值不能为空")
    if field_id in MONEY_FIELDS:
        num = coerce_number(value)
        if num is None or num <= 0:
            raise RiaValidationError(f"「{label}」需要为正数，收到：{value!r}")
        return round(float(num), 2)
    if field_id == "area_sqm":
        num = coerce_number(value)
        if num is None or num <= 0:
            raise RiaValidationError(f"「{label}」需要为正数（单位：㎡），收到：{value!r}")
        return round(float(num), 2)
    if field_id in ENUM_FIELDS:
        norm = normalize_enum(field_id, value)
        if norm is None:
            options = "、".join(f"{v}（{ENUM_LABELS[field_id].get(v, v)}）" for v in ENUM_FIELDS[field_id])
            raise RiaValidationError(f"「{label}」取值不合法：{value!r}，可选值为 {options}")
        return norm
    if field_id in TEXT_FIELDS:
        text = str(value).strip()
        if not text:
            raise RiaValidationError(f"「{label}」不能为空")
        return text
    if field_id == "candidate_sites":
        items = value if isinstance(value, (list, tuple)) else [value]
        names = [str(x).strip() for x in items if str(x).strip()]
        if not names:
            raise RiaValidationError(f"「{label}」需要至少一个点位名称")
        return names
    if field_id == "reference_store":
        if isinstance(value, ReferenceStore):
            return value
        if isinstance(value, Mapping):
            return ReferenceStore.from_dict(value)
        raise RiaValidationError(f"「{label}」需要 ReferenceStore 或字典，收到：{type(value).__name__}")
    # 未注册的自定义 field_id：保持原值（非空）
    return value


def format_value(field_id: str, value: Any) -> str:
    """中文展示格式：金额（万元/元）、面积（㎡）、枚举标签、参考店摘要。"""
    if value is None:
        return "—"
    if field_id in MONEY_FIELDS:
        num = coerce_number(value)
        if num is None:
            return str(value)
        if abs(num) >= 10000:
            wan = num / 10000.0
            text = f"{wan:.2f}".rstrip("0").rstrip(".")
            return f"{text} 万元"
        return f"{num:,.0f} 元"
    if field_id == "area_sqm":
        num = coerce_number(value)
        if num is None:
            return str(value)
        return f"{num:g} ㎡"
    if field_id in ENUM_LABELS:
        return ENUM_LABELS[field_id].get(str(value), str(value))
    if field_id == "candidate_sites" and isinstance(value, (list, tuple)):
        return "、".join(str(x) for x in value)
    if field_id == "reference_store":
        ref = value if isinstance(value, ReferenceStore) else (
            ReferenceStore.from_dict(value) if isinstance(value, Mapping) else None
        )
        if ref is None:
            return str(value)
        parts: list[str] = []
        if ref.daily_customers is not None:
            parts.append(f"日客流 {ref.daily_customers:g} 人")
        if ref.average_order_value is not None:
            parts.append(f"客单价 {ref.average_order_value:g} 元")
        if ref.monthly_revenue is not None:
            parts.append(f"月营收 {format_value('budget', ref.monthly_revenue)}")
        if ref.monthly_rent is not None:
            parts.append(f"月租金 {format_value('monthly_rent', ref.monthly_rent)}")
        if ref.traffic_index is not None:
            parts.append(f"客流指数 {ref.traffic_index:g}")
        return "参考店（" + "，".join(parts or ["已记录"]) + "）"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


__all__ = [
    "CUSTOM_SLOT_LABELS",
    "SLOT_ORDER",
    "KEY_FIELD_ORDER",
    "KEY_FIELD_SET",
    "MONEY_FIELDS",
    "TEXT_FIELDS",
    "ENUM_FIELDS",
    "ENUM_LABELS",
    "ENUM_VALUE_ALIASES",
    "DEFAULT_FIELD_VALUES",
    "COST_PARAM_FIELD_MAP",
    "FIELD_UNITS",
    "UNIT_MULTIPLIERS",
    "slot_label",
    "validate_slot_status",
    "parse_number",
    "parse_amount_text",
    "coerce_number",
    "normalize_enum",
    "normalize_field_value",
    "format_value",
]
