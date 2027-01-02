"""P2-2 租约与加盟合同生命周期现金流：免租期、年递增、抽成取高、续约/翻新、NPV / IRR（纯标准库）。

对应 ``docs/plans/P2_DECISION_UPGRADE_PLAN.md`` §3.2：

- 默认关闭：仅当 ``params.extras["lease_contract"]`` / ``["franchise_contract"]`` 显式提供
  且 ``enabled`` 非假时启用；未启用返回 ``{"enabled": False, ...}``，不改变 P0/P1 既有计算路径。
- 配置来源：``config/contract_rules.yaml``（可用 ``RIA_CONTRACT_RULES_PATH`` 重定向）。
- 开业前（t=0）现金流：初始投入 + 装修期净空烧租金
  ``max(0, pre_open_decoration_months - rent_free_months) × monthly_rent`` + 开业前物业费；
  免租期长于装修期时，剩余免租月数顺延抵扣开业后前 k 个经营月基本租金（按小数月精确折算）。
- 逐月经营（m = 1..lease_term_months）：
  - 营收 = 稳态月营收 × ramp_m × season[cal_m]（与 P1-1 淡旺季+爬坡口径一致）；
  - 第 y = floor((m-1)/12) 年固定租金 = r0 × (1+g)^y（减去免租顺延部分）；
  - 商场抽成：当月租金 = max(固定租金, 当月营收 × percentage_rent_rate) + 独立物业费；
  - 变动成本率 = (月总成本 − 固定月成本) ÷ 月营收（与引擎一致）+ 供应链加价 pp；
  - 每年第 12 个月扣年度加盟管理/续约费；达到强制翻新周期扣翻新成本；
  - 租期末月按 ``deposit_refundable_at_end`` 加回押金（提供含/不含退押金双口径）。
- 指标：``lifecycle_payback_month``（可在租期外继续模拟至上限，用于租期覆盖比）、
  ``lease_coverage_ratio = lease_term_months / lifecycle_payback_month``、
  ``post_payback_profit_months``、``lease_term_net_profit[_with_deposit]``、
  ``npv``（月折现率 (1+r_a)^(1/12)-1）、``irr_annual``（纯标准库二分法求月 IRR 后年化）、
  ``peak_total_cash_need`` / ``peak_operating_deficit``。
- 全负/全正现金流或无实根的 IRR 安全返回 ``None``，不抛 ValueError/ZeroDivisionError。
- 所有数值为模型假设（非官方统计、非实时），不构成承诺；合同条款需按真实文本核实。
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from ria.contracts import CalcResult, CostParams, RiaValidationError, SourceRef

__all__ = [
    "CONTRACT_RULES_PATH",
    "DEFAULT_CONTRACT_RULES",
    "load_contract_rules_config",
    "normalize_lease_contract",
    "normalize_franchise_contract",
    "simulate_lifecycle_cashflow",
]

CONTRACT_RULES_PATH = Path(__file__).resolve().parents[2] / "config" / "contract_rules.yaml"
CONTRACT_RULES_ENV = "RIA_CONTRACT_RULES_PATH"

DEFAULT_CONTRACT_RULES: dict[str, Any] = {
    "version": 1,
    "defaults": {
        "discount_rate_annual": 0.08,
        "lease_term_months": 36,
        "authorization_months": 36,
        "max_horizon_months": 600,
    },
    "ui_defaults": {
        "lease": {
            "lease_term_months": 36,
            "pre_open_decoration_months": 2,
            "rent_free_months": 1,
            "annual_escalation_rate": 0.05,
            "percentage_rent_rate": 0.0,
            "property_fee_per_month": 0.0,
            "annual_renewal_fee": 0.0,
            "mandatory_renovation_cycle_months": 0,
            "renovation_cost": 0.0,
            "deposit_refundable_at_end": True,
            "rent_free_covers_property": True,
        },
        "franchise": {
            "authorization_months": 36,
            "protection_radius_m": 500,
            "supply_chain_markup_pp": 0.0,
            "mandatory_renovation_cycle_months": 0,
            "renovation_cost": 0.0,
            "annual_renewal_fee": 0.0,
            "deposit_non_refundable": False,
            "franchise_deposit": 0.0,
        },
        "discount_rate_annual": 0.08,
    },
    "lease_risks": {
        "min_post_payback_profit_months": 6,
        "escalation_rent_increase_medium": 0.15,
        "margin_drop_medium_pp": 0.05,
        "pre_open_burn_wc_ratio_medium": 0.30,
        "pre_open_total_gap_breach_high": True,
    },
    "franchise_risks": {
        "min_protection_radius_m": 500,
        "supply_chain_markup_warn_pp": 0.04,
        "renovation_cost_profit_months_warn": 4,
        "non_refundable_deposit_months_warn": 2,
        "multi_hard_issue_count_high": 2,
    },
    "calibration_feedback": {
        "shrinkage_k": 6.0,
        "clamp_min": 0.60,
        "clamp_max": 1.50,
        "min_records_for_suggestion": 3,
        "aligned_tolerance": 0.05,
        "actuals_window_months": 3,
    },
}

_CONFIG_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in base.items():
        if isinstance(value, Mapping):
            sub = override.get(key) if isinstance(override.get(key), Mapping) else {}
            out[key] = _deep_merge(value, sub)
        else:
            out[key] = value
    for key, value in override.items():
        if key in out and isinstance(out[key], Mapping) and isinstance(value, Mapping):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_contract_rules_config(path: Optional[Path | str] = None) -> dict[str, Any]:
    """读取 ``config/contract_rules.yaml``（缺省用模块内置默认值补齐；按 mtime 缓存）。"""
    env_path = (os.getenv(CONTRACT_RULES_ENV) or "").strip()
    resolved = Path(path) if path is not None else (Path(env_path) if env_path else CONTRACT_RULES_PATH)
    try:
        key = str(resolved.resolve())
        mtime = resolved.stat().st_mtime
    except OSError:
        return _deep_merge(DEFAULT_CONTRACT_RULES, {})
    cached = _CONFIG_CACHE.get(key)
    if cached is not None and cached[0] == mtime:
        return _deep_merge(DEFAULT_CONTRACT_RULES, cached[1])
    try:
        import yaml

        raw = yaml.safe_load(resolved.read_text(encoding="utf-8"))
        if not isinstance(raw, Mapping):
            raw = {}
    except Exception:
        raw = {}
    _CONFIG_CACHE[key] = (mtime, dict(raw))
    return _deep_merge(DEFAULT_CONTRACT_RULES, raw)


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        try:
            num = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return num if math.isfinite(num) else None


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) != 0.0
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on", "y", "是", "开启"):
            return True
        if text in ("0", "false", "no", "off", "n", "否", "关闭", ""):
            return False
    return default


def _as_int(value: Any, default: int, *, minimum: int = 0, maximum: Optional[int] = None) -> int:
    num = _as_float(value)
    if num is None:
        return default
    try:
        iv = int(round(num))
    except (ValueError, OverflowError):
        return default
    if abs(num - iv) > 1e-6:
        return default
    if iv < minimum:
        return default if default >= minimum else minimum
    if maximum is not None and iv > maximum:
        return default if default <= maximum else maximum
    return iv


def _clamp(value: float, low: float, high: float) -> float:
    if low > high:
        low, high = high, low
    return max(low, min(high, value))


def _nested(cfg: Mapping[str, Any], *keys: str, default: Any = None) -> Any:
    cur: Any = cfg
    for key in keys:
        if not isinstance(cur, Mapping) or key not in cur:
            return default
        cur = cur[key]
    return cur if cur is not None else default


def _cfg_float(cfg: Mapping[str, Any], *keys: str, default: float) -> float:
    val = _as_float(_nested(cfg, *keys, default=None))
    return default if val is None else val


def _raw_contract(raw: Any, label: str) -> tuple[dict[str, Any], bool, list[str]]:
    """返回 (raw_dict, should_enable, warnings)。非映射/空映射视为未启用。"""
    warnings: list[str] = []
    if raw is None:
        return {}, False, warnings
    if not isinstance(raw, Mapping):
        warnings.append(f"{label}需为映射（字典），当前类型 {type(raw).__name__}，已按未启用处理")
        return {}, False, warnings
    if not raw:
        return {}, False, warnings
    enabled_raw = raw.get("enabled")
    if enabled_raw is None:
        return dict(raw), True, warnings
    if _as_bool(enabled_raw, True):
        return dict(raw), True, warnings
    return dict(raw), False, warnings


def _default_lease_fields(cfg: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "lease_term_months": _as_int(
            _nested(cfg, "defaults", "lease_term_months", default=36), 36, minimum=1, maximum=600
        ),
        "pre_open_decoration_months": 0.0,
        "rent_free_months": 0.0,
        "annual_escalation_rate": 0.0,
        "percentage_rent_rate": 0.0,
        "property_fee_per_month": 0.0,
        "annual_renewal_fee": 0.0,
        "mandatory_renovation_cycle_months": 0,
        "renovation_cost": 0.0,
        "deposit_refundable_at_end": True,
        "rent_free_covers_property": True,
        "rent_deposit": None,
        "discount_rate_annual": _cfg_float(cfg, "defaults", "discount_rate_annual", default=0.08),
    }


def _default_franchise_fields(cfg: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "authorization_months": _as_int(
            _nested(cfg, "defaults", "authorization_months", default=36),
            36,
            minimum=1,
            maximum=1200,
        ),
        "protection_radius_m": 0.0,
        "supply_chain_markup_pp": 0.0,
        "mandatory_renovation_cycle_months": 0,
        "renovation_cost": 0.0,
        "annual_renewal_fee": 0.0,
        "deposit_non_refundable": False,
        "franchise_deposit": 0.0,
    }


def normalize_lease_contract(
    raw: Any, *, config: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """容错解析 ``CostParams.extras["lease_contract"]``；未提供/空/enabled=False → enabled=False。"""
    cfg = config if isinstance(config, Mapping) else load_contract_rules_config()
    fields = _default_lease_fields(cfg)
    data, enabled, warnings = _raw_contract(raw, "租约合同 lease_contract")
    if not enabled:
        return {"enabled": False, "warnings": warnings, **fields}

    def pick(*names: str, default: Any = None) -> Any:
        for name in names:
            if name in data and data[name] is not None:
                return data[name]
        return default

    term = _as_int(pick("lease_term_months", default=fields["lease_term_months"]),
                   fields["lease_term_months"], minimum=1, maximum=600)
    dec = _as_float(pick("pre_open_decoration_months", "decoration_months", default=0.0))
    free = _as_float(pick("rent_free_months", "rent_free_period_months", default=0.0))
    esc = _as_float(pick("annual_escalation_rate", "rent_escalation_rate", default=0.0))
    pct = _as_float(pick("percentage_rent_rate", "turnover_rent_rate", default=0.0))
    prop = _as_float(pick("property_fee_per_month", "pre_open_property_fee", default=0.0))
    renewal = _as_float(pick("annual_renewal_fee", "annual_management_fee", default=0.0))
    cycle = _as_int(pick("mandatory_renovation_cycle_months", "renovation_cycle_months", default=0),
                    0, minimum=0, maximum=600)
    renov = _as_float(pick("renovation_cost", "mandatory_renovation_cost", default=0.0))
    deposit = _as_float(pick("rent_deposit", "deposit", default=None))
    refundable = _as_bool(pick("deposit_refundable_at_end", "deposit_refundable", default=True), True)
    covers_prop = _as_bool(pick("rent_free_covers_property", default=True), True)
    discount = _as_float(pick("discount_rate_annual", default=fields["discount_rate_annual"]))

    if dec is not None and dec < 0:
        warnings.append("装修期月数不能为负，已按 0 处理")
    if free is not None and free < 0:
        warnings.append("免租期月数不能为负，已按 0 处理")
    if esc is not None and esc < 0:
        warnings.append("年租金递增率不能为负（不支持自动降租），已按 0 处理")
    if pct is not None and pct < 0:
        warnings.append("营业额抽成率不能为负，已按 0 处理")

    fields.update(
        {
            "enabled": True,
            "lease_term_months": term,
            "pre_open_decoration_months": round(max(0.0, dec or 0.0), 4),
            "rent_free_months": round(max(0.0, free or 0.0), 4),
            "annual_escalation_rate": _clamp(esc or 0.0, 0.0, 5.0),
            "percentage_rent_rate": _clamp(pct or 0.0, 0.0, 1.0),
            "property_fee_per_month": max(0.0, prop or 0.0),
            "annual_renewal_fee": max(0.0, renewal or 0.0),
            "mandatory_renovation_cycle_months": cycle,
            "renovation_cost": max(0.0, renov or 0.0),
            "deposit_refundable_at_end": refundable,
            "rent_free_covers_property": covers_prop,
            "rent_deposit": None if deposit is None else max(0.0, deposit),
            "discount_rate_annual": 0.08 if discount is None else discount,
            "warnings": warnings,
        }
    )
    return fields


def normalize_franchise_contract(
    raw: Any, *, config: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """容错解析 ``CostParams.extras["franchise_contract"]``；未提供/空/enabled=False → enabled=False。"""
    cfg = config if isinstance(config, Mapping) else load_contract_rules_config()
    fields = _default_franchise_fields(cfg)
    data, enabled, warnings = _raw_contract(raw, "加盟合同 franchise_contract")
    if not enabled:
        return {"enabled": False, "warnings": warnings, **fields}

    def pick(*names: str, default: Any = None) -> Any:
        for name in names:
            if name in data and data[name] is not None:
                return data[name]
        return default

    auth = _as_int(
        pick("authorization_months", "franchise_term_months", "term_months", default=fields["authorization_months"]),
        fields["authorization_months"],
        minimum=1,
        maximum=1200,
    )
    radius = _as_float(pick("protection_radius_m", "exclusive_radius_m", default=0.0)) or 0.0
    markup_raw = _as_float(pick("supply_chain_markup_pp", "supply_chain_markup", default=0.0)) or 0.0
    # 兼容「4 表示 4 个百分点」的输入习惯：> 1 视为百分数数值，自动 /100
    markup = markup_raw / 100.0 if markup_raw > 1.0 else markup_raw
    cycle = _as_int(
        pick("mandatory_renovation_cycle_months", "renovation_cycle_months", default=0),
        0,
        minimum=0,
        maximum=600,
    )
    renov = _as_float(pick("renovation_cost", "mandatory_renovation_cost", default=0.0)) or 0.0
    renewal = _as_float(pick("annual_renewal_fee", "annual_management_fee", default=0.0)) or 0.0
    non_refund = _as_bool(pick("deposit_non_refundable", "non_refundable_deposit", default=False), False)
    deposit = _as_float(pick("franchise_deposit", "deposit", default=0.0)) or 0.0
    if radius < 0:
        warnings.append("区域保护半径不能为负，已按 0（无区域保护）处理")
    if markup < 0:
        warnings.append("供应链加价不能为负，已按 0 处理")
    fields.update(
        {
            "enabled": True,
            "authorization_months": auth,
            "protection_radius_m": max(0.0, radius),
            "supply_chain_markup_pp": max(0.0, markup),
            "mandatory_renovation_cycle_months": cycle,
            "renovation_cost": max(0.0, renov),
            "annual_renewal_fee": max(0.0, renewal),
            "deposit_non_refundable": non_refund,
            "franchise_deposit": max(0.0, deposit),
            "warnings": warnings,
        }
    )
    return fields


# ---------------------------------------------------------------------------
# 财务数学辅助（纯标准库）
# ---------------------------------------------------------------------------


def _npv(cashflows: Sequence[float], rate: float) -> float:
    """按折现率 ``rate``（每期）计算净现值：sum(CF_t / (1+rate)^t)。"""
    if rate <= -1.0:
        raise RiaValidationError("折现率需大于 -100%")
    total = 0.0
    base = 1.0 + rate
    factor = 1.0
    for cf in cashflows:
        if base > 1.0 and factor > 1e300:
            # 高正折现率下远期折现因子趋于无穷大，后续项贡献为 0，避免溢出
            break
        if factor == 0.0 or not math.isfinite(factor):
            return float("nan")
        term = float(cf) / factor
        if not math.isfinite(term) or not math.isfinite(total + term):
            return float("nan")
        total += term
        factor *= base
    return total


def _npv_finite(cashflows: Sequence[float], rate: float) -> Optional[float]:
    val = _npv(cashflows, rate)
    return val if math.isfinite(val) else None


def _solve_irr_monthly(cashflows: Sequence[float]) -> Optional[float]:
    """纯标准库二分法求月 IRR；现金流全负/全正或无实根时返回 None。

    按 ``npv(0)`` 的符号优先沿对应半轴渐进寻找变号区间，避免长租期（如 84~600 个月）
    先算 ``-0.9999`` 导致 ``(1+r)^t`` 下溢为 0 而误返回 None。
    """
    flows = [float(cf) for cf in cashflows]
    if len(flows) < 2:
        return None
    if not (any(cf > 0 for cf in flows) and any(cf < 0 for cf in flows)):
        return None
    f0 = _npv_finite(flows, 0.0)
    if f0 is None:
        return None
    if abs(f0) < 1e-12:
        return 0.0

    pos_grid = (0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 20.0, 100.0, 1000.0)
    neg_grid = (-0.01, -0.05, -0.1, -0.2, -0.4, -0.6, -0.8, -0.9, -0.95, -0.99, -0.999, -0.9999)

    def _find_bracket(grid: Sequence[float]) -> Optional[tuple[float, float, float, float]]:
        prev_r, prev_f = 0.0, f0
        for r in grid:
            fr = _npv_finite(flows, r)
            if fr is None:
                break
            if abs(fr) < 1e-12:
                return r, r, fr, fr
            if (fr > 0) != (prev_f > 0):
                return (r, prev_r, fr, prev_f) if r < prev_r else (prev_r, r, prev_f, fr)
            prev_r, prev_f = r, fr
        return None

    # 常规投资（首期流出 < 0、后续流入）：f0 > 0 时 IRR > 0，f0 < 0 时 IRR < 0；
    # 若优先方向无变号（如非典型现金流），再尝试另一方向。
    first_grid, second_grid = (pos_grid, neg_grid) if f0 > 0 else (neg_grid, pos_grid)
    br = _find_bracket(first_grid) or _find_bracket(second_grid)
    if br is None:
        return None
    lo, hi, flo, _fhi = br
    if lo == hi:
        return lo
    for _ in range(200):
        mid = (lo + hi) / 2.0
        fmid = _npv_finite(flows, mid)
        if fmid is None:
            return None
        if abs(fmid) < 1e-10 or abs(hi - lo) < 1e-12:
            return mid
        if (flo > 0) == (fmid > 0):
            lo, flo = mid, fmid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _resolve_params(
    params: Optional[CostParams | Mapping[str, Any]], calc: CalcResult
) -> CostParams:
    if isinstance(params, CostParams):
        return params
    if isinstance(params, Mapping) and params:
        try:
            return CostParams.from_dict(params)
        except Exception:
            return CostParams()
    if isinstance(calc.params_snapshot, Mapping) and calc.params_snapshot:
        try:
            return CostParams.from_dict(calc.params_snapshot)
        except Exception:
            return CostParams()
    return CostParams()


def _resolve_season_curve(
    seasonality_curve: Optional[Sequence[float]],
    category_key: Optional[str],
    params: CostParams,
) -> tuple[list[float], str]:
    if seasonality_curve is not None:
        try:
            from ria.calc.cashflow import validate_seasonality_curve

            curve = validate_seasonality_curve(list(seasonality_curve))
        except RiaValidationError:
            raise
        except Exception as exc:
            raise RiaValidationError(f"季节系数无法解析：{exc}") from exc
        return curve, "explicit"
    extras = params.extras if isinstance(params.extras, Mapping) else {}
    season_cfg = extras.get("seasonality") if isinstance(extras.get("seasonality"), Mapping) else None
    if isinstance(season_cfg, Mapping) and season_cfg.get("enabled") is not None:
        if not _as_bool(season_cfg.get("enabled"), True):
            return [1.0] * 12, "default(no_seasonality)"
    if isinstance(season_cfg, Mapping) and isinstance(season_cfg.get("curve"), (list, tuple)):
        try:
            from ria.calc.cashflow import validate_seasonality_curve

            return validate_seasonality_curve(list(season_cfg["curve"]), label="seasonality.curve"), "params.extras.seasonality.curve"
        except Exception:
            pass
    key = category_key or (extras.get("category_key") if isinstance(extras.get("category_key"), str) else None)
    if key:
        try:
            from ria.revenue.channels import resolve_category_key, resolve_category_p1_config
            from ria.calc.cashflow import validate_seasonality_curve

            key_norm = resolve_category_key(key)
            curve_raw = resolve_category_p1_config(key_norm).get("seasonality_curve")
            if isinstance(curve_raw, (list, tuple)) and len(curve_raw) == 12:
                curve = validate_seasonality_curve(list(curve_raw), label="品类季节系数")
                return curve, f"config/category_profiles.yaml::{key_norm}.seasonality_curve"
        except Exception:
            pass
    return [1.0] * 12, "default(no_seasonality)"


def simulate_lifecycle_cashflow(
    calc: CalcResult | Mapping[str, Any],
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    lease_contract: Optional[Mapping[str, Any]] = None,
    franchise_contract: Optional[Mapping[str, Any]] = None,
    seasonality_curve: Optional[Sequence[float]] = None,
    opening_month: Optional[int] = None,
    category_key: Optional[str] = None,
    discount_rate_annual: Optional[float] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """租约与加盟合同全生命周期现金流模拟（确定性纯函数，不修改入参）。

    详细口径见模块 docstring 与 ``docs/MODEL.md``。未启用任何合同时返回
    ``{"enabled": False, ...}``（不影响 P0/P1 既有计算路径）。
    """
    if isinstance(calc, Mapping):
        calc_obj = CalcResult.from_dict(calc)
    elif isinstance(calc, CalcResult):
        calc_obj = calc
    else:
        raise RiaValidationError("calc 需为 CalcResult 或映射")
    param_obj = _resolve_params(params, calc_obj)
    cfg = config if isinstance(config, Mapping) else load_contract_rules_config()
    extras = param_obj.extras if isinstance(param_obj.extras, Mapping) else {}
    lease_raw = lease_contract if lease_contract is not None else extras.get("lease_contract")
    franchise_raw = franchise_contract if franchise_contract is not None else extras.get("franchise_contract")
    lease = normalize_lease_contract(lease_raw, config=cfg)
    franchise = normalize_franchise_contract(franchise_raw, config=cfg)
    if not lease.get("enabled") and not franchise.get("enabled"):
        return {
            "enabled": False,
            "reason": "未启用租约/加盟合同生命周期（未提供 lease_contract / franchise_contract 或 enabled=False）",
            "lease_contract": lease,
            "franchise_contract": franchise,
        }
    lease_active = bool(lease.get("enabled"))
    franchise_active = bool(franchise.get("enabled"))
    warnings: list[str] = []
    warnings.extend(str(w) for w in lease.get("warnings") or [])
    warnings.extend(str(w) for w in franchise.get("warnings") or [])

    lease_term = int(lease["lease_term_months"])
    pre_open_dec = float(lease["pre_open_decoration_months"])
    rent_free = float(lease["rent_free_months"])
    escalation = float(lease["annual_escalation_rate"])
    pct_rate = float(lease["percentage_rent_rate"])
    property_fee = float(lease["property_fee_per_month"])
    covers_property = bool(lease["rent_free_covers_property"])
    refundable = bool(lease["deposit_refundable_at_end"])
    # 租约年度续约费与加盟年度管理费同时存在时累加计提，避免漏扣一方
    lease_renewal = float(lease.get("annual_renewal_fee") or 0.0) if lease_active else 0.0
    franchise_renewal = float(franchise.get("annual_renewal_fee") or 0.0) if franchise_active else 0.0
    annual_renewal_fee = lease_renewal + franchise_renewal
    # 租约翻新与加盟翻新按各自独立周期与成本触发（周期与成本须同时 > 0），避免跨合同错配
    renovation_schedules: list[tuple[int, float]] = []
    if lease_active:
        l_cyc = int(lease.get("mandatory_renovation_cycle_months") or 0)
        l_cost = float(lease.get("renovation_cost") or 0.0)
        if l_cyc > 0 and l_cost > 0:
            renovation_schedules.append((l_cyc, l_cost))
    if franchise_active:
        f_cyc = int(franchise.get("mandatory_renovation_cycle_months") or 0)
        f_cost = float(franchise.get("renovation_cost") or 0.0)
        if f_cyc > 0 and f_cost > 0:
            renovation_schedules.append((f_cyc, f_cost))
    markup = float(franchise.get("supply_chain_markup_pp") or 0.0) if franchise_active else 0.0

    raw_discount = discount_rate_annual
    if raw_discount is None:
        raw_discount = lease.get("discount_rate_annual")
    if raw_discount is None:
        raw_discount = _cfg_float(cfg, "defaults", "discount_rate_annual", default=0.08)
    discount_rate = _as_float(raw_discount)
    if discount_rate is None or discount_rate <= -1.0:
        raise RiaValidationError("年化折现率 discount_rate_annual 需为大于 -1 的有限数（例如 0.08）")

    max_horizon = _as_int(
        _nested(cfg, "defaults", "max_horizon_months", default=600), 600, minimum=1, maximum=1200
    )
    horizon = max(lease_term, max_horizon)

    extras = param_obj.extras if isinstance(param_obj.extras, Mapping) else {}
    season_cfg = extras.get("seasonality") if isinstance(extras.get("seasonality"), Mapping) else {}
    open_raw = opening_month if opening_month is not None else season_cfg.get("opening_month", 1)
    open_num = _as_float(open_raw)
    if open_num is None or int(open_num) != open_num or not (1 <= int(open_num) <= 12):
        raise RiaValidationError(f"开业月份 opening_month 需为 1~12 的整数（收到 {open_raw!r}）")
    opening = int(open_num)
    curve, curve_source = _resolve_season_curve(seasonality_curve, category_key, param_obj)

    steady_revenue = float(calc_obj.monthly_revenue or 0.0)
    fixed_total = float(calc_obj.fixed_monthly_costs or 0.0)
    total_cost = float(calc_obj.monthly_total_cost or 0.0)
    initial_investment = float(calc_obj.total_initial_investment or 0.0)
    if steady_revenue > 0:
        base_variable_rate = (total_cost - fixed_total) / steady_revenue
        base_variable_rate = _clamp(base_variable_rate, 0.0, 1.0)
    else:
        base_variable_rate = 0.0
    effective_variable_rate = _clamp(base_variable_rate + max(0.0, markup), 0.0, 1.0)
    ramp = [float(x) for x in (calc_obj.ramp or [])]

    rent_item = calc_obj.initial_item("rent_deposit")
    rent_item_m = calc_obj.monthly_item("rent")
    base_rent = float(rent_item_m.amount) if rent_item_m is not None else float(param_obj.monthly_rent or 0.0)
    other_fixed = max(0.0, fixed_total - base_rent)
    if lease.get("rent_deposit") is not None:
        rent_deposit = float(lease["rent_deposit"])
    elif rent_item is not None:
        rent_deposit = float(rent_item.amount)
    else:
        rent_deposit = float(param_obj.monthly_rent or 0.0) * int(param_obj.deposit_months or 0)
    if rent_deposit < 0:
        rent_deposit = 0.0
    working_capital = float(param_obj.working_capital or 0.0)

    # ---- 开业前（t=0）----
    pre_open_rent_burn = max(0.0, pre_open_dec - rent_free) * base_rent
    # covers_property=True 表示「免租期同时免物业费」：仅免租期覆盖的月数免收物业费，
    # 装修期超出免租期的月份仍需按月缴纳物业费；covers_property=False 则装修期全额缴纳。
    pre_open_property_burn = (
        max(0.0, pre_open_dec - rent_free) * property_fee
        if covers_property
        else max(0.0, pre_open_dec) * property_fee
    )
    pre_open_cash_burn = pre_open_rent_burn + pre_open_property_burn
    pre_open_outflow_total = initial_investment + pre_open_cash_burn
    remaining_rent_free = max(0.0, rent_free - pre_open_dec)

    def month_cashflow(m: int) -> dict[str, Any]:
        cal_month = ((opening - 1 + m - 1) % 12) + 1
        ramp_factor = ramp[m - 1] if m <= len(ramp) else 1.0
        season_factor = curve[cal_month - 1] if curve else 1.0
        revenue = steady_revenue * ramp_factor * season_factor
        year_idx = (m - 1) // 12
        escalated_rent = base_rent * ((1.0 + escalation) ** year_idx)
        if m <= lease_term:
            free_fraction = _clamp(remaining_rent_free - (m - 1), 0.0, 1.0)
        else:
            free_fraction = 0.0
        fixed_base_rent = escalated_rent * (1.0 - free_fraction)
        pct_rent = revenue * pct_rate if pct_rate > 0 else 0.0
        topup = max(0.0, pct_rent - fixed_base_rent)
        month_property_fee = (
            property_fee * (1.0 - free_fraction) if covers_property else property_fee
        )
        rent_charge = max(fixed_base_rent, pct_rent) + month_property_fee
        renewal_fee = (
            annual_renewal_fee
            if (m <= lease_term and annual_renewal_fee > 0 and m % 12 == 0)
            else 0.0
        )
        renovation = (
            sum(cost for cyc, cost in renovation_schedules if m % cyc == 0)
            if (m <= lease_term and renovation_schedules)
            else 0.0
        )
        variable_cost = revenue * effective_variable_rate
        net_cashflow = (
            revenue
            - variable_cost
            - other_fixed
            - rent_charge
            - renewal_fee
            - renovation
        )
        return {
            "month_index": m,
            "calendar_month": cal_month,
            "ramp_factor": round(ramp_factor, 4),
            "season_factor": round(season_factor, 4),
            "revenue": round(revenue, 2),
            "fixed_base_rent": round(fixed_base_rent, 2),
            "percentage_rent_topup": round(topup, 2),
            "rent_paid": round(rent_charge, 2),
            "property_fee": round(month_property_fee, 2),
            "annual_renewal_fee": round(renewal_fee, 2),
            "renovation_cost": round(renovation, 2),
            "variable_cost": round(variable_cost, 2),
            "other_fixed_cost": round(other_fixed, 2),
            "net_cashflow": round(net_cashflow, 2),
        }

    # ---- 租期内月度序列与年度汇总 ----
    monthly_series: list[dict[str, Any]] = []
    cumulative_operating = 0.0
    min_operating = 0.0
    cumulative_with_deposit = 0.0
    overlook: list[int] = []
    annual_map: dict[int, dict[str, Any]] = {}
    pct_months = 0
    total_revenue = 0.0
    total_rent_paid = 0.0
    total_variable_cost = 0.0
    total_other_fixed = 0.0
    total_renewal = 0.0
    total_renovation = 0.0
    total_pct_topup = 0.0
    for m in range(1, lease_term + 1):
        row = month_cashflow(m)
        cf = float(row["net_cashflow"])
        cumulative_operating += cf
        cumulative_total = -pre_open_outflow_total + cumulative_operating
        deposit_refund = rent_deposit if (m == lease_term and refundable) else 0.0
        if deposit_refund:
            cumulative_with_deposit = cumulative_total + deposit_refund
        else:
            cumulative_with_deposit = cumulative_total
        row["cumulative_operating"] = round(cumulative_operating, 2)
        row["deposit_refund"] = round(deposit_refund, 2)
        row["cumulative_cashflow"] = round(cumulative_total, 2)
        row["cumulative_cashflow_with_deposit"] = round(cumulative_with_deposit, 2)
        monthly_series.append(row)
        if cumulative_operating < min_operating - 1e-9:
            min_operating = cumulative_operating
        if float(row["percentage_rent_topup"]) > 1e-9:
            pct_months += 1
            overlook.append(m)
            total_pct_topup += float(row["percentage_rent_topup"])
        total_revenue += float(row["revenue"])
        total_rent_paid += float(row["rent_paid"])
        total_variable_cost += float(row["variable_cost"])
        total_other_fixed += float(row["other_fixed_cost"])
        total_renewal += float(row["annual_renewal_fee"])
        total_renovation += float(row["renovation_cost"])
        yr = (m - 1) // 12
        acc = annual_map.setdefault(
            yr,
            {
                "year_index": yr,
                "year_number": yr + 1,
                "months": 0,
                "revenue": 0.0,
                "rent_paid": 0.0,
                "variable_cost": 0.0,
                "other_fixed_cost": 0.0,
                "annual_renewal_fee": 0.0,
                "renovation_cost": 0.0,
                "net_cashflow": 0.0,
                "ending_cumulative_cashflow": 0.0,
            },
        )
        acc["months"] += 1
        acc["revenue"] += float(row["revenue"])
        acc["rent_paid"] += float(row["rent_paid"])
        acc["variable_cost"] += float(row["variable_cost"])
        acc["other_fixed_cost"] += float(row["other_fixed_cost"])
        acc["annual_renewal_fee"] += float(row["annual_renewal_fee"])
        acc["renovation_cost"] += float(row["renovation_cost"])
        acc["net_cashflow"] += cf
        acc["ending_cumulative_cashflow"] = cumulative_total
    annual_summaries: list[dict[str, Any]] = []
    for yr in sorted(annual_map):
        acc = annual_map[yr]
        rev = float(acc["revenue"])
        acc_round = {**acc}
        for key in (
            "revenue",
            "rent_paid",
            "variable_cost",
            "other_fixed_cost",
            "annual_renewal_fee",
            "renovation_cost",
            "net_cashflow",
            "ending_cumulative_cashflow",
        ):
            acc_round[key] = round(float(acc[key]), 2)
        acc_round["profit_margin"] = round(float(acc["net_cashflow"]) / rev, 6) if rev > 0 else None
        annual_summaries.append(acc_round)

    lease_term_net_profit = cumulative_operating
    deposit_refund_total = rent_deposit if refundable else 0.0
    ending_cashflow = -pre_open_outflow_total + lease_term_net_profit
    ending_cashflow_with_deposit = ending_cashflow + deposit_refund_total
    peak_operating_deficit = max(0.0, -min_operating)
    peak_total_cash_need = pre_open_outflow_total + peak_operating_deficit

    # ---- 回本月份（允许继续模拟至 horizon；押金退还仅期末，不计入回本判断）----
    lifecycle_payback_month: Optional[float] = None
    if pre_open_outflow_total <= 0 and lease_term > 0:
        lifecycle_payback_month = 0.0
    else:
        prev_total = -pre_open_outflow_total
        cum_op = 0.0
        for m in range(1, horizon + 1):
            if m <= lease_term:
                cf = float(monthly_series[m - 1]["net_cashflow"])
            else:
                cf = float(month_cashflow(m)["net_cashflow"])
            cum_op += cf
            cur_total = -pre_open_outflow_total + cum_op
            if lifecycle_payback_month is None and cur_total >= 0 and cf > 0:
                lifecycle_payback_month = (m - 1) + (-prev_total) / cf
                break
            prev_total = cur_total
    if lifecycle_payback_month is not None:
        payback_within_lease = lifecycle_payback_month <= lease_term + 1e-9
        lease_coverage_ratio = (
            round(lease_term / lifecycle_payback_month, 4)
            if lifecycle_payback_month > 0
            else None
        )
        post_payback_profit_months = (
            round(max(0.0, lease_term - lifecycle_payback_month), 4)
            if payback_within_lease
            else 0.0
        )
        payback_note = (
            f"生命周期真实回本约第 {lifecycle_payback_month:.2f} 个经营月"
            + ("（在租期内）" if payback_within_lease else f"（晚于 {lease_term} 个月租期）")
        )
    else:
        payback_within_lease = False
        lease_coverage_ratio = None
        post_payback_profit_months = 0.0
        payback_note = f"按当前合同条款与假设，{horizon} 个月内累计现金流转正失败（不可回本或回本极慢）"

    # ---- NPV / IRR（含押金退回的实际现金流口径；序列先按 2 位小数取整，便于逐月手算复核）----
    cashflows: list[float] = [round(-pre_open_outflow_total, 2)]
    for row in monthly_series:
        cf = float(row["net_cashflow"])
        if int(row["month_index"]) == lease_term:
            cf += deposit_refund_total
        cashflows.append(round(cf, 2))
    monthly_discount = (1.0 + discount_rate) ** (1.0 / 12.0) - 1.0
    try:
        npv = _npv(cashflows, monthly_discount)
        npv_without_deposit_refund = _npv(
            [round(-pre_open_outflow_total, 2)]
            + [float(row["net_cashflow"]) for row in monthly_series],
            monthly_discount,
        )
    except Exception:
        npv = 0.0
        npv_without_deposit_refund = 0.0
    irr_monthly = _solve_irr_monthly(cashflows)
    irr_annual: Optional[float] = None
    irr_note = ""
    if irr_monthly is not None:
        try:
            annual = (1.0 + irr_monthly) ** 12 - 1.0
            if math.isfinite(annual):
                irr_annual = annual
            else:
                irr_monthly = None
        except (OverflowError, ValueError):
            irr_monthly = None
    if irr_annual is None:
        irr_note = "现金流全负、全正或不存在有效实根，年化 IRR 安全返回 None"
    else:
        irr_note = "纯标准库二分法求月 IRR 后年化：(1 + irr_monthly)^12 − 1"

    if annual_summaries:
        first = annual_summaries[0]
        last = annual_summaries[-1]
        first_margin = first.get("profit_margin")
        last_margin = last.get("profit_margin")
        profit_margin_drop = (
            float(first_margin) - float(last_margin)
            if first_margin is not None and last_margin is not None
            else 0.0
        )
        first_year_net_profit = float(first["net_cashflow"])
        final_year_net_profit = float(last["net_cashflow"])
        final_year_months = max(1, int(last["months"]))
        final_year_monthly_net = final_year_net_profit / final_year_months
        final_year_base_rent = base_rent * ((1.0 + escalation) ** ((lease_term - 1) // 12))
        rent_escalation_total_pct = (
            final_year_base_rent / base_rent - 1.0 if base_rent > 0 else 0.0
        )
    else:
        first_margin = last_margin = None
        profit_margin_drop = 0.0
        first_year_net_profit = final_year_net_profit = 0.0
        final_year_monthly_net = 0.0
        final_year_base_rent = base_rent
        rent_escalation_total_pct = 0.0

    source = SourceRef.assumption(
        "租约与加盟合同生命周期现金流口径（config/contract_rules.yaml）",
        note=(
            f"租期 {lease_term} 个月、装修期 {pre_open_dec:g} 个月、免租 {rent_free:g} 个月、"
            f"年递增 {escalation:.1%}、抽成率 {pct_rate:.1%}、年化折现 {discount_rate:.1%}；"
            "按与引擎一致的变动成本率逐月推算，不构成承诺"
        ),
    )
    note = (
        f"租约生命周期（{lease_term} 个月，装修期 {pre_open_dec:g} 月/免租 {rent_free:g} 月）："
        f"{payback_note}；租期覆盖比 "
        + (f"{lease_coverage_ratio:.2f}" if lease_coverage_ratio is not None else "—")
        + f"；NPV {npv:,.2f} 元、年化 IRR "
        + (f"{irr_annual:.1%}" if irr_annual is not None else "—")
        + f"；峰值总资金需求 {peak_total_cash_need:,.2f} 元（含开业前空烧 {pre_open_cash_burn:,.2f} 元）。"
    )
    return {
        "enabled": True,
        "lease_active": lease_active,
        "franchise_active": franchise_active,
        "lease_contract": lease,
        "franchise_contract": franchise,
        "lease_term_months": lease_term,
        "pre_open_decoration_months": round(pre_open_dec, 4),
        "rent_free_months": round(rent_free, 4),
        "remaining_rent_free_months": round(remaining_rent_free, 4),
        "annual_escalation_rate": escalation,
        "percentage_rent_rate": pct_rate,
        "discount_rate_annual": discount_rate,
        "monthly_discount_rate": round(monthly_discount, 8),
        "supply_chain_markup_pp": round(markup, 6),
        "opening_month": opening,
        "seasonality_source": curve_source,
        "seasonality_curve": [round(x, 4) for x in curve],
        "base_variable_cost_rate": round(base_variable_rate, 6),
        "effective_variable_cost_rate": round(effective_variable_rate, 6),
        "monthly_rent": round(base_rent, 2),
        "other_fixed_monthly_costs": round(other_fixed, 2),
        "working_capital": round(working_capital, 2),
        "initial_investment": round(initial_investment, 2),
        "rent_deposit": round(rent_deposit, 2),
        "deposit_refundable_at_end": refundable,
        "deposit_refund": round(deposit_refund_total, 2),
        "pre_open_rent_burn": round(pre_open_rent_burn, 2),
        "pre_open_property_burn": round(pre_open_property_burn, 2),
        "pre_open_cash_burn": round(pre_open_cash_burn, 2),
        "pre_open_outflow_total": round(pre_open_outflow_total, 2),
        "monthly_series": monthly_series,
        "annual_summaries": annual_summaries,
        "total_revenue": round(total_revenue, 2),
        "total_rent_paid": round(total_rent_paid, 2),
        "total_variable_cost": round(total_variable_cost, 2),
        "total_other_fixed_cost": round(total_other_fixed, 2),
        "total_annual_renewal_fee": round(total_renewal, 2),
        "total_renovation_cost": round(total_renovation, 2),
        "percentage_rent_months": pct_months,
        "percentage_rent_topup_months": overlook,
        "total_percentage_rent_topup": round(total_pct_topup, 2),
        "first_year_net_profit": round(first_year_net_profit, 2),
        "final_year_net_profit": round(final_year_net_profit, 2),
        "final_year_monthly_net_profit": round(final_year_monthly_net, 2),
        "first_year_profit_margin": round(float(first_margin), 6) if first_margin is not None else None,
        "final_year_profit_margin": round(float(last_margin), 6) if last_margin is not None else None,
        "profit_margin_drop": round(profit_margin_drop, 6),
        "profit_margin_drop_pp": round(profit_margin_drop * 100.0, 2),
        "final_year_base_rent": round(final_year_base_rent, 2),
        "rent_escalation_total_pct": round(rent_escalation_total_pct, 6),
        "lease_term_net_profit": round(lease_term_net_profit, 2),
        "lease_term_net_profit_with_deposit": round(
            lease_term_net_profit + deposit_refund_total, 2
        ),
        "ending_cashflow": round(ending_cashflow, 2),
        "ending_cashflow_with_deposit": round(ending_cashflow_with_deposit, 2),
        "lifecycle_payback_month": (
            round(lifecycle_payback_month, 4) if lifecycle_payback_month is not None else None
        ),
        "payback_within_lease": bool(payback_within_lease),
        "lease_coverage_ratio": lease_coverage_ratio,
        "post_payback_profit_months": post_payback_profit_months,
        "payback_note": payback_note,
        "peak_operating_deficit": round(peak_operating_deficit, 2),
        "peak_total_cash_need": round(peak_total_cash_need, 2),
        "cashflows": [round(float(cf), 2) for cf in cashflows],
        "npv": round(npv, 2),
        "npv_without_deposit_refund": round(npv_without_deposit_refund, 2),
        "irr_monthly": round(irr_monthly, 8) if irr_monthly is not None else None,
        "irr_annual": round(irr_annual, 6) if irr_annual is not None else None,
        "irr_note": irr_note,
        "warnings": warnings,
        "note": note,
        "source": source,
    }
