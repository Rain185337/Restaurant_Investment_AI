"""ria.scenarios — 商场店/社区店场景模板（T3 负责）。

对外入口::

    from ria.scenarios import list_templates, get_template, build_plan_draft
    templates = list_templates()                  # -> list[dict]
    tpl = get_template("mall")                    # -> dict（带来源/假设）
    draft = build_plan_draft("community", profile)  # -> PlanDraft 骨架（不保存）
"""
from __future__ import annotations

from ria.scenarios.templates import build_plan_draft, get_template, list_templates

__all__ = ["list_templates", "get_template", "build_plan_draft"]
