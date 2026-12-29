"""报告数字格式化（统一口径：人民币、月、百分比、指数）。"""
from __future__ import annotations

from typing import Optional

from ria.contracts import RangeValue

DASH = "—"


def fmoney(value: Optional[float], *, symbol: bool = True, digits: int = 0) -> str:
    """人民币金额：``¥305,000``（默认取整到元；负数带前导负号）。"""
    if value is None:
        return DASH
    number = float(value)
    body = f"{abs(number):,.{digits}f}"
    sign = "-" if number < 0 else ""
    return f"{sign}{'¥' if symbol else ''}{body}"


def fnum(value: Optional[float], digits: int = 1) -> str:
    """普通数值（千分位）。"""
    if value is None:
        return DASH
    return f"{float(value):,.{digits}f}"


def fmonths(value: Optional[float], digits: int = 1) -> str:
    """回本周期（月）；``None`` 表示按当前参数不可回本。"""
    if value is None:
        return "不可回本"
    return f"{float(value):,.{digits}f} 个月"


def fpct(ratio: Optional[float], digits: int = 1) -> str:
    """比率（0~1）→ 百分比字符串。"""
    if ratio is None:
        return DASH
    return f"{float(ratio) * 100:,.{digits}f}%"


def fpeople(value: Optional[float], digits: int = 1) -> str:
    """日客流（人/日）。"""
    if value is None:
        return DASH
    return f"{float(value):,.{digits}f} 人/日"


def findex(value: Optional[float], digits: int = 1) -> str:
    """相对指数（非人数、非实时）。"""
    if value is None:
        return DASH
    return f"{float(value):,.{digits}f}"


def frange(rv: Optional[RangeValue], kind: str = "money") -> str:
    """区间值 → ``低 ~ 高（中位 中）``；kind ∈ money / number / people / months / ratio。"""
    if rv is None:
        return DASH
    if kind == "money":
        return f"{fmoney(rv.low)} ~ {fmoney(rv.high)}（中位 {fmoney(rv.base)}）"
    if kind == "people":
        return f"{fpeople(rv.low)} ~ {fpeople(rv.high)}（中位 {fpeople(rv.base)}）"
    if kind == "months":
        return f"{fmonths(rv.low)} ~ {fmonths(rv.high)}（中位 {fmonths(rv.base)}）"
    if kind == "ratio":
        return f"{fpct(rv.low)} ~ {fpct(rv.high)}（中位 {fpct(rv.base)}）"
    if kind == "number":
        return (
            f"{fnum(rv.low, 3)} ~ {fnum(rv.high, 3)}"
            f"（中位 {fnum(rv.base, 3)}）"
        )
    return f"{fnum(rv.low)} ~ {fnum(rv.high)}（中位 {fnum(rv.base)}）"
