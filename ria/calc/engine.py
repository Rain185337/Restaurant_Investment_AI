"""T1 计算引擎接口桩（由 T1 实现，签名冻结）。

服务入口约定（见 docs/notes/T0.md）::

    ria.calc.engine.compute(params, profile=None, *,
                            revenue_inputs=None, level="base") -> CalcResult

- params: CostParams 或同名字典（旧 InvestmentParameters 由 investment_calculator.py 兼容壳转换）
- profile: 可选 UserProfile（仅用于提示/口径，不改变确定性计算口径）
- revenue_inputs: 可选，RevenueEstimate.to_financial_inputs() 形状的区间参数；
  提供时用低/中/高计算区间结果并写入 CalcResult.*_range
- level: "low" | "base" | "high"，选择 revenue_inputs 中哪个档位作为标量基准（默认 base）
- 非法输入抛 ria.contracts.RiaValidationError（中文消息）
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from ria.contracts import CalcResult, CostParams, UserProfile


def compute(
    params: CostParams | Mapping[str, Any],
    profile: Optional[UserProfile] = None,
    *,
    revenue_inputs: Optional[Mapping[str, Any]] = None,
    level: str = "base",
) -> CalcResult:
    raise NotImplementedError("ria.calc.engine.compute 由 T1 实现")
