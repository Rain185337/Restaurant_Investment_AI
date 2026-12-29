"""能力调用的轻量结果容器（Provider 内部与缓存层共用）。

只在本模块（``ria.location``）内部使用，不对外泄露给其他任务；
跨模块只暴露 ``SiteSpec`` / ``SiteSnapshot`` / ``SourceRef`` 契约。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from ria.contracts import SourceRef, to_plain


@dataclass
class CapabilityResult:
    """单组能力（常驻分析 / 客流分析 / 点位 / 可达圈）的返回。

    value: 已归一化的块（如 demographics 字典 / 小时客流字典 / competition 块 / reach 块）
    sources: 该块用到的每个底层工具来源（含 tool / month / params / retrieved_at / is_mock）
    raw: 原始返回（溯源与缓存用）
    warnings: 口径提示（指数非人数、示例数据、裁剪等）
    charge_cnt: 底层返回的计费积分（无则 None）
    """

    value: dict[str, Any] = field(default_factory=dict)
    sources: list[SourceRef] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    charge_cnt: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": to_plain(self.value),
            "sources": [s.to_dict() for s in self.sources],
            "raw": to_plain(self.raw),
            "warnings": list(self.warnings),
            "charge_cnt": self.charge_cnt,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "CapabilityResult":
        d = data if isinstance(data, Mapping) else {}
        sources = [SourceRef.from_dict(s) for s in (d.get("sources") or []) if isinstance(s, Mapping)]
        return cls(
            value=dict(d.get("value") or {}),
            sources=sources,
            raw=dict(d.get("raw") or {}),
            warnings=[str(w) for w in (d.get("warnings") or [])],
            charge_cnt=d.get("charge_cnt"),
        )

    def merge(self, other: "CapabilityResult") -> "CapabilityResult":
        """合并两个能力结果（value 浅合并，sources 追加，raw 合并）。"""
        merged_value = dict(self.value)
        merged_value.update(other.value or {})
        merged_raw = dict(self.raw)
        merged_raw.update(other.raw or {})
        return CapabilityResult(
            value=merged_value,
            sources=[*self.sources, *other.sources],
            raw=merged_raw,
            warnings=[*self.warnings, *other.warnings],
            charge_cnt=other.charge_cnt if other.charge_cnt is not None else self.charge_cnt,
        )
