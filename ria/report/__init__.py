"""ria.report — 报告、画像规则、风险与建议（T6 负责）。

对外入口::

    from ria.report import apply_profile_rules, evaluate_risks, build_report, to_markdown

    # 或按子模块导入
    from ria.report.rules import apply_profile_rules
    from ria.report.risks import evaluate_risks
    from ria.report.builder import build_report, to_markdown
"""
from __future__ import annotations

from ria.report.builder import build_report, render_markdown, to_markdown
from ria.report.risks import evaluate_risks
from ria.report.rules import apply_profile_rules

__all__ = [
    "apply_profile_rules",
    "evaluate_risks",
    "build_report",
    "to_markdown",
    "render_markdown",
]
