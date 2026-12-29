"""餐饮开店选址与投资测算 Agent — 跨模块共享数据契约（T0 冻结）。

本模块**只依赖 Python 标准库**，任何模块（含系统 python）都可以安全 import。

冻结规则（见 并行开发计划.md 第 1 节）：
- 本文件只由 Lead 修改；子 Agent 不得自行修改。
- 需要新增/调整字段时，在 docs/notes/T#.md 写「接口变更申请」，交由 Lead 统一评估与广播。
- 所有跨模块数据结构都定义在这里；模块内部私有类型不要外泄。

序列化约定：
- 所有契约类继承 ``ContractBase``，提供 ``to_dict()`` / ``to_json()`` / ``from_dict()``。
- ``to_dict()`` 输出纯 JSON 结构（dataclass → dict，tuple/set → list）。
- ``from_dict()`` 对缺失的可选字段容错，用于方案库（SQLite/JSON）往返与测试夹具。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import datetime
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

__all__ = [
    # 异常
    "RiaError",
    "RiaValidationError",
    "RiaNotFoundError",
    "RiaUnavailableError",
    # 常量与标签
    "SourceKind",
    "SOURCE_KIND_LABELS",
    "STORE_TYPES",
    "STORE_TYPE_LABELS",
    "EXPERIENCE_VALUES",
    "EXPERIENCE_LABELS",
    "INVOLVEMENT_VALUES",
    "INVOLVEMENT_LABELS",
    "RISK_VALUES",
    "RISK_LABELS",
    "SLOT_STATUSES",
    "SLOT_STATUS_LABELS",
    "SEVERITY_LABELS",
    "PLAN_VERSION_STATUSES",
    "DAY_TYPES",
    "DAY_TYPE_LABELS",
    "REACH_MODES",
    "SLOT_FIELDS",
    "DEMOGRAPHIC_KEYS",
    "COMPETITION_KEYS",
    "COST_PARAM_GROUPS",
    "COST_PARAM_LABELS",
    # 工具
    "now_iso",
    "to_plain",
    # 契约类型
    "SourceRef",
    "RangeValue",
    "Assumption",
    "ReferenceStore",
    "UserProfile",
    "SiteSpec",
    "SiteSnapshot",
    "RevenueEstimate",
    "CostItem",
    "ScenarioResult",
    "SensitivityPoint",
    "TornadoItem",
    "CostParams",
    "CalcResult",
    "Slot",
    "Confirmation",
    "PlanDraft",
    "PlanVersion",
    "ComparisonColumn",
    "ComparisonRow",
    "ComparisonResult",
    "AppliedRule",
    "RiskItem",
    "ProfileRuleOutcome",
    "ReportSection",
    "ReportData",
    # SiteSnapshot 容错访问器
    "snapshot_traffic_index",
    "snapshot_day_traffic",
    "snapshot_walk_area_km2",
    "snapshot_reach_area_km2",
    "snapshot_competition_count",
    "snapshot_competition_density",
    "snapshot_demographic",
]


# ===========================================================================
# 0. 异常
# ===========================================================================


class RiaError(Exception):
    """项目统一异常基类。"""


class RiaValidationError(RiaError, ValueError):
    """输入 / 参数校验失败。消息必须是中文可读的。"""


class RiaNotFoundError(RiaError, LookupError):
    """请求的方案 / 版本 / 记录不存在。"""


class RiaUnavailableError(RiaError, RuntimeError):
    """外部依赖（MCP / LLM / 外部 API）不可用或未配置。"""


# ===========================================================================
# 1. 枚举式字符串常量与中文标签
# ===========================================================================

SourceKind = Literal["user", "public", "mcp", "benchmark", "assumption"]

SOURCE_KIND_LABELS: dict[str, str] = {
    "user": "用户输入",
    "public": "公开资料",
    "mcp": "位置数据（MCP）",
    "benchmark": "行业基准",
    "assumption": "模型假设",
}
_SOURCE_KINDS = tuple(SOURCE_KIND_LABELS.keys())

STORE_TYPES: tuple[str, ...] = ("mall", "community", "street")
STORE_TYPE_LABELS: dict[str, str] = {
    "mall": "商场店",
    "community": "社区店",
    "street": "街边店",
}

EXPERIENCE_VALUES: tuple[str, ...] = ("first_time", "experienced")
EXPERIENCE_LABELS: dict[str, str] = {
    "first_time": "首次开店",
    "experienced": "有开店经验",
}

INVOLVEMENT_VALUES: tuple[str, ...] = ("full_time", "part_time", "managed")
INVOLVEMENT_LABELS: dict[str, str] = {
    "full_time": "本人全职在店",
    "part_time": "兼职在店",
    "managed": "托管经营",
}

RISK_VALUES: tuple[str, ...] = ("conservative", "balanced", "aggressive")
RISK_LABELS: dict[str, str] = {
    "conservative": "保守",
    "balanced": "均衡",
    "aggressive": "进取",
}

SLOT_STATUSES: tuple[str, ...] = (
    "missing",
    "ai_inferred_unconfirmed",
    "user_provided",
    "confirmed",
)
SLOT_STATUS_LABELS: dict[str, str] = {
    "missing": "缺失",
    "ai_inferred_unconfirmed": "AI 推断待确认",
    "user_provided": "用户已填写",
    "confirmed": "已确认",
}

SEVERITY_LABELS: dict[str, str] = {"high": "高", "medium": "中", "low": "低"}

PLAN_VERSION_STATUSES: tuple[str, ...] = ("draft", "confirmed", "applied")

DAY_TYPES: tuple[str, ...] = ("workday", "weekend", "holiday")
DAY_TYPE_LABELS: dict[str, str] = {
    "workday": "工作日",
    "weekend": "周末",
    "holiday": "节假日",
}

REACH_MODES: tuple[str, ...] = ("walk", "bike", "drive")
REACH_MODE_LABELS: dict[str, str] = {"walk": "步行", "bike": "骑行", "drive": "驾车"}

#: 对话槽位规范 field_id → 中文标签。
#: 前 10 项覆盖赛题要求的 8 类信息（城市商圈 / 品类品牌 / 店型面积 / 预算 / 经验 /
#: 在店程度 / 风险偏好 / 成本线索）。T4 可追加自定义 field_id（自带 label）。
SLOT_FIELDS: dict[str, str] = {
    "city": "城市",
    "business_district": "商圈/区域",
    "category": "品类",
    "brand": "品牌",
    "store_type": "店型",
    "area_sqm": "面积（㎡）",
    "budget": "总预算（元）",
    "experience": "经营经验",
    "involvement": "在店程度",
    "risk_preference": "风险偏好",
    "franchise_fee": "加盟费（元）",
    "monthly_rent": "月租金（元/月）",
    "average_salary": "人均月薪（元/月）",
}

#: SiteSnapshot.demographics / visitor_profile 的规范键（T2 生产 → T3/T6/T7 消费）。
#: 说明：所有「指数」均为相对指数，**不是人数**；占比为 0~1 的小数。
DEMOGRAPHIC_KEYS: tuple[str, ...] = (
    "uv_index",                    # 客群规模指数（原 uv；相对指数，不是人数）
    "stats_type",                  # "home" 常驻 / "visit" 到访
    "age_distribution",            # {"25-29": 0.18, ...} 占比
    "gender_distribution",         # {"male": 0.48, "female": 0.52}
    "consumption_level",           # 消费水平分布 {"high": .., "mid": .., "low": ..}
    "dining_consumption_level",    # 餐饮消费水平分布（T3 用于客单价微调）
    "dining_preference",           # 餐饮偏好分布（品类占比）
    "tgi",                         # 目标群体指数（1.0=城市基准，非百分比）
    "resident_ratio",              # 居住人口占比（可选）
    "work_ratio",                  # 工作人口占比（可选）
    "raw_metrics",                 # 其余未归一化指标（原样保留）
)

#: SiteSnapshot.competition 的规范键。
COMPETITION_KEYS: tuple[str, ...] = (
    "category_code",        # 餐饮分类代码（可选）
    "category_name",        # 分类中文名（可选）
    "radius_m",             # 统计半径（米）
    "count",                # 同类点位数量（int）
    "density_per_km2",      # 密度（个/km²）
    "items",                # 点位明细 list[dict]：name/brand/address/distance_m/location/type
    "items_truncated",      # bool：明细是否被截断（原生有 200 条上限）
    "queried_count",        # 底层实际查询到的数量（可选）
)

#: CostParams 字段分组（T7 表单分组 / T6 报告分组）。
COST_PARAM_GROUPS: dict[str, list[str]] = {
    "基础信息": ["brand_name", "store_type", "store_area", "employees", "budget"],
    "一次性投入": [
        "franchise_fee",
        "deposit_months",
        "transfer_fee",
        "decoration_cost_per_sqm",
        "equipment_cost",
        "initial_material_cost",
        "design_fee",
        "training_fee",
        "license_fee",
        "opening_marketing_cost",
        "software_system_cost",
        "other_initial_cost",
        "franchise_deposit",
        "working_capital",
    ],
    "月度经营": [
        "monthly_rent",
        "average_salary",
        "daily_customers",
        "average_order_value",
        "material_cost_ratio",
        "monthly_utilities",
        "monthly_other_cost",
        "tax_rate",
        "platform_commission_rate",
        "franchise_royalty_rate",
        "monthly_marketing",
        "monthly_maintenance",
        "monthly_packaging",
        "monthly_insurance",
        "monthly_manager_cost",
    ],
    "经营节奏": [
        "operating_days_per_month",
        "ramp_months",
        "ramp_start_ratio",
        "ramp_curve",
        "depreciation_months",
        "depreciable_asset_keys",
    ],
    "情景参数": [
        "optimistic_traffic_multiplier",
        "optimistic_material_delta",
        "pessimistic_traffic_multiplier",
        "pessimistic_material_delta",
    ],
    "扩展": ["extras"],
}

#: CostParams 字段中文标签（含单位）。
COST_PARAM_LABELS: dict[str, str] = {
    "brand_name": "品牌名称",
    "store_type": "店型",
    "store_area": "面积（㎡）",
    "employees": "员工数（人）",
    "budget": "总预算（元）",
    "franchise_fee": "加盟费（元）",
    "monthly_rent": "月租金（元/月）",
    "deposit_months": "押金月数（月）",
    "decoration_cost_per_sqm": "装修单价（元/㎡）",
    "equipment_cost": "设备购置（元）",
    "initial_material_cost": "首批物料（元）",
    "other_initial_cost": "其他一次性（元）",
    "transfer_fee": "转让费（元）",
    "franchise_deposit": "加盟保证金/履约金（元）",
    "design_fee": "设计费（元）",
    "training_fee": "培训费（元）",
    "license_fee": "办证费（元）",
    "opening_marketing_cost": "开业营销（元）",
    "software_system_cost": "软件系统（元）",
    "working_capital": "流动资金（元）",
    "average_salary": "人均月薪（元/月）",
    "daily_customers": "日客流（人/日）",
    "average_order_value": "客单价（元/人）",
    "material_cost_ratio": "食材成本率（0~1）",
    "monthly_utilities": "水电燃气（元/月）",
    "monthly_other_cost": "其他月度（元/月）",
    "tax_rate": "税费及附加率（占营收）",
    "monthly_marketing": "营销推广（元/月）",
    "platform_commission_rate": "平台佣金率（占营收）",
    "monthly_maintenance": "维修保养（元/月）",
    "monthly_packaging": "包装耗材（元/月）",
    "monthly_insurance": "保险（元/月）",
    "monthly_manager_cost": "店长/托管费（元/月）",
    "franchise_royalty_rate": "品牌权益金率（占营收）",
    "operating_days_per_month": "营业天数（天/月）",
    "ramp_months": "爬坡期月数（月）",
    "ramp_start_ratio": "爬坡首月系数（0~1）",
    "ramp_curve": "爬坡月度系数序列",
    "depreciation_months": "折旧摊销年限（月，0=不计）",
    "depreciable_asset_keys": "折旧资产项",
    "optimistic_traffic_multiplier": "乐观客流系数",
    "optimistic_material_delta": "乐观食材率变动",
    "pessimistic_traffic_multiplier": "悲观客流系数",
    "pessimistic_material_delta": "悲观食材率变动",
    "extras": "扩展字段",
}


# ===========================================================================
# 2. 序列化工具
# ===========================================================================


def now_iso() -> str:
    """当前本地时间 ISO 字符串（秒精度，带时区）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def to_plain(value: Any) -> Any:
    """把任意契约对象/容器递归转换为纯 JSON 结构。"""
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {str(k): to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_plain(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    return str(value)


class ContractBase:
    """所有跨模块契约的基类：统一序列化 / 反序列化约定。"""

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None):  # pragma: no cover - 由子类覆盖
        raise NotImplementedError


def _d(data: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return data if isinstance(data, Mapping) else {}


def _opt_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _opt_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _strict_int(value: Any, field_name: str, *, minimum: Optional[int] = None) -> Optional[int]:
    """整数字段严格转换：非整数（如 3.5）抛中文校验错误，不静默截断。

    对应 docs/notes/T1.md 的接口变更申请（CostParams.from_dict 不应把 3.5 变成 3）。
    """
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise RiaValidationError(f"字段 {field_name} 必须为整数，收到布尔值")
    num = _opt_float(value)
    if num is None or not float(num).is_integer():
        raise RiaValidationError(f"字段 {field_name} 必须为整数，收到 {value!r}")
    out = int(num)
    if minimum is not None and out < minimum:
        raise RiaValidationError(f"字段 {field_name} 不能小于 {minimum}，收到 {out}")
    return out


def _opt_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    return str(value)


def _as_source(value: Any) -> Optional["SourceRef"]:
    if value is None:
        return None
    if isinstance(value, SourceRef):
        return value
    if isinstance(value, Mapping):
        return SourceRef.from_dict(value)
    return None


def _as_sources(values: Any) -> list["SourceRef"]:
    out: list[SourceRef] = []
    if isinstance(values, Iterable) and not isinstance(values, (str, bytes, Mapping)):
        for v in values:
            src = _as_source(v)
            if src is not None:
                out.append(src)
    return out


def _as_range(value: Any) -> Optional["RangeValue"]:
    if value is None:
        return None
    if isinstance(value, RangeValue):
        return value
    if isinstance(value, Mapping):
        return RangeValue.from_dict(value)
    return None


def _as_assumptions(values: Any) -> list["Assumption"]:
    out: list[Assumption] = []
    if isinstance(values, Iterable) and not isinstance(values, (str, bytes, Mapping)):
        for v in values:
            if isinstance(v, Assumption):
                out.append(v)
            elif isinstance(v, Mapping):
                out.append(Assumption.from_dict(v))
    return out


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


# ===========================================================================
# 3. 来源、区间、假设
# ===========================================================================


@dataclass
class SourceRef(ContractBase):
    """数据/参数来源引用。每个数字都应能追溯到一条 SourceRef。

    kind:
      - user       用户输入
      - public     公开资料（需带 url / retrieved_at）
      - mcp        位置数据（工具名 tool + 统计月份 month + 参数 params）
      - benchmark  行业/品类基准
      - assumption 模型假设
    is_mock=True 表示这是离线示例数据（不是真实 MCP 返回），UI/报告必须显著标注。
    """

    kind: str = "assumption"
    label: str = ""
    url: Optional[str] = None
    retrieved_at: Optional[str] = None
    month: Optional[str] = None
    tool: Optional[str] = None
    params: dict[str, Any] = field(default_factory=dict)
    note: Optional[str] = None
    is_mock: bool = False

    def __post_init__(self) -> None:
        if self.kind not in _SOURCE_KINDS:
            raise RiaValidationError(
                f"来源类型不合法：{self.kind!r}，可选值为 {list(_SOURCE_KINDS)}"
            )
        if not self.label:
            self.label = SOURCE_KIND_LABELS.get(self.kind, self.kind)

    # ---- 便捷构造 ----
    @classmethod
    def user(cls, label: str = "用户输入", **kw: Any) -> "SourceRef":
        return cls(kind="user", label=label, **kw)

    @classmethod
    def assumption(cls, label: str = "模型假设", **kw: Any) -> "SourceRef":
        return cls(kind="assumption", label=label, **kw)

    @classmethod
    def benchmark(
        cls, label: str = "行业基准", url: Optional[str] = None, **kw: Any
    ) -> "SourceRef":
        kw.setdefault("retrieved_at", now_iso())
        return cls(kind="benchmark", label=label, url=url, **kw)

    @classmethod
    def public(
        cls, label: str = "公开资料", url: Optional[str] = None, **kw: Any
    ) -> "SourceRef":
        kw.setdefault("retrieved_at", now_iso())
        return cls(kind="public", label=label, url=url, **kw)

    @classmethod
    def mcp(
        cls,
        tool: str,
        month: Optional[str] = None,
        label: str = "",
        is_mock: bool = False,
        **kw: Any,
    ) -> "SourceRef":
        kw.setdefault("retrieved_at", now_iso())
        return cls(
            kind="mcp",
            label=label or (f"{tool}（示例数据）" if is_mock else tool),
            tool=tool,
            month=month,
            is_mock=is_mock,
            **kw,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "label": self.label,
            "url": self.url,
            "retrieved_at": self.retrieved_at,
            "month": self.month,
            "tool": self.tool,
            "params": to_plain(self.params),
            "note": self.note,
            "is_mock": self.is_mock,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "SourceRef":
        d = _d(data)
        return cls(
            kind=str(d.get("kind", "assumption")),
            label=str(d.get("label", "") or ""),
            url=_opt_str(d.get("url")),
            retrieved_at=_opt_str(d.get("retrieved_at")),
            month=_opt_str(d.get("month")),
            tool=_opt_str(d.get("tool")),
            params=_as_dict(d.get("params")),
            note=_opt_str(d.get("note")),
            is_mock=bool(d.get("is_mock", False)),
        )


@dataclass
class RangeValue(ContractBase):
    """带单位的低/中/高区间值；校验 low ≤ base ≤ high。"""

    low: float
    base: float
    high: float
    unit: str = ""
    source: Optional[SourceRef] = None
    note: str = ""

    def __post_init__(self) -> None:
        try:
            self.low = float(self.low)
            self.base = float(self.base)
            self.high = float(self.high)
        except (TypeError, ValueError) as exc:  # pragma: no cover - 防御
            raise RiaValidationError(f"区间数值非法：{exc}") from exc
        tol = 1e-9 * max(1.0, abs(self.low), abs(self.base), abs(self.high))
        if not (self.low - tol <= self.base <= self.high + tol):
            raise RiaValidationError(
                "区间非法：必须满足 low ≤ base ≤ high，"
                f"收到 low={self.low}、base={self.base}、high={self.high}"
            )

    def levels(self) -> dict[str, float]:
        """返回低/中/高三档字典。"""
        return {"low": self.low, "base": self.base, "high": self.high}

    def pick(self, level: str = "base") -> float:
        if level not in ("low", "base", "high"):
            raise RiaValidationError(f"区间档位不合法：{level!r}，可选 low/base/high")
        return float(getattr(self, level))

    def to_dict(self) -> dict[str, Any]:
        return {
            "low": self.low,
            "base": self.base,
            "high": self.high,
            "unit": self.unit,
            "source": self.source.to_dict() if self.source else None,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "RangeValue":
        d = _d(data)
        return cls(
            low=float(d.get("low", 0.0)),
            base=float(d.get("base", 0.0)),
            high=float(d.get("high", 0.0)),
            unit=str(d.get("unit", "")),
            source=_as_source(d.get("source")),
            note=str(d.get("note", "")),
        )


@dataclass
class Assumption(ContractBase):
    """一条可追溯的假设/口径说明（每条必须带 SourceRef）。"""

    text: str = ""
    source: SourceRef = field(default_factory=lambda: SourceRef.assumption("模型假设"))
    field: str = ""
    value: Any = None
    unit: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        if self.source is None:
            self.source = SourceRef.assumption("模型假设")
        elif isinstance(self.source, Mapping):
            self.source = SourceRef.from_dict(self.source)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "source": self.source.to_dict(),
            "field": self.field,
            "value": to_plain(self.value),
            "unit": self.unit,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "Assumption":
        d = _d(data)
        src = _as_source(d.get("source")) or SourceRef.assumption("模型假设")
        return cls(
            text=str(d.get("text", "")),
            source=src,
            field=str(d.get("field", "")),
            value=d.get("value"),
            unit=str(d.get("unit", "")),
            note=str(d.get("note", "")),
        )


# ===========================================================================
# 4. 用户画像与点位
# ===========================================================================


@dataclass
class ReferenceStore(ContractBase):
    """参考店（同品牌/同品类）校准信息。

    daily_customers + traffic_index 同时给出时，可换算「每单位指数对应进店客流」。
    """

    daily_customers: Optional[float] = None
    traffic_index: Optional[float] = None
    average_order_value: Optional[float] = None
    monthly_revenue: Optional[float] = None
    monthly_rent: Optional[float] = None
    store_name: str = ""
    city: str = ""
    month: Optional[str] = None
    source: Optional[SourceRef] = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "daily_customers": self.daily_customers,
            "traffic_index": self.traffic_index,
            "average_order_value": self.average_order_value,
            "monthly_revenue": self.monthly_revenue,
            "monthly_rent": self.monthly_rent,
            "store_name": self.store_name,
            "city": self.city,
            "month": self.month,
            "source": self.source.to_dict() if self.source else None,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "ReferenceStore":
        d = _d(data)
        return cls(
            daily_customers=_opt_float(d.get("daily_customers")),
            traffic_index=_opt_float(d.get("traffic_index")),
            average_order_value=_opt_float(d.get("average_order_value")),
            monthly_revenue=_opt_float(d.get("monthly_revenue")),
            monthly_rent=_opt_float(d.get("monthly_rent")),
            store_name=str(d.get("store_name", "") or ""),
            city=str(d.get("city", "") or ""),
            month=_opt_str(d.get("month")),
            source=_as_source(d.get("source")),
            note=str(d.get("note", "") or ""),
        )


@dataclass
class UserProfile(ContractBase):
    """用户画像（由 T4 对话收集，T3/T6/T7 消费）。

    枚举字段取值见本模块常量：
      store_type: mall/community/street
      experience: first_time/experienced
      involvement: full_time/part_time/managed
      risk_preference: conservative/balanced/aggressive
    未收集到的字段保持 None。
    """

    budget: Optional[float] = None
    city: Optional[str] = None
    business_district: Optional[str] = None
    category: Optional[str] = None
    brand: Optional[str] = None
    store_type: Optional[str] = None
    area_sqm: Optional[float] = None
    experience: Optional[str] = None
    involvement: Optional[str] = None
    risk_preference: Optional[str] = None
    franchise_fee: Optional[float] = None
    monthly_rent: Optional[float] = None
    average_salary: Optional[float] = None
    reference_store: Optional[ReferenceStore] = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "budget": self.budget,
            "city": self.city,
            "business_district": self.business_district,
            "category": self.category,
            "brand": self.brand,
            "store_type": self.store_type,
            "area_sqm": self.area_sqm,
            "experience": self.experience,
            "involvement": self.involvement,
            "risk_preference": self.risk_preference,
            "franchise_fee": self.franchise_fee,
            "monthly_rent": self.monthly_rent,
            "average_salary": self.average_salary,
            "reference_store": (
                self.reference_store.to_dict() if self.reference_store else None
            ),
            "extra": to_plain(self.extra),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "UserProfile":
        d = _d(data)
        ref = d.get("reference_store")
        if isinstance(ref, ReferenceStore):
            ref_obj: Optional[ReferenceStore] = ref
        elif isinstance(ref, Mapping):
            ref_obj = ReferenceStore.from_dict(ref)
        else:
            ref_obj = None
        return cls(
            budget=_opt_float(d.get("budget")),
            city=_opt_str(d.get("city")),
            business_district=_opt_str(d.get("business_district")),
            category=_opt_str(d.get("category")),
            brand=_opt_str(d.get("brand")),
            store_type=_opt_str(d.get("store_type")),
            area_sqm=_opt_float(d.get("area_sqm")),
            experience=_opt_str(d.get("experience")),
            involvement=_opt_str(d.get("involvement")),
            risk_preference=_opt_str(d.get("risk_preference")),
            franchise_fee=_opt_float(d.get("franchise_fee")),
            monthly_rent=_opt_float(d.get("monthly_rent")),
            average_salary=_opt_float(d.get("average_salary")),
            reference_store=ref_obj,
            extra=_as_dict(d.get("extra")),
        )


@dataclass
class SiteSpec(ContractBase):
    """候选点位定义（地址解析 / AOI / 围栏 / 统计月份）。"""

    id: str
    name: str = ""
    type: str = "community"          # mall / community / street
    address: str = ""
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    aoi_id: Optional[str] = None
    adcode: Optional[str] = None
    radius_m: Optional[float] = None
    wkt: Optional[str] = None
    month: Optional[str] = None      # 统计月份 YYYYMM
    city: Optional[str] = None
    business_district: Optional[str] = None
    is_mock: bool = False
    source: Optional[SourceRef] = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def lon_lat(self) -> Optional[tuple[float, float]]:
        if self.longitude is None or self.latitude is None:
            return None
        return (float(self.longitude), float(self.latitude))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "address": self.address,
            "longitude": self.longitude,
            "latitude": self.latitude,
            "aoi_id": self.aoi_id,
            "adcode": self.adcode,
            "radius_m": self.radius_m,
            "wkt": self.wkt,
            "month": self.month,
            "city": self.city,
            "business_district": self.business_district,
            "is_mock": self.is_mock,
            "source": self.source.to_dict() if self.source else None,
            "extra": to_plain(self.extra),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "SiteSpec":
        d = _d(data)
        return cls(
            id=str(d.get("id", "") or ""),
            name=str(d.get("name", "") or ""),
            type=str(d.get("type", "community") or "community"),
            address=str(d.get("address", "") or ""),
            longitude=_opt_float(d.get("longitude")),
            latitude=_opt_float(d.get("latitude")),
            aoi_id=_opt_str(d.get("aoi_id")),
            adcode=_opt_str(d.get("adcode")),
            radius_m=_opt_float(d.get("radius_m")),
            wkt=_opt_str(d.get("wkt")),
            month=_opt_str(d.get("month")),
            city=_opt_str(d.get("city")),
            business_district=_opt_str(d.get("business_district")),
            is_mock=bool(d.get("is_mock", False)),
            source=_as_source(d.get("source")),
            extra=_as_dict(d.get("extra")),
        )


@dataclass
class SiteSnapshot(ContractBase):
    """点位数据快照（T2 生产 → T3/T6/T7 消费）。

    规范化子结构（T2 必须按此填写；其余原始返回放 raw）：
      - demographics / visitor_profile 的规范键见 DEMOGRAPHIC_KEYS：
          uv_index（相对指数，不是人数）、stats_type、age_distribution、
          gender_distribution、consumption_level、dining_consumption_level、
          dining_preference、tgi、resident_ratio、work_ratio、raw_metrics
      - daily_traffic: {"workday": 指数, "weekend": 指数, "holiday": 指数}（月均天级指数）
      - hourly_traffic: {"0".."23": 指数}（月均小时级指数；键为小时字符串）
      - competition: 规范键见 COMPETITION_KEYS
          {"category_code", "category_name", "radius_m", "count", "density_per_km2",
           "items": [...], "items_truncated", "queried_count"}
      - reach: {"walk": {"10": 面积km², "15": 面积km²}, "bike": {...}, "drive": {...},
                "summary": {"walk_area_km2": ..., "walk_minutes": ...}}
      - sources: 每个 MCP 工具/参数的 SourceRef（mock 时 is_mock=True）
      - raw: 原始响应（缓存/溯源用，允许任意结构）
      - is_mock: 是否示例数据（mock 模式必须为 True）

    ⚠️ 所有「指数」均为相对指数，非人数、非实时；UI/报告必须标注。
    """

    site: SiteSpec = field(default_factory=lambda: SiteSpec(id="unknown", name="未命名点位"))
    demographics: dict[str, Any] = field(default_factory=dict)
    visitor_profile: dict[str, Any] = field(default_factory=dict)
    daily_traffic: dict[str, float] = field(default_factory=dict)
    hourly_traffic: dict[str, float] = field(default_factory=dict)
    competition: dict[str, Any] = field(default_factory=dict)
    reach: dict[str, Any] = field(default_factory=dict)
    sources: list[SourceRef] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    is_mock: bool = False
    month: Optional[str] = None
    warnings: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "site": self.site.to_dict(),
            "demographics": to_plain(self.demographics),
            "visitor_profile": to_plain(self.visitor_profile),
            "daily_traffic": to_plain(self.daily_traffic),
            "hourly_traffic": to_plain(self.hourly_traffic),
            "competition": to_plain(self.competition),
            "reach": to_plain(self.reach),
            "sources": [s.to_dict() for s in self.sources],
            "raw": to_plain(self.raw),
            "is_mock": self.is_mock,
            "month": self.month,
            "warnings": list(self.warnings),
            "extra": to_plain(self.extra),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "SiteSnapshot":
        d = _d(data)
        site_raw = d.get("site")
        if isinstance(site_raw, SiteSpec):
            site = site_raw
        elif isinstance(site_raw, Mapping):
            site = SiteSpec.from_dict(site_raw)
        else:
            site = SiteSpec(id="unknown", name="未命名点位")
        return cls(
            site=site,
            demographics=_as_dict(d.get("demographics")),
            visitor_profile=_as_dict(d.get("visitor_profile")),
            daily_traffic={
                str(k): float(v)
                for k, v in _as_dict(d.get("daily_traffic")).items()
                if _opt_float(v) is not None
            },
            hourly_traffic={
                str(k): float(v)
                for k, v in _as_dict(d.get("hourly_traffic")).items()
                if _opt_float(v) is not None
            },
            competition=_as_dict(d.get("competition")),
            reach=_as_dict(d.get("reach")),
            sources=_as_sources(d.get("sources")),
            raw=_as_dict(d.get("raw")),
            is_mock=bool(d.get("is_mock", False)),
            month=_opt_str(d.get("month")),
            warnings=[str(w) for w in d.get("warnings", []) or []],
            extra=_as_dict(d.get("extra")),
        )


# ---- SiteSnapshot 容错访问器（T3/T6/T7 统一用这些读取，避免猜结构）----


def _numeric(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    if isinstance(value, Mapping):
        for key in ("value", "index", "uv", "area_km2", "count"):
            if key in value:
                got = _numeric(value[key])
                if got is not None:
                    return got
    return None


def snapshot_traffic_index(snapshot: SiteSnapshot) -> Optional[float]:
    """客流指数代表值：daily_traffic 各日型均值；无则回落到 uv_index。"""
    vals = [_numeric(v) for v in (snapshot.daily_traffic or {}).values()]
    vals = [v for v in vals if v is not None]
    if vals:
        return sum(vals) / len(vals)
    for container in (snapshot.visitor_profile, snapshot.demographics):
        for key in ("uv_index", "visitor_uv_index", "resident_uv_index"):
            got = _numeric((container or {}).get(key))
            if got is not None:
                return got
    return None


def snapshot_day_traffic(snapshot: SiteSnapshot, day_type: str = "workday") -> Optional[float]:
    """某日型的月均天级客流指数。"""
    raw = (snapshot.daily_traffic or {}).get(day_type)
    got = _numeric(raw)
    if got is not None:
        return got
    # 容错：允许中文键或大小写差异
    aliases = {"workday": ("工作日", "weekday"), "weekend": ("周末",), "holiday": ("节假日",)}
    for alias in aliases.get(day_type, ()):
        got = _numeric((snapshot.daily_traffic or {}).get(alias))
        if got is not None:
            return got
    return None


def snapshot_reach_area_km2(
    snapshot: SiteSnapshot, mode: str = "walk", minutes: float = 15
) -> Optional[float]:
    """可达圈覆盖面积（km²）。minutes 为分钟数；缺失时取最接近的较大档位。"""
    reach = snapshot.reach or {}
    block = reach.get(mode)
    if isinstance(block, Mapping):
        direct_keys = [str(minutes), str(int(minutes)) if float(minutes).is_integer() else str(minutes)]
        for key in direct_keys:
            if key in block:
                got = _numeric(block[key])
                if got is not None:
                    return got
        # {"minutes": 15, "area_km2": 1.77} 形式
        if "area_km2" in block:
            got = _numeric(block.get("area_km2"))
            if got is not None:
                return got
        # 按分钟键挑选最接近的档位
        candidates: list[tuple[float, float]] = []
        for key, val in block.items():
            k = _numeric(key)
            v = _numeric(val)
            if k is not None and v is not None:
                candidates.append((k, v))
        if candidates:
            candidates.sort()
            for k, v in candidates:
                if k >= float(minutes):
                    return v
            return candidates[-1][1]
    got = _numeric(block)
    if got is not None:
        return got
    summary = reach.get("summary")
    if isinstance(summary, Mapping):
        for key in (f"{mode}_area_km2", f"{mode}_area"):
            got = _numeric(summary.get(key))
            if got is not None:
                return got
    return None


def snapshot_walk_area_km2(snapshot: SiteSnapshot, minutes: float = 15) -> Optional[float]:
    """步行可达圈覆盖面积（km²）。"""
    return snapshot_reach_area_km2(snapshot, mode="walk", minutes=minutes)


def snapshot_competition_count(snapshot: SiteSnapshot) -> Optional[int]:
    """同类点位数量（int）。"""
    got = _numeric((snapshot.competition or {}).get("count"))
    return int(got) if got is not None else None


def snapshot_competition_density(snapshot: SiteSnapshot) -> Optional[float]:
    """同类点位密度（个/km²）。缺失时若 count 与 radius_m 存在则按圆面积估算。"""
    comp = snapshot.competition or {}
    got = _numeric(comp.get("density_per_km2"))
    if got is not None:
        return got
    count = _numeric(comp.get("count"))
    radius_m = _numeric(comp.get("radius_m"))
    if count is not None and radius_m is not None and radius_m > 0:
        import math

        area_km2 = math.pi * (radius_m / 1000.0) ** 2
        if area_km2 > 0:
            return count / area_km2
    return None


def snapshot_demographic(snapshot: SiteSnapshot, key: str, default: Any = None) -> Any:
    """读取客群指标：先 demographics 后 visitor_profile。"""
    if key in (snapshot.demographics or {}):
        return snapshot.demographics[key]
    if key in (snapshot.visitor_profile or {}):
        return snapshot.visitor_profile[key]
    return default


# ===========================================================================
# 5. 营收预估（T3 → T1/T6/T7）
# ===========================================================================


@dataclass
class RevenueEstimate(ContractBase):
    """位置驱动的经营假设输出（T3 生产）。

    - daily_customers / average_order_value / monthly_revenue 必填，均为区间值
    - calibration: reference_store（参考店校准）/ category_benchmark（品类基准×相对热度）
      / uncalibrated（未校准，必须有 warning）
    - assumptions 每条带 SourceRef；sources 汇总本估算用到的所有来源
    """

    daily_customers: RangeValue
    average_order_value: RangeValue
    monthly_revenue: RangeValue
    capture_rate: Optional[RangeValue] = None
    competition_adjustment: Optional[RangeValue] = None
    reach_adjustment: Optional[RangeValue] = None
    relative_heat: Optional[RangeValue] = None
    calibration: str = "uncalibrated"
    calibration_note: str = ""
    assumptions: list[Assumption] = field(default_factory=list)
    sources: list[SourceRef] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    site_id: Optional[str] = None
    site_name: Optional[str] = None
    month: Optional[str] = None
    is_mock: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_financial_inputs(self) -> dict[str, dict[str, float]]:
        """供 T1 计算引擎消费的参数区间（低/中/高）。

        返回::

            {
              "daily_customers": {"low": .., "base": .., "high": ..},
              "average_order_value": {"low": .., "base": .., "high": ..},
              "monthly_revenue": {"low": .., "base": .., "high": ..},
            }
        """
        return {
            "daily_customers": self.daily_customers.levels(),
            "average_order_value": self.average_order_value.levels(),
            "monthly_revenue": self.monthly_revenue.levels(),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "daily_customers": self.daily_customers.to_dict(),
            "average_order_value": self.average_order_value.to_dict(),
            "monthly_revenue": self.monthly_revenue.to_dict(),
            "capture_rate": self.capture_rate.to_dict() if self.capture_rate else None,
            "competition_adjustment": (
                self.competition_adjustment.to_dict() if self.competition_adjustment else None
            ),
            "reach_adjustment": (
                self.reach_adjustment.to_dict() if self.reach_adjustment else None
            ),
            "relative_heat": self.relative_heat.to_dict() if self.relative_heat else None,
            "calibration": self.calibration,
            "calibration_note": self.calibration_note,
            "assumptions": [a.to_dict() for a in self.assumptions],
            "sources": [s.to_dict() for s in self.sources],
            "warnings": list(self.warnings),
            "site_id": self.site_id,
            "site_name": self.site_name,
            "month": self.month,
            "is_mock": self.is_mock,
            "extra": to_plain(self.extra),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "RevenueEstimate":
        d = _d(data)

        def _need_range(key: str) -> RangeValue:
            rv = _as_range(d.get(key))
            if rv is None:
                raise RiaValidationError(f"RevenueEstimate 缺少必填区间字段：{key}")
            return rv

        return cls(
            daily_customers=_need_range("daily_customers"),
            average_order_value=_need_range("average_order_value"),
            monthly_revenue=_need_range("monthly_revenue"),
            capture_rate=_as_range(d.get("capture_rate")),
            competition_adjustment=_as_range(d.get("competition_adjustment")),
            reach_adjustment=_as_range(d.get("reach_adjustment")),
            relative_heat=_as_range(d.get("relative_heat")),
            calibration=str(d.get("calibration", "uncalibrated")),
            calibration_note=str(d.get("calibration_note", "") or ""),
            assumptions=_as_assumptions(d.get("assumptions")),
            sources=_as_sources(d.get("sources")),
            warnings=[str(w) for w in d.get("warnings", []) or []],
            site_id=_opt_str(d.get("site_id")),
            site_name=_opt_str(d.get("site_name")),
            month=_opt_str(d.get("month")),
            is_mock=bool(d.get("is_mock", False)),
            extra=_as_dict(d.get("extra")),
        )


# ===========================================================================
# 6. 成本参数与计算结果（T1 → T5/T6/T7）
# ===========================================================================


@dataclass
class CostParams(ContractBase):
    """测算参数（T1 引擎 / T3 模型 / T6 画像规则 / T7 表单 共用）。

    ⚠️ 本数据容器**不做业务校验**（校验由 T1 引擎负责，抛 RiaValidationError 中文消息）。
    旧 API 基线：仅前 6 + 月度 5 项成本非零，其余默认值都保持 0 或等价基线，
    从而 ``make_legacy_params()``（T1 提供）可复现 0.4 节默认结果。
    """

    # ---- 基础信息 ----
    brand_name: str = ""
    store_type: str = ""                 # mall / community / street / ""
    store_area: float = 0.0              # 面积（㎡）
    employees: int = 0                   # 员工数（人）

    # ---- 一次性投入（元）----
    franchise_fee: float = 0.0
    monthly_rent: float = 0.0            # 月租金（元/月）
    deposit_months: int = 0              # 押金月数
    decoration_cost_per_sqm: float = 0.0  # 装修单价（元/㎡）
    equipment_cost: float = 0.0
    initial_material_cost: float = 0.0
    other_initial_cost: float = 0.0
    transfer_fee: float = 0.0
    franchise_deposit: float = 0.0
    design_fee: float = 0.0
    training_fee: float = 0.0
    license_fee: float = 0.0
    opening_marketing_cost: float = 0.0
    software_system_cost: float = 0.0
    working_capital: float = 0.0

    # ---- 月度经营 ----
    average_salary: float = 0.0
    daily_customers: float = 0.0
    average_order_value: float = 0.0
    material_cost_ratio: float = 0.35
    monthly_utilities: float = 0.0
    monthly_other_cost: float = 0.0
    tax_rate: float = 0.0
    monthly_marketing: float = 0.0
    platform_commission_rate: float = 0.0
    monthly_maintenance: float = 0.0
    monthly_packaging: float = 0.0
    monthly_insurance: float = 0.0
    monthly_manager_cost: float = 0.0
    franchise_royalty_rate: float = 0.0

    # ---- 经营节奏 ----
    operating_days_per_month: float = 30.0
    ramp_months: int = 0                 # 0 = 不启用爬坡
    ramp_start_ratio: float = 0.6
    ramp_curve: list[float] = field(default_factory=list)
    depreciation_months: int = 0          # 0 = 不计折旧摊销
    depreciable_asset_keys: list[str] = field(default_factory=list)

    # ---- 三情景参数（默认值即旧 API 基线：客流 ×1.2/1.0/×0.8，食材率 ∓0.02）----
    optimistic_traffic_multiplier: float = 1.2
    optimistic_material_delta: float = -0.02
    pessimistic_traffic_multiplier: float = 0.8
    pessimistic_material_delta: float = 0.02

    # ---- 预算 ----
    budget: Optional[float] = None

    # ---- 扩展 ----
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = {}
        for f in fields(self):
            out[f.name] = to_plain(getattr(self, f.name))
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "CostParams":
        d = _d(data)
        kw: dict[str, Any] = {}
        str_fields = {"brand_name", "store_type"}
        int_fields = {
            "employees": 0,
            "deposit_months": 0,
            "ramp_months": 0,
            "depreciation_months": 0,
        }
        float_fields = {
            "store_area", "franchise_fee", "monthly_rent", "decoration_cost_per_sqm",
            "equipment_cost", "initial_material_cost", "other_initial_cost", "transfer_fee",
            "franchise_deposit", "design_fee", "training_fee", "license_fee",
            "opening_marketing_cost", "software_system_cost", "working_capital",
            "average_salary", "daily_customers", "average_order_value", "material_cost_ratio",
            "monthly_utilities", "monthly_other_cost", "tax_rate", "monthly_marketing",
            "platform_commission_rate", "monthly_maintenance", "monthly_packaging",
            "monthly_insurance", "monthly_manager_cost", "franchise_royalty_rate",
            "operating_days_per_month", "ramp_start_ratio",
            "optimistic_traffic_multiplier", "optimistic_material_delta",
            "pessimistic_traffic_multiplier", "pessimistic_material_delta",
        }
        for name in str_fields:
            if name in d and d[name] is not None:
                kw[name] = str(d[name])
        for name, minimum in int_fields.items():
            if name in d and d[name] is not None:
                v = _strict_int(d[name], name, minimum=minimum)
                if v is not None:
                    kw[name] = v
        for name in float_fields:
            if name in d and d[name] is not None:
                v = _opt_float(d[name])
                if v is not None:
                    kw[name] = v
        if "budget" in d:
            kw["budget"] = _opt_float(d.get("budget"))
        if "ramp_curve" in d:
            kw["ramp_curve"] = [
                float(x) for x in (d.get("ramp_curve") or []) if _opt_float(x) is not None
            ]
        if "depreciable_asset_keys" in d:
            kw["depreciable_asset_keys"] = [str(x) for x in (d.get("depreciable_asset_keys") or [])]
        if "extras" in d:
            kw["extras"] = _as_dict(d.get("extras"))
        return cls(**kw)


@dataclass
class CostItem(ContractBase):
    """成本明细条目（初始投入 / 月度成本）。"""

    key: str
    label: str = ""
    amount: float = 0.0
    category: str = ""            # "initial" / "monthly"
    group: str = ""               # 可选分组（如「一次性投入」「月度经营」）
    source: Optional[SourceRef] = None
    note: str = ""
    is_recurring: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "amount": self.amount,
            "category": self.category,
            "group": self.group,
            "source": self.source.to_dict() if self.source else None,
            "note": self.note,
            "is_recurring": self.is_recurring,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "CostItem":
        d = _d(data)
        return cls(
            key=str(d.get("key", "")),
            label=str(d.get("label", "")),
            amount=float(d.get("amount", 0.0) or 0.0),
            category=str(d.get("category", "")),
            group=str(d.get("group", "")),
            source=_as_source(d.get("source")),
            note=str(d.get("note", "")),
            is_recurring=bool(d.get("is_recurring", False)),
        )


@dataclass
class ScenarioResult(ContractBase):
    """单个情景（乐观/中性/悲观）结果。"""

    name: str                           # optimistic / neutral / pessimistic
    label: str = ""                     # 中文标签
    daily_customers: float = 0.0
    monthly_revenue: float = 0.0
    monthly_total_cost: float = 0.0
    monthly_net_profit: float = 0.0
    payback_months: Optional[float] = None
    cumulative_payback_month: Optional[float] = None
    break_even_daily_customers: Optional[float] = None
    assumptions: dict[str, Any] = field(default_factory=dict)
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "daily_customers": self.daily_customers,
            "monthly_revenue": self.monthly_revenue,
            "monthly_total_cost": self.monthly_total_cost,
            "monthly_net_profit": self.monthly_net_profit,
            "payback_months": self.payback_months,
            "cumulative_payback_month": self.cumulative_payback_month,
            "break_even_daily_customers": self.break_even_daily_customers,
            "assumptions": to_plain(self.assumptions),
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "ScenarioResult":
        d = _d(data)
        return cls(
            name=str(d.get("name", "")),
            label=str(d.get("label", "")),
            daily_customers=float(d.get("daily_customers", 0.0) or 0.0),
            monthly_revenue=float(d.get("monthly_revenue", 0.0) or 0.0),
            monthly_total_cost=float(d.get("monthly_total_cost", 0.0) or 0.0),
            monthly_net_profit=float(d.get("monthly_net_profit", 0.0) or 0.0),
            payback_months=_opt_float(d.get("payback_months")),
            cumulative_payback_month=_opt_float(d.get("cumulative_payback_month")),
            break_even_daily_customers=_opt_float(d.get("break_even_daily_customers")),
            assumptions=_as_dict(d.get("assumptions")),
            note=str(d.get("note", "")),
        )


@dataclass
class SensitivityPoint(ContractBase):
    """单因素敏感性表格的一行（因子 × 档位 → 结果）。"""

    factor: str                         # 因子键，如 daily_customers / rent / material_cost_ratio
    factor_label: str = ""              # 中文名，如「日客流」
    value: float = 0.0                  # 该档位的因子绝对值
    monthly_revenue: float = 0.0
    monthly_net_profit: float = 0.0
    payback_months: Optional[float] = None
    break_even_daily_customers: Optional[float] = None
    is_base: bool = False
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "factor": self.factor,
            "factor_label": self.factor_label,
            "value": self.value,
            "monthly_revenue": self.monthly_revenue,
            "monthly_net_profit": self.monthly_net_profit,
            "payback_months": self.payback_months,
            "break_even_daily_customers": self.break_even_daily_customers,
            "is_base": self.is_base,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "SensitivityPoint":
        d = _d(data)
        return cls(
            factor=str(d.get("factor", "")),
            factor_label=str(d.get("factor_label", "")),
            value=float(d.get("value", 0.0) or 0.0),
            monthly_revenue=float(d.get("monthly_revenue", 0.0) or 0.0),
            monthly_net_profit=float(d.get("monthly_net_profit", 0.0) or 0.0),
            payback_months=_opt_float(d.get("payback_months")),
            break_even_daily_customers=_opt_float(d.get("break_even_daily_customers")),
            is_base=bool(d.get("is_base", False)),
            note=str(d.get("note", "")),
        )


@dataclass
class TornadoItem(ContractBase):
    """龙卷风图一行：单因子从低档到高档对目标指标的影响。

    target_metric 可取 "monthly_net_profit" / "payback_months" /
    "break_even_daily_customers"。缺失（如不可回本）时对应字段为 None。
    swing 为可排序的摆幅（|high_target - low_target|，None 按不可回本处理由 T1 约定）。
    """

    factor: str
    factor_label: str = ""
    low_value: float = 0.0
    high_value: float = 0.0
    base_value: float = 0.0
    target_metric: str = "monthly_net_profit"
    low_target: Optional[float] = None
    high_target: Optional[float] = None
    base_target: Optional[float] = None
    low_profit: Optional[float] = None
    high_profit: Optional[float] = None
    low_break_even_daily_customers: Optional[float] = None
    high_break_even_daily_customers: Optional[float] = None
    swing: Optional[float] = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "factor": self.factor,
            "factor_label": self.factor_label,
            "low_value": self.low_value,
            "high_value": self.high_value,
            "base_value": self.base_value,
            "target_metric": self.target_metric,
            "low_target": self.low_target,
            "high_target": self.high_target,
            "base_target": self.base_target,
            "low_profit": self.low_profit,
            "high_profit": self.high_profit,
            "low_break_even_daily_customers": self.low_break_even_daily_customers,
            "high_break_even_daily_customers": self.high_break_even_daily_customers,
            "swing": self.swing,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "TornadoItem":
        d = _d(data)
        return cls(
            factor=str(d.get("factor", "")),
            factor_label=str(d.get("factor_label", "")),
            low_value=float(d.get("low_value", 0.0) or 0.0),
            high_value=float(d.get("high_value", 0.0) or 0.0),
            base_value=float(d.get("base_value", 0.0) or 0.0),
            target_metric=str(d.get("target_metric", "monthly_net_profit")),
            low_target=_opt_float(d.get("low_target")),
            high_target=_opt_float(d.get("high_target")),
            base_target=_opt_float(d.get("base_target")),
            low_profit=_opt_float(d.get("low_profit")),
            high_profit=_opt_float(d.get("high_profit")),
            low_break_even_daily_customers=_opt_float(d.get("low_break_even_daily_customers")),
            high_break_even_daily_customers=_opt_float(d.get("high_break_even_daily_customers")),
            swing=_opt_float(d.get("swing")),
            note=str(d.get("note", "")),
        )


@dataclass
class CalcResult(ContractBase):
    """测算结果（T1 生产 → T5 快照 / T6 报告 / T7 界面）。

    口径说明：
      - monthly_* 为「稳态月」（不含爬坡影响）的基准值，旧 API 兼容。
      - payback_months 为静态回本 = 初始投入 ÷ 稳态月净利（旧口径）；
        cumulative_payback_month 为累计净现金流转正的月份（含爬坡期，若启用）；
        净利始终为负时二者为 None，并在 payback_note / warnings 给出中文说明。
      - monthly_revenue_range / monthly_net_profit_range / payback_months_range
        为区间输入（T3 RevenueEstimate）进入时的低/中/高结果，可为 None。
    """

    # ---- 关键指标（顶层标量，供 T5/T6/T7 直接读取）----
    total_initial_investment: float = 0.0
    monthly_revenue: float = 0.0
    monthly_total_cost: float = 0.0
    monthly_net_profit: float = 0.0
    profit_margin: float = 0.0
    payback_months: Optional[float] = None
    payback_note: str = ""
    cumulative_payback_month: Optional[float] = None
    monthly_roi: Optional[float] = None
    annual_roi: Optional[float] = None
    break_even_daily_customers: Optional[float] = None
    break_even_daily_customers_rounded: Optional[int] = None
    break_even_monthly_revenue: Optional[float] = None
    fixed_monthly_costs: float = 0.0

    # ---- 明细 ----
    initial_investment_items: list[CostItem] = field(default_factory=list)
    monthly_cost_items: list[CostItem] = field(default_factory=list)

    # ---- 区间（可选）----
    monthly_revenue_range: Optional[RangeValue] = None
    monthly_net_profit_range: Optional[RangeValue] = None
    payback_months_range: Optional[RangeValue] = None

    # ---- 情景（键：optimistic / neutral / pessimistic）----
    scenarios: dict[str, ScenarioResult] = field(default_factory=dict)

    # ---- 敏感性 ----
    sensitivity: list[SensitivityPoint] = field(default_factory=list)
    tornado: list[TornadoItem] = field(default_factory=list)

    # ---- 预算评估 ----
    budget: Optional[float] = None
    budget_status: Optional[str] = None      # "within" / "over"
    budget_remaining: Optional[float] = None
    budget_exceeded: Optional[float] = None

    # ---- 元信息 ----
    params_snapshot: dict[str, Any] = field(default_factory=dict)
    ramp: list[float] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sources: list[SourceRef] = field(default_factory=list)

    # ---- 便捷访问 ----
    def get_scenario(self, name: str) -> Optional[ScenarioResult]:
        """按 optimistic/neutral/pessimistic（容忍首字母大写与中文）取情景结果。"""
        if not self.scenarios:
            return None
        aliases = {
            "optimistic": "optimistic", "乐观": "optimistic",
            "neutral": "neutral", "中性": "neutral", "base": "neutral",
            "pessimistic": "pessimistic", "悲观": "pessimistic",
        }
        key = aliases.get(str(name).strip().lower(), aliases.get(str(name).strip(), str(name)))
        if key in self.scenarios:
            return self.scenarios[key]
        for k, v in self.scenarios.items():
            if aliases.get(str(k).strip().lower(), k) == key:
                return v
        return None

    def initial_item(self, key: str) -> Optional[CostItem]:
        for item in self.initial_investment_items:
            if item.key == key:
                return item
        return None

    def monthly_item(self, key: str) -> Optional[CostItem]:
        for item in self.monthly_cost_items:
            if item.key == key:
                return item
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_initial_investment": self.total_initial_investment,
            "monthly_revenue": self.monthly_revenue,
            "monthly_total_cost": self.monthly_total_cost,
            "monthly_net_profit": self.monthly_net_profit,
            "profit_margin": self.profit_margin,
            "payback_months": self.payback_months,
            "payback_note": self.payback_note,
            "cumulative_payback_month": self.cumulative_payback_month,
            "monthly_roi": self.monthly_roi,
            "annual_roi": self.annual_roi,
            "break_even_daily_customers": self.break_even_daily_customers,
            "break_even_daily_customers_rounded": self.break_even_daily_customers_rounded,
            "break_even_monthly_revenue": self.break_even_monthly_revenue,
            "fixed_monthly_costs": self.fixed_monthly_costs,
            "initial_investment_items": [i.to_dict() for i in self.initial_investment_items],
            "monthly_cost_items": [i.to_dict() for i in self.monthly_cost_items],
            "monthly_revenue_range": (
                self.monthly_revenue_range.to_dict() if self.monthly_revenue_range else None
            ),
            "monthly_net_profit_range": (
                self.monthly_net_profit_range.to_dict() if self.monthly_net_profit_range else None
            ),
            "payback_months_range": (
                self.payback_months_range.to_dict() if self.payback_months_range else None
            ),
            "scenarios": {k: v.to_dict() for k, v in self.scenarios.items()},
            "sensitivity": [s.to_dict() for s in self.sensitivity],
            "tornado": [t.to_dict() for t in self.tornado],
            "budget": self.budget,
            "budget_status": self.budget_status,
            "budget_remaining": self.budget_remaining,
            "budget_exceeded": self.budget_exceeded,
            "params_snapshot": to_plain(self.params_snapshot),
            "ramp": list(self.ramp),
            "warnings": list(self.warnings),
            "sources": [s.to_dict() for s in self.sources],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "CalcResult":
        d = _d(data)
        scenarios_raw = _as_dict(d.get("scenarios"))
        scenarios: dict[str, ScenarioResult] = {}
        for k, v in scenarios_raw.items():
            if isinstance(v, ScenarioResult):
                scenarios[str(k)] = v
            elif isinstance(v, Mapping):
                scenarios[str(k)] = ScenarioResult.from_dict(v)
        return cls(
            total_initial_investment=float(d.get("total_initial_investment", 0.0) or 0.0),
            monthly_revenue=float(d.get("monthly_revenue", 0.0) or 0.0),
            monthly_total_cost=float(d.get("monthly_total_cost", 0.0) or 0.0),
            monthly_net_profit=float(d.get("monthly_net_profit", 0.0) or 0.0),
            profit_margin=float(d.get("profit_margin", 0.0) or 0.0),
            payback_months=_opt_float(d.get("payback_months")),
            payback_note=str(d.get("payback_note", "") or ""),
            cumulative_payback_month=_opt_float(d.get("cumulative_payback_month")),
            monthly_roi=_opt_float(d.get("monthly_roi")),
            annual_roi=_opt_float(d.get("annual_roi")),
            break_even_daily_customers=_opt_float(d.get("break_even_daily_customers")),
            break_even_daily_customers_rounded=_opt_int(
                d.get("break_even_daily_customers_rounded")
            ),
            break_even_monthly_revenue=_opt_float(d.get("break_even_monthly_revenue")),
            fixed_monthly_costs=float(d.get("fixed_monthly_costs", 0.0) or 0.0),
            initial_investment_items=[
                i if isinstance(i, CostItem) else CostItem.from_dict(i)
                for i in (d.get("initial_investment_items") or [])
            ],
            monthly_cost_items=[
                i if isinstance(i, CostItem) else CostItem.from_dict(i)
                for i in (d.get("monthly_cost_items") or [])
            ],
            monthly_revenue_range=_as_range(d.get("monthly_revenue_range")),
            monthly_net_profit_range=_as_range(d.get("monthly_net_profit_range")),
            payback_months_range=_as_range(d.get("payback_months_range")),
            scenarios=scenarios,
            sensitivity=[
                s if isinstance(s, SensitivityPoint) else SensitivityPoint.from_dict(s)
                for s in (d.get("sensitivity") or [])
            ],
            tornado=[
                t if isinstance(t, TornadoItem) else TornadoItem.from_dict(t)
                for t in (d.get("tornado") or [])
            ],
            budget=_opt_float(d.get("budget")),
            budget_status=_opt_str(d.get("budget_status")),
            budget_remaining=_opt_float(d.get("budget_remaining")),
            budget_exceeded=_opt_float(d.get("budget_exceeded")),
            params_snapshot=_as_dict(d.get("params_snapshot")),
            ramp=[float(x) for x in (d.get("ramp") or []) if _opt_float(x) is not None],
            warnings=[str(w) for w in (d.get("warnings") or [])],
            sources=_as_sources(d.get("sources")),
        )


# ===========================================================================
# 7. 方案、版本与确认（T4/T5/T7）
# ===========================================================================


@dataclass
class Slot(ContractBase):
    """对话槽位：值 + 来源 + 确认状态。"""

    field_id: str
    label: str = ""
    value: Any = None
    source: Optional[SourceRef] = None
    status: str = "missing"        # missing / ai_inferred_unconfirmed / user_provided / confirmed
    updated_at: Optional[str] = None
    note: str = ""

    def __post_init__(self) -> None:
        if self.status not in SLOT_STATUSES:
            raise RiaValidationError(
                f"槽位状态不合法：{self.status!r}，可选值为 {list(SLOT_STATUSES)}"
            )
        if not self.label:
            self.label = SLOT_FIELDS.get(self.field_id, self.field_id)

    @property
    def is_confirmed(self) -> bool:
        return self.status == "confirmed"

    @property
    def is_filled(self) -> bool:
        return self.value is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_id": self.field_id,
            "label": self.label,
            "value": to_plain(self.value),
            "source": self.source.to_dict() if self.source else None,
            "status": self.status,
            "updated_at": self.updated_at,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "Slot":
        d = _d(data)
        return cls(
            field_id=str(d.get("field_id", "")),
            label=str(d.get("label", "") or ""),
            value=d.get("value"),
            source=_as_source(d.get("source")),
            status=str(d.get("status", "missing") or "missing"),
            updated_at=_opt_str(d.get("updated_at")),
            note=str(d.get("note", "") or ""),
        )


@dataclass
class Confirmation(ContractBase):
    """一次用户确认 / 编辑 / 拒绝 / 应用操作的审计记录。"""

    field_id: str = ""
    action: str = "confirm"        # confirm / edit / reject / apply
    timestamp: str = field(default_factory=now_iso)
    version_id: str = ""
    old_value: Any = None
    new_value: Any = None
    actor: str = "user"
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_id": self.field_id,
            "action": self.action,
            "timestamp": self.timestamp,
            "version_id": self.version_id,
            "old_value": to_plain(self.old_value),
            "new_value": to_plain(self.new_value),
            "actor": self.actor,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "Confirmation":
        d = _d(data)
        return cls(
            field_id=str(d.get("field_id", "")),
            action=str(d.get("action", "confirm")),
            timestamp=str(d.get("timestamp", "") or now_iso()),
            version_id=str(d.get("version_id", "")),
            old_value=d.get("old_value"),
            new_value=d.get("new_value"),
            actor=str(d.get("actor", "user")),
            note=str(d.get("note", "")),
        )


@dataclass
class PlanDraft(ContractBase):
    """方案草稿（T4 对话产出 / T7 编辑 / T5 保存为版本）。"""

    plan_id: Optional[str] = None
    name: str = ""
    profile: UserProfile = field(default_factory=UserProfile)
    slots: dict[str, Slot] = field(default_factory=dict)
    sites: list[SiteSpec] = field(default_factory=list)
    selected_site: Optional[SiteSpec] = None
    snapshot: Optional[SiteSnapshot] = None
    params: Optional[CostParams] = None
    revenue: Optional[RevenueEstimate] = None
    calc: Optional[CalcResult] = None
    assumptions: list[Assumption] = field(default_factory=list)
    confirmations: list[Confirmation] = field(default_factory=list)
    version_id: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "name": self.name,
            "profile": self.profile.to_dict(),
            "slots": {k: v.to_dict() for k, v in self.slots.items()},
            "sites": [s.to_dict() for s in self.sites],
            "selected_site": self.selected_site.to_dict() if self.selected_site else None,
            "snapshot": self.snapshot.to_dict() if self.snapshot else None,
            "params": self.params.to_dict() if self.params else None,
            "revenue": self.revenue.to_dict() if self.revenue else None,
            "calc": self.calc.to_dict() if self.calc else None,
            "assumptions": [a.to_dict() for a in self.assumptions],
            "confirmations": [c.to_dict() for c in self.confirmations],
            "version_id": self.version_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "notes": self.notes,
            "extra": to_plain(self.extra),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "PlanDraft":
        d = _d(data)
        profile = d.get("profile")
        slots_raw = _as_dict(d.get("slots"))
        params_raw = d.get("params")
        snapshot_raw = d.get("snapshot")
        selected = d.get("selected_site")
        return cls(
            plan_id=_opt_str(d.get("plan_id")),
            name=str(d.get("name", "") or ""),
            profile=profile if isinstance(profile, UserProfile) else UserProfile.from_dict(profile),
            slots={
                str(k): (v if isinstance(v, Slot) else Slot.from_dict(v))
                for k, v in slots_raw.items()
            },
            sites=[
                s if isinstance(s, SiteSpec) else SiteSpec.from_dict(s)
                for s in (d.get("sites") or [])
            ],
            selected_site=(
                selected
                if isinstance(selected, SiteSpec)
                else (SiteSpec.from_dict(selected) if isinstance(selected, Mapping) else None)
            ),
            snapshot=(
                snapshot_raw
                if isinstance(snapshot_raw, SiteSnapshot)
                else (SiteSnapshot.from_dict(snapshot_raw) if isinstance(snapshot_raw, Mapping) else None)
            ),
            params=(
                params_raw
                if isinstance(params_raw, CostParams)
                else (CostParams.from_dict(params_raw) if isinstance(params_raw, Mapping) else None)
            ),
            revenue=_as_revenue(d.get("revenue")),
            calc=_as_calc(d.get("calc")),
            assumptions=_as_assumptions(d.get("assumptions")),
            confirmations=[
                c if isinstance(c, Confirmation) else Confirmation.from_dict(c)
                for c in (d.get("confirmations") or [])
            ],
            version_id=_opt_str(d.get("version_id")),
            created_at=str(d.get("created_at", "") or ""),
            updated_at=str(d.get("updated_at", "") or ""),
            notes=str(d.get("notes", "") or ""),
            extra=_as_dict(d.get("extra")),
        )


@dataclass
class PlanVersion(ContractBase):
    """已保存的方案版本（T5 持久化，T6 报告输入，T7 版本历史）。

    version_id 唯一；version_no 在同一 plan 内从 1 递增；
    parent_version_id 指向回退/复制来源；status ∈ draft / confirmed / applied。
    """

    version_id: str
    plan_id: str
    version_no: int = 1
    label: str = ""
    parent_version_id: Optional[str] = None
    status: str = "draft"
    profile: UserProfile = field(default_factory=UserProfile)
    site: Optional[SiteSpec] = None
    candidate_sites: list[SiteSpec] = field(default_factory=list)
    snapshot: Optional[SiteSnapshot] = None
    params: Optional[CostParams] = None
    assumptions: list[Assumption] = field(default_factory=list)
    revenue: Optional[RevenueEstimate] = None
    calc: Optional[CalcResult] = None
    confirmations: list[Confirmation] = field(default_factory=list)
    created_at: str = ""
    applied_at: Optional[str] = None
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_confirmed(self) -> bool:
        return self.status in ("confirmed", "applied")

    @property
    def display_name(self) -> str:
        base = self.label or f"版本 v{self.version_no}"
        return base

    def to_dict(self) -> dict[str, Any]:
        return {
            "version_id": self.version_id,
            "plan_id": self.plan_id,
            "version_no": self.version_no,
            "label": self.label,
            "parent_version_id": self.parent_version_id,
            "status": self.status,
            "profile": self.profile.to_dict(),
            "site": self.site.to_dict() if self.site else None,
            "candidate_sites": [s.to_dict() for s in self.candidate_sites],
            "snapshot": self.snapshot.to_dict() if self.snapshot else None,
            "params": self.params.to_dict() if self.params else None,
            "assumptions": [a.to_dict() for a in self.assumptions],
            "revenue": self.revenue.to_dict() if self.revenue else None,
            "calc": self.calc.to_dict() if self.calc else None,
            "confirmations": [c.to_dict() for c in self.confirmations],
            "created_at": self.created_at,
            "applied_at": self.applied_at,
            "notes": self.notes,
            "extra": to_plain(self.extra),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "PlanVersion":
        d = _d(data)
        profile = d.get("profile")
        site_raw = d.get("site")
        snapshot_raw = d.get("snapshot")
        params_raw = d.get("params")
        return cls(
            version_id=str(d.get("version_id", "")),
            plan_id=str(d.get("plan_id", "")),
            version_no=int(d.get("version_no", 1) or 1),
            label=str(d.get("label", "") or ""),
            parent_version_id=_opt_str(d.get("parent_version_id")),
            status=str(d.get("status", "draft") or "draft"),
            profile=profile if isinstance(profile, UserProfile) else UserProfile.from_dict(profile),
            site=(
                site_raw
                if isinstance(site_raw, SiteSpec)
                else (SiteSpec.from_dict(site_raw) if isinstance(site_raw, Mapping) else None)
            ),
            candidate_sites=[
                s if isinstance(s, SiteSpec) else SiteSpec.from_dict(s)
                for s in (d.get("candidate_sites") or [])
            ],
            snapshot=(
                snapshot_raw
                if isinstance(snapshot_raw, SiteSnapshot)
                else (SiteSnapshot.from_dict(snapshot_raw) if isinstance(snapshot_raw, Mapping) else None)
            ),
            params=(
                params_raw
                if isinstance(params_raw, CostParams)
                else (CostParams.from_dict(params_raw) if isinstance(params_raw, Mapping) else None)
            ),
            assumptions=_as_assumptions(d.get("assumptions")),
            revenue=_as_revenue(d.get("revenue")),
            calc=_as_calc(d.get("calc")),
            confirmations=[
                c if isinstance(c, Confirmation) else Confirmation.from_dict(c)
                for c in (d.get("confirmations") or [])
            ],
            created_at=str(d.get("created_at", "") or ""),
            applied_at=_opt_str(d.get("applied_at")),
            notes=str(d.get("notes", "") or ""),
            extra=_as_dict(d.get("extra")),
        )


def _as_revenue(value: Any) -> Optional[RevenueEstimate]:
    if value is None:
        return None
    if isinstance(value, RevenueEstimate):
        return value
    if isinstance(value, Mapping) and value:
        return RevenueEstimate.from_dict(value)
    return None


def _as_calc(value: Any) -> Optional[CalcResult]:
    if value is None:
        return None
    if isinstance(value, CalcResult):
        return value
    if isinstance(value, Mapping) and value:
        return CalcResult.from_dict(value)
    return None


# ===========================================================================
# 8. 多方案对比（T5 → T6/T7）
# ===========================================================================


@dataclass
class ComparisonColumn(ContractBase):
    """对比表的一列（一个方案/版本）。"""

    id: str
    label: str = ""
    plan_id: str = ""
    version_id: str = ""
    plan_name: str = ""
    version_no: Optional[int] = None
    created_at: str = ""
    is_baseline: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "plan_id": self.plan_id,
            "version_id": self.version_id,
            "plan_name": self.plan_name,
            "version_no": self.version_no,
            "created_at": self.created_at,
            "is_baseline": self.is_baseline,
            "meta": to_plain(self.meta),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "ComparisonColumn":
        d = _d(data)
        return cls(
            id=str(d.get("id", "")),
            label=str(d.get("label", "")),
            plan_id=str(d.get("plan_id", "")),
            version_id=str(d.get("version_id", "")),
            plan_name=str(d.get("plan_name", "")),
            version_no=_opt_int(d.get("version_no")),
            created_at=str(d.get("created_at", "")),
            is_baseline=bool(d.get("is_baseline", False)),
            meta=_as_dict(d.get("meta")),
        )


@dataclass
class ComparisonRow(ContractBase):
    """对比表的一行（一个指标）。values 与 ComparisonResult.columns 对齐。

    values 元素可能是 float / str / RangeValue / None（例如回本为 None 表示不可回本）。
    delta_vs_baseline 为与 baseline 列同口径的差值（数值型指标才有，否则 None）。
    """

    key: str
    label: str = ""
    values: list[Any] = field(default_factory=list)
    unit: str = ""
    delta_vs_baseline: list[Optional[float]] = field(default_factory=list)
    kind: str = "number"           # number / range / text / list
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "values": [
                v.to_dict() if isinstance(v, RangeValue) else to_plain(v) for v in self.values
            ],
            "unit": self.unit,
            "delta_vs_baseline": list(self.delta_vs_baseline),
            "kind": self.kind,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "ComparisonRow":
        d = _d(data)
        values: list[Any] = []
        for v in d.get("values") or []:
            if isinstance(v, Mapping) and {"low", "base", "high"} <= set(v.keys()):
                values.append(RangeValue.from_dict(v))
            else:
                values.append(v)
        deltas = d.get("delta_vs_baseline") or []
        return cls(
            key=str(d.get("key", "")),
            label=str(d.get("label", "")),
            values=values,
            unit=str(d.get("unit", "")),
            delta_vs_baseline=[_opt_float(x) for x in deltas],
            kind=str(d.get("kind", "number")),
            note=str(d.get("note", "")),
        )


@dataclass
class ComparisonResult(ContractBase):
    """多方案/多版本对比结果。rows 顺序即展示顺序；baseline_index 默认 0。"""

    columns: list[ComparisonColumn] = field(default_factory=list)
    rows: list[ComparisonRow] = field(default_factory=list)
    baseline_index: int = 0
    highlights: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    generated_at: str = ""

    def get_row(self, key: str) -> Optional[ComparisonRow]:
        for row in self.rows:
            if row.key == key:
                return row
        return None

    def get_column(self, col_id: str) -> Optional[ComparisonColumn]:
        for col in self.columns:
            if col.id == col_id:
                return col
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "columns": [c.to_dict() for c in self.columns],
            "rows": [r.to_dict() for r in self.rows],
            "baseline_index": self.baseline_index,
            "highlights": list(self.highlights),
            "warnings": list(self.warnings),
            "generated_at": self.generated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "ComparisonResult":
        d = _d(data)
        return cls(
            columns=[
                c if isinstance(c, ComparisonColumn) else ComparisonColumn.from_dict(c)
                for c in (d.get("columns") or [])
            ],
            rows=[
                r if isinstance(r, ComparisonRow) else ComparisonRow.from_dict(r)
                for r in (d.get("rows") or [])
            ],
            baseline_index=int(d.get("baseline_index", 0) or 0),
            highlights=[str(h) for h in (d.get("highlights") or [])],
            warnings=[str(w) for w in (d.get("warnings") or [])],
            generated_at=str(d.get("generated_at", "") or ""),
        )


# ===========================================================================
# 9. 画像规则、风险、报告（T6 → T7）
# ===========================================================================


@dataclass
class AppliedRule(ContractBase):
    """画像/规则调整记录：规则名、影响字段、前后值、理由。"""

    rule: str
    label: str = ""
    field: str = ""
    before: Any = None
    after: Any = None
    reason: str = ""
    severity: str = ""
    source: Optional[SourceRef] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "label": self.label,
            "field": self.field,
            "before": to_plain(self.before),
            "after": to_plain(self.after),
            "reason": self.reason,
            "severity": self.severity,
            "source": self.source.to_dict() if self.source else None,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "AppliedRule":
        d = _d(data)
        return cls(
            rule=str(d.get("rule", "")),
            label=str(d.get("label", "")),
            field=str(d.get("field", "")),
            before=d.get("before"),
            after=d.get("after"),
            reason=str(d.get("reason", "")),
            severity=str(d.get("severity", "")),
            source=_as_source(d.get("source")),
        )


@dataclass
class RiskItem(ContractBase):
    """一条风险提示：code、严重级、证据、说明、核实建议。"""

    code: str
    title: str = ""
    severity: str = "medium"        # high / medium / low
    evidence: str = ""
    message: str = ""
    suggestion: str = ""
    value: Any = None
    source: Optional[SourceRef] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "title": self.title,
            "severity": self.severity,
            "evidence": self.evidence,
            "message": self.message,
            "suggestion": self.suggestion,
            "value": to_plain(self.value),
            "source": self.source.to_dict() if self.source else None,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "RiskItem":
        d = _d(data)
        return cls(
            code=str(d.get("code", "")),
            title=str(d.get("title", "")),
            severity=str(d.get("severity", "medium")),
            evidence=str(d.get("evidence", "")),
            message=str(d.get("message", "")),
            suggestion=str(d.get("suggestion", "")),
            value=d.get("value"),
            source=_as_source(d.get("source")),
        )


@dataclass
class ProfileRuleOutcome(ContractBase):
    """画像规则应用结果：调整后的参数 + 规则记录 + 提示。"""

    params: CostParams = field(default_factory=CostParams)
    rules: list[AppliedRule] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "params": self.params.to_dict(),
            "rules": [r.to_dict() for r in self.rules],
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "ProfileRuleOutcome":
        d = _d(data)
        params_raw = d.get("params")
        return cls(
            params=(
                params_raw
                if isinstance(params_raw, CostParams)
                else CostParams.from_dict(params_raw)
            ),
            rules=[
                r if isinstance(r, AppliedRule) else AppliedRule.from_dict(r)
                for r in (d.get("rules") or [])
            ],
            warnings=[str(w) for w in (d.get("warnings") or [])],
        )


@dataclass
class ReportSection(ContractBase):
    """报告的一节（中文 Markdown + 可选结构化条目/表格）。"""

    key: str = ""
    title: str = ""
    body: str = ""
    level: int = 2
    items: list[dict[str, Any]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "body": self.body,
            "level": self.level,
            "items": to_plain(self.items),
            "tables": to_plain(self.tables),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "ReportSection":
        d = _d(data)
        return cls(
            key=str(d.get("key", "")),
            title=str(d.get("title", "")),
            body=str(d.get("body", "")),
            level=int(d.get("level", 2) or 2),
            items=list(d.get("items") or []),
            tables=list(d.get("tables") or []),
        )


@dataclass
class ReportData(ContractBase):
    """中文投资分析报告（T6 生产 → T7 渲染/下载）。"""

    title: str = ""
    subtitle: str = ""
    generated_at: str = field(default_factory=now_iso)
    summary: str = ""
    key_metrics: list[dict[str, Any]] = field(default_factory=list)
    sections: list[ReportSection] = field(default_factory=list)
    risks: list[RiskItem] = field(default_factory=list)
    verification_checklist: list[str] = field(default_factory=list)
    sources: list[SourceRef] = field(default_factory=list)
    assumptions: list[Assumption] = field(default_factory=list)
    applied_rules: list[AppliedRule] = field(default_factory=list)
    disclaimer: str = ""
    markdown: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def section(self, key: str) -> Optional[ReportSection]:
        for sec in self.sections:
            if sec.key == key:
                return sec
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "subtitle": self.subtitle,
            "generated_at": self.generated_at,
            "summary": self.summary,
            "key_metrics": to_plain(self.key_metrics),
            "sections": [s.to_dict() for s in self.sections],
            "risks": [r.to_dict() for r in self.risks],
            "verification_checklist": list(self.verification_checklist),
            "sources": [s.to_dict() for s in self.sources],
            "assumptions": [a.to_dict() for a in self.assumptions],
            "applied_rules": [r.to_dict() for r in self.applied_rules],
            "disclaimer": self.disclaimer,
            "markdown": self.markdown,
            "meta": to_plain(self.meta),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "ReportData":
        d = _d(data)
        return cls(
            title=str(d.get("title", "")),
            subtitle=str(d.get("subtitle", "")),
            generated_at=str(d.get("generated_at", "") or now_iso()),
            summary=str(d.get("summary", "")),
            key_metrics=list(d.get("key_metrics") or []),
            sections=[
                s if isinstance(s, ReportSection) else ReportSection.from_dict(s)
                for s in (d.get("sections") or [])
            ],
            risks=[
                r if isinstance(r, RiskItem) else RiskItem.from_dict(r)
                for r in (d.get("risks") or [])
            ],
            verification_checklist=[str(x) for x in (d.get("verification_checklist") or [])],
            sources=_as_sources(d.get("sources")),
            assumptions=_as_assumptions(d.get("assumptions")),
            applied_rules=[
                r if isinstance(r, AppliedRule) else AppliedRule.from_dict(r)
                for r in (d.get("applied_rules") or [])
            ],
            disclaimer=str(d.get("disclaimer", "")),
            markdown=str(d.get("markdown", "")),
            meta=_as_dict(d.get("meta")),
        )
