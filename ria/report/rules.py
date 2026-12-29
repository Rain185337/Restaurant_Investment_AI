"""T6 画像规则接口桩（由 T6 实现，签名冻结）。"""
from __future__ import annotations

from typing import Any, Mapping

from ria.contracts import CostParams, ProfileRuleOutcome, UserProfile


def apply_profile_rules(
    profile: UserProfile, params: CostParams | Mapping[str, Any]
) -> ProfileRuleOutcome:
    """按画像调整参数（预算/经验/在店程度/风险偏好），返回调整后参数 + AppliedRule 列表。

    规则必须确定性、配置化（config/profile_rules.yaml）、带解释，不访问网络。
    """
    raise NotImplementedError("ria.report.rules.apply_profile_rules 由 T6 实现")
