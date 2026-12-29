"""T3 场景模板接口桩（由 T3 实现，签名冻结）。"""
from __future__ import annotations

from typing import Any, Optional

from ria.contracts import PlanDraft, UserProfile


def list_templates() -> list[dict[str, Any]]:
    """列出全部场景模板摘要（至少 mall / community 两套）。"""
    raise NotImplementedError("ria.scenarios.templates.list_templates 由 T3 实现")


def get_template(store_type: str) -> dict[str, Any]:
    """取单个场景模板（含参数区间、来源、假设、营业时段等）。"""
    raise NotImplementedError("ria.scenarios.templates.get_template 由 T3 实现")


def build_plan_draft(
    store_type: str, profile: Optional[UserProfile] = None
) -> PlanDraft:
    """生成场景模板对应的 PlanDraft 骨架（不落库）。"""
    raise NotImplementedError("ria.scenarios.templates.build_plan_draft 由 T3 实现")
